export const meta = {
  name: 'review-fixes',
  description: 'Fix what the independent review found in the branch commits (holdings, the takeback state), test first, each fix reviewed',
  phases: [
    { title: 'Fix', detail: 'one agent per area: failing test from each finding first, then the smallest fix, break checks' },
    { title: 'Review', detail: 'an independent reviewer per area tries to refute each fix on the branch head' },
  ],
}

const S = '/tmp/claude-0/s/301116028638/scratchpad'
const PATCHES = `${S}/patches`
const HEAD = 'd785ca3bacaf9e509e744cd7e51fa00e27bdf0b0'
const TESTCMD = "UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_)' | sed 's/^/-u /' | tr '\\n' ' '); env $UNSET python3 -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed <files>"

const AREAS = [
  { name: 'review_holdings', file: `${S}/sp17/review_findings_holdings.json`, ids: 'holdings-1, holdings-2 and holdings-3',
    code: 'selfcheck.py: _item_index (both passes, the G2211 pass, _rate_index), WHOLE_CLAIM_HELD, _key_entries, _line_entries, _line_held, _hold_owner_codes, _decided, and the rules that read them (_cov_takebacks, _cov_auto_writeoffs, _cov_denials, _second_denials, _cov_unanswered)',
    guard: 'The commits these findings are about (606fce7e, 6a84dde0, f30b6717, fc0b29cf, 17955c98) each had a purpose, pinned by their tests in tests/test_audit_holdings.py, tests/test_audit_holdings_ema.py and tests/test_audit_money_rules.py: a whole-claim item holds the lines of the services it pursues; a person\'s decision on an item no longer raised still holds the line the decision was about; a stale EMA-only item a person decided holds the lines it lists; a code the owner never pursues is held by that decision. Every one of those tests must still pass unchanged: narrow the holdings, never remove them. Detection\'s own reading is the guide: CLAIM_DENIED_UNPAID\'s evidence lists the services it pursues (detect.py, the unpaid list, with the owner\'s codes under not_pursued; archive_rules.listed_codes reads it); a new item is a new matter and never takes an earlier Sent, Paid or Let go (detect.save).',
    testfile: 'tests/test_audit_review_holdings.py' },
  { name: 'review_states', file: `${S}/sp17/review_findings_takebacks.json`, ids: 'takebacks-4 only (the others are another agent\'s)',
    code: 'remitwatch/states.py: the TAKEBACK branch of _decide and its EMA gathering (the postings with in_835 and trace_key), changed by commit ce156973 ("A takeback is closed as paid again only on what came back after it")',
    guard: 'ce156973\'s purpose, pinned by its tests in tests/test_taken_back_states.py: a takeback is closed as paid again only on money that came back after it, never on the payment it took back. Its tests must still pass unchanged. states.py decides what the billers see on both hosts: your tests run on the file store and the compact store as tests/test_taken_back_states.py does, and on the image where that file\'s helpers allow; a person\'s decision is never overwritten (the TAKEBACK rule runs after the person-status checks in _decide). Run every test file that names the functions you change (grep), tests/test_taken_back_states.py, and the audit test files.',
    testfile: 'tests/test_taken_back_late_posting.py' },
]

const CTX = a => `
You fix problems an independent review found in commits on RemitWatch's development branch (CLAUDE.md is the project's rules:
follow them exactly). You are in a fresh git worktree. FIRST run: git checkout -q -b fix-${a.name} ${HEAD}
(the branch head). Work only there: never push, never change another checkout, no network. Other agents change other parts of
the same code at the same time.

THE FINDINGS: ${a.ids}, in ${a.file} (JSON: claim, failure_scenario, evidence, suggested_fix). The code: ${a.code}.
What the code is for: remitwatch/selfcheck.py's weekly self-audit counts "money on the table" (every 2025+ line with money
still recoverable in its window) and whether the lists hold it (an item in Work now or Waiting), a person decided it, or no
item holds it (a gap). It is the product's measure of "95% of the recoverable money is on the lists", so a line wrongly held
hides money from the owner (a silent mistake, the worst kind), and a line wrongly counted sends people after money that is
not there. remitwatch/states.py decides each item's state (what the billers see).

GUARD: ${a.guard}

FOR EACH FINDING:
1. Treat it as a claim to test, not a fact. Write the failing test FIRST from its scenario, invented data only (ZZ00T...
   bills, TESTCARE HEALTH, OTHERPLAN HEALTH and the payers the existing tests use; never a real-looking name, a 10-digit
   number, a real claim id or check number), in ${a.testfile} (new file; import helpers and the "kind" fixture from
   tests.test_audit_money_rules, tests.test_selfcheck, tests.test_audit_holdings or tests.test_taken_back_states; a fixture
   must be imported into your module to be used). See it fail for the reason claimed. If it cannot fail, or the behaviour is
   right by the money and the owner's rules, do not change the code: say why.
2. The smallest fix that follows the rule, a comment that says why, the docstring updated in plain words. SQL on SQLite 3.40;
   no outer table inside a subquery's ORDER BY; no per-line lookup on an unindexed column of the compact store (only
   ix_lines_claim and ix_claims_pcn are kept there); every caught exception logged (_caught in selfcheck.py, runlog.caught
   elsewhere); never a value read from a file in a message.
3. Break each part of the fix on purpose (copy the file first), see its test fail, restore, check with cmp.
4. Run the test files of the code you changed (grep -l for the functions; for selfcheck every file naming self_audit, _cov_,
   short_payments, SHORT_PAY or AUDIT_VERSION) and tests/test_docs.py: all pass, only the private-word scan skipped.
   The command: ${TESTCMD}
5. One commit per finding (or per pair sharing one change), house style (plain English, no em dashes: what the rule now does
   and the finding id), ending with exactly:
   Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
   Claude-Session: https://claude.ai/code/session_018uFtDwrMPzNudddATuXExN
   Never a model's name or id anywhere else. Never edit docs or plans/ (return the doc sentence instead); never change
   AUDIT_VERSION or NEW_RULES_WORDS (say if a fix can count a line the branch does not count today).
WHEN DONE: rm -rf ${PATCHES}/${a.name} && git format-patch ${HEAD}..HEAD -o ${PATCHES}/${a.name}/ ; return the result.`

