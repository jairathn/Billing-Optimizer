export const meta = {
  name: 'release-review',
  description: 'Release 1: a fresh, unanchored review of everything between main and the release head, by area, each serious finding proved or refuted by a test, then a completeness critic',
  phases: [
    { title: 'Find', detail: 'one skeptical reader per area of the release' },
    { title: 'Verify', detail: 'one verifier per high or medium finding: an invented-data test that proves or refutes it' },
    { title: 'Critic', detail: 'what the review did not cover, across areas' },
  ],
}
// args: { main, head, out, areas: [{ name, refs, focus }] }
const MAIN = args.main
const HEAD = args.head
const OUT = args.out
const UNSET = "UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_|CRON_)' | sed 's/^/-u /' | tr '\\n' ' ')"
const TESTCMD = `${UNSET}; env $UNSET <python> -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed <files>`

const CTX = `
You review code for RemitWatch (CLAUDE.md is the project's rules: read it) as an independent, skeptical reader, before its
release 1 goes to main and both live sites. You are in your own fresh git worktree. FIRST run:
  git checkout -q --detach ${HEAD}
The release is everything between main ${MAIN} and ${HEAD} (git log --first-parent --oneline ${MAIN}..${HEAD}; each
"Merge ..." commit brings in one reviewed branch: git log --oneline <merge>^1..<merge>^2 lists its commits, git diff
<merge>^1 <merge> shows what it changed). Every branch and every merge was reviewed on its own; your job is a fresh read of
the whole as it stands at ${HEAD}, where the branches now meet. Never push, commit nothing, never change another checkout,
never call the network. Do NOT read plans/progress/ or the newest block of plans/HANDOFF.md: they are the authors' own notes,
and this review must not be anchored on them. Read the code, the diffs, the tests and the docs.

WHAT RELEASE 1 IS. On 11 Dec a judge read checked 162 sampled items of the billers' Work now list against every raw row of a
private copy of the practice's data, and 56 were wrong: already worked, answered or settled; paid by the patient or a second
payer; not owed; or with the wrong next step, amount or date. The release's list fixes make the rules give the judge's answer
(branches list/states, list/story, list/amounts, list/unposted, list/patient, list/prows, and the Work rows fix). Beside them,
the weekly self-audit (remitwatch/selfcheck.py: self_audit, _cov_all and the _cov_* rules) that measures "95% of the
recoverable money is on the lists" was fixed in both directions (holdings, takebacks, write-offs, short payments, step 5's
denials EMA wrote off). The owner's bar is "95 and 95": at least 95% of what the lists show truly needs work, and at least
95% of the money still recoverable is on the lists. A silent mistake is the worst kind: an item that needs work dropped,
hidden or closed hides money; an item listed that is not owed, or with a wrong amount, step or date, wastes a biller's time
and erodes trust. Both directions matter.

THE RULES that bite here (CLAUDE.md has them all): states.py is the one place an item's state is decided; a person's decision
is never overwritten by an automatic one; nothing is closed by EMA's claim status alone; an automatic closure keeps its proof
rows and a decision log entry; when the rules cannot be sure the item says so ("check first") instead of guessing; the list
row, the drawer, the export and Ask must agree on an item's amount, step and date; every caught exception is logged
(runlog.caught); patient data never in code, tests, logs or messages, and tests use invented data; SQL runs on SQLite 3.40 (no
unhex, concat, string_agg, ORDER BY inside an aggregate, IF() and the like) and never names an outer table inside a
subquery's ORDER BY (3.45); the serverless compact store keeps only the indexes cloud.py builds, so a per-line lookup on any
other column is a full scan, and a run has 300 s; tests run on each store kind the code runs on (the "kind" fixture: file,
compact, image); pages and docs in plain English, no em dashes.
The test command (run from your worktree, in groups of at most 8 files: other agents and a whole-suite run share this 4-CPU
machine, so never run the whole suite): ${TESTCMD}, with python3 (3.13, SQLite 3.53), /root/rw-envs/py312/bin/python (3.12,
SQLite 3.45) or /root/rw-envs/py311/bin/python (3.11.1, SQLite 3.40; tests that serialize a store image fail there only for
want of Connection.serialize, which is allowed).
Scratch files only under ${OUT}/ (outside the repository).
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
          category: { type: 'string', enum: ['hides_money', 'lists_money_not_owed', 'wrong_amount_step_or_date', 'owner_rule', 'privacy', 'sql_compat', 'performance', 'hosts_differ', 'test_quality', 'docs_mismatch', 'other'] },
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
    on_main_too: { type: 'boolean' },
    reasons: { type: 'string' },
    test_file: { type: 'string' },
    test_output: { type: 'string' },
    fix: { type: 'string' },
  },
  required: ['id', 'verdict', 'severity', 'on_main_too', 'reasons', 'test_file', 'test_output', 'fix'],
}

const SEV = `Severity: high = wrong money on the list or in the audit, an item that needs work dropped, hidden or closed, a person's
decision overwritten, a privacy break, or a crash of the cycle on either host; medium = a case a practice will meet that the
release gets wrong (a wrong step, amount or date on a listed item; the hosts disagreeing; a SQL or time limit broken); low =
wording, docs, test gaps. Say whether the same fault is on main ${MAIN} too (a fault the release did not add or make worse is
still worth reporting, marked so).`

phase('Find')
const reviewed = await pipeline(
  args.areas,
  a => agent(`${CTX}
