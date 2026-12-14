// The owner, 11 Dec 2026 (invented data): items "already worked" kept reaching the practice manager. A Work row back in Work
// now under a follow-up or a check (a second payer billed since with no answer, a billing note in EMA RemitWatch cannot
// read) says what is due now: its kind of work is the one its state rule names (the brief's work_again, states.WORK_AGAIN),
// its date cell "Follow up now" (its kind Follow up with the payer) or "Check first" with what happened on hover, never its
// first problem's kind and verb ("Bill the second payer", "Bill by"). Rows with nothing done keep theirs; a row a person
// sent says Sent. Neither the row nor its kind says the item was worked: under some of these rules nobody at the practice
// did anything (the review of 11 Dec 2026: the archive's likely payment, EMA's settled line, a claim a payer forwarded
// that the carrier never paid, an informational remittance's money that never came, a secondary's short payment).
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
  // a decision not to appeal in EMA's note, with other work beside it: a person decides by the day, never "Appeal by"
  decided: row({ finding_id: 'w9', signal: 'DENIED_MEDICAL_NECESSITY', actionable: 'appeal', carc: '50', state_rule: 'decided_no_appeal',
                 state_basis: "EMA's billing note records a decision not to appeal (first on the A/R of Nov 2, 2026)" }),
  // a denial only EMA shows is a whole claim denied: its kind goes by its reason (the brief's claim_kinds), as on the server
  ema_referral: row({ finding_id: 'w10', signal: 'EMA_DENIED', actionable: 'appeal', carc: '288', state_rule: 'open' }),
  ema_note: row({ finding_id: 'w11', signal: 'EMA_DENIED', actionable: 'appeal', carc: '50', state_rule: 'open' }),
};
// rules under which nobody at the practice did anything: never "worked" on the row or in its kind
const NOBODY = {
  check_first: row({ finding_id: 'n1', signal: 'DENIED_MEDICAL_NECESSITY', actionable: 'appeal', carc: '50', state_rule: 'check_first',
                     state_basis: 'The 835 archive shows it was probably paid already' }),
  settled_in_ema: row({ finding_id: 'n2', signal: 'DENIED_AUTH', actionable: 'appeal', carc: '197', state_rule: 'settled_in_ema',
                        state_basis: 'EMA shows this line settled: insurance paid $50.00, the patient paid $0.00, $0.00 open' }),
  forwarded_late: row({ finding_id: 'n3', signal: 'FORWARDED_TO_CARRIER', actionable: 'review', state_rule: 'forwarded_late',
                        state_basis: 'Forwarded to Plan B on Sep 20, 2026: nothing has come by Nov 4, 2026; ask Plan B for it' }),
  payment_never_arrived: row({ finding_id: 'n4', signal: 'REMIT_NOT_POSTED', state_rule: 'payment_never_arrived',
                               state_basis: "The payer's informational remittance reported this paid, but no payment came with it or after it" }),
  second_role_short: row({ finding_id: 'n5', signal: 'UNDERPAID_VS_OWN_RATE', actionable: 'appeal', state_rule: 'second_role_short',
                          state_basis: 'The payer paid as secondary less than it owes for the service in that role' }),
};
Object.assign(cases, NOBODY);
// dates: the day a follow-up row names is the day the counts above it use (states.last_day: our target while it is open),
// the same day the row of the same item under no such rule names, never the latest day still open (the review's row: our
// target in 5 days, so Today counts it as closing this week, and the payer's own limit months later)
const DATES = {
  soon: { appeal_deadline: '2026-11-29', legal_deadline: '2027-06-30' },
  last_chance: { appeal_deadline: '2026-11-01', legal_deadline: '2027-06-30' },
  later_window: { appeal_deadline: '2026-10-01', legal_deadline: '2026-11-01', closes_on: '2026-12-15' },
};
for (const [k, d] of Object.entries(DATES)) {
  cases['date_' + k] = row(Object.assign({ finding_id: 'd_' + k, signal: 'SECONDARY_NOT_BILLED', state_rule: 'follow_up_due', state_basis: BASIS }, d));
  cases['plain_' + k] = row(Object.assign({ finding_id: 'p_' + k, signal: 'SECONDARY_NOT_BILLED', state_rule: 'open' }, d));
}
const cell = h => { const m = h.match(/<td class="day" title="([^"]*)"><span class="l1[^"]*">([^<]*)<\/span><span class="l2">([^<]*)<\/span>/);
  return m ? { title: m[1], l1: m[2], l2: m[3] } : null; };
