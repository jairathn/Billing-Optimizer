// The flags on Today and the Worklist in a browser (Playwright, Chromium), on the invented store of tests/test_flags.py,
// for tests/test_flags_pages.py. Usage: node flags_browser.js <port> <user> <password> <ids JSON> [<folder for screenshots>].
// ids: {skin, uhc, bill, first}. Prints one JSON line {checks: {...}, fails: [...]}; exit 1 when a check fails. It presses
// on the store it runs on (a test's own). Screenshots, when a folder is given, are for a person's own look: never committed.
//   today_boxes     at a desk's width every flagged row on Today carries its red box, whole, with its label in words, and
//                   its button beside it; unflagged rows come first
//   today_phone     at a phone's width the same, and nothing scrolls sideways
//   hide            Hide flagged takes the flagged rows off Today in one press, says so, and puts it in the link
//   hide_kept       a reload, and a new visit with no link, keep it (this browser); Show flagged puts them back
//   press           the press on a flagged row takes it off Today at once, with a toast that offers Undo
//   undo            Undo puts the row back
//   worklist_boxes  the Worklist opens on Most likely to win; each flagged row carries its red box, and the line under it
//                   its words and its button, whole, at a desk's width
//   worklist_chance_whole  each row's chance in words under its amount is whole, never cut
//   worklist_docked the list beside the docked panel: each chance whole, every red box shown whole, each line's box shown
//   worklist_phone  the same on a phone's card, nothing sideways
//   panel           the item's panel carries the red box at its top
// Every patient, payer and amount is invented.
const { chromium } = require('playwright');
const [port, user, pass, idsJson, shots] = process.argv.slice(2);
const ids = JSON.parse(idsJson);
const base = `http://127.0.0.1:${port}/`;
const sleep = ms => new Promise(ok => setTimeout(ok, ms));

