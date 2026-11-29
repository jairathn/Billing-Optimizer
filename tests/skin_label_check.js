// The Skin substitute label on the pages (invented data; the owner's decision of 29 Nov 2026). A Work row shows a quiet tag
// beside the code ("Skin substitute", or "Skin sub application"), with the owner's words on hover and as its accessible
// name; the phone card shows it on a line of its own (the row's last cell, hidden at every other width); the item panel's
// head and the items Find a claim lists show it. A row without it is unchanged, and the tag changes nothing else on a row:
// take it away and the row is the same, character for character (no state, color, order or date moves).
// Usage: node skin_label_check.js <static dir>. Prints one JSON line; exit 1 when a check fails.
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n')
  + '\n' + grab(read('faxes.js'), /const FAX_KINDS = [^\n]*\n/);
const ctx = { console, state: { brief: { today: '2026-05-03', labels: {}, work_types: [] }, worklist: ['r1'], wlTotal: 1, filt: {} },
              api: async () => ({}), render: async () => {}, openDetail: () => {}, closeDetail: () => {}, $: () => null };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js'), read('claim.js'), read('results.js')]) vm.runInContext(src, ctx);
const BRIEF = { today: '2026-05-03', work_types: [], claim_kinds: {}, labels: { DENIED_MEDICAL_NECESSITY: { label: 'Not medically necessary', work: 'appeal' } } };
const base = { finding_id: 'r1', signal: 'DENIED_MEDICAL_NECESSITY', actionable: 'appeal', status: 'open', payer_group: 'Plan A', appeal_deadline: '2026-09-01',
               shortfall_cents: 300000, work_state: 'work_now', state_rule: 'open', procedure_code: 'Q4186', billed_code: 'Q4186', carc: '50' };
const SAY = 'Skin substitute (Q4186): a special case. Check it before you work it, and let it go if it is not worth chasing.';
const SAY_APP = 'Skin substitute application (15275): a special case. Check it before you work it, and let it go if it is not worth chasing.';
const esc = s => s.replace(/'/g, '&#39;');
const plain = ctx.rowHtml(BRIEF, base, {});
const prod = ctx.rowHtml(BRIEF, Object.assign({}, base, { skin_kind: 'product' }), {});
const appRow = ctx.rowHtml(BRIEF, Object.assign({}, base, { finding_id: 'r2', procedure_code: '15275', billed_code: '15275', skin_kind: 'application' }), {});
const appPlain = ctx.rowHtml(BRIEF, Object.assign({}, base, { finding_id: 'r2', procedure_code: '15275', billed_code: '15275' }), {});
// a row the owner's policy holds (when the owner turns it on) keeps its label and its own mark: the label is on every state
const held = ctx.rowHtml(BRIEF, Object.assign({}, base, { finding_id: 'r3', work_state: 'accepted', state_rule: 'skin_substitute_policy', skin_kind: 'product' }), {});
const strip = h => h.replace(/<td class="skin-ph"><span class="skin-tag"[\s\S]*?<\/span><\/span><\/td>/g, '')
  .replace(/ <span class="skin-tag"[\s\S]*?<\/span><\/span>/g, '').replace(' has-skin', '');
const whatCell = h => (h.match(/<td class="what"[\s\S]*?<\/td>/) || [''])[0];
const head = ctx.panelHeadHtml(Object.assign({}, base, { skin_kind: 'product', service_date: '2026-03-02', patient_control_number: 'TESTCLAIM1' }), {}, {});
const headPlain = ctx.panelHeadHtml(Object.assign({}, base, { service_date: '2026-03-02', patient_control_number: 'TESTCLAIM1' }), {}, {});
const item = { finding_id: 'c1', signal: 'DENIED_MEDICAL_NECESSITY', status: 'open', procedure_code: 'Q4186', appeal_deadline: '2026-09-01', shortfall_cents: 300000, via: 'line' };
const claimItem = ctx.claimItemHtml(BRIEF, Object.assign({}, item, { skin_kind: 'product' }), '');
const claimPlain = ctx.claimItemHtml(BRIEF, item, '');
const tb = vm.runInContext("typeof skinTagHtml === 'function' ? skinTagHtml({ skin_kind: 'product' }) : ''", ctx);
// the policy off with nothing held: Today and Results show no skin figure at all (the choice: no figure, never a zero line)
const quiet = { on: false, default: true, n: 0, cents: 0, recoverable_n: 0, recoverable_cents: 0, other_written_off_n: 0, other_written_off_cents: 0, by_payer: [], by_reason: [] };
const resultsOff = ctx.rsSkinHtml(quiet), todayOff = ctx.tdSkinHtml({ skin_policy: quiet });
const menuOff = vm.runInContext("wlStatesFor(0, { state: '' })", ctx), menuOn = vm.runInContext("wlStatesFor(3, { state: '' })", ctx);
const out = {
  row_tag_beside_code: /Q4186 <span class="skin-tag"/.test(whatCell(prod)) && />Skin substitute</.test(prod),
  row_hover_and_name: prod.includes(`title="${esc(SAY)}"`) && prod.includes(`<span class="sr-only">${esc(SAY)}</span>`)
    && prod.includes('<span aria-hidden="true">Skin substitute</span>'),
  application_words: />Skin sub application</.test(appRow) && appRow.includes(`title="${esc(SAY_APP)}"`),
  phone_card_line: /<tr class="row has-skin"/.test(prod) && /<td class="skin-ph"><span class="skin-tag"/.test(prod) && (prod.match(/class="skin-tag"/g) || []).length === 2,
  no_label_no_change: !/skin-tag|has-skin|skin-ph/.test(plain) && !/skin-tag/.test(appPlain),
  nothing_else_moves: strip(prod) === plain && strip(appRow) === appPlain,
  never_a_warning: !/skin-tag[^"]*(danger|warn|red|sev-|due-now|xs-)/.test(prod),
  held_row_keeps_both: /Not pursued/.test(held) && /class="skin-tag"/.test(held),
  panel_head: head.includes(`title="${esc(SAY)}"`) && /<div class="dr-meta">[\s\S]*Q4186[\s\S]*class="skin-tag"/.test(head) && !/skin-tag/.test(headPlain),
  find_a_claim: /Q4186 <span class="skin-tag"/.test(claimItem) && !/skin-tag/.test(claimPlain)
    && claimItem.replace(/ <span class="skin-tag"[\s\S]*?<\/span><\/span>/, '') === claimPlain,
  whole_claim_no_code: tb.includes('title="Skin substitute: a special case. Check it before you work it, and let it go if it is not worth chasing."'),
  no_figure_while_off: resultsOff === '' && todayOff === '',
  menu_without_a_held_item: !menuOff.some(x => x[0] === 'skin_policy') && menuOff.some(x => x[0] === '' && x[1] === 'Any state')
    && menuOn.some(x => x[0] === 'skin_policy') && menuOn.some(x => x[1] === 'Any state but skin substitutes'),
};
console.log(JSON.stringify(out));
process.exit(Object.values(out).every(Boolean) ? 0 : 1);
