// The Data tab's check on remittances that never came (static/today.js), invented payers: what to ask for is a list, a line a
// payer, the button copies the whole of it as one request, what shows it is folded, and every value of the server is escaped. A
// check without such a list is drawn as before. The panel of payments with no remittance (static/data.js) copies its request in
// the same words. Usage: node missing_asks_check.js <static dir>. Exit 1 when one is wrong.
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/].map(re => grab(html, re)).join('\n');
const ctx = { console, state: {}, URLSearchParams, qs: o => new URLSearchParams(o).toString(), api: async p => ({ count: paid.length, rows: p.includes('page=1') ? paid : [] }), render: async () => {}, openDetail: () => {}, closeDetail: () => {}, showPhi: () => false };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('data.js')]) vm.runInContext(src, ctx);
// payments EMA posted with no remittance on file: two checks of a payer, then one
let paid = [{ check_number: 'TESTA1', first_posted: '2026-08-03', payer: 'TESTCARE LIFE', cents: 12345 },
  { check_number: 'TESTA2', first_posted: '2026-08-04', payer: 'TESTCARE LIFE', cents: 6789 }];
const never = { key: 'missing_remits', ok: false, title: 'Remittances from 2 payers never came', who: 'Billing lead: ask TriZetto', detail: 'To ask for: all of it', asks_for: 'remittances (835 files)',
  asks: [{ who: 'Every payer', what: 'every remittance dated Jun 5 to Jun 6, 2025' }, { who: 'Plan <A>', what: 'every remittance dated on a Saturday since Sep 6, 2025' }],
  shown: ['Plan <A>: 12 claims have none.', 'Plan B: 3 claims have none.'] };
const feed = { key: 'feed', ok: true, title: 'Remittances are current', detail: 'The newest is of yesterday.' };
const files = { key: 'missing_claim_files', ok: false, title: 'Claim files are missing for 1 day', who: 'Billing lead: download them', asks_for: 'claim files (837 files)',
  asks: [{ who: 'Claim files', what: 'all of those made on Jun 5, 2025' }], shown: [] };
const button = { dataset: { copyAsks: 'missing_remits' } }, second = { dataset: { copyAsks: 'missing_claim_files' } };
const el = { innerHTML: '', querySelectorAll: q => q === '[data-copy-asks]' ? [button, second] : [] };
let copied = null;
// a file TriZetto sends again must not reach ModMed twice: its payments could be posted twice
const ASK = what => `Please send copies of these ${what} to us only, not to ModMed again. If you can't keep them from ModMed, please don't send anything and tell us what else you can do.\n`;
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
  is('the request', copied && copied[1] && copied[0] === ASK('remittances (835 files)') + '- Every payer: every remittance dated Jun 5 to Jun 6, 2025\n'
    + '- Plan <A>: every remittance dated on a Saturday since Sep 6, 2025');
  second.onclick();
  is('the request for claim files', copied[1] === false && copied[0] === ASK('claim files (837 files)') + '- Claim files: all of those made on Jun 5, 2025');
  is('nothing to fold', (h.match(/<details/g) || []).length === 1);
  const gap = { payer_group: 'Testcare', month: '2026-08', cause: 'feed_gap', cents: 19134 };
  const two = await ctx.dtRequestText(gap);
  is('the panel asks for copies ModMed does not get', two === 'Please send copies of the 835 remittances for these 2 checks from Testcare, posted in August 2026 ($191.34 in all), to us only, not to ModMed again. '
    + "If you can't keep them from ModMed, please don't send anything and tell us what else you can do.\n"
    + '- check TESTA1, posted 2026-08-03, TESTCARE LIFE, $123.45\n- check TESTA2, posted 2026-08-04, TESTCARE LIFE, $67.89');
  paid = paid.slice(0, 1);
  const lone = await ctx.dtRequestText(Object.assign({}, gap, { cents: 12345 }));
  is('one check', lone.startsWith('Please send a copy of the 835 remittance for this check from Testcare, posted in August 2026 ($123.45), to us only, not to ModMed again. '
    + "If you can't keep it from ModMed, please don't send anything and tell us what else you can do.\n- check TESTA1"));
  const none = await ctx.dtRequestText(Object.assign({}, gap, { cause: 'no_era' }));
  is('a payer that sends none is to be set up', none.startsWith('Please set up electronic remittances (835) for Testcare. This payment posted in August 2026 came with no remittance:'));
  console.log(wrong.length ? 'wrong: ' + wrong.join('; ') : 'ok');
  process.exit(wrong.length ? 1 : 0);
})().catch(e => { console.log(String(e && e.stack || e)); process.exit(1); });
