export const meta = {
  name: 'branch-review',
  description: 'Independent review of the self-audit commits on the branch: find by area, verify each finding with a test, then a completeness critic',
  phases: [
    { title: 'Find', detail: 'one skeptical reader per area of commits' },
    { title: 'Verify', detail: 'one verifier per high or medium finding: an invented-data test that proves or refutes it' },
    { title: 'Critic', detail: 'what the review did not cover' },
  ],
}

// FOR A NEW SESSION (the review of the merged branch, step 5 of the progress file's "Resume here"): edit HEAD (the
// merged head, a commit in the session's own repository, which every reviewer's worktree is made from), OUT (a folder
// in your scratchpad, never the repository) and AREAS below (each area's commits on the merged branch, by hash, and
// what they change). The values here are those of the review of 9 and 10 Dec. CTX also tells the readers which files
// hold the code under review: keep it true. The critic's sentence on the two earlier areas' findings (search for
// review_findings_holdings) says round 1's builders fixed them: keep it true as well.
const MAIN = '92ec0681e6297207ffc751ef5fba700ac3395486'
const HEAD = 'd785ca3bacaf9e509e744cd7e51fa00e27bdf0b0'
const OUT = '/tmp/claude-0/s/301116028638/scratchpad/review'
const TESTCMD = "UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_)' | sed 's/^/-u /' | tr '\\n' ' '); env $UNSET python3 -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed <files>"

const CTX = `
You review code for RemitWatch as an independent, skeptical reader. You are in your own fresh git worktree. FIRST run:
  git checkout -q --detach ${HEAD}
The commits under review are on the development branch, between main ${MAIN} and ${HEAD}. Never push, never change any
other checkout, never call the network. Do NOT read plans/progress/money-gaps.md, plans/progress/money-gaps/ or the newest
block of plans/HANDOFF.md: they are the authors' own notes, and this review must not be anchored on them. Read the code,
the diffs (git show <commit>), the tests and the docs.

WHAT THE CODE IS. remitwatch/selfcheck.py's weekly self-audit (self_audit, _cov_all, the _cov_* rules over class _Facts)
counts "money on the table": every 2025+ line with money still recoverable inside its payer's window, by kind (taken back,
denied, short paid, written off by EMA, never answered, never posted...), and whether the practice's lists hold it (an item
in Work now or Waiting, found by _item_index, _line_entries, _covered, _held_as, _line_held), a person decided it, or no item
holds it: a gap. It is the product's own measure of "95% of the recoverable money is on the lists", so it must be right in
both directions: a line wrongly taken out of the gap hides real money from the owner (a silent mistake, the worst kind); a
line wrongly counted sends people after money that is not there. Its rules are meant to be its own reading of the 835s and
EMA's reports, never a copy of detection's code, yet each must agree with what detection (remitwatch/detect.py) and the item
states (remitwatch/states.py) do for the same money. One commit (ce156973) changes states.py, which decides what the billers
see on both hosts.

THE RULES that matter most here (CLAUDE.md has them all): every dollar is accounted for; rules, not a model; a person's
decision is never overwritten by an automatic one; nothing is closed by EMA's claim status alone; patient data never in code,
tests, logs or messages; every caught exception logged (_caught in selfcheck.py); SQL runs on SQLite 3.40 (no unhex, concat,
string_agg, ORDER BY inside an aggregate, IF() and the like) and never names an outer table inside a subquery's ORDER BY; the
serverless compact store keeps only two indexes (ix_lines_claim, ix_claims_pcn), so a per-line lookup on any other column is a
full scan; tests use invented data and run on each store kind the code runs on (the "kind" fixture: file, compact, image).
The test command (run from your worktree): ${TESTCMD}
`

