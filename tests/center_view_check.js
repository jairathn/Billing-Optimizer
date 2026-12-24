// The surgery center's page (remitwatch/static/insurer_center.js) as the whole site shows it in Chromium, from the answers that
// tests/test_insurer_center.py works out for an invented center. Run by it: node center_view_check.js <static dir> <answers.json>
// [a folder for a picture of each view]. It signs in with the owner's words, finds the page's button on the list (and only where a
// center's bill is on file), and goes through it as a person does: with the mouse, with the keyboard, on a laptop and on a phone, in light
// and dark. Prints {checks, wrong}; exit 1 when one is wrong. Everything here is invented.
const fs = require('fs'), path = require('path');
const [, , dir, answers, pictures] = process.argv, cases = JSON.parse(fs.readFileSync(answers, 'utf8')), out = {};
const ok = (name, cond, detail) => { out[name] = [!!cond, cond ? '' : String(detail == null ? '' : detail).slice(0, 1500)]; };
const has = (name, said, ...parts) => { const missing = parts.filter(p => !said.includes(p)); ok(name, !missing.length, `missing: ${missing.join(' | ')}\nin: ${said}`); };
const hasNot = (name, said, ...parts) => { const there = parts.filter(p => said.includes(p)); ok(name, !there.length, `there: ${there.join(' | ')}`); };
const TYPES = {js: 'text/javascript', css: 'text/css', html: 'text/html'};

// The site with the owner's pages opened. `center`: {year asked ('' for none): its answer}
async function opened(browser, center, screen){
  const p = await browser.newPage(Object.assign({viewport: {width: 1280, height: 900}}, screen));
  Object.assign(p, {thrown: [], asked: []});
  p.on('pageerror', e => p.thrown.push(e.message));
  await p.route('**/*', async r => {
    const u = new URL(r.request().url()), at = u.pathname, json = (body, status) => r.fulfill({status: status || 200, json: body});
    if(u.hostname !== 'site.invalid') return r.abort();       // (the chart library: nothing here draws a chart)
    if(at === '/' || at.startsWith('/static/')){ const f = at === '/' ? 'index.html' : at.slice(8);
      return r.fulfill({contentType: TYPES[f.split('.').pop()] || 'application/octet-stream', body: fs.readFileSync(path.join(dir, f))}); }
    if(at === '/api/meta') return json({providers: {locked: true}});
    if(at === '/api/activity/unlock') return json({ok: true});
    if(at.startsWith('/api/activity/')) return json({ready: false, message: 'No figures in this test.'});
    if(at === '/api/insurers') return json(cases.list);
    if(at === '/api/insurers/center'){ p.asked.push(u.search); const a = center[u.searchParams.get('year') || '']; return a ? json(a) : json({detail: 'This address asks for something the page does not have.'}, 400); }
    return json({detail: 'not in the test'}, 404);
  });
  await p.goto('http://site.invalid/#insurers'); await p.waitForSelector('#pvKey');
  await p.fill('#pvKey', 'invented owner words'); await p.press('#pvKey', 'Enter'); await p.waitForSelector('.im-t');
  await p.waitForTimeout(150);
  return p;
}
const said = p => p.evaluate(() => document.querySelector('#view').innerText.replace(/\s+/g, ' '));
const enter = async (p, button) => { await p.click('.im-more [data-im="center"]'); await p.waitForSelector(button || '.sc-payers'); };
const picture = async (p, name) => { if(pictures) await p.screenshot({path: path.join(pictures, name + '.png'), fullPage: true}); };
// what ends outside the page, and what has to be pushed sideways to be read
const outside = p => p.evaluate(() => { document.querySelectorAll('#view details').forEach(d => { d.open = true; });
  const wide = document.documentElement.clientWidth, scrolls = e => { for(; e && e.id !== 'view'; e = e.parentElement) if(/auto|scroll/.test(getComputedStyle(e).overflowX)) return true; return false; };
  const drawn = [...document.querySelectorAll('#view *')].filter(e => e.getClientRects().length && !e.closest('.sr-only'));
  return [...drawn.filter(e => e.getBoundingClientRect().right > wide + 1 && !scrolls(e)), ...[document.documentElement, ...drawn].filter(e => e.scrollWidth > e.clientWidth + 1 && (e.matches('html') || /auto|scroll/.test(getComputedStyle(e).overflowX)))]
    .map(e => `${e.tagName}.${e.className}: ${e.textContent.slice(0, 60)}`).slice(0, 5); });

