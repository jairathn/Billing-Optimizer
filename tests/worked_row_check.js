// The owner, 11 Dec 2026 (invented data): items "already worked" kept reaching the practice manager. A Work row back in Work
// now after its work (a second payer billed since with no answer, a billing note in EMA RemitWatch cannot read) says what
// is due now: its kind of work is the one its state rule names (the brief's work_again, states.WORK_AGAIN), its date cell
// "Follow up now" (its kind Follow up on work done) or "Check first" with what was done on hover, never its first problem's
// kind and verb ("Bill the second
// payer", "Bill by"). Rows with nothing done keep theirs; a row a person sent says Sent.
// Usage: node worked_row_check.js <static dir> <brief.json>. Exit 1 when one is wrong.
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n')
  + '\n' + grab(read('faxes.js'), /const FAX_KINDS = [^\n]*\n/);
const BRIEF = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const ctx = { console, state: { brief: BRIEF }, api: async () => ({}), render: async () => {}, openDetail: () => {}, closeDetail: () => {}, showPhi: () => false };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js')]) vm.runInContext(src, ctx);
const label = k => (BRIEF.work_types.find(t => t.key === k) || {}).label;
const base = { status: 'open', work_state: 'work_now', payer_group: 'Plan A', shortfall_cents: 2200, appeal_deadline: '2027-01-15',
               patient_control_number: 'CB0000777C017', claim_key: 'k1', service_date: '2026-09-15' };
const row = x => Object.assign({}, base, x);
const BASIS = 'Nothing came from Plan B by Oct 30, 2026 for its claim of Sep 15, 2026: call Plan B';
const NOTE = "EMA has a billing note on this line, written after the payer's answer: read it before working";
const cases = {
  bill_open: row({ finding_id: 'w1', signal: 'SECONDARY_NOT_BILLED', state_rule: 'open' }),
  bill_again: row({ finding_id: 'w2', signal: 'SECONDARY_NOT_BILLED', state_rule: 'follow_up_due', state_basis: BASIS }),
  auth_note: row({ finding_id: 'w3', signal: 'DENIED_AUTH', actionable: 'appeal', carc: '197', state_rule: 'note_unread', state_basis: NOTE }),
  auth_open: row({ finding_id: 'w4', signal: 'DENIED_AUTH', actionable: 'appeal', carc: '197', state_rule: 'open' }),
  sent: row({ finding_id: 'w5', signal: 'SECONDARY_NOT_BILLED', state_rule: 'follow_up_due', state_basis: BASIS, status: 'appealed',
              appealed_at: '2026-11-02T15:00:00+00:00' }),
  closed_window: row({ finding_id: 'w6', signal: 'SECONDARY_NOT_BILLED', state_rule: 'follow_up_due', state_basis: BASIS, appeal_deadline: '2026-10-01' }),
  // a claim no payer ever answered, sent again and still unanswered: Chase the payer (Today's step counts it), due now
  chase_again: row({ finding_id: 'w7', signal: 'NO_ANSWER', actionable: 'review', state_rule: 'follow_up_due', state_basis: BASIS }),
  // the same claim answered since the work: a follow-up
  chase_answered: row({ finding_id: 'w8', signal: 'NO_ANSWER', actionable: 'review', state_rule: 'work_answered', state_basis: BASIS }),
};
const cell = h => { const m = h.match(/<td class="day" title="([^"]*)"><span class="l1[^"]*">([^<]*)<\/span><span class="l2">([^<]*)<\/span>/);
  return m ? { title: m[1], l1: m[2], l2: m[3] } : null; };
const kind = h => { const m = h.match(/<span class="kind [^"]*">([^<]*)<\/span>/); return m ? m[1] : null; };
const out = {};
for (const [k, r] of Object.entries(cases)) { const h = ctx.rowHtml(BRIEF, r, {}); out[k] = { kind: kind(h), due: cell(h) }; }
const unesc = s => String(s || '').replace(/&#39;|&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, '&');
const checks = {
  bill_open: out.bill_open.kind === label('bill') && /^Bill by Jan 15/.test(out.bill_open.due.l1),
  bill_again: out.bill_again.kind === label('follow') && out.bill_again.due.l1 === 'Follow up now'
    && /worked before; file by Jan 15/.test(out.bill_again.due.l2) && unesc(out.bill_again.due.title) === BASIS,
  auth_note: out.auth_note.kind === label('check') && out.auth_note.due.l1 === 'Check first' && unesc(out.auth_note.due.title) === NOTE,
  auth_open: out.auth_open.kind === label('auth') && /^Appeal by Jan 15/.test(out.auth_open.due.l1),
  sent: /^Sent /.test(out.sent.due.l1),
  // a window already closed is never offered as the day to file by
  closed_window: out.closed_window.due.l1 === 'Follow up now' && out.closed_window.due.l2 === 'worked before',
  chase_again: out.chase_again.kind === label('chase') && out.chase_again.due.l1 === 'Follow up now',
  chase_answered: out.chase_answered.kind === label('follow') && out.chase_answered.due.l1 === 'Follow up now',
  // today.js's kindFor reads the same table
  kindFor: ctx.kindFor(BRIEF, cases.bill_again) === 'follow' && ctx.kindFor(BRIEF, cases.auth_note) === 'check'
    && ctx.kindFor(BRIEF, cases.bill_open) === 'bill' && ctx.kindFor(BRIEF, cases.chase_again) === 'chase'
    && ctx.kindFor(BRIEF, cases.chase_answered) === 'follow',
};
console.log(JSON.stringify({ out, checks }));
process.exit(Object.values(checks).every(Boolean) ? 0 : 1);
