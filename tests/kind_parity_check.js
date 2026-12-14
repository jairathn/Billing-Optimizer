// Every row's kind of work on the page (today.js kindFor) is the server's (insights.work_type) for the signal, action,
// reason code and state rule of each case the test gives, with the server's answer beside it. The row's badge, its date's
// verb (desk.js dueOf) and its fax paths read that kind, so a row says what the list and the count it sits in say. The
// review of 11 Dec 2026: a denial only EMA saw (EMA_DENIED), which the server works like a whole claim denied
// (insights.CLAIM_DENIALS: by its action, else by its reason), was read by its label alone on the page, so a CO-50 one
// counted under "Appeal with the visit note" showed "Check first" and "Decide by" on its row (invented data).
// A case may carry a sixth value, the item's later window's kind (late_kind, for state_rule 'open_late'), which both read.
// Usage: node kind_parity_check.js <static dir> <brief.json> <cases.json>. Exit 1 when one differs.
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n');
const BRIEF = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const CASES = JSON.parse(fs.readFileSync(process.argv[4], 'utf8'));
const ctx = { console, state: { brief: BRIEF }, api: async () => ({}), render: async () => {}, openDetail: () => {}, closeDetail: () => {}, showPhi: () => false };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js')]) vm.runInContext(src, ctx);
const wrong = [];
for (const [signal, actionable, carc, state_rule, want, late_kind] of CASES) {
  const got = ctx.kindFor(BRIEF, { signal, actionable, carc, state_rule, late_kind });
  if (got !== want) wrong.push({ signal, actionable, carc, state_rule, late_kind, want, got });
}
const signals = [...new Set(wrong.map(w => w.signal))];
console.log(JSON.stringify({ cases: CASES.length, wrong: wrong.length, signals, first: wrong.slice(0, 5) }));
process.exit(CASES.length && !wrong.length ? 0 : 1);