const kind = h => { const m = h.match(/<span class="kind [^"]*">([^<]*)<\/span>/); return m ? m[1] : null; };
const out = {};
for (const [k, r] of Object.entries(cases)) { const h = ctx.rowHtml(BRIEF, r, {}); out[k] = { kind: kind(h), due: cell(h), closed: /data-closed="1"/.test(h) }; }
const dayIn = t => { const m = String(t || '').match(/[A-Z][a-z]{2} \d{1,2}(, \d{4})?/); return m ? m[0] : null; };
const unesc = s => String(s || '').replace(/&#39;|&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, '&');
const checks = {
  bill_open: out.bill_open.kind === label('bill') && /^Bill by Jan 15/.test(out.bill_open.due.l1),
  bill_again: out.bill_again.kind === label('follow') && out.bill_again.due.l1 === 'Follow up now'
    && /^file by Jan 15/.test(out.bill_again.due.l2) && unesc(out.bill_again.due.title) === BASIS,
  auth_note: out.auth_note.kind === label('check') && out.auth_note.due.l1 === 'Check first' && unesc(out.auth_note.due.title) === NOTE,
  auth_open: out.auth_open.kind === label('auth') && /^Appeal by Jan 15/.test(out.auth_open.due.l1),
  sent: /^Sent /.test(out.sent.due.l1),
  // a window already closed is never offered as the day to file by
  closed_window: out.closed_window.due.l1 === 'Follow up now' && out.closed_window.due.l2 === 'window closed Oct 1' && out.closed_window.closed,
  date_soon: out.date_soon.due.l2 === 'file by Nov 29, in 5 days',
  date_last_chance: out.date_last_chance.due.l2 === 'file by Jun 30, 2027, last chance',
  date_later_window: out.date_later_window.due.l2 === 'file by Dec 15, last chance',
  same_day_as_its_plain_row: Object.keys(DATES).every(k => dayIn(out['date_' + k].due.l2) && dayIn(out['date_' + k].due.l2) === dayIn(out['plain_' + k].due.l1)),
  chase_again: out.chase_again.kind === label('chase') && out.chase_again.due.l1 === 'Follow up now',
  chase_answered: out.chase_answered.kind === label('follow') && out.chase_answered.due.l1 === 'Follow up now',
  decided: /^Decide by Jan 15/.test(out.decided.due.l1),
  // nobody worked these: their rows and kinds say what is due, never that someone worked them
  nobody: Object.keys(NOBODY).every(k => out[k].due && !/worked/i.test(out[k].due.l1 + ' ' + out[k].due.l2)
    && [label('follow'), label('check'), label('chase')].includes(out[k].kind) && !/work done|worked/i.test(out[k].kind)),
  // the follow-ups are worked one payer at a time, as the claims to chase are: their list groups by payer
  by_payer: ctx.byPayerView({ kind: 'follow' }) && ctx.byPayerView({ kind: 'chase' }) && !ctx.byPayerView({ kind: 'check' }),
  // today.js's kindFor reads the same table
  kindFor: ctx.kindFor(BRIEF, cases.bill_again) === 'follow' && ctx.kindFor(BRIEF, cases.auth_note) === 'check'
    && ctx.kindFor(BRIEF, cases.bill_open) === 'bill' && ctx.kindFor(BRIEF, cases.chase_again) === 'chase'
    && ctx.kindFor(BRIEF, cases.chase_answered) === 'follow',
  // a missing referral only EMA shows is getting the authorization; a medical-necessity one is an appeal with the note
  ema_referral: out.ema_referral.kind === label('auth') && ctx.kindFor(BRIEF, cases.ema_referral) === 'auth',
  ema_note: out.ema_note.kind === label('note') && ctx.kindFor(BRIEF, cases.ema_note) === 'note',
};
console.log(JSON.stringify({ out, checks }));
process.exit(Object.values(checks).every(Boolean) ? 0 : 1);