const FIX_SCHEMA = {
  type: 'object',
  properties: {
    area: { type: 'string' },
    head_commit: { type: 'string' },
    items: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          id: { type: 'string' },
          status: { type: 'string', enum: ['fixed', 'partly_fixed', 'refuted', 'not_fixed'] },
          commits: { type: 'array', items: { type: 'string' } },
          tests: { type: 'array', items: { type: 'string' } },
          break_checks: { type: 'array', items: { type: 'string' } },
          adds_lines: { type: 'boolean' },
          doc_sentence: { type: 'string' },
          notes: { type: 'string' },
        },
        required: ['id', 'status', 'commits', 'tests', 'break_checks', 'adds_lines', 'doc_sentence', 'notes'],
      },
    },
    test_runs: { type: 'array', items: { type: 'string' } },
    notes: { type: 'string' },
  },
  required: ['area', 'head_commit', 'items', 'test_runs', 'notes'],
}

const REVIEW_SCHEMA = {
  type: 'object',
  properties: {
    area: { type: 'string' },
    verdicts: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          commit: { type: 'string' },
          id: { type: 'string' },
          verdict: { type: 'string', enum: ['accept', 'fix_needed', 'reject'] },
          reasons: { type: 'string' },
          checks_run: { type: 'string' },
        },
        required: ['commit', 'id', 'verdict', 'reasons', 'checks_run'],
      },
    },
    notes: { type: 'string' },
  },
  required: ['area', 'verdicts', 'notes'],
}

phase('Fix')
const results = await pipeline(
  AREAS,
  a => agent(CTX(a), { label: `fix:${a.name}`, phase: 'Fix', isolation: 'worktree', schema: FIX_SCHEMA }),
  (fixed, a) => {
    if (!fixed) return null
    const commits = fixed.items.flatMap(i => i.commits || [])
    if (!commits.length) return { fixed, review: null }
    return agent(`You review fixes another agent made to RemitWatch (CLAUDE.md is the project's rules). You are in a fresh git
worktree. FIRST run: git checkout -q --detach ${HEAD}, then apply the fixes: git am -3 ${PATCHES}/${a.name}/*.patch (or
cherry-pick the hashes ${commits.join(', ')}, head ${fixed.head_commit}). Never push, never change another checkout, no network.

The findings they answer: ${a.ids}, in ${a.file}. The guard they had to keep: ${a.guard}
What the fixer says it did:
${JSON.stringify(fixed.items, null, 1)}

Try to REFUTE each fix, as a skeptic: does it release every line the finding showed wrongly held (or wrongly decided), and
does it keep held every line the original commits meant to hold? Think of the cases between: a whole-claim item whose
evidence lists no service; two whole-claim items on one bill; a decision made on the same day as the later answer; a stale
item beside a current item of another kind; EMA-only lines keyed link:<n>; the 835's late posting in EMA on another day than
the repayment. Write a test for any case you doubt and run it. Revert only each fix's code (keep its tests): its tests must
fail; restore. SQL 3.40, no per-line scan on the compact store, every caught exception logged, invented data only. Run the
audit test files and the files the fix touched on the final head: ${TESTCMD}
Verdict per commit: accept, fix_needed (exactly what to change) or reject (why).`,
      { label: `review:${a.name}`, phase: 'Review', isolation: 'worktree', schema: REVIEW_SCHEMA })
      .then(review => ({ fixed, review }))
  },
)
return results