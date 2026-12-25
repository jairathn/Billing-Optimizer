// The Skin substitute label on the pages (invented data; the owner's decision of 29 Nov 2026). A Work row shows a quiet tag
// first on its What line, then the code ("Skin substitute" for a product or an application: review r-3), with words on hover
// that are its accessible name too; the phone card shows a short copy beside the amount and keeps its two lines (review r-4),
// and the amount cell stays the row's last cell (review r-2). The words follow the work (review r-1): money the practice owes
// back or must post says to work it as usual, a bill with other services says they are still worth chasing, any other item
// has the owner's words; the code they name is the API's skin_code. The item panel's head, Find a claim's items, Results'
// item lists, the Write-off policy page's items, the Data tab's item lists and an archived item's panel show it (review r-5).
// A row without it is unchanged, and the tag changes nothing else on a row: take it away and the row is the same, character
// for character (no state, color, order or date moves).
// Usage: node skin_label_check.js <static dir>. Prints one JSON line; exit 1 when a check fails.
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n')
  + '\n' + grab(read('faxes.js'), /const FAX_KINDS = [^\n]*\n/);
// a few page pieces the list functions touch, as plain objects (no browser): each element keeps what is written into it
const el = () => ({ innerHTML: '', dataset: {}, classList: { add() {}, remove() {}, contains: () => false }, style: {}, focus() {},
                    querySelector: () => el(), querySelectorAll: () => [], addEventListener() {}, closest: () => null });
const modalBox = el();
const ctx = { console, state: { brief: { today: '2026-05-03', labels: {}, work_types: [] }, worklist: ['r1'], wlTotal: 1, filt: {} },
              api: async () => ({}), render: async () => {}, openDetail: () => {}, closeDetail: () => {},
              $: sel => (sel === '#modalBox' ? modalBox : el()), document: { activeElement: null, addEventListener() {}, querySelector: () => null, getElementById: () => null, documentElement: {} },
              window: { innerWidth: 1400, addEventListener() {}, removeEventListener() {} }, qs: o => new URLSearchParams(o).toString(), localStorage: { getItem: () => null, setItem() {} },
              MutationObserver: class { observe() {} disconnect() {} } };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js'), read('claim.js'), read('results.js'), read('ops.js'), read('policy.js'),
                   read('data.js')]) vm.runInContext(src, ctx);
vm.runInContext("if(typeof siteDay === 'undefined') siteDay = () => state.brief.today", ctx);      // (today.js's: the practice's day)
const BRIEF = { today: '2026-05-03', work_types: [], claim_kinds: {}, labels: { DENIED_MEDICAL_NECESSITY: { label: 'Not medically necessary', work: 'appeal' } } };
const base = { finding_id: 'r1', signal: 'DENIED_MEDICAL_NECESSITY', actionable: 'appeal', status: 'open', payer_group: 'Plan A', appeal_deadline: '2026-09-01',
               shortfall_cents: 300000, work_state: 'work_now', state_rule: 'open', procedure_code: 'Q4186', billed_code: 'Q4186', carc: '50', line_key: 'TESTLINE1' };
