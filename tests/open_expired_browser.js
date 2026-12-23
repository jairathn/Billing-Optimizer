// Who & what and Payers & rates in a browser (Playwright, Chromium), on the invented store of tests/test_open_and_expired.py,
// which starts it. Usage: node open_expired_browser.js <port> <user> <password> [<folder for screenshots>]. It presses the
// figures as a person does and reads the list each opens: the list's own count line must say what the figure says. Prints
// one JSON line {checks: {name: how many figures pressed}, fails: [...]}; exit 1 when one fails. Screenshots, when a folder
// is given, are for a person's own look: never committed. Every payer, clinician and amount is invented.
//   who_open       the page as it opens (findings with status Open): Open, Expired and the rest of each row, and the totals
//   who_all        every status: Still appealable, Paid back and Lost too
//   who_adds_up    on each row and in the totals Open, Expired and what is done or accepted add up to the dollars of what nobody closed
//   who_row        a click on a row lists the row's findings, whether the page can be narrowed to it or not
//   who_cells      two dimensions: a cell lists its findings, and an expired cell the expired ones alone
//   who_many       more rows and columns than two dimensions can draw: the largest of what the cells show are drawn, and the table
//                  says that it leaves some out
//   who_unlisted   the server's answer holds its largest rows alone: what stands in the others is said, for the totals count it
//   who_clear      the whole list comes back, and another status takes the picked figure away
//   who_export     the export of a figure's list holds as many findings as the list
//   pay_figures    Payers & rates, both tables: every figure of every row, the owner's work too
//   pay_worklist   a payer's name opens its Worklist
//   overview       the tiles Appealable and Correctable billing errors leave out what expired and name it; so does the total
//   other_tables   Progress by payer and the three tables of Downcoding draw the same two columns, split the same way
//   focus          a press moves the focus to the heading of the list it opened, which names the figure
//   sideways       neither page scrolls sideways, at a desk or on a phone
const { chromium } = require('playwright');
const fs = require('fs');
const [port, user, pass, shots] = process.argv.slice(2);
const base = `http://127.0.0.1:${port}/`;