YOUR AREA: ${a.name}. ${a.refs}
${a.focus}
For each change in your area: is it right by the money, both directions? Does it follow the owner's rules? Where it meets
another branch's change to the same function or rule, do the two agree at ${HEAD}? Do its tests use invented data, run on
every store kind the code runs on, and fail without the change (try one or two: revert only the code in your worktree, keep
the tests, run them, restore with git checkout)? SQL on SQLite 3.40 and 3.45? Any per-line lookup on an unindexed column of
the compact store? Every caught exception logged? Do the docs (docs/OPERATIONS.md, docs/TROUBLESHOOTING.md, ARCHITECTURE.md,
README.md) say what the code does?
Report only real problems you can describe with a concrete failure scenario (invented inputs, state, the wrong figure, step or
date a biller would see). Rank by money and risk. An empty list is a fine answer if the area is right. ${SEV}
Give each finding an id "${a.name}-1", "${a.name}-2"...`,
    { label: `find:${a.name}`, phase: 'Find', isolation: 'worktree', schema: FIND_SCHEMA }),
  (found, a) => {
    if (!found) return null
    const serious = found.findings.filter(f => f.severity !== 'low')
    const minor = found.findings.filter(f => f.severity === 'low')
    if (minor.length) log(`${a.name}: ${minor.length} low finding(s) kept without a verifier: ${minor.map(f => f.id).join(', ')}`)
    return parallel(serious.map(f => () => agent(`${CTX}
Another reviewer claims a problem in the release (area ${a.name}, commit ${f.commit}). Your job: PROVE or REFUTE it, as a
skeptic. Default to "refuted" if you cannot make it happen.

The claim (${f.id}, ${f.severity}, ${f.category}): ${f.claim}
Where: ${f.file}:${f.line}
Failure scenario: ${f.failure_scenario}
Their evidence: ${f.evidence}

Write a pytest test with invented data only (no real-looking names, ids, NPIs; build on the helpers and fixtures the tests next
to the code use, and the "kind" fixture where the store kind matters) that shows the wrong figure, step or date at ${HEAD}.
Save it as ${OUT}/${f.id}/test_${f.id.replace(/-/g, '_')}.py (create the folder; it imports from the repository's tests
package, so run it from your worktree with its path). Run it. Confirmed means the test fails at ${HEAD} for the reason claimed
AND the behaviour is truly wrong by the money and the owner's rules (not just different from what the reviewer expected).
Then check out ${MAIN} in your worktree (git checkout -q --detach ${MAIN}), run the same test where it applies, and say whether
the fault is on main too; go back to ${HEAD}. If confirmed, say the smallest fix and check it: apply it in your worktree at
${HEAD}, see your test pass and the tests next to the code still pass, then put the fix's diff in "fix" (do not commit). Set
severity to your own judgement. ${SEV}`,
      { label: `verify:${f.id}`, phase: 'Verify', isolation: 'worktree', schema: VERIFY_SCHEMA })))
      .then(verdicts => ({ area: a.name, found, verdicts: verdicts.filter(Boolean) }))
  },
)

phase('Critic')
const results = reviewed.filter(Boolean)
const critic = args.noCritic ? null : await agent(`${CTX}
A review of the release between ${MAIN} and ${HEAD}, by area, found and verified these:
${JSON.stringify(results.map(r => ({ area: r.area, findings: r.found.findings.map(f => ({ id: f.id, commit: f.commit, severity: f.severity, claim: f.claim })), verdicts: r.verdicts.map(v => ({ id: v.id, verdict: v.verdict, severity: v.severity, on_main_too: v.on_main_too })) })), null, 1)}
The areas were: ${JSON.stringify(args.areas.map(a => a.name))}.
You are the completeness critic. What did the review NOT check that could still be wrong at ${HEAD}? For example: where two
branches' rules meet on one item (a state rule of one branch and a size or step of another; an item two rules both claim; the
order of DECIDE_RULES, CHECK_RULES and COPY_BLIND_RULES), the list row against the drawer, the export and Ask for the same
item, the weekly audit against what detection and the states now do, a person's decision, the decision log and proof rows of
every new automatic closure, both hosts (the compact image's indexes, the cycle's 300 s, the dashboard's copy), SQLite 3.40,
the pages (remitwatch/static; node tests/calc_model_check.js and node tests/lab_review_check.js), the docs against the code.
Check the most likely gaps yourself (read the code, run what you need), and report each real problem as a finding with a
concrete failure scenario; give ids "critic-1"... ${SEV}`,
  { label: 'critic', phase: 'Critic', isolation: 'worktree', schema: FIND_SCHEMA })

const open = [
  ...results.flatMap(r => r.verdicts.filter(v => v.verdict !== 'refuted' && v.severity !== 'low').map(v => `${v.id} ${v.verdict} ${v.severity}${v.on_main_too ? ' (on main too)' : ''}`)),
  ...((critic && critic.findings) || []).filter(f => f.severity !== 'low').map(f => `${f.id} unverified ${f.severity}`),
]
log(`release review of ${HEAD}: ${open.length} high or medium not refuted: ${open.join('; ') || 'none'}`)
return { head: HEAD, results, critic, open }
