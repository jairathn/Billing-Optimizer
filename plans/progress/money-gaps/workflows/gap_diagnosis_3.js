export const meta = {
  name: 'gap-diagnosis-3',
  description: 'Verify the write-off, never-answered and never-posted gap mechanisms at the branch head, map and verify the second payer and open balance, then a critic',
  phases: [
    { title: 'Map', detail: 'second payer and open balance: a reader maps every way a line lands on no list' },
    { title: 'Reproduce', detail: 'one verifier per kind: invented-data runs that prove or refute each mechanism at the head' },
    { title: 'Critic', detail: 'what is missing, ranked by money, and which fixes are safe to build now' },
  ],
}

const D = '/tmp/claude-0/s/301116028638/scratchpad/diag3'
const HEAD = `${D}/head`

const CTX = `
You are working on RemitWatch. READ THE CODE IN ${HEAD}: a detached git worktree of the development branch
claude/serene-rubin-kr4sui at 0c2e56d2 (main 92ec068 plus 13 fixes to the weekly self-audit and one state rule).
CLAUDE.md is the project's rules. plans/progress/money-gaps.md (in ${HEAD}) describes the 13 fixes, the catalog of gap
mechanisms found so far and the owner's open questions: read it first. NEVER change ${HEAD}, and never read or change
/home/user/Billing-Optimizer or /tmp/claude-0/s/301116028638/scratchpad/work (another session is editing them).

THE QUESTION. The weekly self-audit (remitwatch/selfcheck.py) counts "money on the table": every 2025+ line with money still
recoverable inside its window. Its rules are its own (an independent check written from answer keys), never detection's code.
- self_audit (line 5096) calls _cov_all (6040), which runs the _cov_* rules over class _Facts (5830): the temp table
  temp.sc_svc built from the store's 835 tables, and facts.ema: EMA's lines keyed (bill, svc, code).
- _item_index (4812) indexes the store's items (findings) by (bill_of(patient_control_number), service_date[:10], code) and
  several other keys (bill, whole, payment, credit_link, fee, g2211, rate). _line_entries (5007), _line_held (5045),
  _hold_owner_codes (5051), _covered (5073) and _held_as (5086) decide how a line is held: 'listed' when an item on it is
  work_now or waiting and open; 'reason' when a person's or the owner's decision holds it; otherwise the line is a GAP ("on
  no list"), and _held_as names how (no_item, or the automatic state of the item RemitWatch set aside by itself).
- Measured on the private copy of the 24 Nov data on 8 Dec, BEFORE the 13 fixes, lines on no list by kind:
  auto_written_off_appealable 669 lines $8,757; unanswered_in_filing_limit 319 lines $7,506; era_payment_not_posted 75 lines
  $6,263; secondary_not_billed 45 lines $1,729; open_balance_in_window 35 lines $793. The first 95 (lines with money that have
  an item) stood at 51%.
- A gap can be (a) the audit overcounting (the money is not recoverable, already came back, or is held under a key the index
  cannot match), (b) detection missing recoverable money no rule lists, (c) a state rule closing a listed item by itself (then
  say which of audit and detection is right, by the money), or (d) a question only the owner can answer (never invent an
  owner decision: say what the code does until answered). Precedent: the audit once counted $74,853 as never posted that EMA
  had posted to other lines of the right check (an audit artifact, fixed in the audit).

THE CODE. Detection: remitwatch/detect.py, class Detector: run (17487) gives the order of passes; run_claim_rules (8478);
_answer_days_837 (9017); _secondary_names (9588); run_ema_open_claims (9668); price_unanswered_lines (10304); _emit_open_claim
(10608); _open_claim_dates (10952); run_837_open_claims (11009); run_ema_denials (14831); run_ema_unposted (15134);
run_ema_writeoffs (15161); run_secondary_not_billed (15568); run_credit_balances (15790); run_aggregate_rules (16654); save
(17025). The audit: _cov_denials (6081), _cov_auto_writeoffs (6268), _cov_unanswered (6401), _cov_unposted (6438),
_bill_postings (6671), _cov_secondary (7056), _second_end (7142). Item states: remitwatch/states.py (_decide). Also
archive_rules.py, ema_checks.py, ema_reports.py, stakes.py, flags.py, codes.py, settled.py, story.py. Grep for exact lines.

PRIVACY. This container holds no private data, only invented data. Never write a real-looking name, member id, claim id or
check number; invented test ids look like ZZ00T0001C001 (see tests/test_audit_money_rules.py, tests/test_audit_holdings.py).
`

