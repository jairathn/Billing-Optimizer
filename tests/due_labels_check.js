// The Work row's Due column (desk.js dueOf) for rows the API served, on a given practice's day (invented data).
// Usage: node due_labels_check.js <static dir> <rows.json> <day>. Prints {finding_id: {l1, l2, cls, closed}} as one JSON line.
const fs = require('fs'), vm = require('vm'), path = require('path');
const [dir, rowsFile, day] = process.argv.slice(2);
const read = f => fs.readFileSync(path.join(dir, f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n')
  + '\n' + grab(read('faxes.js'), /const FAX_KINDS = [^\n]*\n/);
const ctx = { console, state: {brief: {today: day}}, api: async () => ({}), render: async () => {}, openDetail: () => {}, closeDetail: () => {} };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js')]) vm.runInContext(src, ctx);
const rows = JSON.parse(fs.readFileSync(rowsFile, 'utf8'));
const labels = {};
for (const r of rows) labels[r.signal] = { label: 'Invented label', work: 'check' };
const BRIEF = { today: day, work_types: [], claim_kinds: {}, labels };
const out = {};
for (const r of rows) { const d = ctx.dueOf(BRIEF, r); out[r.finding_id] = { l1: d.l1, l2: d.l2, cls: d.cls, closed: !!d.closed }; }
console.log(JSON.stringify(out));
