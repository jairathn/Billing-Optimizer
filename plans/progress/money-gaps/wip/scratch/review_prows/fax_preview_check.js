// Review probe (invented data): the next step's "Fax it to the payer" (features.js xpFaxPreview) for a rate request, which
// needs no packet (the letter alone), on an item hindsight put back on Work now (touched_unsettled, route rate, no block).
// Usage: node fax_preview_check.js <static dir> <brief.json>
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n');
const BRIEF = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const els = {};
const el = id => els[id] || (els[id] = { id, innerHTML: '', textContent: '', className: '', open: false, dataset: {},
  classList: { add() {}, remove() {}, contains: () => true }, scrollIntoView() {}, querySelector: q => el(q.replace('#', '')),
  querySelectorAll: () => [] });
const ctx = { console, state: { brief: BRIEF, meta: {} }, api: async () => ({ letter: 'LETTER' }), post: async () => ({}), render: async () => {},
              openDetail: () => {}, closeDetail: () => {}, showPhi: () => false, $: q => el(q.replace('#', '')) };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js'), read('faxes.js')]) vm.runInContext(src, ctx);
const d = { querySelector: q => el('d_' + q.replace('#', '')) };
(async () => {
  const out = {};
  for (const rule of ['open', 'touched_unsettled']) {
    for (const k of Object.keys(els)) delete els[k];
    const f = { finding_id: 'r1', signal: 'UNDERPAID_VS_OWN_RATE', actionable: 'appeal', status: 'open', state_rule: rule, payer_group: 'Plan A',
                shortfall_cents: 4000, claim_key: 'k1' };
    await ctx.xpFaxPreview(f, [], d);
    out[rule] = { asked_for_a_packet: /Build the packet first/.test(el('d_fxOneMsg').textContent + el('d_xpErr').textContent),
                  preview_open: /Send the fax/.test(el('modalBox').innerHTML) };
  }
  console.log(JSON.stringify(out));
})().catch(e => { console.error(e); process.exit(1); });
