// The Data tab's check on remittances that never came (static/today.js), invented payers: what to ask for is a list, a line a
// payer, the button copies the whole of it as one request, what shows it is folded, and every value of the server is escaped. A
// check without such a list is drawn as before. Usage: node missing_asks_check.js <static dir>. Exit 1 when one is wrong.
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/].map(re => grab(html, re)).join('\n');
const ctx = { console, state: {}, api: async () => ({}), render: async () => {}, openDetail: () => {}, closeDetail: () => {}, showPhi: () => false };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js')]) vm.runInContext(src, ctx);
const never = { key: 'missing_remits', ok: false, title: 'Remittances from 2 payers never came', who: 'Billing lead: ask TriZetto', detail: 'To ask for: all of it', asks_for: 'remittances (835 files)',
  asks: [{ who: 'Every payer', what: 'every remittance dated Jun 5 to Jun 6, 2025' }, { who: 'Plan <A>', what: 'every remittance dated on a Saturday since Sep 6, 2025' }],
  shown: ['Plan <A>: 12 claims have none.', 'Plan B: 3 claims have none.'] };
const feed = { key: 'feed', ok: true, title: 'Remittances are current', detail: 'The newest is of yesterday.' };
const files = { key: 'missing_claim_files', ok: false, title: 'Claim files are missing for 1 day', who: 'Billing lead: download them', asks_for: 'claim files (837 files)',
  asks: [{ who: 'Claim files', what: 'all of those made on Jun 5, 2025' }], shown: [] };
const button = { dataset: { copyAsks: 'missing_remits' } }, second = { dataset: { copyAsks: 'missing_claim_files' } };
const el = { innerHTML: '', querySelectorAll: q => q === '[data-copy-asks]' ? [button, second] : [] };
let copied = null;
ctx.brief = async () => ({ health: [feed, never, files] });
ctx.dtCopy = (text, b) => { copied = [text, b === button]; };
(async () => {
  await ctx.dataChecks(el);
  button.onclick();
  const h = el.innerHTML, wrong = [];
  const is = (what, ok) => { if (!ok) wrong.push(what); };
  is('a line a payer', (h.match(/<li>/g) || []).length === 3 && h.includes('<li><b>Every payer</b>: every remittance dated Jun 5 to Jun 6, 2025</li>'));
  is('escaped', h.includes('Plan &lt;A&gt;') && !h.includes('Plan <A>'));
  is('one button', (h.match(/data-copy-asks="missing_remits"/g) || []).length === 1);
  is('the evidence folded', /<details[^>]*><summary>What shows it<\/summary>[\s\S]*12 claims have none[\s\S]*3 claims have none[\s\S]*<\/details>/.test(h));
  is('the list once', !h.includes('To ask for: all of it') && h.includes('Billing lead: ask TriZetto'));
  is('another check as before', h.includes('<b>Remittances are current</b><div class="small">The newest is of yesterday.</div>'));
  is('the request', copied && copied[1] && copied[0] === 'Please send these remittances (835 files) again:\n- Every payer: every remittance dated Jun 5 to Jun 6, 2025\n'
    + '- Plan <A>: every remittance dated on a Saturday since Sep 6, 2025');
  second.onclick();
  is('the request for claim files', copied[1] === false && copied[0] === 'Please send these claim files (837 files) again:\n- Claim files: all of those made on Jun 5, 2025');
  is('nothing to fold', (h.match(/<details/g) || []).length === 1);
  console.log(wrong.length ? 'wrong: ' + wrong.join('; ') : 'ok');
  process.exit(wrong.length ? 1 : 0);
})().catch(e => { console.log(String(e && e.stack || e)); process.exit(1); });
