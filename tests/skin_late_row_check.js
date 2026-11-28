// The late-date label (invented data): a Work row whose state rule is open_late (its own deadline and the payer's own limit
// passed, a later window still open, states.py res["late_window"]) shows that window's own last day in the Due column,
// "Reopen by <date>" for a Medicare reopening or "Correct by <date>" for a corrected claim, marked late, with the state's
// basis on hover; never "Window closed", which contradicts the item's own basis. A row past every window still says it
// closed. Usage: node skin_late_row_check.js <static dir>. Exit 1 when a row says the wrong thing.
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n')
  + '\n' + grab(read('faxes.js'), /const FAX_KINDS = [^\n]*\n/);
const ctx = { console, state: {brief: {today: '2026-10-01'}}, api: async () => ({}), render: async () => {}, openDetail: () => {}, closeDetail: () => {} };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js')]) vm.runInContext(src, ctx);
const BRIEF = { today: '2026-10-01', work_types: [], claim_kinds: {}, labels: { DENIED_NONCOVERED: { label: 'Not covered by this plan', work: 'check' } } };
const basis = 'Past its deadline of Jul 23, 2026, but a Medicare reopening is open until Mar 20, 2027 (Medicare reopening of a clerical error)';
const base = { finding_id: 'r1', signal: 'DENIED_NONCOVERED', actionable: 'review', status: 'open', payer_group: 'Plan A', appeal_deadline: '2026-07-18',
               legal_deadline: '2026-07-23', shortfall_cents: 40000, work_state: 'work_now', state_basis: basis };
const late = ctx.rowHtml(BRIEF, Object.assign({}, base, { state_rule: 'open_late', late_until: '2027-03-20', late_kind: 'reopening' }));
const fix = ctx.rowHtml(BRIEF, Object.assign({}, base, { finding_id: 'r2', state_rule: 'open_late', late_until: '2026-12-18', late_kind: 'corrected' }));
const gone = ctx.rowHtml(BRIEF, Object.assign({}, base, { finding_id: 'r3', state_rule: 'expired', work_state: 'expired', state_basis: 'The last window closed' }));
const day = h => (h.match(/<td class="day"[\s\S]*?<\/td>/) || [''])[0];
const out = {
  late_reopen: /Reopen by Mar 20, 2027/.test(day(late)) && /late/.test(day(late)) && !/Window closed/.test(late),
  late_hover: day(late).includes('Medicare reopening is open until Mar 20, 2027'),
  late_not_closed: !/data-closed/.test(late),
  fix_correct: /Correct by Dec 18/.test(day(fix)) && /late/.test(day(fix)) && !/Window closed/.test(fix),
  gone_closed: /Window closed/.test(day(gone)),
};
console.log(JSON.stringify(out));
process.exit(Object.values(out).every(Boolean) ? 0 : 1);
