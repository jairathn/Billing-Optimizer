// Review probe (invented data): the date cell of a row back in Work now after its work, whose own target date closes in 5
// days (so the Worklist's "Closes in 7 days" lists it) and whose payer's own limit is months later.
// Usage: node row_dates_check.js <static dir> <brief.json>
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
const r = { finding_id: 'd1', signal: 'SECONDARY_NOT_BILLED', status: 'open', work_state: 'work_now', state_rule: 'follow_up_due', payer_group: 'Plan A',
            shortfall_cents: 2200, appeal_deadline: '2026-11-29', legal_deadline: '2027-06-30', claim_key: 'k1', service_date: '2026-09-15',
            state_basis: 'Billed to Plan B by a person on Oct 1, 2026; nothing from Plan B by Nov 1, 2026: ask Plan B whether it received the claim' };
const h = ctx.rowHtml(BRIEF, r, {});
const m = h.match(/<td class="day" title="([^"]*)"><span class="l1[^"]*">([^<]*)<\/span><span class="l2">([^<]*)<\/span>/);
console.log(JSON.stringify({ l1: m && m[2], l2: m && m[3] }));
