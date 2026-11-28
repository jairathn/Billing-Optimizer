// The shell's question beside a button (RWShell.ask and askText, shell.js) and its toasts (RWShell.say), in a browser on a
// bare page (Playwright, Chromium; no server, no data), for tests/test_shell.py (review uiv-f). Usage:
//   node shell_ask_check.js <remitwatch/static>
// Prints one JSON line {checks: {...}, fails: [...]}; exit 1 when a check fails.
//   replaced      a question asked again from the same place (a second press) settles the first one as a no (uiv-f-3)
//   left          a question whose bar left the page lets the next Escape reach the page (uiv-f-3)
//   named         the question's words name its group and describe its Yes (uiv-f-3)
//   still         Yes on a question whose subject changed while it was open (o.still false) does nothing and says
//                 o.changed; askText the same (uiv-f-1, uiv-f-2)
//   table         a question asked from a table row takes a row of its own under it, across the columns, inside the
//                 visible width of a table that scrolls sideways (uiv-f-4)
//   toasts        a failure stays until it is closed and is said at once (role alert); a plain toast goes (uiv-f-9)
//   readback      faxes.js's read-back holds the number field while it is asked; a number changed anyway is not saved and
//                 the person is told; after a Yes the field stays held until the save is over (uiv-f-1)
// Every word and number is invented.
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');
const dir = process.argv[2] || path.join(__dirname, '..', 'remitwatch', 'static');
const shell = fs.readFileSync(path.join(dir, 'shell.js'), 'utf8');
const faxes = fs.readFileSync(path.join(dir, 'faxes.js'), 'utf8');
const css = fs.readFileSync(path.join(dir, 'rw.css'), 'utf8');
const sleep = ms => new Promise(ok => setTimeout(ok, ms));

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 900, height: 700 } });
  const fails = [], checks = {};
  page.on('pageerror', e => fails.push('pageerror: ' + e.message));
  page.on('dialog', d => { fails.push('a browser box: ' + d.type()); d.dismiss().catch(() => {}); });
  await page.clock.install();
  await page.setContent(`<!doctype html><html><head><style>${css}</style></head><body>
    <div id="bar"><button id="go">Mark sent</button></div><div id="view"><button id="other">Other</button></div>
    <div class="scroll" id="sc" style="width:420px;overflow-x:auto"><table class="data" style="width:1200px"><tbody>
      <tr><td>Invented Payer A</td><td>one</td><td>two</td><td>three</td><td><button id="inrow">Accept</button></td></tr>
      <tr><td>Invented Payer B</td><td colspan="2">wide</td><td>three</td><td><button>Accept</button></td></tr>
    </tbody></table></div>
    <input id="num" value="859 555 0177"><button id="save">Save</button>
  </body></html>`);
  await page.addScriptTag({ content: shell });
  await page.addScriptTag({ content: faxes });

  // replaced: a second press asks again; the first question settles as a no, so its await never hangs
  checks.replaced = await page.evaluate(async () => {
    window.__first = 'pending';
    RWShell.ask(document.querySelector('#go'), 'Mark 7 items as sent?', { yes: 'Yes, mark 7 sent' }).then(v => { window.__first = v; });
    RWShell.ask(document.querySelector('#go'), 'Mark 7 items as sent?', { yes: 'Yes, mark 7 sent' });
    await Promise.resolve(); await Promise.resolve();
    return { first: window.__first, bars: document.querySelectorAll('.inline-ask').length };
  });
  if (checks.replaced.first !== false || checks.replaced.bars !== 1) fails.push('replaced: ' + JSON.stringify(checks.replaced));
  await page.click('.inline-ask .ia-no');

  // left: the page drawn again under an open question; the next Escape is the page's own
  checks.left = await page.evaluate(() => {
    let seen = 0; document.addEventListener('keydown', e => { if (e.key === 'Escape') seen++; });
    RWShell.ask(document.querySelector('#go'), 'Discard this report?', { yes: 'Yes, discard it' });
    document.querySelector('#bar').innerHTML = '<button id="go">Mark sent</button>';
    document.querySelector('#other').focus();
    document.querySelector('#other').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    return { seen };
  });
  if (checks.left.seen !== 1) fails.push('left: the page saw the Escape ' + checks.left.seen + ' time(s), not once');

  // named: the question names its group and describes Yes
  checks.named = await page.evaluate(() => {
    RWShell.ask(document.querySelector('#go'), 'Mark 7 items as sent?', { yes: 'Yes, mark 7 sent' });
    const y = document.querySelector('.inline-ask .ia-yes'), g = y.closest('.inline-ask');
    const d = y.getAttribute('aria-describedby'), l = g.getAttribute('aria-labelledby');
    const said = id => (id && document.getElementById(id) || {}).textContent || '';
    return { described: /sent\?/.test(said(d)), named: /sent\?/.test(said(l)) };
  });
  if (!checks.named.described || !checks.named.named) fails.push('named: ' + JSON.stringify(checks.named));
  await page.click('.inline-ask .ia-no');

  // still: the subject changed while the question was open; Yes changes nothing and says so (ask and askText)
  checks.still = await page.evaluate(async () => {
    const out = {};
    let same = true;
    const p = RWShell.ask(document.querySelector('#go'), 'Mark 7 items as sent?', { yes: 'Yes, mark 7 sent', still: () => same,
      changed: 'The ticked items changed while the question was open. Nothing was changed.' });
    same = false;
    document.querySelector('.inline-ask .ia-yes').click();
    out.ask = await p;
    const t = [...document.querySelectorAll('#rwToasts .toast')].pop();
    out.said = t ? t.querySelector('.t-text').textContent : '';
    out.alert = t ? t.getAttribute('role') : null;
    out.focus = document.activeElement && document.activeElement.id;
    same = true;
    const q = RWShell.askText(document.querySelector('#go'), { text: 'Let go of 3 items? Why?', yes: 'Let go of 3', still: () => same,
      changed: 'The ticked items changed while the question was open. Nothing was let go.' });
    document.querySelector('.inline-ask input').value = 'An invented reason';
    same = false;
    document.querySelector('.inline-ask .ia-yes').click();
    out.askText = await q;
    out.said2 = ([...document.querySelectorAll('#rwToasts .toast')].pop() || { textContent: '' }).textContent;
    same = true;
    const r = RWShell.ask(document.querySelector('#go'), 'Mark 7 items as sent?', { yes: 'Yes', still: () => same });
    document.querySelector('.inline-ask .ia-yes').click();
    out.plain = await r;
    return out;
  });
  const st = checks.still;
  if (st.ask !== false || !/Nothing was changed/.test(st.said) || st.alert !== 'alert' || st.focus !== 'go') fails.push('still (ask): ' + JSON.stringify(st));
  if (st.askText !== null || !/Nothing was let go/.test(st.said2)) fails.push('still (askText): ' + JSON.stringify(st));
  if (st.plain !== true) fails.push('still: a question whose subject did not change says yes: ' + JSON.stringify(st));

  // table: a question from a row takes its own row under it, across the columns, inside the visible width
  checks.table = await page.evaluate(() => {
    const b = document.querySelector('#inrow'), tr = b.closest('tr');
    RWShell.ask(b, 'Accept this pattern (Invented Payer A, CO-45) as written off by the policy: 4 items worth $123.00?', { yes: 'Yes, accept' });
    const bar = document.querySelector('.inline-ask'), row = bar && bar.closest('tr'), cell = bar && bar.closest('td');
    const sc = document.querySelector('#sc').getBoundingClientRect(), r = bar.getBoundingClientRect();
    const yes = bar.querySelector('.ia-yes').getBoundingClientRect();
    return { own_row: !!row && row !== tr && row.previousElementSibling === tr && row.classList.contains('inline-ask-row'),
             span: cell ? cell.colSpan : 0, cols: tr.cells.length, in_cell_of_button: b.parentElement.contains(bar),
             yes_right: Math.round(yes.right), visible_right: Math.round(sc.right), bar_width: Math.round(r.width) };
  });
  const tb = checks.table;
  if (!tb.own_row || tb.span < tb.cols || tb.in_cell_of_button || tb.yes_right > tb.visible_right) fails.push('table: ' + JSON.stringify(tb));
  await page.click('.inline-ask .ia-no');
  checks.table_closed = await page.evaluate(() => document.querySelectorAll('tr.inline-ask-row').length);
  if (checks.table_closed !== 0) fails.push('table: the question\'s row stayed after Cancel');

  // toasts: a failure stays until closed; a plain toast goes after 8 s
  await page.evaluate(() => { document.querySelectorAll('#rwToasts .toast').forEach(t => t.remove());
    RWShell.say('The export did not come back (no connection).', { error: true }); RWShell.say('Saved.'); });
  await page.clock.runFor(60000);
  checks.toasts = await page.evaluate(() => [...document.querySelectorAll('#rwToasts .toast')].map(t => ({ text: t.querySelector('.t-text').textContent, role: t.getAttribute('role') })));
  if (checks.toasts.length !== 1 || !/did not come back/.test(checks.toasts[0].text) || checks.toasts[0].role !== 'alert') fails.push('toasts: ' + JSON.stringify(checks.toasts));

  // readback: faxes.js's faxReadBack and faxSaving on a number field
  checks.readback = await page.evaluate(async () => {
    const out = {}, input = document.querySelector('#num'), b = document.querySelector('#save');
    const d = faxDigits(input.value);
    let p = faxReadBack(b, 'Invented Payer A', 'appeal', d, '', input);
    out.held = input.readOnly;
    out.question = document.querySelector('.inline-ask .ia-text').textContent.includes('(859) 555-0177');
    input.value = '859 555 0199';                               // corrected in the field anyway (or by a script)
    document.querySelector('.inline-ask .ia-yes').click();
    out.changed = await p;
    out.let_go = !input.readOnly;
    out.said = ([...document.querySelectorAll('#rwToasts .toast')].pop() || { textContent: '' }).textContent;
    p = faxReadBack(b, 'Invented Payer A', 'appeal', faxDigits(input.value), '', input);
    document.querySelector('.inline-ask .ia-yes').click();
    out.yes = await p;
    out.held_after_yes = input.readOnly;
    let during = null;
    if (typeof faxSaving === 'function') await faxSaving(input, async () => { during = input.readOnly; });
    out.held_during_save = during;
    out.let_go_after_save = !input.readOnly;
    p = faxReadBack(b, 'Invented Payer A', 'appeal', faxDigits(input.value), '', input);
    document.querySelector('.inline-ask .ia-no').click();
    out.no = await p;
    out.let_go_after_no = !input.readOnly;
    return out;
  });
  const rb = checks.readback;
  if (!rb.held || !rb.question || rb.changed !== false || !rb.let_go || !/nothing was saved/.test(rb.said)) fails.push('readback (changed): ' + JSON.stringify(rb));
  if (rb.yes !== true || !rb.held_after_yes || !rb.held_during_save || !rb.let_go_after_save) fails.push('readback (yes): ' + JSON.stringify(rb));
  if (rb.no !== false || !rb.let_go_after_no) fails.push('readback (no): ' + JSON.stringify(rb));

  console.log(JSON.stringify({ checks, fails }));
  await browser.close();
  process.exit(fails.length ? 1 : 0);
})().catch(e => { console.log(JSON.stringify({ fails: ['crash: ' + (e && e.stack || e)] })); process.exit(1); });
