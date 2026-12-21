export const meta = {
  name: 'r2-next',
  description: 'Bring the trial of the last merge to green: repair what the merges lost, update expectations another group made out of date, then an independent review of every resolution',
  phases: [
    { title: 'Repair', detail: 'one agent, the failing tests group by group, on branch r2-next' },
    { title: 'Review', detail: 'an independent reviewer reads every resolution and every changed expectation' },
    { title: 'Answer', detail: 'the first agent answers the review' },
  ],
}
const S = '/tmp/claude-0/s/878973820359/scratchpad'
const REPO = '/home/user/Billing-Optimizer'
const W = `${REPO}/.claude/worktrees/r2-next`
const CO = 'Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01CEMVgEtRgxAPMTNCdMiAoG'
const TESTCMD = "UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_|CRON_)' | sed 's/^/-u /' | tr '\\n' ' '); env $UNSET <python> -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed <files or test ids>"
const RULES = `RULES: CLAUDE.md is the project's. The repository is public: invented data only, no personal or practice names. Never read
/root/rw-priv or any other private folder. No network, never push, never rewrite history, never a bare git stash. Work only in your
own worktree. The scratchpad ${S} is shared by every agent: write only under ${S}/r2next/ (make it). Four CPUs are shared by eight
agents: at most two test processes at a time, a -k or single files rather than the whole suite, each command under about three
minutes (split it, or run it in the background and read its file).
Pythons: python3 (3.13, SQLite 3.53), /root/rw-envs/py312/bin/python, /root/rw-envs/py311/bin/python (SQLite 3.40, no
Connection.serialize: only tests that serialize a store may fail there).`

const WHAT = `RemitWatch's release 2 is built in groups on branches; the last of them are being merged. Branch r2-next (worktree ${W}, head
eb031b4d when it was made) is the trial of that last merge, and will become the release candidate. It holds, in this order:
1. merge/r2's prepared tree: takebacks, detection, unposted, second_detect, denials, never-answered, critic5 (g4-critic5), plus the
   audit rules of g5 ("lines no item works": selfcheck._Answers, _cov_denials, _second_denials, _paid_elsewhere, tests/test_audit_gaps_with_no_item.py).
2. bcef929f: g2-unposted_detect (DETECTION now lists payments EMA never posted that it left out before: the $25 floor, numbers two
   payers used, split checks, large checks posted short inside the rounding: NP2, NP5, NP6, NP10, NP11, NP12, N1 to N3, L1 to L5).
3. 16593e20: g2-unanswered_detect. 4. d6c05d18: g4-r1left. 5. b745d7a4: g3-second_audit (the AUDIT's second payer lines: SB*, OB*, N1 to N6).
6. 64379d26: two later g5 rules. 7. eb031b4d: the first expectations brought up to date.
git show --remerge-diff <merge> shows how each conflict was resolved; the branches' own commits (git log 5a4e0ae9..g2-unposted_detect,
0a348cbd..g3-second_audit, 5a4e0ae9..g4-critic5 and so on) say what each rule is for.`

const REPAIR = `${WHAT}
GitHub's full run on it (Python 3.13, 3.12, 3.11) failed 172 test cases of 32 tests: the list is ${S}/r2next_failed.txt (the
seven of test_audit_more_denials.py and DN7's in test_detect_more_money_gaps.py are already fixed by eb031b4d). Your task: work in
${W} (cd there first; it must be clean) until every one of them passes for the right reason, and nothing else breaks.
For each failing test decide which it is, and say so in your report:
A. Another group made the product better and the expectation is out of date. Known: (1) critic5 files a second payer's denial of
   the share as category second_payer_denied, no longer denial_in_window (test_audit_medicaid_second_denial.py); (2) detection
   now LISTS money the unposted audit tests expected on no list (test_audit_unposted_more.py: a big check posted $40 short was "on
   no list (C4 lets it pass)", and unposted_detect's NP12 lists it): then the test must keep protecting the AUDIT's rule (it
   exists for the day detection misses the money): assert that the item is there and that the audit's line is listed by it at the
   same cents, and keep the gap itself proven by the audit without that item (the smallest honest way: delete the item before the
   audit, or run the audit on the store without the detection run). Never just swap 'gap' for 'listed' if that leaves the audit's
   own rule untested. Say in the docstring what the product does now.
B. The merge lost or bent a rule. Known: test_audit_review_holdings.py's "a stale decision holds a second payer's line only when it
   was about the second payer": the share is on no list at all now (gap, listed and held all empty), so a line vanished: find what
   drops it (my guess: _cov_secondary skips a line whose key is in facts.second_denied, or the N3 to SB2 "answered with $0" notes read a
   first payer's or an undone answer as the next payer's) and repair the rule by both sides' intent, so that the money is counted
   once: as a denial of the share when the next payer denied it, as never billed when it never answered.
   test_audit_second_payer_more.py (N3, SB2, OB2, SB19, other2) is second_audit's own file: its rules must hold here as they do on
   its own branch, except where critic5's or g5's reviewed rule files the same money in another row; then the money must still be
   there once, and the note's counts must add up.
C. Two reviewed rules truly contradict: keep the money visible once, choose the reading that costs no money silently, say it.
Also: tests/test_docs.py::test_the_audit_gaps_entry_names_every_rule_the_current_audits_alert_names: docs/TROUBLESHOOTING.md or
docs/OPERATIONS.md must name every rule selfcheck.NEW_RULES_WORDS names (read the test).
Then read all four merges' remerge-diffs once more for something silently lost from either side (a helper's argument, a guard, a
note's count, a paragraph of docs), and run the tests of the functions they touch.
SQL must run on SQLite 3.40. Break each repaired rule on purpose once and see its test fail.
Commit by theme as you go (a usage limit can stop you at any moment), messages in plain English saying what and why, each ending with:
${CO}
At the end run, on python3 and on py311: every test file you changed, tests/test_audit_*.py in groups, tests/test_docs.py,
tests/test_detect_more_money_gaps.py. ${TESTCMD}
${RULES}
Return for each of the 32 tests: its kind (A, B or C), the cause in one or two sentences, what you changed, the commit.`

