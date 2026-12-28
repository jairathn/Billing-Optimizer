// The owner's question on a drug billed at a token charge (remitwatch/token_drug.py), on the Worklist and in its panel, in Chromium on the
// app itself over the invented store of tests/test_a_drug_at_a_token_charge_and_at_its_price.py, which starts it.
// Usage: node token_drug_page.js <port> <user> <password> [folder for pictures]. Prints {checks, wrong: {name: detail}}.
const { chromium } = require('playwright'), path = require('path');
const [port, username, password, shots] = process.argv.slice(2), out = {};
const ok = (name, cond, detail) => { out[name] = cond ? '' : 'wrong: ' + String(typeof detail === 'string' ? detail : JSON.stringify(detail)).slice(0, 900); };

(async () => {
  const browser = await chromium.launch(), thrown = [];
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 1100 }, httpCredentials: { username, password } });
  await ctx.addInitScript(() => { try { localStorage.setItem('rw:guide:v1', '1'); localStorage.setItem('rw:person', 'Quorvalda Tisbenwick'); } catch (e) {} });
  const p = await ctx.newPage(); p.on('pageerror', e => thrown.push(e.message));
  await p.goto(`http://127.0.0.1:${port}/#worklist`); await p.waitForSelector('table.wk tbody tr');
  const rows = await p.evaluate(() => [...document.querySelectorAll('table.wk tbody tr')].map(t => t.innerText.replace(/\s+/g, ' ').trim()));
  ok('two_questions_under_the_owners_line', rows.length === 3 && /^For the owner: 2 contract questions · \$35,997 in this list/.test(rows[0]), rows);
  ok('nothing_for_the_billers', JSON.stringify(await p.evaluate(() => [...document.querySelectorAll('.wk-segs .seg')].map(e => e.textContent.trim()))) ===
    JSON.stringify(['Work now 0', 'Closes in 7 days None', 'Waiting 0', 'For the owner 2$35,997']), await p.textContent('.wk-segs'));
  await p.locator('table.wk tbody tr.row', { hasText: 'Medicare KY' }).click(); await p.waitForSelector('#drawer .dr-head:not([aria-busy])');
  await p.waitForSelector('#drawer .claim-link', { state: 'attached' });
  await p.evaluate(() => document.querySelectorAll('#drawer details').forEach(d => { d.open = true; }));
  const said = await p.evaluate(() => document.querySelector('#drawer').innerText);
  ok('it_asks_and_says_what_to_do_either_way', /Did the practice buy the J7777 it billed to Medicare KY \(CGS J15\) at \$1\.00\?/.test(said) && /press Let go and say which/.test(said)
    && /ask Medicare for a reopening/.test(said), said);
  const table = await p.evaluate(() => { const h = [...document.querySelectorAll('#drawer h3')].find(x => /still be corrected/.test(x.textContent)); let t = h; while (t && t.tagName !== 'TABLE') t = t.nextElementSibling;
    return { head: h.textContent, price: h.nextElementSibling.innerText, rows: [...t.rows].map(r => [...r.cells].map(c => c.textContent)) }; });
  ok('the_claims_with_their_last_days', table.head === 'Claims that can still be corrected' && JSON.stringify(table.rows.map(r => r.slice(1))) === JSON.stringify([
    ['Date of service', 'Would add', 'Correct by'], ['2026-03-02', '$11,999.20', '2027-03-20'], ['2026-09-10', '$11,999.20', '2027-09-28']]), table);
  ok('the_claim_its_price_comes_from', /was paid: \$9,600\.00 by the insurer and \$2,400\.00 by the second payer/.test(table.price), table.price);
  ok('no_word_on_windows_it_does_not_have', !/no payment date on the remittance|still inside their windows/.test(said), (said.match(/Filing windows\..*/g) || []).join(' | '));
  if (shots) await p.screenshot({ path: path.join(shots, 'token-drug.png'), fullPage: true });
  ok('no_page_error', thrown.length === 0, thrown);
  await browser.close();
  const wrong = Object.fromEntries(Object.entries(out).filter(([, v]) => v));
  console.log(JSON.stringify({ checks: Object.keys(out).length, wrong }));
  process.exit(Object.keys(wrong).length ? 1 : 0);
})().catch(e => { console.error(e); process.exit(2); });
