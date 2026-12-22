// The Fees & takebacks page (desk.js feesDesk), drawn from invented answers of the site (the review of release 3): it opens on
// the takebacks to check, the Worklist's own Work now and follow-ups due whatever their age; each row names the day it is
// due by, dispute or claim, and only a row whose every window closed is gray.
// Usage: node fees_takebacks_check.js <static dir>. Prints {checks, rows, asked}; exit 1 when one is wrong.
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const html = read('index.html');
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n')
  + '\n' + grab(read('faxes.js'), /const FAX_KINDS = [^\n]*\n/);
const DAY = '2026-09-20', row = x => Object.assign({ status: 'open', work_state: 'work_now', state_rule: 'fees', signal: 'TAKEBACK',
  actionable: 'review', payer_group: 'Medicaid KY', shortfall_cents: 12000, payment_date: '2026-06-10' }, x);
const items = [
  row({ finding_id: 'inside', appeal_deadline: '2026-10-10', legal_deadline: '2027-04-01', closes_on: '2027-04-01' }),
  row({ finding_id: 'claim', appeal_deadline: '2026-07-10', legal_deadline: '2026-07-15', closes_on: '2027-04-01', late_until: '2027-04-01', late_kind: 'corrected', state_rule: 'open_late' }),
  row({ finding_id: 'over', appeal_deadline: '2026-07-10', legal_deadline: '2026-07-15', closes_on: '2026-07-15', work_state: 'expired', state_rule: 'expired' }),
  row({ finding_id: 'waits', appeal_deadline: '2026-07-10', closes_on: '2027-04-01', work_state: 'waiting', follow_up_on: '2026-10-23', state_rule: 'work_waiting' })];
const asked = [];
const api = async url => { asked.push(url);
  if (url.startsWith('/api/findings')) return { total: items.length, shortfall_cents: 48000, items };
  if (url.startsWith('/api/desk')) return { scope: { kinds: [{ piles: [{ payer: 'Medicaid KY', n: 4 }] }] } };
  if (url.startsWith('/api/fees/payers')) return { payers: [], payers12: 0, cents12: 0, cents: 0, asked: [], history: null };
  return {}; };
const el = () => ({ querySelector: () => null, querySelectorAll: () => [], innerHTML: '' });
const v = el();
v.querySelector = s => (s === '#fold' ? Object.assign(el(), { open: false, dataset: {} }) : null);
const BRIEF = { ready: true, work_types: [], work_again: {} };
const ctx = { console, URLSearchParams, state: { brief: BRIEF, run: 1, filt: {}, meta: {}, lim: {} }, api, render: async () => {}, openDetail: () => {}, closeDetail: () => {},
  showPhi: () => false, document: { querySelector: () => null, querySelectorAll: () => [] }, localStorage: { getItem: () => null, setItem: () => {} }, window: { scrollY: 0 } };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js')]) vm.runInContext(src, ctx);
vm.runInContext(`siteDay = () => '${DAY}'; daysUntil = d => d ? Math.round((Date.parse(String(d).slice(0, 10)) - Date.parse('${DAY}')) / 864e5) : null;
  brief = async () => state.brief; dataLine = () => ''; bindRows = () => {}; bindBulk = () => {}; foldIsOpen = () => false; if (typeof qs !== 'function') qs = o => new URLSearchParams(o).toString();`, ctx);
(async () => {
  await ctx.feesDesk(v);
  const page = v.innerHTML, rows = {};
  for (const m of page.matchAll(/<tr class="row"[^>]*data-id="([^"]*)"[^>]*?(data-closed="1")?><td>[\s\S]*?<td class="day" title="[^"]*"><span class="l1[^"]*">([^<]*)<\/span><span class="l2">([^<]*)<\/span>/g)) rows[m[1]] = { gray: !!m[2], l1: m[3], l2: m[4] };
  const lists = asked.filter(u => u.startsWith('/api/findings'));
  const checks = {
    inside: !!rows.inside && /^Dispute by Oct 10/.test(rows.inside.l1) && !rows.inside.gray,
    claim: !!rows.claim && /^Send a claim by Apr 1, 2027/.test(rows.claim.l1) && !rows.claim.gray,
    over: !!rows.over && /^Window closed/.test(rows.over.l1) && rows.over.gray,
    waits: !!rows.waits && /^Follow up Oct 23/.test(rows.waits.l1) && !rows.waits.gray,
    opens_on_what_is_to_check: lists.some(u => /state=todo/.test(u) && /sort=paid/.test(u)) && !asked.some(u => /paid=90/.test(u)),
    step: /Not owed: dispute it\. Taken because the claim was wrong: send a corrected or new claim\./.test(page),
    names_no_90_days: !/90 days/.test(page),
  };
  console.log(JSON.stringify({ checks, rows, asked }));
  process.exit(Object.values(checks).every(Boolean) ? 0 : 1);
})().catch(e => { console.error(e); process.exit(2); });
