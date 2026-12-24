// A price's alerts and a new plan's on the pages (tests/test_price_alerts.py): the card of the Alerts page, and the "Payer change" line above the worklist of
// underpayments. Usage: node price_alert_page_check.js <static dir> < the alerts as JSON. Prints {cards: {kind: {words, buttons}}, line: {kind: the line with
// that alert alone}}. Invented figures only.
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const html = read('index.html'), alerts = JSON.parse(fs.readFileSync(0, 'utf8'));
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const plansOf = [^\n]*\n/, /const esc = [^\n]*\n/, /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n')
  + '\n' + grab(read('faxes.js'), /const FAX_KINDS = [^\n]*\n/);
const ctx = { console, URLSearchParams, state: { brief: {}, filt: {}, meta: {}, lim: {} }, document: { querySelector: () => null, querySelectorAll: () => [] },
  localStorage: { getItem: () => null, setItem: () => {} }, window: { scrollY: 0 } };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js')]) vm.runInContext(src, ctx);
const text = h => String(h).replace(/<\/(td|tr|h2|li|div|span|button)>/g, ' | ').replace(/<[^>]*>/g, '').replace(/&#39;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();
const cards = {}, line = {};
for (const a of alerts) {
  const card = ctx.alertCard(a);
  cards[a.kind] = { words: text(card), buttons: (card.match(/<button[^>]*>[^<]*/g) || []).map(b => b.replace(/<[^>]*>/, '')) };
  ctx.state.alertsNew = [a];
  line[a.kind] = text(ctx.fixOnce('contracts', { contracts: {}, fees: {} }).line || '');
}
console.log(JSON.stringify({ cards, line }));
