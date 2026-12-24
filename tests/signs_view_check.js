// The page of clinicians not set up with a plan (remitwatch/static/insurer_signs.js), drawn from the invented answers below, with
// insurers.js and the invented practice of tests/imap_answers.json around it: each kind of sign and each state, the services behind
// one, the line on a plan's page, every value of the server escaped, and nothing kept after the lock. Run by
// tests/test_insurer_signs.py: node signs_view_check.js <static dir>. Prints {checks, wrong}; exit 1 when one is wrong.
// With the word "layout" after the folder it draws the same views in Chromium at 1280 and at 390 pixels, in light and dark, and checks
// that nothing sticks out; a folder after that gets a picture of each. With "answers" it prints the answers, for the shapes' test.
const fs = require('fs'), vm = require('vm'), path = require('path');
const dir = process.argv[2], mode = process.argv[3], read = f => fs.readFileSync(path.join(dir, f), 'utf8');
const cases = JSON.parse(fs.readFileSync(path.join(__dirname, 'imap_answers.json'), 'utf8'));
const out = {};
const ok = (name, cond, detail) => { out[name] = [!!cond, cond ? '' : String(detail == null ? '' : detail).slice(0, 1500)]; };
const has = (name, said, ...parts) => { const missing = parts.filter(p => !(p instanceof RegExp ? p.test(said) : said.includes(p))); ok(name, !missing.length, 'missing: ' + missing.join(' | ') + '\nin: ' + said); };
const hasNot = (name, said, ...parts) => { const there = parts.filter(p => p instanceof RegExp ? p.test(said) : said.includes(p)); ok(name, !there.length, 'there: ' + there.join(' | ') + '\nin: ' + said); };
const copy = x => JSON.parse(JSON.stringify(x));
const text = html => html.replace(/<[^>]*>/g, ' ').replace(/&#39;/g, "'").replace(/&quot;/g, '"').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&').replace(/\s+/g, ' ').replace(/ ([.,:;)])/g, '$1').replace(/\( /g, '(').trim();
const rowsOf = html => html.match(/<tr[\s>][\s\S]*?<\/tr>/g) || [];

/* ------------------------------------------------------------------ the invented answers */
const planOf = name => Object.values(cases).filter(c => c.state === 'built' && c.status === 200 && c.request === '/api/insurers').flatMap(c => c.body.insurers).flatMap(i => i.plans).find(p => p.name.includes(name)).plan_id;
const MAPLE = planOf('MAPLE PPO'), CIGNA = planOf('Cigna'), id = n => 'a' + String(n).padStart(11, '0'), head = {ready: true, message: null, built_at: '2026-12-11T10:00:00+00:00', months: {from: '2025-12', to: '2026-11', n: 12}, price_year: '2026', behind: null, against: null};
const LIST = 'Ask the plan whether this clinician is on its list for this office, and since which day.', TYPE = 'Ask the plan under which type and specialty it has this clinician.';
const code = (c, family, lines) => ({code: c, family, lines});
const sign = over => Object.assign({sign_id: id(1), plan_id: MAPLE, plan: 'Aetna commercial PPO (MAPLE PPO)', who: '1000000011', name: 'Ash, Ada', clinician: 'physician', sign_kind: 'refused', sign_state: 'now',
  state_words: 'Still happening', says: [{code: 'B7', words: 'The plan says this clinician was not approved', lines: 7}, {code: 'N570', words: 'The plan says its approval is missing', lines: 2}], ask: [LIST],
  codes: [code('99213', 'Established patient visits', 6), code('11102', 'Biopsies', 2)], lines: 9, claims: 1, charge_cents: 143000, answered: 1, elsewhere: 0, unpaid: 8, unpaid_cents: 127000, worth_lines: 7, worth_cents: 52200, worth_own: 7,
  first_month: '2026-09', last_month: '2026-10', before_n: 0, between_n: 0, since_n: 0, few_patients: true, share: null, items: {open_n: 6, open_cents: 52200, waiting_n: 1, closed_n: 2, unlisted_n: 1}}, over);
const share = over => sign(Object.assign({sign_id: id(2), plan: 'Cigna commercial PPO', plan_id: CIGNA, sign_kind: 'share', says: [], ask: ['Ask the plan how it has this clinician on its list.'], codes: [code('99213', 'Established patient visits', 6)],
  lines: 6, claims: 0, charge_cents: 96000, answered: 0, unpaid: 0, unpaid_cents: 0, worth_lines: 0, worth_cents: 0, worth_own: 0, share: {services: 8, others: 12, others_high: 0, allowed_cents: 60000, patient_cents: 30000}, items: null}, over));
const SIGNS = Object.assign({}, head, {failed: false, plan_id: null, lately: '2026-07', signs: [sign(), share(),
  sign({sign_id: id(3), who: 'unattributed', name: 'No clinician named', clinician: null, sign_state: 'some', state_words: 'Other services are paid, these are still refused', ask: [LIST, TYPE], claims: 0, lines: 3, answered: 0, unpaid: 3,
    says: [{code: '170', words: 'The plan does not pay this type of clinician', lines: 3}], codes: [code('88305', 'Pathology and lab', 3)], unpaid_cents: 60000, charge_cents: 60000, worth_lines: 2, worth_own: 1, worth_cents: 9000, before_n: 4, between_n: 2, since_n: 5,
    items: {open_n: 0, open_cents: 0, waiting_n: 0, closed_n: 0, unlisted_n: 3}}),
  sign({sign_id: id(4), sign_state: 'untold', state_words: 'Long ago, and nothing paid since to tell', first_month: '2025-02', last_month: '2025-02', worth_lines: 0, worth_own: 0, worth_cents: 0,
    answered: 0, elsewhere: 2, unpaid: 7, unpaid_cents: 111000, codes: ['11102', '11104', '11106', '17000', '17110', '99213', '99214', '99203'].map(c => code(c, 'Invented', 1))}),
  sign({sign_id: id(5), name: 'Birch, Bo', clinician: 'pa_np', sign_state: 'settled', state_words: 'Looks settled', elsewhere: 2, unpaid: 6, unpaid_cents: 95000, since_n: 40}), share({sign_id: id(6), sign_state: 'settled', state_words: 'Looks settled', since_n: 9})],
  left: [{why: 'again', words: 'The same service refused again: counted once', lines: 12, charge_cents: 192000}, {why: 'near', words: 'About a missing referral', lines: 1, charge_cents: 16000},
    {why: 'rule', words: 'The plan pays this service to nobody here: refused to two or more of your clinicians and paid to none, so it is not about one of them', lines: 9, charge_cents: 162000}]});
const line = over => Object.assign({bill: 'CB200', service_date: '2026-09-07', payment_date: '2026-10-02', code: '99213', charge_cents: 16000, allowed_cents: 0, patient_cents: 0, said: 'B7', words: 'The plan says this clinician was not approved', worth_cents: 7200,
  worth_from: 'plan', answered: false, elsewhere: false, finding_id: 'f'.repeat(24), item_state: 'work_now'}, over);
const LINES = Object.assign({}, head, {sign: SIGNS.signs[0], archived: 2, page: 1, pages: 3, rows: [line(), line({bill: 'CB201', worth_from: 'list', finding_id: null, item_state: null}),
  line({bill: 'CB202', code: null, worth_cents: null, worth_from: null, item_state: 'cant_check'}), line({bill: 'CB203', answered: true, worth_cents: null, worth_from: null, item_state: 'done'}),
  line({bill: 'CB204', answered: true, worth_cents: null, worth_from: null, finding_id: null, item_state: null, service_date: null}),
  line({bill: 'CB205', elsewhere: true, worth_cents: null, worth_from: null, finding_id: null, item_state: null}), line({bill: 'CB206', elsewhere: true, worth_cents: null, worth_from: null, item_state: 'done'})]});
const SHARED = Object.assign({}, head, {sign: SIGNS.signs[1], archived: 0, page: 1, pages: 1, rows: [line({allowed_cents: 10000, patient_cents: 5000, said: '', words: '', worth_cents: null, worth_from: null, finding_id: null, item_state: null})]});
const ofPlan = Object.assign({}, SIGNS, {plan_id: MAPLE, left: [], signs: SIGNS.signs.filter(s => s.plan_id === MAPLE)});
const FAILED = Object.assign({}, head, {failed: true, message: 'The last analysis could not work out these signs (KeyError).', plan_id: null, lately: '2026-07', signs: [], left: []});
if(mode === 'answers'){ console.log(JSON.stringify({SignsAnswer: [SIGNS, ofPlan, FAILED], SignLinesAnswer: [LINES, SHARED]})); process.exit(0); }

/* ------------------------------------------------------------------ the page's own scripts, with a browser's few things around them */
const planCase = Object.values(cases).find(c => c.state === 'built' && c.status === 200 && c.request.startsWith('/api/insurers/plan?') && c.body.plan.plan_id === MAPLE && !/against|pct/.test(c.request));
const listCase = Object.values(cases).find(c => c.state === 'built' && c.status === 200 && c.request === '/api/insurers');
const answers = over => Object.assign({'/api/insurers': listCase.body, [`/api/insurers/plan?plan=${MAPLE}`]: planCase.body, '/api/insurers/signs': SIGNS, [`/api/insurers/signs?plan=${MAPLE}`]: ofPlan,
  [`/api/insurers/signs/lines?sign=${id(1)}`]: LINES, [`/api/insurers/signs/lines?sign=${id(1)}&page=2`]: Object.assign({}, LINES, {page: 2}), [`/api/insurers/signs/lines?sign=${id(2)}`]: SHARED}, over);
function site(all, meta){
  const grab = re => { const m = read('index.html').match(re); if(!m) throw new Error('not found: ' + re); return m[0]; };
  const asked = [], opened = [], hist = [{state: null}], listeners = {}, thing = () => ({focus(){}, value: '', dataset: {}, scrollTo(){}});
  const ctx = {console, URLSearchParams, setTimeout, clearTimeout, state: {tab: 'insurers', meta: meta || {}}, document: {activeElement: null, body: {classList: {toggle(){}, remove(){}}, appendChild(){}}, getElementById: () => null, createElement: thing},
    history: {get state(){ return hist[hist.length - 1].state; }, replaceState(s){ hist[hist.length - 1] = {state: s}; }, pushState(s){ hist.push({state: s}); },
      back(){ hist.pop(); (listeners.popstate || []).forEach(f => f({state: hist[hist.length - 1].state})); }},
    openDetail: id => { opened.push(['item', id]); }, openClaim: id => { opened.push(['claim', id]); }, render(){},
    fetch: async address => { asked.push(address); let a = all[address]; if(typeof a === 'function') a = await a();
      return a && !a.status ? {ok: true, status: 200, json: async () => copy(a)} : {ok: false, status: (a || {}).status || 404, json: async () => ({detail: 'not in the test: ' + address})}; }};
  ctx.window = Object.assign(ctx, {matchMedia: () => ({matches: false}), addEventListener: (k, f) => { (listeners[k] = listeners[k] || []).push(f); }, getSelection: () => '', scrollTo(){}, scrollY: 0});
  vm.createContext(ctx);
  const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const plansOf = [^\n]*\n/, /const esc = [^\n]*\n/, /async function api\(path, opts\)\{[\s\S]*?return r\.json\(\); \}/, /function qs\(o\)[^\n]*\n/].map(grab).join('\n');
  for(const src of [helpers, 'const palette = [];', read('providers.js'), read('insurers.js'), read('insurer_signs.js')]) vm.runInContext(src, ctx);
  const v = {innerHTML: '', isConnected: true, classList: {add(){}, remove(){}}, addEventListener(){}, contains: () => false, querySelectorAll: () => [], querySelector: () => thing()};
  const data = tag => Object.fromEntries([...tag.matchAll(/ data-([a-z]+)="([^"]*)"/g)].map(m => [m[1], text(m[2])]));
  const wait = () => new Promise(done => setTimeout(done, 5));
  const push = async tag => { const b = {tagName: 'BUTTON', disabled: / disabled/.test(tag), dataset: data(tag), closest: q => q === '[data-im]' ? b : null}; await v.onclick({target: b}); await wait(); };
  const press = async (...parts) => { const tag = (v.innerHTML.match(/<button[^>]*>/g) || []).find(t => parts.every(p => t.includes(p))); if(!tag) throw new Error('no button with ' + parts.join(' ') + ' in ' + text(v.innerHTML).slice(0, 600)); await push(tag); };
  // a press anywhere on a row: its first button
  const row = async n => { const tr = rowsOf(v.innerHTML).filter(r => /^<tr class="im-go"/.test(r))[n], b = {tagName: 'BUTTON', dataset: data(tr.match(/<button[^>]*>/)[0])};
    await v.onclick({target: {closest: q => q === 'tr.im-go' ? {querySelector: () => b} : null}}); await wait(); };
  return {ctx, v, asked, opened, press, row, wait, run: c => vm.runInContext(c, ctx), open: async () => { await ctx.insurersTab(v); await wait(); }, get html(){ return v.innerHTML; }, get said(){ return text(v.innerHTML); }};
}
function finish(){
  const wrong = Object.entries(out).filter(([, r]) => !r[0]);
  console.log(JSON.stringify({checks: Object.keys(out).length, wrong: Object.fromEntries(wrong)}));
  process.exit(wrong.length ? 1 : 0);
}

/* ------------------------------------------------------------------ in a browser */
async function layout(){
  const browser = await require('playwright').chromium.launch(), s = site(answers());
  const draw = async name => {
    for(const [screen, width, height] of [['laptop', 1280, 900], ['phone', 390, 844]]) for(const colorScheme of ['light', 'dark']){
      const p = await browser.newPage({viewport: {width, height}, colorScheme});
      await p.setContent(`<!doctype html><html><head><meta name="viewport" content="width=device-width"><style>${read('rw.css')}</style></head><body><main id="view" style="margin:0;max-width:none"><div style="width:${screen === 'phone' ? 'auto' : '984px'}">${s.html}</div></main></body></html>`);
      const seen = await p.evaluate(() => {
        const page = document.querySelector('#view > div').getBoundingClientRect(), scrolls = e => { for(; e.id !== 'view'; e = e.parentElement) if(/auto|scroll/.test(getComputedStyle(e).overflowX)) return true; return false; };
        const all = [...document.querySelectorAll('#view > div *')].filter(e => e.getClientRects().length && !e.closest('.sr-only'));
        const rgb = c => c.match(/[\d.]+/g).slice(0, 3).map(Number), lum = c => { const [r, g, b] = rgb(c).map(x => x / 255).map(x => x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
        const behind = e => { for(; e; e = e.parentElement){ const c = getComputedStyle(e).backgroundColor; if(!/, 0\)$|transparent/.test(c)) return c; } return 'rgb(255, 255, 255)'; };
        const contrast = e => { const a = lum(getComputedStyle(e).color), b = lum(behind(e)); return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05); };
        return {out: all.filter(e => e.getBoundingClientRect().right > page.right + 1 && !scrolls(e)).map(e => e.tagName + '.' + e.className + ': ' + e.textContent.slice(0, 80)).slice(0, 5),
          sideways: [document.documentElement, ...document.querySelectorAll('#view .scroll')].filter(e => e.scrollWidth > e.clientWidth + 1).map(e => `${e.tagName}: ${e.scrollWidth} in ${e.clientWidth}`),
          faint: all.filter(e => e.closest('.sg-sign, .sg-end') && [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()) && contrast(e) < 4.5).map(e => `${e.textContent.slice(0, 40)}: ${contrast(e).toFixed(1)}`).slice(0, 5),
          // every button can be reached with the keyboard, and shows it
          rings: [...document.querySelectorAll('#view button')].filter(b => !b.disabled && b.getClientRects().length && !b.closest('details:not([open])'))
            .filter(b => { b.focus({focusVisible: true}); const c = getComputedStyle(b); return document.activeElement !== b || c.outlineStyle === 'none' && c.boxShadow === 'none'; }).map(b => b.textContent).slice(0, 5)};
      });
      if(process.argv[4]) await p.screenshot({path: path.join(process.argv[4], `${name}-${screen}-${colorScheme}.png`), fullPage: true});
      ok(`${name}_on_a_${screen}_${colorScheme}`, !seen.out.length && !seen.sideways.length && !seen.faint.length && !seen.rings.length, JSON.stringify(seen));
      await p.close();
    }
  };
  await s.open(); await s.press('data-im="signs"'); await draw('signs');
  await s.press('data-im="signlines"', id(1)); await draw('lines');
  await s.press('data-im="back"'); await s.press('data-im="signlines"', id(2)); await draw('shared');
  await s.press('data-im="back"'); await s.press('data-im="plan"', MAPLE); await draw('plan');
  await browser.close();
}

(async () => {
  if(mode === 'layout'){ await layout(); return finish(); }
  // ---------------------------------------------------------------- the button on the list, and the page
  const s = site(answers());
  await s.open();
  has('a_button_on_the_list', s.html, /<p class="im-more no-print"><button[^>]*data-im="signs"[^>]*>Clinicians not set up<\/button><\/p>/);
  await s.press('data-im="signs"');
  ok('its_address', s.asked.pop() === '/api/insurers/signs', s.asked);
  const at = w => s.said.indexOf(w), order = ['Still happening (2, $1,270 still unpaid)', 'Other services are paid, these are still refused (1, $600 still unpaid)', 'Long ago, and nothing paid since to tell (1, $1,110 still unpaid)', 'Looks settled (2, $950 still unpaid)', 'Left out, and why (22 services)'];
  ok('what_still_happens_first', order.every((w, i) => at(w) > (i ? at(order[i - 1]) : -1)), order.map(at) + s.said);
  // (a card under "Still happening" counts one service as put right, so its sentence says "all of it"; the two after it count none)
  has('what_each_state_means', s.said, 'It happened in Jul 2026 or later, and nothing since says that all of it was put right. Worth a call.', 'it refused these services 3 times or more and has not paid them since.',
    'The last time was before Jul 2026, and nothing since tells whether it was put right. Ask when you have the plan on the phone.', 'ask the plan to correct the first day it has for the clinician and to work those claims again.');
  const cards = s.html.match(/<section class="panel act sg-sign">[\s\S]*?<\/section>/g).map(text);
  ok('a_card_for_each_worth_a_call', cards.length === 4, cards.length);
  has('a_refusal', cards[0], 'Ash, Ada (Physician) at Aetna commercial PPO (MAPLE PPO)', 'The plan says this clinician was not approved (B7, 7 services)', 'The plan says its approval is missing (N570, 2 services)', 'On the call ' + LIST,
    'Refused 9 services, $1,430 charged, Sep to Oct 2026', 'Put right later 1 paid, or left to the patient', "Still unpaid $1,270 8 services; about $522 at the plan's own price, with no price for 1", 'Paid in full since 0 services; none before',
    'On the worklist 6 items $522 to work now; 1 waiting, 2 closed, 1 service on no list', 'Services: 99213 Established patient visits (6), 11102 Biopsies (2); and 1 claim refused whole, with no service named.', 'See the 9 services');
  has('a_share', cards[1], 'In Sep to Oct 2026 patients paid 50% of the allowed amount on 6 of the 8 services of this clinician that the plan paid a part of: $300 of $600. With your other clinicians they paid 40% or more on none of 12.', 'See the 6 services');
  hasNot('a_share_is_no_refusal', cards[1], 'Refused', 'worklist');
  has('nobody_named_and_paid_for_other_work', cards[2], 'No clinician named at Aetna', 'On the call ' + LIST + ' ' + TYPE, 'about $90 at the price list it shares (1) and the plan\'s own price (1), with no price for 1', 'Paid in full since 5 services; 4 before, 2 between',
    'On the worklist none to work now; 3 services on no list', 'Still refused: 88305 Pathology and lab (3).');
  has('no_price_and_many_codes', cards[3], '7 services; no price here for them', '99213 Invented (1), and 2 other codes; and 1 claim');
  has('what_another_insurer_paid', cards[3], 'Put right later 0 none of them so far Paid by another insurer 2 after the refusal, or left to the patient Still unpaid $1,110 7 services');
  hasNot('no_word_of_another_insurer_where_none_paid', cards[0] + cards[2], 'another insurer');
  has('what_the_plan_put_right_since', cards[0], 'missing (N570, 2 services) The plan has put 1 of these 9 services right since, not the others. On the call');
  hasNot('no_word_of_it_where_it_put_none_right', cards.slice(1).join(' '), 'has put', 'not the others');
  const settled = rowsOf(s.html).filter(r => /im-go/.test(r)).map(text);
  ok('what_looks_settled_is_a_row', settled.length === 2 && settled[0] === 'Birch, Bo Aetna commercial PPO (MAPLE PPO) The plan says this clinician was not approved (B7, 7 services) The plan says its approval is missing (N570, 2 services) 9 1 $950 6 services 2 paid by another insurer 40 Sep to Oct 2026'
    && settled[1].startsWith('Ash, Ada Cigna commercial PPO Patients paid 40% or more on 6 of 8 services – – – 9'), settled.join('\n'));
  has('left_out', s.said, 'The same service refused again: counted once 12 $1,920', 'About a missing referral 1 $160',
    'The plan pays this service to nobody here: refused to two or more of your clinicians and paid to none, so it is not about one of them 9 $1,620', 'Only the plan can say whether a clinician is on its list', 'Nothing on this page changes your worklist.');
  has('never_on_paper', s.html, 'class="secs im-page no-print"', 'im-on-paper');
  hasNot('no_words_it_cannot_stand_for', s.said, /out of network/i, /denied|denial/i, '\u2014');

  // ---------------------------------------------------------------- the services behind one
  await s.row(0);
  ok('a_row_opens_its_services', s.asked.pop() === `/api/insurers/signs/lines?sign=${id(5)}`, s.asked);
  await s.press('data-im="back"'); await s.press('data-im="signlines"', id(1));
  ok('the_services_address', s.asked.pop() === `/api/insurers/signs/lines?sign=${id(1)}`, s.asked);
  has('the_services_head', s.said, '‹ Clinicians not set up Ash, Ada at Aetna commercial PPO (MAPLE PPO) 9 services refused, each once with its newest refusal. 2 of them are in the archive: counted here, not listed.', 'Page 1 of 3');
  const rows = rowsOf(s.html).slice(1).map(text);
  ok('the_services', JSON.stringify(rows) === JSON.stringify(['Sep 7, 2026 Oct 2, 2026 99213 The plan says this clinician was not approved (B7) $160.00 $72.00 Open the claim Work now',
    'Sep 7, 2026 Oct 2, 2026 99213 The plan says this clinician was not approved (B7) $160.00 $72.00 from its price list Open the claim On no list', "Sep 7, 2026 Oct 2, 2026 the whole claim The plan says this clinician was not approved (B7) $160.00 – Open the claim Can't be checked",
    'Sep 7, 2026 Oct 2, 2026 99213 The plan says this clinician was not approved (B7) $160.00 – Open the claim Put right later. Done', '– Oct 2, 2026 99213 The plan says this clinician was not approved (B7) $160.00 – Open the claim Put right later',
    'Sep 7, 2026 Oct 2, 2026 99213 The plan says this clinician was not approved (B7) $160.00 – Open the claim Paid by another insurer since',
    'Sep 7, 2026 Oct 2, 2026 99213 The plan says this clinician was not approved (B7) $160.00 – Open the claim Paid by another insurer since. Done']), rows.join('\n'));
  await s.row(1); await s.press('data-im="item"');
  ok('a_row_opens_its_claim_and_a_state_its_item', JSON.stringify(s.opened) === JSON.stringify([['claim', 'CB201'], ['item', 'f'.repeat(24)]]), JSON.stringify(s.opened));
  await s.press('data-im="page"', 'data-page="2"');
  ok('the_next_page', s.asked.pop() === `/api/insurers/signs/lines?sign=${id(1)}&page=2` && s.said.includes('Page 2 of 3'), s.asked);
  await s.press('data-im="back"'); await s.press('data-im="signlines"', id(2));
  has('the_visits_of_a_share', s.said, '6 services where patients pay 40% or more of the allowed amount.', 'Service day Code Charged Allowed Patient Claim Sep 7, 2026 99213 $160.00 $100.00 $50.00 Open the claim');

  // ---------------------------------------------------------------- where it put none right, and where it put some right
  const turned = site(answers({'/api/insurers/signs': Object.assign({}, SIGNS, {signs: SIGNS.signs.map(x => x.share ? x : Object.assign({}, x, {answered: x.answered ? 0 : 1}))})})); await turned.open(); await turned.press('data-im="signs"');
  has('what_each_state_means_the_other_way_round', turned.said, 'It happened in Jul 2026 or later, and nothing since says it was put right. Worth a call.', 'it refused these services 3 times or more and has not paid all of them since.',
    'The last time was before Jul 2026, and nothing since tells whether all of it was put right. Ask when you have the plan on the phone.');
  has('and_what_it_put_right', turned.said, 'The plan has put 1 of these 3 services right since, not the others. On the call', 'Put right later 0 none of them so far');

  // ---------------------------------------------------------------- nothing to show, and a part that failed
  const none = site(answers({'/api/insurers/signs': Object.assign({}, SIGNS, {signs: [], left: []})})); await none.open(); await none.press('data-im="signs"');
  has('no_sign', none.said, 'No sign of it: nothing here says that a plan has one of your clinicians wrong.'); hasNot('nothing_left_out', none.said, 'Left out');
  const broken = site(answers({'/api/insurers/signs': FAILED})); await broken.open(); await broken.press('data-im="signs"');
  has('a_part_that_failed_says_so', broken.said, FAILED.message); hasNot('and_claims_nothing', broken.said, 'No sign of it');

  // ---------------------------------------------------------------- the line on a plan's page
  const p = site(answers()), LINE = 'It may have a clinician wrong on its list: 8 services of Ash, Ada refused and unpaid, $1,270; 3 services of a clinician it does not name refused and unpaid, $600. See what to ask';
  await p.open(); await p.press('data-im="plan"', MAPLE); await p.wait();
  has('a_line_on_the_plans_page', p.said, LINE);
  ok('asked_once_for_each_answer', p.asked.filter(a => a.includes('/signs')).join() === `/api/insurers/signs?plan=${MAPLE}`, p.asked);
  p.ctx.imDraw(); await p.wait();
  ok('not_again_when_it_is_drawn_again', p.asked.filter(a => a.includes('/signs')).length === 1 && p.said.includes(LINE), p.asked);
  await p.press('data-im="signs"');
  has('the_signs_of_one_plan', p.said, 'Clinicians not set up at Aetna commercial PPO (MAPLE PPO)'); ok('their_address', p.asked.pop() === `/api/insurers/signs?plan=${MAPLE}`, p.asked);
  for(const [name, signs] of [['settled', [SIGNS.signs[4]]], ['long_ago', [SIGNS.signs[3]]], ['no', []]]){
    const q = site(answers({[`/api/insurers/signs?plan=${MAPLE}`]: Object.assign({}, ofPlan, {signs})})); await q.open(); await q.press('data-im="plan"', MAPLE); await q.wait();
    hasNot(`no_line_for_${name}_sign`, q.said, 'It may have'); has(`the_page_as_it_was_with_${name}_sign`, q.said, 'These are the prices this plan paid.');
  }
  // all of it paid by another insurer: the line says so, and asks for no money
  const paid = site(answers({[`/api/insurers/signs?plan=${MAPLE}`]: Object.assign({}, ofPlan, {signs: [sign({answered: 0, elsewhere: 9, unpaid: 0, unpaid_cents: 0, worth_lines: 0, worth_cents: 0, worth_own: 0})]})})); await paid.open(); await paid.press('data-im="plan"', MAPLE); await paid.wait();
  has('a_line_with_nothing_unpaid', paid.said, 'It may have a clinician wrong on its list: 9 services of Ash, Ada refused, none of them still unpaid. See what to ask');
  const four = site(answers({[`/api/insurers/signs?plan=${MAPLE}`]: Object.assign({}, ofPlan, {signs: [1, 2, 3, 4].map(n => n === 2 ? share({name: 'Two'}) : sign({name: 'N' + n}))})})); await four.open(); await four.press('data-im="plan"', MAPLE); await four.wait();
  has('three_of_them_named', four.said, 'refused and unpaid, $1,270; patients pay 40% or more on 6 of the services with Two; 8 services of N3', '; and 1 more. See'); hasNot('not_the_fourth', four.said, 'N4');
  const lost = site(answers({[`/api/insurers/signs?plan=${MAPLE}`]: {status: 500}})); await lost.open(); await lost.press('data-im="plan"', MAPLE); await lost.wait();
  has('a_line_that_could_not_be_read', lost.said, 'Whether this plan has a clinician wrong on its list could not be read just now.', 'The codes that make 90% of its money');
  for(const [name, leave] of [['the_lock', q => { q.run('pvForget()'); q.v.innerHTML = 'locked'; }], ['another_view', q => q.press('data-im="back"')]]){       // the answer comes after it
    let go; const q = site(answers({[`/api/insurers/signs?plan=${MAPLE}`]: () => new Promise(done => { go = () => done(ofPlan); })}));
    await q.open(); await q.press('data-im="plan"', MAPLE); await leave(q); q.run('var drawn = 0; { const draw = imDraw; imDraw = () => { drawn++; draw(); }; }');
    const was = q.html; go(); await q.wait();
    ok(`nothing_drawn_after_${name}`, q.html === was && !q.said.includes('It may have') && q.run('drawn') === 0, `${q.run('drawn')} times: ${q.said.slice(0, 300)}`);
  }

  // ---------------------------------------------------------------- every value of the server escaped
  const BAD = '<img src=x onerror=alert(1)>"\'&', bad = x => typeof x === 'string' ? BAD : Array.isArray(x) ? x.map(bad) : x && typeof x === 'object' ? Object.fromEntries(Object.entries(x).map(([k, y]) =>
    [k, ['sign_state', 'sign_kind', 'first_month', 'last_month', 'lately', 'service_date', 'payment_date', 'built_at', 'months', 'worth_from', 'ready'].includes(k) ? y : bad(y)])) : x;
  const evil = site(answers({'/api/insurers/signs': bad(SIGNS), [`/api/insurers/signs?plan=${MAPLE}`]: bad(ofPlan)})); await evil.open(); await evil.press('data-im="signs"');
  ok('escaped_on_the_page', !evil.html.includes('<img') && evil.said.includes(BAD), evil.html.match(/.{60}<img.{40}/));
  for(const [name, body] of [['services', LINES], ['visits', SHARED]]){ await evil.run('imGo')({view: 'signs/lines', sign: 'x'}); evil.run('state').im.now.data = bad(body); evil.run('state').im.now.error = ''; evil.ctx.imDraw();
    ok(`escaped_on_the_${name}`, !evil.html.includes('<img') && evil.said.includes(BAD), evil.html.slice(0, 900)); }
  for(const [name, body] of [['refusal', ofPlan], ['share', Object.assign({}, ofPlan, {signs: [share({})]})], ['failure', Object.assign({}, FAILED, {plan_id: MAPLE})]]){
    const q = site(answers({[`/api/insurers/signs?plan=${MAPLE}`]: Object.assign(bad(body), {failed: body.failed})})); await q.open(); await q.press('data-im="plan"', MAPLE); await q.wait();
    ok(`escaped_on_the_plans_page_${name}`, !q.html.includes('<img') && q.said.includes(BAD), q.html.match(/.{60}<img.{40}/) || q.said.slice(-600)); }
  finish();
})().catch(e => { console.log(JSON.stringify({checks: Object.keys(out).length, wrong: {threw: [false, e.stack.slice(0, 1500)]}})); process.exit(1); });
