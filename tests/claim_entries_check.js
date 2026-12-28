// Medicare's entries on a whole check (invented data): "Find a claim" says of each whether the payer took money or gave it, in
// words and in the spreadsheet's sign, and of one that names no claim that it is there by its amount. And what it says of a claim that a
// question of the owner's lists: a drug that went out at a token charge is no line at a payer's lower rate.
// Usage: node claim_entries_check.js <static dir>. Exit 1 when one is wrong.
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n')
  + '\n' + grab(read('faxes.js'), /const FAX_KINDS = [^\n]*\n/);
let sheet = '';
const link = { click(){}, remove(){} };
const ctx = { console, state: {}, api: async () => ({}), render: async () => {}, openDetail: () => {}, closeDetail: () => {}, setTimeout: () => {},
              Blob: class { constructor(parts){ sheet = parts.join(''); } }, URL: { createObjectURL: () => 'x', revokeObjectURL: () => {} },
              document: { createElement: () => link, body: { appendChild(){} } } };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js'), read('claim.js')]) vm.runInContext(src, ctx);
const entry = (reason_code, amount_cents, x) => Object.assign({ reason_code, amount_cents, payment_date: '2026-06-05', payer_name: 'PLAN A', trace_number: 'T1', reference: '' }, x);
const cases = {
  carried: entry('FB', -12000), balance_taken: entry('FB', 12000), withheld: entry('WO', 12000), back: entry('WO', -12000), held: entry('J1', 12150),
  returned: entry('72', -12000, { settled: true }), rest: entry('C5', -150, { settled: true }), interest: entry('L6', -45), unknown: entry('ZZ', 700),
  // (what an entry really brought: nothing, a refund the practice had sent, or less than it says)
  put_off: entry('WO', -12000, { came_cents: 0 }), refunded: entry('72', -12000, { came_cents: 0 }), in_part: entry('72', -12000, { came_cents: 5000, settled: true }),
};
const words = Object.fromEntries(Object.entries(cases).map(([k, p]) => [k, ctx.plbWords(p)]));
ctx.claimCsv({ bill: 'CB0000400', remits: [], taken_back: Object.values(cases) });
const cells = sheet.split('\n').slice(1).map(l => l.split(',').map(c => c.replace(/^"|"$/g, '')));
const signs = Object.fromEntries(Object.keys(cases).map((k, i) => [k, (cells[i] || []).find(c => /^-?\d+\.\d\d$/.test(c))]));
const taken = ['balance_taken', 'withheld', 'held', 'unknown'], given = ['carried', 'back', 'returned', 'rest', 'interest', 'put_off', 'refunded', 'in_part'];
const ok = /no money moved/i.test(words.carried) && !/Taken back|Held back/.test(words.carried + words.back + words.returned + words.rest + words.interest)
  && /Taken back/.test(words.withheld) && /Taken back/.test(words.balance_taken) && /Held back/.test(words.held)
  && ['back', 'returned', 'rest'].every(k => /Given back/.test(words[k]))
  && ['returned', 'rest'].every(k => /names no claim/.test(words[k])) && !/names no claim/.test(words.back) && words.unknown === 'ZZ'
  && /no money came/.test(words.put_off) && !/refund/i.test(words.put_off) && /refund from the practice/i.test(words.refunded) && /no money came/.test(words.refunded)
  && ![words.put_off, words.refunded].some(w => /Given back/.test(w)) && /Given back: \$50\.00 came/.test(words.in_part)
  && taken.every(k => String(signs[k]).startsWith('-')) && given.every(k => signs[k] && !String(signs[k]).startsWith('-'));
const listed = signal => ctx.claimItemHtml({ bill: 'CB0000400', remits: [] }, { via: 'pattern', signal, claim_deadline: '2027-03-20', line_keys: ['a'], finding_id: 'x',
  status: 'open', procedure_code: 'J7777', shortfall_cents: 1199920 }, null);
const drug = listed('DRUG_TOKEN_CHARGE'), rate = listed('SECOND_RATE');
const said = /the drug on this claim went out at a token charge/.test(drug) && !/lower rate/.test(drug) && /routine lower rate/.test(rate) && !/token charge/.test(rate);
console.log(JSON.stringify({ words, signs, drug }));
process.exit(ok && said ? 0 : 1);
