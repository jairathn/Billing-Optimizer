// The Skin substitute label's layout in a browser (invented rows; reviews r-2, r-3 and r-4 of 29 Nov 2026). Work rows drawn by
// desk.js rowHtml under rw.css, with no site: the list as wide as at 1366 px with no panel, as narrow as beside the docked
// item panel at 1366 px (its What column about 146 px), and a phone card at 390 px.
//   amounts_align      the amount's right edge is the same on skin and plain rows, wide and docked (r-2)
//   tag_whole_docked   beside the docked panel the tag is whole on a product row and an application row (r-3)
//   phone_two_lines    on a phone a skin card is as tall as a plain one (r-4) and shows one tag, whole
//   phone_amount_whole on a phone the amount is never cut, even a large one (the tag's copy gives way first)
// Usage: node skin_label_layout.js <static dir>. Prints one JSON line; exit 1 when a check fails.
const fs = require('fs'), vm = require('vm'), path = require('path');
const { chromium } = require('playwright');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n')
  + '\n' + grab(read('faxes.js'), /const FAX_KINDS = [^\n]*\n/);
const ctx = { console, state: { brief: { today: '2026-11-29', labels: {}, work_types: [] }, worklist: ['r1'], wlTotal: 1, filt: {} },
              api: async () => ({}), render: async () => {}, openDetail: () => {}, closeDetail: () => {}, $: () => null };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js')]) vm.runInContext(src, ctx);
const css = read('rw.css');
const BRIEF = { today: '2026-11-29', work_types: [], claim_kinds: {}, labels: { DENIED_MEDICAL_NECESSITY: { label: 'Not medically necessary', work: 'appeal' } } };
const base = { finding_id: 'p1', signal: 'DENIED_MEDICAL_NECESSITY', actionable: 'appeal', status: 'open', payer_group: 'Plan A', appeal_deadline: '2027-03-01',
               shortfall_cents: 300000, work_state: 'work_now', state_rule: 'open', procedure_code: '99214', billed_code: '99214', carc: '50', line_key: 'TESTLINE1',
               patient_control_number: 'TESTCLM01' };
const skin = (id, code, kind, extra) => Object.assign({}, base, { finding_id: id, procedure_code: code, billed_code: code, skin_kind: kind, skin_code: code }, extra || {});
const rows = [ctx.rowHtml(BRIEF, base, {}), ctx.rowHtml(BRIEF, skin('s1', 'Q4186', 'product'), {}), ctx.rowHtml(BRIEF, skin('s2', '15275', 'application'), {}),
              ctx.rowHtml(BRIEF, skin('s3', 'Q4205', 'product', { shortfall_cents: 123456789 }), {})].join('');
const table = w => `<main id="view"><div style="width:${w}"><div class="list-card wk-card"><table class="wl wk"><thead><tr><th class="c-sel"></th><th class="c-day">Due</th>
  <th class="c-who">Claim</th><th class="c-payer">Payer</th><th>What happened</th><th class="c-num">Amount</th></tr></thead><tbody>${rows}</tbody></table></div></div></main>`;
const measure = () => [...document.querySelectorAll('tr.row')].map(tr => {
  const amt = tr.querySelector('td.num .l1 > b') || tr.querySelector('td.num .l1'), rg = document.createRange(); rg.selectNodeContents(amt);
  const ar = rg.getBoundingClientRect(), num = tr.querySelector('td.num').getBoundingClientRect();
  const shown = [...tr.querySelectorAll('.skin-tag')].filter(t => getComputedStyle(t).display !== 'none' && t.getClientRects().length
    && !(t.closest('.l2') && getComputedStyle(t.closest('.l2')).display === 'none'));
  const whole = shown.map(t => { const b = t.getBoundingClientRect(); let p = t.parentElement; while (p && getComputedStyle(p).overflow === 'visible') p = p.parentElement;
    const pb = p.getBoundingClientRect(); return b.width > 0 && b.right <= pb.right + 0.5 && b.left >= pb.left - 0.5 && t.scrollWidth <= t.clientWidth + 1; });
  return { id: tr.dataset.id, h: Math.round(tr.getBoundingClientRect().height), right: Math.round(ar.right), amountWhole: ar.right <= num.right + 0.5 && ar.left >= num.left - 0.5,
           tags: shown.length, whole };
});
(async () => {
  const browser = await chromium.launch();
  const out = {};
  for (const [name, w, vw, vh] of [['wide', '1318px', 1366, 650], ['docked', '823px', 1366, 650], ['phone', 'auto', 390, 844]]) {
    const page = await browser.newPage({ viewport: { width: vw, height: vh } });
    await page.setContent(`<!doctype html><html><head><meta name="viewport" content="width=device-width"><style>${css}</style></head><body>${table(w)}</body></html>`);
    out[name] = await page.evaluate(measure);
    await page.close();
  }
  await browser.close();
  const skinRows = m => m.filter(x => x.id !== 'p1');
  const res = {
    amounts_align: ['wide', 'docked'].every(n => new Set(out[n].map(x => x.right)).size === 1),
    tag_whole_docked: skinRows(out.docked).every(x => x.tags === 1 && x.whole.every(Boolean)),
    phone_two_lines: new Set(out.phone.map(x => x.h)).size === 1 && skinRows(out.phone).every(x => x.tags === 1)
      && skinRows(out.phone).filter(x => x.id !== 's3').every(x => x.whole.every(Boolean)),
    phone_amount_whole: out.phone.every(x => x.amountWhole),
    measured: out,
  };
  console.log(JSON.stringify(res));
  process.exit(['amounts_align', 'tag_whole_docked', 'phone_two_lines', 'phone_amount_whole'].every(k => res[k]) ? 0 : 1);
})().catch(e => { console.error(e); process.exit(2); });