const MAP_SCHEMA = {
  type: 'object',
  properties: {
    kind: { type: 'string' },
    audit_rule_summary: { type: 'string', description: 'exactly what the audit counts for this kind, with file:line' },
    detection_paths: { type: 'array', items: { type: 'object', properties: { name: { type: 'string' }, where: { type: 'string' }, lists: { type: 'string' } }, required: ['name', 'where', 'lists'] } },
    mechanisms: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          id: { type: 'string', description: 'SB1, SB2, ... for the second payer; OB1, OB2, ... for the open balance (crossover)' },
          title: { type: 'string' },
          klass: { type: 'string', enum: ['audit_overcounts', 'detection_misses', 'state_closes', 'key_mismatch', 'owner_question', 'other'] },
          held_as: { type: 'string' },
          audit_path: { type: 'string' },
          detection_path: { type: 'string' },
          money_truth: { type: 'string' },
          scenario: { type: 'string', description: 'the exact invented 835, EMA and 837 rows that reproduce it' },
          probe: { type: 'string', description: 'an aggregate-only query that would size it on the private copy' },
          proposed_fix: { type: 'string' },
          confidence: { type: 'string', enum: ['high', 'medium', 'low'] },
        },
        required: ['id', 'title', 'klass', 'held_as', 'audit_path', 'detection_path', 'money_truth', 'scenario', 'probe', 'proposed_fix', 'confidence'],
      },
    },
    unsized: { type: 'string' },
    notes: { type: 'string' },
  },
  required: ['kind', 'audit_rule_summary', 'detection_paths', 'mechanisms', 'unsized', 'notes'],
}

const VERIFY_SCHEMA = {
  type: 'object',
  properties: {
    kind: { type: 'string' },
    how_detection_was_run: { type: 'string' },
    results: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          id: { type: 'string' },
          still_applies_at_head: { type: 'string', description: 'yes, or no with the commit of the 13 that removed it, or partly' },
          reproduced: { type: 'string', enum: ['yes', 'no', 'partly', 'not_tested'] },
          klass_confirmed: { type: 'string' },
          observed: { type: 'string', description: 'what the run showed: the audit line (category, cents, sized, held_as), the items detection made (signal, work_state, state_rule)' },
          refuted_or_caveat: { type: 'string' },
          fix: { type: 'string', description: 'for a confirmed mechanism: the exact change (file, function, condition) and which side changes (audit, detection, states); for an owner question, the question in plain words' },
          fix_risk: { type: 'string', description: 'what the change could break or hide (real money it could stop counting), and the test that guards it' },
          test_file: { type: 'string' },
          test_name: { type: 'string' },
        },
        required: ['id', 'still_applies_at_head', 'reproduced', 'klass_confirmed', 'observed', 'refuted_or_caveat', 'fix', 'fix_risk', 'test_file', 'test_name'],
      },
    },
    other_findings: { type: 'string' },
  },
  required: ['kind', 'how_detection_was_run', 'results', 'other_findings'],
}