// ... with each insurer's codes opened in turn: a code with no one price, or with no fee, says so in a sentence
const everyOne = async p => { const out = []; for(const b of await p.locator('.sc-payers [data-im="scpayer"]').all()){
  if(await b.getAttribute('aria-expanded') === 'false') await b.click();
  out.push(...(await outside(p))); } return out; };

(async () => {
  const browser = await require('playwright').chromium.launch(), all = {'': cases.full, 2026: cases.full, 2025: cases.last};
  let p = await opened(browser, all);
  await picture(p, 'center-button');
  ok('the_button_is_on_the_list', await p.locator('.im-more [data-im="center"]').count() === 1 && p.asked.length === 1, p.asked);
  await enter(p);
  let s = await said(p);
  await picture(p, 'center-laptop');
  has('where_the_figures_come_from', s, "The center's own bills are paid to another payee, so their remittances do not come to RemitWatch. These figures are from EMA's books: its Production report. The newest one was made on December 10, 2026.");
  has('the_lead', s, cases.words.lead);
  has('the_insurers', s, 'Aetna Commercial', 'Medicare IN (WPS J8) Medicare Set by the government', 'Small commercial insurers (2)');
  has('what_is_open', s, "What is open on the center's bills: " + cases.words.open, 'RemitWatch cannot say why it is open', 'It makes no item on the Worklist.', 'Denied: ', 'Waiting for the insurer: ');
  ok('nothing_sticks_out_of_a_laptop', !(await everyOne(p)).length, JSON.stringify(await everyOne(p)));
  s = await said(p);            // (its folds are open by now)
  has('every_line_is_accounted_for', s, cases.words.every_line, 'Paid, and in the figures above', 'Medicare\'s fee is the one it publishes for a surgery center in ' + cases.full.place);
  ok('a_figure_is_never_empty', !/undefined|null|NaN|\[object/.test(s), s);
  // where the center charges less than Medicare's fee, the page says that the charge is what a price was held to
  await p.click('.sc-payers [data-im="scpayer"]:text-is("Aetna Medicare Advantage")'); await p.waitForFunction(() => /^Aetna Medicare Advantage/.test(document.querySelector('#scCodes').textContent));
  has('a_price_held_to_the_charge', await said(p), '95% of your own charge, $1,050.00', 'Compared with your own charge, which is lower');
  const lead = await p.evaluate(d => { const plain = scLead(d); d.insurers.forEach(i => i.codes.forEach(c => { c.at_charge = true; }));
    return [plain, scLead(d)].map(h => h.replace(/<[^>]*>/g, '')); }, cases.full);
  ok('the_lead_says_what_it_was_held_to', !lead[0].includes('average charge') && lead[1].includes("of Medicare's surgery center fee, or of your own average charge where that is lower, in 2026") && lead[1].includes('At that those services'), lead.join('\n'));
  // the whole of the first box: what it says is true of every row of the table under it
  const box = await p.evaluate(all => Object.fromEntries(Object.entries(all).map(([k, d]) => [k, scLead(d).replace(/<\/h2>/g, ' | ').replace(/<button.*<\/button>/g, '').replace(/<[^>]*>/g, '').trim()])), cases.leads);
  const is = (name, want) => ok('the_lead_' + name, box[name] === want, `${box[name]}\nand not: ${want}`), wait = 'A price is compared once at least 5 lines tell it and most of them agree. The table shows what each insurer allowed so far.';
  is('of_all_codes', "Of the insurers named here that you can negotiate with, Aetna is furthest under Medicare's fee | It allowed the center 86% of Medicare's surgery center fee in 2026, on 28 operations. At Medicare's fee those services would have been allowed about $4,510 more, the patients' part included. That is +$8,263 where it pays less, and -$3,749 where it pays more. This is a contract question: none of it can be appealed.");
  is('small_ones_under', "No insurer named here that you can negotiate with pays under Medicare's fee over all its codes | As far as prices can be read. Of those insurers, Aetna is furthest over it, at 135%, on 12 operations. Small insurers together pay under Medicare's fee: Small commercial insurers (2), at 63%.");
  is('small_ones_over', "No insurer named here that you can negotiate with pays under Medicare's fee over all its codes | As far as prices can be read. Of those insurers, Aetna is furthest over it, at 135%, on 12 operations.");
  is('at_the_fee', "No insurer named here that you can negotiate with pays under Medicare's fee over all its codes | As far as prices can be read.");
  const less = 'For some codes Aetna pays less: the table shows how much, where it pays less.';
  is('at_the_fee_but_for_a_rounding', `No insurer named here that you can negotiate with pays under Medicare's fee over all its codes | As far as prices can be read. ${less}`);
  is('over_it_with_a_code_under_it', `No insurer named here that you can negotiate with pays under Medicare's fee over all its codes | As far as prices can be read. Of those insurers, Aetna is furthest over it, at 141%, on 40 operations. ${less}`);
  is('nobody_to_negotiate_with', `No insurer you can negotiate with can be compared yet | ${wait}`);
  is('only_small_ones', `No insurer named here that you can negotiate with can be compared yet | ${wait} Small insurers together pay under Medicare's fee: Small commercial insurers (2), at 63%.`);
  is('a_mixed_row', `No insurer you can negotiate with can be compared yet | ${wait}`);
  is('nobody_compared', `No insurer can be compared yet | ${wait}`);
  // "nothing open" only where EMA shows no balance at all: neither one that is left out nor one below zero
  const open = await p.evaluate(all => Object.fromEntries(Object.entries(all).map(([k, d]) => [k, scOpen(d).replace(/<\/h2>/g, ' | ').replace(/<table[^]*<\/table>/g, ' ').replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()])), cases.open);
  const shows = (name, want) => ok('open_' + name, open[name].endsWith(want) && (name === 'nothing_at_all' || !/EMA shows nothing open/.test(open[name])), `${open[name]}\nand not: ${want}`), left = 'Not counted, because the claim is void or it is another bill of a service that is counted once: $3,000 on 1 line.';
  shows('billed_twice', `What is open on the center's bills | Nothing that is counted here is open. ${left}`);
  for(const name of ['a_credit', 'a_credit_on_a_void_claim']) shows(name, "What is open on the center's bills | Nothing that is counted here is open. 1 line has more paid or written off than was billed, $45 in all. That is not taken off here.");
  shows('nothing_at_all', "What is open on the center's bills | EMA shows nothing open on them.");
  shows('open_in_another_year', `Nothing that is counted here is open for services of 2026. ${left}`);
  await p.close();

  // with the keyboard alone: an insurer's codes, closed again where they were opened, and the year
  p = await opened(browser, all);
  await p.focus('.im-more [data-im="center"]'); await p.keyboard.press('Enter'); await p.waitForSelector('.sc-payers');
  ok('the_focus_is_on_the_title', await p.evaluate(() => document.activeElement.textContent) === 'Surgery center');
  const name = `.sc-payers [data-payer="${cases.words.payer}"]`;
  await p.focus(name); await p.keyboard.press('Enter');
  ok('its_codes_get_the_focus', await p.evaluate(() => document.activeElement.id) === 'scCodes' && await p.getAttribute(name, 'aria-expanded') === 'true');
  s = await said(p);
  await picture(p, 'center-codes');
  has('its_codes', s, ...cases.words.codes);
  await p.focus('.sc-codes [data-im="scpayer"]'); await p.keyboard.press('Enter');
  ok('closed_the_focus_goes_back', await p.evaluate(() => document.activeElement.dataset.im) === 'scpayer' && await p.locator('.sc-codes').count() === 0);
  await p.selectOption('[data-im="scyear"]', '2025'); await p.waitForFunction(() => /are shown without a comparison/.test(document.querySelector('#view').innerText));
  s = await said(p);
  await picture(p, 'center-2025');
  has('a_year_with_no_fee', s, "Medicare's surgery center fees are on file for 2026 and 2027. The prices of 2025 are shown without a comparison.");
  hasNot('a_year_with_no_fee_compares_nothing', s, 'furthest under', 'can be compared yet', "Of Medicare's fee", 'Where it pays more', 'of that year are not on file');
  ok('the_year_was_asked', p.asked.includes('?year=2025'), p.asked);
  await p.keyboard.press('Tab');
  await p.click('[data-im="scasc"]'); await p.waitForFunction(() => location.hash === '#calculator');
  ok('the_asc_page_opens', await p.evaluate(() => state.tab === 'calculator' && state.calc.view === 'asc'));
  ok('nothing_was_thrown', !p.thrown.length, p.thrown);
  await p.close();

  // a phone, and the dark theme
  p = await opened(browser, all, {viewport: {width: 390, height: 844}});
  await enter(p); await p.click(name); await p.waitForSelector('.sc-codes');
  await picture(p, 'center-phone');
  ok('nothing_sticks_out_of_a_phone', !(await everyOne(p)).length, JSON.stringify(await everyOne(p)));
  ok('each_figure_on_a_phone_has_its_heading', await p.evaluate(() => [...document.querySelectorAll('#view table.im-s tbody tr')].every(r => [...r.cells].slice(1).every(c => !c.textContent || !!c.dataset.label))));
  await p.close();
  p = await opened(browser, all, {colorScheme: 'dark'});
  await enter(p); await p.click(name); await p.waitForSelector('.sc-codes'); await picture(p, 'center-dark');
  // every word of the page is readable on what lies behind it
  const faint = await p.evaluate(() => { const rgb = c => (c.match(/[\d.]+/g) || []).map(Number), light = c => { const [r, g, b] = rgb(c).map(x => x / 255).map(x => x <= .03928 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4); return .2126 * r + .7152 * g + .0722 * b; };
    const under = e => { for(; e; e = e.parentElement){ const c = getComputedStyle(e).backgroundColor, a = rgb(c)[3]; if(a === undefined || a > .9) return c; } return 'rgb(0, 0, 0)'; };
    return [...document.querySelectorAll('#view *')].filter(e => [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()) && e.getClientRects().length && !e.closest('button.primary'))
      .filter(e => { const a = light(getComputedStyle(e).color), b = light(under(e)); return (Math.max(a, b) + .05) / (Math.min(a, b) + .05) < 4; }).map(e => e.textContent.slice(0, 50)).slice(0, 5); });
  ok('it_can_be_read_in_the_dark', !faint.length, faint);
  await p.close();

  // nothing to show, an old report, words that a browser could run
  p = await opened(browser, {'': cases.none});
  ok('no_center_no_button', await p.locator('.im-more [data-im="center"]').count() === 0 && p.asked.length === 1, p.asked);
  await p.evaluate(() => IM_ACTS.center()); await p.waitForSelector('.im-line');
  has('no_center_says_why', await said(p), "EMA's Production report holds no surgery center's bill.");
  await p.close();
  p = await opened(browser, {'': cases.failed});
  await enter(p, '.im-line');
  has('a_part_that_failed_says_so', await said(p), "The newest analysis could not make the surgery center's figures (WrongTotal). The rest of the insurer map is whole.");
  await p.close();
  p = await opened(browser, {'': cases.old});
  await enter(p);
  has('an_old_report', await said(p), "EMA's Production report is 23 days old. Nothing billed or paid after November 19, 2026 is in these figures. Upload a new one.");
  await p.close();
  const run = v => typeof v === 'string' && !/^[0-9a-f]{12}$|^\d{4}(-\d\d)*$|T\d\d:/.test(v) ? v + '<img src=x onerror=alert(1)>"\'&' : Array.isArray(v) ? v.map(run) : v && typeof v === 'object' ? Object.fromEntries(Object.entries(v).map(([k, x]) => [k, ['price_from', 'status', 'negotiable', 'fold', 'use'].includes(k) ? x : run(x)])) : v;
  p = await opened(browser, {'': run(cases.full)});
  await enter(p);
  const drawn = [];
  for(const b of await p.locator('.sc-payers [data-im="scpayer"]').all()){ await b.click(); drawn.push(await p.evaluate(() => [document.querySelectorAll('#view img').length, document.querySelector('.sc-codes').innerText.includes('<img src=x onerror=alert(1)>"\'&')])); }
  ok('every_word_of_the_server_is_text', drawn.length === cases.full.insurers.length && drawn.every(([img, text]) => !img && text), JSON.stringify(drawn));
  await p.close();
  await browser.close();
  const wrong = Object.entries(out).filter(([, r]) => !r[0]);
  console.log(JSON.stringify({checks: Object.keys(out).length, wrong: Object.fromEntries(wrong)}));
  process.exit(wrong.length ? 1 : 0);
})().catch(e => { console.log(JSON.stringify({checks: Object.keys(out).length, wrong: {stopped: [false, String(e.stack || e)], ...Object.fromEntries(Object.entries(out).filter(([, r]) => !r[0]))}})); process.exit(1); });
