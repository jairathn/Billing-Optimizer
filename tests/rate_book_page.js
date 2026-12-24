// The rate book ("Average paid by payer and code") on the Insurers page, in the whole site (remitwatch/static) in Chromium: opened from
// the list, by #rates and by Go to; under the owner's lock; where there is no map of the plans; on a phone. Every answer is given here:
// the map's from tests/imap_answers.json, the rate book's from the file tests/test_one_place_for_prices.py writes. Run by that test:
// node rate_book_page.js <static dir> <the rate book's answers> [folder for pictures]. Prints {checks, wrong: {name: detail}}.
const fs = require('fs'), path = require('path');
const [dir, answers, shots] = process.argv.slice(2);
const cases = JSON.parse(fs.readFileSync(path.join(__dirname, 'imap_answers.json'), 'utf8'));
const book = JSON.parse(fs.readFileSync(answers, 'utf8'));        // {full, long, waiting, failed}
const NAME = 'Average paid by payer and code', WORD = 'invented owner words', out = {};
const ok = (name, cond, detail) => { out[name] = cond ? '' : 'wrong: ' + String(detail == null ? '' : typeof detail === 'string' ? detail : JSON.stringify(detail)).slice(0, 1200); };
const same = (name, got, want) => ok(name, JSON.stringify(got) === JSON.stringify(want), {got, want});
const has = (name, words, ...parts) => { const missing = parts.filter(p => !(p instanceof RegExp ? p.test(words) : words.includes(p))); ok(name, !missing.length, 'missing: ' + missing.join(' | ') + '\nin: ' + words.slice(0, 1500)); };
const norm = a => { const [p, q] = a.split('?'); return p + '?' + [...new URLSearchParams(q || '')].map(x => x.join('=')).sort().join('&'); };
const map = Object.fromEntries(Object.values(cases).filter(c => c.state === 'built').map(c => [norm(c.request), c]));

