export const meta = {
  name: 'g5-gaps-review',
  description: 'Two independent skeptics read the audit rules that explain recoverable lines with no item, each through its own lens',
  phases: [{ title: 'Review', detail: 'one reader on the money of each rule, one on double counting, speed, both hosts and the guide' }],
}
const S = '/tmp/claude-0/s/878973820359/scratchpad'
const HEAD = '9ad4498a', BASE = '7f227052'
const TESTCMD = "UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_|CRON_)' | sed 's/^/-u /' | tr '\\n' ' '); env $UNSET <python> -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed --basetemp=<a folder of your own> <files> (python3, and /root/rw-envs/py311/bin/python for SQLite 3.40)"
const SCHEMA = {
  type: 'object',
  properties: {
    verdict: { type: 'string', enum: ['accept', 'fix'] },
    findings: { type: 'array', items: { type: 'object', properties: { id: { type: 'string' }, severity: { type: 'string', enum: ['high', 'medium', 'low'] }, where: { type: 'string' }, summary: { type: 'string' }, scenario: { type: 'string', description: 'the invented case: each answer in order, what the audit says, what it should say' }, test: { type: 'string', description: 'a short failing test in the style of tests/test_audit_gaps_with_no_item.py, where there is one' } }, required: ['id', 'severity', 'summary', 'scenario'] } },
    checked: { type: 'array', items: { type: 'string' }, description: 'what you tried to refute and could not, one line each' },
    tests_run: { type: 'string' },
  },
  required: ['verdict', 'findings', 'checked', 'tests_run'],
}
const COMMON = lens => `You independently review a set of new audit rules in RemitWatch (CLAUDE.md is the project's rules). You are in a fresh
git worktree of your own: FIRST run git checkout -q --detach ${HEAD}. Never push, never commit, never change another checkout, no
network. Never read /root/rw-priv or any other private folder: invented data only. Write probes only under ${S}/g5rev_${lens}/ (make it).

WHAT CHANGED: git diff ${BASE} ${HEAD} (remitwatch/selfcheck.py, docs/OPERATIONS.md, tests/test_audit_gaps_with_no_item.py). ${BASE} is
release 2's merge branch with its first seven groups; it is reviewed elsewhere, so report only what this diff adds, changes or leaves wrong
where it says it handles it. The weekly self-audit (selfcheck.self_audit) lists every line with money still recoverable that has no item and
no person's decision (a gap), and the table on Results shows them. Hundreds of the gaps were no money at all, so these rules leave a line out,
date it, or count it apart in the row's note, each with its count and dollars:
1. A line billed at a token ($1.00 or less, TOKEN_CHARGE_CENTS) is nothing to recover in the denial, write-off and never-answered rules.
2. The payer's note that it processed the practice's request to correct a claim (CO-129 alone with remark N770, nothing paid) is no answer
   while another answer of that payer stands (_Facts._leave_out_notices; detection's settled.adjustment_notice).
3. A takeback its payer answered again at another price (_answered_again: a second payer's share worked out again; a payment with CARC 59).
4. The window of EMA's automatic write-off comes from the plan the payer's own remittance names (_Facts.denied_by).
5. What the patient paid, by EMA's postings, pays the share a later answer moved to them, or part of a denial (_Facts.by_patient).
6. Which answer of a payer stands (_Answers, _answers_of, _one_payers): a denial the payer reversed; a denial given after another company
   allowed the service is a second payer's; a denial of a copy of a claim the payer allowed on another of its claims (CLP07 tells them apart;
   units the claim file billed beyond the allowed lines still count); all of it put on the patient, then every answer taken back; half paid
   with the 2% sequestration (CO-253); paid since with CARC 59 (repriced).
7. Second payers' denials (_second_denials): a first payer that put the whole service on the deductible leaves all of it; the share answered
   on another claim; a plan that says the patient is not its to cover (NOT_ITS_CARCS) with no other plan answering leaves it to the patient,
   never for Medicaid; Medicaid as second payer owes no more than its own usual payment less what came in, and with no rate on file the line is
   counted apart with its charge.
8. A part of a service (modifier 26 or TC) denied while the whole was answered on another bill of the patient, or a whole answered in both
   its parts (_paid_elsewhere, _Facts.part_answered).
Counted apart lines are closed for the rules that read the same denial after them (_Facts.denials_closed).

HOW TO REFUTE: a rule that leaves money out is the dangerous kind (the owner's rule 1: a dollar that does not reconcile becomes a visible gap,
never a silent drop). For each rule think of the real remittance shapes that look like it and are not: two services of a day, units, modifiers,
bilateral lines, two payers under one name or one payer under two, reversals with and without a new answer, answers on the same day, a payer
that is first on one claim and second on another, a corrected claim (frequency 7), a claim sent again, claim status 1, 2, 3, 4, 19, 20, 21, 22,
missing payer id, missing CLP07, amounts at the claim's level, zero and negative amounts, dates missing or at a year's end. Write the cases as
tests in the style of tests/test_audit_gaps_with_no_item.py (its helpers answer, denied, usual, gaps, row, words) and run them on the file,
compact and image stores. Judge by what a biller would do with the line: is money still to ask for, from whom, until when? Read the code of
detection for the same shape (detect.py, once.py, settled.py, hindsight.py): the audit and detection must not contradict each other without
the guide saying so.
Known and left on purpose, do not report: a second payer's share taken back beside the first payer's payment is counted by no rule yet; a
service first denied, then paid by the first payer, whose second payer then denied the share is not read by _second_denials; lines with no
usual payment are counted with their charge; the audit's version constant is raised in a later commit.
Tests to run: tests/test_audit_gaps_with_no_item.py and the test files that name what you touch: ${TESTCMD}. Other agents share this
machine (4 CPUs): run files in groups of two or three, not the whole suite, and stop anything you started before you return.
Severity: high = real money left out, dropped with no count, or counted twice; medium = a case that can happen and the rule gets wrong; low =
wording, a comment, a test that proves less than it says. Accept when no high or medium is open. Be exact: a finding needs a case that you ran.`
const LENS = {
  money: `YOUR LENS: the money of each rule, 1 to 8 in turn. For each, at least three cases that look like it and are real money still to
collect, and one where the rule should apply and does not. Start with 6, 7 and 8: they are the largest.`,
  whole: `YOUR LENS: the rules together. (a) One service that two or three rules read (denial, second payer's denial, write-off, takeback, short
payment, second payer never billed, money not posted): is its money counted exactly once, or apart exactly once, in every order of the answers?
Read self_audit's order of the rules and what each closes for the next (denials_closed, second_denied, first_denied, part_answered). (b) Lines
an item holds (_line_held, _item_index, _live): a line that was held or listed before this diff and is now read as something else, so that its
item no longer holds it, or the reverse. (c) Both hosts: the compact image has no indexes on remarks and adjustments; every query here must be one pass
or keyed (EXPLAIN QUERY PLAN on a store of your own with tens of thousands of lines; time it against ${BASE}), and run on SQLite 3.40 (no newer
function, no outer table named inside a subquery's ORDER BY). (d) Empty and odd stores: no remarks table, no EMA ledger, a line with no
date, no payer name. (e) The guide and the row's words: every rule said once, in plain English, no em dashes, true to the code; the docstrings
too. (f) The tests: undo five rules of your choice in a copy and see a test fail for each.`,
}
phase('Review')
const r = await parallel(Object.keys(LENS).map(k => () => agent(COMMON(k) + '\n' + LENS[k], { label: `review:${k}`, phase: 'Review', isolation: 'worktree', schema: SCHEMA })))
return { money: r[0], whole: r[1] }