const KINDS = [
  { key: 'writeoffs', cat: 'auto_written_off_appealable', ids: 'AW', map: 'map_auto_written_off_appealable.json',
    note: 'AW1 (G2211 and 99024) is built (37795dc0): verify AW2 to AW10. AW3 is an owner question: state it, do not fix it.' },
  { key: 'unanswered', cat: 'unanswered_in_filing_limit', ids: 'NA', map: 'map_unanswered_in_filing_limit.json',
    note: 'NA8 is an owner question: state it, do not fix it.' },
  { key: 'unposted', cat: 'era_payment_not_posted', ids: 'NP', map: 'map_era_payment_not_posted.json', note: '' },
  { key: 'second_payer', cat: 'secondary_not_billed and open_balance_in_window', ids: 'SB/OB', map: null,
    note: `The audit's rule is _cov_secondary (selfcheck.py 7056): an EMA line whose primary paid more than 30 days ago (in EMA,
or in an 835 on a check EMA never posted), a second payer on file (not Medicaid by name or group), no answer from another payer
(EMA's payment rows by role, ema_line_reasons, the 835s with status 2, 3, 20, 21 or another group's payment), a balance left
(or CO/OA-209 money), inside the second payer's filing limit (_second_end 7142); worth the share the 835s left to a next payer
(PR 1-3 and 209), up to EMA's balance, else EMA's balance (basis 'ema'); a crossover (status 19) with no answer after 45 days
is open_balance_in_window. Held ONLY by the line's own items. Detection's side: run_secondary_not_billed (detect.py 15568) and
its SECONDARY_NOT_BILLED emits (one item per line? keyed by which line_key, code, bill?), _secondary_names (9588), the crossover
rules (status 19), and the states that close these items (forwarded, forwarded_late, snb_past_limit, the second payer's window).
Examine at least: an item keyed by one line or code holding a claim of several lines; a second payer EMA names that is not a
real second payer (an old policy, the same payer's other product, a supplement that crossed over automatically); a second payer
that answered under another claim id or bill; the patient's share EMA moved to the patient after the primary; deductible and
coinsurance a supplement covers; Medicaid as second payer by a name the rule misses; the 45-day crossover wait against
detection's; lines whose balance EMA wrote off (209 money).` },
]

function mapPrompt(k) {
  return `${CTX}
YOUR TASK (read only; scratch notes may go in ${D}/${k.key}/notes/). Kind: ${k.cat}. Enumerate EVERY mechanism by which a line
can land in this kind's gap list (on no list), by reading the audit's rule and every detection and state path that could hold
such money. Be exhaustive and concrete: each mechanism names the code on both sides (file:line), says which side is right by
the money (the remittances, EMA's postings and the owner's rules in CLAUDE.md), gives an exact invented scenario that
reproduces it, and an aggregate-only probe that would size it on the private copy. Number them SB1, SB2, ... (second payer) and
OB1, OB2, ... (open balance). Order them by the money you expect each to hold. Say which gap lines are unsized (no usual
payment) and whether that money is recoverable.
${k.note}`
}

