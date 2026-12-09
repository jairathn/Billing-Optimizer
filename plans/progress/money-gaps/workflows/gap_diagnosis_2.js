export const meta = {
  name: 'gap-diagnosis-2',
  description: 'Map and reproduce every way a line lands on no list for four more money-on-the-table gap kinds',
  phases: [
    { title: 'Map', detail: 'one reader per gap kind: audit rule vs detection and states' },
    { title: 'Reproduce', detail: 'one verifier per kind: invented-data tests that prove or refute each mechanism' },
    { title: 'Critic', detail: 'what the diagnosis missed, ranked by likely dollars' },
  ],
}

const SCRATCH = '/tmp/claude-0/s/301116028638/scratchpad/gapdiag2'
const TREE = '/tmp/claude-0/s/301116028638/scratchpad/work'

const CTX = `
You are working on RemitWatch. READ THE CODE IN ${TREE}: a git worktree of the repository on the development branch
claude/serene-rubin-kr4sui (commit 6a84dde0: main 92ec068 plus two fixes to the self-audit, below). CLAUDE.md in the repository is
the project's rules; plans/HANDOFF.md's top "Now" block is the current state. Do NOT read or change /home/user/Billing-Optimizer
(another workflow is reading it) and never change ${TREE}.

THE QUESTION. The weekly self-audit (remitwatch/selfcheck.py) counts "money on the table": every 2025+ line with money still
recoverable inside its window. Its rules are its own (an independent check written from answer keys), never detection's code.
- self_audit (about line 4967) calls _cov_all (about 5878), which runs the _cov_* rules over class _Facts (about 5699): the temp
  table temp.sc_svc built from the store's 835 tables, and facts.ema: EMA's lines keyed (bill, svc, code), the bill being
  ema_lines.bill, else the bill the claim map gives the EMA claim number (_link_bills: ema_claim_links, ema_link_map), else
  "link:<n>".
- _item_index (about 4800) indexes the store's findings (items) by (bill_of(patient_control_number), service_date[:10], code)
  for each of procedure_code, original_procedure_code, billed_code; an item with no bill but an EMA claim number (ema_link) is
  keyed by the map's bill or "link:<n>"; EMA_DENIED items also hold every line their evidence lists (_listed_lines). Other
  indexes: 'bill' (claim items: NO_ANSWER, REJECTED_PRE_PAYER, NOT_SENT), 'whole' (whole-claim denials), 'payment'
  (REMIT_NOT_POSTED by transaction key), credits, fees. _line_entries (about 4905) and _covered (about 4944) decide how a line
  is held: 'listed' when an item on it is work_now or waiting and open; 'reason' when a person's or the owner's decision holds
  it; otherwise the line is a GAP ("on no list"), and _held_as names how: no_item, or the automatic state of the item RemitWatch
  set aside by itself (done, expired, cant_check, closed_by_remitwatch, ...).
- Two audit errors are ALREADY FIXED in this tree (do not report them again): the write-off and takeback rules now read a line's
  holders like every other reader (a listed whole-claim denial item holds them); an EMA-only claim's lines ("link:<n>" or a
  bill only the claim map knows) now match the items of that EMA claim, and an EMA_DENIED item holds every line it lists.
- Another workflow is diagnosing takebacks, denials and short payments: do not cover those kinds.
- Measured on the private copy of the 24 Nov data on 8 Dec (before the two fixes), lines on no list by kind:
  auto_written_off_appealable 669 lines $8,757 (about $13 a line); unanswered_in_filing_limit 319 lines $7,506 (about $24 a line);
  era_payment_not_posted 75 lines $6,263 (about $84 a line); secondary_not_billed 45 lines $1,729; open_balance_in_window 35
  lines $793. Separately, 578 lines on no list have no usual payment on file and are counted with their charge ($110,537
  charged): "unsized" lines (sized False, charge_cents), in the lines but not the dollars. The first 95 (lines with money
  that have an item) stands at 51%: 1,774 of 3,491 lines; it is a LINE share, so an unsized line weighs as much as any other.
- The handoff's instruction: before building a rule for a kind, check its gap against the money. Precedent: the audit counted
  $74,853 as "never posted" that EMA had posted to other lines of the right check: an audit artifact, fixed in the audit
  (commit 956a2ed), not a missing rule. A gap can be (a) the audit overcounting (the money is not recoverable, already came
  back, or is held under a key its index cannot match), (b) detection missing recoverable money no rule lists, (c) a state
  rule closing a listed item by itself (then one of audit and detection is wrong: say which, by the money), or (d) a question
  only the owner can answer (never invent an owner decision: say what the code does until answered).

THE CODE. Detection: remitwatch/detect.py, class Detector (run() about 17487 gives the order of passes; run_claim_rules about
8478; run_ema_open_claims about 9668 and _emit_open_claim about 10608, _open_claim_dates about 10952, run_837_open_claims about
11009, _answer_days_837 about 9017, NO_ANSWER_DAYS, WAITING_837_META; price_unanswered_lines about 10304, _unanswered_rate about
10473; run_ema_unposted about 15134; run_ema_writeoffs about 15161; run_secondary_not_billed about 15568 and the
SECONDARY_NOT_BILLED emits around 15471-15786; run_credit_balances about 15790; run_aggregate_rules about 16654; save;
carry_to_heirs about 17695). Item states: remitwatch/states.py (_decide applies the rules in order; each put(state, rule, text,
proof)). Also archive_rules.py, ema_checks.py (trace_key, answer_row_sql), ema_reports.py, stakes.py, flags.py, codes.py
(windows, filing rules, second_claim_window), settled.py, story.py. Line numbers are approximate: grep.

PRIVACY. This container holds no private data, only invented data. Never write a real-looking name, member id, claim id or
check number; invented test ids look like ZZ00T0001C001 (see tests/test_audit_money_rules.py, tests/test_audit_holdings.py).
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
          id: { type: 'string', description: 'short id, e.g. AW1, NA3, NP2, SB1' },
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
    unsized: { type: 'string', description: 'which gap lines of this kind are unsized (no usual payment), why, and whether that money is recoverable' },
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
          reproduced: { type: 'string', enum: ['yes', 'no', 'partly', 'not_tested'] },
          klass_confirmed: { type: 'string', description: 'the class the evidence supports (may differ from the mapper)' },
          observed: { type: 'string', description: 'what the run showed: the audit line (category, cents, sized, held_as), the items detection made (signal, work_state, state_rule), EMA facts' },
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
    key: 'writeoffs', cat: 'auto_written_off_appealable', ids: 'AW',
    focus: `The audit's rule is _cov_auto_writeoffs (selfcheck.py about 6073): an EMA line whose denial EMA wrote off on the day