const FIND_SCHEMA = {
  type: 'object',
  properties: {
    area: { type: 'string' },
    findings: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          id: { type: 'string' },
          commit: { type: 'string' },
          file: { type: 'string' },
          line: { type: 'integer' },
          severity: { type: 'string', enum: ['high', 'medium', 'low'] },
          category: { type: 'string', enum: ['hides_money', 'counts_money_not_there', 'owner_rule', 'privacy', 'sql_compat', 'performance', 'test_quality', 'docs_mismatch', 'other'] },
          claim: { type: 'string' },
          failure_scenario: { type: 'string' },
          evidence: { type: 'string' },
          suggested_fix: { type: 'string' },
        },
        required: ['id', 'commit', 'file', 'line', 'severity', 'category', 'claim', 'failure_scenario', 'evidence', 'suggested_fix'],
      },
    },
    checks_run: { type: 'string' },
    notes: { type: 'string' },
  },
  required: ['area', 'findings', 'checks_run', 'notes'],
}

const VERIFY_SCHEMA = {
  type: 'object',
  properties: {
    id: { type: 'string' },
    verdict: { type: 'string', enum: ['confirmed', 'refuted', 'uncertain'] },
    severity: { type: 'string', enum: ['high', 'medium', 'low'] },
    reasons: { type: 'string' },
    test_file: { type: 'string' },
    test_output: { type: 'string' },
    fix: { type: 'string' },
  },
  required: ['id', 'verdict', 'severity', 'reasons', 'test_file', 'test_output', 'fix'],
}

const AREAS = [
  { name: 'holdings', commits: ['606fce7e', '6a84dde0', '3d8604cb', 'f30b6717', 'fc0b29cf', '17955c98', '99b3ec84'],
    focus: 'How the audit decides a line is held: the item index and its keys, an EMA-only item holding its EMA claim\'s lines, a person\'s decision on an item no longer raised, a stale EMA-only item a person decided, a code the owner never pursues, an owner\'s rate question or repricing request listing a short payment. Ask: can any of these hold a line no item truly covers, or a line of another service, payer turn, or claim? Can a decision about one thing be read as holding another?' },
  { name: 'takebacks', commits: ['ce156973', '347b67ee', 'a95a0068', '6518764e'],
    focus: 'Takebacks: ce156973 changes states.py (a takeback closed as paid again only on what came back after it): check it on both hosts and against every existing takeback test, and that a person\'s decision is never overwritten. The audit side: a takeback paid again off the 835s or moved to the patient, judged by the paying payer\'s usual amount, one payment at most, its worth the usual amount only when below the payment. Ask: can a later payment of another service, another payer or an earlier date settle a takeback? Can a real loss be read as paid?' },
  { name: 'denials_writeoffs', commits: ['7dbe2a51', '37795dc0', 'b0a0812e', '4e6fc6cf', 'e731bc59'],
    focus: 'Denials and EMA\'s automatic write-offs: G2211 and the post-op visit read as detection reads them, a copy of a service the payer already allowed is no denial, a denial a later answer settled between payment and the patient\'s share is no money (80% of the usual amount), EMA\'s write-offs reading their reasons (routine CO-42 and B6), the patient\'s share and a reversed charge. Ask: can a real, appealable denial or write-off be read as routine, settled or reversed when it is not? Is each threshold (80%, routine codes) the same one detection uses for the same money?' },
  { name: 'short_payments', commits: ['03b9ee4b', '6088df3a'],
    focus: 'Short payments: the allowed amount read beside the patient\'s share (AMT*B6 that repeats the payment), the rate capped at the charge, split pieces judged together, a shortfall made up since or shown paid in full by EMA left out, then each line read in its own plan and line of business (rate base, employer group, product type, contract class, the office state from the latest 837, a plan rate from 3 lines at a 2-in-3 share, the lower of the base and plan rates). Ask: can a plan rate from few lines hide a real underpayment? Can the made-up-since check credit money from another service? Are AUDIT_VERSION "4" and NEW_RULES_WORDS["4"] true to what can now count a line main did not? Performance on a large store (300k lines) and on the compact store.' },
]