const SCHEMA = {
  type: 'object',
  properties: {
    head: { type: 'string' },
    commits: { type: 'array', items: { type: 'string' } },
    tests: { type: 'array', items: { type: 'object', properties: { test: { type: 'string' }, kind: { type: 'string', enum: ['A', 'B', 'C'] }, cause: { type: 'string' }, change: { type: 'string' }, commit: { type: 'string' } }, required: ['test', 'kind', 'cause', 'change'] } },
    lost_in_merges: { type: 'array', items: { type: 'string' } },
    tests_run: { type: 'string' },
    left: { type: 'array', items: { type: 'string' } },
  },
  required: ['head', 'commits', 'tests', 'tests_run', 'left'],
}
const REVIEW_SCHEMA = {
  type: 'object',
  properties: {
    verdict: { type: 'string', enum: ['accept', 'fix'] },
    findings: { type: 'array', items: { type: 'object', properties: { id: { type: 'string' }, severity: { type: 'string', enum: ['high', 'medium', 'low'] }, where: { type: 'string' }, summary: { type: 'string' }, scenario: { type: 'string' }, fix: { type: 'string' } }, required: ['id', 'severity', 'where', 'summary', 'scenario'] } },
    tests_run: { type: 'string' },
  },
  required: ['verdict', 'findings', 'tests_run'],
}
const REVIEW = m => `${WHAT}
You review it independently, in a fresh git worktree of your own: FIRST run git checkout -q --detach ${m.head}. Commit nothing.
Another agent then repaired it: commits ${JSON.stringify(m.commits)}; what it says of each test: ${JSON.stringify(m.tests)}; lost in
the merges, by its own reading: ${JSON.stringify(m.lost_in_merges || [])}; left: ${JSON.stringify(m.left)}.
Try to REFUTE it. (1) For each of the four merges (bcef929f, 16593e20, d6c05d18, b745d7a4): git show --remerge-diff <sha>, read
against both sides' own commits: does the merged code still do what EACH side's reviewed commits did, for the money in both
directions (a line held that one side counts, money counted twice, a line dropped that one side keeps)? Look for silent clashes too
(no textual conflict, the same money read twice, a helper changed on one side and called on the other). (2) For each expectation the
repair changed: is the new one what a biller would call right, or was a test bent to pass? Does the test still prove the rule it
was written for (break the rule and see it fail)? (3) Write invented cases where you doubt (under ${S}/r2next_review/, commit nothing).
Run the tests of the functions the merges touch and every test file the repair changed. ${TESTCMD}
Severity: high = wrong money or a reviewed behaviour lost; medium = a case it gets wrong, or a test that no longer proves its rule;
low = wording. Give each finding an invented scenario that shows it, and the smallest fix you see.
${RULES.replaceAll('r2next/', 'r2next_review/')}`
const ANSWER = (m, r) => `${WHAT}
You (or an agent before you) repaired it in ${W} (head ${m.head}); an independent review found: ${JSON.stringify(r.findings)}
Answer every high and medium finding in new commits on r2-next, a failing test first where it is a behaviour, the lows if quick;
where you disagree, show it with a test. The branch may have moved on since the review: start from its current head, and leave
others' commits as they are. ${TESTCMD}
Commit messages end with:
${CO}
${RULES}
Return the same shape as before (tests: one entry per finding), with head the new head.`

phase('Repair')
const m = await agent(REPAIR, { label: 'repair', phase: 'Repair', schema: SCHEMA })
const out = { repair: m, rounds: [] }
if (!m) return out
let cur = m
for (let n = 1; n <= 2; n++) {
  const r = await agent(REVIEW(cur) + (n > 1 ? `\nThis is review ${n}: the earlier one found ${JSON.stringify(out.rounds[0].review.findings)}, answered since. Check each answer, and the commits since ${out.rounds[0].head} as hard as the merges.` : ''),
    { label: `review${n}`, phase: 'Review', isolation: 'worktree', schema: REVIEW_SCHEMA })
  out.rounds.push({ review: r, head: cur.head })
  if (!r || !r.findings.some(f => f.severity !== 'low')) break
  const fx = await agent(ANSWER(cur, r), { label: `answer${n}`, phase: 'Answer', schema: SCHEMA })
  out.rounds[out.rounds.length - 1].answer = fx
  if (!fx) break
  cur = Object.assign({}, fx, { tests: m.tests.concat(fx.tests), commits: m.commits.concat(fx.commits) })
}
out.head = cur.head
log(`r2-next: ${out.rounds.length} review(s), head ${cur.head}`)
return out
