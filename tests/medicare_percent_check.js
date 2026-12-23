// Bigger wins (Raise the rates), Contracts (Every insurer against Medicare, and the box beside its list) and Today's line, drawn from
// one answer of insights.contract_levers (tests/test_one_medicare_percent.py). Usage: node medicare_percent_check.js <static dir> < the
// contracts as JSON. Prints {wins, contracts, box, today}: the words of each. Invented figures only.
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const html = read('index.html'), contracts = JSON.parse(fs.readFileSync(0, 'utf8'));
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const plansOf = [^\n]*\n/, /const esc = [^\n]*\n/, /function qs\(o\)[^\n]*\n/, /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n')
  + '\n' + grab(read('faxes.js'), /const FAX_KINDS = [^\n]*\n/);
const BRIEF = { ready: true, contracts, fees: {}, causes: [] };
const api = async url => url.startsWith('/api/rates/matrix') ? { codes: ['99213'], payers: [] } : { rows: [], items: [] };
const el = () => ({ querySelector: () => el(), querySelectorAll: () => [], innerHTML: '', dataset: {} });
const ctx = { console, URLSearchParams, state: { brief: BRIEF, run: 1, filt: {}, meta: {}, lim: {} }, api, render: async () => {}, openDetail: () => {}, closeDetail: () => {},
  showPhi: () => false, document: { querySelector: () => null, querySelectorAll: () => [] }, localStorage: { getItem: () => null, setItem: () => {} }, window: { scrollY: 0 } };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js')]) vm.runInContext(src, ctx);
vm.runInContext('brief = async () => state.brief;', ctx);
const text = h => String(h).replace(/<select[\s\S]*?<\/select>/g, '').replace(/<\/(td|th|tr|h2|li|div)>/g, ' | ').replace(/<[^>]*>/g, '').replace(/&#39;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, '&').replace(/\s+/g, ' ');
(async () => {
  const wins = el(), detail = el();
  await ctx.winsTab(wins).catch(() => {});            // (its later panels ask for more than this test has: the first ones are drawn)
  await ctx.contractsDetails(detail, BRIEF);
  console.log(JSON.stringify({ wins: text(wins.innerHTML), contracts: text(detail.innerHTML), box: text(ctx.fixOnce('contracts', BRIEF).side || ''), today: text(ctx.winsTeaser(BRIEF)),
    links: [wins, detail].map(e => (e.innerHTML.match(/href="#insurers"/g) || []).length) }));
})().catch(e => { console.error(e); process.exit(2); });
