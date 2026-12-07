// The owner's question of 7 Dec 2026 (invented data): "why are there so many 'Name not on file'?". A Work row about no
// one claim (a payer's pattern across many claims, or one payment) says what it is about in the who cell, never "Name
// not on file", with names on or off; a row about one claim no remittance names still says "Name not on file" with names
// on, and why on hover; a named row shows the name. Usage: node who_cell_check.js <static dir>. Exit 1 when one is wrong.
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n')
  + '\n' + grab(read('faxes.js'), /const FAX_KINDS = [^\n]*\n/);
let names = true;
const ctx = { console, state: {}, api: async () => ({}), render: async () => {}, openDetail: () => {}, closeDetail: () => {}, showPhi: () => names };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js')]) vm.runInContext(src, ctx);
const BRIEF = { today: '2026-11-22', work_types: [], claim_kinds: {}, labels: {} };
const base = { status: 'open', work_state: 'work_now', payer_group: 'Plan A', shortfall_cents: 12345, appeal_deadline: '2027-03-01' };
const row = x => Object.assign({}, base, x);
const whoCell = h => { const m = h.match(/<td class="who"><span class="l1">([\s\S]*?)<\/span><span class="l2">/); return m ? m[1] : ''; };
const cases = {
  pattern: row({ finding_id: 'p1', signal: 'CONTRACT_RATE_GAP', procedure_code: '11102', owner_work: true }),
  fee: row({ finding_id: 'p2', signal: 'FEE_SKIM', payment_date: '2026-11-03', owner_work: true }),
  unposted: row({ finding_id: 'p3', signal: 'REMIT_NOT_POSTED', payment_date: '2026-10-20', service_date: '2026-10-01' }),
  one_claim: row({ finding_id: 'p4', signal: 'NO_ANSWER', patient_control_number: 'CB0000777C017', service_date: '2026-09-14' }),
  ema_only: row({ finding_id: 'p5', signal: 'EMA_DENIED', service_date: '2026-09-14', procedure_code: '99213', ema_link: '7001' }),
  named: row({ finding_id: 'p6', signal: 'DENIED_AUTH', patient_control_number: 'CB0000778C017', claim_key: 'k1', patient: 'TESTMAN, ALPHA' }),
};
const out = {};
for (const n of [true, false]) {
  names = n;
  for (const [k, r] of Object.entries(cases)) out[(n ? 'on_' : 'off_') + k] = whoCell(ctx.rowHtml(BRIEF, r, {}));
}
const ok = /Many claims/.test(out.on_pattern) && /Many claims/.test(out.off_pattern)
  && /Payment of /.test(out.on_fee) && /Payment of /.test(out.off_fee) && /Payment of /.test(out.on_unposted)
  && !/Name not on file/.test(out.on_pattern + out.on_fee + out.on_unposted)
  && /Name not on file/.test(out.on_one_claim) && /title="Nothing RemitWatch has read names this patient yet/.test(out.on_one_claim)
  && /Name not on file/.test(out.on_ema_only) && /Claim CB0000777C017/.test(out.off_one_claim) && /Patient not shown/.test(out.off_ema_only)
  && /TESTMAN, ALPHA/.test(out.on_named);
// the panel's first rows (index.html claimWhoRows): a claim named from another source has no Claim row, never an empty
// "EMA claim ID" (review of 7 Dec 2026); a claim with its own remittance keeps it
const cwr = grab(html, /function claimWhoRows\(f, cl, phi\)\{[\s\S]*?\n\}/);
vm.runInContext(cwr, ctx);
const panel = {};
for (const src of ['from_ema', 'from_remit', 'from_sent', 'from_ar', 'from_ledger']) {
  panel[src] = ctx.claimWhoRows({patient_control_number: null}, {patient: 'TESTMAN, ALPHA', [src]: true}, true);
}
panel.own = ctx.claimWhoRows({patient_control_number: 'CB0000778C017'}, {patient: 'TESTMAN, ALPHA', payer_claim_control_number: 'P1'}, true);
const panelOk = Object.entries(panel).every(([k, h]) => k === 'own' ? /EMA claim ID <b>CB0000778C017/.test(h) : !/EMA claim ID/.test(h));
console.log(JSON.stringify(out));
process.exit(ok && panelOk ? 0 : 1);
