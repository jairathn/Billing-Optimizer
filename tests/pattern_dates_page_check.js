// The page's own drawer notes (features.js drawerExtras) and "What to do" box (today.js whatToDoHtml) for given items, on a
// given practice day (the brief's today, as siteDay reads it). Invented items only.
// Usage: node pattern_dates_page_check.js <static dir> <today> <items.json>. Prints a JSON list of {drawer, todo}.
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n')
  + '\n' + grab(read('faxes.js'), /const FAX_KINDS = [^\n]*\n/);
const today = process.argv[3];
// the brief as the page holds it once read: the practice's day, and no labels or work types of its own (the box's words for
// a signal fall back to its name: only the dates are read here)
const ctx = { console, state: {brief: {today, labels: {}, work_types: [], claim_kinds: {}}}, api: async () => ({}), render: async () => {},
              openDetail: () => {}, closeDetail: () => {} };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js')]) vm.runInContext(src, ctx);
const items = JSON.parse(fs.readFileSync(process.argv[4], 'utf8'));
// the drawer shows the notes, then folds the facts and the note builder: all of it is the drawer's text
const whole = x => typeof x === 'string' ? x : [x.notes, x.facts, x.builder].join('');
console.log(JSON.stringify(items.map(f => ({drawer: whole(ctx.drawerExtras(f, {})), todo: ctx.whatToDoHtml(f, '')}))));