const OWNER = 'a special case. Check it before you work it, and let it go if it is not worth chasing.';
const SAY = `Skin substitute (Q4186): ${OWNER}`;
const SAY_APP = `Skin substitute application (15275): ${OWNER}`;
const OWED = 'Skin substitute (Q4186): money the practice owes back or must post. Work it as usual.';
const MIXED = 'Skin substitute (Q4186) on a bill with other services that are still worth chasing. Check the skin substitute part before you work it.';
const esc = s => s.replace(/'/g, '&#39;');
const prodRow = Object.assign({}, base, { skin_kind: 'product', skin_code: 'Q4186', skin_owed: false, skin_mixed: false });
const plain = ctx.rowHtml(BRIEF, base, {});
const prod = ctx.rowHtml(BRIEF, prodRow, {});
const appRow = ctx.rowHtml(BRIEF, Object.assign({}, base, { finding_id: 'r2', procedure_code: '15275', billed_code: '15275', skin_kind: 'application', skin_code: '15275' }), {});
const appPlain = ctx.rowHtml(BRIEF, Object.assign({}, base, { finding_id: 'r2', procedure_code: '15275', billed_code: '15275' }), {});
// a row the owner's policy holds (when the owner turns it on) keeps its label and its own mark: the label is on every state
const held = ctx.rowHtml(BRIEF, Object.assign({}, prodRow, { finding_id: 'r3', work_state: 'accepted', state_rule: 'skin_substitute_policy' }), {});
// review r-1: a refund owed on a skin line, a payment to post, a whole-claim denial of a visit beside the product (as the API
// sends them: skin_owed and skin_mixed from states.skin_owed and skin_mixed)
const refund = ctx.rowHtml(BRIEF, Object.assign({}, prodRow, { finding_id: 'r4', signal: 'CREDIT_BALANCE', category: 'refund', state_rule: 'credit_refund', skin_owed: true }), {});
const post = ctx.rowHtml(BRIEF, Object.assign({}, prodRow, { finding_id: 'r5', signal: 'REMIT_NOT_POSTED', category: 'fees', state_rule: 'post_payment', skin_owed: true }), {});
const mixed = ctx.rowHtml(BRIEF, Object.assign({}, prodRow, { finding_id: 'r6', signal: 'CLAIM_DENIED_UNPAID', line_key: null, procedure_code: null, billed_code: null,
                                                             skin_mixed: true }), {});
const refundHead = ctx.panelHeadHtml(Object.assign({}, prodRow, { signal: 'CREDIT_BALANCE', category: 'refund', state_rule: 'credit_refund', skin_owed: true }), {}, {});
const TAG = '<span class="skin-tag"[^>]*><span aria-hidden="true">[^<]*</span><span class="sr-only">[^<]*</span></span>';
const strip = h => h.replace(new RegExp(TAG + ' ', 'g'), '').replace(/<span class="skin-tag skin-ph"[^>]*><span aria-hidden="true">[^<]*<\/span><span class="sr-only">[^<]*<\/span><\/span>/g, '');
const whatCell = h => (h.match(/<td class="what"[\s\S]*?<\/td>/) || [''])[0];
const numCell = h => (h.match(/<td class="num"[\s\S]*?<\/td>/) || [''])[0];
const head = ctx.panelHeadHtml(Object.assign({}, prodRow, { service_date: '2026-03-02', patient_control_number: 'TESTCLAIM1' }), {}, {});
const headPlain = ctx.panelHeadHtml(Object.assign({}, base, { service_date: '2026-03-02', patient_control_number: 'TESTCLAIM1' }), {}, {});
const item = { finding_id: 'c1', signal: 'DENIED_MEDICAL_NECESSITY', status: 'open', procedure_code: 'Q4186', appeal_deadline: '2026-09-01', shortfall_cents: 300000, via: 'line' };
const claimItem = ctx.claimItemHtml(BRIEF, Object.assign({}, item, { skin_kind: 'product', skin_code: 'Q4186' }), '');
const claimPlain = ctx.claimItemHtml(BRIEF, item, '');
const tb = vm.runInContext("typeof skinTagHtml === 'function' ? skinTagHtml({ skin_kind: 'product' }) : ''", ctx);
// the policy off with nothing held: Today and Results show no skin figure at all (the choice: no figure, never a zero line)
const quiet = { on: false, default: true, n: 0, cents: 0, recoverable_n: 0, recoverable_cents: 0, other_written_off_n: 0, other_written_off_cents: 0, by_payer: [], by_reason: [] };
const resultsOff = ctx.rsSkinHtml(quiet), todayOff = ctx.tdSkinHtml({ skin_policy: quiet });
const menuOff = vm.runInContext("wlStatesFor(0, { state: '' })", ctx), menuOn = vm.runInContext("wlStatesFor(3, { state: '' })", ctx);
// review r-5: the item lists outside Work (each as its route sends it: the label from api._label_skin or _with_skin)
const skinItem = { finding_id: 'i1', signal: 'DENIED_MEDICAL_NECESSITY', label: 'Not medically necessary', payer_group: 'Plan A', procedure_code: 'Q4186',
                   service_date: '2026-03-02', shortfall_cents: 300000, work_state: 'work_now', listed: true, cents: 300000, skin_kind: 'product', skin_code: 'Q4186',
                   title: 'Denied: not medically necessary', appeal_deadline: '2026-09-01', kind: 'write_off', state_text: 'Work now', outcome_text: '' };
const plainItem = Object.assign({}, skinItem, { finding_id: 'i2', procedure_code: '99213', skin_kind: null, skin_code: null });
const archived = el();
ctx.opArchivedItem(archived, { finding: skinItem, events: [] });
const archivedPlain = el();
ctx.opArchivedItem(archivedPlain, { finding: plainItem, events: [] });
(async () => {
  ctx.api = async () => ({ items: [skinItem, plainItem], total: 2, per: 50, page: 0 });
  await ctx.rsOpenList('state:work_now', 'Work now');
  const results = modalBox.innerHTML;
  ctx.api = async () => ({ rows: [skinItem, plainItem], count: 2, size: 25 });
  const polCell = el(), polNarrowCell = el();
  await ctx.polItems(polCell, { pattern: 'p1' }, 1);
  ctx.window.innerWidth = 390;
  await ctx.polItems(polNarrowCell, { pattern: 'p1' }, 1);
  ctx.api = async () => ({ items: [skinItem, plainItem], total: 2, shortfall_cents: 600000 });
  const box = el(), body = el(); box.querySelector = () => body;
  const v = { querySelector: () => box };
  await ctx.dtItemsOpen(v, 'refund', { items: { refund: { go: { signal: 'CREDIT_BALANCE' } } } }, 1);
  const dataNarrow = body.innerHTML;
  ctx.window.innerWidth = 1400;
  await ctx.dtItemsOpen(v, 'refund', { items: { refund: { go: { signal: 'CREDIT_BALANCE' } } } }, 1);
  const dataWide = body.innerHTML;
  const one = h => (h.match(/class="skin-tag"/g) || []).length === 1 && h.includes(`title="${esc(SAY)}"`);
  const out = {
    // review r-3: the tag first on the What line, then the code, so beside the docked panel the tag is whole
    row_tag_first: new RegExp('<span class="l2">' + TAG + ' Q4186').test(whatCell(prod)) && />Skin substitute</.test(prod),
    row_hover_and_name: prod.includes(`title="${esc(SAY)}"`) && prod.includes(`<span class="sr-only">${esc(SAY)}</span>`)
      && prod.includes('<span aria-hidden="true">Skin substitute</span>'),
    // one short word set for both kinds (review r-3); the hover names the application
    application_words: new RegExp('<span class="l2">' + TAG + ' 15275').test(whatCell(appRow)) && !/Skin sub application/.test(appRow)
      && appRow.includes(`title="${esc(SAY_APP)}"`),
    // review r-4: the phone card's copy beside the amount (two lines kept, no third line); review r-2: the amount cell is the
    // row's last cell, as on a plain row
    phone_copy_beside_amount: /<td class="num"[^>]*><span class="l1"><span class="skin-tag skin-ph"[^>]*><span aria-hidden="true">Skin sub<\/span>/.test(prod)
      && !/has-skin|<td class="skin-ph"/.test(prod) && (prod.match(/class="skin-tag/g) || []).length === 2,
    amount_cell_last: /<td class="num"[^>]*>(?:(?!<td)[\s\S])*<\/td><\/tr>$/.test(prod) && /<td class="num"[^>]*>(?:(?!<td)[\s\S])*<\/td><\/tr>$/.test(plain),
    no_label_no_change: !/skin-tag|has-skin|skin-ph/.test(plain) && !/skin-tag/.test(appPlain),
    nothing_else_moves: strip(prod) === plain && strip(appRow) === appPlain,
    never_a_warning: !/skin-tag[^"]*(danger|warn|red|sev-|due-now|xs-)/.test(prod),
    held_row_keeps_both: /Not pursued/.test(held) && /class="skin-tag"/.test(held),
    // review r-1: the words follow the work, and the label stays on every item
    owed_words_refund: refund.includes(`title="${esc(OWED)}"`) && !/let it go/.test(refund) && /class="skin-tag"/.test(refund),
    owed_words_posting: post.includes(`title="${esc(OWED)}"`) && !/let it go/.test(post),
    owed_words_panel: refundHead.includes(`title="${esc(OWED)}"`) && !/let it go/.test(refundHead),
    mixed_bill_words: mixed.includes(`title="${esc(MIXED)}"`) && !/let it go/.test(mixed),
    denial_keeps_owner_words: prod.includes(OWNER),
    panel_head: head.includes(`title="${esc(SAY)}"`) && /<div class="dr-meta">[\s\S]*Q4186[\s\S]*class="skin-tag"/.test(head) && !/skin-tag/.test(headPlain),
    find_a_claim: /Q4186 <span class="skin-tag"/.test(claimItem) && !/skin-tag/.test(claimPlain)
      && claimItem.replace(new RegExp(' ' + TAG), '') === claimPlain,
    whole_claim_no_code: tb.includes(`title="Skin substitute: ${OWNER}"`),
    no_figure_while_off: resultsOff === '' && todayOff === '',
    menu_without_a_held_item: !menuOff.some(x => x[0] === 'skin_policy') && menuOff.some(x => x[0] === '' && x[1] === 'Any state')
      && menuOn.some(x => x[0] === 'skin_policy') && menuOn.some(x => x[1] === 'Any state but skin substitutes'),
    // review r-5
    results_list: one(results) && /Q4186 <span class="skin-tag"/.test(results),
    policy_items: one(polCell.innerHTML) && one(polNarrowCell.innerHTML),
    data_items: one(dataWide) && one(dataNarrow),
    archived_panel: one(archived.innerHTML) && !/skin-tag/.test(archivedPlain.innerHTML),
  };
  console.log(JSON.stringify(out));
  process.exit(Object.values(out).every(Boolean) ? 0 : 1);
})().catch(e => { console.error(e); process.exit(2); });
