export const meta = {
  name: 'gap-diagnosis',
  description: 'Map and reproduce every way a line lands on no list for the three largest money-on-the-table gaps',
  phases: [
    { title: 'Map', detail: 'one reader per gap kind: audit rule vs detection and states' },
    { title: 'Reproduce', detail: 'one verifier per kind: invented-data tests that prove or refute each mechanism' },
    { title: 'Critic', detail: 'what the diagnosis missed, ranked by likely dollars' },
  ],
}

const SCRATCH = '/tmp/claude-0/s/301116028638/scratchpad/gapdiag'

const CTX = `
You are working on RemitWatch, in the repository at /home/user/Billing-Optimizer (branch claude/serene-rubin-kr4sui, the same
commit as main 92ec068). CLAUDE.md there is the project's rules; plans/HANDOFF.md's top "Now" block is the current state.

THE QUESTION. The weekly self-audit (remitwatch/selfcheck.py) counts "money on the table": every 2025+ line with money still
recoverable inside its window. Its rules are its own (an independent check written from answer keys), never detection's code.
- self_audit (about line 4910) calls _cov_all (about 5825), which runs the _cov_* rules; class _Facts (about 5642) builds the
  temp table temp.sc_svc from the store's 835 tables (bill, svc, code, paid_on, paid, payer, cfi, plan, payer_id, st, ck, ...).
- _item_index (about 4780) indexes the store's findings (items) by (bill_of(patient_control_number), service_date[:10], code)
  for each of procedure_code, original_procedure_code, billed_code, and a few other keys (bill for claim items, whole-claim
  denials, payments, credits, fees). _line_entries (about 4848) and _covered (about 4887) decide how a line is held: 'listed'
  when an item on it is work_now or waiting and open; 'reason' when a person's or the owner's decision holds it; otherwise
  the line is a GAP ("on no list"), and _held_as names how: no_item, or the automatic state of the item RemitWatch set aside by
  itself (done, expired, cant_check, closed_by_remitwatch, ...).
- Measured on the private copy of the 24 Nov data on 8 Dec (AUDIT_VERSION 3), lines on no list by kind:
  taken_back_in_window 114 lines $44,360; denial_in_window 303 lines $22,009; short_vs_payer_rate 157 lines $12,018 (measured
  before the insurer map's release aef08fb moved detection's rate base to each plan's own rate); auto_written_off_appealable
  669 lines $8,757; unanswered_in_filing_limit 319 lines $7,506; era_payment_not_posted 75 lines $6,263. The first 95 (lines
  with money that have an item) stands at 51%: 1,774 of 3,491 lines. The breakdown by held_as was never printed.
- The handoff's instruction: before building a rule for a kind, check its gap against the money. Precedent: the audit counted
  $74,853 as "never posted" that EMA had posted to other lines of the right check: an audit artifact, fixed in the audit
  (commit 956a2ed), not a missing rule. A gap can be (a) the audit overcounting (the money is not recoverable, already came
  back, or is held under a key its index cannot match), (b) detection missing recoverable money no rule lists, (c) a state
  rule closing a listed item by itself (then one of audit and detection is wrong: say which, by the money), or (d) a question
  only the owner can answer (never invent an owner decision: say what the code does until answered).

THE CODE. Detection: remitwatch/detect.py, class Detector (run() about 17487 gives the order of passes; resolve_elsewhere
about 6284; run_line_rules about 6768; run_claim_rules about 8478; fold_payer_policy about 13693; run_ema_denials about 14831;
run_ema_writeoffs about 15161; run_credit_balances about 15790; _voided_denials about 15952; _taken_back_items about 16244 and
the helpers after it; run_aggregate_rules about 16654; save; carry_to_heirs about 17695). Item states: remitwatch/states.py
(_decide about 6226 applies the rules in order; each put(state, rule, text, proof)). Also archive_rules.py, ema_checks.py,
stakes.py, flags.py, insurer_key.py (the insurer map: each line's product, plan and network), codes.py (windows), settled.py,
story.py. Line numbers are approximate: grep.

PRIVACY. This container holds no private data, only invented data. Never write a real-looking name, member id, claim id or
check number; invented test ids look like ZZ00T0001C001 (see tests/test_audit_money_rules.py).
`