the payer's first answer posted (e["den_first"] == e["first_ans"], e["nonroutine"] > 0: EMA's posting rule, not a person),
reasons not only EXCLUDED_DENIAL_CARCS (209, 246), no write-off policy, the insurance money in (EMA's, or the 835s' when more)
under SETTLED_SHARE of the usual amount, worth usual less money in, up to EMA's amount; unsized (EMA's amount as its charge)
with no usual payment. Read how _Facts builds e["nonroutine"], e["den_first"], e["first_ans"], facts.reasons (which reasons:
the payer's CARCs from the 835s or EMA's posted reasons?) and facts.usual. Detection's side: run_ema_writeoffs (detect.py about
15161: EMA_DENIAL_AS_CONTRACTUAL and its kin), run_ema_denials (about 14831), the 835 denial rules for the same line, and the
states that close them. 669 lines for $8,757 is about $13 a line: ask what money that small is. Examine at least: bundling
and NCCI reasons (CO-97, CO-B15, CO-234, CO-236, M80/M86 remarks) and modifier denials, which are rarely recoverable unless a
modifier was missing; drug and supply codes (J codes, A codes) and add-on codes (17003, 11103, 11105, 11201, 96372) paid at a
few dollars; CO-45 or CO-253 remainders EMA booked as a non-contractual write-off; lines whose payer paid the claim's other
lines (a partial payment of a multi-line claim); EMA's write-off of a patient's share (PR) or a deductible; a second payer's
line written off after the first paid; reasons detection deliberately does not pursue (the code rules: 77600 never pursued,
96904 not pursued, the rarely-paid step, hide rules); the usual amount the audit uses against detection's expected amount; a
write-off whose 835 denial item already exists under another key (the 835's SVC06 code, another bill, a corrected claim).`,
  },
  {
    key: 'unanswered', cat: 'unanswered_in_filing_limit', ids: 'NA',
    focus: `The audit's rule is _cov_unanswered (selfcheck.py about 6197): an EMA line billed to insurance with no answer in EMA
(e["answers"] == 0) or in the 835 archive (facts.answers(key), facts.claim_only_bills()), a balance, status not paid, settled,
void or gave_up, older than the payer group's wait (ema:turnaround's svc_p95 or p95, at least 30, else 45 days from
first_charge), inside the first-filing limit plus the appeal window from the service; worth the usual payment less EMA's
insurance money, up to EMA's amount; unsized with no usual payment. Held by the line's items, else by its bill's claim item
(NO_ANSWER, REJECTED_PRE_PAYER, NOT_SENT). Detection's side: run_ema_open_claims (detect.py about 9668), _emit_open_claim (about
10608: NO_ANSWER, REJECTED_PRE_PAYER, NOT_SENT; when it is due, how it is dated and keyed: patient_control_number, ema_link,
service_date), _open_claim_dates (about 10952), _answer_days_837 (about 9017), run_837_open_claims (about 11009), NO_ANSWER_DAYS
and WAITING_837_META (money detection holds as not yet due), the matching of an EMA claim to its 837 and its 835s
(_patient_keys, _answered_by_name, _ema_by_patient, _answered_rule), and the states rules that close a claim item by itself.
319 lines for $7,506 is about $24 a line: ask whether these are whole claims or a few lines of claims whose other lines were
answered. Examine at least: detection's due date later than the audit's wait (the audit counts a claim detection holds as not
yet due: which is right?); a claim the payer answered under another claim id (a corrected claim, a resend, another bill) or
another patient key; a claim EMA shows answered by a reason row only; lines of a claim whose other lines the payer answered (a
line-level non-answer: detection's claim rule may treat the claim as answered); the bill of an EMA claim with no 837 and no
835 (is its NO_ANSWER item keyed so the audit finds it, after the fix above?); self-pay or patient-only lines; facility lines;
lines EMA moved to the patient; claims whose filing limit detection reads differently; a claim item whose code is not the line's.`,
  },
  {
    key: 'unposted', cat: 'era_payment_not_posted', ids: 'NP',
    focus: `The audit's rule is _cov_unposted (selfcheck.py about 6234) with _bill_postings and the code after it (about
6250-6710): an 835 that moved money, three weeks older than EMA's newest posting, inside Production's span, that no EMA check
matched (ema_checks.trace_key), and the part of a check EMA did post that its bills' EMA lines do not hold (bill by bill:
what the payers paid a bill against what EMA holds on it); money paid at the claim's level as a service with no code; held by
the line's items, else the REMIT_NOT_POSTED items of its payments (idx 'payment' by transaction key, the line's 'tks').
Detection's side: run_ema_unposted (detect.py about 15134: REMIT_NOT_POSTED per transaction, and why it retires one), the check
matching in ema_checks.py and ema_ledger.py, the posted-elsewhere note (era_payment_posted_elsewhere: counted apart, a posting
to move), the states rules that close a REMIT_NOT_POSTED item. 75 lines for $6,263 is about $84 a line. Examine at least: a
check EMA posted under another check number or as several deposits (trace_key mismatch: is the audit's 'never posted' then
real?); a check EMA posted to the patient's account or as unapplied cash; a payment EMA posted to a corrected claim's new bill;
a remittance superseded by a later copy (t.superseded) or delivered twice; an 835 paid to another provider or practice tax id
in the same feed; money a recoupment of the same check netted (PLB); interest (CLP or PLB L6) and the claim-level money; the
part posted (hole 2) when EMA posts by claim rather than by line; a payment whose REMIT_NOT_POSTED item exists but is done,
expired or can't check, and why.`,
  },
  {
    key: 'second_payer', cat: 'secondary_not_billed and open_balance_in_window', ids: 'SB',
    focus: `The audit's rule is _cov_secondary (selfcheck.py about 6852): an EMA line whose primary paid more than 30 days ago (in
EMA, or in an 835 on a check EMA never posted), a second payer on file (not Medicaid by name or group), no answer from another
payer (EMA's payment rows by role, ema_line_reasons, the 835s with status 2, 3, 20, 21 or another group's payment), a balance
left (or CO/OA-209 money), inside the second payer's filing limit (_second_end); worth the share the 835s left to a next payer
(PR 1-3 and 209), up to EMA's balance, else EMA's balance (basis 'ema'); a crossover (status 19) with no answer after 45 days is
open_balance_in_window. Held ONLY by the service index (_held: the line's own items), never a claim item. Detection's side:
run_secondary_not_billed (detect.py about 15568) and the SECONDARY_NOT_BILLED emits (about 15471-15786: one item per line?
keyed by which line_key, which code, which bill?), _secondary_names (about 9588), _is_secondary_posting, the crossover rules
(status 19: the payer forwarded the claim), and the states that close these items (forwarded, forwarded_late, snb_past_limit,
the second payer's window). Examine at least: a SECONDARY_NOT_BILLED item keyed by one line or one code holding a claim of
several lines (like the EMA_DENIED fix above); the second payer EMA names that is not a real second payer (an old policy, the
same payer's other product, a Medicare supplement that crossed over automatically); a second payer that answered under another
claim id or bill; the patient's share EMA moved to the patient after the primary (the practice billed the patient: is that
money still the second payer's?); deductible and coinsurance a supplement covers; Medicaid as second payer by a name the regex
misses; the 45-day crossover wait against detection's; lines whose balance EMA wrote off (209 money).`,
  },
]

