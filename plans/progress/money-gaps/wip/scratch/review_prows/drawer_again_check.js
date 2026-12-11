// Review probe (invented data): the item's panel offers "Send the appeal again" for an appeal whose every fax failed, past
// its own Marked Sent's "waiting" or "call" (faxes.js SENT_BLOCKS). Once its follow-up day passed, the run gives it
// follow_up_due (appeal_block 'call'), a WORK_AGAIN rule: does the panel still offer it with the real kindFor?
// Also: an open item held by hindsight's touched_answered (appeal_block NULL, route appeal) and its "Appeal by fax".
// Usage: node drawer_again_check.js <static dir> <brief.json>
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n');
const BRIEF = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const ctx = { console, state: { brief: BRIEF, meta: { fax: true } }, api: async () => ({}), render: async () => {}, openDetail: () => {},
              closeDetail: () => {}, showPhi: () => false };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js'), read('faxes.js')]) vm.runInContext(src, ctx);
const failed = { faxes: [{ direction: 'out', status: 'failed', number: '8005550142', created_at: '2026-10-01T10:00:00' }] };
const base = { finding_id: 'z1', signal: 'EM_BUNDLED_MOD25', actionable: 'appeal', carc: '97', claim_key: 'k1', payer_group: 'Plan A' };
const out = {
  // its failed fax's Marked Sent, inside the payer's time: waiting
  again_waiting: ctx.faxDrawerHtml(Object.assign({}, base, { status: 'appealed', state_rule: 'work_waiting', appeal_block: 'waiting' }), failed),
  // the same item once its follow-up day passed: follow_up_due, block 'call' (SENT_BLOCKS has 'call' for exactly this)
  again_due: ctx.faxDrawerHtml(Object.assign({}, base, { status: 'appealed', state_rule: 'follow_up_due', appeal_block: 'call' }), failed),
  // an open item held by hindsight that a payer answered since (route appeal, no appeal_block)
  open_touched: ctx.faxDrawerHtml(Object.assign({}, base, { status: 'open', state_rule: 'touched_answered', appeal_block: null }), { faxes: [] }),
  open_plain: ctx.faxDrawerHtml(Object.assign({}, base, { status: 'open', state_rule: 'open', appeal_block: null }), { faxes: [] }),
};
const res = {};
for (const [k, h] of Object.entries(out)) res[k] = { again: /Send the appeal again/.test(h), fax: /Appeal by fax/.test(h) };
console.log(JSON.stringify(res));