const MAP_SCHEMA = {
  type: 'object',
  properties: {
    kind: { type: 'string' },
    audit_rule_summary: { type: 'string', description: 'exactly what the audit counts for this kind, with file:line' },
    detection_paths: {
      type: 'array',
      items: {
        type: 'object',
        properties: { name: { type: 'string' }, where: { type: 'string' }, lists: { type: 'string' } },
        required: ['name', 'where', 'lists'],
      },
    },
    mechanisms: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          id: { type: 'string', description: 'short id, e.g. TB1, DN3, SP2' },
          title: { type: 'string' },
          klass: { type: 'string', enum: ['audit_overcounts', 'detection_misses', 'state_closes', 'key_mismatch', 'owner_question', 'other'] },
          held_as: { type: 'string', description: 'what _held_as would say for such a line: no_item, done, expired, cant_check, closed_by_remitwatch, ...' },
          audit_path: { type: 'string', description: 'why the audit counts it, file:line' },
          detection_path: { type: 'string', description: 'why no listed item holds it, file:line' },
          money_truth: { type: 'string', description: 'is the money really recoverable, by the owner rules and the remittances? which side is right?' },
          scenario: { type: 'string', description: 'the exact invented 835 (and EMA, 837) rows that reproduce it: codes, amounts, claim statuses, group and reason codes, dates, payer' },
          probe: { type: 'string', description: 'an aggregate-only query (counts and dollars) that would size it on the private copy' },
          proposed_fix: { type: 'string' },
          confidence: { type: 'string', enum: ['high', 'medium', 'low'] },
        },
        required: ['id', 'title', 'klass', 'held_as', 'audit_path', 'detection_path', 'money_truth', 'scenario', 'probe', 'proposed_fix', 'confidence'],
      },
    },
    notes: { type: 'string' },
  },
  required: ['kind', 'audit_rule_summary', 'detection_paths', 'mechanisms', 'notes'],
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
          reproduced: { type: 'string', enum: ['yes', 'no', 'partly', 'not_tested'] },
          klass_confirmed: { type: 'string', description: 'the class the evidence supports (may differ from the mapper)' },
          observed: { type: 'string', description: 'what the run showed: the audit line (category, cents, held_as), the items detection made (signal, work_state, work_rule), EMA facts' },
          refuted_or_caveat: { type: 'string' },
          test_file: { type: 'string', description: 'path of the copy in the scratchpad' },
          test_name: { type: 'string' },
        },
        required: ['id', 'reproduced', 'klass_confirmed', 'observed', 'refuted_or_caveat', 'test_file', 'test_name'],
      },
    },
    other_findings: { type: 'string' },
  },
  required: ['kind', 'how_detection_was_run', 'results', 'other_findings'],
}