(async () => {
  const browser = await chromium.launch();
  const fails = [], checks = {};
  const check = (name, ok, why) => { checks[name] = !!ok; if (!ok) fails.push(`${name}: ${why || 'failed'}`); };
  const open = async (width, height) => {
    const ctx = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: 1, httpCredentials: { username: user, password: pass } });
    await ctx.addInitScript(() => { try { if (!sessionStorage.getItem('seeded')) { localStorage.setItem('rw:guide:v1', '1');
      localStorage.setItem('rw:person', 'Quorvalda Tisbenwick'); sessionStorage.setItem('seeded', '1'); } } catch (e) {} });
    const page = await ctx.newPage();
    page.on('pageerror', e => fails.push(`pageerror (${width}): ` + e.message));
    page.on('console', m => { if (m.type() === 'error' && !/status of (4|5)\d\d|Failed to load resource/.test(m.text())) fails.push('console: ' + m.text()); });
    page.on('dialog', d => { fails.push('a browser box: ' + d.type()); d.dismiss().catch(() => {}); });
    return { ctx, page };
  };
  const shot = async (page, name) => { if (shots) await page.screenshot({ path: `${shots}/${name}.png`, fullPage: true }); };
  // every red box in a part of the page: whole (never cut by its own box nor by any box around it that hides what overflows),
  // inside the window, with words. `cut` names the box around it that cuts it
  const MEASURE = `const cutBy = (b, r) => { for (let a = b.parentElement; a && a !== document.body; a = a.parentElement) {
      const s = getComputedStyle(a); if (s.overflowX === 'visible' && s.overflowY === 'visible') continue;
      const q = a.getBoundingClientRect(); if (r.left < q.left - 0.5 || r.right > q.right + 0.5 || r.top < q.top - 0.5 || r.bottom > q.bottom + 0.5) return a.className || a.tagName; }
    return null; };`;
  const boxes = (page, sel) => page.$$eval(sel, (els, m) => { const cutBy = new Function('return ' + m.replace(/^const cutBy = /, '').replace(/;$/, ''))();
    return els.map(b => { const r = b.getBoundingClientRect(), cs = getComputedStyle(b), shown = cs.display !== 'none' && cs.visibility !== 'hidden' && r.height > 0;
      const cut = shown ? cutBy(b, r) : null;
      return { text: b.textContent.trim(), whole: b.scrollWidth <= b.clientWidth + 1 && r.width > 0 && r.left >= 0 && r.right <= innerWidth + 0.5 && !cut,
               cut, shown, bg: cs.backgroundColor }; }); }, MEASURE);
  const buttons = (page, sel) => page.$$eval(sel, (els, m) => { const cutBy = new Function('return ' + m.replace(/^const cutBy = /, '').replace(/;$/, ''))();
    return els.map(b => { const r = b.getBoundingClientRect(), cs = getComputedStyle(b), shown = cs.display !== 'none' && r.height > 0;
      const cut = shown ? cutBy(b, r) : null;
      return { text: b.textContent.trim(), whole: b.scrollWidth <= b.clientWidth + 1 && r.width > 0 && r.left >= 0 && r.right <= innerWidth + 0.5 && !cut,
               cut, shown }; }); }, MEASURE);
  const sideways = page => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  const today = async page => { await page.goto(base + '#today'); await page.waitForSelector('#tdWins .tw-row', { timeout: 20000 }); await sleep(400); };
  const rowIds = page => page.$$eval('#tdWins .tw-row', rs => rs.map(r => [r.dataset.id, r.dataset.flags || '']));
  const okBoxes = (list, n) => list.length >= n && list.every(b => b.whole && b.shown && /^[A-Z0-9 ]+$/.test(b.text) && b.bg !== 'rgba(0, 0, 0, 0)');
  try {
    // ------------------------------------------------------------------------------------------- Today, at a desk
    let { ctx, page } = await open(1400, 900);
    await today(page);
    let rows = await rowIds(page);
    const firstFlag = rows.findIndex(r => r[1]);
    let tb = await boxes(page, '#tdWins .tw-row .flag-box');
    let tbtn = await buttons(page, '#tdWins .tw-row button.flag-off');
    check('today_boxes', rows.length && rows[0][0] === ids.first && firstFlag > 0 && rows.slice(firstFlag).every(r => r[1])
      && okBoxes(tb, 2) && tbtn.length >= 2 && tbtn.every(b => b.whole && b.shown), JSON.stringify({ rows, tb, tbtn }));
    await shot(page, 'today-desk');
    // the press on the skin substitute's row, then Undo
    const pressed = `#tdWins .tw-row[data-id="${ids.skin}"] button.flag-off`;
    if (await page.$(pressed)) {
      await page.click(pressed);
      await page.waitForFunction(id => document.querySelector('#tdWins .tw-row') && !document.querySelector(`#tdWins .tw-row[data-id="${id}"]`), ids.skin, { timeout: 10000 });
      const toast = await page.evaluate(() => { const t = [...document.querySelectorAll('#rwToasts .toast')].pop(); return t ? { text: t.querySelector('.t-text').textContent, undo: !!t.querySelector('.t-undo') } : null; });
      check('press', toast && /^Let go: /.test(toast.text) && toast.undo, JSON.stringify(toast));
      await page.click('#rwToasts .toast:last-child .t-undo');
      await page.waitForSelector(`#tdWins .tw-row[data-id="${ids.skin}"]`, { timeout: 10000 }).catch(() => {});
      await today(page);
      check('undo', (await rowIds(page)).some(r => r[0] === ids.skin), 'the row is not back');
    } else { check('press', false, 'no skin substitute row on Today'); check('undo', false, 'not pressed'); }
    // Hide flagged: one press, in the link and in this browser
    const ctlText = await page.textContent('#tdHideFlagged');
    await page.click('#tdHideFlagged');
    await page.waitForFunction(() => !document.querySelector('#tdWins .tw-row[data-flags]:not([data-flags=""])'), null, { timeout: 10000 });
    await sleep(300);
    const after = await page.textContent('#tdHideFlagged');
    check('hide', /^Hide flagged \(\d+ items?, \$[\d,]+\)$/.test(ctlText.trim()) && /^Show flagged \(\d+ items?, \$[\d,]+ hidden\)$/.test(after.trim())
      && /[?&]flagged=hide\b/.test(page.url()), `${ctlText} -> ${after} at ${page.url()}`);
    await page.reload();
    await page.waitForSelector('#tdWins .tw-row');
    await sleep(300);
    const keptReload = (await rowIds(page)).every(r => !r[1]);
    await page.goto(base + '#today');           // no link: this browser's own choice
    await page.waitForSelector('#tdWins .tw-row');
    await sleep(300);
    const keptBrowser = (await rowIds(page)).every(r => !r[1]) && (await page.getAttribute('#tdHideFlagged', 'aria-pressed')) === 'true';
    await page.click('#tdHideFlagged');
    await page.waitForSelector('#tdWins .tw-row[data-flags]:not([data-flags=""])', { timeout: 10000 }).catch(() => {});
    const back = (await rowIds(page)).some(r => r[1]);
    check('hide_kept', keptReload && keptBrowser && back, JSON.stringify({ keptReload, keptBrowser, back }));
    // the Worklist: its default order and the red boxes with the line under each flagged row
    await page.goto(base + '#worklist');
    await page.waitForSelector('#view table.wl tbody tr.row');
    await sleep(400);
    const sortSel = await page.$eval('select[data-f="sort"]', s => s.value).catch(() => null);
    const wb = await boxes(page, '#view tr.row .flag-box, #view tr.wk-flag .flag-box');
    const wbtn = await buttons(page, '#view tr.wk-flag button.flag-off');
    check('worklist_boxes', sortSel === 'likely' && okBoxes(wb, 2) && wbtn.length >= 1 && wbtn.every(b => b.whole && b.shown), JSON.stringify({ sortSel, wb, wbtn }));
    // the list beside the docked panel (measured once the panel is open, below): every box shown whole, each line's box shown
    const dockedBoxes = async () => ({ rows: (await boxes(page, '#view tr.row .flag-box')).filter(b => b.shown), lines: await boxes(page, '#view tr.wk-flag .flag-box') });
    const chances = () => page.$$eval('#view tr.row td.num .l2', els => els.filter(e => e.querySelector('.lk'))
      .map(e => ({ text: e.textContent.trim(), whole: e.scrollWidth <= e.clientWidth + 1 })));
    const lkShut = await chances();
    await shot(page, 'worklist-desk');
    // the item's panel
    await page.goto(base + '#item=' + encodeURIComponent(ids.uhc));
    await page.waitForSelector('#drawer.open .dr-flags .flag-box', { timeout: 15000 }).catch(() => {});
    const pb = await boxes(page, '#drawer .dr-flags .flag-box');
    check('panel', pb.length === 1 && pb[0].text === '77600 RADIATION' && okBoxes(pb, 1), JSON.stringify(pb));
    const lkDocked = await chances();          // the list behind the docked panel, at its narrower width
    check('worklist_chance_whole', lkShut.length >= 5 && lkShut.every(x => x.whole), JSON.stringify(lkShut));
    const db = await dockedBoxes();
    check('worklist_docked', lkDocked.length >= 5 && lkDocked.every(x => x.whole) && db.rows.every(b => b.whole) && okBoxes(db.lines, 2),
      JSON.stringify({ lkDocked, db }));
    await shot(page, 'panel-desk');
    await ctx.close();
    // ------------------------------------------------------------------------------------------- on a phone
    ({ ctx, page } = await open(390, 844));
    await today(page);
    tb = await boxes(page, '#tdWins .tw-row .flag-box');
    tbtn = await buttons(page, '#tdWins .tw-row button.flag-off');
    const sw = await sideways(page);
    check('today_phone', okBoxes(tb, 2) && tbtn.every(b => b.whole && b.shown) && sw <= 1, JSON.stringify({ tb, tbtn, sw }));
    await shot(page, 'today-phone');
    await page.goto(base + '#worklist');
    await page.waitForSelector('#view table.wl tbody tr.row');
    await sleep(400);
    const pwb = (await boxes(page, '#view tr.wk-flag .flag-box')).concat((await boxes(page, '#view tr.row .flag-box')).filter(b => b.shown));
    const pwbtn = await buttons(page, '#view tr.wk-flag button.flag-off');
    const psw = await sideways(page);
    check('worklist_phone', okBoxes(pwb, 1) && pwbtn.length && pwbtn.every(b => b.whole && b.shown) && psw <= 1, JSON.stringify({ pwb, pwbtn, psw }));
    await shot(page, 'worklist-phone');
    await ctx.close();
  } catch (e) {
    fails.push('error: ' + (e && e.message || e));
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify({ checks, fails }));
  process.exit(fails.length ? 1 : 0);
})();
