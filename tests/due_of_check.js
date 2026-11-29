// The Work row's Due cell for given rows, as the page draws it (desk.js dueOf), on a given practice day. Invented rows only.
// Usage: node due_of_check.js <static dir> <today> <rows.json>. Prints a JSON list of {l1, l2, cls}.
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n')
  + '\n' + grab(read('faxes.js'), /const FAX_KINDS = [^\n]*\n/);
const today = process.argv[3];
const ctx = { console, state: {brief: {today}}, api: async () => ({}), render: async () => {}, openDetail: () => {}, closeDetail: () => {} };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js')]) vm.runInContext(src, ctx);
const BRIEF = { today, work_types: [], claim_kinds: {}, labels: {} };
const rows = JSON.parse(fs.readFileSync(process.argv[4], 'utf8'));
console.log(JSON.stringify(rows.map(r => { const d = ctx.dueOf(BRIEF, r); return {l1: d.l1, l2: d.l2, cls: d.cls}; })));