const KINDS = [
  {
    key: 'takebacks', cat: 'taken_back_in_window', ids: 'TB',
    focus: `The audit's rule is _cov_takebacks (selfcheck.py about 6958): per (bill, svc, code), the 835 lines paid below zero
(reversals, claim status 22), the taken sum, the largest single payment P and what positive payments leave after the
takebacks; nothing when that reaches SETTLED_SHARE (half) of P; dated by the taking payer's window from the newest takeback.
Detection's side: TAKEBACK items (_taken_back_items about 16244 and the helpers after it: _carry_takeback_window, the TAKEBACK
item of one paying line about 16594, _wo_listing_sizes), the ledger (_build_ledger about 4016, ledger_taken, plb_took and
rev_took, self.standing), the WO listings in run_aggregate_rules (about 16654-16710), TAKEN_IN_PART_META (money detection
leaves on no item by design), a denial carrying the takeback, carry_to_heirs (claims billed again), _voided_services, and the
states rules repaid_after_takeback and credit_unposted_takeback in states.py. Check how a TAKEBACK item's
patient_control_number, service_date and procedure_code are stored (the audit's index key) and whether it can miss them.
Examine at least: a service billed again on another claim (another bill number) and paid there; a payment taken back after the
practice voided the charge; a second payer's share taken back; a reversal followed by the payer's new answer (a denial or the
patient's share) whose item is done, expired or can't check; a reversal re-paid under another code or date; a repricing taken
in part; the audit's half-of-P test against detection's half-of-expected; the two windows (the audit's _appeal_end from the
takeback day against detection's dispute window); what EMA shows (the takeback posted, the balance moved to the patient or
written off). 114 lines for $44,360 is about $389 a line: ask what kind of money that size suggests.`,
  },
  {
    key: 'denials', cat: 'denial_in_window', ids: 'DN',
    focus: `The audit's rule is _cov_denials (selfcheck.py about 5866) with _second_denials (about 5981), _Facts.policy,
_Facts.accepted, _Facts.answers, _Facts.ema, the usual amounts (facts.usual), ROUTINE_CARCS and EXCLUDED_DENIAL_CARCS, and
_cov_timely for CO-29. Detection's side: the denial rules (run_line_rules, run_claim_rules, run_ema_denials, resolve_elsewhere,
_voided_denials, fold_payer_policy, the owner's line detect.OWNER_WORK_SIGNALS, the code rules: 77600 is never pursued, 96904 is
not pursued, the rarely-paid step, hide rules, carry_to_heirs) and every states.py rule that closes a denial item by itself
(done, expired, cant_check, accepted): patient_no_coverage, bill_patient_denial, settled_in_ema, note_says_paid, archive_waiting,
check_first, work_unanswered_expired, forwarded and forwarded_late, cant_check_carrier, cant_check_patient, the window expiry,
stale rows, info_only, policy, owner_decision. For each, ask whether the audit still counts the line and who is right by the
money. Examine at least: the reason codes the audit counts that detection treats as not workable or as the patient's; the
audit's usual amount against detection's expected amount; units and claim-level reasons; claim status 4; a denial EMA shows
paid or written off by a person (rule 2's owner); a denial whose service was billed again on another claim (an heir); a
denial another payer paid later (a crossover); a denial the payer reversed and answered again; the owner's line items (are
they listed, held by reason, or gaps?); codes the owner said not to pursue (are they 'reason' or gaps?). 303 lines for
$22,009 is about $73 a line.`,
  },
  {
    key: 'short_payments', cat: 'short_vs_payer_rate', ids: 'SP',
    focus: `The audit's rule is _cov_short_pay (selfcheck.py about 6908, SHORT_PAY_SQL about 6900): a 2025+ one-unit CPT line
with no modifier its payer paid, below the payer GROUP's most frequent allowed amount for the code that year (at least 60% of
at least 8 lines) by more than max($2, 3%), where the amount is not one the payer pays on 10% of its lines and not a known cut
(85%, MPPR 50/75/25%), not a facility line. Detection's side after the insurer map (aef08fb): insurer_key.py's products, plans
and networks, the rate base each line is read in (search plan_name, rate base, plan rate), the underpayment, downcoding and
contract rules, SECOND_RATE, OLD_FEE_SCHEDULE, FEE_SKIM, MA_BELOW_MEDICARE, the owner's line (detect.OWNER_WORK_SIGNALS: kept out
of the billers' figures; what work_state do those items get, and does the audit's _covered count them as listed, reason or a
gap?), detection's thresholds and minimum shortfall, modifiers, units, MPPR, the non-physician 85%, the states that close an
underpayment item by itself (repricing, policy, accepted, expired, ...). The key question: does the audit's per-group mode
now disagree with detection's per-plan rate by design, so that a line paid at its own plan's rate is counted short against
the group's mode? And are there underpayment items detection makes whose key the audit cannot match (procedure code moved,
bill of a corrected claim)? 157 lines for $12,018 is about $77 a line.`,
  },
]