phase('Find')
const RUN = (args && args.only) ? AREAS.filter(a => args.only.includes(a.name)) : AREAS
const reviewed = await pipeline(
  RUN,
  a => agent(`${CTX}
YOUR AREA: ${a.name}. Commits: ${a.commits.join(', ')} (read each with git show, then the code as it stands at ${HEAD}).
${a.focus}
For each commit: is it right by the money, both directions? Does it follow the owner's rules? Do its tests use invented data,
run on every store kind the code runs on, and fail without the change (try it: revert only the code of the commit in your
worktree, keep its tests, run them, then restore with git checkout)? SQL on SQLite 3.40? Any per-line lookup on an unindexed
column of the compact store? Every caught exception logged? Do the docs the commit changed (docs/OPERATIONS.md,
docs/TROUBLESHOOTING.md) say what the code does?
Report only real problems you can describe with a concrete failure scenario (inputs, state, wrong figure). Rank by money and
risk. An empty list is a fine answer if the area is right. Give each finding an id "${a.name}-1", "${a.name}-2"...`,
    { label: `find:${a.name}`, phase: 'Find', isolation: 'worktree', schema: FIND_SCHEMA }),
  (found, a) => {
    if (!found) return null
    const serious = (args && args.noVerify) ? [] : found.findings.filter(f => f.severity !== 'low')
    const minor = found.findings.filter(f => f.severity === 'low')
    if (minor.length) log(`${a.name}: ${minor.length} low finding(s) kept without a verifier: ${minor.map(f => f.id).join(', ')}`)
    return parallel(serious.map(f => () => agent(`${CTX}
Another reviewer claims a problem in commit ${f.commit} (area ${a.name}). Your job: PROVE or REFUTE it, as a skeptic.
Default to "refuted" if you cannot make it happen.

The claim (${f.id}, ${f.severity}, ${f.category}): ${f.claim}
Where: ${f.file}:${f.line}
Failure scenario: ${f.failure_scenario}
Their evidence: ${f.evidence}

Write a pytest test with invented data only (no real-looking names, ids, NPIs; use the fixtures' invented values: ZZ00T...
bills, TESTCARE HEALTH, OTHERPLAN HEALTH and the payers existing tests use; build on the helpers in tests/test_audit_money_rules.py,
tests/test_selfcheck.py and tests/test_audit_holdings.py, and the "kind" fixture where the store kind matters) that shows the
wrong figure at ${HEAD}. Save it as ${OUT}/${f.id}/test_${f.id.replace(/-/g, '_')}.py (create the folder; it imports from the
repository's tests package, so run it from your worktree with its path). Run it. Confirmed means the test fails at ${HEAD}
for the reason claimed AND the claimed behaviour is truly wrong by the money and the owner's rules (not just different from
what the reviewer expected). If confirmed, say the smallest fix and check it: apply it in your worktree, see your test pass
and the audit tests still pass, then put the fix's diff in "fix" (do not commit). Set severity to your own judgement.`,
      { label: `verify:${f.id}`, phase: 'Verify', isolation: 'worktree', schema: VERIFY_SCHEMA })))
      .then(verdicts => ({ area: a.name, found, verdicts: verdicts.filter(Boolean) }))
  },
)

phase('Critic')
const results = reviewed.filter(Boolean)
const critic = await agent(`${CTX}
Two earlier finders of this review (areas holdings and takebacks) left their findings in plans/progress/money-gaps/review/review_findings_holdings.json and review_findings_takebacks.json (in your worktree at ${HEAD}: read those two files of that folder, and no other). Round 1's builders fixed them on this branch (round1a.js): check that each fix is right and complete, as part of the review.
A review of the commits between ${MAIN} and ${HEAD} found and verified these (by area):
${JSON.stringify(results.map(r => ({ area: r.area, findings: r.found.findings.map(f => ({ id: f.id, commit: f.commit, severity: f.severity, claim: f.claim })), verdicts: r.verdicts.map(v => ({ id: v.id, verdict: v.verdict, severity: v.severity })) })), null, 1)}
You are the completeness critic. What did the review NOT check that could still be wrong in these commits? For example:
interactions between commits (a line held by one rule and counted by another; one line in two kinds), _one_per_kind and the
payer's turn, the audit's totals reconciling across kinds, AUDIT_VERSION and NEW_RULES_WORDS, the docs against the code,
both store kinds and the image, SQLite 3.40, run time on a large store. Check the most likely gaps yourself (read the code,
run what you need), and report each real problem as a finding with a concrete failure scenario; give ids "critic-1"...`,
  { label: 'critic', phase: 'Critic', isolation: 'worktree', schema: FIND_SCHEMA })

return { results, critic }