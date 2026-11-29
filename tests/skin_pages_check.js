// The owner's skin substitute policy on the pages (invented data): Today's one quiet line and the Write-off policy page's
// panel, drawn from the figure the API gives (results.skin_policy_figure, api_ema.skin_view). Today's line says the total,
// opens the list and says the items are not in Work now; nothing when no item is set aside. The policy panel says the
// state, the money set aside and still inside a window, who switched it and when, and the switch; turned off, the items
// whose windows closed while it was on are still named as let go by it. Usage: node skin_pages_check.js <static dir>.
// Exit 1 when a page says the wrong thing.
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n')
  + '\n' + grab(read('faxes.js'), /const FAX_KINDS = [^\n]*\n/);
const ctx = { console, state: {brief: {today: '2026-11-28', tz: 'America/New_York'}}, api: async () => ({}), render: async () => {},
              openDetail: () => {}, closeDetail: () => {} };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js'), read('policy.js')]) vm.runInContext(src, ctx);
const BASIS = "Not pursued: the owner's decision for skin substitutes (28 Nov 2026)";
const fig = { on: true, n: 3, cents: 525000, recoverable_n: 1, recoverable_cents: 25000, basis: BASIS };
const line = ctx.tdSkinHtml({ skin_policy: fig });
const none = ctx.tdSkinHtml({ skin_policy: Object.assign({}, fig, { n: 0, cents: 0 }) }) + ctx.tdSkinHtml({});
const view = (on, n, extra) => Object.assign({ on, by: 'the owner', at: '2026-11-28', default: !extra, history: extra || [], pending: false,
  basis: BASIS, scope: 'Skin substitute products and their application codes on the same bill and day.',
  items: { n, cents: n ? 525000 : 0, recoverable_n: n ? 1 : 0, recoverable_cents: n ? 25000 : 0, written_off_cents: 0 } });
// on: the owner's switch on file (off by default since the owner's decision of 29 Nov 2026, the default panel below)
const turnedOn = [{ on: true, by: 'the owner', at: '2026-11-28T15:00:00+00:00' }];
const onPanel = ctx.polSkinHtml(view(true, 3, turnedOn));
const offDefault = ctx.polSkinHtml(view(false, 0));
const switched = [{ on: false, by: 'Owner Test', at: '2027-03-01T20:00:00+00:00' }];
const offPanel = ctx.polSkinHtml(view(false, 2, switched));
const offEmpty = ctx.polSkinHtml(view(false, 0, switched));
const text = h => h.replace(/<[^>]+>/g, '');
// turned off a minute ago, no analysis since (pending; review b-4): the 3 items it still holds are all inside a window, so
// they go back to Work now at the next analysis; nothing says their windows closed, and Today says the policy is off
const pending = Object.assign(view(false, 3, switched), { pending: true,
  items: { n: 3, cents: 127116, recoverable_n: 3, recoverable_cents: 127116, written_off_cents: 0 } });
const pendingPanel = text(ctx.polSkinHtml(pending));
const pendingToday = text(ctx.tdSkinHtml({ skin_policy: { on: false, n: 3, cents: 127116, recoverable_n: 3, recoverable_cents: 127116, basis: BASIS } }));
// the same on a serverless host: nothing runs until someone presses Run the analysis now (review b-8)
ctx.state.meta = { mode: 'serverless' };
const pendingVercel = text(ctx.polSkinHtml(pending));
ctx.state.meta = undefined;
// with no owner's password set on the site, nobody can switch it, and the panel says so (review b-7)
const noOwner = ctx.polSkinHtml(Object.assign(view(true, 3, turnedOn), { owner_set: false }));
const out = {
  pending_puts_back: /The next analysis puts 3 items, \$1,271 \(est\.\) back in Work now/.test(pendingPanel)
    && !/whose windows closed while it was on/.test(pendingPanel) && /The next analysis applies the change\./.test(pendingPanel),
  pending_today_off: /the owner turned the policy off/.test(pendingToday) && /puts 3 items, \$1,271, back in Work now/.test(pendingToday)
    && !/set aside by the owner's decision/.test(pendingToday),
  pending_vercel_press: /Press Run the analysis now on the Data tab to apply it\./.test(pendingVercel)
    && !/Press Run the analysis now/.test(pendingPanel),
  no_owner_password: /id="polSkinSwitch" disabled/.test(noOwner) && /REMITWATCH_OWNER_PASSWORD/.test(noOwner)
    && /nobody can switch it until one is/.test(text(noOwner)) && !/disabled/.test(onPanel),
  today_line: /Skin substitutes, not pursued: \$5,250 \(3 items\)/.test(text(line)) && /data-skin-go/.test(line) && /Not in Work now/.test(line),
  today_window: /\$250 of it still inside a window/.test(text(line)),
  today_basis_on_hover: line.includes(`title="${BASIS.replace(/'/g, '&#39;')}"`) || line.includes(`title="${BASIS}"`),
  today_quiet_when_none: none === '',
  policy_on: /not pursued/.test(onPanel) && /Turn it off/.test(onPanel) && /3 items, \$5,250 \(est\.\)/.test(text(onPanel))
    && /\$250 of it still inside a window/.test(text(onPanel)) && /Turned on by the owner on Nov 28, 2026/.test(text(onPanel)),
  // never switched on (the owner's decision of 29 Nov 2026): off, the label, what turning it on does, the owner's password
  policy_off_by_default: /Skin substitutes: pursued/.test(offDefault) && /Off: skin substitute items are worked like any other, in Work now while inside their windows/.test(text(offDefault))
    && /Skin substitute label/.test(text(offDefault)) && /Turning the policy on \(the owner's password\) sets aside/.test(text(offDefault))
    && /never as given up/.test(text(offDefault)) && /the owner's decision of Nov 29, 2026/.test(text(offDefault))
    && />Turn it on</.test(offDefault) && !/Turn it on again/.test(offDefault) && !/polSkinList/.test(offDefault),
  policy_off_keeps_closed: /Turn it on again/.test(offPanel) && /worked like any other/.test(offPanel)
    && /2 items, \$5,250 \(est\.\) whose windows closed while it was on stay let go by it/.test(text(offPanel)) && /id="polSkinList"/.test(offPanel),
  policy_off_who_when: /Turned off by Owner Test on Mar 1, 2027/.test(text(offPanel)),
  policy_off_empty: !/polSkinList/.test(offEmpty) && /worked like any other/.test(offEmpty),
};
console.log(JSON.stringify(out));
process.exit(Object.values(out).every(Boolean) ? 0 : 1);
