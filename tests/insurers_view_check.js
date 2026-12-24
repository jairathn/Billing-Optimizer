// The Insurers page (remitwatch/static/insurers.js) drawn from tests/imap_answers.json, the answers of the invented practice
// of tests/imap_world.py: every view, every case with something missing, the sheet's half for the insurer and its file, and
// the lock. Run by tests/test_desk.py: node insurers_view_check.js <static dir>. Prints {checks: {name: [ok, detail]}, words}.
// With the word "layout" after the folder it draws the same views in Chromium, as wide as a laptop and a phone show them, and
// checks that nothing sticks out of the page and that no code is broken in two; that on a phone no table has to be pushed
// sideways and each figure stands under its column's own heading; and where the focus goes once the password is accepted.
// A folder named after "layout" gets a picture of each view, for a person's own look. Exit 1 when one check is wrong.
// Everything here is invented.
const fs = require('fs'), vm = require('vm'), path = require('path');
const dir = process.argv[2], read = f => fs.readFileSync(path.join(dir, f), 'utf8');
const cases = JSON.parse(fs.readFileSync(path.join(__dirname, 'imap_answers.json'), 'utf8'));
const out = {};
const ok = (name, cond, detail) => { out[name] = [!!cond, cond ? '' : String(detail == null ? '' : detail).slice(0, 1500)]; };
const has = (name, html, ...parts) => { const missing = parts.filter(p => !(p instanceof RegExp ? p.test(html) : html.includes(p))); ok(name, !missing.length, 'missing: ' + missing.join(' | ') + '\nin: ' + html); };
const hasNot = (name, html, ...parts) => { const there = parts.filter(p => p instanceof RegExp ? p.test(html) : html.includes(p)); ok(name, !there.length, 'there: ' + there.join(' | ')); };
const copy = x => JSON.parse(JSON.stringify(x));
const text = html => html.replace(/<[^>]*>/g, ' ').replace(/&nbsp;/g, ' ').replace(/&#39;/g, "'").replace(/&quot;/g, '"').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&').replace(/\s+/g, ' ').replace(/ ([.,:;)])/g, '$1').trim();
const rowsOf = html => (html.match(/<tr[\s>][\s\S]*?<\/tr>/g) || []);
// a request with its parameters in one order, so that only what is asked counts
const norm = a => { const [p, q] = a.split('?'); return p + '?' + [...new URLSearchParams(q || '')].map(x => x.join('=')).sort().join('&'); };

// The page's own scripts with a browser's few things around them. `answers`: {address: {status, body}}, or a function
function site(answers, meta){
  const grab = (src, re) => { const m = src.match(re); if(!m) throw new Error('not found: ' + re); return m[0]; };
  const index = read('index.html'), asked = [], opened = [], hist = [{state: null}];
  const listeners = {}, focusable = () => ({focus(){}, value: '', dataset: {}});
  const body = {classList: {set: new Set(), toggle(c, on){ on ? this.set.add(c) : this.set.delete(c); }, remove(c){ this.set.delete(c); }}, appendChild(){}};
  const ctx = {console, URLSearchParams, setTimeout, clearTimeout, state: {tab: 'insurers', meta: meta || {}},
    document: {activeElement: null, body, getElementById: () => null, createElement: () => ({click(){}, remove(){}})},
    history: {get state(){ return hist[hist.length - 1].state; }, replaceState(s){ hist[hist.length - 1] = {state: s}; }, pushState(s){ hist.push({state: s}); },
      back(){ this.go(-1); }, go(n){ hist.splice(n); (listeners.popstate || []).forEach(f => f({state: hist[hist.length - 1].state})); }},
    openDetail: id => { opened.push(['item', id]); }, openClaim: id => { opened.push(['claim', id]); }, render: () => { ctx.renders = (ctx.renders || 0) + 1; },
    fetch: async (address, opts) => {
      asked.push([address, (opts || {}).headers || {}]);
      const a = await (typeof answers === 'function' ? answers(address, opts) : (Object.entries(answers).find(([k]) => norm(k) === norm(address)) || [])[1]);
      if(!a) return {ok: false, status: 404, json: async () => ({detail: 'not in the test: ' + address})};
      return {ok: a.status === 200, status: a.status, json: async () => copy(a.body)};
    }};
  ctx.window = Object.assign(ctx, {phone: false, matchMedia: q => ({matches: /640/.test(q) && ctx.phone}), addEventListener: (k, f) => { (listeners[k] = listeners[k] || []).push(f); },
    getSelection: () => '', scrollTo(x, y){ ctx.scrolled = y; }, scrollY: 0, print(){ ctx.printed = [...body.classList.set]; (listeners.afterprint || []).splice(0).forEach(f => f()); }});
  vm.createContext(ctx);
  const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const plansOf = [^\n]*\n/, /const esc = [^\n]*\n/, /async function api\(path, opts\)\{[\s\S]*?return r\.json\(\); \}/, /function qs\(o\)[^\n]*\n/].map(re => grab(index, re)).join('\n');
  for(const src of [helpers, 'const palette = [];', read('providers.js'), read('insurers.js')]) vm.runInContext(src, ctx);
  const form = {'#pvUnlock': focusable(), '#pvKey': focusable()};
  const v = {innerHTML: '', isConnected: true, classList: {add(){}, remove(){}}, addEventListener(){}, contains: () => false, querySelectorAll: () => [],
    querySelector: s => s === '#imRows' ? {set outerHTML(h){ v.innerHTML = v.innerHTML.replace(/<div id="imRows">[\s\S]*?(?=<div class="im-folds">)/, () => h); }} : form[s] || focusable()};
  // presses the first button whose tag fits, as a click would; `change` picks in a box
  const data = tag => Object.fromEntries([...tag.matchAll(/ data-([a-z]+)="([^"]*)"/g)].map(m => [m[1], m[2].replace(/&#39;/g, "'").replace(/&quot;/g, '"').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&')]));
  const press = async (...parts) => {
    const tag = (v.innerHTML.match(/<button[^>]*>/g) || []).find(t => parts.every(p => t.includes(p)));
    if(!tag) throw new Error('no button with ' + parts.join(' ') + ' in ' + text(v.innerHTML).slice(0, 600));
    const b = {tagName: 'BUTTON', disabled: / disabled/.test(tag), dataset: data(tag), closest: s => s === '[data-im]' ? b : null};
    await v.onclick({target: b});
    await new Promise(done => setTimeout(done, 0));       // the way back is the browser's own: its answer is not waited for
  };
  const change = async (im, value, more) => { const b = {dataset: Object.assign({im}, more), value, closest: s => s === '[data-im]' ? b : null}; await v.onchange({target: b}); };
  const type = async (value, enter) => { v.oninput({target: {dataset: {im: 'find'}, value}}); if(enter) await v.onsubmit({preventDefault(){}}); };
  const run = code => vm.runInContext(code, ctx);
  return {ctx, v, hist, asked, opened, press, change, type, run, fire: k => (listeners[k] || []).forEach(f => f({})), open: () => ctx.insurersTab(v), get html(){ return v.innerHTML; }, get said(){ return text(v.innerHTML); }};
}
const all = Object.fromEntries(Object.values(cases).filter(c => c.state === 'built').map(c => [c.request, {status: c.status, body: c.body}]));
const only = (name, edit) => { const b = copy(cases[name].body); if(edit) edit(b); return {[cases[name].request]: {status: cases[name].status, body: b}}; };
const MAPLE = '8ff98891897e', UNITED = '8e1a039f5c91', CIGNA = '8c2278da940d', AETNA = '495206831311';

function finish(words){
  const wrong = Object.entries(out).filter(([, r]) => !r[0]);
  console.log(JSON.stringify({checks: Object.keys(out).length, wrong: Object.fromEntries(wrong), words}));
  process.exit(wrong.length ? 1 : 0);
}

// The views in a browser. A box that scrolls by itself may hold more than fits; anything else has to end where the page does
async function layout(){
  const browser = await require('playwright').chromium.launch(), s = site(Object.assign({}, all, only('code', b => {
    Object.assign(b.rows[1], {price_from: 'few', price_cents: 3000, price_lines: 8, price_share: 0.5});
    Object.assign(b.rows[2], {price_from: 'differ', price_cents: null, amounts: {n: 5, middle_from_cents: 7000, middle_to_cents: 7500,
      rows: [[7000, 11], [7500, 5], [7600, 3]].map(([per_cents, lines]) => ({per_cents, lines}))}}); })));
  let tables = 0;
  const draw = async name => {
    for(const [screen, wide, tall, room] of [['laptop', 1280, 900, '984px'], ['phone', 390, 844, 'auto']]){
      const p = await browser.newPage({viewport: {width: wide, height: tall}});
      await p.setContent(`<!doctype html><html><head><meta name="viewport" content="width=device-width"><style>${read('rw.css')}</style></head><body><main id="view" style="margin:0;max-width:none"><div style="width:${room}">${s.html}</div></main></body></html>`);
      const seen = await p.evaluate(phone => {
        document.querySelectorAll('#view details').forEach(d => { d.open = true; });       // what a fold holds has to fit as well
        const page = document.querySelector('#view > div').getBoundingClientRect(), scrolls = e => { for(; e.id !== 'view'; e = e.parentElement) if(/auto|scroll/.test(getComputedStyle(e).overflowX)) return true; return false; };
        const lines = e => { const r = document.createRange(); r.selectNodeContents(e); return new Set([...r.getClientRects()].map(x => Math.round(x.top))).size; };
        const drawn = [...document.querySelectorAll('#view > div *')].filter(e => e.getClientRects().length && !e.closest('.sr-only'));
        return {out: drawn.filter(e => e.getBoundingClientRect().right > page.right + 1 && !scrolls(e)).map(e => e.tagName + '.' + e.className + ': ' + e.textContent.slice(0, 80)).slice(0, 5),
          codes: drawn.filter(e => e.matches('.im-code')).length, broken: drawn.filter(e => e.matches('.im-code') && lines(e) > 1).map(e => e.textContent),
          // a phone: what has to be pushed sideways to be read, and the cells of the small tables that do not say what they are
          pushed: phone ? [document.documentElement, ...document.querySelectorAll('#view *')].filter(e => e.scrollWidth > e.clientWidth + 1 && (e.matches('html') || /auto|scroll/.test(getComputedStyle(e).overflowX)))
            .map(e => `${e.tagName}.${e.className}: ${e.scrollWidth} in ${e.clientWidth}: ${e.textContent.slice(0, 60)}`) : [],
          tables: document.querySelectorAll('#view .scroll table').length,
          unsaid: phone ? [...document.querySelectorAll('#view .scroll table')].flatMap(t => { const heads = [...t.tHead.rows[0].cells];
            return [...t.tBodies[0].rows].flatMap(r => [...r.cells].slice(1).filter((c, i) => { const over = getComputedStyle(c, '::before');
              if(!c.textContent) return c.getClientRects().length;                          // a heading over nothing: a cell with nothing in it is not drawn
              if(heads[i + 1].querySelector('.sr-only')) return over.content !== 'none';     // a heading that only a screen reader hears
              return over.content !== JSON.stringify(heads[i + 1].textContent) || over.display !== 'block' || lines(c) > 6; }))
              .map(c => c.dataset.label + ': ' + c.textContent.slice(0, 60)); }).slice(0, 5) : [],
          cards: [...document.querySelectorAll('#view .scroll table')].filter(t => (getComputedStyle(t).display === 'block') !== phone || (t.tHead.getClientRects().length > 0) === phone).length,
          // a card is named by its first cell: all across it, and the only one that stands out
          unnamed: phone ? [...document.querySelectorAll('#view .scroll tbody tr:not(.im-all)')].filter(r => { const [a, b] = r.cells, w = e => Number(getComputedStyle(e).fontWeight);
            return a.getBoundingClientRect().width < r.getBoundingClientRect().width - 1 || w(a) <= w(b); }).map(r => r.textContent.slice(0, 60)).slice(0, 5) : []};
      }, screen === 'phone');
      await p.emulateMedia({media: 'print'});        // paper is wide enough for a table, whatever it is printed from
      seen.paper = await p.evaluate(() => [...document.querySelectorAll('#view .scroll table')].filter(t => getComputedStyle(t).display !== 'table').length);
      await p.emulateMedia({media: null});
      if(process.argv[4]) await p.screenshot({path: path.join(process.argv[4], `${name}-${screen}.png`), fullPage: true});
      // a card holds whatever a practice writes in it: a long name of an office, a word without an end
      if(screen === 'phone') seen.burst = await p.evaluate(() => { const cells = [...document.querySelectorAll('#view .scroll tbody td')].filter(c => c.textContent && !c.querySelector('button'));
        cells.forEach(c => { c.textContent = 'Invented Skin and Surgery Center of the Northern Counties ' + 'x'.repeat(70); });
        return cells.filter(c => c.scrollWidth > c.clientWidth + 1 || c.getBoundingClientRect().right > c.parentElement.getBoundingClientRect().right + 1).map(c => `${c.closest('table').className}, cell ${c.cellIndex}`).slice(0, 5); });
      ok(`${name}_on_a_${screen}`, !seen.out.length && !seen.broken.length && !seen.pushed.length && !seen.unsaid.length && !seen.cards && !seen.paper && !seen.unnamed.length && !(seen.burst || []).length, JSON.stringify(seen));
      tables += seen.tables;
      if(name === 'plan') ok(`its_codes_are_seen_on_a_${screen}`, seen.codes > 8, seen.codes);
      await p.close();
    }
  };
  await s.open(); await draw('list');
  await s.press('data-im="plan"', MAPLE); await s.press('data-im="all"'); await draw('plan');
  await s.press('data-im="items"'); await s.press('data-im="who"', 'data-code="99213"'); await draw('who_is_paid_what');
  await s.press('data-im="lines"', 'data-who="1000000011"', 'data-office="Office B"'); await draw('lines');
  await s.press('data-im="back"'); await s.press('data-im="code"'); await draw('code');
  const m = s; await m.ctx.imGo({view: 'sheet', plan: MAPLE}); await draw('sheet');
  ok('the_small_tables_are_drawn', tables > 20, tables);
  // under a price many plans share: how many of them are shown is as small as their names
  const names = await browser.newPage();
  await names.setContent(`<!doctype html><style>${read('rw.css')}</style><main id="view">${m.run("imNames(Array.from({length: 9}, (_, i) => ({plan_id: 'p' + i, name: 'Plan ' + i})), {})")}</main>`);
  const sizes = await names.evaluate(() => [...document.querySelectorAll('.im-plans > *, .im-plans .sub button')].map(e => getComputedStyle(e).fontSize));
  ok('how_many_are_shown_is_as_small_as_the_names', sizes.length === 7 && new Set(sizes).size === 1, sizes.join());
  await names.close();
  // the Ask box over the page: each first question is whole inside its button
  for(const [screen, wide, tall] of [['laptop', 1280, 900], ['phone', 390, 844]]) for(const tab of ['insurers', 'today']){
    const p = await browser.newPage({viewport: {width: wide, height: tall}});
    await p.route('**/*', r => r.fulfill(r.request().url().includes('/api/chat/status') ? {json: {on: true}} : {contentType: 'text/html',
      body: `<!doctype html><html><head><meta name="viewport" content="width=device-width"><style>${read('rw.css')}</style></head><body><script>${read('chat.js')}</script></body></html>`}));
    await p.goto('http://site.invalid/#' + tab);
    await p.click('.rw-ask-btn');
    const seen = await p.evaluate(() => { const own = document.querySelector('.rw-ask-panel').getBoundingClientRect(), all = [...document.querySelectorAll('.rw-ask-first')];
      return {n: all.length, out: all.filter(b => { const r = document.createRange(); r.selectNodeContents(b); const t = r.getBoundingClientRect(), box = b.getBoundingClientRect();
        return t.right > box.right || t.bottom > box.bottom || box.right > own.right; }).map(b => b.textContent)}; });
    ok(`first_questions_of_${tab}_on_a_${screen}`, seen.n === 4 && !seen.out.length, JSON.stringify(seen));
    await p.close();
  }
  await lands(browser);
  await browser.close();
}

// The whole site, with the owner's pages locked. A right password takes its box away, and the focus was left on nothing: it goes
// to the title of the page it opened, but not away from a reader who has gone on to something else by then
async function lands(browser){
  for(const [name, tab, title] of [['insurers', 'insurers', 'Insurers'], ['providers', 'providers', 'Providers'], ['calculator', 'calculator', 'Collections calculator'], ['gone_on', 'insurers', '']]){
    const p = await browser.newPage(), thrown = [], held = [];
    p.on('pageerror', e => thrown.push(e.message));
    await p.route('**/*', async r => {
      const u = new URL(r.request().url()), at = u.pathname, json = (body, status) => r.fulfill({status: status || 200, json: body});
      if(u.hostname !== 'site.invalid') return r.abort();       // (the chart library: nothing here draws a chart)
      if(at === '/' || at.startsWith('/static/')){ const f = at === '/' ? 'index.html' : at.slice(8);
        return r.fulfill({contentType: {js: 'text/javascript', css: 'text/css', html: 'text/html'}[f.split('.').pop()] || 'application/octet-stream', body: fs.readFileSync(path.join(dir, f))}); }
      if(at === '/api/meta') return json({providers: {locked: true}});
      if(at === '/api/activity/unlock') return Object.values(r.request().headers()).includes('invented owner words') ? json({ok: true}) : json({detail: "That is not the owner's password."}, 403);
      if(at.startsWith('/api/activity/')) return json({ready: false, message: 'No figures in this test.'});
      const a = (Object.entries(all).find(([k]) => norm(k) === norm(at + u.search)) || [])[1];
      if(a && name === 'gone_on') await new Promise(go => held.push(go));
      return a ? json(a.body, a.status) : json({detail: 'not in the test'}, 404);
    });
    await p.goto('http://site.invalid/#' + tab); await p.waitForSelector('#pvKey');
    const on = () => p.evaluate(() => { const e = document.activeElement; return e.id || (!e.closest('#view') ? e.tagName : e.textContent + (getComputedStyle(e).outlineStyle === 'none' ? '' : ', in a ring')); });
    await p.fill('#pvKey', 'something else'); await p.press('#pvKey', 'Enter'); await p.waitForSelector('.pv-unlock .sev-medium');
    const again = await on();
    await p.fill('#pvKey', 'invented owner words'); await p.press('#pvKey', 'Enter'); await p.waitForSelector('#pvKey', {state: 'detached'});
    let early = name;
    if(name === 'gone_on'){ await p.waitForSelector('.loading-line'); early = await on(); await p.focus('#claimFind'); while(!held.length) await p.waitForTimeout(20); held.forEach(go => go()); await p.waitForSelector('.im-t'); }
    await p.waitForTimeout(400);
    const now = await on();
    ok(`the_focus_after_the_password_${name}`, again === 'pvKey' && now === (title || 'claimFind') && (name !== 'gone_on' || early === 'Insurers') && !thrown.length, JSON.stringify({again, early, now, thrown}));
    await p.close();
  }
}

(async () => {
  if(process.argv[3] === 'layout'){ await layout(); return finish(); }
  // Paper takes the meeting sheet alone: any other view can point at a clinician or at a few patients, and says one sentence
  const PAPER = 'What is on this screen can point at one clinician or at a few patients, so it does not print. To print prices, open a plan and press Meeting sheet.';
  const paper = html => text(html.replace(/^<div class="secs im-page no-print">[\s\S]*<\/div>(?=<p class="im-on-paper">)/, ''));

  // ---------------------------------------------------------------- the list
  const s = site(all);
  await s.open();
  has('list_head', s.said, 'Insurers What each plan pays you, read from its own remittances. Payments of Dec 2025 to Nov 2026.', 'Figures of Dec 11');
  has('list_lead', s.said, 'Start with Aetna\'s commercial plans On the services you bill them, they pay 81% of Medicare\'s fee, or of your own average charge where that is lower. At Medicare\'s fee the same services would allow about $4,210 more a year: about $3,330 from the insurer, the rest from patients. The largest part is Aetna commercial PPO (MAPLE PPO): about $2,620. This is a contract question. None of it can be appealed. Open Aetna commercial PPO (MAPLE PPO)');
  ok('list_never_prints', paper(s.html) === PAPER, paper(s.html));
  ok('list_one_filled_button', (s.html.match(/class="[^"]*\bprimary\b/g) || []).length === 1, s.html.match(/class="[^"]*\bprimary\b/g));
  has('list_heads', s.said, 'Insurer and plan Allowed, 12 months Of your money Of Medicare\'s fee Of your other insurers Since last year A year at Medicare\'s fee Short payments still open');
  const rows = rowsOf(s.html), row = re => rows.find(r => re.test(r)) || '';
  const cells = r => (r.match(/<td class="num im-wide">[\s\S]*?<\/td>/g) || []).map(text);
  ok('list_insurer_sum', JSON.stringify(cells(row(/<b>Aetna<\/b>/))) === JSON.stringify(['$21,142', '37%', '82%', '89%', '–', '+$4,212', '2, $29']), cells(row(/<b>Aetna<\/b>/)));
  ok('list_plan_under_it', JSON.stringify(cells(row(/>Commercial PPO \(MAPLE PPO\)</))) === JSON.stringify(['$14,738', '26%', '83%', '89%', '–', '+$2,625', '2, $29']), cells(row(/>Commercial PPO \(MAPLE PPO\)</)));
  ok('list_an_only_plan_is_one_row', rows.filter(r => /UnitedHealth/.test(r)).length === 1 && /data-plan="8e1a039f5c91"/.test(row(/UnitedHealth/)) && /data-im="sheet"/.test(row(/UnitedHealth/)), rows.filter(r => /UnitedHealth/.test(r)));
  has('list_no_allowed_amounts', text(row(/UMWA/)), 'Its remittances give no allowed amount, so its prices cannot be read', '$616 paid');
  has('list_small_plans', text(row(/Small plans of Cigna/)), '2 plans too small to show alone');
  ok('list_note_said_once', (s.html.match(/Its remittances give no allowed amount/g) || []).length === 1, 'twice');
  ok('list_together', JSON.stringify(cells(row(/<b>Together<\/b>/))) === JSON.stringify(['$51,334', '89%', '–', '–', '–', '+$7,803', '2, $29']), cells(row(/<b>Together<\/b>/)));
  has('list_together_words', s.said, 'No practice gets all of this. Use it to choose where to start.');
  has('list_folds', s.said, 'No payment from Dec 2025 to Nov 2026 (1 plan)', 'Pays second (what second insurers paid)', 'Every line accounted for', 'How these figures are worked out', 'What the remittances cannot tell');
  has('list_accounting', s.said, 'Paid at its full price 842 $52,089.38 737 $57,093.84 yes', 'Denied, or nothing paid 2 $0.00 2 $0.00 no', 'Every line 884 $53,039.78', '2 of these lines are in plans too small to name ($128.00 paid)', 'Not counted twice: 1 line ($64.00 paid)');
  hasNot('no_claim_beyond_its_lines', s.said, 'On no line');
  for(const [n, cents, says] of [[1, 2500, '1 claim was paid another amount than its lines add up to. In all, $25.00 was paid at the claims themselves.'],
      [3, -120000, '3 claims were paid another amount than their lines add up to. In all, $1,200.00 was taken off at the claims themselves.']]){
    const more = site(only('list', b => { b.accounting.claims_beyond_n = n; b.accounting.claims_beyond_cents = cents; }));
    await more.open();
    has(`claims_beyond_their_lines_${n}`, more.said, `On no line: ${says} With the lines, that is all the claims were paid. Money an insurer adds or takes on a check, outside its claims, is not counted here.`);
  }
  has('help_how', s.said, "A price is what the insurer allows for one unit of a code: its own part plus the patient's. We read it on payments at full price only: the insurer paying first, the first procedure of the day, no modifier that changes the price. Physicians are kept apart from PAs and NPs, and the office from a surgery center or hospital. A price is compared only when at least 5 payments back it and at least 60% of them are the same amount. The page says so where there are fewer than 20. 'Of Medicare's fee' weighs each code by what this plan allowed on it in the months shown. What another price would bring is what those same services would allow at it, less what they allow at the prices now. Codes where this plan pays more are taken off. No code is compared with more than your own average charge for it, because no insurer pays more than you charge. It is a measure of the months shown, not a promise about next year. The Providers tab counts by the day of the visit; this page counts by the month of payment, so their totals differ.");
  has('help_cannot', s.said, "The name of a network, unless the plan's own name says it. Whether a clinician is in the network. What your contract says: these are the prices the insurer paid, not the prices it agreed to. When a contract starts, ends or renews. Who owns the price when a company only handles claims for an employer: the network it rents may set it. Two price lists at one insurer mean two sets of prices, and nothing more.");

  // sorting: a first press on a percent or a change puts the lowest on top, and a row with no figure is last either way
  const order2 = p => rowsOf(p.html).map(r => (r.match(/<td class="im-name">(?:<b>|<button[^>]*>)([^<]*)/) || [])[1]).filter(Boolean);
  const order = () => rowsOf(s.html).map(r => (r.match(/<td class="im-name">(?:<b>|<button[^>]*>)([^<]*)/) || [])[1]).filter(Boolean);
  await s.press('data-im="sort"', 'data-k="pct"');
  ok('sort_lowest_first', order()[0] === 'Aetna' && order()[1] === 'Commercial PPO (CEDAR PPO)' && order().slice(-2)[0] === 'UMWA Health &amp; Retirement Funds commercial PPO' && order().slice(-1)[0] === 'Together', order());
  has('sort_says_so', s.html, /<th scope="col" class="num" aria-sort="ascending"><button type="button" class="im-h" data-im="sort" data-k="pct">/);
  await s.press('data-im="sort"', 'data-k="pct"');
  ok('sort_again_turns_it', order()[0] === 'Aetna' && order()[1] === 'Medicare Advantage' && order().slice(-2)[0] === 'UMWA Health &amp; Retirement Funds commercial PPO' && /aria-sort="descending"/.test(s.html), order());
  // the plan with the price cut is on top even where the insurer's other plans hide it
  const cut = site(only('list', b => { const c = b.insurers.find(i => i.name === 'Cigna'); c.change = 0.01; c.plans[2].change = -0.08; }));
  await cut.open(); await cut.press('data-im="sort"', 'data-k="change"');
  has('sort_price_cuts_on_top', text(rowsOf(cut.html)[2]), 'Commercial EPO', '-8%');

  // an insurer of many plans shows its first five, by the column the list is sorted by, and all of them when asked
  const fifty = site(only('list', b => { const a = b.insurers.find(i => i.name === 'Aetna'), one = a.plans[0];
    a.plans = Array.from({length: 48}, (_, i) => Object.assign(copy(one), {plan_id: 'plan' + i, name: `Aetna plan ${i + 1}.`, year_allowed_cents: 480000 - 10000 * i, pct: 0.5 + i / 100})); }));
  await fifty.open();
  const plans = () => rowsOf(fifty.html).filter(r => /data-plan="plan\d+"/.test(r) && /class="im-plan/.test(r)).map(r => text(r).match(/Plan (\d+)\./)[1]).join(' ');
  ok('many_plans_begin_with_five', plans() === '1 2 3 4 5' && /5 of 48 shown Show all 48/.test(fifty.said), plans() + ' ' + fifty.said.slice(0, 900));
  ok('few_plans_are_all_there', rowsOf(fifty.html).length < 45 && !/3 of 3 shown/.test(fifty.said), rowsOf(fifty.html).length);
  await fifty.press('data-im="sort"', 'data-k="pct"'); await fifty.press('data-im="sort"', 'data-k="pct"');
  ok('many_plans_by_the_column_sorted', plans() === '48 47 46 45 44', plans());
  await fifty.press('data-im="plans"', `data-of="${AETNA}"`);
  ok('many_plans_all_shown', plans().split(' ').length === 48 && /48 plans shown Show the first 5/.test(fifty.said), fifty.said.slice(0, 900));
  await fifty.press('data-im="plan"', 'plan20'); await fifty.press('data-im="back"');
  ok('many_plans_still_all_there_after_the_way_back', plans().split(' ').length === 48, plans());
  await fifty.press('data-im="plans"', AETNA);
  ok('many_plans_five_again', plans() === '48 47 46 45 44', plans());
  await fifty.type('plan 7');
  ok('many_plans_a_search_finds_every_one', order2(fifty).length === 1, order2(fifty));

  // a price list of many plans at one code: its first five plans, and all of them when asked
  const list40 = site(Object.assign({}, all, only('code', b => { const r = b.rows.find(x => x.plans.length === 3); r.plans = Array.from({length: 40}, (_, i) => ({plan_id: 'plan' + i, name: `Cigna plan ${i + 1}.`})); })));
  await list40.open(); await list40.ctx.imGo({view: 'code', code: '99213', place: 'office', clinician: 'physician', part: '', sort: {k: 'price', dir: 1}});
  const named40 = () => (list40.html.match(/data-plan="plan\d+"/g) || []).length;
  ok('code_many_plans_begin_with_five', named40() === 5 && /Cigna plan 5\. ?5 of 40 shown Show all 40/.test(list40.said), named40() + ' ' + list40.said.slice(0, 1200));
  await list40.press('data-im="plans"', 'plan0');
  ok('code_many_plans_all_shown', named40() === 40 && /40 plans shown Show the first 5/.test(list40.said), named40());

  // find: the plans whose name fits, as it is typed; a code opens what every insurer pays for it
  await s.type('birch');
  ok('find_a_plan', JSON.stringify(order()) === JSON.stringify(['Aetna commercial PPO (BIRCH PPO)']), order());
  await s.type('nobody');
  has('find_nothing', s.said, 'No plan shown here has that in its name. Type a code, such as 99213, to see what every insurer pays for it.');
  await s.type('99215', true);
  has('find_a_code', s.said, '99215 at every insurer', 'No insurer has paid you for 99215 billed this way.', "Medicare's published fee in 2026: $182.08 in IN, $181.60 in KY.");
  has('back_is_named', s.html, /data-im="back">‹ All insurers</);
  await s.press('data-im="back"');
  has('back_to_the_whole_list', s.said, 'Start with Aetna\'s commercial plans', 'UnitedHealth commercial PPO', 'Together');

  // the other comparisons: the headings and the lead always name the one chosen, and the plan's page keeps it
  const o = site(all);
  await o.open(); await o.change('against', 'others');
  has('others_heads', o.said, 'Of your money Of your other insurers Since last year A year at the middle of your other insurers Short payments');
  has('others_lead', o.said, 'they pay 89% of what the middle of your other insurers pays. At the middle of your other insurers the same services would allow about $1,860 more a year');
  const p2 = site(all);
  await p2.open(); await p2.change('against', 'plan');
  ok('a_plan_to_compare_with_is_picked_first', p2.asked.length === 1 && /Pick a plan/.test(p2.html), p2.asked);
  p2.ctx.state.im.cmp.with = CIGNA; await p2.press('data-im="plan"', UNITED);
  ok('the_comparison_goes_along', norm(p2.asked[1][0]) === norm(cases.plan_against_plan.request), p2.asked);
  has('plan_against_plan', p2.said, 'Of the prices of Cigna commercial PPO 95%', 'A year at the prices of Cigna commercial PPO +$348', '96% of $112.00');
  const at110 = site(a => ({status: 200, body: Object.assign(copy(cases.list.body), {against: {kind: 'medicare', pct: 1.1, plan_id: null, words: "110% of Medicare's fee"}})}));
  await at110.open(); await at110.change('pct', '110');
  has('at_110_percent', at110.said, "they pay 81% of what 110% of Medicare's fee would be, or of your own average charge where that is lower. At 110% of Medicare's fee the same services", "A year at 110% of Medicare's fee");
  ok('at_110_percent_asked', at110.asked[1][0] === '/api/insurers?pct=110', at110.asked[1]);
  await at110.change('pct', '9'); await at110.change('pct', '900'); await at110.change('pct', '');
  ok('a_percent_stays_in_its_range', JSON.stringify(at110.asked.slice(2).map(a => a[0])) === JSON.stringify(['/api/insurers?pct=50', '/api/insurers?pct=300', '/api/insurers']), at110.asked);

  // prices the government sets: a percent of Medicare's fee, no gain and no sheet
  const g = site(all);
  await g.open(); await g.change('show', 'government');
  const gov = rowsOf(g.html);
  has('government', text(gov.join('')), 'Set by the government', "Its contract seldom goes above the state's list");
  const ky = gov.find(r => />KY \(CGS J15\) Part B</.test(r)) || '';
  ok('government_no_gain', JSON.stringify(cells(ky)) === JSON.stringify(['$3,312', '6%', '100%', '–', '–', '–', '0']) && !/data-im="sheet"/.test(gov.find(r => /<b>Medicare<\/b>/.test(r))), cells(ky));
  hasNot('government_no_sum_to_wish_for', g.said, 'No practice gets all of this');

  // ---------------------------------------------------------------- one plan
  await s.press('data-im="plan"', MAPLE);
  has('plan_head', s.said, 'Aetna commercial PPO (MAPLE PPO) Paid under the name AETNA. Payments of Dec 2025 to Nov 2026. Meeting sheet', 'Its price list is shared with 2 other plans: see them Aetna commercial PPO (CEDAR PPO) Aetna commercial PPO (BIRCH PPO)');
  ok('plan_never_prints', paper(s.html) === PAPER, paper(s.html));
  has('plan_figures', s.said, "Allowed, 12 months $14,738 26% of your money Of Medicare's fee 83% read on 88% of its services; 1 price compared with your own charge, which is lower Of your other insurers 89% the middle of 5 Since last year – Patients 40 A year at Medicare's fee +$2,625 below it +$2,756, above it -$131");
  has('plan_short_payments', s.said, 'Short payments still open: 2, worth $29. These can be appealed, and they are not part of the figure above. 1 more waits for an answer. See them');
  has('plan_spread', s.said, "Its prices run from 73% to 106% of Medicare's fee, code by code.");
  has('plan_most_money', s.said, 'The codes that make 90% of its money: 7 of 9', 'Show all 9');
  has('plan_heads', s.said, "Code Service Where Clinician Units Price now Medicare 2026 Of Medicare's fee Other insurers Since 2025 A year at Medicare's fee");
  const code = (re, h) => text(rowsOf(h || s.html).find(r => re.test(r)) || '').replace(/^\S+ .*? (?=(Established|Excisions|Destruction|Pathology|Drugs)[^$]*? Office (Physician|PA or NP|Any|Clinician not named) \d)/, '');
  has('plan_row', code(/data-code="99214"/), 'Established patient visits Office Physician 35 $100.00 $127.97 78% $112.00 +5% +$979');
  has('plan_row_pa', code(/data-code="99213"[^>]*data-clinician="pa_np"/), 'Established patient visits Office PA or NP 21 $61.20 $76.09 80% $68.00 – +$313');
  has('plan_row_own_charge', code(/data-code="17000"/), 'Compared with your own charge, which is lower: raise your fee first', '75% of your own charge, $60.00');
  // on a phone's card as in the table: held to the practice's own charge, the percent is of that charge and not of Medicare's fee
  const card = re => text((rowsOf(s.html).find(r => re.test(r)) || '').split('<div class="im-card">')[1].split('</td>')[0]);
  ok('card_own_charge', card(/data-code="17000"/) === "Destruction, premalignant Office, Physician Compared with your own charge, which is lower: raise your fee first $45.00, Medicare $61.33 75% of your own charge, $60.00 20 units +$300 a year at Medicare's fee", card(/data-code="17000"/));
  has('plan_row_pays_more', code(/data-code="17110"/), '106%', '-$132');
  has('plan_row_no_one_price', code(/data-code="11305"/), 'no one price: $70.00 on 12 lines, $80.00 on 10');
  hasNot('plan_most_money_only', s.html, 'data-code="11200"');
  has('plan_contract', s.said, "These are the prices this plan paid. Your contract's own fees are not on file, so this page cannot say whether it paid what it agreed to. Ask the insurer for the fee schedule of your contract.");
  hasNot('plan_names_no_law', s.said, /\blaw\b/i, 'Kentucky', 'KRS');
  has('plan_questions', s.said, 'Contract questions on its price list (1) These add up every year on file. The figure above is one year.', 'Aetna pays 99213 at 80% of Medicare (2026, physician, 71 lines)', '$1,243.92');
  has('plan_apart', s.said, 'Drugs, skin substitutes and radiation (kept apart, $88 of the $14,738)');
  has('plan_changes', s.said, 'What changed since last year', '$95.00 $100.00 +5% +9% $3,480');
  await s.press('data-im="all"');
  has('plan_all_rows', code(/data-code="11200"/), 'Office Physician 6 $75.00 on 6 payments only');
  has('plan_too_few', code(/data-clinician="unnamed"/), 'Office Clinician not named 2 too few payments');
  hasNot('plan_items_wait', s.html, 'data-id="25c29f7f1558e957785c9c9e"');
  await s.press('data-im="items"');
  has('plan_items', s.html, 'data-id="25c29f7f1558e957785c9c9e"');
  has('plan_items_said', s.said, '99213 allowed $57.60 vs usual $72.00 (Aetna) Work now May 9, 2027 in 148 days $14.40', 'Waiting for an answer');
  const lots = site(only('plan', b => { b.items = Array.from({length: 39}, (_, i) => Object.assign(copy(b.items[0]), {finding_id: 'item' + (i + 1) + '.'})); }));
  await lots.open(); await lots.ctx.imGo({view: 'plan', plan: MAPLE, sort: {k: 'gain', dir: -1}}); await lots.press('data-im="items"');
  ok('many_items_begin_with_the_largest', /item25\./.test(lots.html) && !/item26\./.test(lots.html) && /Show all 39/.test(lots.said), lots.said.slice(0, 300));
  await lots.press('data-im="allitems"');
  has('many_items_all', lots.html, 'item39.');
  const alert = site(only('plan', b => { b.cut = {alert_id: 'a1', title: 'Aetna allows less for 99213'}; b.spread = {codes: 6, flat: 0.92, low: 0.9, high: 0.94, year: '2025'}; Object.assign(b.plan, {change: 0.029, medicare_change: 0.082, at_charge_n: 0}); }));
  await alert.open(); await alert.ctx.imGo({view: 'plan', plan: MAPLE, sort: {k: 'gain', dir: -1}});
  has('plan_rate_cut', alert.said, 'An alert is open for this insurer: Aetna allows less for 99213. The alert compares the last 60 days with the months before. This table compares two years.');
  has('plan_flat', alert.said, "It pays a flat 92% of Medicare's 2025 fee.");
  has('plan_changed_and_none_at_the_own_charge', alert.said, "83% read on 88% of its services Of your other insurers 89% the middle of 5 Since last year +3% Medicare's fee: +8% Patients 40");
  const near = site(only('plan', b => { b.rows[0].price_cents = 9600; b.rows[1].price_from = 'list'; b.rows[2].price_year = '2025'; b.rows[4].medicare_from = 'paid';
    b.rows.find(r => r.price_from === 'differ').amounts = {n: 8, middle_from_cents: 6110, middle_to_cents: 7400, rows: [6110, 7400, 7000, 6900].map((c, i) => ({per_cents: c, lines: 9 - i, from: '2026-01', to: '2026-10'}))}; }));
  await near.open(); await near.ctx.imGo({view: 'plan', plan: MAPLE, sort: {k: 'gain', dir: -1}});
  has('plan_price_notes', near.said, '4% under the price list it shares', 'from the price list it shares', 'its 2025 price', 'what Medicare paid you', 'no one price: $61.10 on 9 lines, $74.00 on 8, $70.00 on 7, and 5 other amounts. Half of the lines are between $61.10 and $74.00');

  // a price that moved inside the year: since when, and what it was before. Nothing calls it the insurer's new price
  {
    const moving = site(Object.assign({}, all, only('plan_moved'))), movedRow = () => rowsOf(moving.html).find(r => /data-code="11102"/.test(r));
    await moving.open(); await moving.press('data-im="plan"', cases.plan_moved.body.plan.plan_id);
    has('a_price_that_moved', text(movedRow()), 'Biopsies Office Physician 22 $72.00 on 11 payments only since Jul 2026; $80.00 before $87.35 82%');
    has('a_price_that_moved_on_a_card', text(movedRow()), '$72.00 (on 11 payments only, since Jul 2026; $80.00 before), Medicare $87.35 82% of Medicare\'s fee');
    hasNot('a_price_that_moved_is_no_news_of_the_insurers', moving.said.replace(/How these figures[\s\S]*/, ''), /new price/i, 'changed its price');
    await moving.press('data-im="who"', 'data-code="11102"');
    const whoMoved = async edit => { const x = site(only('who_moved', edit)), b = cases.who_moved.body; await x.open().catch(() => {}); await x.ctx.imGo({view: 'who', plan: b.plan_id, code: '11102', part: '', place: 'office'}); return x.said; };
    has('who_since_it_moved', moving.said + await whoMoved(), 'One, Doctor Physician $72.00 (11 of 24) the same', 'The price moved in Jul 2026: a figure is of the lines since then, or of those before where a clinician has none since.');
    const early = c => Object.assign(c, {until: '2026-07', price_cents: 8000});
    has('who_has_none_since', await whoMoved(b => Object.assign(early(b.rows[0].cells[0]), {per_cents: 8000, lines: 5, all_lines: 5})), '$80.00 (5) the price before Jul 2026');
    has('who_was_paid_less_before', await whoMoved(b => Object.assign(early(b.rows[0].cells[0]), {per_cents: 7600, under_cents: 400})), '$4.00 under the price before Jul 2026 at Office A');
    const tooFew = site(only('plan_moved', b => { Object.assign(b.rows.find(r => r.code === '11102'), {price_from: 'none', price_cents: null, price_lines: 3, price_share: null, note: 'The worklist asks for the difference'}); }));
    await tooFew.open().catch(() => {}); await tooFew.ctx.imGo({view: 'plan', plan: cases.plan_moved.body.plan.plan_id, sort: {k: 'gain', dir: -1}});
    has('too_few_since_it_moved', tooFew.said, 'too few payments since Jul 2026 $80.00 before', 'Biopsies The worklist asks for the difference');
  }

  // ---------------------------------------------------------------- who is paid what, and where
  await s.press('data-im="who"', 'data-code="99213"', 'data-clinician="physician"');
  has('who_opens_under_its_row', s.html, /data-code="99213"[^>]*aria-expanded="true"/, /<\/tr><tr class="im-under"><td colspan="11">/);
  has('who_heads', s.said, "99213 at Aetna commercial PPO (MAPLE PPO): who is paid what, and where", "Clinician Type Office A Office B Office not known Against the plan's price");
  const whoRow = re => text(rowsOf(s.html.split('class="im-who')[1]).find(r => re.test(r)) || '');
  ok('who_the_same', whoRow(/One, Doctor/) === 'One, Doctor Physician $72.00 (11) $72.00 (11) $72.00 (2) the same', whoRow(/One, Doctor/));
  ok('who_under', whoRow(/Two, Doctor/) === 'Two, Doctor Physician $57.60 (3) $72.00 (11) – $14.40 under at Office A Open the item', whoRow(/Two, Doctor/));
  ok('who_pa', whoRow(/Three, Assistant/) === 'Three, Assistant PA or NP $61.20 (22) – – the PA and NP price', whoRow(/Three, Assistant/));
  ok('who_unnamed', whoRow(/No clinician named/) === 'No clinician named $72.00 (3 of 6) – – the physician price', whoRow(/No clinician named/));
  ok('who_red_only_where_short', (s.html.match(/im-bad/g) || []).length === 2, s.html.match(/.{60}im-bad.{40}/g));
  has('who_amounts', s.said, 'Amounts allowed: $72.00 on 38 lines, Jan to Oct. $61.20 on 23 lines, Jan to Nov. $57.60 on 3 lines, Oct 2026. $66.00 on 2 lines, Jan to Feb.');
  await s.press('data-im="item"');
  ok('who_opens_the_item', JSON.stringify(s.opened) === JSON.stringify([['item', '25c29f7f1558e957785c9c9e']]), s.opened);
  const why = site(only('who', b => { b.rows[1].cells[0].finding_id = null; b.rows[1].cells[0].why = "the clinician's own level, listed once for the contract"; b.rows[0].cells[1].per_cents = 7300; }));
  why.ctx.phone = true;                 // on a phone it is a view of its own
  Object.assign(why.ctx.state, {im: {now: {view: 'who', plan: MAPLE, code: '99213', part: '', place: 'office'}, trail: [{view: 'plan', plan: MAPLE}], cmp: {kind: 'medicare', pct: 100, with: ''}, seq: 0}});
  await why.open();
  ok('who_never_prints', paper(why.html) === PAPER, paper(why.html));
  has('who_on_a_phone', why.said, '99213 at Aetna commercial PPO (MAPLE PPO): who is paid what, and where', "$14.40 under at Office A the clinician's own level, listed once for the contract", '$1.00 over at Office B');
  await s.press('data-im="who"', 'data-code="99213"', 'data-clinician="physician"');
  hasNot('who_closes', s.html, 'im-under');
  await s.press('data-im="who"', 'data-code="99213"', 'data-clinician="physician"');

  // ---------------------------------------------------------------- the lines behind it
  await s.press('data-im="lines"', 'data-who="1000000011"', 'data-office="Office B"');
  has('lines', s.said, '99213 at Aetna commercial PPO (MAPLE PPO), 2026 One, Doctor at Office B, allowed $72.00 for one unit: 11 lines.', 'Service day Clinician Office Units Charge Allowed Paid Patient', 'Oct 23, 2026 One, Doctor Office B 1 $160.00 $72.00 $57.60 $14.40 Open the claim');
  ok('lines_never_print', paper(s.html) === PAPER, paper(s.html));
  await s.press('data-im="claim"');
  ok('lines_open_the_claim', JSON.stringify(s.opened[1]) === JSON.stringify(['claim', 'CB0000021']), s.opened);
  ok('a_claim_is_never_in_an_address', s.asked.every(a => !/CB0/.test(a[0])), s.asked);
  await s.press('data-im="back"');
  has('back_to_the_open_row', s.html, 'im-under');
  const path0 = x => s.ctx.imPath(s.ctx.state.im, Object.assign({view: 'lines', plan: MAPLE, code: '99213', part: '', place: 'office', year: '2026', amount: 7200}, x));
  ok('an_office_not_known_is_asked_empty', /&office=$/.test(path0({who: '1', office: ''})) && !/office/.test(path0({}).replace('place=office', '')), path0({who: '1', office: ''}));
  const many = site(only('lines', b => { b.archived = 3; b.pages = 2; b.lines = 111; }));
  Object.assign(many.ctx.state, {im: {now: {view: 'lines', plan: MAPLE, code: '99213', part: '', place: 'office', year: '2026', amount: 7200, who: '1000000011', office: 'Office B'}, trail: [], cmp: {kind: 'medicare', pct: 100, with: ''}, seq: 0}});
  await many.open();
  has('lines_pages_and_archive', many.said, '111 lines. 3 of them are in the archive: counted here, not listed.', 'Page 1 of 2');

  // pressed in the sidebar, the page opens at its list, however deep the reader had gone; what it is compared with stays
  const deep = site(all);
  await deep.open(); await deep.change('against', 'others'); await deep.ctx.imGo({view: 'plan', plan: MAPLE, sort: {k: 'gain', dir: -1}}); await deep.ctx.imGo({view: 'sheet', plan: MAPLE});
  deep.run('imHome()'); await deep.open();
  ok('the_sidebar_opens_the_list', deep.ctx.state.im.now.view === 'list' && !deep.ctx.state.im.trail.length && deep.ctx.state.im.cmp.kind === 'others', deep.said.slice(0, 200));
  ok('its_steps_leave_the_browsers_back', deep.hist.length === 1 && deep.hist[0].state.im === 0, deep.hist);

  // ---------------------------------------------------------------- one code at every insurer
  await s.press('data-im="code"');
  has('code', s.said, "99213 at every insurer Established patient visits. Office, Physician. Medicare's published fee in 2026: $90.09 in IN, $89.52 in KY.", "Insurer and plan Price now Of Medicare's fee Units, 12 months A year ago", 'Aetna Aetna commercial PPO (MAPLE PPO) Aetna commercial PPO (BIRCH PPO)');
  ok('code_never_prints', paper(s.html) === PAPER, paper(s.html));
  hasNot('code_a_price_list_is_its_own', s.said, 'from the price list it shares');
  const at = () => rowsOf(s.html).slice(1).map(r => ((r.match(/<td class="num im-wide">[\s\S]*/) || [''])[0].match(/\$[\d.]+/) || [''])[0]);
  ok('code_lowest_first', JSON.stringify(at().slice(0, 4)) === JSON.stringify(['$45.00', '$50.00', '$69.12', '$72.00']), at());
  has('code_older_price', s.said, 'on 11 payments only its 2025 price');
  const wayAsked = async (k, x) => { await s.change('way', x, {k}); return s.asked[s.asked.length - 1][0]; };
  ok('code_another_way', norm(await wayAsked('clinician', 'pa_np')) === norm('/api/insurers/code?code=99213&place=office&clinician=pa_np'), s.asked[s.asked.length - 1]);
  const one = site(only('code_one_way'));
  await one.ctx.insurersTab(one.v).catch(() => {}); await one.ctx.imGo({view: 'code', code: '11305', sort: {k: 'price', dir: 1}});
  has('code_no_one_price', one.said, 'no one price: $70.00 on 12 lines, $80.00 on 10');
  hasNot('code_one_way_asks_nothing', one.html, 'data-im="way"');

  // ---------------------------------------------------------------- the meeting sheet
  const m = site(all);
  await m.open(); await m.press('data-im="plan"', MAPLE); await m.press('data-im="sheet"');
  const halves = h => { const [, hand, own] = h.split('<section '); return [hand, own]; };
  const [hand, own] = halves(m.html);
  has('sheet_hand', text(hand), 'To hand over', 'December 12, 2026 What Aetna commercial PPO pays us', "From Aetna's own remittances, paid December 2025 to November 2026. Patients seen: 40.",
    'Code Service Where Clinician Units, 12 months Price now Medicare 2026 Of Medicare Medicare 2027 Price in 2025 Change',
    '99214 Established patient visits Office Physician 35 $100.00 $127.97 78% $122.27 $95.00 +5%', "The services listed: $12,428 allowed. The prices now are 83% of Medicare's fee for the same services.",
    'How it was read: the usual allowed amount for one unit, first procedure of the day, on at least 20 payments each. Where plans are paid the same prices, their payments are read together.');
  has('sheet_own', text(own), 'For you only: do not hand this over', 'For you only: Aetna commercial PPO, December 12, 2026. Do not hand this over.', '99214 Established patient visits Office Physician +$979 $112.00 the middle of 3', '17000 Destruction, premalignant Office Physician +$300 only 2 have a price',
    'At 100%: +$2,565. At 110%: +$3,946. At 120%: +$5,328. No code is counted at more than your own average charge for it.', '17110 Destruction, benign Office Physician -$132', '2, worth $29.');
  ok('sheet_prints', /^<div class="secs im-page"><div class="no-print">/.test(m.html) && !/im-on-paper/.test(m.html), m.html.slice(0, 200));
  has('sheet_says_what_is_left_out', m.said, 'A price that rests on fewer than 20 payments or 11 patients is left out.');
  ok('sheet_one_filled_button', (m.html.match(/class="[^"]*\bprimary\b/g) || []).length === 1 && /primary/.test(hand), 'not one');
  await m.press('data-im="print"', 'data-half="own"');
  ok('sheet_prints_yours_alone', JSON.stringify(m.ctx.printed) === '["im-print-own"]', m.ctx.printed);
  await m.press('data-im="print"', 'data-half="hand"');
  ok('sheet_prints_theirs_alone', JSON.stringify(m.ctx.printed) === '[]', m.ctx.printed);

  // The half to hand over and its file: whatever the answer holds, never another insurer's price or name, a clinician's name,
  // a number of a plan or anything of a patient. The words planted here are in every part of the answer that is not `hand`
  const planted = copy(cases.sheet_insurer.body);
  planted.parts[0].own.top[0].plan = 'SECRET plan'; planted.parts[0].own.top[0].others_cents = 98765; planted.parts[0].list_name = 'SECRET list #99';
  planted.parts[0].plans[0] = 'Aetna commercial PPO #123456'; planted.parts[0].hand.rows[3].plan = 'Aetna commercial PPO #654321 (CEDAR PPO)';
  Object.assign(planted.parts[0].hand.rows[0], {who_name: 'SECRET clinician', others_cents: 98765, bill: 'SECRET claim'});
  planted.parts.push(Object.assign(copy(planted.parts[0]), {plans: ['Aetna Medicare Advantage']}));
  const h = site({[`/api/insurers/sheet?insurer=${AETNA}`]: {status: 200, body: planted}, '/api/insurers': all['/api/insurers']});
  await h.open(); await h.press('data-im="sheet"', AETNA);
  const [theirs] = halves(h.html), file = h.run('imCsv(state.im.now.data)');
  for(const [name, half] of [['page', theirs], ['file', file]]){
    hasNot('hand_over_' + name + '_names_no_one_else', half, 'SECRET', '987.65', '#', '112.00', '+$1,279', 'Cigna', 'UnitedHealth', 'Humana', 'Doctor');
    has('hand_over_' + name + '_names_the_plans', text(half), 'Aetna commercial PPO (CEDAR PPO)', 'Aetna Medicare Advantage', '76');
  }
  has('hand_over_a_part_a_list', text(theirs), 'Price list 1 of 2: Aetna commercial PPO, Aetna commercial PPO (CEDAR PPO), Aetna commercial PPO (BIRCH PPO)', 'Price list 2 of 2: Aetna Medicare Advantage', 'Aetna commercial PPO (CEDAR PPO) only');
  // a price list of many plans: its heading counts them, and their names, each once, stand under it in small text
  const forty = site(Object.assign({}, all, only('sheet', b => { const p = b.parts[0], one = p.plans[0]; p.plans = Array.from({length: 40}, (_, i) => `Aetna plan ${i + 1}.`).concat('Aetna commercial POS #111111', 'Aetna commercial POS #222222');
    b.parts.push(Object.assign(copy(p), {plans: [one]})); })));
  await forty.open(); await forty.press('data-im="plan"', MAPLE); await forty.press('data-im="sheet"');
  const [toHand] = halves(forty.html);
  has('hand_over_many_plans_in_small_text', toHand, '<h3>Price list 1 of 2: 41 plans</h3><p class="im-names">Aetna plan 1., Aetna plan 2.,', 'Aetna plan 40., Aetna commercial POS</p>', '<h3>Price list 2 of 2: Aetna commercial PPO (MAPLE PPO)</h3>');
  const csv = m.run('imCsv(state.im.now.data)').split('\r\n');
  ok('csv_rows', csv.length === 10 && csv.slice(7).join('|') === '|"How it was read: the usual allowed amount for one unit, first procedure of the day, on at least 20 payments each. Where plans are paid the same prices, their payments are read together."|' && csv[0] === '"Plans","Code"'.replace(/"/g, '') + ',Service,Part,Where,Clinician,"Units, 12 months",Price now,Price read in,Medicare that year,Medicare figure,Of Medicare,Medicare the year after,Price the year before,Change', csv.join('\n'));
  ok('csv_row', csv[1] === 'Aetna commercial PPO (MAPLE PPO),99214,Established patient visits,Whole service,Office,Physician,35,100.00,2026,127.97,published fee,78.14%,122.27,95.00,5.26%', csv[1]);
  ok('csv_guard', (() => { const d = copy(cases.sheet.body), r = d.parts[0].hand.rows; r.length = 5; ['=1+1', '+1', '-1', '@A1', '\t=1'].forEach((x, i) => { r[i].family = x; }); r[0].plan = 'A, "B"\n=C'; r[1].change = -0.03;
    m.ctx.planted = d; const f = m.run('imCsv(planted)'); return ["'=1+1", "'+1", "'-1", "'@A1", "'\t=1"].every(x => f.includes(',' + x + ',')) && f.includes('"A, ""B""\n=C"') && /,-3\.00%\r\n/.test(f); })(), 'a cell can run');
  // a price last read in 2025: each of its figures stands under a heading of another year, so each says its own
  const old = site(Object.assign(only('sheet', b => { b.parts[0].hand.rows[0].price_year = '2025'; }),
    only('plan', b => { b.rows.concat(b.changes).filter(r => r.code === '99214').forEach(r => { r.price_year = '2025'; }); Object.assign(b.apart[0], {price_year: '2025', medicare_cents: 1234}); })));
  await old.open(); await old.ctx.imGo({view: 'plan', plan: MAPLE, sort: {k: 'gain', dir: -1}});
  const its = text(rowsOf(old.html).find(r => /data-code="99214"/.test(r)));
  has('old_price_in_the_table', its, '$100.00 its 2025 price $127.97 in 2025', '+5% 2024 to 2025');
  has('old_price_on_the_card', its, '$100.00 (its 2025 price), Medicare $127.97 in 2025', ', +5% from 2024 to 2025');
  has('old_price_that_moved', old.said, '$95.00 in 2024 $100.00 in 2025 +5% +9% $3,480');
  has('old_price_apart', old.said, '$12.34 in 2025');
  await old.ctx.imGo({view: 'sheet', plan: MAPLE});
  has('old_price_on_the_sheet', old.said, '35 $100.00 in 2025 $127.97 in 2025 78% $122.27 in 2026 $95.00 in 2024 +5%');
  const named = site(only('sheet', b => { b.practice = 'Test Practice, PLLC'; }));
  Object.assign(named.ctx.state, {im: {now: {view: 'sheet', plan: MAPLE}, trail: [], cmp: {kind: 'medicare', pct: 100, with: ''}, seq: 0}});
  await named.open();
  has('sheet_practice', named.said, 'Test Practice, PLLC December 12, 2026');
  hasNot('sheet_no_practice', hand, 'null', 'undefined', '[');

  // ---------------------------------------------------------------- what is asked when, and what is drawn when
  const from = (answers, a) => (Object.entries(answers).find(([k]) => norm(k) === norm(a)) || [])[1], tick = () => new Promise(done => setTimeout(done, 0));
  const last = x => x.asked[x.asked.length - 1][0];
  // "one plan you pick" with none picked compares nothing: another kind of insurer, and a plan, open as before
  const pick = site(all);
  await pick.open(); await pick.change('against', 'plan'); await pick.change('show', 'government');
  ok('no_plan_picked_yet_another_kind_shown', last(pick) === '/api/insurers?show=government' && /Set by the government/.test(pick.said) && /Pick a plan/.test(pick.html), last(pick) + ' ' + pick.said.slice(0, 200));
  await pick.press('data-im="plan"', MAPLE);
  ok('no_plan_picked_yet_a_plan_opened', last(pick) === `/api/insurers/plan?plan=${MAPLE}` && /Patients 40/.test(pick.said), last(pick) + ' ' + pick.said.slice(0, 200));
  // the plan compared with is not in the newest figures: back to Medicare's fee, not a page with no way out
  for(const status of [404, 400]){
    const lost = site(a => /with=/.test(a) ? {status, body: cases.unknown_plan.body} : from(all, a));
    await lost.open(); await lost.change('against', 'plan'); await lost.change('with', CIGNA);
    ok('a_plan_no_longer_there_is_compared_with_no_more_' + status, JSON.stringify(lost.asked.map(a => a[0])) === JSON.stringify(['/api/insurers', `/api/insurers?against=plan&with=${CIGNA}`, '/api/insurers'])
      && /<option value="medicare" selected>/.test(lost.html) && /Start with Aetna/.test(lost.said), lost.asked.map(a => a[0]).join(' ') + lost.said.slice(0, 200));
  }
  // the way back shows what is held and asks again: a percent typed just before the plan was opened, an item worked on its page
  const at110s = Object.assign({}, all, {'/api/insurers?pct=110': {status: 200, body: Object.assign(copy(cases.list.body), {against: {kind: 'medicare', pct: 1.1, plan_id: null, words: "110% of Medicare's fee"}})},
    [`/api/insurers/plan?pct=110&plan=${MAPLE}`]: {status: 200, body: copy(cases.plan.body)}});
  const left = site(at110s);
  await left.open(); left.ctx.scrollY = 640; const planButton = {dataset: {im: 'plan', plan: MAPLE}, closest: x => x === '.page-title' ? null : planButton, focus(){ stood++; }}; let stood = 0;
  left.v.contains = x => x === planButton; left.ctx.document.activeElement = planButton;
  const typed110 = left.change('pct', '110'); await left.press('data-im="plan"', MAPLE); await typed110;
  hasNot('the_plan_is_open', left.said, 'Start with');
  left.ctx.document.activeElement = null; stood = 0; left.v.querySelectorAll = () => [planButton];
  await left.press('data-im="back"');
  ok('the_way_back_asks_again', last(left) === '/api/insurers?pct=110' && /At 110% of Medicare's fee the same services/.test(left.said), last(left) + ' ' + left.said.slice(0, 500));
  ok('the_way_back_leads_to_the_same_place', left.ctx.scrolled === 640 && stood > 0, left.ctx.scrolled + ' ' + stood);
  let openNow = 3; const worked = site(a => a === '/api/insurers' ? {status: 200, body: Object.assign(copy(cases.list.body), {together: Object.assign(copy(cases.list.body.together), {open_n: openNow})})} : from(all, a));
  await worked.open(); await worked.press('data-im="plan"', MAPLE); openNow = 1; await worked.press('data-im="back"');
  has('an_item_worked_is_off_the_list_on_the_way_back', text(rowsOf(worked.html).find(r => /<b>Together<\/b>/.test(r))), '1, $29');
  // who is paid what, left before its answer came, is asked again on the way back
  let whoAsked = 0; const early = site(a => /\/who\?/.test(a) && ++whoAsked === 1 ? new Promise(() => {}) : from(all, a));
  await early.open(); await early.press('data-im="plan"', MAPLE);
  early.press('data-im="who"', 'data-code="99213"', 'data-clinician="physician"'); await tick();
  has('who_is_being_read', early.said, 'Reading who is paid what');
  await early.press('data-im="sheet"'); await early.press('data-im="back"');
  ok('who_is_asked_again_on_the_way_back', whoAsked === 2 && /One, Doctor/.test(early.said) && !/Reading who is paid what/.test(early.said), whoAsked + ' ' + early.said.slice(-600));
  // nothing is drawn under a button that is being pressed: it would be another button by the time it is let go
  const held = site(all); await held.open();
  const asBefore = held.html; held.fire('pointerdown');
  const waits = held.change('against', 'others'); await tick(); await tick();
  ok('nothing_is_drawn_under_a_press', held.html === asBefore && held.asked.length === 2, held.said.slice(0, 200));
  held.fire('pointerup'); await waits;
  has('drawn_when_the_press_is_over', held.said, 'A year at the middle of your other insurers');
  held.fire('pointerdown'); const dropped = held.change('against', 'medicare'); await tick(); held.fire('pointerup'); await held.press('data-im="plan"', MAPLE); await dropped;
  ok('the_press_itself_counts', held.ctx.state.im.now.view === 'plan' && /Patients 40/.test(held.said), held.said.slice(0, 200));
  // Next, Previous, the year, Try again and the boxes ask what they say
  const linesAt = `/api/insurers/lines?plan=${MAPLE}&code=99213&place=office&year=2026&amount=7200&who=1000000011&office=Office%20B`, paged = [];
  const pager = site(a => { if(!/\/lines\?/.test(a)) return from(all, a); const n = Number((a.match(/page=(\d+)/) || [])[1] || 1); paged.push(n); return {status: 200, body: Object.assign(copy(all[linesAt].body), {page: n, pages: 3})}; });
  await pager.open(); await pager.ctx.imGo({view: 'lines', plan: MAPLE, code: '99213', part: '', place: 'office', year: '2026', amount: 7200, who: '1000000011', office: 'Office B'});
  const pages = async words => { pager.ctx.scrolled = 900; const n = pager.html.match(new RegExp(`data-page="(\\d+)"[^>]*>${words}<`))[1]; await pager.press('data-im="page"', `data-page="${n}"`); return pager.said.match(/Page \d of \d/)[0]; };
  ok('next_and_previous', await pages('Next') === 'Page 2 of 3' && await pages('Next') === 'Page 3 of 3' && await pages('Previous') === 'Page 2 of 3' && JSON.stringify(paged) === '[1,2,3,2]', paged);
  ok('a_new_page_begins_at_its_top', pager.ctx.scrolled === 0, pager.ctx.scrolled);
  const years = site(a => /\/who\?/.test(a) ? {status: 200, body: Object.assign(copy(cases.who.body), {years: ['2026', '2025'], year: /year=2025/.test(a) ? '2025' : '2026', prices: /year=2025/.test(a) ? {physician: null, pa_np: null, any: null} : cases.who.body.prices})} : from(all, a));
  await years.open(); await years.press('data-im="plan"', MAPLE); await years.press('data-im="who"', 'data-code="99213"', 'data-clinician="physician"');
  hasNot('the_year_of_the_price_has_a_price', years.said, 'no price of the plan to compare with');
  await years.change('year', '2025');
  ok('another_year_is_asked', /year=2025/.test(last(years)) && /<option value="2025" selected>/.test(years.html), last(years));
  has('a_year_whose_price_is_not_read_says_so', years.said, 'One, Doctor Physician $72.00 (11) $72.00 (11) $72.00 (2) no price of the plan to compare with');
  let sick = 2; const ill = site(a => sick-- > 1 ? from(all, a) : sick >= 0 ? {status: 500, body: {detail: 'The site could not answer.'}} : from(all, a));
  await ill.open(); await ill.change('against', 'others');
  ok('an_error_is_said_over_figures_held', /The site could not answer\./.test(ill.said) && /Try again/.test(ill.said) && !/Start with/.test(ill.said), ill.said.slice(0, 200));
  await ill.press('data-im="again"');
  ok('try_again_asks_again', ill.asked.length === 3 && last(ill) === '/api/insurers?against=others' && /Start with/.test(ill.said), ill.asked.map(a => a[0]));
  const boxes = site(all); await boxes.open();
  await boxes.change('sortby', 'gain');
  ok('the_sort_box_of_a_phone', boxes.ctx.state.im.now.sort.k === 'gain' && boxes.ctx.state.im.now.sort.dir === -1 && /<option value="gain" selected>/.test(boxes.html), JSON.stringify(boxes.ctx.state.im.now.sort));
  await boxes.change('against', 'others');
  has('the_box_shows_what_was_picked', boxes.html, '<option value="others" selected>');
  await boxes.change('against', 'medicare'); await boxes.change('show', 'government');
  has('and_so_does_show', boxes.html, '<option value="government" selected>');
  await boxes.change('show', 'negotiable');
  await boxes.press('data-im="sheet"', AETNA);
  ok('a_sheet_of_an_insurer_is_asked', last(boxes) === `/api/insurers/sheet?insurer=${AETNA}`, last(boxes));

  // ---------------------------------------------------------------- few payments that do not agree are no price
  const split = {price_from: 'few', price_cents: 3000, price_share: 0.5, price_lines: 8, pct: null, last_cents: null, change: null, gain_cents: null};
  const two = site(Object.assign({}, all, only('code', b => { Object.assign(b.rows[2], split); }), only('plan', b => { Object.assign(b.rows[0], split); })));
  await two.open(); await two.ctx.imGo({view: 'code', code: '99213', place: 'office', clinician: 'physician', part: '', sort: {k: 'price', dir: 1}});
  const unfixed = site(Object.assign({}, all, only('code', b => { b.medicare = []; })));
  await unfixed.open(); await unfixed.ctx.imGo({view: 'code', code: '99213', place: 'office', clinician: 'physician', part: '', sort: {k: 'price', dir: 1}});
  has('a_code_without_a_published_fee', unfixed.said, 'No published Medicare fee is on file for this.');
  const stateless = site(Object.assign({}, all, only('code', b => { b.medicare = []; b.no_state = true; })));
  await stateless.open(); await stateless.ctx.imGo({view: 'code', code: '99213', place: 'office', clinician: 'physician', part: '', sort: {k: 'price', dir: 1}});
  has('a_fee_that_wants_a_state', stateless.said, "Medicare's fee depends on the state, and no payment of Medicare's shows yet which state an office is in.");
  has('few_that_do_not_agree_are_no_price', two.said, 'no one price: $30.00 on 4 of 8 payments');
  hasNot('few_that_do_not_agree_are_not_the_lowest', text(rowsOf(two.html)[1]), '$30.00');
  has('few_that_do_not_agree_stand_last', text(rowsOf(two.html).pop()), '$30.00');
  await two.ctx.imGo({view: 'plan', plan: MAPLE, sort: {k: 'price', dir: 1}}); await two.press('data-im="all"');
  const cards = rowsOf(two.html.split('im-codes')[1].split('</table>')[0]).slice(1).map(text), at30 = cards.findIndex(r => r.includes('$30.00'));
  ok('nor_on_the_plans_page', at30 >= 0 && cards.slice(at30 + 1).every(r => /no one price|too few payments/.test(r)), cards);
  has('few_that_do_not_agree_on_a_card', cards[at30], /no one price: \$30\.00 on 4 of 8 payments\. Medicare \$/);

  // ---------------------------------------------------------------- where nothing can be compared, the page says that and no more
  const planWith = async edit => { const x = site(Object.assign({}, all, only('plan', edit))); await x.open(); await x.press('data-im="plan"', MAPLE); return x; };
  has('some_can_be_compared', (await planWith()).said, 'What changed since last year 2 of its 9 codes can be compared with last year\'s. That takes 20 payments in both years. Code');
  has('none_can_be_compared', (await planWith(b => { b.changes = []; b.rows.forEach(r => { r.change = null; }); })).said, "None of its prices can be compared with last year's. That takes 20 payments in both years.");
  has('none_that_can_be_compared_moved', (await planWith(b => { b.changes = []; })).said, "No price that can be compared with last year's moved by 1% or more: 2 of its 9 codes. That takes 20 payments in both years.");
  has('no_allowed_amounts_is_not_nothing_paid', (await planWith(b => { b.rows = []; b.plan.note = 'Its remittances give no allowed amount, so its prices cannot be read'; })).said, 'Its codes Its remittances give no allowed amount, so its prices cannot be read.');
  has('drugs_alone_are_not_nothing_paid', (await planWith(b => { b.rows = []; b.plan.note = null; })).said, 'Its codes It paid only for drugs, skin substitutes or radiation.');
  has('nothing_paid', (await planWith(b => { b.rows = []; b.apart = []; b.plan.note = null; })).said, 'Its codes No service of this plan was paid from Dec 2025 to Nov 2026.');
  const quietAt = async months => { const x = site(only('list', b => { b.months = months; })); await x.open(); return x.said; };
  has('quiet_in_one_month', await quietAt({from: '2026-11', to: '2026-11', n: 1}), 'No payment in Nov 2026 (1 plan)');
  has('quiet_before_a_full_month', await quietAt(null), 'No payment in a full month yet (1 plan)');
  const ahead = site(only('list', b => { b.quiet[0].last_month = null; })); await ahead.open();
  has('quiet_and_paid_ahead', ahead.said, 'dated ahead of today');
  const archived = await planWith(b => { b.rows.find(r => r.price_from === 'differ').amounts = null; }); await archived.press('data-im="all"');
  ok('no_one_price_and_its_lines_archived', /Physician 22 no one price$/.test(text(rowsOf(archived.html).find(r => /data-code="11305"/.test(r)))), rowsOf(archived.html).filter(r => /data-code="11305"/.test(r)).map(text));
  // no price is compared with more than the practice's own charge, and the page says so where the box is, with how many that holds
  const HELD = 'No code is compared with more than your own average charge for it.', freeOfIt = b => { b.together.at_charge_n = b.lead.at_charge_n = 0; };
  const listWith = async edit => { const x = site(only('list', edit)); await x.open(); return x.html; };
  has('held_to_the_charge', await listWith(b => {}), `<p class="im-text">${HELD} That holds 4 prices here.</p>`);
  has('one_price_held_to_the_charge', await listWith(b => { b.together.at_charge_n = 1; }), `${HELD} That holds 1 price here.`);
  hasNot('none_held_no_word_of_it', text(await listWith(freeOfIt)).split('How these figures')[0], 'your own average charge');

  // ---------------------------------------------------------------- the paper says whose figure each one is
  const paperOf = async edit => { const x = site(Object.assign({}, all, only('sheet', edit))); await x.open(); await x.press('data-im="plan"', MAPLE); await x.press('data-im="sheet"'); return [...halves(x.html).map(text), x.run('imCsv(state.im.now.data)')]; };
  const [onTwo, , fileTwo] = await paperOf(b => { b.patients = null; Object.assign(b.parts[0].hand.rows[1], {medicare_from: 'paid'}); });
  hasNot('several_plans_have_no_number_of_patients', onTwo, 'Patients seen', 'null');
  has('the_paper_says_what_medicare_paid_us', onTwo, '$89.79 what Medicare paid us 80%', "of Medicare's fee for the same services, or of what Medicare paid us where a row says so.");
  has('and_so_does_the_file', fileTwo, ',89.79,what Medicare paid us,80.19%,', ',127.97,published fee,');
  const ownOf = async (n, gain) => (await paperOf(b => { b.parts[0].plans = b.parts[0].plans.concat(n > 1 ? ['Another plan'] : []); Object.assign(b.parts[0].own, {top: [], at: b.parts[0].own.at.map(a => ({pct: a.pct, gain_cents: gain}))}); }))[1];
  has('no_gain_worked_out', await ownOf(1, null), 'No gain is worked out for this plan: the prices are not negotiated, or no published Medicare fee is on file for these codes.');
  has('no_gain_worked_out_for_two', await ownOf(2, null), 'No gain is worked out for these plans: the prices are not negotiated, or no published Medicare fee is on file for these codes.');
  has('nothing_under_the_fee', await ownOf(1, -100), "No code here pays under Medicare's fee.");

  // ---------------------------------------------------------------- every figure drawn is the answer's own, worked out here a second time
  const off = [], same = (name, got, want) => { if(JSON.stringify(got) !== JSON.stringify(want)) off.push(`${name}: ${JSON.stringify(got)} is not ${JSON.stringify(want)}`); };
  const NONE = '\u2013', digits = (c, n) => (Math.abs(c) / 100).toLocaleString('en-US', {minimumFractionDigits: n, maximumFractionDigits: n});
  const whole = c => c == null ? NONE : '$' + digits(100 * Math.round(c / 100), 0), exact = c => c == null ? NONE : (c < 0 ? '-$' : '$') + digits(c, 2);
  const part = x => x == null ? NONE : x > 0 && x < 0.005 ? '<1%' : Math.round(100 * x) + '%';
  const turn = (x, words) => x == null ? NONE : (x > 0 ? '+' : x < 0 ? '-' : '') + words, moved = x => turn(x == null ? null : Math.round(100 * x), Math.abs(Math.round(100 * x)) + '%'), more = c => turn(c == null ? null : Math.round(c / 100), whole(Math.abs(c)));
  const day = d => new Date(d + 'T12:00:00Z').toLocaleDateString('en-US', {month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC'});
  const WHERE = {office: 'Office', facility: 'Facility', center: "Surgery center's own fee"}, WHO = {physician: 'Physician', pa_np: 'PA or NP', any: 'Any', unnamed: 'Clinician not named'}, PART = {26: 'Reading only (26)', TC: 'Technical part only (TC)'};
  const where = r => WHERE[r.place] + (r.part ? ' ' + PART[r.part] : ''), way = r => [r.code, r.part, r.place, r.clinician].join('|');
  const wide = r => [...r.matchAll(/<td class="(?:num )?im-wide"[^>]*>([\s\S]*?)<\/td>/g)].map(m => text(m[1])), tds = r => [...r.matchAll(/<td[^>]*>([\s\S]*?)<\/td>/g)].map(m => text(m[1]));
  const said = r => { const c = r.match(/<div class="im-card">([\s\S]*?)<\/div><\/div>/) || r.match(/<div class="im-card">([\s\S]*?)<\/td>/); return [...(c[1] + '</div>').matchAll(/<div>([\s\S]*?)<\/div>/g)].map(m => text(m[1])); };
  const tableAfter = (html, mark) => rowsOf(html.slice(html.indexOf(mark)).match(/<tbody>([\s\S]*?)<\/tbody>/)[1]), attr = (r, k) => (r.match(new RegExp(` data-${k}="([^"]*)"`)) || [])[1];
  const opens = (n, c) => n ? [`${n} short payment${n === 1 ? '' : 's'} open, ${whole(c)}`] : [];
  // the list, in its three kinds: each insurer, its plans and all of them together, in the table and on a phone's card
  for(const [name, k, x] of [['list'], ['list_others', 'against', 'others'], ['list_government', 'show', 'government']]){
    const p = site(all), b = cases[name].body, others = b.against.kind === 'others'; await p.open(); if(k) await p.change(k, x);
    const paid = r => r.year_allowed_cents || !r.no_allowed_cents ? whole(r.year_allowed_cents) : whole(r.no_allowed_cents) + ' paid';
    const want = b.insurers.flatMap(i => i.plans.length === 1 ? [[i.plans[0], i.plans[0].name]] : [[i, i.name, true], ...i.plans.map(q => [q, q.name.replace(i.name + ' ', '')])]).concat(b.insurers.length > 1 ? [[b.together, 'Together', true]] : []);
    const drawn = tableAfter(p.html, 'im-list');
    same(name + ' rows', drawn.length, want.length);
    want.forEach(([r, called, sum], n) => {
      same(`${name} ${called}`, wide(drawn[n]), [paid(r), part(r.share), part(r.pct)].concat(others ? [] : part(r.others_pct), moved(r.change), more(r.gain_cents), r.open_n ? `${r.open_n}, ${whole(r.open_cents)}` : '0'));
      same(`${name} ${called}, its card`, said(drawn[n]), [r.year_allowed_cents || !r.no_allowed_cents ? `${paid(r)} allowed, ${part(r.share)} of your money` : paid(r)].concat(sum || r.pct == null ? [] : `${part(r.pct)} of ${others ? 'your other insurers' : "Medicare's fee"}`,
        sum || r.change == null ? [] : `${moved(r.change)} since last year`, r.gain_cents == null ? [] : `${more(r.gain_cents)} a year at ${others ? 'the middle of your other insurers' : "Medicare's fee"}`, opens(r.open_n, r.open_cents)));
      same(`${name}, row ${n}`, [text(drawn[n]).toLowerCase().startsWith(called.toLowerCase()), sum || attr(drawn[n], 'plan')], [true, sum || r.plan_id]);
    });
    same(name + ' quiet', tableAfter(p.html, 'data-fold="quiet"').map(tds), b.quiet.map(q => [q.name, String(q.patients), new Date(q.last_month + '-15').toLocaleDateString('en-US', {month: 'short', year: 'numeric'})]));
    same(name + ' second', tableAfter(p.html, 'data-fold="second"').map(tds), b.second.map(q => [q.name, String(q.year_lines), exact(q.year_paid_cents)]));
    same(name + ' every line', tableAfter(p.html, 'data-fold="lines"').slice(0, -1).map(tds), b.accounting.uses.map(u => [u.words, String(u.lines), exact(u.paid_cents), String(u.year_lines), exact(u.year_allowed_cents), u.in_year ? 'yes' : 'no']));
  }
  // a price in words, by where it was read
  const priced = (r, year, list) => r.price_from === 'differ' ? 'no one price: ' + r.amounts.rows.map((a, i) => `${exact(a.per_cents)} on ${a.lines}${i ? '' : ' lines'}`).join(', ') : r.price_cents == null ? 'too few payments'
    : [exact(r.price_cents)].concat(r.price_from === 'few' ? `on ${r.price_lines} payments only` : [], r.moved_month ? `since ${day(r.moved_month + '-15').replace(' 15,', '')}; ${exact(r.moved_from_cents)} before` : [], r.price_from === 'list' && list ? 'from the price list it shares' : [],
      r.price_from === 'plan' && r.list_cents && Math.round(100 * (r.price_cents - r.list_cents) / r.list_cents) ? `${Math.abs(Math.round(100 * (r.price_cents - r.list_cents) / r.list_cents))}% ${r.price_cents < r.list_cents ? 'under' : 'over'} the price list it shares` : [], r.price_year !== year ? `its ${r.price_year} price` : []).join(' ');
  const listed = words => words.replace(/ (its \d+ price|since \w+ \d+;)/g, ', $1');       // as a card has the same words, in one sentence
  const older = (r, year, words, k) => words === NONE || !r.price_year || r.price_year === year ? words : `${words} in ${Number(r.price_year) + (k || 0)}`;
  // a plan's codes, what is kept apart and what changed, against Medicare's fee and against another plan's prices
  for(const name of ['plan', 'plan_against_plan', 'plan_moved']){
    const p = site(all), b = cases[name].body, y = b.price_year, other = b.against.kind === 'plan'; await p.open(); if(other) p.ctx.state.im.cmp = {kind: 'plan', pct: 100, with: CIGNA};
    await p.press('data-im="plan"', b.plan.plan_id); if(/data-im="all"/.test(p.html)) await p.press('data-im="all"');
    const drawn = tableAfter(p.html, 'im-codes');
    same(name + ' codes', drawn.map(r => ['code', 'part', 'place', 'clinician'].map(k => attr(r, k)).join('|')), b.rows.map(way));
    b.rows.forEach((r, n) => {
      const at = `${name} ${way(r)}`, medicare = older(r, y, exact(r.medicare_cents)) + (r.medicare_from === 'paid' ? ' what Medicare paid you' : ''), note = r.note ? [r.note] : [];
      const of = r.pct == null || !other && !r.at_charge ? '' : ` of ${r.at_charge ? 'your own charge, ' : ''}${exact(r.against_cents)}`;
      const front = [[r.family].concat(note).join(' '), where(r), WHO[r.clinician], String(r.units), priced(r, y, true)];
      same(at, wide(drawn[n]), r.price_from === 'differ' ? front : front.concat(medicare, part(r.pct) + of, exact(r.others_cents), r.change == null || r.price_year === y ? moved(r.change) : `${moved(r.change)} ${r.price_year - 1} to ${r.price_year}`, more(r.gain_cents)));
      const card = said(drawn[n]), words = priced(r, y, true).split(' ').slice(1).join(' ');
      same(at + ', its card', card, [r.family, [WHERE[r.place]].concat(r.part ? PART[r.part] : [], WHO[r.clinician]).join(', ')].concat(note,
        (r.price_cents == null ? priced(r, y, true) : exact(r.price_cents) + (words ? ` (${listed(words)})` : ''))
          + (r.medicare_cents == null ? '' : `${r.price_cents == null ? '. ' : ', '}Medicare ${exact(r.medicare_cents)}${r.price_year && r.price_year !== y ? ` in ${r.price_year}` : ''}`),
        r.pct == null ? [] : `${part(r.pct)} ${r.at_charge ? `of your own charge, ${exact(r.against_cents)}` : `of ${other ? 'the prices of ' + b.against.words : "Medicare's fee"}`}`,
        `${r.units} unit${r.units === 1 ? '' : 's'}${r.change == null ? '' : `, ${moved(r.change)} ${r.price_year === y ? 'since last year' : `from ${r.price_year - 1} to ${r.price_year}`}`}`, r.gain_cents == null ? [] : `${more(r.gain_cents)} a year at ${other ? 'the prices of ' + b.against.words : "Medicare's fee"}`).map(x => x.trim()));
    });
    const four = r => [r.code, r.family, where(r), WHO[r.clinician]];
    if(b.apart.length) same(name + ' apart', tableAfter(p.html, 'data-fold="apart"').map(tds), b.apart.map(r => four(r).concat(String(r.units), whole(r.allowed_cents), priced(r, y, true), older(r, y, exact(r.medicare_cents)))));
    if(b.changes.length) same(name + ' changes', tableAfter(p.html, 'data-fold="changes"').map(tds), b.changes.map(r => four(r).concat(older(r, y, exact(r.last_cents), -1), older(r, y, exact(r.price_cents)), moved(r.change), moved(r.medicare_change), whole(r.allowed_cents))));
    if(b.items.length){ await p.press('data-im="items"'); same(name + ' items', tableAfter(p.html, 'im-items').map(tds), b.items.map(i => [i.title, {work_now: 'Work now', waiting: 'Waiting for an answer'}[i.state], i.due ? `${day(i.due)} in ${i.days_left} days` : NONE, exact(i.cents)])); }
  }
  // one code at every insurer
  for(const name of ['code', 'code_one_way']){
    const b = copy(cases[name].body), y = b.price_year; b.rows.forEach((r, n) => { if(r.last_cents) r.last_cents -= 100 * (n + 1); });       // (or last year's could be this year's)
    const p = site(Object.assign({}, all, only(name, x => { x.rows = b.rows; }))); await p.open(); await p.ctx.imGo({view: 'code', code: b.code, sort: {k: 'price', dir: 1}, ...(name === 'code' ? {part: '', place: 'office', clinician: 'physician'} : {})});
    const drawn = tableAfter(p.html, 'class="im-t"');
    same(name + ' rows', drawn.map(r => [...r.matchAll(/ data-plan="([^"]*)"/g)].map(m => m[1])), b.rows.map(r => r.plans.map(q => q.plan_id)));
    b.rows.forEach((r, n) => { const price = priced(r, y, r.plans.length === 1), words = price.split(' ').slice(1).join(' ');
      same(`${name} ${r.name}`, wide(drawn[n]), [price].concat(r.price_from === 'differ' ? [] : part(r.pct), String(r.units), exact(r.last_cents)));
      same(`${name} ${r.name}, its card`, said(drawn[n]), [(r.price_cents == null ? price : exact(r.price_cents) + (words ? ` (${listed(words)})` : '')) + (r.pct == null ? '' : `, ${part(r.pct)} of Medicare's fee`),
        `${r.units} unit${r.units === 1 ? '' : 's'}${r.last_cents == null ? '' : `, ${exact(r.last_cents)} a year ago`}`]); });
  }
  // who is paid what, and the lines behind it
  { const p = site(all), b = cases.who.body, l = cases.lines.body; await p.open(); await p.press('data-im="plan"', MAPLE); await p.press('data-im="who"', 'data-code="99213"', 'data-clinician="physician"');
    same('who', tableAfter(p.html, 'class="im-who"').map(r => tds(r).slice(0, -1)), b.rows.map(r => [r.name, r.clinician ? WHO[r.clinician] : ''].concat(r.cells.map(c => c ? `${exact(c.per_cents)} (${c.lines}${c.lines < c.all_lines ? ` of ${c.all_lines}` : ''})` : NONE))));
    await p.press('data-im="lines"', 'data-who="1000000011"', 'data-office="Office B"');
    same('lines', tableAfter(p.html, 'im-lines').map(tds), l.rows.map(r => [day(r.service_date), r.clinician, r.office, String(r.units), exact(r.charge_cents), exact(r.allowed_cents), exact(r.paid_cents), exact(r.patient_cents), 'Open the claim'])); }
  // the meeting sheet: both halves and the file
  { const p = site(all), b = cases.sheet.body, y = b.price_year, q = b.parts[0]; await p.open(); await p.press('data-im="plan"', MAPLE); await p.press('data-im="sheet"');
    const [one, mine] = halves(p.html), four = r => [r.code, r.family, where(r), WHO[r.clinician]];
    same('to hand over', tableAfter(one, 'im-paper').map(tds), q.hand.rows.map(r => four(r).concat(String(r.units), exact(r.price_cents), exact(r.medicare_cents), part(r.pct), exact(r.medicare_next_cents), exact(r.last_cents), moved(r.change))));
    const own = r => four(r).concat(more(r.gain_cents), r.others_cents == null ? (r.others_n ? `only ${r.others_n} ${r.others_n === 1 ? 'has' : 'have'} a price` : 'none has a price') : `${exact(r.others_cents)} the middle of ${r.others_n}`);
    same('for you', tableAfter(mine, 'Ask for these first').map(tds), q.own.top.map(own)); same('for you, above', tableAfter(mine, 'already pays more').map(tds), q.own.above.map(own));
    const plainCents = c => c == null ? '' : (c / 100).toFixed(2), hundredths = x => x == null ? '' : (100 * x).toFixed(2) + '%';
    same('the file', p.run('imCsv(state.im.now.data)').split('\r\n').slice(1, 1 + q.hand.rows.length), q.hand.rows.map(r => [q.plans[0], r.code, r.family.includes(',') ? `"${r.family}"` : r.family, r.part ? PART[r.part] : 'Whole service', WHERE[r.place], WHO[r.clinician], r.units, plainCents(r.price_cents), r.price_year,
      plainCents(r.medicare_cents), r.medicare_cents == null ? '' : r.medicare_from === 'paid' ? 'what Medicare paid us' : 'published fee', hundredths(r.pct), plainCents(r.medicare_next_cents), plainCents(r.last_cents), hundredths(r.change)].join(',')));
    same('the sheet is of the newest year', q.hand.rows.map(r => r.price_year === y), q.hand.rows.map(() => true)); }
  ok('every_figure_drawn_is_the_answers', !off.length, off.length + ' wrong\n' + off.slice(0, 6).join('\n'));

  // ---------------------------------------------------------------- when something is missing
  const plain = async (name, meta, edit) => { const x = site({'/api/insurers': {status: cases[name].status, body: copy(cases[name].body)}}, meta); if(edit) edit(x); await x.open(); return x; };
  has('behind', (await plain('behind')).said, 'Figures of Dec 11. The newer analysis of Dec 12 is not in them: the last build stopped (ValueError).', '100%');
  for(const n of ['not_ready', 'serverless']){ const x = await plain(n); ok(n, x.said === 'Insurers ' + cases[n].body.message, x.said); }
  has('not_ready_leads_to_the_data_tab', (await plain('not_ready')).html, 'Press Sync and analyse now on <a href="#data">the Data tab</a>.');
  const gone = site(Object.assign({}, all, {[`/api/insurers/plan?plan=${MAPLE}`]: {status: 404, body: cases.unknown_plan.body}}));
  await gone.open(); await gone.press('data-im="plan"', MAPLE);
  has('unknown_plan', gone.said, '‹ All insurers', cases.unknown_plan.body.detail);
  await gone.press('data-im="back"');
  ok('unknown_plan_asks_the_list_again', gone.asked.filter(a => a[0] === '/api/insurers').length === 2 && /Start with/.test(gone.said), gone.asked);
  has('no_choice', (await plain('no_choice')).said, cases.no_choice.body.detail);
  const down = site(async () => { throw new TypeError('Failed to fetch'); });
  await down.open();
  has('no_answer', down.said, 'The site did not answer just now. Try again in a moment.', 'Try again');
  const short = site(only('list', b => { b.months = {from: '2026-06', to: '2026-11', n: 6}; }));
  await short.open();
  has('six_months', short.said, 'Payments of Jun to Nov 2026 (6 months).', 'about $4,210 more in those 6 months', 'Allowed, 6 months', "In 6 months at Medicare's fee", 'No payment from Jun to Nov 2026');
  hasNot('six_months_is_no_year', short.said.replace(/How these figures[\s\S]*/, ''), 'a year', 'A year', '12 months');
  // two or more plans go by their insurer and kind, one by its own name
  const led = async more => { const x = site(only('list', b => { Object.assign(b.lead, more); })); await x.open(); return x.said; };
  const none = site(only('list', b => { b.lead = {kind: 'none', insurer: 'Aetna', payer_kind: 'commercial', plans_n: 1, plan_id: MAPLE, name: 'Aetna commercial PPO', pct: 1.04, gain_cents: -500, insurer_part_cents: -400, patient_part_cents: -100, plan_gain_cents: -500}; }));
  await none.open();
  has('lead_none', none.said, "No insurer pays under Medicare's fee Every insurer you can negotiate with pays at least this, as far as its prices can be read. The lowest is Aetna commercial PPO, at 104%.");
  // "no insurer pays under it" is not said beside an insurer whose prices nobody can tell
  has('lead_none_that_can_be_compared', await led({kind: 'none', plans_n: 1, pct: 1.04, unread_n: 1, at_charge_n: 0}), "No insurer that can be compared pays under Medicare's fee Every insurer you can negotiate with pays at least this, as far as",
    'at 104%. Nothing is known yet of 1 other: too little of what it paid has a price.');
  has('lead_none_beside_several', await led({kind: 'none', pct: 1.04, unread_n: 2, at_charge_n: 1}), 'pays at least this, or your own average charge where that is lower, as far as its prices can be read.',
    'Nothing is known yet of 2 others: too little of what they paid has a price.');
  has('lead_none_together', await led({kind: 'none', insurer: 'United Funds', payer_kind: 'medicare_advantage', pct: 1.04}), "The lowest are United Funds' Medicare Advantage plans, at 104%.");
  const alone = await led({plans_n: 1});
  has('lead_one_plan', alone, 'Start with Aetna commercial PPO (MAPLE PPO) On the services you bill it, it pays 81% of Medicare\'s fee, or of your own average charge where that is lower.', 'the rest from patients. This is a contract question.');
  const empty = site(only('list', b => { b.lead = null; b.months = null; b.insurers = []; b.quiet = []; b.second = []; }));
  await empty.open();
  has('nothing_yet', empty.said, 'No full month of payments is on file yet.', 'No plan can be compared yet', 'No insurer of this kind paid you in these months.');

  // ---------------------------------------------------------------- the owner's password
  const LOCKED = {providers: {locked: true}};
  const l = site({'/api/insurers': all['/api/insurers']}, LOCKED);
  await l.open();
  ok('locked_asks_nothing', l.asked.length === 0 && l.ctx.state.im === null, l.asked);
  has('locked_words', l.said, 'The averages below are open to everyone who signs in. What each plan pays you for each code, and what each clinician is paid, is kept for the owner.');
  l.ctx.state.ownerKey = 'invented-owner-words'; l.ctx.state.pv = {};
  await l.open();
  ok('the_password_rides_along', l.asked.length === 1 && l.asked[0][1]['X-Owner-Password'] === 'invented-owner-words', l.asked);
  ok('a_view_is_held_while_open', !!l.ctx.state.im.now.data, 'nothing held');
  l.run('pvForget()');
  ok('the_lock_forgets', !l.ctx.state.im && l.ctx.state.ownerKey === '', JSON.stringify(l.ctx.state.im || '').slice(0, 200));
  for(const n of ['locked', 'wrong', 'blocked', 'unusable']){
    const x = await plain(n, LOCKED, y => { y.ctx.state.ownerKey = 'no'; y.ctx.state.pv = {}; });
    has('refused_' + n, x.said, "Type the owner's password to open it.", cases[n].body.detail);
    ok('refused_' + n + '_forgets', !x.ctx.state.im && x.ctx.state.ownerKey === '', 'held');
  }
  // an answer that comes after the lock, or after a newer question, is never kept or drawn
  let let1; const slow = site(a => a === '/api/insurers' ? new Promise(done => { let1 = () => done(all['/api/insurers']); }) : all['/api/insurers?against=others'], LOCKED);
  Object.assign(slow.ctx.state, {ownerKey: 'invented-owner-words', pv: {}});
  const first = slow.open();
  slow.run('pvForget()'); const before = slow.html; let1(); await first;
  ok('late_after_the_lock', !slow.ctx.state.im && slow.html === before, slow.said.slice(0, 200));
  slow.ctx.state.ownerKey = 'invented-owner-words';
  const second = slow.open(); await slow.change('against', 'others'); let1(); await second;
  has('late_after_a_newer_question', slow.said, 'A year at the middle of your other insurers');

  // typed on this page, with no other page of the owner's opened before: half an hour without use still closes it
  const typed = site({'/api/activity/unlock': {status: 200, body: {}}, '/api/insurers': all['/api/insurers']}, LOCKED);
  let idle = null; typed.ctx.setTimeout = (f, ms) => { if(ms === 30 * 60 * 1000) idle = f; return 1; };
  await typed.open(); typed.v.querySelector('#pvKey').value = 'invented-owner-words'; typed.v.querySelector('#pvUnlock').onsubmit({preventDefault(){}});
  await new Promise(done => setTimeout(done, 0)); await typed.open();
  ok('typed_here_it_opens', /Start with/.test(typed.said) && typed.asked[0][0] === '/api/activity/unlock' && typed.asked[1][1]['X-Owner-Password'] === 'invented-owner-words', typed.asked);
  idle && idle();
  ok('half_an_hour_without_use_forgets', idle && !typed.ctx.state.im && typed.ctx.state.ownerKey === '', 'held');

  // an answer that comes while a person is typing leaves the box, and the place in it, as they were
  const typing = site(all); await typing.open();
  const box = {dataset: {im: 'find'}, selectionStart: 2, closest: x => x.includes('[data-im]') ? box : null, focus(){ box.on = true; }, setSelectionRange(a){ box.at = a; }};
  typing.ctx.document.activeElement = box; typing.v.contains = () => true; typing.v.querySelectorAll = () => [box];
  typing.run('imDraw()');
  ok('typing_goes_on_where_it_was', box.on && box.at === 2, box.at);

  // ---------------------------------------------------------------- a value of the server is always escaped
  const bad = `"'><img src=x onerror=alert(1)>`;
  const spoil = x => typeof x === 'string' ? x + bad : Array.isArray(x) ? x.map(spoil) : x && typeof x === 'object' ? Object.fromEntries(Object.entries(x).map(([k, y]) => [k, ['price_from', 'medicare_from', 'negotiable', 'kind', 'place', 'part', 'clinician', 'fold'].includes(k) && !Array.isArray(y) ? y : spoil(y)])) : x;
  const word = x => typeof x === 'string' ? x + bad : x;
  const raw = [];
  for(const [name, c] of Object.entries(cases)){
    if(c.status !== 200) continue;
    const view = {plan_against_plan: 'plan', plan_moved: 'plan', who_moved: 'who', code_one_way: 'code', code_never: 'code', sheet_insurer: 'sheet'}[name] || (/^(list|behind|not_ready|serverless)/.test(name) ? 'list' : name);
    for(const keep of [true, false]){       // once with the words the page chooses by as they are, once with those spoiled too
      const body = spoil(c.body), x = site({});
      if(!keep) JSON.stringify(body, (k, y) => { if(y && typeof y === 'object' && !Array.isArray(y)) for(const j of ['place', 'part', 'clinician', 'state']) if(typeof y[j] === 'string') y[j] = word(y[j]); return y; });
      const now = {view, data: body, sort: {k: view === 'code' ? 'price' : 'gain', dir: -1}, find: '', show: 'all', all: true, items: true, plan: bad, code: bad};
      x.ctx.state.im = {now, trail: [{view: 'plan', data: spoil(cases.plan.body)}], cmp: {kind: 'plan', pct: 100, with: bad}, seq: 0};
      if(view === 'plan') now.open = {key: x.run('imRowKey')(body.rows[0]), data: spoil(cases.who.body), clinician: bad};
      let html = ''; try { html = x.ctx.imHtml(x.ctx.state.im); } catch(e){ raw.push(name + ': ' + e.message); }
      if(/<img|onerror=alert\(1\)>(?!&)/.test(html.replace(/&lt;img src=x onerror=alert\(1\)&gt;/g, ''))) raw.push(name + ': ' + html.match(/.{120}<img.{20}/));
      if(html && !html.includes('&lt;img src=x onerror=alert(1)&gt;')) raw.push(name + ': nothing planted was drawn');
      // an attribute never ends early: no tag holds a name that only a planted quote could have made
      for(const tag of html.match(/<[a-z][^>]*>/g) || []) if(/\s(src|onerror)=/.test(tag.replace(/"[^"]*"/g, '""'))) raw.push(name + ': ' + tag);
    }
  }
  ok('every_value_is_escaped', !raw.length, raw.slice(0, 4).join('\n'));

  finish(s.run('({parts: IM_PARTS, places: IM_PLACES, clinicians: IM_CLINICIANS, show: IM_SHOW, pct: IM_PCT, agree: IM_AGREE})'));
})().catch(e => { console.error(e); process.exit(1); });