(async () => {
  const browser = await require('playwright').chromium.launch();
  // A site: is it locked, what the rate book answers (and once `until` is kept), and what the map does (none: {status, body} for every ask)
  async function site({locked = false, rates = book.full, until = null, none = null, wide = 1280, tall = 900, at = '#insurers'} = {}){
    const ctx = await browser.newContext({viewport: {width: wide, height: tall}, isMobile: wide < 500, hasTouch: wide < 500}), p = await ctx.newPage();
    const s = {p, asked: [], thrown: [], rates, none};
    p.on('pageerror', e => s.thrown.push(e.message));
    await p.route('**/*', async r => {
      const u = new URL(r.request().url()), on = u.pathname, json = (body, status) => r.fulfill({status: status || 200, json: body});
      if(u.hostname !== 'site.invalid') return r.abort();
      if(on === '/' || on.startsWith('/static/')){ const f = on === '/' ? 'index.html' : on.slice(8), file = path.join(dir, f);
        return fs.existsSync(file) ? r.fulfill({contentType: {js: 'text/javascript', css: 'text/css', html: 'text/html', svg: 'image/svg+xml'}[f.split('.').pop()] || 'application/octet-stream', body: fs.readFileSync(file)}) : r.fulfill({status: 404}); }
      s.asked.push(on + u.search);
      if(on === '/api/meta') return json({providers: {locked}});
      if(on === '/api/activity/unlock') return Object.values(r.request().headers()).includes(WORD) ? json({ok: true}) : json({detail: "That is not the owner's password."}, 403);
      if(on === '/api/ratebook') await until;
      if(on === '/api/ratebook') return s.rates.status ? json(s.rates.body, s.rates.status) : json(s.rates);
      if(on === '/api/payers' || on === '/api/providers') return json([]);
      if(on === '/api/summary') return json({years: [], by_signal: []});
      if(on.startsWith('/api/insurers')){
        if(locked && !Object.values(r.request().headers()).includes(WORD)) return json({detail: "Type the owner's password."}, 403);
        if(s.none) return json(s.none.body, s.none.status);
        const c = map[norm(on + u.search)];
        return c ? json(c.body, c.status) : json({detail: 'not in the test'}, 404);
      }
      return json({detail: 'not in the test'}, 404);
    });
    Object.assign(s, {
      go: async hash => { await p.goto('http://site.invalid/' + hash); await p.waitForSelector('#nav .nav-item', {state: 'attached'}); },
      text: () => p.evaluate(() => document.querySelector('#view').innerText.replace(/\s+/g, ' ').trim()),
      title: () => p.evaluate(() => (document.querySelector('#view h1') || {}).textContent),
      shot: name => shots ? p.screenshot({path: path.join(shots, name + '.png'), fullPage: true}) : null,
      book: () => p.waitForSelector('.rb-out table'),
      list: () => p.waitForSelector('.im-t'),
      // what a phone has to push sideways, what sticks out of the page, and the cells that do not say what they are
      fits: () => p.evaluate(() => { const w = document.documentElement.clientWidth;
        return {wide: document.documentElement.scrollWidth - w, out: [...document.querySelectorAll('#view *')].filter(e => e.getClientRects().length && e.getBoundingClientRect().right > w + 1).map(e => e.tagName + '.' + e.className).slice(0, 4),
          pushed: [...document.querySelectorAll('#view *')].filter(e => e.scrollWidth > e.clientWidth + 1 && /auto|scroll/.test(getComputedStyle(e).overflowX)).map(e => e.className).slice(0, 4),
          unsaid: [...document.querySelectorAll('#view .rb-out tbody tr:not(.rb-code)')].flatMap(r => [...r.cells].slice(1)).filter(c => c.textContent && getComputedStyle(c, '::before').content === 'none').length}; }),
      close: () => ctx.close()});
    await s.go(at);
    return s;
  }
  const clean = (name, s) => ok(name + '_throws_nothing', !s.thrown.length, s.thrown);

  // ---------------------------------------------------------------- the menu, and #rates where nothing is locked
  let s = await site({at: '#rates'}); await s.book();
  const menu = await s.p.evaluate(() => { const g = {}; let on = ''; document.querySelectorAll('#nav .nav-label, #nav a.nav-item:not(.sub)').forEach(e => { if(e.matches('.nav-label')) on = e.querySelector('span').textContent; else (g[on] = g[on] || []).push(e.querySelector('span').textContent); }); return g; });
  ok('the_menu', JSON.stringify([menu.Insights, menu.Owner]) === JSON.stringify([['Bigger wins', 'Progress', 'Insurers', 'Analysis'], ['Write-off policy', 'Providers', 'Calculator']]), menu);
  ok('rates_opens_insurers_at_the_book', await s.title() === NAME && await s.p.evaluate(() => location.hash) === '#insurers' && await s.p.evaluate(() => document.querySelector('#nav .active').textContent) === 'Insurers', [await s.title(), await s.p.evaluate(() => location.hash)]);
  let t = await s.text();
  // everything the Rates page said
  has('what_it_is', t, "What each insurer allows per unit of each code, and what you actually collect, by payer and plan type. From every line a primary payer paid at its full rate, payments through Nov 30, 2026.", "It averages every payment under a payer's name.", "Each plan's own price is on the list of insurers.");
  has('its_headings', t, 'Code Payer Plan Lines Collected (allowed) per unit This year\'s median allowed vs Medicare Short of allowed, all lines');
  has('its_rows', t, '11102 Medicare Part B allowed $90.00 in 2026', '99213 Medicare Part B allowed $100.00 in 2026', '11102 Blue Cross Test PPO 40 $79.00 ($80.00) $80.00 89% 2 lines, $20.00 with no reason given $10.00 named reductions',
    '99213 Medicare Test Medicare Part B 1,200 $98.00 ($100.00) $100.00 100% $2,400.00 Medicare sequestration and quality adjustments', '99213 Harbor Test HMO 30 $115.00 ($115.00) $115.00 115% none', '99213 Quality Test Medicare Part B 25 $101.00 ($100.00) none this year $25.00 added by quality-program bonuses, net of sequestration', '4 rows.');
  has('every_line', t, "Every line accounted for Each remittance line in the store is counted once, in the table or in the one reason it was left out. These add up to the store's 1,500 lines and $120,000.00 paid, to the cent. Not counted twice: 1 line ($64.00 paid) on earlier copies of remittances the payer sent again. Their claims are counted once, on the copy that stands.", 'Lines Count Insurer paid In the table 1,295 $110,000.00 Paid as second payer, reversed, or denied 205 $10,000.00');
  ok('the_colours', await s.p.evaluate(() => [...document.querySelectorAll('.rb-out td .rb-low, .rb-out td .rb-high')].map(e => e.className + ' ' + e.textContent).join('|')) === 'rb-low 89%|rb-low 2 lines, $20.00 with no reason given|rb-high 115%', await s.p.evaluate(() => document.querySelector('.rb-out').innerText));
  ok('the_help_waits', !/When the payer keeps its word/.test(t), 'shown at once');
  await s.p.click('[data-rb="help"]');
  has('the_help', await s.text(), 'Collected (allowed). The first figure is what you actually got for one unit', 'Gap. When collected is less than allowed', "This year's median allowed and vs Medicare. The middle allowed amount this year", "What this cannot show. Whether the allowed amount matches your contract. The remittance only carries the payer's own figure. Add the contract under Your contracts, and each payment is checked against it.");
  await s.shot('book-help');
  ok('the_help_says_it_is_open', await s.p.getAttribute('[data-rb="help"]', 'aria-expanded') === 'true');
  await s.p.click('[data-rb="help"]');
  // the boxes: words of two parts, the place in a word, the answer over the table, nothing found, Clear
  await s.p.type('[data-rb="payer"]', 'blue cross');
  ok('a_name_of_two_words_can_be_typed', await s.p.inputValue('[data-rb="payer"]') === 'blue cross' && /1 row\./.test(await s.text()), await s.p.inputValue('[data-rb="payer"]'));
  ok('one_insurer_has_no_headings_by_code', await s.p.locator('.rb-code').count() === 0);
  await s.p.fill('[data-rb="payer"]', ''); await s.p.type('[data-rb="code"]', '9213');
  has('a_code_is_found_by_its_first_figures', await s.text(), 'Nothing matches. Clear a box to see more.');
  await s.p.press('[data-rb="code"]', 'Home'); await s.p.type('[data-rb="code"]', '9');
  await s.p.type('[data-rb="plan"]', 'medicare');
  t = await s.text();
  ok('typing_in_the_middle_of_a_word', await s.p.inputValue('[data-rb="code"]') === '99213', await s.p.inputValue('[data-rb="code"]'));
  has('the_answer', t, '99213 · any insurer · medicare · 1,225 paid lines $98.06 ($100.00 allowed) Insurer paid $78.48, the patient owed $19.58. Every line adds up to the allowed amount or carries the reason it does not. Medicare Part B allowed $100.00 for this code in 2026.', '2 rows.');
  await s.p.fill('[data-rb="code"]', '11102'); await s.p.fill('[data-rb="plan"]', ''); await s.p.fill('[data-rb="payer"]', 'Blue');
  has('the_answer_with_a_gap', await s.text(), '11102 · Blue · 40 paid lines $79.00 ($80.00 allowed) Insurer paid $60.00, the patient owed $19.00. 2 lines came up $20.00 short with no reason on the remittance.');
  await s.p.fill('[data-rb="payer"]', 'nobody');
  has('nothing_matches', await s.text(), 'Nothing matches. Clear a box to see more.', '0 rows.');
  await s.p.click('[data-rb="clear"]');
  ok('clear', /4 rows\./.test(await s.text()) && await s.p.inputValue('[data-rb="payer"]') === '' && await s.p.inputValue('[data-rb="code"]') === '', await s.text());
  ok('it_prints', await s.p.evaluate(() => !document.querySelector('#view .rb-out').closest('.no-print') && !document.querySelector('#view .im-on-paper')));
  await s.shot('book-laptop');
  // its help leads to the contracts
  await s.p.click('[data-rb="help"]'); await s.p.click('.rb-help button:has-text("Your contracts")'); await s.p.waitForFunction(() => state.im && state.im.now.view === 'contracts');
  ok('the_help_leads_to_the_contracts', s.asked.at(-1) === '/api/insurers/contracts', s.asked.slice(-3)); await s.p.goBack(); await s.book(); await s.p.click('[data-rb="help"]');
  // the way back is the list, and what is typed is kept for the next look
  await s.p.fill('[data-rb="code"]', '99213');
  await s.p.click('.im-back button'); await s.list();
  ok('its_way_back_is_the_list', await s.title() === 'Insurers' && /Start with/.test(await s.text()), await s.title());
  await s.p.click('.im-more button:has-text("' + NAME + '")'); await s.book();
  ok('a_button_of_the_list_opens_it', await s.title() === NAME && await s.p.inputValue('[data-rb="code"]') === '99213' && /3 rows\./.test(await s.text()), await s.title());
  await s.p.goBack(); await s.list();
  ok('the_browsers_back_is_the_list', await s.title() === 'Insurers', await s.title());
  await s.p.click('.im-more button:has-text("' + NAME + '")'); await s.book();
  await s.p.click('.im-back button'); await s.list();
  ok('the_pages_own_back_too', await s.title() === 'Insurers', await s.title());
  // a link of another page to Insurers leads to the prices of the plans, not to the averages left open; the sidebar too
  await s.p.click('.im-more button:has-text("' + NAME + '")'); await s.book();
  await s.p.evaluate(() => { location.hash = 'payers'; }); await s.p.waitForSelector('#byPayer');
  ok('findings_by_payer_and_clinician', await s.p.evaluate(() => document.querySelector('#pageTitle').textContent) === 'Findings by payer and clinician' && /By payer .*By rendering provider/.test(await s.text()), await s.p.evaluate(() => document.querySelector('#pageTitle').textContent));
  await s.p.click('#view a[href="#insurers"]'); await s.list();
  ok('a_link_to_insurers_opens_its_list', await s.title() === 'Insurers', await s.title());
  await s.p.click('.im-more button:has-text("' + NAME + '")'); await s.book();
  await s.p.click('#nav a[data-tab="insurers"]'); await s.list();
  ok('the_sidebar_opens_its_list', await s.title() === 'Insurers', await s.title());
  // Go to
  await s.p.keyboard.press('Control+k'); await s.p.keyboard.type('rates'); await s.p.waitForTimeout(150); await s.p.keyboard.press('Enter'); await s.book();
  ok('go_to_finds_it', await s.title() === NAME, await s.title());
  clean('open', s); await s.close();

  // the address #rates typed while something is open there: a step in from it. The browser's Back leads to it at the first press, then on as if nobody had typed
  const PLAN = '8ff98891897e', type = async s => { await s.p.evaluate(() => { location.hash = 'rates'; }); await s.book(); await s.p.waitForTimeout(60); };
  const at = async (s, words) => { await s.p.waitForFunction(w => (document.querySelector('#view h1') || document.querySelector('#pageTitle')).textContent === w, words, {timeout: 4000}).catch(() => {});
    return s.p.evaluate(() => [(document.querySelector('#view h1') || document.querySelector('#pageTitle')).textContent, location.hash]); };
  const steps = async (s, ...words) => { const got = [], want = []; for(const [w, hash] of words){ await s.p.goBack().catch(() => {}); got.push(await at(s, w)); want.push([w, hash || '#insurers']); } return [JSON.stringify(got) === JSON.stringify(want), {got, want}]; };
  s = await site({at: '#payers', tall: 420}); await s.p.waitForSelector('#byPayer');
  await s.p.click('#nav a[data-tab="insurers"]'); await s.list();
  await s.p.locator('#view button[data-im="plan"]').first().click(); await s.p.waitForSelector('.im-codes');
  const plan = await s.title(); await s.p.evaluate(() => window.scrollTo(0, 150)); await type(s);
  const over = () => s.p.evaluate(() => [document.querySelector('#view h1').textContent, document.querySelector('.im-back').textContent, scrollY, document.activeElement === document.querySelector('#view h1'), location.hash]);
  same('rates_from_a_plan', await over(), [NAME, '\u2039 ' + plan, 0, true, '#insurers']);
  await s.p.goBack(); const first = await at(s, plan);
  same('back_is_the_plan_where_it_was', [first, await s.p.evaluate(() => scrollY)], [[plan, '#insurers'], 150]);
  ok('then_the_list_and_the_page_before', ...await steps(s, ['Insurers'], ['Findings by payer and clinician', '#payers']));
  // the page's own way back does the same, and leaves the browser's in step with it
  await s.p.evaluate(plan => imOpen({view: 'plan', plan, sort: {k: 'gain', dir: -1}}), PLAN); await s.p.waitForSelector('.im-codes');
  const opened = await s.title(); await type(s); await s.p.click('.im-back button');
  same('its_own_way_back_too', await at(s, opened), [opened, '#insurers']);
  ok('then_the_page_it_was_opened_from', ...await steps(s, ['Findings by payer and clinician', '#payers']));
  // typed once more while they are open; from the list; and with an item opened and closed over the plan
  await s.p.evaluate(plan => imOpen({view: 'plan', plan, sort: {k: 'gain', dir: -1}}), PLAN); await s.p.waitForSelector('.im-codes');
  await type(s); await type(s);
  ok('typed_twice_is_one_step', ...await steps(s, [opened], ['Findings by payer and clinician', '#payers']));
  await s.p.click('#nav a[data-tab="insurers"]'); await s.list(); await type(s);
  ok('from_the_list', ...await steps(s, ['Insurers'], ['Findings by payer and clinician', '#payers']));
  await s.p.click('#nav a[data-tab="insurers"]'); await s.list(); await s.p.locator('#view button[data-im="plan"]').first().click(); await s.p.waitForSelector('.im-codes');
  await s.p.evaluate(() => { openDetail('a'.repeat(24)); closeDetail(); }); await type(s);
  ok('after_an_items_panel', ...await steps(s, [plan], ['Insurers'], ['Findings by payer and clinician', '#payers']));
  // from another page they are a page of their own: nothing of Insurers is behind them but its list
  await s.p.goForward(); await s.p.waitForSelector('.im-page'); await s.p.evaluate(() => { location.hash = 'payers'; }); await s.p.waitForSelector('#byPayer'); await type(s);
  same('from_another_page_the_list_is_behind_them', await s.p.evaluate(() => document.querySelector('.im-back').textContent), '\u2039 All insurers');
  ok('and_back_is_that_page', ...await steps(s, ['Findings by payer and clinician', '#payers']));
  clean('typed', s); await s.close();

  // a page opened at a plan by another page (imOpen), a step further and back: the way back never leaves by itself
  s = await site({at: '#today'}); await s.p.waitForTimeout(300);
  await s.p.evaluate(plan => imOpen({view: 'plan', plan, sort: {k: 'gain', dir: -1}}), '8ff98891897e'); await s.p.waitForSelector('.im-codes');
  await s.p.evaluate(() => IM_ACTS.code({code: '99213', part: '', place: 'office', clinician: 'physician'})); await s.p.waitForFunction(() => /at every insurer/.test(document.querySelector('#view h1').textContent));
  await s.p.goBack(); await s.p.waitForSelector('.im-codes');
  await s.p.click('.im-back button'); await s.list();
  ok('from_a_plan_opened_elsewhere_back_is_the_list', await s.title() === 'Insurers' && await s.p.evaluate(() => location.hash) === '#insurers', [await s.title(), await s.p.evaluate(() => location.hash)]);
  await s.p.evaluate(plan => imOpen({view: 'plan', plan, sort: {k: 'gain', dir: -1}}), '8ff98891897e'); await s.p.waitForSelector('.im-codes');
  await s.p.evaluate(() => IM_ACTS.code({code: '99213', part: '', place: 'office', clinician: 'physician'})); await s.p.waitForFunction(() => /at every insurer/.test(document.querySelector('#view h1').textContent));
  await s.p.click('#nav a[data-tab="insurers"]'); await s.list();
  ok('the_sidebar_from_there_too', await s.title() === 'Insurers' && await s.p.evaluate(() => location.hash) === '#insurers', [await s.title(), await s.p.evaluate(() => location.hash)]);
  clean('opened_elsewhere', s); await s.close();

  // ---------------------------------------------------------------- with the owner's password asked
  s = await site({locked: true}); await s.book();
  t = await s.text();
  has('locked_says_what_is_kept_and_shows_the_averages', t, "Insurers The averages below are open to everyone who signs in. What each plan pays you for each code, and what each clinician is paid, is kept for the owner. Type the owner's password to open it.", NAME, "Each plan's own price opens with the owner's password, above.", '99213 Medicare Test Medicare Part B 1,200', 'Every line accounted for');
  ok('locked_asks_nothing_of_the_map', !s.asked.some(a => a.startsWith('/api/insurers')) && s.asked.filter(a => a === '/api/ratebook').length === 1, s.asked);
  ok('the_password_has_the_focus', await s.p.evaluate(() => document.activeElement.id) === 'pvKey');
  await s.shot('locked-laptop');
  const helpIn = async s_ => { await s_.p.click('[data-rb="help"]'); const words = await s_.text(), buttons = await s_.p.locator('.rb-help button').count(); await s_.p.click('[data-rb="help"]'); return [words, buttons]; };
  const [kept, noWay] = await helpIn(s); has('locked_help', kept, "The remittance only carries the payer's own figure. The owner can add the contract under Your contracts, which opens with the owner's password: each payment is then checked against it."); ok('locked_help_has_no_button', noWay === 0, noWay);
  await s.p.fill('[data-rb="code"]', '11102');
  await s.p.fill('#pvKey', 'something else'); await s.p.press('#pvKey', 'Enter'); await s.p.waitForSelector('.pv-unlock .sev-medium');
  ok('a_wrong_password_keeps_the_averages', /That is not the owner's password/.test(await s.text()) && /1 row\./.test(await s.text()) && await s.p.inputValue('[data-rb="code"]') === '11102' && s.asked.filter(a => a === '/api/ratebook').length === 1, await s.text());
  await s.p.fill('#pvKey', WORD); await s.p.press('#pvKey', 'Enter'); await s.list();
  ok('the_password_opens_the_map', await s.title() === 'Insurers' && /Start with/.test(await s.text()) && await s.p.locator('.rb-book').count() === 0, await s.title());
  await s.p.click('.im-more button:has-text("' + NAME + '")'); await s.book();
  await s.p.click('#lockBtn'); await s.p.waitForSelector('#pvKey'); await s.book();
  ok('the_lock_closes_the_map_and_leaves_the_averages', /1 row\./.test(await s.text()) && await s.p.evaluate(() => !state.im && !state.ownerKey), await s.text());
  clean('locked', s); await s.close();
  // averages that come while the password is typed leave the box, its words and the place in them as they are
  for(const at of ['#insurers', '#rates']){
    let give; s = await site({locked: true, at, until: new Promise(done => { give = done; })}); await s.p.waitForSelector('.rb-book');
    await s.p.click('#pvKey'); await s.p.type('#pvKey', 'words typd'); await s.p.press('#pvKey', 'ArrowLeft'); await s.p.evaluate(() => window.scrollTo(0, 0));
    const was = await s.p.locator('.rb-out').count(); give(); await s.book(); await s.p.keyboard.type('e');
    same('late_averages_leave_the_password_box_' + at.slice(1), [was, await s.p.evaluate(() => { const b = document.querySelector('#pvKey'); return [document.activeElement === b, b.value, b.selectionStart, scrollY]; })], [0, [true, 'words typed', 10, 0]]);
    clean('late' + at, s); await s.close();
  }
  // half an hour without use
  s = await site({locked: true, at: '#today'}); await s.p.clock.install(); await s.go('#insurers'); await s.p.waitForSelector('#pvKey');
  await s.p.fill('#pvKey', WORD); await s.p.press('#pvKey', 'Enter'); await s.p.waitForSelector('.im-t');
  await s.p.clock.fastForward(29 * 60 * 1000); await s.p.waitForTimeout(100);
  const at29 = await s.p.locator('#pvKey').count();
  await s.p.clock.fastForward(2 * 60 * 1000); await s.p.waitForSelector('#pvKey'); await s.book();
  ok('half_an_hour_closes_it', at29 === 0 && /kept for the owner/.test(await s.text()) && /99213 Medicare Test/.test(await s.text()), at29);
  await s.close();
  // the averages under the lock are held for ten minutes: opened again within them the page asks nothing, after them for what they are now
  s = await site({locked: true}); await s.book();
  const asks = () => s.asked.filter(a => a === '/api/ratebook').length;
  const again = async () => { await s.p.evaluate(() => { location.hash = 'more'; }); await s.p.waitForFunction(() => !document.querySelector('.rb-book')); await s.p.evaluate(() => { location.hash = 'insurers'; }); await s.book(); await s.p.waitForTimeout(200); };
  await again(); const held = asks();
  s.rates = Object.assign({}, book.full, {rows: book.full.rows.slice(0, 2)}); await s.p.evaluate(() => { state.rb.at -= 10 * 60 * 1000; }); await again();
  ok('held_ten_minutes_then_asked_again', held === 1 && asks() === 2 && /2 rows\./.test(await s.text()), [held, asks(), await s.text()]); clean('held', s); await s.close();
  // #rates on a locked site: the averages are what was asked for; the password then opens the map at its list
  s = await site({locked: true, at: '#rates'}); await s.book();
  const seen = await s.p.evaluate(() => { const h = document.querySelector('.rb-head h2'), r = h.getBoundingClientRect(); return {on: document.activeElement === h, top: r.top, tall: innerHeight, hash: location.hash}; });
  ok('rates_on_a_locked_site_shows_the_averages', seen.on && seen.top >= 0 && seen.top < seen.tall && seen.hash === '#insurers' && /99213 Medicare Test/.test(await s.text()), seen);
  await s.p.fill('#pvKey', WORD); await s.p.press('#pvKey', 'Enter'); await s.list();
  ok('and_the_password_opens_the_list', await s.title() === 'Insurers', await s.title());
  clean('locked_rates', s); await s.close();
  // a plan named by another page waits for the password
  s = await site({locked: true, at: '#today'}); await s.p.waitForTimeout(300);
  await s.p.evaluate(plan => imOpen({view: 'plan', plan, sort: {k: 'gain', dir: -1}}), '8ff98891897e'); await s.p.waitForSelector('#pvKey');
  await s.p.fill('#pvKey', WORD); await s.p.press('#pvKey', 'Enter'); await s.p.waitForSelector('.im-codes');
  ok('a_plan_asked_for_opens_after_the_password', /Aetna/.test(await s.title()), await s.title());
  await s.close();

  // ---------------------------------------------------------------- no map on this site, and averages that are not there yet
  const none = {status: 200, body: {ready: false, message: 'The insurer map is made by the next analysis. Press Sync and analyse now on the Data tab.'}};
  s = await site({none}); await s.book();
  has('no_map_shows_the_averages', await s.text(), 'Insurers The insurer map is made by the next analysis.', NAME, '99213 Medicare Test Medicare Part B 1,200', 'Every line accounted for');
  await s.shot('no-map-laptop'); const [bare, none9] = await helpIn(s); has('no_map_help', bare, "The remittance only carries the payer's own figure. Compare this year's median with the fee schedule in the contract."); ok('no_map_help_names_no_page_that_is_not_there', !/Your contracts/.test(bare) && none9 === 0, bare);
  clean('no_map', s); await s.close();
  s = await site({none, rates: {status: 500, body: {detail: 'The site could not answer.'}}}); await s.p.waitForSelector('[data-rb="again"]');
  has('an_error_is_said', await s.text(), 'The site could not answer. Try again');
  s.rates = book.full; await s.p.click('[data-rb="again"]'); await s.book();
  has('try_again', await s.text(), '99213 Medicare Test Medicare Part B 1,200'); clean('error', s); await s.close();
  s = await site({rates: book.waiting, at: '#rates'}); await s.p.waitForSelector('.rb-book');
  has('not_made_yet', await s.text(), NAME, 'The rate book is built by the next analysis run. Come back once it has run.');
  ok('it_is_its_own_page_all_the_same', await s.title() === NAME && !/undefined/.test(await s.text()), await s.text()); clean('waiting', s); await s.close();
  s = await site({rates: book.failed, at: '#rates'}); await s.p.waitForSelector('.rb-book');
  has('could_not_be_made', await s.text(), "The rate book could not be built in the last run. The Data tab's logs say why; the next run tries again."); await s.close();
  s = await site({rates: book.long, at: '#rates'}); await s.book();
  ok('a_long_table_says_what_it_leaves_out', /Showing the first 1,500 of 1,600 rows\. Type a code or insurer to narrow it\./.test(await s.text()) && await s.p.locator('.rb-out tbody tr:not(.rb-code)').count() === 1500, (await s.text()).slice(-600)); await s.close();

  // ---------------------------------------------------------------- a phone
  for(const [name, how, wait] of [['book', {at: '#rates'}, '.rb-out table'], ['locked', {locked: true}, '.rb-out table'], ['no_map', {none}, '.rb-out table'], ['list', {}, '.im-t']]){
    s = await site(Object.assign({wide: 390, tall: 844}, how)); await s.p.waitForSelector(wait); await s.p.waitForTimeout(150);
    const f = await s.fits();
    ok(name + '_on_a_phone', f.wide <= 0 && !f.out.length && !f.pushed.length && !f.unsaid, f);
    await s.shot(name + '-phone');
    if(name === 'book'){ await s.p.click('[data-rb="help"]'); await s.p.type('[data-rb="code"]', '11102'); await s.p.type('[data-rb="payer"]', 'blue'); await s.p.waitForTimeout(50); const g = await s.fits();
      ok('its_answer_and_help_on_a_phone', g.wide <= 0 && !g.out.length && !g.pushed.length, g); await s.shot('answer-phone'); }
    if(name === 'locked'){ // the phone's menu: More, then Insurers
      await s.p.click('.tabbar [data-act="more"]'); await s.p.waitForTimeout(250); await s.p.locator('#nav a[data-tab="insurers"]:visible').first().click(); await s.p.waitForSelector('#pvKey');
      ok('the_phones_menu', await s.p.evaluate(() => location.hash) === '#insurers'); }
    clean(name + '_phone', s); await s.close();
  }
  await browser.close();
  const wrong = Object.fromEntries(Object.entries(out).filter(([, d]) => d));
  console.log(JSON.stringify({checks: Object.keys(out).length, wrong}));
  process.exit(Object.keys(wrong).length ? 1 : 0);
})().catch(e => { console.log(JSON.stringify({checks: Object.keys(out).length, wrong: Object.assign(Object.fromEntries(Object.entries(out).filter(([, d]) => d)), {stopped: String(e.stack || e).slice(0, 1500)})})); process.exit(1); });
