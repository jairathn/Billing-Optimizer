// The owner's contract questions on the Worklist and Contracts pages, one row for each price list, in Chromium on the app itself over the
// invented stores of tests/test_contract_questions.py, which starts it: `many` holds every kind of group, `long` more billers' items than
// a page shows, `mixed` a group of twelve between a few billers' items and more of the owner's others than a page shows.
// Usage: node contract_questions_page.js <port of many> <port of long> <port of mixed> <user> <password> [folder for pictures].
// Prints {checks, wrong: {name: detail}}.
const { chromium } = require('playwright'), path = require('path');
const [many, long, mixed, username, password, shots] = process.argv.slice(2), out = {};
const ok = (name, cond, detail) => { out[name] = cond ? '' : 'wrong: ' + String(detail == null ? '' : typeof detail === 'string' ? detail : JSON.stringify(detail)).slice(0, 1500); };
const same = (name, got, want) => ok(name, JSON.stringify(got) === JSON.stringify(want), { got, want });

(async () => {
  const browser = await chromium.launch(), thrown = [];
  async function site(port, wide = 1280, tall = 900){
    const ctx = await browser.newContext({ viewport: { width: wide, height: tall }, isMobile: wide < 500, hasTouch: wide < 500, httpCredentials: { username, password } });
    await ctx.addInitScript(() => { try { localStorage.setItem('rw:guide:v1', '1'); localStorage.setItem('rw:person', 'Quorvalda Tisbenwick'); } catch (e) {} });
    const p = await ctx.newPage(), asked = [];
    p.on('pageerror', e => thrown.push(e.message)); p.on('request', r => asked.push(r.url().replace(/^https?:\/\/[^/]+/, '')));
    const s = { p, asked,
      go: async hash => { await p.goto(`http://127.0.0.1:${port}/${hash}`); await p.waitForSelector('table.wk tbody tr'); },
      // the page drawn again: what `act` does, then the list that comes of it
      redraw: async act => { await p.evaluate(() => { document.querySelector('table.wk').id = 'old'; }); await act(); await p.waitForFunction(() => document.querySelector('table.wk') && document.querySelector('table.wk').id !== 'old'); },
      // the list as it is drawn, top to bottom: the owner's line, a group with its words, the line before the rest, the ids of the items
      drawn: () => p.evaluate(() => [...document.querySelectorAll('table.wk tbody tr')].map(tr => { const t = tr.innerText.replace(/\s+/g, ' ').trim();
        return tr.matches('.wk-owner') ? 'owner: ' + t : tr.matches('.cq-row') ? 'group: ' + t : tr.matches('.cq-rest') ? 'rest: ' + t : tr.dataset.id ? Number('0x' + tr.dataset.id.slice(-4)) : 'other: ' + t; })),
      // the ticked items, by their number, and what the bar of actions says ('' where there is no bar)
      ticked: () => p.evaluate(() => [[...document.querySelectorAll('.sel:checked')].map(x => Number('0x' + x.value.slice(-4))), document.querySelector('#bulk').hidden ? '' : document.querySelector('#bulkN').textContent]),
      tick: n => p.click(`.sel[value$="${n.toString(16).padStart(4, '0')}"]`),
      crumb: () => p.evaluate(() => document.querySelector('#drawer .crumb').textContent),
      open: async act => { await act(); await p.waitForSelector('#drawer .dr-head:not([aria-busy])'); },
      shot: name => shots ? p.screenshot({ path: path.join(shots, name + '.png'), fullPage: true }) : null, close: () => ctx.close() };
    return s;
  }

  // ---------------------------------------------------------------- the Worklist: closed, one opened, closed again
  let s = await site(many); await s.go('#worklist');
  let rows = await s.drawn();
  const groups = ['group: Aetna: 2 codes in 3 questions, $1,470 Far below Medicare, 2025 to 2026 See its prices', 'group: Cigna: 2 codes, $700 Far below Medicare, 2026 See its prices',
    'group: Aetna Medicare Advantage: 1 code, $200 Below Medicare, 2026 See its prices', 'group: Harbor Test, Health & Life: 1 code, $100 Far below Medicare, 2026',
    'group: Aetna commercial HMO: 1 code, $60 Far below Medicare, 2026', 'group: Harbor Test, Health & Life: 1 code, $50 Below Medicare, 2026', 'group: Aetna, a plan with fees of its own: 1 code, $40 Far below Medicare, 2026', 'group: Payer not known: 1 code, $0 Far below Medicare'];
  const rest = "rest: The owner's other questions: 2 · $610";
  same('billers_first_then_one_row_a_price_list_then_the_rest', rows.map(r => /^owner/.test(r) ? 'owner' : r), [14, 15, 16, 'owner', ...groups, rest, 12, 13]);
  ok('the_owners_line_counts_every_item', /^owner: For the owner: 13 contract questions · \$3,230 in this list\. .* one row for each price list: press a row for its codes\.$/.test(rows[3]), rows[3]);
  same('the_counts_of_the_page', await s.p.evaluate(() => [...document.querySelectorAll('.wk-segs .seg')].map(e => e.textContent.trim())), ['Work now 3$220', 'Closes in 7 days None', 'Waiting 0', 'For the owner 14$3,260']);
  await s.shot('closed-laptop');
  await s.p.click('#selAll');
  ok('a_tick_for_all_ticks_what_is_drawn', await s.p.textContent('#bulkN') === '5 selected', await s.p.textContent('#bulkN'));
  await s.p.click('#selAll');
  const first = s.p.locator('[data-cq]').first();
  await s.redraw(() => first.click());
  rows = await s.drawn();
  same('a_press_opens_a_group_to_its_codes', rows.slice(4, 9), [groups[0], 0, 1, 2, groups[1]]);
  same('the_press_keeps_the_focus', await s.p.evaluate(() => [document.activeElement.dataset.cq, document.activeElement.getAttribute('aria-expanded'), document.querySelectorAll('[aria-expanded="true"][data-cq]').length]),
    [await first.getAttribute('data-cq'), 'true', 1]);
  same('a_row_says_its_code_year_and_clinicians', await s.p.evaluate(() => [...document.querySelectorAll('.cq-items td.what .l2')].map(e => e.textContent)), ['99214 · 2026, physicians', '99214 · 2025, physicians', '99213 · 2025, PAs and NPs']);
  await s.shot('open-laptop');
  // ---------------------------------------------------------------- the same panel, in the order the list is drawn
  await s.open(() => s.p.click('.cq-items tr.row'));
  ok('its_panel', /Item 4 of 8/.test(await s.crumb()) && /99214/.test(await s.p.textContent('#drawer')), await s.crumb());
  const words = await s.p.evaluate(() => document.querySelector('#drawer .dr-body, #drawer').innerText.replace(/Item \d+ of \d+/, ''));
  const next = async () => { const was = await s.p.evaluate(() => state.detailId); await s.p.click('#nextItem'); await s.p.waitForFunction(id => state.detailId !== id, was); return s.p.evaluate(() => parseInt(state.detailId.slice(-4), 16)); };
  same('next_goes_through_the_open_group_and_on', [await next(), await next(), await next(), await next(), await s.p.evaluate(() => document.querySelector('#nextItem').disabled)], [1, 2, 12, 13, true]);
  await s.p.keyboard.press('Escape');
  await s.redraw(() => first.click());
  same('a_second_press_closes_it', (await s.drawn()).slice(4), [...groups, rest, 12, 13]);
  await s.open(() => s.p.click('tr.row[data-id$="0010"]'));
  ok('next_passes_a_closed_group_by', /Item 3 of 5/.test(await s.crumb()) && await next() === 12, await s.crumb());
  await s.p.keyboard.press('Escape');
  // ---------------------------------------------------------------- the ticks stay over the opening and closing of a price list
  const second = s.p.locator('[data-cq]').nth(1);
  await s.tick(14); await s.tick(12);
  await s.redraw(() => first.click());
  same('opening_a_group_keeps_the_ticks', await s.ticked(), [[14, 12], '2 selected']);
  await s.tick(1);
  await s.redraw(() => second.click()); await s.tick(4);
  same('codes_of_two_groups_ticked_together', await s.ticked(), [[14, 1, 4, 12], '4 selected']);
  await s.redraw(() => first.click());
  same('closing_one_keeps_those_still_shown', await s.ticked(), [[14, 4, 12], '3 selected']);
  await s.redraw(() => first.click());
  same('what_left_the_page_is_not_ticked_again', await s.ticked(), [[14, 4, 12], '3 selected']);
  await s.redraw(() => first.click()); await s.redraw(() => second.click());
  // another list starts with none, and so do this one after it and a page opened before the answer of a press came
  const ticks = [];
  for(const payer of ['Aetna', '']){ await s.redraw(() => s.p.selectOption('select[data-f="payer"]', payer)); ticks.push((await s.drawn()).includes(14), await s.ticked()); }
  await s.tick(14); await s.redraw(() => s.p.evaluate(() => { document.querySelector('[data-cq]').click(); location.hash = '#denials'; })); ticks.push((await s.drawn()).includes(14), await s.ticked());
  same('another_list_starts_with_no_tick', ticks, [true, [[], ''], true, [[], ''], true, [[], '']]);
  await s.redraw(() => s.p.evaluate(() => { location.hash = '#worklist'; })); await s.redraw(() => first.click());
  // ---------------------------------------------------------------- a search and a filter find each item
  const find = async words => s.redraw(async () => { const q = s.p.locator('input[data-f="q"]:visible').first(); await q.fill(words); await q.press('Enter'); });
  await find('99214');
  rows = await s.drawn();
  same('a_search_shows_what_it_finds', rows.map(r => /^owner/.test(r) ? 'owner' : r), [14, 'owner', 'group: Aetna: 1 code in 2 questions, $1,400 Far below Medicare, 2025 to 2026 See its prices', 0, 1]);
  await s.redraw(() => s.p.click('[data-cq]'));
  same('a_press_closes_it_there_too', (await s.drawn()).slice(2).map(r => typeof r), ['string']);
  await find('');
  same('and_the_list_is_as_it_was_left', (await s.drawn()).slice(4), [...groups, rest, 12, 13]);
  await s.redraw(() => s.p.selectOption('select[data-f="payer"]', 'Cigna'));
  same('a_payer', (await s.drawn()).map(r => /^owner/.test(r) ? 'owner' : r), [15, 'owner', groups[1], "rest: The owner's other questions: 1 · $10", 13]);
  await s.redraw(() => s.p.selectOption('select[data-f="payer"]', 'Humana'));
  same('no_contract_question_no_group', await s.drawn(), [16]);
  await s.redraw(() => s.p.selectOption('select[data-f="payer"]', ''));
  // ---------------------------------------------------------------- the owner's own list: Start opens the first group, and its first item
  await s.redraw(() => s.p.click('[data-owner-seg]'));
  rows = await s.drawn();
  same('the_owners_own_list', rows.slice(1), ['group: Aetna: 3 codes in 4 questions, $1,500 Far below Medicare, 2025 to 2026 See its prices', ...groups.slice(1), rest, 12, 13]);
  ok('its_line', /^owner: For the owner: 14 contract questions · \$3,260\. /.test(rows[0]), rows[0]);
  await s.redraw(() => s.p.selectOption('select[data-f="payer"]', 'Aetna Medicare Advantage'));
  same('groups_alone', (await s.drawn()).slice(1), [groups[2]]);
  await s.open(() => s.p.click('#startFirst'));
  same('start_opens_the_first', [await s.p.evaluate(() => parseInt(state.detailId.slice(-4), 16)), (await s.drawn()).slice(1), await s.crumb()], [6, [groups[2], 6], 'Worklist · Item 1 of 1']);
  await s.p.keyboard.press('Escape');
  await s.redraw(() => s.p.evaluate(() => { state.filt.worklist = Object.assign({}, state.filt.worklist, {payer: 'Harbor Test, Health & Life'}); return render(); }));
  await s.open(() => s.p.click('#startFirst')); await s.p.keyboard.press('Escape'); await s.tick(7); await s.redraw(() => second.click());
  same('a_tick_after_start_stays_too', [(await s.drawn()).slice(1), await s.ticked()], [[groups[3], 7, groups[5], 8], [[7], '1 selected']]);
  // ---------------------------------------------------------------- the plan's page, and the way back
  await s.go('#contracts');
  same('the_contracts_page_too', (await s.drawn()).map(r => /^owner/.test(r) ? 'owner' : r), [16, 'owner', ...groups, rest, 12, 13]);
  await s.p.click('.cq-plan'); await s.p.waitForSelector('.im-codes');
  ok('its_prices_are_its_plans_page', /^Aetna commercial PPO/.test(await s.p.textContent('#view h1')) && await s.p.evaluate(() => location.hash) === '#insurers', await s.p.textContent('#view h1'));
  await s.p.goBack(); await s.p.waitForSelector('.cq-row');
  ok('back_is_the_list', await s.p.evaluate(() => location.hash) === '#contracts', await s.p.evaluate(() => location.hash));
  await s.close();

  // ---------------------------------------------------------------- more billers' items than a page shows: the groups come after the last of them
  s = await site(long); await s.go('#worklist');
  const more = () => s.p.evaluate(() => (document.querySelector('#moreRows') || {}).textContent || '');
  rows = await s.drawn();
  same('a_long_list_starts_with_the_billers', [rows.length, rows.filter(r => typeof r === 'string').length, await more()], [20, 0, 'Show 20 more']);
  await s.tick(rows[3]);
  await s.redraw(() => s.p.click('#moreRows'));
  same('and_goes_on_with_them', [(await s.drawn()).length, await more(), await s.ticked()], [40, 'Show 10 more', [[rows[3]], '1 selected']]);
  await s.redraw(() => s.p.click('#moreRows'));
  rows = await s.drawn();
  same('then_the_owners', [rows.length, rows.slice(48).map(r => typeof r === 'string' ? r.split(':')[0] : 'item'), await more()], [53, ['owner', 'group', 'rest', 'item', 'item'], '']);
  const key = await s.p.getAttribute('[data-cq]', 'data-cq');
  await s.redraw(() => s.p.click('[data-cq]'));
  const all = (await s.drawn()).filter(r => typeof r === 'number');
  ok('every_item_once', all.length === 51 && new Set(all).size === 51 && all[48] === 0, all);
  // Next at the end of what is shown asks for more, and comes to the open group where the list draws it
  await s.go('#today'.replace('today', 'worklist')); await s.p.evaluate(() => { state.lim = {}; });
  await s.p.evaluate(k => { state.cq = { worklist: new Set([k]) }; return render(); }, key);
  const walked = await s.p.evaluate(async () => { const n = [state.worklist.length]; for(let k = await state.wlNext(); k; k = await state.wlNext()) n.push(k); return { n, ids: state.worklist.map(id => parseInt(id.slice(-4), 16)), total: state.wlTotal }; });
  same('next_loads_what_the_list_would_draw', walked, { n: [20, 20, 11], ids: all, total: 51 });
  // a flag's line stands under its row in a group too, and its press takes the item off the list
  await s.redraw(() => s.p.evaluate(() => { state.lim.worklist = 60; return render(); }));
  same('a_flag_in_a_group', (await s.drawn()).slice(48, 52).map(r => typeof r === 'string' ? r.replace(/:.*|Let go/g, '').slice(0, 24) : r), ['owner', 'group', 0, 'other']);
  await s.redraw(() => s.p.click('.cq-items .flag-off'));
  same('its_press', [(await s.drawn()).filter(r => typeof r === 'string').map(r => r.slice(0, 42)), (await s.drawn()).length], [['owner: For the owner: 2 contract questions'], 51]);
  await s.close();

  // ---------------------------------------------------------------- an open group in the middle of a page: Next asks for the next page, as the list would
  s = await site(mixed); await s.go('#worklist');
  await s.redraw(() => s.p.click('[data-cq]'));
  const steps = await s.p.evaluate(async () => { const n = [state.worklist.length], lim = []; for(let k = await state.wlNext(); k; k = await state.wlNext()){ n.push(k); lim.push(state.lim.worklist); }
    return { n, lim, ids: state.worklist.map(id => parseInt(id.slice(-4), 16)), total: state.wlTotal }; });
  same('next_goes_on_a_page_at_a_time', steps, { n: [32, 20, 15], lim: [40, 60], ids: [...Array(6).keys()].map(n => 12 + n).concat([...Array(12).keys()], [...Array(49).keys()].map(n => 18 + n)), total: 67 });
  // more of the reasons of one kind of work: the same list, with its ticks
  await s.redraw(() => s.p.selectOption('.lh-tools select[data-f="kind"]', 'check'));
  await s.tick(13);
  await s.redraw(() => s.p.click('.more-why'));
  same('more_reasons_keep_the_ticks', [await s.p.locator('.why-chips [data-sig]').count(), await s.ticked()], [6, [[13], '1 selected']]);
  // the takebacks have the same bar and the same "Show more"
  await s.go('#fees'); await s.tick(70); await s.redraw(() => s.p.click('#moreRows'));
  const longer = [await s.p.locator('.sel').count(), await s.ticked()]; await s.redraw(() => s.p.click('[data-l="takebacks"][data-show=""]'));
  same('more_takebacks_keep_the_ticks', [longer, await s.p.locator('.sel').count(), await s.ticked()], [[24, [[70], '1 selected']], 20, [[], '']]);
  await s.close();

  // ---------------------------------------------------------------- a phone
  for(const [name, hash] of [['worklist', '#worklist'], ['contracts', '#contracts']]){
    s = await site(many, 390, 844); await s.go(hash); await s.redraw(() => s.p.locator('[data-cq]').first().click()); await s.p.waitForTimeout(200);
    const seen = await s.p.evaluate(() => { const w = document.documentElement.clientWidth, box = e => e.getBoundingClientRect(), all = q => [...document.querySelectorAll('table.wk ' + q)];
      return { wide: document.documentElement.scrollWidth - w, out: all('*').filter(e => e.getClientRects().length && box(e).right > w + 1).map(e => e.tagName + '.' + e.className).slice(0, 4),
        narrow: all('tr.group-row td').filter(e => box(e).width < 280).length, low: all('.cq-open, .cq-plan').filter(e => box(e).height < 36).length,
        codes: all('.cq-items td.what .l2').map(e => [e.textContent, e.scrollWidth <= e.clientWidth && !!e.getClientRects().length]) }; });
    same(name + '_on_a_phone', seen, { wide: 0, out: [], narrow: 0, low: 0, codes: [['99214 · 2026, physicians', true], ['99214 · 2025, physicians', true], ['99213 · 2025, PAs and NPs', true]] });
    await s.shot(name + '-phone'); await s.close();
  }
  same('nothing_is_thrown', thrown, []);
  await browser.close();
  const wrong = Object.fromEntries(Object.entries(out).filter(([, d]) => d));
  console.log(JSON.stringify({ checks: Object.keys(out).length, wrong }));
  process.exit(Object.keys(wrong).length ? 1 : 0);
})().catch(e => { console.log(JSON.stringify({ checks: Object.keys(out).length, wrong: Object.assign(Object.fromEntries(Object.entries(out).filter(([, d]) => d)), { stopped: String(e.stack || e).slice(0, 1500) }) })); process.exit(1); });