function mapPrompt(k) {
  return `${CTX}
YOUR TASK (read only: do not change any file in the repository; scratch notes may go in ${SCRATCH}/${k.key}/).
Kind: ${k.cat} (${k.key}). Enumerate EVERY mechanism by which a line can land in this kind's gap list (on no list), by reading
the audit's rule and every detection and state path that could hold such money. Be exhaustive and concrete: each mechanism
names the code on both sides (file:line), says which side is right by the money (the remittances, EMA's postings and the
owner's rules in CLAUDE.md), gives an exact invented scenario that reproduces it, and an aggregate-only probe that would size
it on the private copy (counts and dollars, grouped by mechanism; never one claim's identifiers). Number them ${k.ids}1, ${k.ids}2, ...
Order them by how much money you expect each to hold, and say why in money_truth.
${k.focus}`
}

function verifyPrompt(k, mapped) {
  return `${CTX}
YOUR TASK: reproduce, with invented data, each mechanism an earlier reader found for the kind ${k.cat} (${k.key}), and try to
REFUTE each claim: a mechanism is confirmed only when a run shows it. You work in your own git worktree (a copy of the
repository): write scratch tests there under tests/ (for example tests/test_scratch_gapdiag_${k.key}.py) and NEVER commit or
push. When done, copy each test file to ${SCRATCH}/${k.key}/ (mkdir -p) and give that path.

How: build the scenario on a store with the builders of tests/test_selfcheck.py and tests/test_audit_money_rules.py (Kind,
remit, add_item, ema_line, payment, usual, denial, check, ema_check). Where the claim is about detection or a state rule, run
the real detection on the store (find how existing tests run it: grep tests/ for "Detector(" or "run_detection" or
"detect.run"), so the items and their work_state and work_rule come from the code, never from add_item. Then run
selfcheck.self_audit(conn, today=..., force=True) and read the audit's lines (selfcheck_audit_items: list, key, category,
cents, finding_id) and the summary's gaps_by_holding. Run the file store at least; add the compact store where cheap.
Run tests with: env -u ANTHROPIC_BASE_URL python3 -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed <file>
Keep runs small (a few lines of invented data); never run the whole suite.

For each mechanism say: reproduced yes / no / partly / not_tested; the class the evidence supports; what the run showed; and
any caveat (for example: reproduced only with an assumption the real data may not meet). Also report any other way a line
landed on no list that you saw while doing this.

The mechanisms (JSON from the reader):
${JSON.stringify(mapped, null, 1)}`
}

const results = await pipeline(
  KINDS,
  (k) => agent(mapPrompt(k), { label: `map:${k.key}`, phase: 'Map', schema: MAP_SCHEMA }),
  (mapped, k) => mapped ? agent(verifyPrompt(k, mapped), { label: `reproduce:${k.key}`, phase: 'Reproduce', schema: VERIFY_SCHEMA, isolation: 'worktree' })
    .then(v => ({ kind: k.key, mapped, verified: v })) : null,
)

const done = results.filter(Boolean)
log(`mapped and reproduced: ${done.map(d => d.kind + ' ' + (d.mapped.mechanisms || []).length + ' mechanisms').join(', ')}`)

phase('Critic')
const critic = await agent(`${CTX}
YOUR TASK: a completeness critic. Below are, for each of the three largest gap kinds, a reader's map of the mechanisms that put a
line on no list and a verifier's attempt to reproduce each with invented data. Read the code yourself where needed (read only;
do not change files). Say what is missing: mechanisms not considered, code paths not read, claims accepted without a run,
classes that look wrong by the money, and places where the audit and detection disagree on a fact neither checks (windows,
payer groups, the bill a service belongs to, units). Then rank all mechanisms (old and new) by the money you expect each to hold
on a real dermatology practice's data, and say which fixes are safe to build now on invented data alone (the audit is plainly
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
