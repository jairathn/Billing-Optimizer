// The contracts' pages (remitwatch/static/contracts.js, and "your contract" in insurers.js) drawn from ready answers: every view, every state
// of a contract, the form step by step, what is sent, and what a refusal, a slow answer and the lock leave. The answers below are written by
// hand from the shapes of remitwatch/contracts.py, on the plans of tests/imap_answers.json. Everything here is invented.
// Run by tests/test_contracts_page.py: node contracts_view_check.js <static dir>. Prints {checks, wrong, words}; exit 1 when one is wrong.
// With the word "answers" after the folder it prints those answers instead, for the test to hold to their shapes. With "layout" it opens the
// whole site in Chromium at 1280 and at 390 px, light and dark, and works the form with the keyboard alone; a folder named after it gets a
// picture of each view, for a person's own look.
const fs = require('fs'), vm = require('vm'), path = require('path');
const dir = process.argv[2], read = f => fs.readFileSync(path.join(dir, f), 'utf8');
const cases = JSON.parse(fs.readFileSync(path.join(__dirname, 'imap_answers.json'), 'utf8'));
const out = {};
const ok = (name, cond, detail) => { if(name in out) throw new Error('two checks named ' + name); out[name] = [!!cond, cond ? '' : String(detail == null ? '' : detail).slice(0, 1800)]; };
const has = (name, html, ...parts) => { const missing = parts.filter(p => !(p instanceof RegExp ? p.test(html) : html.includes(p))); ok(name, !missing.length, 'missing: ' + missing.join(' | ') + '\nin: ' + html); };
const hasNot = (name, html, ...parts) => { const there = parts.filter(p => p instanceof RegExp ? p.test(html) : html.includes(p)); ok(name, !there.length, 'there: ' + there.join(' | ')); };
const same = (name, got, want) => ok(name, JSON.stringify(got) === JSON.stringify(want), JSON.stringify(got) + '\nnot ' + JSON.stringify(want));
const copy = x => JSON.parse(JSON.stringify(x));
const plain = html => html.replace(/&#39;/g, "'").replace(/&quot;/g, '"').replace(/&#10;/g, '\n').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&');
const text = html => plain(html.replace(/<[^>]*>/g, ' ').replace(/&nbsp;/g, ' ')).replace(/\s+/g, ' ').replace(/ ([.,:;)])/g, '$1').trim();
const rowsOf = html => (html.match(/<tr[\s>][\s\S]*?<\/tr>/g) || []);
const norm = a => { const [p, q] = a.split('?'); return p + '?' + [...new URLSearchParams(q || '')].map(x => x.join('=')).sort().join('&'); };

/* ------------------------------------------------------------------ the answers */
const PLANS = cases.list.body.insurers.flatMap(i => i.plans), plan = name => PLANS.find(p => p.name.includes(name)), named = p => ({plan_id: p.plan_id, name: p.name});
const MAPLE = plan('MAPLE'), CEDAR = plan('CEDAR'), BIRCH = plan('BIRCH'), CIGNA = plan('Cigna commercial PPO'), EPO = plan('Cigna commercial EPO'), SMALL = plan('Small plans of Cigna'), UNITED = plan('UnitedHealth'), HUMANA = plan('Humana commercial');
const FRAME = {ready: true, message: null, built_at: '2026-12-11T15:00:00+00:00', months: {from: '2025-12', to: '2026-11', n: 12}, price_year: '2026', behind: null, against: null};
const IDS = {list: 'c1aaaaaaaaaa', percent: 'c2bbbbbbbbbb', gone: 'c3cccccccccc', behind: 'c9efefefef9e', ahead: 'c4dddddddddd', draft: 'c5eeeeeeeeee', doubt: 'c6ffffffffff', past: 'c7abababab7a', saved: 'c8cdcdcdcd8c'};
const contract = (contract_id, name, more) => Object.assign({contract_id, name, scope: 'plan', scope_words: MAPLE.name, insurer: 'Aetna', lob: 'commercial', plan_id: null, list_id: null, plans_n: 1, contract_kind: 'fees',
  prices_words: '312 fees', fees_n: 312, pct: null, medicare_year: null, pa_np_pct: 85, except: [], starts: '2026-01-01', ends: null, contract_state: 'now', source: null, note: null, saved_by: 'owner',
  saved_at: '2026-12-02T16:20:00+00:00', used_by: 'owner', used_at: '2026-12-03T17:05:00+00:00', check: null, elsewhere: []}, more);
const check = (from, to, at_n, under_n, short_cents, over_n, over_cents, codes, without_codes, without_cents, half_n) => ({from, to, lines: at_n + under_n + over_n, at_n, under_n, over_n, short_cents, over_cents, codes,
  without_codes: without_codes || 0, without_cents: without_cents || 0, half_n: half_n || 0});
const HELD = {
  list: contract(IDS.list, 'Aetna PPO, 2026', {scope: 'list', scope_words: 'Aetna', list_id: MAPLE.list_id, plans_n: 3, source: 'aetna-fees-2026.xlsx', note: 'From the amendment of last fall',
    check: check('2026-01-05', '2026-11-28', 64, 5, 8300, 2, 410, 4, 3, 41200, 3)}),
  percent: contract(IDS.percent, 'Cigna at 110%', {scope: 'insurer', scope_words: 'every Cigna commercial plan', insurer: 'Cigna', plans_n: 4, contract_kind: 'percent', prices_words: "110% of Medicare's fee of the year of service", fees_n: 0,
    pct: 110, pa_np_pct: 100, except: [{codes: '11102-11107, 88305', pct: 95}], starts: '2025-06-01', ends: '2027-05-31', check: check('2025-06-04', '2026-11-20', 22, 0, 0, 0, 0, 3)}),
  gone: contract(IDS.gone, 'Humana PPO, 2026', {scope_words: 'Humana commercial PPO', insurer: 'Humana', plans_n: 0}),
  behind: contract(IDS.behind, 'Every Aetna plan, 2026', {scope: 'insurer', scope_words: 'every Aetna commercial plan', plans_n: 3, prices_words: '1 fee', fees_n: 1, elsewhere: [{contract_id: IDS.list, name: 'Aetna PPO, 2026', lines: 26}]}),
  ahead: contract(IDS.ahead, 'Aetna MAPLE PPO, 2027', {plan_id: MAPLE.plan_id, starts: '2027-01-01', contract_state: 'ahead'}),
  draft: contract(IDS.draft, 'Aetna MAPLE PPO, 2026', {plan_id: MAPLE.plan_id, contract_state: 'draft', used_by: null, used_at: null, source: 'maple.csv', check: check('2026-02-03', '2026-11-28', 40, 1, 1500, 0, 0, 2, 1, 6000, 1)}),
  doubt: contract(IDS.doubt, 'UnitedHealthcare, 2026', {scope_words: UNITED.name, insurer: 'UnitedHealth', plan_id: UNITED.plan_id, contract_state: 'draft', used_by: null, used_at: null,
    check: check('2026-01-06', '2026-11-25', 4, 20, 41000, 6, 5200, 5)}),
  past: contract(IDS.past, 'Aetna PPO, 2025', {scope: 'list', scope_words: 'Aetna', list_id: MAPLE.list_id, plans_n: 3, starts: '2025-01-01', ends: '2025-12-31', contract_state: 'past', check: check('2025-12-19', '2025-12-19', 1, 0, 0, 0, 0, 1)}),
};
const target = (insurer, lob, name, lists, plans) => ({insurer_id: plans[0].insurer_id, insurer, lob, name, lists, plans: plans.map(named)});
const ALL = Object.assign({}, FRAME, {contracts: ['list', 'percent', 'gone', 'behind', 'ahead', 'draft', 'doubt', 'past'].map(k => HELD[k]), removed_n: 1, medicare_years: ['2025', '2026'], targets: [
  target('Aetna', 'commercial', 'Aetna commercial', [{list_id: MAPLE.list_id, name: 'Aetna', plans_n: 3}], [MAPLE, CEDAR, BIRCH]),
  target('Cigna', 'commercial', 'Cigna commercial', [{list_id: CIGNA.list_id, name: 'Cigna', plans_n: 4}], [CIGNA, EPO]),
  target('UnitedHealth', 'commercial', 'UnitedHealth commercial', [], [UNITED])]});
const NONE = Object.assign({}, ALL, {contracts: [], removed_n: 0});
const service = (code, family, clinician, part) => ({code, family, part: part || '', place: 'office', clinician});
const priced = (what, fee_cents, usual_cents, at_n, under_n, short_cents, over_n, over_cents, plans) => Object.assign({}, what, {fee_cents, usual_cents, lines: at_n + under_n + over_n, at_n, under_n, over_n, short_cents, over_cents, plans: plans.map(named)});
const one = (k, more) => Object.assign({}, FRAME, {contract: HELD[k], rows: [], without: [], without_n: 0, nowhere_n: 0, others: []}, more);
const ONE = {
  list: one('list', {rows: [
      priced(service('17000', 'Destruction, premalignant', 'physician'), 4500, 4500, 11, 3, 6000, 0, 0, [MAPLE, CEDAR, BIRCH]),
      priced(service('99213', 'Established patient visits', 'pa_np'), 6120, 6120, 13, 2, 2300, 0, 0, [MAPLE]),
      priced(service('99214', 'Established patient visits', 'physician'), 10000, 10000, 22, 0, 0, 2, 410, [MAPLE, CEDAR]),
      priced(service('88305', 'Pathology and lab', 'any', '26'), 5200, 5200, 18, 0, 0, 0, 0, [MAPLE])],
    without: [[service('17110', 'Destruction, benign', 'physician'), 22, 25000], [service('11200', 'Excisions and shaves', 'physician'), 6, 12200], [service('99213', 'Established patient visits', 'unnamed'), 2, 4000]]
      .map(([what, lines, allowed_cents]) => Object.assign({}, what, {lines, allowed_cents, elsewhere_n: 0})), without_n: 3, nowhere_n: 3,
    others: [{contract_id: IDS.ahead, name: HELD.ahead.name, first: true}, {contract_id: IDS.percent, name: 'Every Aetna commercial plan, 2026', first: false}]}),
  percent: one('percent', {rows: [priced(service('99213', 'Established patient visits', 'physician'), 9877, 9877, 22, 0, 0, 0, 0, [CIGNA])]}),
  gone: one('gone'), behind: one('behind', {others: [{contract_id: IDS.list, name: 'Aetna PPO, 2026', first: true}]}), ahead: one('ahead'), past: one('past', {rows: [priced(service('99213', 'Established patient visits', 'physician'), 7200, 7200, 1, 0, 0, 0, 0, [MAPLE])]}),
  draft: one('draft', {rows: [priced(service('99214', 'Established patient visits', 'physician'), 10000, 10000, 40, 1, 1500, 0, 0, [MAPLE])],
    without: [Object.assign(service('17110', 'Destruction, benign', 'physician'), {lines: 1, allowed_cents: 6000, elsewhere_n: 0})], without_n: 1, nowhere_n: 1}),
  doubt: one('doubt', {rows: [priced(service('99213', 'Established patient visits', 'physician'), 11000, 8900, 4, 20, 41000, 6, 5200, [UNITED])]}),
};
ONE.saved = copy(ONE.draft); ONE.saved.contract.contract_id = IDS.saved;
const column = (n, head, samples, column) => ({n, head, samples, column}), fee = (code, part, place, cents) => ({code, part, place, cents});
const READ = {
  file: {source: 'aetna-fees-2026.xlsx', sheets: ['Cover', 'Fees'], sheet: 'Fees', columns: [column(0, 'CPT', ['11102', '17000', '99213'], 'code'), column(1, 'Mod', ['26'], 'modifier'), column(2, 'Description', ['Biopsy of skin', 'Destruction', 'Visit'], 'none'),
      column(3, 'Non-facility', ['110.00', '65.00', '72.00'], 'office'), column(4, 'Facility', ['70.00', '50.00', '55.00'], 'facility')], rows_n: 320, fees_rows: 312, fees_n: 620,
    fees: [fee('11102', '', 'office', 11000), fee('11102', '', 'facility', 7000), fee('11102', '26', 'office', 4550), fee('17000', '', 'office', 6500), fee('17000', '', 'facility', 5000), fee('99213', '', 'office', 7200), fee('99213', '', 'facility', 5500),
      fee('99214', '', 'office', 10000), fee('99214', '', 'facility', 8000), fee('88305', 'TC', 'office', 3000)],
    left: [{why: 'There is no billing code in the row.', n: 6, rows: [2, 9, 40, 41, 77]}, {why: 'Its fee is not an amount.', n: 1, rows: [12]}, {why: 'The same code and place has two fees.', n: 1, rows: [1300]}],
    covers: {codes: 46, with_fee: 40, without: ['17110', '11305']}},
  text: {source: null, sheets: [], sheet: null, columns: [column(0, 'Column 1', ['99213', '11102'], 'code'), column(1, 'Column 2', ['72.00', '110.00'], 'every')], rows_n: 2, fees_rows: 2, fees_n: 2, fees: [fee('99213', '', '', 7200), fee('11102', '', '', 11000)], left: [], covers: null},
  nothing: {source: 'cover.csv', sheets: [], sheet: null, columns: [column(0, 'Dear practice', ['Please find', 'our fees'], 'none')], rows_n: 2, fees_rows: 0, fees_n: 0, fees: [], left: [{why: 'There is no billing code in the row.', n: 2, rows: [2, 3]}],
    covers: {codes: 46, with_fee: 0, without: ['99213']}},
};
READ.few = Object.assign(copy(READ.text), {covers: {codes: 5, with_fee: 2, without: ['17110', '11305', '17000']}});
const SAVED = {contract_id: IDS.saved};
// a plan's page and the list with the engine's fields in them
const onPlan = (k, checked, elsewhere) => { const {contract_id, name, scope, scope_words, prices_words, starts, ends, contract_state} = HELD[k]; return {contract_id, name, scope, scope_words, prices_words, starts, ends, contract_state, check: checked === undefined ? HELD[k].check : checked, elsewhere: elsewhere || HELD[k].elsewhere}; };
const CONTRACT = {kind: 'contract', pct: null, plan_id: null, words: 'your contract'}, UNHELD = 'No contract of yours is on file for it';
const NOTHING = {compared_cents: 0, compared_share: 0, compared_codes: 0, compared_code: null, compared_lines: 0, pct: null, gain_cents: null, below_cents: null, above_cents: null, insurer_part_cents: null, at_charge_n: 0, note: UNHELD};
const planPage = (edit, comparing) => { const b = copy(cases.plan.body); b.contracts = [onPlan('list', check('2026-01-05', '2026-11-28', 41, 3, 4500, 2, 410, 4, 1, 25000)), onPlan('ahead')];
  for(const r of b.rows) Object.assign(r, {contract_cents: null, contract_until: null, contract_held_cents: null, contract_lines: 0, contract_under_n: 0, contract_short_cents: 0}, comparing ? {against_cents: null, pct: null, gain_cents: null, at_charge: false, note: null} : {});
  const fees = {99214: [10000, 24, 0, 0], 17000: [4500, 14, 3, 4500], 88305: [5200, 8, 0, 0], 11305: [9000, 0, 0, 0]};
  for(const r of b.rows) if(fees[r.code]){ const [cents, lines, under, short] = fees[r.code]; Object.assign(r, {contract_cents: cents, contract_lines: lines, contract_under_n: under, contract_short_cents: short},
    comparing && lines ? {against_cents: cents, pct: under ? 0.9286 : 1, gain_cents: short} : {}); }
  if(comparing){ b.against = CONTRACT; Object.assign(b.plan, {compared_cents: 340510, compared_share: 0.231, compared_codes: 3, compared_lines: 46, pct: 0.9881, gain_cents: 4500, below_cents: 4500, above_cents: -410, insurer_part_cents: 4500, at_charge_n: 0}); }
  if(edit) edit(b); return b; };
