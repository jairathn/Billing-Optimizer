// The owner's skin substitute policy in a browser (invented data). The Work page's own list of the items it holds: the
// "Not pursued" mark under each amount is never cut, and the Due cell never calls for work (reviews b-6 and b-8). The
// Write-off policy page's switch: the owner's password is asked in a plain line, never in the red error line; Cancel says
// the password was not given; after the switch the keyboard's focus is back on the switch; no browser box ever opens.
// Usage: node skin_policy_page.js <port> <user> <password> <owner password>. Prints one JSON line.
const { chromium } = require('playwright');
const [port, user, pass, owner] = process.argv.slice(2);
const base = `http://127.0.0.1:${port}`;

(async () => {
  const browser = await chromium.launch();
  const out = { errors: [], failed: [], boxes: [] };
  const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 }, httpCredentials: { username: user, password: pass } });
  await ctx.addInitScript(() => { try { localStorage.setItem('rw:guide:v1', '1'); } catch (e) { /* a private window */ } });
  const page = await ctx.newPage();
  page.on('pageerror', e => out.errors.push(`pageerror: ${e.message}`));
  page.on('dialog', d => { out.boxes.push(d.type()); d.dismiss(); });
  // the switch's first try carries no owner's password: its 403 is the question, not a failure
  page.on('response', r => { const p = new URL(r.url()).pathname;
    if (r.status() >= 400 && !(r.status() === 403 && p === '/api/ema/policy/skin')) out.failed.push(`${r.status()} ${p}`); });

  // the Work page: the policy's own group opens its list
  await page.goto(`${base}/#worklist`);
  await page.waitForSelector('[data-skin]', { timeout: 20000 });
  await page.click('[data-skin]');
  await page.waitForSelector('table.wl.wk tbody tr.row', { timeout: 20000 });
  await page.waitForTimeout(500);
  out.rows = await page.$$eval('table.wl.wk tbody tr.row', rows => rows.map(r => {
    const mark = r.querySelector('td.num .l2'), due = r.querySelector('td.day .l1');
    return { mark: mark ? mark.textContent.trim() : '', cut: mark ? mark.scrollWidth > mark.clientWidth + 1 : true,
             due: due ? due.textContent.trim() : '', red: due ? /due-now|due-soon/.test(due.className) : false };
  }));

  // the Write-off policy page: Cancel first, then the whole way with the keyboard
  await page.goto(`${base}/#policy`);
  await page.waitForSelector('#polSkinSwitch', { timeout: 20000 });
  await page.focus('#polSkinSwitch');
  await page.keyboard.press('Enter');
  await page.waitForSelector('.inline-ask .ia-yes', { timeout: 10000 });
  await page.keyboard.press('Enter');                                   // the page's own question: yes
  await page.waitForSelector('#polSkinAsk input[type=password]', { timeout: 10000 });
  out.asked_in_plain_line = await page.evaluate(() => !!document.querySelector('#polSkinAsk input[type=password]')
    && !document.querySelector('#polSkinErr input') && document.querySelector('#polSkinErr').textContent.trim() === '');
  await page.click('[data-pol-no]');
  await page.waitForTimeout(300);
  out.cancel_words = await page.$eval('#polSkinErr', e => e.textContent.trim());
  await page.focus('#polSkinSwitch');
  await page.keyboard.press('Enter');
  await page.waitForSelector('.inline-ask .ia-yes', { timeout: 10000 });
  await page.keyboard.press('Enter');
  await page.waitForSelector('#polSkinAsk input[type=password]', { timeout: 10000 });
  await page.keyboard.type(owner);
  await page.keyboard.press('Enter');
  await page.waitForFunction(() => { const h = document.querySelector('#polSkin h2'); return h && / pursued$/.test(h.textContent) && !/not pursued/.test(h.textContent); },
                             null, { timeout: 15000 });
  await page.waitForTimeout(200);
  out.after = await page.evaluate(() => ({ head: document.querySelector('#polSkin h2').textContent,
    focus: document.activeElement ? document.activeElement.id : null, said: document.querySelector('#polSkin').textContent.replace(/\s+/g, ' ') }));
  await browser.close();
  console.log(JSON.stringify(out));
})().catch(e => { console.error(e); process.exit(1); });
