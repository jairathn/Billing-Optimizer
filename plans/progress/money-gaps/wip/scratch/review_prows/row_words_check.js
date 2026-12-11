// Review probe (invented data): the Worklist row's kind and date cell for Work now rules in states.WORK_AGAIN that follow no
// work by anyone at the practice: the 835 archive says it was probably paid (check_first), EMA shows the line settled
// (settled_in_ema), a payer forwarded the claim and the carrier sent nothing (forwarded_late), an informational remittance
// reported it paid and no money came (payment_never_arrived), and the payer paid short as secondary (second_role_short).
// Usage: node row_words_check.js <static dir> <brief.json>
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
const base = { status: 'open', work_state: 'work_now', payer_group: 'Plan A', shortfall_cents: 2200, appeal_deadline: '2027-01-15',
               patient_control_number: 'CB0000777C017', claim_key: 'k1', service_date: '2026-09-15' };
const row = x => Object.assign({}, base, x);
const cases = {
  check_first: row({ finding_id: 'c1', signal: 'DENIED_MEDICAL_NECESSITY', actionable: 'appeal', carc: '50', state_rule: 'check_first',
                     state_basis: 'The 835 archive shows it was probably paid already' }),
  settled_in_ema: row({ finding_id: 'c2', signal: 'DENIED_AUTH', actionable: 'appeal', carc: '197', state_rule: 'settled_in_ema',
                        state_basis: 'EMA shows this line settled: insurance paid $50.00, the patient paid $0.00, $0.00 open' }),
  forwarded_late: row({ finding_id: 'c3', signal: 'FORWARDED_TO_CARRIER', actionable: 'review', state_rule: 'forwarded_late',
                        state_basis: 'Forwarded to Plan B on Sep 20, 2026: nothing has come by Nov 4, 2026; ask Plan B for it' }),
  payment_never_arrived: row({ finding_id: 'c4', signal: 'REMIT_NOT_POSTED', state_rule: 'payment_never_arrived',
                               state_basis: "The payer's informational remittance reported this paid, but no payment came with it or after it" }),
  second_role_short: row({ finding_id: 'c5', signal: 'UNDERPAID_VS_OWN_RATE', actionable: 'appeal', state_rule: 'second_role_short',
                           state_basis: 'The payer paid as secondary less than it owes for the service in that role' }),
};
const cell = h => { const m = h.match(/<td class="day" title="([^"]*)"><span class="l1[^"]*">([^<]*)<\/span><span class="l2">([^<]*)<\/span>/);
  return m ? { l1: m[2], l2: m[3] } : null; };
const kind = h => { const m = h.match(/<span class="kind [^"]*">([^<]*)<\/span>/); return m ? m[1] : null; };
const out = {};
for (const [k, r] of Object.entries(cases)) { const h = ctx.rowHtml(BRIEF, r, {}); out[k] = { kind: kind(h), due: cell(h) }; }
console.log(JSON.stringify(out, null, 1));