function listPage(edit){
  const b = copy(cases.list.body), short = {[MAPLE.plan_id]: [46, 0.9881, 4500, -410], [CEDAR.plan_id]: [15, 0.9746, 3800, 0], [CIGNA.plan_id]: [22, 1, 0, 0]};
  b.against = CONTRACT;
  for(const i of b.insurers){
    for(const p of i.plans){ const h = short[p.plan_id]; Object.assign(p, NOTHING, h ? {compared_cents: 300000, compared_share: 0.5, compared_codes: 3, compared_lines: h[0], pct: h[1], gain_cents: h[2], below_cents: h[2], above_cents: h[3], insurer_part_cents: h[2], note: null} : {}); }
    const held = i.plans.filter(p => p.pct != null), gain = held.reduce((n, p) => n + p.gain_cents, 0);
    Object.assign(i, NOTHING, held.length ? {compared_cents: 300000 * held.length, compared_share: 0.5, compared_codes: 3, compared_lines: held.reduce((n, p) => n + p.compared_lines, 0), pct: held.length > 1 ? 0.9843 : 1, gain_cents: gain, below_cents: gain,
      above_cents: held.reduce((n, p) => n + p.above_cents, 0), insurer_part_cents: gain, note: null} : {});
  }
  Object.assign(b.together, {gain_cents: 8300, insurer_part_cents: 8300, at_charge_n: 0});
  b.lead = {kind: 'below', insurer: 'Aetna', payer_kind: 'commercial', plans_n: 2, pct: 0.9843, gain_cents: 8300, insurer_part_cents: 8300, at_charge_n: 0, unread_n: 4, patient_part_cents: 0, insurer_id: MAPLE.insurer_id, plan_id: MAPLE.plan_id, name: MAPLE.name, plan_gain_cents: 4500};
  if(edit) edit(b); return b;
}
const at = k => `/api/insurers/contract?contract=${IDS[k]}`, planAt = p => `/api/insurers/plan?plan=${p.plan_id}`;
const EXAMPLES = Object.assign({contracts: ['ContractsAnswer', ALL], none: ['ContractsAnswer', NONE], saved: ['SavedAnswer', SAVED], plan: ['PlanAnswer', planPage()], plan_compared: ['PlanAnswer', planPage(null, true)], list_compared: ['ListAnswer', listPage()]},
  Object.fromEntries(Object.entries(ONE).map(([k, b]) => ['one_' + k, ['ContractAnswer', b]])), Object.fromEntries(Object.entries(READ).map(([k, b]) => ['read_' + k, ['ReadAnswer', b]])));
if(process.argv[3] === 'answers'){ console.log(JSON.stringify(EXAMPLES)); process.exit(0); }

/* ------------------------------------------------------------------ the pages' own scripts, with a browser's few things around them */
const good = body => ({status: 200, body});
const ANSWERS = Object.assign({}, Object.fromEntries(Object.values(cases).filter(c => c.state === 'built').map(c => [c.request, good(c.body)])),
  {'/api/insurers/contracts': good(ALL), '/api/insurers/contracts/read': good(READ.file), '/api/insurers/contracts/save': good(SAVED), [planAt(MAPLE)]: good(planPage()), [planAt(MAPLE) + '&against=contract']: good(planPage(null, true)), '/api/insurers?against=contract': good(listPage())},
  Object.fromEntries(['confirm', 'end', 'remove'].map(k => ['/api/insurers/contracts/' + k, good(SAVED)])), Object.fromEntries(Object.keys(ONE).map(k => [at(k), good(ONE[k])])));