function mapPrompt(k) {
  return `${CTX}
YOUR TASK (read only: do not change any file in the repository; scratch notes may go in ${SCRATCH}/${k.key}/notes/).
Kind: ${k.cat} (${k.key}). Enumerate EVERY mechanism by which a line can land in this kind's gap list (on no list), by reading
the audit's rule and every detection and state path that could hold such money. Be exhaustive and concrete: each mechanism
names the code on both sides (file:line), says which side is right by the money (the remittances, EMA's postings and the
owner's rules in CLAUDE.md), gives an exact invented scenario that reproduces it, and an aggregate-only probe that would size
it on the private copy (counts and dollars, grouped by mechanism; never one claim's identifiers). Number them ${k.ids}1, ${k.ids}2, ...
Order them by how much money you expect each to hold, and say why in money_truth. Say separately which gap lines of this kind
are unsized (no usual payment on file) and whether that money is recoverable.
${k.focus}`
}

function verifyPrompt(k, mapped) {
  const tree = `${SCRATCH}/${k.key}/tree`
  return `${CTX}
YOUR TASK: reproduce, with invented data, each mechanism an earlier reader found for the kind ${k.cat} (${k.key}), and try to
REFUTE each claim: a mechanism is confirmed only when a run shows it. Work ONLY in ${tree}: a detached git worktree of the same
commit made for you. Write scratch tests there under tests/ (for example tests/test_scratch_gapdiag_${k.key}.py), run them from
${tree}, and NEVER commit, push, or change any other checkout. When done, copy each test file to ${SCRATCH}/${k.key}/ and give
that path.

How: build the scenario on a store with the builders of tests/test_selfcheck.py, tests/test_audit_money_rules.py and
tests/test_audit_holdings.py (Kind, remit, add_item, ema_line, payment, usual, denial, check, ema_check), and for an end-to-end
run with EMA's reports, tests/test_audit_holdings_ema.py (it uses tests/test_ema_wiring.py's fixtures). Where the claim is about
detection or a state rule, run the real detection on the store (find how existing tests run it: grep tests/ for "Detector(" or
"run_detection" or "detect.run"), so the items and their work_state and state_rule come from the code, never from add_item.
Then run selfcheck.self_audit(conn, today=..., force=True) and read the audit's lines (selfcheck_audit_items: list, key,
category, cents, finding_id) and the summary's gaps_by_holding. Run the file store at least; add the compact store where cheap.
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
  (mapped, k) => mapped ? agent(verifyPrompt(k, mapped), { label: `reproduce:${k.key}`, phase: 'Reproduce', schema: VERIFY_SCHEMA })
    .then(v => ({ kind: k.key, mapped, verified: v })) : null,
)

const done = results.filter(Boolean)
log(`mapped and reproduced: ${done.map(d => d.kind + ' ' + (d.mapped.mechanisms || []).length + ' mechanisms').join(', ')}`)

phase('Critic')
const critic = await agent(`${CTX}
YOUR TASK: a completeness critic. Below are, for each of four gap kinds, a reader's map of the mechanisms that put a line on no
list and a verifier's attempt to reproduce each with invented data. Read the code yourself where needed (read only; do not change
files). Say what is missing: mechanisms not considered, code paths not read, claims accepted without a run, classes that look
wrong by the money, and places where the audit and detection disagree on a fact neither checks (windows, payer groups, the bill a
service belongs to, units, the usual amount). Then rank all mechanisms (old and new) by the money you expect each to hold on a
real dermatology practice's data, and say which fixes are safe to build now on invented data alone (the audit is plainly wrong,
or a rule is plainly missing) and which need the private measure or the owner first.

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
