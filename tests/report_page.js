// "Already worked or paid?" in a browser (Playwright, Chromium) on the invented store of tests/test_listed_by_mistake.py,
// for its test_the_pages_report_put_back_hint_and_patterns. Usage: node report_page.js <port> <user> <password> <ids JSON>
// [<folder for screenshots>]. ids: {alike: [three items alike], differ: [four items that differ in one part each]}.
// Prints one JSON line {checks: {...}, fails: [...]}; exit 1 when a check fails. It reports and puts back items on the
// store it runs on (a test's own). Screenshots, when a folder is given, are for a person's own look: never committed.
//   button    every row on the Worklist at a desk's width has the button "Already worked or paid?", whole
//   note      "Something else" with no note says why and sends nothing
//   choice    the button's "Already paid" takes the row off the list at once, and says so
//   hint      the other two alike carry the hint under their rows; the four that differ do not
//   drawer    the reported item's panel says what was reported, by whom, with Put it back on the list
//   undo      Put it back on the list puts the row back on the Worklist
//   waiting   "waiting on the payer" with its day takes the row off Work now
//   panel     Results shows Listed by mistake with the pattern and its similar items still listed
//   similar   the similar items' link opens the Worklist with exactly those rows and its filter named
//   docked    with the item's panel docked beside the list, no row shows a cut button (the What column is narrow: the
//             panel has the button), and the panel's button opens the choice
//   phone     at a phone's width the cards keep their two lines (the button is in the item's sheet), each hint sits
//             under its own card (nearer to it than to the next), and the sheet's button, the choice and the Results
//             panel fit (no sideways scroll)
// Every patient, payer and reason is invented.
const { chromium } = require('playwright');
const [port, user, pass, idsJson, shots] = process.argv.slice(2);
const ids = JSON.parse(idsJson);
const base = `http://127.0.0.1:${port}/`;
const sleep = ms => new Promise(ok => setTimeout(ok, ms));

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 }, deviceScaleFactor: 1, httpCredentials: { username: user, password: pass } });
  await ctx.addInitScript(() => { try { localStorage.setItem('rw:guide:v1', '1'); localStorage.setItem('rw:person', 'Quorvalda Tisbenwick'); } catch (e) {} });
  const page = await ctx.newPage();
  const fails = [], checks = {}, posts = [];
  const check = (name, ok, why) => { checks[name] = !!ok; if (!ok) fails.push(`${name}: ${why || 'failed'}`); };
  page.on('pageerror', e => fails.push('pageerror: ' + e.message));
  page.on('console', m => { if (m.type() === 'error' && !/status of (4|5)\d\d|Failed to load resource/.test(m.text())) fails.push('console: ' + m.text()); });
  page.on('dialog', d => { fails.push('a browser box: ' + d.type()); d.dismiss().catch(() => {}); });
  page.on('request', r => { if (r.method() === 'POST') posts.push({ url: r.url().replace(base, '/'), body: r.postData() || '' }); });
  const shot = async name => { if (shots) await page.screenshot({ path: `${shots}/${name}.png`, fullPage: false }); };
  const work = async () => { await page.goto(base + '#worklist'); await page.reload(); await page.waitForSelector('#view table.wl tbody tr.row'); await sleep(400); };
  const rowIds = () => page.$$eval('#view table.wl tbody tr.row', trs => trs.map(t => t.dataset.id));
  const lastToast = () => page.evaluate(() => ([...document.querySelectorAll('#rwToasts .toast .t-text')].pop() || { textContent: '' }).textContent);
  const [a1, a2, a3] = ids.alike;
  try {
    await work();
    const shown = await rowIds();
    // shown and whole on every row: never cut by its cell, its words never cut short
    const whole = () => page.$$eval('#view table.wl tbody tr.row', trs => trs.map(t => {
      const b = t.querySelector('button.wk-rep');
      if (!b || getComputedStyle(b).display === 'none') return 'none';
      const td = t.querySelector('td.what'), r = b.getBoundingClientRect();
      return b.scrollWidth <= b.clientWidth + 1 && r.right <= td.getBoundingClientRect().right + 0.5 && r.width > 0 ? 'whole' : 'cut';
    }));
    const wide = await whole();
    check('button', shown.includes(a1) && wide.length === shown.length && wide.every(x => x === 'whole'), JSON.stringify(wide));
    await shot('1-worklist');

    // "Something else" with no note: said, nothing sent
    await page.click(`tr.row[data-id="${a2}"] button.wk-rep`);
    await page.waitForSelector('#modal.open .rep-pick');
    await shot('2-choice');
    const n0 = posts.length;
    await page.click('.rep-pick[data-reason="other"]');
    await sleep(200);
    const said = await page.textContent('#repMsg');
    check('note', /short note/.test(said) && posts.length === n0, `said "${said}", ${posts.length - n0} posts`);
    await page.click('#closeM');

    // the choice: Already paid on a1, off the list at once
    await page.click(`tr.row[data-id="${a1}"] button.wk-rep`);
    await page.waitForSelector('#modal.open .rep-pick');
    await page.fill('#repNote', 'EMA shows the check posted');
    await page.click('.rep-pick[data-reason="paid"]');
    // the list drawn again (never the moment between two drawings): rows there, and this one gone
    await page.waitForFunction(id => document.querySelector('#view table.wl tbody tr.row') && !document.querySelector(`#view tr.row[data-id="${id}"]`),
      a1, { timeout: 10000 });
    const toast = await lastToast();
    const sent = posts.filter(p => p.url.endsWith(`/api/findings/${a1}/report`));
    check('choice', sent.length === 1 && JSON.parse(sent[0].body).reason === 'paid' && /Taken off the list: Already paid/.test(toast), `toast "${toast}"`);
    await sleep(600);

    // the hint under the other two alike, none under the four that differ
    const hinted = await page.$$eval('#view tr.wk-hint', trs => trs.map(t => [t.dataset.for, t.textContent.trim()]));
    const hintIds = hinted.map(h => h[0]);
    check('hint', hintIds.includes(a2) && hintIds.includes(a3) && !ids.differ.some(d => hintIds.includes(d))
      && hinted.every(h => /^A person said a similar item was already worked or paid on .+ \(already paid\)\. Check EMA first\.$/.test(h[1])),
      JSON.stringify(hinted));
    await shot('3-hint');

    // the panel of the reported item: what was said, by whom, and Put it back on the list
    await page.goto(base + '#item=' + encodeURIComponent(a1));
    await page.waitForSelector('#drawer.open #repBox');
    const box = await page.textContent('#repBox');
    check('drawer', /Listed by mistake: Already paid/.test(box) && /Quorvalda Tisbenwick/.test(box) && /EMA shows the check posted/.test(box),
      `box "${box}"`);
    await shot('4-drawer');
    await page.click('#repUndo');
    await sleep(800);
    await work();
    check('undo', (await rowIds()).includes(a1), 'the row is not back');

    // waiting on the payer, with its day
    await page.click(`tr.row[data-id="${a3}"] button.wk-rep`);
    await page.waitForSelector('#modal.open #repFollow');
    const day = await page.inputValue('#repFollow');
    await page.click('.rep-pick[data-reason="worked_waiting"]');
    await page.waitForFunction(id => !document.querySelector(`#view tr.row[data-id="${id}"]`), a3, { timeout: 10000 });
    const w = posts.filter(p => p.url.endsWith(`/api/findings/${a3}/report`)).map(p => JSON.parse(p.body));
    check('waiting', w.length === 1 && w[0].follow_up_on === day && /^\d{4}-\d{2}-\d{2}$/.test(day), JSON.stringify(w));

    // a1 again, so the pattern has a still-listed item (a2)
    await page.click(`tr.row[data-id="${a1}"] button.wk-rep`);
    await page.waitForSelector('#modal.open .rep-pick');
    await page.click('.rep-pick[data-reason="worked_done"]');
    await page.waitForFunction(id => !document.querySelector(`#view tr.row[data-id="${id}"]`), a1, { timeout: 10000 });

    // Results: the panel, and the similar items' link
    await page.goto(base + '#results');
    await page.waitForSelector('#rs-mistakes table');
    await sleep(300);
    const panel = await page.textContent('#rs-mistakes');
    check('panel', /Listed by mistake/.test(panel) && /2 items/.test(panel) && /1 similar item still listed/.test(panel), panel.slice(0, 400));
    await page.$eval('#rs-mistakes', el => el.scrollIntoView());
    await shot('5-results');
    await page.click('#rs-mistakes a.rs-similar');
    await page.waitForSelector('#view table.wl tbody tr.row');
    await sleep(400);
    const only = await rowIds();
    const chip = await page.textContent('#view .wk-chips');
    check('similar', only.length === 1 && only[0] === a2 && /Like items reported as already worked or paid/.test(chip), `${JSON.stringify(only)} ${chip}`);
    await shot('6-similar');

    // the item's panel docked beside the list: the What column is narrow, so no row shows a cut button; the panel has it
    await page.click(`tr.row[data-id="${a2}"] td.who`);
    await page.waitForSelector('#drawer.open #repOpen');
    await sleep(500);
    const docked = await whole();
    await shot('6b-docked');
    await page.click('#drawer.open #repOpen');
    await page.waitForSelector('#modal.open .rep-pick');
    check('docked', docked.length > 0 && docked.every(x => x !== 'cut'), JSON.stringify(docked));
    await page.click('#closeM');

    // a phone's width: the choice and the Results panel fit
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(base + '#worklist'); await page.reload(); await page.waitForSelector('#view table.wl tbody tr.row'); await sleep(300);
    // the list fits, and a hint under a card is as wide as the card (never one word a line in the tick's column)
    const fitsList = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1
      && [...document.querySelectorAll('#view tr.wk-hint td')].every(td => td.getBoundingClientRect().width >= 0.8 * document.querySelector('#view table.wl').getBoundingClientRect().width)
      && document.querySelectorAll('#view tr.wk-hint td').length > 0);
    // each hint sits under its own card, nearer to it than to the next card (never read as the next item's)
    const hintGaps = await page.$$eval('#view tr.wk-hint', hs => hs.map(h => { const own = h.previousElementSibling, next = h.nextElementSibling;
      const r = h.getBoundingClientRect();
      return { own: own && own.dataset.id === h.dataset.for, above: r.top - own.getBoundingClientRect().bottom,
               below: next ? next.getBoundingClientRect().top - r.bottom : 99 }; }));
    const hintsOwn = hintGaps.length > 0 && hintGaps.every(g => g.own && g.above < g.below);
    await shot('7-phone-list');
    // the cards keep their two lines (the owner's review r-4): no card shows the button, and what happened is one line
    const cards = await page.$$eval('#view table.wl tbody tr.row', trs => ({ buttons: trs.filter(t => { const b = t.querySelector('button.wk-rep');
      return b && getComputedStyle(b).display !== 'none'; }).length,
      what: Math.max(...trs.map(t => Math.round(t.querySelector('td.what').getBoundingClientRect().height))) }));
    // the item's sheet has the button, and its choice fits
    await page.click(`tr.row[data-id="${a2}"] td.who`);
    await page.waitForSelector('#drawer.open #repOpen');
    await page.click('#drawer.open #repOpen');
    await page.waitForSelector('#modal.open .rep-pick');
    const fitsChoice = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
    await shot('8-phone-choice');
    await page.click('#closeM');
    await page.click('#drawer.open #closeD');
    await page.waitForSelector('#drawer.open', { state: 'detached' }).catch(() => {});
    await page.goto(base + '#results'); await page.waitForSelector('#rs-mistakes table'); await sleep(300);
    const fitsPanel = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
    await page.$eval('#rs-mistakes', el => el.scrollIntoView());
    await shot('9-phone-results');
    check('phone', fitsList && fitsChoice && fitsPanel && cards.buttons === 0 && cards.what <= 20 && hintsOwn,
      `list fits ${fitsList}, choice fits ${fitsChoice}, panel fits ${fitsPanel}, cards ${JSON.stringify(cards)}, hints ${JSON.stringify(hintGaps)}`);
  } catch (e) {
    fails.push('error: ' + (e && e.message || String(e)));
  }
  await browser.close();
  console.log(JSON.stringify({ checks, fails }));
  process.exit(fails.length ? 1 : 0);
})();