(async () => {
  const browser = await chromium.launch();
  const fails = [], checks = {};
  const say = (name, ok, why) => { checks[name] = (checks[name] || 0) + 1; if (!ok) fails.push(`${name}: ${why}`); };
  const open = async (width, height) => {
    const ctx = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: 1, acceptDownloads: true, httpCredentials: { username: user, password: pass } });
    await ctx.addInitScript(() => { try { localStorage.setItem('rw:guide:v1', '1'); localStorage.setItem('rw:person', 'Quorvalda Tisbenwick'); } catch (e) {} });
    const page = await ctx.newPage();
    page.on('pageerror', e => fails.push('pageerror: ' + e.message));
    return page;
  };
  const shot = async (page, name) => { if (shots) await page.screenshot({ path: `${shots}/${name}.png`, fullPage: true }); };
  // a page drawn: the app's own render() has ended (a box chosen or a row pressed starts it at once)
  const go = async (page, tab) => {
    await page.goto(base + '#' + tab); await page.waitForFunction(() => typeof render === 'function' && typeof state === 'object');
    await page.evaluate(() => { if (window.drawing !== undefined) return; const draw = render; window.drawing = 0;
      window.render = async (...a) => { window.drawing++; try { return await draw(...a); } finally { window.drawing--; } }; });
    await page.evaluate(() => window.render()); await settled(page); };
  const settled = page => page.waitForFunction(() => window.drawing === 0);
  const num = s => Number(String(s).replace(/[$,]/g, ''));
  // the list's count line: "12 findings · $4,000 · Expired $1,000 · Paid back $300"
  const list = async page => { await settled(page); await page.waitForSelector('.listTotal'); return page.$eval('.listTotal', e => { const t = e.textContent, one = w => (t.match(new RegExp(w + ' \\$([\\d,]+)')) || [])[1];
    return { n: t.match(/^([\d,]+) findings/)[1], cents: (t.match(/· \$([\d,]+)/) || [])[1] || '0', open: one('Open'), expired: one('Expired'), paid: one('Paid back'),
             title: e.closest('.panel').querySelector('h2').textContent, chips: [...e.closest('.panel').querySelectorAll('tbody .chip')].map(c => c.textContent) }; }); };
  // press every figure in `sel`, one at a time, and hold its list against it. `redo` puts the page back as it was where a press changed it
  const press = async (page, sel, name, only) => {
    const n = await page.locator(sel).count();
    for (let i = 0; i < n; i++) {
      const b = page.locator(sel).nth(i), part = await b.getAttribute('data-part'), text = await b.textContent(), said = await b.getAttribute('aria-label');
      if (only && !only.includes(part)) continue;
      await b.click();
      const got = await list(page), want = num(text);
      // Findings and Lost are counts; what was paid back is what came, beside what was asked for; the rest are dollars
      const same = /^\$/.test(text) ? (part === 'paid' ? num(got.paid) === want : num(got.cents) === want) : num(got.n) === want;
      say(name, same && num(got.n) > 0, `${said} opened ${JSON.stringify({ ...got, chips: undefined })}`);
      if (part === 'expired') say(name, got.chips.length && got.chips.every(c => c === 'expired'), `${said}: the list calls them ${[...new Set(got.chips)]}`);
      if (part === 'open') say(name, got.chips.length && !got.chips.includes('expired'), `${said}: an expired item in it`);
      const on = await page.evaluate(() => document.activeElement && document.activeElement.textContent);
      say('focus', on === got.title && got.title.startsWith(said.split(/[,:]/)[0]), `${said}: the focus is on "${on}", the list is headed "${got.title}"`);
    }
    return n;
  };
  const choose = async (page, sel, value) => { await page.selectOption(sel, value); await settled(page); };
  const sideways = async (page, name) => say('sideways', await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth) <= 0, name);
  // the table's rows as shown: {findings, dollars, open, expired}
  const rows = page => page.$$eval('#exBody table', ([t]) => { const heads = [...t.querySelectorAll('thead th')].map(h => h.textContent.trim());
    const n = c => Number(c.textContent.replace(/[$,]/g, ''));
    return [...t.querySelectorAll('tbody tr.row')].map(tr => { const c = tr.children; return { n: n(c[heads.indexOf('Findings')]), cents: n(c[heads.indexOf('Dollars')]),
      open: n(c[heads.indexOf('Open')]), expired: n(c[heads.indexOf('Expired')]) }; }); });
  try {
    const page = await open(1280, 900);
    // ------------------------------------------------------------------------------------------------ Who & what
    await go(page, 'explorer');
    await choose(page, '#exFam', 'all'); await choose(page, '#exDim', 'payer');
    await shot(page, 'who-open');
    let rs = await rows(page);
    const head = await page.textContent('#exTotal'), of = w => num((head.match(new RegExp(w + ' (\\$[\\d,]+)')) || [])[1]);
    // with the status Open every finding is one nobody closed: open, expired, or done or accepted, which the totals and each row's bar name
    const over = await page.$$eval('#exBody .bar.two', bs => bs.map(b => Number((b.title.match(/, \$([\d,]+) done or accepted$/) || ['', 'x'])[1].replace(/,/g, ''))));
    rs.forEach((r, i) => say('who_adds_up', r.expired > 0 && r.open > 0 && over[i] > 0 && Math.abs(r.open + r.expired + over[i] - r.cents) <= 2, JSON.stringify([r, over[i]])));
    say('who_adds_up', Math.abs(of('Open') - rs.reduce((a, r) => a + r.open, 0)) <= rs.length && Math.abs(of('Expired') - rs.reduce((a, r) => a + r.expired, 0)) <= rs.length
      && Math.abs(of('Done or accepted') - over.reduce((a, x) => a + x, 0)) <= rs.length, head);
    say('who_adds_up', rs.every((r, i) => !i || rs[i - 1].open >= r.open), 'the rows do not go by Open: ' + JSON.stringify(rs));
    say('who_open', await press(page, '#exTotal [data-part]', 'who_open') === 3, 'the totals are no figures to press');
    await press(page, '#exBody [data-part]', 'who_open');
    await shot(page, 'who-expired-list');
    // the whole list again, then a figure picked and another status: the figure is gone
    await page.click('[data-fig-all]');
    let got = await list(page);
    say('who_clear', got.title === 'The findings behind it' && num(got.n) === rs.reduce((a, r) => a + r.n, 0) && !await page.$('[data-fig-all]'), JSON.stringify(got));
    await page.locator('#exBody [data-part="expired"]').first().click(); await list(page);
    await choose(page, '#statusSel', 'all');
    got = await list(page); rs = await rows(page);
    say('who_clear', got.title === 'The findings behind it' && num(got.n) === rs.reduce((a, r) => a + r.n, 0), 'every status: ' + JSON.stringify(got));
    await shot(page, 'who-all');
    await press(page, '#exBody tr:first-child [data-part]', 'who_all');
    // the export of the list a figure opened
    await page.locator('#exBody [data-part="expired"]').first().click(); got = await list(page);
    const [file] = await Promise.all([page.waitForEvent('download'), page.click('.csvBtn')]);
    const csv = fs.readFileSync(await file.path(), 'utf8').trim().split(/\r?\n/);
    say('who_export', csv.length - 1 === num(got.n) && /"?Open or expired"?/.test(csv[0]) && csv.slice(1).every(l => /,Expired(,|$)/.test(l)), `${csv.length - 1} lines for ${got.n} findings: ${csv[0].slice(-80)}`);
    // a list narrowed by hand, then a figure pressed: the list starts whole
    await choose(page, '[data-f="severity"]', 'high');
    say('who_clear', num((await list(page)).n) === 0, 'the severity box narrows nothing');
    await page.locator('#exBody [data-part="open"]').first().click(); got = await list(page);
    say('who_open', num(got.cents) === num(await page.locator('#exBody [data-part="open"]').first().textContent()), 'after a filter: ' + JSON.stringify(got));
    // a row of a dimension nothing can be narrowed by, then one the page can be narrowed to
    for (const [dim, narrows] of [['signal', false], ['carc', false], ['month', true], ['payer', true]]) {
      await choose(page, '#exDim', dim);
      for (const at of [0, 1]) {
        const r = (await rows(page))[at];
        await page.locator('#exBody tbody tr.row').nth(at).locator('td').first().click();
        got = await list(page);
        say('who_row', num(got.n) === r.n && num(got.cents) === r.cents, `${dim} row ${at} ${JSON.stringify(r)} listed ${JSON.stringify({ ...got, chips: undefined })}`);
        const chips = page.locator('#view [data-clear]');
        say('who_row', (await chips.count() > 0) === narrows, `${dim}: narrowed ${await chips.count()}`);
        while (await chips.count()) { await chips.first().click(); await settled(page); }
        await choose(page, '#exDim', dim === 'payer' ? 'signal' : 'payer'); await choose(page, '#exDim', dim);
      }
    }
    // two dimensions
    await choose(page, '#exDim', 'payer'); await choose(page, '#exDim2', 'signal');
    for (const metric of ['expired', 'open', 'cents', 'n']) {
      await choose(page, '#exMetric', metric);
      const cells = page.locator('#exBody td.row');
      for (const at of [0, 1, 2]) {
        const text = await cells.nth(at).textContent(), title = await cells.nth(at).getAttribute('title');
        await cells.nth(at).click(); got = await list(page);
        say('who_cells', metric === 'n' ? num(got.n) === num(text) : num(text) ? num(got.cents) === num(text) : num(got.n) === 0 || num(got.cents) === 0, `${metric} ${text} (${title}) listed ${JSON.stringify({ ...got, chips: undefined })}`);
        say('who_cells', /\(open \$[\d,]+, expired \$[\d,]+, done or accepted \$[\d,]+\)/.test(title), title);
      }
    }
    // 30 payers by 14 finding types: the last payer and the last type hold the most, and all of it expired
    const many = await page.evaluate(() => { const rows = [];
      for (let p = 0; p < 30; p++) for (let t = 0; t < 14; t++) { const gone = p === 29 && t === 13, cents = gone ? 9e7 : 1000 * (60 - p - t);
        rows.push({ k1: `Payer ${p}`, k2: `TYPE_${t}`, n: 1, cents, open_n: 1, open_cents: cents, expired_n: gone ? 1 : 0, expired_cents: gone ? cents : 0 }); }
      const div = document.createElement('div'), some = rows.filter(r => r.k1 === 'Payer 3' && Number(r.k2.slice(5)) < 12);
      const read = (rows, metric) => { div.innerHTML = matrixHtml({ rows }, { dim: 'payer', dim2: 'signal', metric });
        return { cells: [...div.querySelectorAll('td.row')].map(c => c.textContent), at: [div.querySelectorAll('tbody tr').length, div.querySelectorAll('thead th').length - 1], note: (div.querySelector('.note') || {}).textContent || '' }; };
      return { expired: read(rows, 'expired'), open: read(rows, 'open'), few: read(some, 'open') }; });
    say('who_many', many.expired.cells[0] === '$900,000', 'the most that expired is not drawn first: ' + many.expired.cells.slice(0, 3));
    for (const m of ['expired', 'open']) say('who_many', String(many[m].at) === '25,12' && many[m].note === 'Drawn: 25 of 30 rows and 12 of 14 columns. Narrow Who & what to see the rest.', m + ': ' + JSON.stringify([many[m].at, many[m].note]));
    say('who_many', many.few.note === '' && String(many.few.at) === '1,12', 'a table that shows everything says it does not: ' + JSON.stringify([many.few.at, many.few.note]));
    // an answer cut short, as the server cuts one of more than 400 rows: here the last two are gone
    let gone;
    await page.route('**/api/breakdown*', async r => { const a = await r.fetch(), d = await a.json(), cut = d.rows.splice(-2);
      gone = { n: cut.reduce((x, y) => x + y.n, 0), cents: cut.reduce((x, y) => x + y.cents, 0) }; await r.fulfill({ response: a, json: d }); });
    const notes = () => page.$$eval('#exBody .note', all => all.map(e => e.textContent));
    for (const [two, words] of [['', a => `Not listed: ${a} in the rows with the fewest dollars.`], ['signal', a => `Not drawn: ${a} in the cells with the fewest dollars, so a dot can be one of them.`]]) {
      await choose(page, '#exDim2', two);
      const want = words(`${gone.n} findings (${await page.evaluate(c => money(c), gone.cents)})`) + ' The totals count every finding. Narrow Who & what to see the rest.', got = await notes();
      say('who_unlisted', gone.n > 1 && got.length === 1 && got[0] === want, `${JSON.stringify(got)} where ${want}`);
    }
    await page.unroute('**/api/breakdown*');
    for (const two of ['', 'signal']) { await choose(page, '#exDim2', two); const got = await notes(); say('who_unlisted', !got.length, 'a whole table says it is not: ' + got); }
    await shot(page, 'who-cells');
    await sideways(page, 'who, desk');
    // -------------------------------------------------------------------------------------------- Payers & rates
    await page.evaluate(() => { location.hash = 'payers'; }); await page.waitForSelector('#byPayer'); await settled(page);
    await shot(page, 'payers');
    say('pay_figures', await page.locator('#payBehind').isHidden(), 'a list is open before anything is pressed');
    const n = await press(page, '#byPayer [data-part]', 'pay_figures') + await press(page, '#byProvider [data-part]', 'pay_figures');
    say('pay_figures', n >= 15, n + ' figures');
    await shot(page, 'payers-list');
    await sideways(page, 'payers, desk');
    await page.click('[data-fig-all]');
    say('pay_figures', await page.locator('#payBehind').isHidden(), 'the list does not close');
    const name = await page.locator('#byPayer [data-p]').first().textContent();
    await page.locator('#byPayer [data-p]').first().click(); await page.waitForFunction(() => location.hash === '#worklist');
    say('pay_worklist', (await page.evaluate(() => state.filt.worklist.payer)) === name, name);
    // -------------------------------------------------------------------------------------------------- the Overview
    await go(page, 'overview'); await choose(page, '#statusSel', 'open');
    const seen = await page.$$eval('.kpi', ks => Object.fromEntries(ks.map(k => [k.querySelector('.l').textContent, [k.querySelector('.v').textContent, k.querySelector('.s').textContent]])));
    const sum = await page.evaluate(() => ({ act: Object.fromEntries(state.summary.by_actionable.map(r => [r.actionable, r])), all: state.summary.expired, over: state.summary.settled, dollars: [...state.summary.by_category].reduce((a, r) => a + r.shortfall_cents, 0) }));
    const usd = c => '$' + Math.round(c / 100).toLocaleString('en-US');
    for (const [tile, what, word] of [['Appealable', 'appeal', 'findings'], ['Correctable billing errors', 'correct_and_resubmit', 'lines to resubmit']]) {
      const r = sum.act[what], [v, s] = seen[tile];
      say('overview', r.expired_n > 0 && r.settled_n > 0 && v === usd(r.shortfall_cents - r.expired_cents - r.settled_cents)
        && s === `${r.n - r.expired_n - r.settled_n} ${word} · expired ${usd(r.expired_cents)} · done or accepted ${usd(r.settled_cents)}`, `${tile}: ${v}, ${s}, of ${JSON.stringify(r)}`);
    }
    say('overview', seen['Identified leakage'][0] === usd(sum.dollars) && seen['Identified leakage'][1] === `all categories, open findings · of it expired ${usd(sum.all.cents)} · of it done or accepted ${usd(sum.over.cents)}`, JSON.stringify(seen['Identified leakage']));
    // each box of one kind of money says how much of it is past every date to ask for it, and how much is done or accepted
    const kinds = await page.evaluate(() => { const by = (k, less) => ['expired_cents', 'settled_cents'].map(key => { const part = rs => rs.reduce((a, r) => a + r[key], 0);
        return part(state.summary.by_category.filter(r => r.category === k)) - part(state.summary.by_signal.filter(r => less.includes(r.signal))); });
      return { 'Contract gap vs Medicare': by('contract', ['CHARGE_BELOW_RATE']), 'Bundled away': by('bundling', []), 'Denied, never paid': by('denial', ['NO_ANSWER', 'REJECTED_PRE_PAYER']), 'Downcoded': by('downcoding', []), 'Fees and takebacks': by('fees', []) }; });
    say('overview', [0, 1].every(i => Object.values(kinds).filter(c => c[i] > 0).length >= 2), 'kinds with money past its date, and done: ' + JSON.stringify(kinds));
    for (const [tile, [c, over]] of Object.entries(kinds)) say('overview', seen[tile][1].endsWith((c > 0 ? ` · of it expired ${usd(c)}` : '') + (over > 0 ? ` · of it done or accepted ${usd(over)}` : ''))
      && /expired/.test(seen[tile][1]) === c > 0 && /done or accepted/.test(seen[tile][1]) === over > 0, `${tile}: ${seen[tile]}, of it expired ${c}, done or accepted ${over}`);
    await shot(page, 'overview');
    // ------------------------------------------------------------- Progress by payer, and the three tables of Downcoding
    await go(page, 'progress');
    const drawn = await page.evaluate(async () => {
      const cols = t => { const h = [...t.querySelectorAll('thead th')].map(x => x.textContent); return [...t.querySelectorAll('tbody tr')].map(r => [r.cells[h.indexOf('Open')].textContent, r.cells[h.indexOf('Expired')].textContent]); };
      const want = rs => rs.map(r => [money(r.open_cents - r.expired_cents), money(r.expired_cents)]), out = {};
      const mine = [...document.querySelectorAll('#view .panel')].find(p => (p.querySelector('h2') || {}).textContent === 'By payer');
      out.progress = [cols(mine.querySelector('table')), want((await api('/api/progress')).by_payer)];
      const el = document.createElement('div'); document.querySelector('#view').append(el); await downcodeWho(el, { year: '', status: 'open' });
      for (const [i, dim] of ['provider', 'plan', 'code_pair'].entries())
        out['downcoding by ' + dim] = [cols(el.querySelectorAll('.grid.two table')[i]), want((await api('/api/breakdown?' + qs({ dim, family: 'downcoding', status: 'open' }))).rows.slice(0, 8))];
      return out; });
    for (const [name, [got, want]] of Object.entries(drawn)) say('other_tables', want.some(x => num(x[1]) > 0) && JSON.stringify(got) === JSON.stringify(want), `${name}: ${JSON.stringify(got)}, the server says ${JSON.stringify(want)}`);
    // ----------------------------------------------------------------------------------------------------- a phone
    const phone = await open(390, 844);
    for (const tab of ['explorer', 'payers']) {
      await go(phone, tab); if (tab === 'payers') { await phone.evaluate(() => { location.hash = 'payers'; }); await phone.waitForSelector('#byPayer'); await settled(phone); }
      await phone.locator('[data-part="expired"], [data-part="open"]').first().click(); await list(phone);
      await sideways(phone, tab + ', phone'); await shot(phone, tab + '-phone');
    }
  } catch (e) { fails.push('stopped: ' + (e.stack || e.message)); }
  await browser.close();
  console.log(JSON.stringify({ checks, fails }));
  process.exit(fails.length ? 1 : 0);
})();
