// "Find a claim" in words (25 Dec 2026, invented data): a claim nobody answered is listed with whom it went to and when,
// and its page opens saying so; a claim answered keeps its payers; a search nothing matches names every place looked in.
// Usage: node claim_find_check.js <static dir>. Exit 1 when one is wrong.
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = re => { const m = html.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money2 = [^\n]*\n/, /const esc = [^\n]*\n/].map(grab).join('\n');
let answer = null, shown = null;
const el = () => ({ focus() {}, querySelector: () => null, querySelectorAll: () => [], classList: { add() {} } });
const drawer = { classList: { add() {} }, inert: true, querySelector: s => (s === '#closeD' ? el() : null), querySelectorAll: () => [],
  set innerHTML(x) { shown = x; }, get innerHTML() { return shown; } };
const day = d => new Date(d + 'T12:00:00Z').toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' });
const ctx = { console, state: {}, document: { activeElement: null }, $: () => drawer, closeDetail() {}, openDetail() {}, api: async () => answer,
  longDate: day, pl: (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`, num: n => String(n), mods: () => '', STATUS_WORDS: {}, encodeURIComponent,
  rowLabelOf: (b, f) => ({ label: f.signal }), closesText: () => ({ text: '', cls: '' }) };
vm.createContext(ctx);
vm.runInContext(helpers + read('claim.js'), ctx);
const row = x => Object.assign({ patient: 'AB', bill: 'CB0000951', claim_ids: ['CB0000951C017'], payers: [], remits: 0, last_payment: null, sent: null, open_findings: 1 }, x);
const claim = x => Object.assign({ bill: 'CB0000951', claim_ids: ['CB0000951C017'], answered: [], sent: null, remits: [], findings: [], taken_back: [], ema: [], patient: 'AB' }, x);
const SENT = { claim_id: 'CB0000951C017', payer: 'TESTGAP <HEALTH>', on: '2026-09-16' };
const text = () => shown.replace(/<[^>]*>/g, ' ').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/\s+/g, ' ');
const wrong = [];
const want = (name, ok) => { if (!ok) wrong.push([name, text().slice(0, 400)]); };
(async () => {
  answer = { items: [row({ sent: SENT }), row({ bill: 'CB0000952' }), row({ bill: 'CB0000953', payers: ['TESTCARE LIFE'], remits: 2, last_payment: '2026-10-05' })], more: true };
  await ctx.findClaim('CB000095');
  want('sent and not answered', /sent to TESTGAP <HEALTH> on Sep 16, 2026, no remittance yet/.test(text()));
  want('in EMA alone', /CB0000952 AB no remittance yet/.test(text()));
  want('answered', /TESTCARE LIFE Oct 5, 2026/.test(text()));
  want('more than shown', /More than 25 claims match “CB000095”: type more of it\. Here are 25 of them:/.test(text()));
  want('escaped', !shown.includes('TESTGAP <HEALTH>'));
  answer = { items: [], more: false };
  await ctx.findClaim('CB0000999');
  want('nothing matches', /Nothing matches “CB0000999”: no remittance, no claim file \(837\) we sent and none of EMA's reports\./.test(text()));
  answer = claim({ sent: SENT });
  await ctx.openClaim('CB0000951');
  want('its page', /Sent to TESTGAP <HEALTH> on Sep 16, 2026, no remittance in the files yet\./.test(text()));
  answer = claim({ ema: [{ claim_status: 'Submitted', posted_date: '2026-09-20', claim_id: 'CB0000951C017', family: 'x' }] });
  await ctx.openClaim('CB0000951');
  want('its page, from EMA alone', /No remittance in the files yet; EMA says Submitted as of Sep 20, 2026\./.test(text()));
  console.log(JSON.stringify(wrong));
  process.exit(wrong.length ? 1 : 0);
})();