function verifyPrompt(k, mapped) {
  const tree = `${D}/${k.key}/tree`
  const from = k.map
    ? `An earlier reader mapped this kind's mechanisms at commit 6a84dde0, before 11 of the 13 fixes: read its map at
${HEAD}/plans/progress/money-gaps/readers/${k.map} (JSON: mechanisms with id, scenario, paths, proposed fix). ${k.note}`
    : `A reader mapped this kind's mechanisms (JSON below).`
  return `${CTX}
YOUR TASK: verify, with invented data, each mechanism for the kind ${k.cat}, and try to REFUTE each claim: a mechanism is
confirmed only when a run shows it. ${from}
For each mechanism, first say whether it still applies at the head (one of the 13 fixes may have removed it: name the commit),
then reproduce it. Work ONLY in ${tree}: a detached git worktree of the head made for you. Write scratch tests there under tests/
(for example tests/test_scratch_gapdiag_${k.key}.py), run them from ${tree}, and NEVER commit, push, or change any other
checkout. When done, copy each test file to ${D}/${k.key}/ and give that path.

How: build the scenario on a store with the builders of tests/test_selfcheck.py, tests/test_audit_money_rules.py and
tests/test_audit_holdings.py (Kind, remit, add_item, ema_line, payment, usual, denial, check, ema_check), and for an end-to-end
run with EMA's reports, tests/test_audit_holdings_ema.py (it uses tests/test_ema_wiring.py's fixtures). Where the claim is about
detection or a state rule, run the real detection on the store (grep tests/ for "Detector(" to see how), so the items and their
work_state and state_rule come from the code, never from add_item. Then run selfcheck.self_audit(conn, today=..., force=True) and
read the audit's lines (selfcheck_audit_items: list, key, category, cents, finding_id) and the summary's gaps_by_holding. Run the
file store at least; add the compact store where cheap. Run tests with:
env -u ANTHROPIC_BASE_URL python3 -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed <file>
Keep runs small (a few lines of invented data); never run the whole suite.

For each confirmed mechanism, give the exact fix (file, function, condition; audit, detection or states) and its risk: real
money the change could stop counting, and the test that guards against that. Also report any other way a line landed on no
list that you saw while doing this.
${mapped ? '\nThe mechanisms (JSON from the reader):\n' + JSON.stringify(mapped, null, 1) : ''}`
}

const results = await pipeline(
  KINDS,
  (k) => k.map ? Promise.resolve({ fromFile: true }) : agent(mapPrompt(k), { label: `map:${k.key}`, phase: 'Map', schema: MAP_SCHEMA }),
  (mapped, k) => mapped ? agent(verifyPrompt(k, mapped.fromFile ? null : mapped), { label: `reproduce:${k.key}`, phase: 'Reproduce', schema: VERIFY_SCHEMA })
    .then(v => ({ kind: k.key, mapped: mapped.fromFile ? `readers/${k.map}` : mapped, verified: v })) : null,
)

const done = results.filter(Boolean)
log(`verified: ${done.map(d => d.kind + ' ' + ((d.verified && d.verified.results) || []).length + ' mechanisms').join(', ')}`)
const missing = KINDS.filter(k => !done.find(d => d.kind === k.key)).map(k => k.key)
if (missing.length) log(`NOT verified (agent failed): ${missing.join(', ')}`)

phase('Critic')
const critic = await agent(`${CTX}
YOUR TASK: a completeness critic. Below are, for four gap kinds, the verifiers' runs of each mechanism (the write-offs, never
answered and never posted maps are in ${HEAD}/plans/progress/money-gaps/readers/; the second payer's map is inline). Read the code
yourself where needed (read only). Say what is missing: mechanisms not considered, code paths not read, claims accepted without a
run, classes that look wrong by the money, places where the audit and detection disagree on a fact neither checks (windows, payer
groups, the bill a service belongs to, units, the usual amount). Then rank all confirmed mechanisms by the money you expect each to
hold on a real dermatology practice's data, and say which fixes are safe to build now on invented data alone (the audit is plainly
wrong, or a rule is plainly missing) and which need the private measure or the owner first.

${JSON.stringify(done, null, 1)}`, {
  label: 'critic', phase: 'Critic',
  schema: {
    type: 'object',
    properties: {
      missing: { type: 'array', items: { type: 'object', properties: { kind: { type: 'string' }, what: { type: 'string' }, where: { type: 'string' }, why_it_matters: { type: 'string' } }, required: ['kind', 'what', 'where', 'why_it_matters'] } },
      ranking: { type: 'array', items: { type: 'object', properties: { id: { type: 'string' }, expected_money: { type: 'string' }, build_now: { type: 'boolean' }, needs: { type: 'string' } }, required: ['id', 'expected_money', 'build_now', 'needs'] } },
      notes: { type: 'string' },
    },
    required: ['missing', 'ranking', 'notes'],
  },
})

return { kinds: done, critic }