function site(more, meta){
  const answers = Object.assign({}, ANSWERS, more), grab = (src, re) => { const m = src.match(re); if(!m) throw new Error('not found: ' + re); return m[0]; };
  const index = read('index.html'), asked = [], landed = [], hist = [{state: null}], listeners = {};
  const body = {classList: {toggle(){}, remove(){}}, appendChild(){}};
  const ctx = {console, URLSearchParams, FormData, setTimeout, clearTimeout, state: {tab: 'insurers', meta: meta || {}},
    document: {activeElement: null, body, getElementById: () => null, createElement: () => ({click(){}, remove(){}})},
    history: {get state(){ return hist[hist.length - 1].state; }, replaceState(s){ hist[hist.length - 1] = {state: s}; }, pushState(s){ hist.push({state: s}); },
      back(){ this.go(-1); }, go(n){ hist.splice(n); (listeners.popstate || []).forEach(f => f({state: hist[hist.length - 1].state})); }},
    openDetail(){}, openClaim(){}, render(){},
    fetch: async (address, opts) => {
      const sent = opts && opts.body, form = sent instanceof FormData;
      asked.push({address, sent: !sent ? null : form ? {about: JSON.parse(sent.get('about')), file: sent.get('file') && sent.get('file').name, text: sent.get('text')} : JSON.parse(sent), xhr: ((opts || {}).headers || {})['X-Requested-With']});
      let a = (Object.entries(answers).find(([k]) => norm(k) === norm(address)) || [])[1];
      a = await (typeof a === 'function' ? a(asked[asked.length - 1]) : a);
      if(a === 'down') throw new TypeError('Failed to fetch');
      return !a ? {ok: false, status: 404, json: async () => ({detail: 'not in the test: ' + address})} : {ok: a.status === 200, status: a.status, json: async () => copy(a.body)};
    }};
  ctx.window = Object.assign(ctx, {matchMedia: () => ({matches: false}), addEventListener: (k, f) => { (listeners[k] = listeners[k] || []).push(f); }, getSelection: () => '', scrollTo(){}, scrollY: 0});
  vm.createContext(ctx);
  const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const plansOf = [^\n]*\n/, /const esc = [^\n]*\n/, /async function api\(path, opts\)\{[\s\S]*?return r\.json\(\); \}/, /function qs\(o\)[^\n]*\n/].map(re => grab(index, re)).join('\n');
  for(const src of [helpers, 'const palette = [];', read('providers.js'), read('insurers.js'), read('contracts.js')]) vm.runInContext(src, ctx);
  // what is on the page, found by its data- words as the page finds it; a box says so when it is given the focus
  const data = tag => Object.fromEntries([...tag.matchAll(/ data-([a-z]+)="([^"]*)"/g)].map(m => [m[1], plain(m[2])]));
  const find = s => { const want = [...s.matchAll(/\[data-([a-z]+)(?:="([^"]*)")?\]/g)], of = s.match(/^\.([a-z-]+)$/);
    return (v.innerHTML.match(/<[a-z][^>]*>/g) || []).filter(t => of ? new RegExp(`class="([^"]* )?${of[1]}[ "]`).test(t) : want.length && want.every(([, k, x]) => k in data(t) && (x === undefined || data(t)[k] === x)))
      .map(t => { const e = {tag: t, dataset: data(t), value: '', placeholder: '', focus(){ landed.push(e.dataset.im ? [e.dataset.im, e.dataset.k, e.dataset.n].filter(x => x != null).join(' ') : s); }, click(){ landed.push('press ' + e.dataset.im); }}; return e; }); };
  const lock = {'#pvUnlock': {}, '#pvKey': {focus(){}}}, held = [];
  const v = {innerHTML: '', isConnected: true, classList: {add(){}, remove(){}}, addEventListener(){}, contains: () => false, querySelectorAll: s => find(s), querySelector: s => { const e = lock[s] || find(s)[0] || null; if(e) held.push(e); return e; }};
  const later = () => new Promise(done => setTimeout(done, 0)), tick = (e, more) => { const b = Object.assign({closest: s => s === '[data-im]' ? b : null}, e, more); return b; };
  const press = async (...parts) => {
    const tag = (v.innerHTML.match(/<button[^>]*>/g) || []).find(t => parts.every(p => t.includes(p)));
    if(!tag) throw new Error('no button with ' + parts.join(' ') + ' in ' + text(v.innerHTML).slice(0, 900));
    await v.onclick({target: tick({tagName: 'BUTTON', disabled: false, dataset: data(tag)})}); await later();
  };
  const there = (im, more) => { const e = find(`[data-im="${im}"]`).find(x => Object.entries(more || {}).every(([k, y]) => x.dataset[k] === y)); if(!e) throw new Error(`no box ${im} in ${text(v.innerHTML).slice(0, 900)}`); return e; };
  const change = async (im, value, more, with_) => { await v.onchange({target: tick(there(im, more), Object.assign({value}, with_))}); await later(); };
  const type = (im, value, more) => v.oninput({target: tick(there(im, more), {value})});
  const submit = async (k, wait) => { if(!v.innerHTML.includes(`data-imform="${k}"`)) throw new Error('no form ' + k); const done = v.onsubmit({preventDefault(){}, target: {dataset: {imform: k}}}); if(wait === false) return done; await done; await later(); };
  return {ctx, v, asked, landed, held, press, change, type, submit, find, run: code => vm.runInContext(code, ctx), open: () => ctx.insurersTab(v), file: name => change('ctfile', '', null, {files: [new File(['x'], name || 'aetna-fees-2026.xlsx')]}),
    get html(){ return v.innerHTML; }, get said(){ return text(v.innerHTML); }, fire: k => (listeners[k] || []).forEach(f => f({})), counted: () => vm.runInContext('(() => { const was = imDraw; let n = 0; imDraw = () => { n++; return was(); }; return () => n; })()', ctx), get last(){ return asked[asked.length - 1]; }, get add(){ return ctx.state.im.now.add; }, sent: k => asked.filter(a => a.address === '/api/insurers/contracts/' + k)};
}
const opened = async (view, more, x) => { const s = site(more); await s.open(); await s.ctx.imGo(Object.assign({view}, x)); return s; };
const formOf = async more => { const s = await opened('contracts', more); await s.press('data-im="ctadd"'); return s; };
const oneOf = (k, more) => opened('contract', more, {contract: IDS[k]});
const cells = r => (r.match(/<td[\s>][\s\S]*?<\/td>/g) || []).map(text), filled = html => (html.match(/<button[^>]*class="[^"]*\bprimary\b[^>]*>[^<]*/g) || []).map(text);
const LONG = {detail: "The site's own sentence about what was sent."}, no = status => ({status, body: LONG});
const words = s => s.run('({columns: Object.keys(CT_COLUMNS), places: Object.keys(CT_PLACES), states: Object.keys(CT_STATES), help: CT_HOW, limits: [CT_PCT, CT_PA, CT_NAME, CT_NOTE, CT_EXCEPT, CT_MB]})');
function finish(said){
  const wrong = Object.entries(out).filter(([, r]) => !r[0]);
  console.log(JSON.stringify({checks: Object.keys(out).length, wrong: Object.fromEntries(wrong), words: said}));
  process.exit(wrong.length ? 1 : 0);
}

async function drawn(){
  // ---------------------------------------------------------------- every contract on file
  const s = site(); await s.open();
  ok('the_list_leads_to_it', /data-im="contracts">Your contracts<\/button>/.test(s.html), s.said.slice(0, 600));
  await s.press('data-im="contracts"');
  same('its_own_address', s.last.address, '/api/insurers/contracts');
  has('what_a_contract_does', s.said, "Your contracts Add the prices you agreed with an insurer, and each payment for a service inside the contract's dates is checked against them. The pages then say how many payments were as agreed, and how much the others were short.", '‹ All insurers');
  same('one_filled_button', filled(s.html), ['Add a contract']);
  has('the_heads', s.said, 'Contract For Prices Dates State Payments checked Under it Short');
  const rows = Object.fromEntries(rowsOf(s.html).slice(1).map(r => [cells(r)[0], cells(r).slice(1)]));
  same('in_use', rows['Aetna PPO, 2026'], ['The price list Aetna', '312 fees', 'From Jan 1, 2026', 'In use', '71', '5', '$83']);
  same('a_percent_with_its_exceptions', rows['Cigna at 110%'], ['Every Cigna commercial plan', "110% of Medicare's fee of the year of service, 95% for 11102-11107, 88305", 'Jun 1, 2025 to May 31, 2027', 'In use', '22', '0', '$0']);
  same('its_plan_is_gone', rows['Humana PPO, 2026'], ['Humana commercial PPO no plan on file fits it any more, so it is compared with nothing', '312 fees', 'From Jan 1, 2026', 'In use', 'none yet', '–', '–']);
  same('another_counts_first', rows['Every Aetna plan, 2026'], ['Every Aetna commercial plan', '1 fee', 'From Jan 1, 2026', 'In use', 'none another contract counts first', '–', '–']);
  same('starts_later', rows['Aetna MAPLE PPO, 2027'].slice(2), ['From Jan 1, 2027', 'Starts Jan 1, 2027', 'none yet', '–', '–']);
  same('a_draft', rows['Aetna MAPLE PPO, 2026'].slice(0, 6), ['Aetna commercial PPO (MAPLE PPO)', '312 fees', 'From Jan 1, 2026', 'Draft', '41', '1']);
  same('ended', rows['Aetna PPO, 2025'].slice(2), ['Jan 1, 2025 to Dec 31, 2025', 'Ended Dec 31, 2025', '1', '0', '$0']);
  has('what_a_draft_is', s.said, 'No page compares with a draft. Open it to see how it fits what was paid, and to use it.', '1 contract was removed. No page compares with it.');
  has('how_it_is_checked', s.said, 'How a payment is checked against a contract', 'within 1% of that', 'at most 24 months back', 'your own charge where that is lower');
  await s.press('data-im="contract"', IDS.percent);
  same('a_press_opens_it', s.last.address, at('percent')); has('and_the_way_back', s.said, '‹ Your contracts Cigna at 110% In use.');
  const two = await opened('contracts', {'/api/insurers/contracts': good(Object.assign(copy(ALL), {removed_n: 2, contracts: [HELD.past]}))});
  has('two_were_removed', two.said, '2 contracts were removed. No page compares with them.'); hasNot('no_draft_no_word_of_it', two.said, 'No page compares with a draft');
  const none = await opened('contracts', {'/api/insurers/contracts': good(NONE)});
  has('none_yet', none.said, 'No contract is on file yet With one, the page says, payment by payment, whether you were paid what was agreed.', "the contract's fee schedule: the insurer sends it when you ask for it, or its provider portal has it.");
  hasNot('none_yet_no_table', none.html, '<table', 'removed'); same('none_yet_one_filled_button', filled(none.html), ['Add a contract']);
  const told = await opened('contracts', {'/api/insurers/contracts': good(Object.assign(copy(ALL), {message: 'The figures are being made again.'}))});
  has('the_servers_own_word', told.said, 'The figures are being made again.');
  const unready = await opened('contracts', {'/api/insurers/contracts': good({ready: false, message: 'No figures yet: see the Data tab.', built_at: null, months: null, price_year: null, behind: null, against: null})});
  has('not_ready', unready.said, 'No figures yet: see the Data tab.');
  const refused = await opened('contract', {[at('list')]: no(404)}, {contract: IDS.list});
  has('one_that_is_gone', refused.said, LONG.detail, 'Try again');

  // ---------------------------------------------------------------- adding one: whom it is for, its dates, its prices
  const f = await formOf();
  same('the_form_has_the_focus', f.landed.slice(-1), ['ctof']);
  const order = ['Whom it is for', 'Its dates', 'Its prices', 'PAs and NPs', 'What to call it'].map(x => f.html.indexOf(`<legend>${x}</legend>`));
  ok('the_parts_in_order', order.every((x, i) => x > 0 && (!i || x > order[i - 1])), order);
  same('the_forms_one_filled_button', filled(f.html), ['Read it']);
  hasNot('the_table_is_away', f.html, 'ct-all', 'data-im="ctadd"');
  has('each_insurers_line', f.said, 'Insurer Pick an insurer Aetna commercial Cigna commercial UnitedHealth commercial'); hasNot('first_the_insurer', f.html, 'data-im="ctwhom"');
  const idle = f.asked.length; await f.change('ctof', `${MAPLE.insurer_id}|commercial`);
  has('then_which_plans', f.html, '<option value="all" selected>Every Aetna commercial plan</option>', `<optgroup label="One price list"><option value="list|${MAPLE.list_id}">Aetna (3 plans)</option></optgroup>`, `<optgroup label="One plan"><option value="plan|${MAPLE.plan_id}">Aetna commercial PPO (MAPLE PPO)</option>`);
  same('nothing_asked_for_a_pick', f.asked.length, idle);
  await f.change('ctwhom', `plan|${CEDAR.plan_id}`); has('the_plan_picked_stays', f.html, `<option value="plan|${CEDAR.plan_id}" selected>`);
  await f.change('ctof', `${CIGNA.insurer_id}|commercial`); has('another_insurer_starts_at_every_plan', f.html, '<option value="all" selected>Every Cigna commercial plan</option>');
  await f.change('ctof', `${UNITED.insurer_id}|commercial`); hasNot('no_price_list_no_group', f.html, 'One price list');
  // an insurer with two lines of business, one of them small plans only; a plan that is not there any more; a name of 80 letters at most
  const wide = await formOf({'/api/insurers/contracts': good(Object.assign(copy(ALL), {targets: [...ALL.targets, {insurer_id: MAPLE.insurer_id, insurer: 'Aetna', lob: 'medicare advantage', name: 'Aetna Medicare Advantage ' + 'and its other names '.repeat(4), lists: [], plans: []}]}))});
  same('no_name_without_an_insurer', wide.find('[data-im="ctname"]')[0].tag.match(/placeholder="([^"]*)"/)[1], ''); wide.type('ctstarts', '2026-01-01'); await wide.change('ctfrom', 'text', {k: 'text'}); same('nor_with_a_day_alone', wide.find('[data-im="ctname"]')[0].tag.match(/placeholder="([^"]*)"/)[1], '');
  await wide.change('ctof', `${MAPLE.insurer_id}|medicare advantage`); has('the_other_line_of_business', wide.html, '<option value="all" selected>Every Aetna Medicare Advantage and its'); hasNot('no_plan_no_group', wide.html, 'One plan', 'One price list'); same('a_name_of_eighty_letters', wide.find('[data-im="ctname"]')[0].tag.match(/placeholder="([^"]*)"/)[1].length, 80);
  hasNot('a_pick_is_no_question', wide.html, 'role="alert"'); same('what_helps_is_read_with_the_box', wide.find('[data-im="ctname"]')[0].tag.includes('aria-describedby="ctnameHelp"'), true);
  const lost = await opened('contracts', {}, {add: Object.assign(site().run('ctNew()'), {ctof: `${MAPLE.insurer_id}|commercial`, ctwhom: 'plan|aaaaaaaaaaaa', ctstarts: '2026-01-01', ctfrom: 'percent', ctpct: '100'})}); has('a_plan_that_is_gone', lost.html, '<option value="all" selected>Every Aetna commercial plan</option>');
  await lost.submit('ctadd'); same('is_not_sent', lost.sent('save')[0].sent.about.target, {insurer_id: MAPLE.insurer_id, lob: 'commercial'});
  await f.change('ctof', `${MAPLE.insurer_id}|commercial`);
  has('the_two_days', f.html, /<label for="ctstarts">Its first day<\/label><input type="date" id="ctstarts"/, /<label for="ctends">Its last day, if it has one<\/label><input type="date" id="ctends"/); has('what_the_days_do', f.said, 'Only payments for services on these days are checked.');
  has('three_ways_of_prices', f.html, /name="ctfrom"[^>]* value="file" checked> A file of fees/, / value="text"> Fees pasted as text/, / value="percent"> A percent of Medicare&#39;s fee|value="percent"> A percent of Medicare's fee/);
  has('what_pas_are_paid', f.html, /Percent of these fees they are paid<\/label><input type="number" id="ctpa"[^>]* min="50" max="100"[^>]* value="85"/);
  await f.submit('ctadd');
  same('no_file_no_question', [f.asked.length, f.landed.slice(-1)[0]], [idle, 'ctpick']); has('no_file_said_by_its_button', f.html, '</div><span class="error" id="ctpickBad" role="alert">Choose the file with the fees first.</span></div>'); hasNot('and_said_once', f.html, '<p class="im-bad"');
  await f.change('ctfrom', 'text', {k: 'text'}); hasNot('another_way_drops_what_was_said', f.html, 'role="alert"'); await f.change('ctfrom', 'file', {k: 'file'});
  await f.press('data-im="ctpick"'); same('the_button_opens_the_files', f.landed.slice(-1), ['press ctfile']);
  await f.file(); has('the_file_by_its_name', f.said, 'Choose another file aetna-fees-2026.xlsx'); hasNot('what_was_said_is_gone', f.html, 'role="alert"'); same('then_read_it', f.landed.slice(-1), ['ctgo']);
  await f.change('ctfile', '', null, {files: []}); has('no_file_chosen_keeps_the_first', f.said, 'Choose another file aetna-fees-2026.xlsx'); has('nothing_is_saved_yet', f.said, 'Read it Cancel Nothing is saved yet. You see first how the fees were read.');
  const unasked = f.asked.length; await f.change('ctof', `${CIGNA.insurer_id}|commercial`); await f.change('ctof', `${MAPLE.insurer_id}|commercial`); same('a_pick_before_reading_asks_nothing', [f.asked.length, f.html.includes('role="alert"')], [unasked, false]);

  // ---------------------------------------------------------------- how a file was read
  await f.submit('ctadd');
  same('sent_to_be_read', [f.last.address, f.last.sent, f.last.xhr], ['/api/insurers/contracts/read', {about: {kind: 'fees', target: {insurer_id: MAPLE.insurer_id, lob: 'commercial'}}, file: 'aetna-fees-2026.xlsx', text: null}, 'remitwatch']);
  same('the_reading_has_the_focus', f.landed.slice(-1), ['.ct-read']);
  has('how_many_fees', f.said, 'How it was read 620 fees on 312 of 320 rows of aetna-fees-2026.xlsx.');
  has('which_sheet', f.html, '<option value="Fees" selected>Fees</option>');
  const picked = html => Object.fromEntries([...html.matchAll(/<select data-im="ctcolumn" data-n="(\d+)"[\s\S]*?<\/select>/g)].map(m => [m[1], (m[0].match(/value="([a-z]+)" selected/) || [])[1]]));
  same('its_guess_is_set', picked(f.html), {0: 'code', 1: 'modifier', 2: 'none', 3: 'office', 4: 'facility'});
  has('each_column_with_its_values', f.said, 'Column Its first values What it is CPT 11102, 17000, 99213', 'Non-facility 110.00, 65.00, 72.00');
  has('every_choice_of_a_column', f.said, 'Billing code Modifier (26 or TC) Fee in the office Fee in a facility Fee, the same everywhere Not used');
  const fees = rowsOf(f.html.slice(f.html.indexOf('ct-fees'))).slice(1).map(cells);
  has('the_first_ten', f.said, 'The first 10, as they would be saved Code Part Where Fee'); same('a_fee_as_saved', [fees.length, fees[0], fees[2], fees[9]], [10, ['11102', 'Whole service', 'Office', '$110.00'], ['11102', 'Reading only (26)', 'Office', '$45.50'], ['88305', 'Technical part only (TC)', 'Office', '$30.00']]);
  has('what_is_left_out', f.said, 'Left out: 8 rows 6 rows: There is no billing code in the row. Rows 2, 9, 40, 41, 77 and 1 more. 1 row: Its fee is not an amount. Row 12.', 'Row 1,300.');
  has('how_many_codes_have_a_fee', f.said, '40 of the 46 codes these plans paid have a fee here. No fee for 17110, 11305 and 4 more.'); hasNot('most_have_one', f.said, 'less than half');
  same('then_it_can_be_saved', filled(f.html), ['Save as a draft']); has('what_saving_does', f.said, 'A draft is compared with nowhere. Its page opens next and shows how it fits what was paid.');
  // another column, another sheet, another plan: read again with what was said
  const stands = f.landed.length; await f.change('ctcolumn', 'every', {n: '3'}); same('a_choice_keeps_the_focus', f.landed.slice(stands).includes('.ct-read'), false);
  same('a_column_is_read_again', [f.sent('read').length, f.last.sent.about], [2, {kind: 'fees', target: {insurer_id: MAPLE.insurer_id, lob: 'commercial'}, sheet: 'Fees', columns: {code: 0, modifier: 1, every: 3, facility: 4}}]);
  await f.change('ctcolumn', 'code', {n: '2'});
  same('one_column_for_each_kind', f.last.sent.about.columns, {modifier: 1, code: 2, office: 3, facility: 4});
  await f.change('ctcolumn', 'none', {n: '4'}); same('a_column_not_used', f.last.sent.about.columns, {code: 0, modifier: 1, office: 3});
  await f.change('ctsheet', 'Cover'); same('another_sheet_has_other_columns', f.last.sent.about, {kind: 'fees', target: {insurer_id: MAPLE.insurer_id, lob: 'commercial'}, sheet: 'Cover'});
  await f.change('ctwhom', `list|${MAPLE.list_id}`); same('whom_it_is_for_is_read_again', [f.sent('read').length, f.last.sent.about.target], [6, {insurer_id: MAPLE.insurer_id, lob: 'commercial', list_id: MAPLE.list_id}]);
  await f.change('ctwhom', `plan|${MAPLE.plan_id}`); same('for_one_plan', f.last.sent.about.target, {insurer_id: MAPLE.insurer_id, lob: 'commercial', plan_id: MAPLE.plan_id});

  // ---------------------------------------------------------------- saving it
  const reads = f.sent('read').length; await f.submit('ctadd');
  same('no_first_day', [f.sent('save').length, f.landed.slice(-1)[0]], [0, 'ctstarts']); has('no_first_day_said_under_its_box', f.html, /<input type="date" id="ctstarts" data-im="ctstarts" aria-invalid="true" aria-describedby="ctstartsBad"[^>]*><span class="error" id="ctstartsBad" role="alert">Type its first day\.<\/span>/);
  f.type('ctstarts', '2026-01-01'); f.type('ctends', '2025-12-31'); await f.submit('ctadd');
  same('the_last_before_the_first', [f.sent('save').length, f.landed.slice(-1)[0], /role="alert">Its last day is before its first day\.</.test(f.html)], [0, 'ctends', true]);
  f.type('ctends', ''); for(const x of ['', '49', '101', '85.555', 'x']){ f.type('ctpa', x); await f.submit('ctadd'); same(`pas_paid_${x || 'nothing'}`, [f.sent('save').length, f.landed.slice(-1)[0], /Type what PAs and NPs are paid of these fees, from 50 to 100 percent\./.test(f.html)], [0, 'ctpa', true]); }
  f.type('ctpa', '87.5'); f.type('ctname', '  '); f.type('ctnote', ' From the amendment '); await f.submit('ctadd', false) || 0; await new Promise(done => setTimeout(done, 5));
  same('sent_to_be_saved', f.sent('save').map(a => a.sent), [{about: {kind: 'fees', target: {insurer_id: MAPLE.insurer_id, lob: 'commercial', plan_id: MAPLE.plan_id}, sheet: 'Fees', columns: {code: 0, modifier: 1, office: 3, facility: 4},
    name: 'Aetna commercial PPO (MAPLE PPO), from Jan 2026', starts: '2026-01-01', ends: '', pa_np_pct: 87.5, note: 'From the amendment'}, file: 'aetna-fees-2026.xlsx', text: null}]);
  same('nothing_read_twice_to_save', f.sent('read').length, reads);
  same('its_own_page_opens', f.last.address, at('saved')); has('a_draft_as_saved', f.said, '‹ Your contracts Aetna MAPLE PPO, 2026 Draft');
  await f.press('data-im="back"'); hasNot('the_form_is_gone', f.html, 'data-imform'); same('and_the_list_asked_again', f.last.address, '/api/insurers/contracts');

  // pasted text, with no insurer picked yet
  const t = await formOf({'/api/insurers/contracts/read': good(READ.text)});
  await t.change('ctfrom', 'text', {k: 'text'}, {checked: true}); has('how_text_is_pasted', t.said, 'One fee a line: the billing code, 26 or TC where it is only that part, then the fee.');
  await t.submit('ctadd'); same('no_text_no_question', [t.sent('read').length, t.landed.slice(-1)[0], /role="alert">Paste the fees first\.</.test(t.html)], [0, 'cttext', true]);
  t.type('cttext', '99213, 72.00\n11102, 110.00'); await t.submit('ctadd');
  same('text_sent_to_be_read', t.last.sent, {about: {kind: 'fees'}, file: null, text: '99213, 72.00\n11102, 110.00'});
  has('text_read', t.said, '2 fees on 2 of 2 rows. Column', 'As they would be saved', '99213 Whole service Everywhere $72.00', 'No row is left out.', 'Pick the insurer above, and this says how many of the codes it paid have a fee here.');
  hasNot('text_has_no_sheet', t.html, 'ctsheet'); has('the_text_stays', t.html, '>99213, 72.00\n11102, 110.00</textarea>');
  await t.submit('ctadd'); same('no_insurer', [t.sent('save').length, t.landed.slice(-1)[0], /role="alert">Pick the insurer it is with\.</.test(t.html)], [0, 'ctof', true]);
  t.type('cttext', '99213, 73.00'); hasNot('other_text_is_not_what_was_read', t.html, 'How it was read'); same('so_it_is_read_first', filled(t.html), ['Read it']);
  const drew = t.counted(); t.type('cttext', '99213, 73.0'); t.type('cttext', '99213, 73.00'); same('nothing_is_drawn_at_each_letter', drew(), 0);
  t.type('cttext', ' \n '); await t.submit('ctadd'); same('blanks_are_no_fees', [t.sent('read').length, /role="alert">Paste the fees first\.</.test(t.html)], [1, true]); t.type('cttext', '99213, 73.00');
  await t.submit('ctadd'); same('other_text_is_read_with_no_column_of_the_last', t.last.sent, {about: {kind: 'fees'}, file: null, text: '99213, 73.00'});
  await t.change('ctfrom', 'file', {k: 'file'}, {checked: true}); hasNot('another_way_is_not_what_was_read', t.html, 'How it was read'); has('and_its_own_box', t.html, 'data-im="ctpick"');
  // back to the text that was typed before: it is read by itself, not with what was picked for the file
  await t.file(); await t.submit('ctadd'); await t.change('ctcolumn', 'none', {n: '1'}); await t.change('ctfrom', 'text', {k: 'text'}); await t.submit('ctadd'); same('each_way_is_read_by_itself', t.last.sent, {about: {kind: 'fees'}, file: null, text: '99213, 73.00'});
  // text after a file: the file is not sent. Lines read without columns: no table of columns, and none is sent
  const bareText = Object.assign(copy(READ.text), {columns: []}), after = await formOf({'/api/insurers/contracts/read': () => good(after.last.sent.text ? bareText : READ.file)}); await after.change('ctof', `${MAPLE.insurer_id}|commercial`); after.type('ctstarts', '2026-01-01'); await after.file(); await after.submit('ctadd');
  await after.change('ctfrom', 'text', {k: 'text'}); after.type('cttext', '99213 72.00'); await after.submit('ctadd'); same('the_text_alone_is_sent', after.last.sent, {about: {kind: 'fees', target: {insurer_id: MAPLE.insurer_id, lob: 'commercial'}}, file: null, text: '99213 72.00'});
  hasNot('no_columns_no_table', after.html, 'Its first values'); await after.submit('ctadd'); same('no_columns_none_sent', 'columns' in after.sent('save')[0].sent.about, false);
  // another file: read as a new one, with no column and no sheet of the last, and never saved as what the last was read as
  const next = await formOf(); await next.change('ctof', `${MAPLE.insurer_id}|commercial`); next.type('ctstarts', '2026-01-01'); await next.file(); await next.submit('ctadd'); await next.change('ctcolumn', 'none', {n: '1'}); await next.file('aetna-fees-2027.csv');
  same('another_file_is_not_what_was_read', [filled(next.html), next.html.includes('How it was read')], [['Read it'], false]); await next.submit('ctadd'); same('it_is_read_as_a_new_one', next.last.sent, {about: {kind: 'fees', target: {insurer_id: MAPLE.insurer_id, lob: 'commercial'}}, file: 'aetna-fees-2027.csv', text: null});
  const edge = await formOf({'/api/insurers/contracts/read': good(Object.assign(copy(READ.file), {sheets: ['Fees'], columns: [column(0, 'CPT', [], 'code')], covers: {codes: 4, with_fee: 2, without: ['17110', '11305']}}))}); await edge.file(); await edge.submit('ctadd');
  hasNot('one_sheet_no_choice', edge.html, 'data-im="ctsheet"'); same('a_column_with_no_value', cells(rowsOf(edge.html.slice(edge.html.indexOf('ct-cols')))[1]).slice(0, 2), ['CPT', '–']); has('half_have_a_fee', edge.said, '2 of the 4 codes these plans paid have a fee here.'); hasNot('half_is_not_less_than_half', edge.said, 'less than half');
  const few = await formOf({'/api/insurers/contracts/read': good(READ.few)}); await few.file('few.csv'); await few.submit('ctadd'); has('fewer_than_half', few.said, '2 of the 5 codes these plans paid have a fee here. No fee for 17110, 11305, 17000. That is less than half: is this the whole fee schedule, and of this insurer?');
  const full = await formOf({'/api/insurers/contracts/read': good(Object.assign(copy(READ.text), {covers: {codes: 5, with_fee: 5, without: []}}))}); await full.file(); await full.submit('ctadd'); has('every_code_has_one', full.said, 'All 5 codes these plans paid have a fee here.'); hasNot('every_code_has_one_no_more', full.said, 'No fee for', 'less than half');
  const bare = await formOf({'/api/insurers/contracts/read': good(Object.assign(copy(READ.text), {covers: {codes: 0, with_fee: 0, without: []}}))}); await bare.file(); await bare.submit('ctadd'); has('no_code_paid_yet', bare.said, 'These plans paid no code at full price in the last months, so nothing can be compared yet.');
  const cover = await formOf({'/api/insurers/contracts/read': good(READ.nothing)}); await cover.change('ctof', `${MAPLE.insurer_id}|commercial`); await cover.file('cover.csv'); await cover.submit('ctadd'); cover.type('ctstarts', '2026-01-01');
  same('what_is_wrong_is_read_with_the_box', (x => { cover.type('ctpa', '1'); return x; })(cover.find('[data-im="ctpa"]')[0].tag.includes('aria-describedby="ctpaHelp"')), true);
  has('no_fee_read', cover.said, '0 fees on 0 of 2 rows of cover.csv. Say which column is which, or choose another file.'); await cover.submit('ctadd');
  same('nothing_to_save', [cover.sent('save').length, /role="alert">No fee could be read, so there is nothing to save\./.test(cover.html)], [0, true]);
  const ten = await formOf(); const tenFile = new File([], 'ten.pdf'); Object.defineProperty(tenFile, 'size', {value: 10 * 1024 * 1024}); await ten.change('ctfile', '', null, {files: [tenFile]}); await ten.submit('ctadd'); same('a_file_of_ten_megabytes_is_sent', ten.sent('read').length, 1);
  const big = await formOf(); await big.change('ctfile', '', null, {files: [{name: 'big.pdf', size: 10 * 1024 * 1024 + 1}]}); await big.submit('ctadd'); same('a_file_too_large_is_not_sent', [big.sent('read').length, /role="alert">That file is larger than 10 MB\./.test(big.html)], [0, true]);

  // ---------------------------------------------------------------- a percent of Medicare's fee
  const p = await formOf(); await p.change('ctof', `${CIGNA.insurer_id}|commercial`); await p.change('ctfrom', 'percent', {k: 'percent'}, {checked: true});
  same('a_percent_needs_no_reading', filled(p.html), ['Save as a draft']); hasNot('a_percent_has_no_file', p.html, 'data-im="ctpick"', 'data-im="cttext"');
  has('of_which_year', p.html, '<option value="" selected>The year of each service</option><option value="2025">2025, whatever the year of service</option><option value="2026">2026, whatever the year of service</option>');
  has('another_years_fee', p.said, "Medicare's fees of 2025 and 2026 are on file. Does your contract go by the fee of another year? Then add its fees as a file.");
  p.type('ctstarts', '2026-03-01'); same('the_name_follows_the_day', p.held.filter(x => x.dataset.im === 'ctname').slice(-1)[0].placeholder, 'Cigna commercial, from Mar 2026');
  for(const x of ['', '0', '1000.5', '110.125', '-5']){ p.type('ctpct', x); await p.submit('ctadd'); same(`percent_${x || 'nothing'}`, [p.sent('save').length, p.landed.slice(-1)[0], /Type the percent of Medicare's fee, from 1 to 1000, with two decimals at most\./.test(plain(p.html))], [0, 'ctpct', true]); }
  p.type('ctpct', '110.5'); await p.change('ctyear', '2026'); has('first_the_words_what_it_adds', p.html, '>Add codes with a percent of their own</button>'); await p.press('data-im="ctexmore"'); await p.press('data-im="ctexmore"'); same('a_new_exception_has_the_focus', p.landed.slice(-1), ['ctexcodes 1']);
  has('the_year_picked_stays', p.html, '<option value="2026" selected>2026, whatever the year of service</option>'); has('then_more_of_them', p.html, '>Add more codes</button>');
  p.type('ctexcodes', '11102-11107, 88305', {n: '0'}); await p.submit('ctadd'); same('codes_without_a_percent', [p.sent('save').length, p.landed.slice(-1)[0], /need both: the codes, and their percent\./.test(p.html)], [0, 'ctexcodes 0', true]); same('and_its_box_says_so', p.find('[data-im="ctexcodes"]').map(x => x.tag.includes('aria-invalid="true"')), [true, false]);
  p.type('ctexpct', '95', {n: '0'}); p.type('ctexpct', '90', {n: '1'}); await p.submit('ctadd'); same('a_percent_without_codes', [p.sent('save').length, p.landed.slice(-1)[0]], [0, 'ctexcodes 1']);
  await p.press('data-im="ctexless"', 'data-n="1"'); has('the_other_line_stays', p.html, 'value="11102-11107, 88305"'); same('taken_out_the_focus_stays_near', p.landed.slice(-1), ['ctexmore']); await p.press('data-im="ctexmore"'); p.type('ctname', 'Cigna at 110.5%'); await p.submit('ctadd');
  same('a_percent_sent', p.sent('save').map(a => a.sent), [{about: {kind: 'percent', target: {insurer_id: CIGNA.insurer_id, lob: 'commercial'}, name: 'Cigna at 110.5%', starts: '2026-03-01', ends: '', pa_np_pct: 85, note: '', pct: 110.5, medicare_year: '2026', except: [{codes: '11102-11107, 88305', pct: 95}]}, file: null, text: null}]);
  const oneDay = await formOf(); await oneDay.change('ctof', `${CIGNA.insurer_id}|commercial`); await oneDay.change('ctfrom', 'percent', {k: 'percent'}); for(const [k, x] of [['ctstarts', '2026-03-01'], ['ctends', '2026-03-01'], ['ctpct', '100']]) oneDay.type(k, x); await oneDay.submit('ctadd'); same('a_contract_of_one_day', oneDay.sent('save').length, 1);
  await oneDay.press('data-im="back"'); await oneDay.press('data-im="ctadd"'); const upTo = oneDay.landed.length; await oneDay.press('data-im="ctcancel"'); same('cancel_leaves_the_button_with_the_focus', [oneDay.landed.slice(upTo), oneDay.html.includes('data-imform')], [['ctadd'], false]);
  const many = await formOf(); await many.change('ctfrom', 'percent', {k: 'percent'}, {checked: true}); for(let i = 0; i < 20; i++) await many.press('data-im="ctexmore"'); same('twenty_exceptions_at_most', [many.find('[data-im="ctexcodes"]').length, many.html.includes('data-im="ctexmore"')], [20, false]);
  const yearless = await formOf({'/api/insurers/contracts': good(Object.assign(copy(ALL), {medicare_years: []}))}); await yearless.change('ctfrom', 'percent', {k: 'percent'}, {checked: true}); has('no_medicare_fees', yearless.said, "No year of Medicare's fees is on file.");

  // ---------------------------------------------------------------- refused, slow, down, left, locked
  const hold = () => { const h = {}; h.answer = new Promise(done => { h.go = a => done(a); }); return h; }, settle = () => new Promise(done => setTimeout(done, 5));
  const r = await formOf({'/api/insurers/contracts/read': no(400)}); await r.change('ctof', `${MAPLE.insurer_id}|commercial`); r.type('ctname', 'My name for it'); await r.file(); await r.submit('ctadd');
  has('refused_the_sites_sentence', r.html, `role="alert">${LONG.detail.replace(/'/g, '&#39;')}</p>`); has('refused_what_was_typed_stays', r.html, 'value="My name for it"', 'aetna-fees-2026.xlsx', `<option value="${MAPLE.insurer_id}|commercial" selected>`); same('refused_try_again', filled(r.html), ['Read it']); hasNot('refused_not_busy', r.html, 'aria-busy');
  await r.file('another.csv'); hasNot('another_file_drops_the_refusal', r.html, 'role="alert"'); await r.submit('ctadd'); has('refused_once_more', r.html, 'role="alert"'); await r.change('ctfrom', 'text', {k: 'text'}); hasNot('another_way_drops_it_too', r.html, 'role="alert"');
  const rs = await formOf({'/api/insurers/contracts/save': no(409)}); await rs.change('ctof', `${MAPLE.insurer_id}|commercial`); await rs.file(); await rs.submit('ctadd'); rs.type('ctstarts', '2026-01-01'); await rs.submit('ctadd');
  has('not_saved_the_sites_sentence', rs.html, 'role="alert">', 'How it was read', 'value="2026-01-01"'); same('not_saved_can_be_tried_again', filled(rs.html), ['Save as a draft']);
  const h5 = hold(), twice = await formOf({'/api/insurers/contracts/read': () => twice.sent('read').length === 1 ? no(400) : h5.answer}); await twice.file(); await twice.submit('ctadd'); const second = twice.submit('ctadd', false); await settle(); hasNot('asked_again_the_old_sentence_is_gone', twice.html, 'role="alert"');
  // the page left while the file is read: what is on the screen now is not drawn again; a finger that is down is not drawn under either
  await twice.press('data-im="back"'); const draws = twice.counted(); h5.go(good(READ.file)); await second; same('left_while_it_was_read', [draws(), /^Insurers What each plan pays you/.test(twice.said)], [0, true]);
  const h6 = hold(), finger = await formOf({'/api/insurers/contracts/read': () => h6.answer}); await finger.file(); const third = finger.submit('ctadd', false); await settle(); finger.fire('pointerdown'); h6.go(good(READ.file)); await settle(); hasNot('not_drawn_under_a_finger', finger.html, 'How it was read'); finger.fire('pointerup'); await third; has('but_once_it_is_up', finger.html, 'How it was read');
  const down = await formOf({'/api/insurers/contracts/read': 'down'}); await down.file(); await down.submit('ctadd'); has('down', down.said, 'The site did not answer just now, or the file has changed since you chose it. Nothing was saved. Choose the file again, or try again in a moment.');
  const h1 = hold(), slow = await formOf({'/api/insurers/contracts/read': () => h1.answer}); await slow.file(); const first = slow.submit('ctadd', false); await settle();
  has('slow_says_so', slow.html, /<button class="primary" data-im="ctgo" aria-busy="true">Reading it<\/button>/); hasNot('its_boxes_stay_open', slow.html, 'disabled'); slow.submit('ctadd', false); await settle(); same('slow_is_not_asked_twice', slow.sent('read').length, 1);
  slow.type('ctname', 'typed meanwhile'); h1.go(good(READ.file)); await first; has('slow_then_drawn', slow.html, 'How it was read', 'value="typed meanwhile"');
  // two choices in a row: the answer to the first, come late, is never drawn
  const waits = [], race = await formOf({'/api/insurers/contracts/read': () => { if(race.sent('read').length === 1) return good(READ.file); const h = hold(); waits.push(h); return h.answer; }}); await race.file(); await race.submit('ctadd');
  const a = race.change('ctcolumn', 'none', {n: '1'}), b = race.change('ctcolumn', 'none', {n: '4'}); await settle(); waits[1].go(good(Object.assign(copy(READ.file), {fees_n: 312}))); await b; waits[0].go(good(Object.assign(copy(READ.file), {fees_n: 999}))); await a;
  has('the_newer_choice_counts', race.said, '312 fees on'); hasNot('the_older_answer_is_dropped', race.said, '999 fees');
  same('both_choices_are_sent', race.last.sent.about.columns, {code: 0, office: 3});
  // read again and refused: what is on the page is not what was read, so it is read once more before it can be saved
  const again = await formOf({'/api/insurers/contracts/read': () => again.sent('read').length === 2 ? no(502) : good(READ.file)}); await again.change('ctof', `${MAPLE.insurer_id}|commercial`); again.type('ctstarts', '2026-01-01'); await again.file(); await again.submit('ctadd'); await again.change('ctcolumn', 'every', {n: '3'});
  same('not_read_again_not_saved', [filled(again.html), again.html.includes('How it was read'), again.html.includes(LONG.detail.replace(/'/g, '&#39;'))], [['Read it'], false, true]); await again.submit('ctadd'); same('read_with_what_was_chosen', [again.sent('save').length, again.last.sent.about.columns], [0, {code: 0, modifier: 1, every: 3, facility: 4}]);
  // a choice that was refused stays on the page to be changed, without the fees of the one before it: a column first, then a sheet, whose columns are others
  let turn = 0; const choice = await formOf({'/api/insurers/contracts/read': () => [good(READ.file), no(400), good(READ.file), no(400), good(READ.file)][turn++]}); await choice.file(); await choice.submit('ctadd'); await choice.change('ctcolumn', 'none', {n: '0'});
  same('a_refused_choice_can_be_changed', [filled(choice.html), picked(choice.html)['0'], choice.said.includes('What to read Sheet'), choice.said.includes('620 fees'), choice.said.includes('The first 3')], [['Read it'], 'none', true, false, false]);
  await choice.change('ctcolumn', 'code', {n: '0'}); same('and_is_read_again', [filled(choice.html), choice.said.includes('How it was read 620 fees'), choice.last.sent.about.columns.code], [['Save as a draft'], true, 0]);
  await choice.change('ctsheet', 'Cover'); same('a_refused_sheet_too', [/<option value="Cover" selected>/.test(choice.html), choice.html.includes('ctcolumn'), choice.said.includes('How it was read')], [true, false, false]);
  await choice.change('ctsheet', 'Fees'); has('and_another_can_be_picked', choice.said, 'How it was read 620 fees');
  let nth = 0; const onlyText = await formOf({'/api/insurers/contracts/read': () => [good(Object.assign(copy(READ.text), {columns: []})), no(400)][nth++]}); await onlyText.change('ctfrom', 'text', {k: 'text'}); onlyText.type('cttext', '99213, 112'); await onlyText.submit('ctadd'); await onlyText.change('ctof', `${CEDAR.insurer_id}|commercial`); hasNot('nothing_to_choose_nothing_shown', onlyText.html, 'ct-read');
  // while it is saved nothing is changed under it; left with Cancel meanwhile, it is on the list, and a form begun since stays
  const h4 = hold(), shut = await formOf({'/api/insurers/contracts/save': () => h4.answer}); await shut.change('ctof', `${MAPLE.insurer_id}|commercial`); shut.type('ctstarts', '2026-01-01'); await shut.file(); await shut.submit('ctadd'); const kept4 = shut.submit('ctadd', false); await settle();
  same('shut_while_it_is_saved', [(shut.html.match(/<fieldset class="ct-part" disabled>/g) || []).length, shut.landed.slice(-1)[0]], [5, 'ctgo']); shut.submit('ctadd', false); await settle(); same('saved_once', shut.sent('save').length, 1);
  await shut.press('data-im="ctcancel"'); await shut.press('data-im="ctadd"'); shut.type('ctname', 'Another one'); const lists = shut.asked.filter(y => y.address === '/api/insurers/contracts').length; h4.go(good(SAVED)); await kept4;
  same('left_while_it_was_saved', [shut.asked.filter(y => y.address === '/api/insurers/contracts').length, shut.html.includes('value="Another one"')], [lists + 1, true]);
  const h2 = hold(), left = await formOf({'/api/insurers/contracts/save': () => h2.answer, '/api/insurers/contracts/read': good(READ.file)}); await left.change('ctof', `${MAPLE.insurer_id}|commercial`); await left.file(); await left.submit('ctadd'); left.type('ctstarts', '2026-01-01');
  const saving = left.submit('ctadd', false); await settle(); has('saving_says_so', left.html, 'aria-busy="true">Saving it</button>'); await left.press('data-im="back"'); h2.go(good(SAVED)); await saving; ok('gone_on_is_left_where_it_is', /^Insurers What each plan pays you/.test(left.said), left.said.slice(0, 200));
  const LOCKED = {providers: {locked: true}}, h3 = hold(), l = site({'/api/insurers/contracts/read': () => h3.answer}, LOCKED); Object.assign(l.ctx.state, {ownerKey: 'invented owner words', pv: {}}); await l.open(); await l.ctx.imGo({view: 'contracts'}); await l.press('data-im="ctadd"'); await l.file(); const late = l.submit('ctadd', false); await settle();
  let idle30 = 0; l.ctx.setTimeout = (fn, ms) => ms === 30 * 60 * 1000 ? ++idle30 : setTimeout(fn, ms); l.ctx.clearTimeout = () => {};
  const counts = []; for(const k of ['ctname', 'ctnote', 'ctstarts', 'ctends', 'ctpa']){ const n = idle30; l.type(k, '1'); if(idle30 === n) counts.push(k); } same('typing_counts_as_use', [counts, idle30], [[], 5]);
  await l.change('ctfrom', 'percent', {k: 'percent'}); await l.press('data-im="ctexmore"'); for(const [k, more] of [['ctexcodes', {n: '0'}], ['ctexpct', {n: '0'}]]){ const n = idle30; l.type(k, '1', more); if(idle30 === n) counts.push(k); }
  l.ctx.state.im.now = {view: 'contract', data: copy(ONE.list), ask: {what: 'end', ctday: ''}}; l.run('imDraw()'); const n30 = idle30; l.type('ctday', '2026-12-31'); if(idle30 === n30) counts.push('ctday'); same('in_every_box', counts, []); l.ctx.setTimeout = setTimeout;
  l.run('pvForget()'); const before = l.html; h3.go(good(READ.file)); await late; ok('locked_meanwhile_nothing_is_drawn', !l.ctx.state.im && l.html === before, l.said.slice(0, 200));

  // ---------------------------------------------------------------- one contract: a draft
  const d = await oneOf('draft');
  has('a_drafts_head', d.said, 'Aetna MAPLE PPO, 2026 Draft: no page compares with it yet. How it fits what was paid Of 41 payments for services from Feb 3, 2026 to Nov 28, 2026, 40 were as agreed. 1 was under it, $15 short in all. 1 more payment was for a procedure done beside another one that day, and came to about half its usual price, as insurers pay a second procedure. It is not counted here. It has no fee for 1 code that was paid in those days ($60 allowed), so this contract says nothing of it.');
  hasNot('it_fits', d.said, 'Most of them were another amount', 'over it, by'); same('a_drafts_filled_button', filled(d.html), ['Use this contract']); has('a_draft_can_be_removed', d.html, /class="danger-quiet" data-im="ctask" data-k="remove">Remove</);
  has('what_it_is', d.said, 'For Aetna commercial PPO (MAPLE PPO) Prices 312 fees PAs and NPs 85% of the fee Dates From Jan 1, 2026, with no last day Added Dec 2, 2026 by owner, from maple.csv'); hasNot('not_used_yet', d.said, 'In use since');
  await d.press('data-k="use"'); same('use_it_is_asked_once_more', [d.sent('confirm').length, d.landed.slice(-1)[0]], [0, 'ctno']); has('what_using_it_does', d.said, 'Use it? The pages compare with it from then on, and call each payment under it short. Yes, use it Not yet'); hasNot('it_fits_so_no_doubt', d.said, 'all the same');
  await d.press('data-im="ctno"'); same('not_yet', [d.sent('confirm').length, d.landed.slice(-1)[0], filled(d.html)], [0, 'ctask use', ['Use this contract']]);
  await d.press('data-k="use"'); const asks = d.asked.length; await d.press('data-im="ctyes"'); same('then_it_is_used', [d.sent('confirm').map(x => x.sent), d.asked.length - asks, d.last.address, d.html.includes('ct-sure')], [[{contract: IDS.draft, state: 'draft', ends: null}], 2, at('draft'), false]);
  same('then_the_title_has_the_focus', d.landed.slice(-1), ['.page-title']); has('a_draft_is_checked_alone', d.said, 'It is checked here as if it were your only contract. Nothing compares with it until you use it.');
  const uncheckedDraft = await oneOf('draft', {[at('draft')]: good(Object.assign(copy(ONE.draft), {contract: Object.assign(copy(HELD.draft), {check: null}), rows: [], without: [], without_n: 0}))}); has('a_draft_with_nothing_to_check', uncheckedDraft.said, 'How it fits what was paid No payment can be checked against it yet', 'Use this contract'); hasNot('and_no_more_of_it', uncheckedDraft.said, 'as if it were your only contract');
  // while it is sent: the button says so, a second press sends nothing, and a reader who has gone on is left where they are
  const h7 = hold(), x7 = await opened('contracts', {'/api/insurers/contracts/remove': () => h7.answer}); await x7.press('data-im="contract"', IDS.list); await x7.press('data-k="remove"'); const gone7 = x7.v.onclick({target: Object.assign({closest(k){ return k === '[data-im]' ? this : null; }}, {tagName: 'BUTTON', disabled: false, dataset: {im: 'ctyes'}})}); await settle();
  has('it_says_that_it_is_sent', x7.html, /data-im="ctyes" aria-busy="true">Yes, remove it<\/button>/); const again7 = x7.press('data-im="ctyes"'); await settle(); same('pressed_twice_sent_once', x7.sent('remove').length, 1); await x7.press('data-im="ctwho"', 'data-code="99213"'); const drew7 = x7.counted(), asked7 = x7.asked.length; h7.go(good(SAVED)); await gone7; await again7; await settle(); same('gone_on_while_it_was_removed', [drew7(), x7.asked.length, /99213 at/.test(x7.said)], [0, asked7, true]);
  const q = await oneOf('doubt'); has('it_fits_badly', q.said, 'Of 30 payments for services from Jan 6, 2026 to Nov 25, 2026, 4 were as agreed. 20 were under it, $410 short in all. 6 were over it, by $52 in all.', "Most of them were another amount. The fees may be another plan's, or its dates may be wrong. Look at both before you use it.");
  await q.press('data-k="use"'); has('used_all_the_same', q.said, 'Most of those payments were another amount. Use it all the same?');
  const used = await oneOf('doubt', {[at('doubt')]: good(Object.assign(copy(ONE.doubt), {contract: Object.assign(copy(HELD.doubt), {contract_state: 'now'})}))}); has('in_use_and_it_fits_badly', used.said, 'or its dates may be wrong. Look at both before you ask the insurer. It ends on...'); hasNot('in_use_it_is_no_draft', used.said, 'only contract');
  const half = await oneOf('doubt', {[at('doubt')]: good(Object.assign(copy(ONE.doubt), {contract: Object.assign(copy(HELD.doubt), {check: check('2026-01-06', '2026-11-25', 5, 5, 500, 0, 0, 1)})}))}); hasNot('half_as_agreed_is_no_doubt', half.said, 'another amount'); has('cents_under_ten_dollars', half.said, '5 were under it, $5.00 short in all.');
  const nil = await oneOf('doubt', {[at('doubt')]: good(Object.assign(copy(ONE.doubt), {contract: Object.assign(copy(HELD.doubt), {check: check('2026-01-06', '2026-11-25', 0, 0, 0, 3, 900, 1)})}))}); has('none_as_agreed', nil.said, 'Of 3 payments for services from Jan 6, 2026 to Nov 25, 2026, none was as agreed. None was under it. 3 were over it, by $9.00 in all.');
  const rd = await oneOf('draft', {'/api/insurers/contracts/confirm': no(400)}); await rd.press('data-k="use"'); await rd.press('data-im="ctyes"'); has('a_refusal_is_said_where_it_was_pressed', rd.html.slice(rd.html.indexOf('ct-sure')), 'role="alert">', 'data-im="ctyes"'); hasNot('and_nothing_changed', rd.said, 'In use since');
  await rd.press('data-im="ctno"'); await rd.press('data-k="use"'); hasNot('asked_again_without_it', rd.html, 'role="alert"');

  // another person changed it since the page showed it: what the page showed is sent, and the answer says what happened. The question is gone, and the contract is
  // asked for again and drawn as it is now, with the sentence until the next press
  const SINCE = 'It was put in use since you opened it. Look at it again.', usedBy = Object.assign(copy(ONE.draft), {contract: Object.assign(copy(HELD.draft), {contract_state: 'now', used_by: 'somebody', used_at: '2026-12-11T15:00:00+00:00'})});
  const since = (k, now_, where, detail) => { let told = false; return {[at(k)]: () => good(told ? now_ : ONE[k]), ['/api/insurers/contracts/' + where]: () => { told = true; return {status: 409, body: {detail}}; }}; };
  for(const k of ['use', 'remove']){
    const where = {use: 'confirm', remove: 'remove'}[k], s2 = await oneOf('draft', since('draft', usedBy, where, SINCE)); await s2.press(`data-k="${k}"`); await s2.press('data-im="ctyes"');
    has(`changed_since_${k}`, s2.said, 'Aetna MAPLE PPO, 2026 In use. What it found', SINCE + ' It ends on... Remove', 'In use since Dec 11, 2026 by somebody'); hasNot(`changed_since_${k}_no_question`, s2.html, 'ct-sure', 'data-im="ctyes"'); has(`changed_since_${k}_is_heard`, s2.html, `<p class="im-bad" role="alert">${SINCE}</p>`);
    same(`changed_since_${k}_asked_again`, [s2.last.address, s2.sent(where).length, s2.landed.slice(-1)[0]], [at('draft'), 1, '.page-title']); await s2.press('data-k="remove"'); await s2.press('data-im="ctno"'); hasNot(`changed_since_${k}_until_the_next_press`, s2.said, SINCE);
    same(`changed_since_${k}_then_as_it_is_now`, [s2.run('state.im.now.data.contract.contract_state')], ['now']);
  }
  const DAY2 = 'Its last day was changed since you opened it. Look at it again.', ended2 = Object.assign(copy(ONE.list), {contract: Object.assign(copy(HELD.list), {ends: '2026-11-30', contract_state: 'past'})}), e2 = await oneOf('list', since('list', ended2, 'end', DAY2));
  await e2.press('data-k="end"'); e2.type('ctday', '2026-12-31'); await e2.submit('ctend'); has('another_last_day_since', e2.said, 'Ended Nov 30, 2026. What it found', DAY2 + ' Change its last day Remove'); hasNot('another_last_day_no_box', e2.html, 'data-im="ctday"');

  // no answer came. Only of a file or a text that was read can the page say that nothing was saved: the rest may have been, and its answer lost
  const MAYBE = 'It may have been saved. Look at your contracts before you press again.', BEHIND = {status: 502, body: {}};
  for(const [k, path_, by] of [['use', 'confirm', 'ctyes'], ['remove', 'remove', 'ctyes'], ['end', 'end', null]]) for(const [how, answer, sentence] of [['down', 'down', 'The site did not answer just now.'], ['502', BEHIND, 'The server did not answer as expected (502).']]){
    const s3 = await oneOf(k === 'use' ? 'draft' : 'list', {['/api/insurers/contracts/' + path_]: answer}); await s3.press(`data-k="${k}"`); if(by) await s3.press(`data-im="${by}"`); else { s3.type('ctday', '2026-12-31'); await s3.submit('ctend'); }
    has(`${how}_${k}_may_have_been_done`, s3.said, `${sentence} ${MAYBE}`); hasNot(`${how}_${k}_nobody_knows_that`, s3.said, 'Nothing was saved'); has(`${how}_${k}_what_was_asked_stays`, s3.html, 'ct-sure');
    const n3 = s3.asked.length; await s3.press('data-im="ctno"'); same(`${how}_${k}_left_the_contract_is_asked_again`, [s3.asked.length - n3, norm(s3.last.address), s3.html.includes('ct-sure')], [1, norm(at(k === 'use' ? 'draft' : 'list')), false]);
  }
  const m3 = await oneOf('draft'); await m3.press('data-k="use"'); const asked3 = m3.asked.length; await m3.press('data-im="ctno"'); same('not_yet_asks_nothing', m3.asked.length, asked3);
  // a save: the form stays, and Cancel leads to the list as it is now, also where the form was opened from a plan's page
  const lostSave = async (from, answer) => { const y = await opened('contracts', {'/api/insurers/contracts/save': answer || 'down'}); await (from ? y.ctx.imGo({view: 'contracts', add: y.run(`ctNew({ctof: '${MAPLE.insurer_id}|commercial'})`), direct: true}) : y.press('data-im="ctadd"')); return y; };
  const saveOf = async (y, way) => { await y.change('ctof', `${MAPLE.insurer_id}|commercial`); y.type('ctstarts', '2026-01-01'); if(way === 'percent'){ await y.change('ctfrom', 'percent', {k: 'percent'}); y.type('ctpct', '110'); } else { if(way !== 'text') await y.file(); if(way !== 'file'){ if(way === 'both') await y.file(); await y.change('ctfrom', 'text', {k: 'text'}); y.type('cttext', '99213 72.00'); } await y.submit('ctadd'); } await y.submit('ctadd'); };
  const l1 = await lostSave(); await saveOf(l1, 'file'); has('a_lost_save_of_a_file', l1.said, `The site did not answer just now, or the file has changed since you chose it. ${MAYBE} If it is not there, choose the file again.`); hasNot('a_lost_save_says_no_more', l1.said, 'Nothing was saved.', 'Try again in a moment');
  same('a_lost_save_can_be_sent_again', [filled(l1.html), l1.html.includes('value="2026-01-01"'), l1.html.includes('How it was read')], [['Save as a draft'], true, true]);
  await l1.change('ctcolumn', 'none', {n: '1'}); const n1 = l1.asked.length; await l1.press('data-im="ctcancel"'); same('after_a_lost_save_cancel_looks_again', [l1.asked.length - n1, l1.last.address, l1.html.includes('ct-all'), l1.landed.slice(-1)[0]], [1, '/api/insurers/contracts', true, 'ctadd']);
  const l2 = await lostSave(true); await saveOf(l2, 'percent'); has('a_lost_save_of_a_percent', l2.said, `The site did not answer just now. ${MAYBE} Save as a draft`); await l2.press('data-im="ctcancel"'); same('from_a_plans_page_it_shows_the_list_too', [l2.last.address, l2.html.includes('ct-all')], ['/api/insurers/contracts', true]);
  const l3 = await lostSave(false, BEHIND); await saveOf(l3, 'both'); has('a_lost_save_of_a_text', l3.said, `The server did not answer as expected (502). ${MAYBE} Save as a draft`); const l4 = await lostSave(); await saveOf(l4, 'both'); hasNot('a_text_speaks_of_no_file', l4.said, 'the file has changed', 'choose the file');
  const downText = await formOf({'/api/insurers/contracts/read': 'down'}); await downText.file(); await downText.change('ctfrom', 'text', {k: 'text'}); downText.type('cttext', '99213 72.00'); await downText.submit('ctadd'); has('down_while_a_text_was_read', downText.said, 'The site did not answer just now. Nothing was saved. Try again in a moment.');
  // left while it was on its way, and its answer never came: what was closed cannot say so, so the page does, and shows how things stand now
  const h8 = hold(), y8 = await oneOf('list', {'/api/insurers/contracts/remove': () => h8.answer}); await y8.press('data-k="remove"'); const sent8 = y8.press('data-im="ctyes"'); await settle(); await y8.press('data-im="ctno"'); const n8 = y8.asked.length; h8.go('down'); await sent8;
  has('closed_and_then_lost', y8.said, `The site did not answer just now. ${MAYBE} It ends on... Remove`); same('closed_and_then_lost_asked_again', [y8.asked.length - n8, y8.last.address], [1, at('list')]);
  const h9 = hold(), y9 = await formOf({'/api/insurers/contracts/save': () => h9.answer}); await y9.change('ctof', `${MAPLE.insurer_id}|commercial`); y9.type('ctstarts', '2026-01-01'); await y9.change('ctfrom', 'percent', {k: 'percent'}); y9.type('ctpct', '110'); const sent9 = y9.submit('ctadd', false); await settle();
  await y9.press('data-im="ctcancel"'); const n9 = y9.asked.length; h9.go('down'); await sent9; same('a_form_closed_and_then_lost', [y9.asked.length - n9, y9.last.address], [1, '/api/insurers/contracts']);
  const h10 = hold(), y10 = await formOf({'/api/insurers/contracts/save': () => h10.answer}); await y10.change('ctof', `${MAPLE.insurer_id}|commercial`); y10.type('ctstarts', '2026-01-01'); await y10.change('ctfrom', 'percent', {k: 'percent'}); y10.type('ctpct', '110'); const sent10 = y10.submit('ctadd', false); await settle();
  await y10.press('data-im="ctcancel"'); const n10 = y10.asked.length; h10.go(no(400)); await sent10; same('a_form_closed_and_then_refused_saved_nothing', y10.asked.length, n10);
  const n4 = await formOf(); const idle4 = n4.asked.length; await n4.press('data-im="ctcancel"'); same('cancel_asks_nothing_else', n4.asked.length, idle4);

  // in use: what it found, its codes, those it has no fee for, and the other contracts
  const u = await oneOf('list');
  has('in_use_what_it_found', u.said, 'Aetna PPO, 2026 In use. What it found Of 71 payments for services from Jan 5, 2026 to Nov 28, 2026, 64 were as agreed. 5 were under it, $83 short in all. 2 were over it, by $4.10 in all. 3 more payments were for a procedure done beside another one that day, and came to about half its usual price, as insurers pay a second procedure. They are not counted here. It has no fee for 3 codes that were paid in those days ($412 allowed), so this contract says nothing of them. It ends on... Remove');
  has('in_use_what_it_is', u.said, 'For The price list Aetna (3 plans on file now) Prices 312 fees', 'Note From the amendment of last fall', 'from aetna-fees-2026.xlsx In use since Dec 3, 2026 by owner'); same('in_use_no_filled_button', filled(u.html), []);
  has('its_codes', u.said, 'Its 4 codes with a payment', 'Code Service Where Clinician Its fee Usually allowed Payments Under it Short Over it Paid by');
  const codes = rowsOf(u.html.slice(u.html.indexOf('ct-codes'))).slice(1).map(cells);
  has('short_on_a_code_is_red', u.html, '<span class="im-bad">$60</span>'); hasNot('nothing_short_is_not', u.html, '<span class="im-bad">$0</span>'); same('a_code_that_was_short', codes[0], ['17000', 'Destruction, premalignant', 'Office', 'Physician', '$45.00', '$45.00', '14', '3', '$60', '0', 'Aetna commercial PPO (MAPLE PPO) Aetna commercial PPO (CEDAR PPO) and 1 more']);
  same('a_code_paid_over_it', codes[2].slice(4), ['$100.00', '$100.00', '24', '0', '$0', '2, $4.10', 'Aetna commercial PPO (MAPLE PPO) Aetna commercial PPO (CEDAR PPO)']); same('a_part_of_a_code', codes[3].slice(2, 4), ['Office Reading only (26)', 'Any']);
  has('codes_without_a_fee', u.said, 'Codes it has no fee for (3)', '17110 Destruction, benign Office Physician 22 $250', 'Clinician not named 2 $40'); hasNot('all_of_them_are_listed', u.said, 'with the most allowed are listed');
  // of the codes it has no fee for: no other contract has one, another has one for each, or for some of them (of one code for some of its payments)
  has('no_contract_has_a_fee', u.said, 'The same plans paid these in those days. Without a fee this contract says nothing of them. Where the insurer has a fee for them, add the whole schedule as a new contract and remove this one.'); hasNot('no_other_contract_no_column', u.said, 'Another contract has a fee');
  const bareOf = async (held, nowhere_n) => { const y = await oneOf('list', {[at('list')]: good(Object.assign(copy(ONE.list), {without: ONE.list.without.map((r, i) => Object.assign({}, r, {elsewhere_n: held[i]})), nowhere_n}))}), from = y.html.indexOf('data-imfold="without"'); return {said: text(y.html.slice(from < 0 ? y.html.indexOf('Codes it has no fee for') : from)), rows: rowsOf(y.html.slice(y.html.indexOf('Codes it has no fee for'))).slice(0, 4).map(cells)}; };
  const each = await bareOf([22, 6, 2], 0), part = await bareOf([22, 2, 0], 2);
  has('another_has_a_fee_for_each', each.said, 'The same plans paid these in those days. This contract says nothing of them, but another contract in use has a fee for each, and their payments are checked against that.', 'Another contract has a fee'); hasNot('no_advice_where_nothing_is_missing', each.said, 'add the whole schedule', 'remove this one');
  has('another_has_a_fee_for_some', part.said, 'This contract says nothing of them. For one of them another contract in use has a fee, and its payments are checked against that. For the other 2 no contract in use has a fee, or not on all the days. Where the insurer has a fee for those, add the whole schedule as a new contract and remove this one.');
  has('one_of_them_has_none', (await bareOf([22, 6, 0], 1)).said, 'For 2 of them another contract in use has a fee, and their payments are checked against that. For the other one no contract in use has a fee, or not on all the days. Where the insurer has a fee for it, add');
  const days2 = await bareOf([0, 2, 0], 3); has('one_of_them_on_some_days', days2.said, 'Without a fee this contract says nothing of them. Where the insurer has a fee for them,', 'Another contract has a fee');
  same('and_which_those_are', [each, part].map(y => y.rows.slice(1).map(z => z.slice(-1)[0])), [['Yes', 'Yes', 'Yes'], ['Yes', 'For 2 of 6 payments', 'No']]);
  // a contract whose payments another one checks: that is no lack of payments
  const bh = await oneOf('behind'); has('its_payments_are_checked_elsewhere', bh.said, 'Every Aetna plan, 2026 In use. What it found 26 payments it has a fee for are checked against Aetna PPO, 2026, which counts first. No other payment can be checked against it yet. It ends on...'); hasNot('that_is_no_lack_of_payments', bh.said, 'No payment can be checked', 'none is on file'); await bh.press('data-im="contract"', IDS.list); same('the_one_that_counts_opens', bh.last.address, at('list'));
  const behindTwo = [{contract_id: IDS.list, name: 'Aetna PPO, 2026', lines: 1200}, {contract_id: IDS.ahead, name: 'Aetna MAPLE PPO, 2027', lines: 1}], more9 = await oneOf('list', {[at('list')]: good(Object.assign(copy(ONE.list), {contract: Object.assign(copy(HELD.list), {elsewhere: behindTwo})}))});
  has('some_of_its_payments_are_checked_elsewhere', more9.said, 'They are not counted here. 1,201 more payments it has a fee for are checked against Aetna PPO, 2026 and Aetna MAPLE PPO, 2027, which count first. It has no fee for 3 codes');
  has('the_other_contracts', u.said, 'Other contracts for the same plans and days Aetna MAPLE PPO, 2027: where both have a fee for a code, that one counts first. Every Aetna commercial plan, 2026: where both have a fee for a code, this one counts first.');
  await u.press('data-im="ctwho"', 'data-code="99213"'); same('who_was_paid_what', norm(u.last.address), norm(`/api/insurers/who?plan=${MAPLE.plan_id}&code=99213&place=office&clinician=pa_np`.replace('&clinician=pa_np', ''))); has('and_the_way_back_to_it', u.said, '‹ Aetna PPO, 2026'); await u.press('data-im="back"');
  await u.press('data-im="contract"', IDS.ahead); has('another_of_them_opens', u.said, 'Aetna MAPLE PPO, 2027 Starts Jan 1, 2027. What it found No payment can be checked against it yet: none is on file at full price for a service inside its dates and a code it has a fee for.');
  const e = await oneOf('list'); await e.press('data-k="end"'); has('no_day_before_its_first', e.html, /id="ctday"[^>]* min="2026-01-01"/); same('its_last_day_has_the_focus', [e.landed.slice(-1)[0], e.sent('end').length], ['ctday', 0]); has('what_its_last_day_does', e.said, 'It has no last day. Payments for services after the day you type are no longer checked against it.');
  await e.submit('ctend'); same('no_day_no_question', [e.sent('end').length, /role="alert">Type its last day\.</.test(e.html)], [0, true]);
  e.type('ctday', '2026-12-31'); await e.submit('ctend'); same('its_last_day_is_sent', [e.sent('end').map(x => x.sent), e.last.address], [[{contract: IDS.list, state: 'now', ends: null, day: '2026-12-31'}], at('list')]);
  const er = await oneOf('list', {'/api/insurers/contracts/end': no(400)}); await er.press('data-k="end"'); er.type('ctday', '2024-12-31'); await er.submit('ctend'); has('a_day_refused_stays', er.html, 'value="2024-12-31"', 'role="alert">'); await er.press('data-im="ctno"'); same('and_can_be_left', [er.landed.slice(-1)[0], er.html.includes('ctday')], ['ctask end', false]);
  const has_end = await oneOf('percent'); await has_end.press('data-k="end"'); has('a_last_day_can_be_changed', has_end.html, 'Its last day is May 31, 2027.', 'value="2027-05-31"'); has('the_full_fee_for_pas', has_end.said, 'PAs and NPs the full fee Dates Jun 1, 2025 to May 31, 2027'); has('all_as_agreed', has_end.said, 'All 22 payments for services from Jun 4, 2025 to Nov 20, 2026 were as agreed.'); hasNot('nothing_without_a_fee', has_end.said, 'It has no fee for', 'Codes it has no fee for', 'Other contracts');
  const x = await opened('contracts'); await x.press('data-im="contract"', IDS.list); await x.press('data-k="remove"'); same('remove_is_asked_once_more', [x.sent('remove').length, x.landed.slice(-1)[0]], [0, 'ctno']); has('what_removing_does', x.said, 'Remove Aetna PPO, 2026? No page compares with it after that. To have it back you would add it again. Yes, remove it Keep it');
  await x.press('data-im="ctyes"'); same('then_it_is_removed', [x.sent('remove').map(y => y.sent), x.last.address], [[{contract: IDS.list, state: 'now', ends: null}], '/api/insurers/contracts']); has('and_the_list_is_back', x.said, '‹ All insurers Your contracts Add the prices');
  const xd = await oneOf('draft'); await xd.press('data-k="remove"'); has('a_draft_removed', xd.said, 'It is only a draft, so no page changes.');
  has('ended_and_one_payment', (await oneOf('past')).said, 'Ended Dec 31, 2025. What it found The one payment for services on Dec 19, 2025 was as agreed.', 'Change its last day'); has('no_plan_fits_it', (await oneOf('gone')).said, 'For Humana commercial PPO. No plan on file fits it any more, so it is compared with nothing');
  const long = await oneOf('list', {[at('list')]: good(Object.assign(copy(ONE.list), {rows: Array.from({length: 60}, (_, i) => Object.assign({}, ONE.list.rows[1], {code: String(11000 + i)})), without_n: 70}))}); same('the_first_forty', [rowsOf(long.html.slice(long.html.indexOf('ct-codes'))).length > 60, /Show all 60/.test(long.said), (long.html.match(/data-im="ctwho"/g) || []).length], [false, true, 40]);
  has('more_without_a_fee_than_listed', long.said, 'Codes it has no fee for (70)', 'The 3 with the most allowed are listed, of 70.'); await long.press('data-im="all"'); same('all_when_asked', (long.html.match(/data-im="ctwho"/g) || []).length, 60);
  has('the_way_back_to_the_first', long.html, '>Show the first 40</button>'); await long.press('data-im="all"'); same('and_the_first_forty_again', [(long.html.match(/data-im="ctwho"/g) || []).length, /Show all 60/.test(long.said)], [40, true]);
  const rowsN = async n => { const y = await oneOf('list', {[at('list')]: good(Object.assign(copy(ONE.list), {rows: Array.from({length: n}, (_, i) => Object.assign({}, ONE.list.rows[1], {code: String(11000 + i)}))}))}); return [(y.html.match(/data-im="ctwho"/g) || []).length, y.html.includes('data-im="all"')]; }; same('a_few_more_are_shown_whole', [await rowsN(45), await rowsN(46)], [[45, false], [40, true]]);

  // ---------------------------------------------------------------- on a plan's page
  const on = await opened('plan', {}, {plan: MAPLE.plan_id, sort: {k: 'gain', dir: -1}});
  has('the_plans_contract', on.said, 'Your contracts Aetna PPO, 2026. In use. For the price list Aetna. 312 fees. From Jan 1, 2026. Of 46 payments for services from Jan 5, 2026 to Nov 28, 2026, 41 were as agreed. 3 were under it, $45 short in all. 2 were over it, by $4.10 in all. It has no fee for 1 code that was paid in those days ($250 allowed), so this contract says nothing of it.', 'Aetna MAPLE PPO, 2027. Starts Jan 1, 2027. 312 fees. From Jan 1, 2027. No payment is checked against it until then.');
  hasNot('with_one_the_other_sentence_is_away', on.said, 'These are the prices this plan paid', 'cannot say whether it paid what it agreed to'); await on.press('data-im="contract"', IDS.list); same('its_link', on.last.address, at('list'));
  const bareplan = (more, from) => { const y = copy(cases.plan.body); Object.assign(y.plan, more); return opened('plan', {[planAt(MAPLE)]: good(from ? Object.assign(y, from) : y)}, {plan: MAPLE.plan_id, sort: {k: 'gain', dir: -1}}); };
  const nope = await bareplan(); has('none_on_a_plans_page', nope.said, 'These are the prices this plan paid. No contract of yours is on file for it, so this page cannot say whether it paid what it agreed to. Add its contract'); hasNot('before_the_engine_no_column', nope.said, 'Your contract Price now'); same('its_own_filled_button_only', filled(nope.html), ['Meeting sheet']);
  await nope.press('data-im="ctfor"'); same('the_form_opens', nope.last.address, '/api/insurers/contracts'); has('with_this_plan', nope.html, `<option value="${MAPLE.insurer_id}|commercial" selected>`, `<option value="plan|${MAPLE.plan_id}" selected>`); has('its_name_is_ready', nope.html, 'placeholder="Aetna commercial PPO (MAPLE PPO)"');
  await nope.press('data-im="ctcancel"'); has('cancel_leads_back_to_the_plan', nope.said, 'Aetna commercial PPO (MAPLE PPO) Paid under the name'); const empty = await bareplan({}, {contracts: []}); has('an_empty_list_is_none', empty.said, 'No contract of yours is on file for it');
  const fold = await bareplan({plan_id: SMALL.plan_id, insurer_id: SMALL.insurer_id, fold: 'list', folded: 2, list_id: CIGNA.list_id}); await fold.press('data-im="ctfor"'); has('small_plans_by_their_price_list', fold.html, `<option value="list|${CIGNA.list_id}" selected>`);
  const lob = await bareplan({plan_id: SMALL.plan_id, insurer_id: SMALL.insurer_id, fold: 'lob', folded: 2, list_id: null}); await lob.press('data-im="ctfor"'); has('small_plans_of_several_lists', lob.html, '<option value="all" selected>Every Cigna commercial plan</option>');
  const behindOn = await bareplan({}, {contracts: [onPlan('list'), onPlan('behind')]}); has('on_a_plans_page_too', behindOn.said, 'Every Aetna plan, 2026. In use. For every Aetna commercial plan. 1 fee. From Jan 1, 2026. 26 payments it has a fee for here are checked against Aetna PPO, 2026, which counts first. No other payment here can be checked against it yet.'); hasNot('nobody_says_there_is_none', behindOn.said, 'No payment of this plan can be checked');
  const oneBehind = await bareplan({}, {contracts: [onPlan('list', undefined, [{contract_id: IDS.ahead, name: 'Aetna MAPLE PPO, 2027', lines: 1}]), onPlan('behind', null, [{contract_id: IDS.list, name: 'Aetna PPO, 2026', lines: 1}])]}); has('one_payment_is_one', oneBehind.said, '1 more payment it has a fee for here is checked against Aetna MAPLE PPO, 2027, which counts first.', '1 payment it has a fee for here is checked against Aetna PPO, 2026, which counts first. No other payment here can be checked against it yet.');
  const mixed = await bareplan({insurer_id: null, lob: null, fold: 'all', folded: 3, list_id: null}); has('several_insurers_together', mixed.said, 'No contract of yours is on file for it'); hasNot('no_one_contract_for_them', mixed.html, 'data-im="ctfor"');
  const gov = await bareplan({negotiable: 'no'}); has('the_governments_prices', gov.said, 'These are the prices this plan paid. The government sets them, so there is no contract of yours to check them against.'); hasNot('no_contract_to_add', gov.html, 'data-im="ctfor"');
  const govern = await opened('plan', {[planAt(MAPLE)]: good(planPage(y => { y.plan.negotiable = 'no'; }))}, {plan: MAPLE.plan_id, sort: {k: 'gain', dir: -1}}); has('one_on_file_is_shown_all_the_same', govern.said, 'Your contracts Aetna PPO, 2026. In use.'); hasNot('and_not_that_there_is_none', govern.said, 'The government sets them');
  const followed = await bareplan({}, {contracts: [onPlan('list'), onPlan('past')]}); has('one_ended_one_in_use', followed.said, 'Your contracts Aetna PPO, 2026. In use.', 'Aetna PPO, 2025. Ended Dec 31, 2025.'); hasNot('the_one_in_use_goes_on', followed.said, 'It has ended, so later payments');
  // from a plan's page a contract is saved; back on the list another is begun and left: that stays on the list
  const fromPlan = await bareplan(); await fromPlan.press('data-im="ctfor"'); await fromPlan.change('ctfrom', 'percent', {k: 'percent'}); fromPlan.type('ctpct', '100'); fromPlan.type('ctstarts', '2026-01-01'); await fromPlan.submit('ctadd'); await fromPlan.press('data-im="back"'); await fromPlan.press('data-im="ctadd"'); await fromPlan.press('data-im="ctcancel"'); has('another_begun_and_left', fromPlan.said, 'Your contracts Add the prices');
  const over = await bareplan({}, {contracts: [onPlan('past')]}); const both = await bareplan({}, {contracts: [onPlan('past'), Object.assign(onPlan('past'), {name: 'Aetna PPO, 2024'})]}); has('two_have_ended', both.said, 'They have ended, so later payments are checked against nothing.'); has('it_has_ended', over.said, 'Your contract Aetna PPO, 2025. Ended Dec 31, 2025.', 'It has ended, so later payments are checked against nothing. Add the contract that followed it'); const uncheck = await bareplan({}, {contracts: [onPlan('gone', null)]}); has('nothing_to_check', uncheck.said, 'No payment of this plan can be checked against it: none is on file at full price for a service inside its dates and a code it has a fee for.');

  // ---------------------------------------------------------------- "your contract" as what the prices are compared with
  const col = (s_, code, clinician) => { const heads = [...s_.html.slice(s_.html.indexOf('im-codes')).matchAll(/<th scope="col"[\s\S]*?<\/th>/g)].map(m => text(m[0])), row = rowsOf(s_.html).find(y => y.includes(`data-code="${code}"`) && (!clinician || text(y).includes(clinician))); return Object.fromEntries((row.match(/<td[\s>][\s\S]*?<\/td>/g) || []).map((c, i) => [heads[i], text(c)])); };
  await on.press('data-im="back"');
  same('the_fee_on_the_plans_codes', [col(on, '99214')['Your contract'], col(on, '17000')['Your contract'], col(on, '11305')['Your contract'], col(on, '99213')['Your contract']], ['$100.00 none of 24 short', '$45.00 3 of 14 short, $45', '$90.00', '–']);
  has('what_is_short_is_red_and_only_that', on.html, '<span class="sub"><span class="im-bad">3 of 14 short, $45</span></span>', '<span class="sub">none of 24 short</span>');
  const cardIn = (s_, code, clinician) => text((rowsOf(s_.html).find(y => y.includes(`data-code="${code}"`) && (!clinician || text(y).includes(clinician))).match(/<div class="im-card">[\s\S]*<\/div><\/div>/) || [''])[0]);
  hasNot('no_word_of_one_on_the_card_of_another', cardIn(on, '99213'), 'Your contract'); has('a_year_stays_beside_it', cardIn(on, '17000'), 'Your contract: $45.00, 3 of 14 short, $45', "+$300 a year at Medicare's fee");
  // a contract that ended: its last fee, with the day; one that followed it: today's fee, and beside the payments the one they were held to
  const stopped = planPage(y => { const of = (code, more) => Object.assign(y.rows.find(z => z.code === code), more); of('17000', {contract_until: '2026-11-30'}); of('11305', {contract_until: '2026-11-30'}); of('88305', {contract_cents: 5700, contract_held_cents: 5200}); of('99214', {contract_until: '2026-11-30', contract_held_cents: 9500}); }), ended = await opened('plan', {[planAt(MAPLE)]: good(stopped)}, {plan: MAPLE.plan_id, sort: {k: 'gain', dir: -1}});
  same('the_fee_today_or_the_last_one', ['17000', '11305', '88305', '99214', '99213'].map(z => col(ended, z)['Your contract']), ['$45.00 until Nov 30, 2026 3 of 14 short, $45', '$90.00 until Nov 30, 2026', '$57.00 none of 8 short the fee then was $52.00', '$100.00 until Nov 30, 2026 none of 24 short the fee then was $95.00', '–']);
  const card9 = (z, words) => has(`on_a_card_${z}`, ended.html, `<div>Your contract: ${words}</div>`); card9('17000', '$45.00 until Nov 30, 2026, 3 of 14 short, $45'); card9('11305', '$90.00 until Nov 30, 2026'); card9('88305', '$57.00, none of 8 short (the fee then was $52.00)');
  has('on_a_phones_card', on.html, '<div>Your contract: $45.00, 3 of 14 short, $45</div>', '<div>Your contract: $90.00</div>', '<div>Your contract: $100.00, none of 24 short</div>'); has('the_figure_above_is_one_year', on.said, 'These add up every year on file. The figure above is one year.');
  const own = site({'/api/insurers?against=contract': good(listPage(y => { y.together.at_charge_n = 3; }))}); await own.open(); await own.change('against', 'contract'); hasNot('an_average_charge_is_not_what_it_goes_by', own.said, 'That holds 3 prices here');
  const atMost = await opened('plan', {[planAt(MAPLE) + '&against=contract']: good(planPage(y => { y.plan.above_cents = 0; }, true))}, {plan: MAPLE.plan_id, sort: {k: 'gain', dir: -1}}); atMost.ctx.state.im.cmp.kind = 'contract'; await atMost.run('imAsk()'); has('compared_with_it', atMost.said, 'Short of your contract $45'); hasNot('nothing_over_it_nothing_said', atMost.said, 'over it on other payments');
  const c = site(); await c.open(); has('it_can_be_chosen', c.html, '<option value="contract">Your contract</option>'); await c.change('against', 'contract'); same('its_question', c.last.address, '/api/insurers?against=contract');
  has('the_heads_say_so', c.said, 'Of your contract Of your other insurers Since last year Short of your contract Short payments still open'); hasNot('it_is_no_year', c.said, 'A year at', 'more a year', 'No practice gets all of this', 'This is a contract question');
  has('the_head_says_what_they_are', c.said, "Payments of Dec 2025 to Nov 2026. The percent and the money short are of payments for services inside each contract's dates, at most 24 months back.");
  has('where_to_start', c.said, "Start with Aetna's commercial plans They allowed 98% of what your contract says, on the payments it covers. Those under it were $83 short in all. The largest part is Aetna commercial PPO (MAPLE PPO): $45. Open it to see which codes, and check the fee before you ask the insurer to pay the rest. Nothing is said of 4 others: no contract in use covers what they paid. Open Aetna commercial PPO (MAPLE PPO)");
  const line = name => { const y = rowsOf(c.html).find(z => text(z).startsWith(name)); if(!y) throw new Error(`no row ${name} in ${text(c.html)}`);
    return [text(y.replace(/<div class="im-card">[\s\S]*?<\/div><\/div>/, '').match(/<td class="im-name">[\s\S]*?<\/td>/)[0]), ...(y.match(/<td class="num im-wide">[\s\S]*?<\/td>/g) || []).map(text)]; };
  same('a_plan_with_one', line('Commercial PPO (MAPLE PPO)').slice(3), ['99%', '89%', '–', '$45', '2, $29']); same('a_plan_paid_as_agreed', line('Commercial PPO $7,520').slice(3), ['100%', '104%', '–', '$0', '0']);
  same('a_plan_without_one', [line('UnitedHealth')[0], line('UnitedHealth')[3], line('UnitedHealth')[6]], [`UnitedHealth commercial PPO ${UNHELD}`, '–', '–']); has('what_to_do_with_them', c.said, 'Each of these payments was under the fee of a contract you added. Open a plan to see which codes, and check the fee before you ask the insurer to pay the rest.');
  has('its_own_help', c.said, 'How a payment is checked against a contract', 'How the other figures are worked out A price is'); hasNot('two_ways_not_called_one', c.said, 'How these figures are worked out'); hasNot('the_card_says_the_same', (c.html.match(/<div class="im-card">[\s\S]*?<\/td>/g) || []).join(' '), 'a year'); has('the_card_says_short', c.html, '<div><b>$45</b> short of your contract</div>');
  await c.press('data-im="plan"', MAPLE.plan_id); same('the_plan_keeps_it', norm(c.last.address), norm(planAt(MAPLE) + '&against=contract'));
  has('the_plans_figures', c.said, 'Of your contract 99% on 46 payments', 'Short of your contract $45 $4.10 over it on other payments, not taken off', 'inside each contract\'s dates, at most 24 months back', 'Short payments still open: 2, worth $29. These can be appealed, and some can be in the figure above too.');
  same('the_plans_codes', [col(c, '17000')['Of your contract'], col(c, '17000')['Short of your contract'], col(c, '99214')['Short of your contract'], col(c, '88305')['Of your contract']], ['93%', '$45', '$0', '100%']); ok('eleven_cells_or_twelve_heads', !/colspan="(?!12")\d+"[^>]*class="im-under/.test(c.html), 'colspan');
  // what was short is of the contract's days, up to 24 months of them: nothing on the page calls it a year's. What was over it is a figure of its own, whatever
  // the rest comes to. And drugs are checked too, so the words about them are others than beside another price
  hasNot('no_year_on_the_plans_page', c.said.replace(/How the other figures are worked out[\s\S]*/, ''), 'a year', 'A year', 'one year', 'above it'); hasNot('nor_on_its_cards', (c.html.match(/<div class="im-card">[\s\S]*?<\/td>/g) || []).join(' '), 'a year');
  const apartOf = async edit => { const y = await opened('plan', {[planAt(MAPLE) + '&against=contract']: good(planPage(edit, true))}, {plan: MAPLE.plan_id, sort: {k: 'gain', dir: -1}}); y.ctx.state.im.cmp.kind = 'contract'; await y.run('imAsk()'); const from = y.html.indexOf('data-fold="apart"'); return {said: y.said, fold: y.html.slice(from, y.html.indexOf('</details>', from))}; };
  const over9 = await apartOf(y => { Object.assign(y.plan, {gain_cents: 4500, below_cents: 9900, above_cents: -98700}); Object.assign(y.apart[0], {contract_cents: 900, contract_lines: 11, contract_under_n: 2, contract_short_cents: 300}); });
  has('what_was_over_it_is_its_own_figure', over9.said, 'Short of your contract $45 $987 over it on other payments, not taken off');
  has('drugs_are_checked_too', text(over9.fold), 'These are in the allowed amount above. Where your contract has a fee for one, its payments are checked too: they are in the percent and in what was short. Drugs and skin substitutes are priced by the product, and radiation is counted apart.', 'Price now Your contract Medicare', '$9.00 2 of 11 short, $3.00');
  const none9 = await apartOf(); hasNot('no_fee_for_a_drug_no_column', text(none9.fold), 'Your contract $', 'Price now Your contract'); has('beside_another_price_they_are_not', on.said, 'These are in the allowed amount above, but not in the percent or in what another price would bring.');
  hasNot('the_figure_above_is_no_year', c.said, 'The figure above is'); const cardOf = code => text((rowsOf(c.html).find(y => y.includes(`data-code="${code}"`)).match(/<div class="im-card">[\s\S]*<\/div><\/div>/) || [''])[0]);
  has('short_is_said_once_on_a_card', cardOf('17000'), '93% of your contract', 'Your contract: $45.00, 3 of 14 short, $45'); hasNot('and_not_again', cardOf('17000'), '$45 short of your contract');
  const all = site({'/api/insurers?against=contract': good(listPage(y => { y.lead.kind = 'none'; y.lead.gain_cents = 0; y.lead.plan_gain_cents = 0; y.lead.unread_n = 1; y.together.gain_cents = 0; }))}); await all.open(); await all.change('against', 'contract'); has('nothing_was_short', all.said, 'No payment was under your contracts Every payment that could be checked was as agreed or over it. Nothing is said of 1 other: no contract in use covers what it paid.');
  const zero = site({'/api/insurers?against=contract': good(listPage(y => { y.lead = null; for(const i of y.insurers){ Object.assign(i, NOTHING); i.plans.forEach(z => Object.assign(z, NOTHING)); } y.together.gain_cents = null; }))}); await zero.open(); await zero.change('against', 'contract'); has('none_in_use', zero.said, 'No payment can be checked against a contract yet No contract in use has a fee for what these plans paid inside its dates. Your contracts'); hasNot('nobody_is_underpaid', zero.said, 'Start with', 'Each of these payments was under'); await zero.press('class="primary" data-im="contracts"'); same('it_leads_there', zero.last.address, '/api/insurers/contracts');

  // ---------------------------------------------------------------- every value of the server and of the person is escaped
  const bad = `"'><img src=x onerror=alert(1)>`, kept = new Set(['contract_state', 'contract_kind', 'scope', 'lob', 'part', 'place', 'clinician', 'column', 'fold', 'negotiable', 'kind', 'from', 'to', 'starts', 'ends', 'saved_at', 'used_at', 'built_at', 'price_from', 'medicare_from']), raw = [];
  const spoil = y => typeof y === 'string' ? y + bad : Array.isArray(y) ? y.map(spoil) : y && typeof y === 'object' ? Object.fromEntries(Object.entries(y).map(([k, z]) => [k, kept.has(k) && typeof z === 'string' ? z : spoil(z)])) : y;
  const planted = (name, html) => { if(/<img|onerror=alert\(1\)>/.test(html.replace(/&lt;img src=x onerror=alert\(1\)&gt;/g, ''))) raw.push(name + ': ' + html.match(/.{0,120}<img.{0,20}/)); if(!html.includes('&lt;img src=x onerror=alert(1)&gt;')) raw.push(name + ': nothing planted was drawn');
    for(const tag of html.match(/<[a-z][^>]*>/g) || []) if(/\s(src|onerror)=/.test(tag.replace(/"[^"]*"/g, '""'))) raw.push(name + ': ' + tag); };
  const draw = (name, view, data, more, cmp) => { const y = site({}); y.ctx.state.im = {now: Object.assign({view, data, sort: {k: 'gain', dir: -1}, find: '', show: 'all', all: true, items: true, contract: bad, plan: bad}, more), trail: [{view: 'contract', data: spoil(ONE.list)}], cmp: cmp || {kind: 'contract', pct: 100, with: ''}, seq: 0};
    let html = ''; try { html = y.ctx.imHtml(y.ctx.state.im); } catch(err){ raw.push(name + ': ' + err.message); } planted(name, html); };
  draw('contracts', 'contracts', spoil(ALL));
  for(const [k, y] of Object.entries(ONE)) for(const ask of [null, {what: 'use', said: bad}, {what: 'end', ctday: bad, said: bad}, {what: 'remove', said: bad}]) draw(`one_${k}_${ask && ask.what}`, 'contract', spoil(y), {ask});
  const typed = {ctof: `${MAPLE.insurer_id}${bad}|commercial`, ctwhom: `list|${MAPLE.list_id}${bad}`, ctstarts: bad, ctends: bad, cttext: bad, ctpct: bad, ctyear: bad, except: [{codes: bad, pct: bad}], ctpa: bad, ctname: bad, ctnote: bad, said: bad, bad: '', busy: '', file: {name: bad}, columns: {0: 'code'}, ctsheet: null};
  for(const ctfrom of ['file', 'text', 'percent']) for(const k of [null, ...Object.keys(READ)]) draw(`form_${ctfrom}_${k}`, 'contracts', spoil(ALL), {add: Object.assign({}, typed, {ctfrom, got: k ? spoil(READ[k]) : null})});
  draw('plan', 'plan', spoil(planPage())); draw('plan_compared', 'plan', spoil(planPage(null, true))); draw('list_compared', 'list', spoil(listPage()));
  ok('every_value_is_escaped', !raw.length, raw.slice(0, 4).join('\n'));
  return s;
}
// The whole site in Chromium: each view at a laptop's and at a phone's width, light and dark, and the form worked with the keyboard alone
async function layout(){
  const browser = await require('playwright').chromium.launch(), shots = process.argv[4];
  const state = {contracts: ALL, read: READ.file, against: '', plan: planPage(), press: null}, thrown = [];
  const screen = async (wide, tall, dark) => {
    const p = await browser.newPage({viewport: {width: wide, height: tall}, colorScheme: dark ? 'dark' : 'light'}); p.sent = [];
    p.on('pageerror', e => thrown.push(e.message));
    await p.route('**/*', async r => {
      const u = new URL(r.request().url()), at_ = u.pathname, json = (body, status) => r.fulfill({status: status || 200, json: body});
      if(u.hostname !== 'site.invalid') return r.abort();
      if(at_ === '/' || at_.startsWith('/static/')){ const f = at_ === '/' ? 'index.html' : at_.slice(8); return r.fulfill({contentType: {js: 'text/javascript', css: 'text/css', html: 'text/html', svg: 'image/svg+xml'}[f.split('.').pop()] || 'application/octet-stream', body: fs.readFileSync(path.join(dir, f))}); }
      if(at_ === '/api/meta') return json({});
      if(r.request().method() === 'POST' && at_.startsWith('/api/insurers/')){
        p.sent.push([at_.split('/').pop(), r.request().postData()]);
        if(state.refuses) return json({detail: 'No column holds the billing code. Say which one it is.'}, 400);
        if(state.press) return state.press === 'down' ? r.abort() : json({detail: state.press}, 409);
        return json(at_.endsWith('/read') ? state.read : SAVED);
      }
      if(at_ === '/api/insurers/contracts') return json(state.contracts);
      if(at_ === '/api/insurers/contract' && state.one) return json(state.one);
      if(at_ === '/api/insurers/plan') return json(u.searchParams.get('against') === 'contract' ? planPage(state.other, true) : state.plan);
      const a = (Object.entries(ANSWERS).find(([k]) => norm(k) === norm(at_ + u.search)) || [])[1];
      return a ? json(a.body, a.status) : json({detail: 'not in the test'}, 404);
    });
    await p.goto('http://site.invalid/#insurers'); await p.waitForSelector('.im-list');
    return p;
  };
  const wait = (p, t) => p.waitForFunction(x => document.querySelector('#view').innerText.includes(x) && !document.querySelector('#view').classList.contains('busy'), t), press = (p, sel) => p.locator(sel).first().click();
  // nothing ends outside the page or the box it is in; on a phone nothing has to be pushed sideways, and every cell of a card says what it is
  const fits = async (p, name, phone) => {
    if(shots) await p.screenshot({path: path.join(shots, name + '.png'), fullPage: true});
    const seen = await p.evaluate(phone => {
      document.querySelectorAll('#view details').forEach(d => { d.open = true; });
      const page = document.querySelector('#view > div').getBoundingClientRect(), scrolls = e => { for(; e.id !== 'view'; e = e.parentElement) if(/auto|scroll/.test(getComputedStyle(e).overflowX)) return true; return false; };
      const drawn = [...document.querySelectorAll('#view > div *')].filter(e => e.getClientRects().length && !e.closest('.sr-only')), over = e => e.scrollWidth > e.clientWidth + 1, say = e => `${e.tagName}.${e.className}: ${e.textContent.slice(0, 60)}`;
      return {sideways: over(document.documentElement) ? [document.documentElement.scrollWidth] : [], out: drawn.filter(e => e.getBoundingClientRect().right > page.right + 1 && !scrolls(e)).map(say).slice(0, 5),
        pushed: phone ? drawn.filter(e => over(e) && /auto|scroll/.test(getComputedStyle(e).overflowX)).map(say).slice(0, 5) : [],
        // a wide table on a laptop may scroll in its own box, but not one that people have to choose or type in
        hidden: phone ? [] : [...document.querySelectorAll('.ct-form .scroll')].filter(over).map(say),
        loud: [...document.querySelectorAll('#view .sub .im-bad')].filter(e => getComputedStyle(e).fontSize !== getComputedStyle(e.closest('.sub')).fontSize).map(say),       // red is enough: the words are no larger than the line they are in
        broken: drawn.flatMap(e => [...e.childNodes].filter(t => t.nodeType === 3)).flatMap(t => [...t.data.matchAll(/[^\s\/-]+/g)].filter(m => m[0].length < 25 && !/xxx/.test(m[0]) && !/xxx$/.test(t.data.slice(0, m.index))).filter(m => { const r = document.createRange(); r.setStart(t, m.index); r.setEnd(t, m.index + m[0].length); return new Set([...r.getClientRects()].map(b => Math.round(b.top))).size > 1; }).map(m => m[0])).slice(0, 5),       // a word of the page's own is never broken in the middle
        unsaid: phone ? [...document.querySelectorAll('#view .scroll table.im-s')].flatMap(t => [...t.tBodies[0].rows].flatMap(r => [...r.cells].slice(1).filter(c => c.textContent && getComputedStyle(c, '::before').display !== 'block').map(say))).slice(0, 5) : [],
        lines: drawn.filter(e => e.matches('.ct-from label') && e.getBoundingClientRect().height > 30).map(say),       // each way of giving the prices is one line
        cut: drawn.filter(e => /^(BUTTON|LEGEND|LABEL|DD|LI|TD|TH)$/.test(e.tagName) && over(e)).map(say).slice(0, 5),
        // what is chosen in a box can be read whole (the box of a plan's long name on a phone is as wide as the page)
        choice: drawn.filter(e => e.matches('.ct-form select') && e.selectedOptions.length).filter(e => { const s = getComputedStyle(e), pen = document.createElement('canvas').getContext('2d'); pen.font = s.font; const text = e.selectedOptions[0].text; return !/xxx/.test(text) && pen.measureText(text).width > e.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight) + 1; }).map(e => e.selectedOptions[0].text).slice(0, 5), small: phone ? drawn.filter(e => e.matches('input:not([type="radio"]), select, textarea') && e.getBoundingClientRect().height < 34).map(say) : []};
    }, phone);
    if(shots && await p.locator('#view details').count()) await p.screenshot({path: path.join(shots, name + '_open.png'), fullPage: true});
    ok(name, Object.values(seen).every(x => !x.length), JSON.stringify(seen));
  };
  // a contract whose payments another one checks, some codes of which have a fee there; a plan whose contract was followed by another, with drugs in it
  const first = [{contract_id: IDS.list, name: 'Aetna PPO, 2026', lines: 26}, {contract_id: IDS.ahead, name: 'Aetna MAPLE PPO, 2027', lines: 4}];
  const behind = Object.assign(copy(ONE.behind), {contract: Object.assign({}, HELD.behind, {elsewhere: first}), without: copy(ONE.list.without).map((x, i) => Object.assign(x, {elsewhere_n: [22, 2, 0][i]})), without_n: 3, nowhere_n: 2});
  const followed = b => { const of = (code, more) => Object.assign(b.rows.find(x => x.code === code), more); of('17000', {contract_until: '2026-11-30'}); of('88305', {contract_cents: 5700, contract_held_cents: 5200}); of('99214', {contract_until: '2026-11-30', contract_held_cents: 9500});
    Object.assign(b.apart[0], {contract_cents: 900, contract_until: '2026-11-30', contract_held_cents: 850, contract_lines: 11, contract_under_n: 2, contract_short_cents: 300}); b.contracts.push(onPlan('behind', null, first)); Object.assign(b.contracts[0], {elsewhere: first.slice(1)}); };
  for(const [size, wide, tall, dark] of [['laptop', 1280, 900, false], ['phone', 390, 844, false], ['laptop_dark', 1280, 900, true], ['phone_dark', 390, 844, true]]){
    const phone = wide < 641, p = await screen(wide, tall, dark), say = x => `${x}_on_a_${size}`;
    await press(p, '[data-im="contracts"]'); await wait(p, 'No page compares with a draft'); await fits(p, say('contracts'), phone);
    await press(p, '[data-im="ctadd"]'); await wait(p, 'Whom it is for'); await fits(p, say('form'), phone);
    await p.selectOption('[data-im="ctof"]', `${MAPLE.insurer_id}|commercial`); await p.fill('[data-im="ctstarts"]', '2026-01-01');
    await p.setInputFiles('[data-im="ctfile"]', {name: 'aetna-fees-2026-with-a-long-name-that-has-no-space-in-it.xlsx', mimeType: 'text/csv', buffer: Buffer.from('99213,72')}); await press(p, '[data-im="ctgo"]'); await wait(p, 'How it was read'); await fits(p, say('form_read'), phone);
    state.refuses = true; await p.selectOption('[data-im="ctcolumn"][data-n="0"]', 'none'); await wait(p, 'What to read'); await fits(p, say('form_refused'), phone); state.refuses = false;
    await p.check('[data-im="ctfrom"][value="text"]'); await press(p, '[data-im="ctgo"]'); await wait(p, 'Paste the fees first.'); await fits(p, say('form_text'), phone);
    await p.check('[data-im="ctfrom"][value="percent"]'); for(let i = 0; i < 2; i++) await press(p, '[data-im="ctexmore"]'); await fits(p, say('form_percent'), phone);
    await press(p, '[data-im="ctcancel"]'); await wait(p, 'No page compares with a draft');
    await press(p, `[data-im="contract"][data-contract="${IDS.list}"]`); await wait(p, 'What it found'); await fits(p, say('one_in_use'), phone); await press(p, '[data-im="ctask"][data-k="end"]'); await wait(p, 'It has no last day.'); await fits(p, say('its_last_day'), phone); await press(p, '[data-im="back"]');
    await wait(p, 'No page compares with a draft'); await press(p, `[data-im="contract"][data-contract="${IDS.doubt}"]`); await wait(p, 'How it fits'); await press(p, '[data-im="ctask"][data-k="use"]'); await wait(p, 'Yes, use it'); await fits(p, say('one_in_doubt'), phone);
    state.press = 'down'; await press(p, '[data-im="ctyes"]'); await wait(p, 'It may have been saved.'); await fits(p, say('no_answer'), phone);
    state.press = 'It was put in use since you opened it. Look at it again.'; await press(p, '[data-im="ctyes"]'); await wait(p, 'It was put in use since you opened it.'); await fits(p, say('changed_since'), phone); state.press = null;
    await press(p, '[data-im="back"]'); await wait(p, 'No page compares with a draft'); state.one = behind; await press(p, `[data-im="contract"][data-contract="${IDS.behind}"]`); await wait(p, 'Codes it has no fee for'); await fits(p, say('one_behind'), phone); state.one = null;
    state.contracts = NONE; await press(p, '[data-im="back"]'); await wait(p, 'No contract is on file yet'); await fits(p, say('none_yet'), phone); state.contracts = ALL; await press(p, '[data-im="back"]'); await p.waitForSelector('.im-list');
    await press(p, `[data-im="plan"][data-plan="${MAPLE.plan_id}"]`); await wait(p, 'For the price list Aetna.'); await fits(p, say('plan'), phone); await press(p, '[data-im="back"]'); await p.waitForSelector('.im-list');
    state.plan = cases.plan.body; await press(p, `[data-im="plan"][data-plan="${MAPLE.plan_id}"]`); await wait(p, 'No contract of yours is on file for it'); await fits(p, say('plan_with_none'), phone); state.plan = planPage(); await press(p, '[data-im="back"]'); await p.waitForSelector('.im-list');
    state.plan = planPage(followed); await press(p, `[data-im="plan"][data-plan="${MAPLE.plan_id}"]`); await wait(p, 'the fee then was'); await fits(p, say('plan_followed'), phone); ok(say('a_button_does_not_stand_on_a_line'), await p.evaluate(() => document.querySelector('.im-figs').getBoundingClientRect().top - document.querySelector('[data-im="rename"]').getBoundingClientRect().bottom >= 8), 'it does'); state.plan = planPage(); await press(p, '[data-im="back"]'); await p.waitForSelector('.im-list'); state.other = followed;
    await p.selectOption('[data-im="against"]', 'contract'); await wait(p, 'of what your contract says'); await fits(p, say('list_compared'), phone); await press(p, `[data-im="plan"][data-plan="${MAPLE.plan_id}"]`); await wait(p, 'Meeting sheet'); await wait(p, 'For the price list Aetna.'); await fits(p, say('plan_compared'), phone); state.other = null;
    await p.close();
  }
  // words without an end: a contract's name of 80 letters, a file's name, a plan's, a heading of a file
  const word = 'x'.repeat(80), stretch = y => JSON.parse(JSON.stringify(y), (k, z) => ['name', 'scope_words', 'prices_words', 'source', 'note', 'saved_by', 'used_by', 'head', 'why', 'sheet'].includes(k) && typeof z === 'string' ? word + z : k === 'samples' ? z.map(q => word + q) : z);
  for(const [size, wide, tall] of [['laptop', 1280, 900], ['phone', 390, 844]]){
    const phone = wide < 641, p = await screen(wide, tall), say = x => `long_words_${x}_on_a_${size}`; state.contracts = stretch(ALL); state.read = stretch(READ.file); state.read.sheets = state.read.sheets.map(y => word + y); state.one = stretch(ONE.list); state.plan = planPage(b => { b.contracts = stretch(b.contracts); });
    await press(p, '[data-im="contracts"]'); await wait(p, 'No page compares with a draft'); await fits(p, say('contracts'), phone); await press(p, `[data-im="contract"][data-contract="${IDS.list}"]`); await wait(p, 'What it found'); await fits(p, say('one'), phone); await press(p, '[data-im="ctask"][data-k="remove"]'); await wait(p, 'Keep it'); await fits(p, say('one_removed'), phone); await press(p, '[data-im="back"]');
    await wait(p, 'No page compares with a draft'); await press(p, '[data-im="ctadd"]'); await p.selectOption('[data-im="ctof"]', `${MAPLE.insurer_id}|commercial`); await p.setInputFiles('[data-im="ctfile"]', {name: word + '.csv', mimeType: 'text/csv', buffer: Buffer.from('99213,72')}); await press(p, '[data-im="ctgo"]'); await wait(p, 'How it was read'); await fits(p, say('form'), phone);
    await press(p, '[data-im="back"]'); await p.waitForSelector('.im-list'); await press(p, `[data-im="plan"][data-plan="${MAPLE.plan_id}"]`); await wait(p, 'Starts Jan 1, 2027'); await fits(p, say('plan'), phone); await p.close();
  }
  Object.assign(state, {contracts: ALL, read: READ.file, one: null, plan: planPage()});
  // the narrowest screen there is (320 px, or a laptop's at 400%): a table that is too wide scrolls in its own box, the page never does
  const narrow = await screen(320, 640); await press(narrow, '[data-im="contracts"]'); await wait(narrow, 'No page compares with a draft'); await press(narrow, '[data-im="ctadd"]'); await narrow.setInputFiles('[data-im="ctfile"]', {name: 'aetna.csv', mimeType: 'text/csv', buffer: Buffer.from('99213,72')}); await press(narrow, '[data-im="ctgo"]'); await wait(narrow, 'How it was read');
  same('no_page_goes_sideways_at_320', await narrow.evaluate(() => [document.documentElement.scrollWidth, document.querySelector('.ct-form').scrollWidth <= document.querySelector('.ct-form').clientWidth]), [320, true]); await narrow.close();
  await keys(await screen(1280, 900));
  ok('no_script_fell_over', !thrown.length, thrown.join('\n'));
  await browser.close();
}
// from the list of insurers to a contract in use, with no mouse: Tab, the arrows, Enter and what is typed
async function keys(p){
  const on = () => p.evaluate(() => { const e = document.activeElement; return [e.dataset.im || e.className || e.tagName, e.dataset.k || e.dataset.contract || e.dataset.n || '', e.value].filter(Boolean).join(' '); });
  const to = async (what, back) => { for(let i = 0; i < 90; i++){ if((await on()).startsWith(what)) return; await p.keyboard.press(back ? 'Shift+Tab' : 'Tab'); } throw new Error(`the keyboard never reached ${what}: it stands on ${await on()}`); };
  const wait = t => p.waitForFunction(x => document.querySelector('#view').innerText.includes(x) && !document.querySelector('#view').classList.contains('busy') && !document.querySelector('#view [aria-busy]'), t), said = [];
  p.on('filechooser', f => { said.push('files'); return f.setFiles({name: 'aetna.csv', mimeType: 'text/csv', buffer: Buffer.from('99213,72')}); });
  await to('contracts'); await p.keyboard.press('Enter'); await wait('No page compares with a draft'); said.push(await on());
  await to('ctadd'); await p.keyboard.press('Enter'); await wait('Whom it is for'); said.push(await on());
  await p.keyboard.press('ArrowDown'); said.push(await on()); await to('ctwhom'); await p.keyboard.press('ArrowDown'); said.push(await on());
  await to('ctstarts'); await p.keyboard.type(['01', '01', '2026'].join('')); said.push(await on());
  await to('ctfrom'); await p.keyboard.press('ArrowRight'); said.push(await on()); await p.keyboard.press('ArrowLeft'); await to('ctpick'); await p.keyboard.press('Enter'); await wait('aetna.csv'); said.push(await on());
  await p.keyboard.press('Enter'); await wait('How it was read'); said.push(await on());
  await to('ctcolumn 1'); await p.keyboard.press('ArrowDown'); await p.waitForFunction(() => !document.querySelector('#view [aria-busy]')); await wait('How it was read'); said.push((await on()).split(' ').slice(0, 2).join(' '));
  await to('ctname'); await p.keyboard.type('My contract'); said.push(await on()); await p.keyboard.press('Enter'); await wait('How it fits'); said.push(await on());
  await to('ctask use'); await p.keyboard.press('Enter'); await wait('Yes, use it'); said.push(await on()); await to('ctyes', true); await p.keyboard.press('Enter'); await p.waitForFunction(() => !document.querySelector('#view .ct-sure')); said.push(await on());
  await to('ctask remove'); await p.keyboard.press('Enter'); await wait('Keep it'); await p.keyboard.press('Enter'); said.push(await on());
  same('the_keyboard_alone', said, ['page-title', 'ctof', `ctof ${MAPLE.insurer_id}|commercial`, `ctwhom list|${MAPLE.list_id}`, 'ctstarts 2026-01-01', 'ctfrom text text', 'files', 'ctgo', 'ct-read', 'ctcolumn 1', 'ctname My contract', 'page-title', 'ctno', 'page-title', 'ctask remove']);
  same('what_the_keyboard_sent', p.sent.map(x => x[0]), ['read', 'read', 'save', 'confirm']);
  await p.close();
}
(async () => { if(process.argv[3] === 'layout'){ await layout(); return finish(); } finish(words(await drawn())); })().catch(e => { console.error(e); process.exit(1); });
