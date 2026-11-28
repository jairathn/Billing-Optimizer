// The Work page's questions and the panel's walk in a browser (Playwright, Chromium) on the invented store, for
// tests/test_ask_page.py (review uiv-f). Usage: node ask_page.js <port> <user> <password>. Prints one JSON line
// {checks: {...}, fails: [...]}; exit 1 when a check fails. It changes statuses on the store it runs on (a test's own).
//   swap      7 rows ticked, Mark sent asked; all 7 unticked and 2 others ticked; the old question's Yes changes nothing
//             and says so (uiv-f-2)
//   untick    7 ticked, Mark sent asked, 1 unticked, Yes: nothing changes (uiv-f-2)
//   letgo     3 ticked, Let go asked, 1 unticked, a reason typed, Let go pressed: nothing is let go (uiv-f-2)
//   asked     7 ticked, Mark sent asked, Yes with the ticks unchanged: exactly those 7 are sent (held)
//   undo      A then B marked Started from the panel; the first toast's Undo puts A back and leaves B (uiv-f-5)
//   crumb     the panel opened by a plan's step names it; an item opened later on another page does not (uiv-f-7)
//   last      the last row let go from its panel, then Esc: the focus is on the row now last, and j stays there (uiv-f-8)
// Every patient, payer and reason is invented.
const { chromium } = require('playwright');
const [port, user, pass] = process.argv.slice(2);
const base = `http://127.0.0.1:${port}/`;
const sleep = ms => new Promise(ok => setTimeout(ok, ms));

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 }, httpCredentials: { username: user, password: pass } });
  await ctx.addInitScript(() => { try { localStorage.setItem('rw:guide:v1', '1'); } catch (e) {} });
  const page = await ctx.newPage();
  const fails = [], checks = {}, posts = [];
  page.on('pageerror', e => fails.push('pageerror: ' + e.message));
  page.on('console', m => { if (m.type() === 'error' && !/status of (4|5)\d\d|Failed to load resource/.test(m.text())) fails.push('console: ' + m.text()); });
  page.on('dialog', d => { fails.push('a browser box: ' + d.type()); d.dismiss().catch(() => {}); });
  page.on('request', r => { if (r.method() === 'POST') posts.push({ url: r.url().replace(base, '/'), body: r.postData() || '' }); });
  const status = async id => (await (await page.request.get(base + 'api/findings/' + encodeURIComponent(id))).json()).finding.status;
  const work = async () => { await page.goto(base + '#worklist'); await page.reload(); await page.waitForSelector('#view table.wl tbody tr.row'); await sleep(400); };
  const boxes = () => page.$$('#view table.wl tbody tr.row .sel');
  const bulkPosts = n0 => posts.slice(n0).filter(p => /bulk|\/status$/.test(p.url));
  const lastToast = () => page.evaluate(() => ([...document.querySelectorAll('#rwToasts .toast .t-text')].pop() || { textContent: '' }).textContent);

  async function bulk(mode) {
    await work();
    const b = await boxes();
    const n = mode === 'letgo' ? 3 : 7, first = [];
    for (const x of b.slice(0, n)) { await x.check(); first.push(await x.getAttribute('value')); }
    await page.click(`#bulk [data-bulk="${mode === 'letgo' ? 'dismissed' : 'appealed'}"]`);
    await page.waitForSelector('.inline-ask');
    const n0 = posts.length;
    if (mode === 'swap') { for (const x of b.slice(0, n)) await x.uncheck(); for (const x of b.slice(9, 11)) await x.check(); }
    else if (mode !== 'asked') await b[1].uncheck();
    if (mode === 'letgo') await page.fill('.inline-ask .ia-input', 'An invented reason for the review');
    await page.click('.inline-ask .ia-yes');
    await sleep(1200);
    const sent = bulkPosts(n0);
    const st = {};
    for (const id of first) st[id] = await status(id);
    return { sent: sent.length, said: await lastToast(), statuses: st, first };
  }

  const step = async (name, f) => { try { await f(); } catch (e) { fails.push(name + ': could not run (' + String(e && e.message || e).split('\n')[0] + ')'); await page.keyboard.press('Escape').catch(() => {}); } };
  // the panel first (three items change), then the bulk questions (on a page whose bulk Yes is not tied to its rows the
  // earlier ones change the rows the later ones need)
  // undo: A then B marked Started from the panel; the first toast's Undo is A's
  let A;
  await step('undo', async () => { await work();
  const open = await page.$$eval('#view table.wl tbody tr.row', trs => trs.filter(t => t.dataset.status === 'open').map(t => t.dataset.id));
  A = open[0]; const B = open[1];
  const mark = async id => { await page.evaluate(i => openDetail(i), id);
    await page.waitForFunction(i => { const d = document.querySelector('#drawer'); return d.classList.contains('open') && d.dataset.fid === i && !!d.querySelector('#stBtn'); }, id, { timeout: 20000 });
    await sleep(400); await page.click('#drawer #stBtn'); await page.click('#drawer #stMenu [data-st="in_progress"]'); await sleep(1200); };
  await mark(A); await mark(B);
  const undos = await page.$$('#rwToasts .t-undo');
  checks.undo = { toasts: undos.length };
  if (undos.length >= 2) { await undos[0].click(); await sleep(1500); }
  checks.undo.A = await status(A); checks.undo.B = await status(B); checks.undo.said = await lastToast();
  if (checks.undo.toasts < 2 || checks.undo.A !== 'open' || checks.undo.B !== 'in_progress') fails.push('undo: ' + JSON.stringify(checks.undo));
  await page.keyboard.press('Escape'); await sleep(300); });

  // crumb: a plan's step names the panel on its own list only
  await step('crumb', async () => { await work();
  await page.evaluate(() => goWorkFirst({}, 'Step 1'));
  await page.waitForFunction(() => document.querySelector('#drawer').classList.contains('open') && !!document.querySelector('#drawer .crumb'), null, { timeout: 20000 });
  await sleep(500);
  const stepCrumb = await page.$eval('#drawer .crumb', c => c.textContent);
  await page.keyboard.press('Escape'); await sleep(300);
  await page.goto(base + '#faxes'); await sleep(1200);
  const someone = A || await page.evaluate(() => (state.worklist || [])[0]);
  await page.evaluate(i => openDetail(i), someone);
  await page.waitForFunction(i => { const d = document.querySelector('#drawer'); return d.classList.contains('open') && d.dataset.fid === i && !!d.querySelector('.crumb'); }, someone, { timeout: 20000 });
  await sleep(500);
  checks.crumb = { step: stepCrumb, elsewhere: await page.$eval('#drawer .crumb', c => c.textContent) };
  if (!/^Step 1/.test(checks.crumb.step) || /Step 1/.test(checks.crumb.elsewhere)) fails.push('crumb: ' + JSON.stringify(checks.crumb));
  await page.keyboard.press('Escape'); await sleep(300); });

  // last: the last row let go from its panel; Esc gives the focus to the row now last
  await step('last', async () => { await work();
  const rows = await page.$$eval('#view table.wl tbody tr.row', trs => trs.map(t => t.dataset.id));
  const last = rows[rows.length - 1];
  await page.click(`tr.row[data-id="${last}"] td.day`);
  await page.waitForFunction(i => { const d = document.querySelector('#drawer'); return d.classList.contains('open') && d.dataset.fid === i && !!d.querySelector('#stBtn'); }, last, { timeout: 20000 });
  await sleep(600);
  await page.keyboard.press('l'); await page.waitForSelector('#drawer #stSave');
  await page.click('#drawer [data-chip="0"]'); await page.click('#drawer #stSave'); await sleep(1500);
  await page.keyboard.press('Escape'); await sleep(1500);
  const where = () => page.evaluate(() => { const rs = [...document.querySelectorAll('#view table.wl tbody tr.row')], a = document.activeElement;
    return { n: rs.length, at: rs.indexOf(a && a.closest ? a.closest('tr.row') : null) + 1 }; });
  checks.last = { before: rows.length, status: await status(last), after_esc: await where() };
  await page.keyboard.press('j'); await sleep(300);
  checks.last.after_j = await where();
  const L = checks.last;
  if (L.status !== 'dismissed' || L.after_esc.n !== L.before - 1 || L.after_esc.at !== L.after_esc.n || L.after_j.at !== L.after_esc.n) fails.push('last: ' + JSON.stringify(L)); });

  await step('swap', async () => { checks.swap = await bulk('swap');
  if (checks.swap.sent || !/changed while the question was open/.test(checks.swap.said)) fails.push('swap: ' + JSON.stringify(checks.swap)); });
  await step('untick', async () => { checks.untick = await bulk('untick');
  if (checks.untick.sent || !/changed while the question was open/.test(checks.untick.said)) fails.push('untick: ' + JSON.stringify(checks.untick)); });
  await step('letgo', async () => { checks.letgo = await bulk('letgo');
  if (checks.letgo.sent || Object.values(checks.letgo.statuses).includes('dismissed')) fails.push('letgo: ' + JSON.stringify(checks.letgo)); });
  await step('asked', async () => { checks.asked = await bulk('asked');
  const sentNow = Object.values(checks.asked.statuses).filter(s => s === 'appealed').length;
  if (checks.asked.sent !== 1 || sentNow !== 7) fails.push('asked: ' + JSON.stringify(checks.asked));
  checks.asked = { posts: checks.asked.sent, sent: sentNow }; });

  console.log(JSON.stringify({ checks, fails }));
  await browser.close();
  process.exit(fails.length ? 1 : 0);
})().catch(e => { console.log(JSON.stringify({ fails: ['crash: ' + (e && e.stack || e)] })); process.exit(1); });
