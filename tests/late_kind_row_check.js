// The judge read of 11 Dec 2026 (invented data): a visit inside a surgery's global period (modifier 24), past its window to
// appeal and open only under its plan's corrected-claim limit (states' open_late, late_kind 'corrected'), is worked by a
// corrected claim: its row's kind of work is Fix and resubmit and its date cell says Correct by that limit, never "Appeal
// with the visit note". The same visit inside its window to appeal keeps its own kind; a denial only EMA saw keeps its own.
// The other way round, a modifier denial past its plan's corrected-claim limit and open only under its window to dispute
// (late_kind 'appeal') is worked by a dispute: Appeal with the visit note, Dispute by that window; inside the limit it is Fix.
// A modifier denial the payer paid as billed on its other lines (actionable 'appeal') is the same dispute, whatever its window.
// A person's Started keeps either later window's kind (the brief's late_kind_rules, states.LATE_KIND_RULES: the review of
// 14 Dec 2026, M1), as the server's lists read it.
// Usage: node late_kind_row_check.js <static dir> <brief.json>. Exit 1 when one is wrong.
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n')
  + '\n' + grab(read('faxes.js'), /const FAX_KINDS = [^\n]*\n/);
const BRIEF = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const ctx = { console, state: { brief: BRIEF }, api: async () => ({}), render: async () => {}, openDetail: () => {}, closeDetail: () => {}, showPhi: () => false };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js')]) vm.runInContext(src, ctx);
const label = k => (BRIEF.work_types.find(t => t.key === k) || {}).label;
const base = { status: 'open', work_state: 'work_now', payer_group: 'Plan A', shortfall_cents: 5500, appeal_deadline: '2026-08-08',
               patient_control_number: 'CB0000778C017', claim_key: 'k1', service_date: '2026-04-01', signal: 'EM_BUNDLED_MOD24',
               actionable: 'appeal', carc: '97' };
const row = x => Object.assign({}, base, x);
const cases = {
  late: row({ finding_id: 'l1', state_rule: 'open_late', late_kind: 'corrected', late_until: '2027-04-01', closes_on: '2027-04-01',
              legal_deadline: '2027-04-01' }),
  open: row({ finding_id: 'l2', state_rule: 'open', appeal_deadline: '2027-01-15' }),
  ema: row({ finding_id: 'l3', signal: 'EMA_DENIED', state_rule: 'open_late', late_kind: 'corrected', late_until: '2027-04-01',
             closes_on: '2027-04-01' }),
  // the other way round: a modifier denial past its plan's corrected-claim limit, open only under its window to dispute
  dispute: row({ finding_id: 'l4', signal: 'DENIED_MISSING_MODIFIER', actionable: 'correct_and_resubmit', carc: '16',
                 appeal_deadline: '2026-05-31', state_rule: 'open_late', late_kind: 'appeal', late_until: '2027-04-06',
                 closes_on: '2027-04-06', legal_deadline: '2027-04-06' }),
  fixing: row({ finding_id: 'l5', signal: 'DENIED_MISSING_MODIFIER', actionable: 'correct_and_resubmit', carc: '16',
                appeal_deadline: '2027-01-15', state_rule: 'open' }),
  // a modifier denial the payer paid as billed on its other lines: detection gives it a dispute (actionable 'appeal')
  asbilled: row({ finding_id: 'l6', signal: 'DENIED_MISSING_MODIFIER', actionable: 'appeal', carc: '16', appeal_deadline: '2027-01-15',
                  state_rule: 'open' }),
  // a person's Started on each of the two, analysed again: the rule is the person's, the later window the run stored stays
  started_dispute: row({ finding_id: 'l7', signal: 'DENIED_MISSING_MODIFIER', actionable: 'correct_and_resubmit', carc: '16',
                         appeal_deadline: '2026-05-31', state_rule: 'person_started', status: 'in_progress', late_kind: 'appeal',
                         late_until: '2027-04-06', closes_on: '2027-04-06', legal_deadline: '2027-04-06' }),
  started_fix: row({ finding_id: 'l8', state_rule: 'person_started', status: 'in_progress', late_kind: 'corrected',
                     late_until: '2027-04-01', closes_on: '2027-04-01', legal_deadline: '2027-04-01' }),
};
const cell = h => { const m = h.match(/<td class="day" title="([^"]*)"><span class="l1[^"]*">([^<]*)<\/span><span class="l2">([^<]*)<\/span>/);
  return m ? { title: m[1], l1: m[2], l2: m[3] } : null; };
const kind = h => { const m = h.match(/<span class="kind [^"]*">([^<]*)<\/span>/); return m ? m[1] : null; };
const out = {};
for (const [k, r] of Object.entries(cases)) { const h = ctx.rowHtml(BRIEF, r, {}); out[k] = { kind: kind(h), due: cell(h) }; }
const checks = {
  late: out.late.kind === label('fix') && /^Correct by Apr 1/.test(out.late.due.l1) && ctx.kindFor(BRIEF, cases.late) === 'fix',
  open: out.open.kind === label('note') && ctx.kindFor(BRIEF, cases.open) === 'note',
  ema: ctx.kindFor(BRIEF, cases.ema) !== 'fix',
  dispute: out.dispute.kind === label('note') && /^Dispute by Apr 6/.test(out.dispute.due.l1) && ctx.kindFor(BRIEF, cases.dispute) === 'note',
  fixing: out.fixing.kind === label('fix') && ctx.kindFor(BRIEF, cases.fixing) === 'fix',
  asbilled: out.asbilled.kind === label('note') && ctx.kindFor(BRIEF, cases.asbilled) === 'note',
  ...(BRIEF.late_kind_rules ? {
    started_dispute: out.started_dispute.kind === label('note') && ctx.kindFor(BRIEF, cases.started_dispute) === 'note'
      && ctx.signalKindFor(BRIEF, cases.started_dispute) === 'note',
    started_fix: out.started_fix.kind === label('fix') && ctx.kindFor(BRIEF, cases.started_fix) === 'fix'
      && ctx.signalKindFor(BRIEF, cases.started_fix) === 'fix',
  } : {}),
};
console.log(JSON.stringify({ out, checks }));
process.exit(Object.values(checks).every(Boolean) ? 0 : 1);
