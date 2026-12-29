// The read of 24 Dec 2026 (invented data): a refusal whose payer's own answer says another thing than its signal's label (a
// coverage policy, the wrong payer, no coverage that day: the row's `said`, api._with_said) is named by it on its row, in the
// item's What to do box and on the whole claim's page, never "Not covered by this plan". A row without it keeps its label.
// And a payer whose group is our own label for many companies (`payer_said`) is named by its own name on the Worklist's row,
// on Today's row and in the panel's head (29 Dec 2026).
// Usage: node said_row_check.js <static dir>. Exit 1 when one is lost.
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n')
  + '\n' + grab(read('faxes.js'), /const FAX_KINDS = [^\n]*\n/);
const ctx = { console, state: {}, api: async () => ({}), render: async () => {}, openDetail: () => {}, closeDetail: () => {} };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js'), read('claim.js')]) vm.runInContext(src, ctx);
const BRIEF = { today: '2026-11-22', work_types: [], claim_kinds: {}, labels: { DENIED_NONCOVERED: { label: 'Not covered by this plan', short: 'Not covered', next: 'Check benefits.' } } };
const plain = { finding_id: 'p1', signal: 'DENIED_NONCOVERED', actionable: 'review', status: 'open', work_state: 'work_now', payer_group: 'Plan A',
                appeal_deadline: '2027-03-01', shortfall_cents: 11760, procedure_code: '17000', via: 'line' };
const said = Object.assign({}, plain, { finding_id: 'p2', said: { label: 'Refused under a coverage policy', short: 'Coverage policy' } });
const works = ['rowHtml', 'twRowHtml', 'claimItemHtml'];
const draw = (fn, r) => fn === 'rowHtml' ? ctx.rowHtml(BRIEF, r, {}) : fn === 'twRowHtml' ? ctx.twRowHtml(BRIEF, r) : ctx.claimItemHtml(BRIEF, r, '');
const out = {};
for (const fn of works) out[fn] = { said: /overage policy/.test(draw(fn, said)) && !/Not covered/.test(draw(fn, said)), plain: /Not covered/.test(draw(fn, plain)) };
out.next = ctx.rowLabelOf(BRIEF, said).next === 'Check benefits.';      // (the rest of the signal's label stays)
const many = Object.assign({}, plain, { finding_id: 'p3', payer_group: 'Self-funded plan TPAs', payer_said: 'TESTCARE BENEFIT ADMINISTRATORS' });
const heads = [r => ctx.rowHtml(BRIEF, r, {}), r => ctx.twRowHtml(BRIEF, r), r => ctx.panelHeadHtml(r, {}, {})];
out.named = heads.map(h => /TESTCARE BENEFIT ADMINISTRATORS/.test(h(many)) && !/Self-funded plan TPAs/.test(h(many)) && /Plan A/.test(h(plain)));
console.log(JSON.stringify(out));
process.exit(!out.named.every(Boolean) ? 1 : out.next && works.every(fn => out[fn].said && out[fn].plain) ? 0 : 1);
