// The item's panel offers a person's own fax by the kind its signal names, as the server's send does (api.appeals_send),
// whatever the lists call the item now (the review of 11 Dec 2026; invented data):
// - "Send the appeal again" for an appeal whose every fax failed, also once its follow-up came due (follow_up_due, block
//   'call', which faxes.js SENT_BLOCKS lists for exactly this);
// - the preview of a rate letter, which needs no packet, whatever the state rule (features.js xpFaxPreview).
// A block still decides (an item whose next step is a check offers no fax), and the lists still call these items a
// follow-up or a check first (today.js kindFor): only the fax paths go by the signal (signalKindFor). An item under a
// follow-up or a check first with no block (a store analysed before the trace's two rules were checks) is read with the
// block the next analysis gives it ('call', 'check_first'), as its panel's next step already says: never "Appeal by fax"
// beside "Check it before working it", and still "Send the appeal again" once a follow-up came due (the review of 11 Dec
// 2026, fax-box-before-reanalysis).
// Usage: node fax_kind_check.js <static dir> <brief.json>. Exit 1 when one is wrong.
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n');
const BRIEF = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const els = {};
const el = id => els[id] || (els[id] = { id, innerHTML: '', textContent: '', className: '', open: false, dataset: {},
  classList: { add() {}, remove() {}, contains: () => true }, scrollIntoView() {}, querySelector: q => el(q.replace('#', '')),
  querySelectorAll: () => [] });
const ctx = { console, state: { brief: BRIEF, meta: { fax: true } }, api: async () => ({ letter: 'LETTER' }), post: async () => ({}),
              render: async () => {}, openDetail: () => {}, closeDetail: () => {}, showPhi: () => false, $: q => el(q.replace('#', '')) };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js'), read('faxes.js')]) vm.runInContext(src, ctx);

const failed = { faxes: [{ direction: 'out', status: 'failed', number: '8005550142', created_at: '2026-10-01T10:00:00' }] };
const none = { faxes: [] };
const base = { finding_id: 'z1', signal: 'EM_BUNDLED_MOD25', actionable: 'appeal', carc: '97', claim_key: 'k1', payer_group: 'Plan A' };
const item = x => Object.assign({}, base, x);
const cases = {
  // its failed fax's Marked Sent, inside the payer's time: waiting
  again_waiting: [item({ status: 'appealed', state_rule: 'work_waiting', appeal_block: 'waiting' }), failed],
  // the same appeal once its follow-up day passed: follow_up_due, block 'call'
  again_due: [item({ status: 'appealed', state_rule: 'follow_up_due', appeal_block: 'call' }), failed],
  // an open item the trace put back, as a store analysed before its block holds it (no block): its panel says check first
  open_touched: [item({ status: 'open', state_rule: 'touched_answered', appeal_block: null }), none],
  open_touched_back: [item({ status: 'open', state_rule: 'touched_unsettled', appeal_block: null }), none],
  // an open follow-up with no block, and an appeal whose every fax failed once its follow-up came due, with no block
  open_follow: [item({ status: 'open', state_rule: 'follow_up_due', appeal_block: null }), none],
  again_due_unblocked: [item({ status: 'appealed', state_rule: 'follow_up_due', appeal_block: null }), failed],
  open_plain: [item({ status: 'open', state_rule: 'open', appeal_block: null }), none],
  // the same item as the analysis now leaves it: its next step is a check, so no fax beside it
  open_checked: [item({ status: 'open', state_rule: 'touched_answered', appeal_block: 'check_first' }), none],
};
const out = {};
for (const [k, [f, r]] of Object.entries(cases)) {
  const h = ctx.faxDrawerHtml(f, r);
  out[k] = { again: /Send the appeal again/.test(h), fax: /Appeal by fax/.test(h), listed_as: ctx.kindFor(BRIEF, f) };
}
const d = { querySelector: q => el('d_' + q.replace('#', '')) };
(async () => {
  for (const rule of ['open', 'touched_unsettled', 'follow_up_due']) {
    for (const k of Object.keys(els)) delete els[k];
    const f = { finding_id: 'r1', signal: 'UNDERPAID_VS_OWN_RATE', actionable: 'appeal', status: 'open', state_rule: rule, payer_group: 'Plan A',
                shortfall_cents: 4000, claim_key: 'k1' };
    await ctx.xpFaxPreview(f, [], d);
    out['rate_' + rule] = { asked_for_a_packet: /Build the packet first/.test(el('d_fxOneMsg').textContent + el('d_xpErr').textContent),
                            preview_open: /Send the fax/.test(el('modalBox').innerHTML) };
  }
  const checks = {
    again_waiting: out.again_waiting.again && !out.again_waiting.fax,
    again_due: out.again_due.again && out.again_due.listed_as === 'follow',
    open_touched: !out.open_touched.fax && !out.open_touched.again && out.open_touched.listed_as === 'check',
    open_touched_back: !out.open_touched_back.fax && out.open_touched_back.listed_as === 'check',
    open_follow: !out.open_follow.fax && out.open_follow.listed_as === 'follow',
    again_due_unblocked: out.again_due_unblocked.again && !out.again_due_unblocked.fax,
    open_plain: out.open_plain.fax && out.open_plain.listed_as === 'note',
    open_checked: !out.open_checked.fax && !out.open_checked.again,
    rate_letters: ['open', 'touched_unsettled', 'follow_up_due'].every(k => out['rate_' + k].preview_open && !out['rate_' + k].asked_for_a_packet),
  };
  console.log(JSON.stringify({ out, checks }));
  process.exit(Object.values(checks).every(Boolean) ? 0 : 1);
})().catch(e => { console.error(e); process.exit(1); });
