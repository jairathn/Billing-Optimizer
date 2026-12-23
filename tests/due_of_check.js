// The Work row's Due cell for given rows, as the page draws it (desk.js dueOf), on a given practice day. Invented rows only.
// Usage: node due_of_check.js <static dir> <today> <rows.json>. Prints a JSON list of {l1, l2, cls, closed, title, panel, box, notes, facts}: the
// panel's own date box for the same row (features.js panelDue), the text of the box drawn where its explanation fails (today.js whatToDoHtml),
// and of the panel's notes and its table of facts (features.js drawerExtras).
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n')
  + '\n' + grab(read('faxes.js'), /const FAX_KINDS = [^\n]*\n/);
const today = process.argv[3];
const ctx = { console, state: {brief: {today}, meta: {}}, api: async () => ({}), render: async () => {}, openDetail: () => {}, closeDetail: () => {} };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js')]) vm.runInContext(src, ctx);
const BRIEF = { today, work_types: [], claim_kinds: {}, labels: {} };
ctx.STATUS_WORDS = { open: 'To do' };
const text = h => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
// the "What to do" box the page draws where an item's explanation could not be worked out (today.js whatToDoHtml)
const boxOf = r => { ctx.state.brief = { today, work_types: [], claim_kinds: {}, labels: { [r.signal]: { label: 'Invented', short: 'Invented', next: 'Do it' } } };
  try { return text(ctx.whatToDoHtml(r)); } catch (e) { return 'not drawn: ' + e.message; } };
const extras = r => { try { const x = ctx.drawerExtras(r, {events: [], packets: []}); return {notes: text(x.notes), facts: text(x.facts)}; } catch (e) { return {notes: 'not drawn: ' + e.message}; } };
const rows = JSON.parse(fs.readFileSync(process.argv[4], 'utf8'));
console.log(JSON.stringify(rows.map(r => { const d = ctx.dueOf(BRIEF, r), p = ctx.panelDue(r, null); return {l1: d.l1, l2: d.l2, cls: d.cls, closed: !!d.closed, title: d.title, panel: [p.label, p.day, p.words], box: boxOf(r), ...extras(r)}; })));
