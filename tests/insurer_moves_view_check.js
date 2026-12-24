// The page "Price changes" of the Insurers map (remitwatch/static/insurer_moves.js), drawn from the answer that tests/test_insurer_moves.py
// hands it: node insurer_moves_view_check.js <static dir> <answer.json> [layout [folder for pictures]]. Prints {checks, wrong}; exit 1 when one is
// wrong. With "layout" it is drawn in Chromium as wide as a laptop and a phone show it. Everything here is invented.
const fs = require('fs'), vm = require('vm'), path = require('path');
const dir = process.argv[2], read = f => fs.readFileSync(path.join(dir, f), 'utf8'), answer = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const out = {}, ok = (name, cond, detail) => { out[name] = [!!cond, cond ? '' : String(detail).slice(0, 1500)]; };
const copy = x => JSON.parse(JSON.stringify(x));
const text = html => html.replace(/<[^>]*>/g, ' ').replace(/&nbsp;/g, ' ').replace(/&#39;/g, "'").replace(/&quot;/g, '"').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&').replace(/\s+/g, ' ').replace(/ ([.,:;)])/g, '$1').trim();
const has = (name, html, ...parts) => { const t = text(html), missing = parts.filter(p => !t.includes(p)); ok(name, !missing.length, 'missing: ' + missing.join(' | ') + '\nin: ' + t); };
const hasNot = (name, html, ...parts) => { const there = parts.filter(p => p instanceof RegExp ? p.test(html) : text(html).includes(p)); ok(name, !there.length, 'there: ' + there.join(' | ')); };

// The pages' own scripts, with as much of a browser as this page needs
function site(body){
  const index = read('index.html'), grab = re => index.match(re)[0], asked = [];
  const ctx = {console, URLSearchParams, setTimeout, clearTimeout, state: {tab: 'insurers', meta: {}}, document: {getElementById: () => null, body: {}},
    history: {state: null, pushState(s){ this.state = s; }, replaceState(s){ this.state = s; }}, openDetail(){}, openClaim(){}, render(){},
    fetch: async a => { asked.push(a); return {ok: true, status: 200, json: async () => copy(a.includes('/moves') ? body : list)}; }};
  ctx.window = Object.assign(ctx, {matchMedia: () => ({matches: false}), addEventListener(){}, getSelection: () => '', scrollTo(){}, scrollY: 0});
  vm.createContext(ctx);
  const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const plansOf = [^\n]*\n/, /const esc = [^\n]*\n/, /async function api\(path, opts\)\{[\s\S]*?return r\.json\(\); \}/, /function qs\(o\)[^\n]*\n/].map(grab).join('\n');
  for(const src of [helpers, 'const palette = [];', read('providers.js'), read('insurers.js'), read('insurer_moves.js')]) vm.runInContext(src, ctx);
  const run = code => vm.runInContext(code, ctx);
  const draw = (now = {}) => { ctx.state.im = {trail: [], now: {view: 'moves', data: copy(body), open: {}, wide: [], ...now}}; return run('IM_VIEWS.moves.html(state.im)'); };
  // the tab as a person opens it, and the press of a button of it
  const v = {innerHTML: '', isConnected: true, classList: {add(){}, remove(){}}, addEventListener(){}, contains: () => false, querySelectorAll: () => [], querySelector: () => ({focus(){}, value: '', dataset: {}})};
  const press = async act => { const tag = v.innerHTML.match(new RegExp(`<button[^>]* data-im="${act}"[^>]*>`))[0], b = {tagName: 'BUTTON', dataset: Object.fromEntries([...tag.matchAll(/ data-([a-z]+)="([^"]*)"/g)].map(m => [m[1], m[2]])), closest: s => s === '[data-im]' ? b : null};
    await v.onclick({target: b}); };
  return {ctx, draw, run, asked, v, press};
}
const list = JSON.parse(fs.readFileSync(path.join(__dirname, 'imap_answers.json'), 'utf8')).list.body;
const one = answer.down[0], page = site(answer);

async function main(){
  const tab = site(answer);
  await tab.ctx.insurersTab(tab.v);
  has('a_button_of_the_first_page', tab.v.innerHTML, 'Price changes and new plans');
  await tab.press('moves');
  ok('it_asks_its_address', tab.asked.filter(a => a.includes('/moves')).join() === '/api/insurers/moves', tab.asked.join());
  has('it_is_drawn', tab.v.innerHTML, 'Price changes What an insurer allowed for a service before', 'Humana commercial PPO');
  const html = page.draw(), [before] = html.split('How these figures');
  has('a_cut', before, 'Paid less than before', 'Humana commercial PPO', '-$176 a year', '11102 Biopsies Office Physician $80.00 $72.00 -10% +1% Jul 2026 11 few: a change, or a mistake? -$176');
  has('a_rise_at_two_plans_of_one_list', before, 'Paid more than before', 'Check that your own charge is still above each new amount', 'Aetna +$230 a year', 'One price list for 2 plans:',
    'Aetna commercial PPO (MAPLE PPO)', 'Aetna commercial PPO (BIRCH PPO)', '99214 Established patient visits Office Physician $95.00 $100.00 +5% +9% Jan 2026 44 +$230');
  has('what_it_can_and_cannot_say', before, 'A payment shows what was paid, not why.', 'Ask the insurer before you treat it as your new price.', 'Changes from Dec 2025 on.');
  hasNot('no_claim_of_a_reason', before, 'the insurer changed', 'new contract', 'your network');
  has('no_new_plan', before, 'New plans', 'No plan with 11 patients or more paid you for the first time in the last months.');
  hasNot('nothing_empty', before, /undefined|NaN|\[object|null/, 'Moved as Medicare', 'Drugs, skin substitutes and radiation');
  ok('it_is_a_page_of_the_map', page.run("IM_VIEWS.moves.name({}) + JSON.stringify(IM_VIEWS.moves.ask({})) + IM_MORE.map(x => x.act).join() + typeof IM_ACTS.moves") === 'Price changes{}' + page.run('IM_MORE.map(x => x.act).join()') + 'function'
    && page.run("IM_MORE.some(x => x.act === 'moves')"), page.run('JSON.stringify(IM_MORE)'));

  // what a reader has to know first: that the worklist asks for it, and that few people are behind it
  const row = (r, more) => Object.assign(copy(r), more), at = (edit, now) => { const b = copy(answer); edit(b); return site(b).draw(now).split('How these figures')[0]; };
  has('asked_for', at(b => Object.assign(b.down[0].rows[0], {asked: true, few_patients: true})), '11 the worklist asks for the difference under 11 patients -$176');
  has('enough_payments', at(b => Object.assign(b.down[0].rows[0], {lines_now: 20})), 'Jul 2026 20 -$176');
  has('at_one_plan_of_two', at(b => { b.up[0].rows.push(row(b.up[0].rows[0], {code: '99215', plan: b.up[0].plans[1], plans_n: 1})); }), '99215 Established patient visits Aetna commercial PPO (BIRCH PPO) only');
  has('at_some_plans', at(b => { b.up[0].plans.push({plan_id: 'a'.repeat(12), name: 'Aetna commercial PPO (OAK PPO)'}); }), 'at 2 of the 3 plans');
  has('as_medicare', at(b => { b.medicare = [copy(b.down[0])]; }), "Moved as Medicare's fee did", "by about the same percent as Medicare's own fee from one year to the next");
  has('drugs', at(b => { b.apart = [copy(b.down[0])]; }), 'Drugs, skin substitutes and radiation', 'None of this is in the figures above.');
  // nothing moved, a file too short for new plans, a part that failed
  has('nothing_moved', at(b => { b.down = []; b.up = []; }), 'No price that can be told moved in these months.');
  has('too_short', at(b => { b.long_enough = false; }), 'A plan can be told to be new once 12 full months of payments are on file.');
  const failed = at(b => { Object.assign(b, {failed: 'KeyError', down: [], up: []}); });
  has('failed', failed, 'The newest analysis could not work out the price changes (KeyError). The next one tries again.');
  hasNot('failed_says_nothing_else', failed, 'No price that can be told moved', 'New plans');
  // new plans: what is known of each
  const plans = [{plan_id: 'b'.repeat(12), name: 'Cigna commercial HMO', insurer: 'Cigna', first_month: '2026-10', patients: 14, allowed_cents: 123400, was: {plan_id: one.plans[0].plan_id, name: one.plans[0].name}, was_patients: 12, insurer_new: false},
    {plan_id: 'c'.repeat(12), name: 'Oscar commercial EPO', insurer: 'Oscar', first_month: '2026-11', patients: 11, allowed_cents: 80000, was: null, was_patients: null, insurer_new: true},
    {plan_id: 'd'.repeat(12), name: 'Elevance commercial EPO', insurer: 'Elevance', first_month: '2099-01', patients: 12, allowed_cents: 0, was: null, was_patients: null, insurer_new: false}];
  has('new_plans', at(b => { b.new_plans = plans; }), 'It may be a plan you know under a new name.', 'Cigna commercial HMO Oct 2026 14 $1,234 12 of them were paid for by Humana commercial PPO before.',
    'Oscar commercial EPO Nov 2026 11 $800 Nothing from Oscar is on file before that month.', 'Elevance commercial EPO Jan 2099 12 All of them came after these months');
  // many: the first are shown until all are asked for
  const many = (n, make) => b => { b.down = Array.from({length: n}, (_, i) => make(copy(one), i)); };
  const lists = many(12, (g, i) => { g.plans[0].name = 'Plan ' + i; return g; }), codes = b => { b.down[0].rows = Array.from({length: 9}, (_, i) => row(one.rows[0], {code: '1110' + i})); };
  const n = html => (html.match(/class="mv-group"/g) || []).length, rows = html => (html.split('Paid more')[0].match(/<tr><td><button/g) || []).length;
  ok('the_first_lists', n(at(lists)) === 9 && at(lists).includes('Show all 12 of them') && n(at(lists, {wide: ['down']})) === 13 && at(lists, {wide: ['down']}).includes('Show the first 8 of them'), n(at(lists)));
  ok('the_first_codes', rows(at(codes)) === 5 && at(codes).includes('Show all 9 codes') && rows(at(codes, {wide: ['down0rows']})) === 9, rows(at(codes)));
  ok('two_more_are_shown', n(at(many(10, g => g))) === 11, n(at(many(10, g => g))));
  // a server's words are text, never the page's own
  const bad = '<img src=x onerror=alert(1)>"\'&', evil = at(b => { for(const g of [b.down[0], b.up[0]]){ g.name = bad; g.insurer = bad; g.plans.forEach(p => { p.name = bad; }); g.rows.forEach(r => { r.code = bad; r.family = bad; }); }
    b.new_plans = plans.map(p => ({...p, name: bad, insurer: bad, was: p.was && {...p.was, name: bad}})); });
  hasNot('escaped', evil, /<img/, /onerror=alert\(1\)>"/);
  if(process.argv[4] === 'layout') await layout(at(b => { Object.assign(b, {new_plans: plans, medicare: [copy(b.up[0])], apart: [copy(b.down[0])]}); Object.assign(b.down[0].rows[0], {asked: true, few_patients: true});
    b.down[0].rows.push(row(one.rows[0], {code: '11103', family: 'Biopsies', year_cents: -4000}), row(one.rows[0], {code: '88305', family: 'Pathology', part: '26', year_cents: -1200, lines_now: 31})); }));
  const wrong = Object.fromEntries(Object.entries(out).filter(([, r]) => !r[0]));
  console.log(JSON.stringify({checks: Object.keys(out).length, wrong}));
  process.exit(Object.keys(wrong).length ? 1 : 0);
}

async function layout(html){
  const browser = await require('playwright').chromium.launch();
  for(const [screen, wide, tall, room] of [['laptop', 1280, 900, '984px'], ['phone', 390, 844, 'auto']]){
    const p = await browser.newPage({viewport: {width: wide, height: tall}});
    await p.setContent(`<!doctype html><html><head><meta name="viewport" content="width=device-width"><style>${read('rw.css')}</style></head><body><main id="view" style="margin:0;max-width:none"><div style="width:${room}"><div class="im-page">${html}</div></div></main></body></html>`);
    const seen = await p.evaluate(phone => { const page = document.querySelector('#view > div').getBoundingClientRect(), scrolls = e => { for(; e.id !== 'view'; e = e.parentElement) if(/auto|scroll/.test(getComputedStyle(e).overflowX)) return true; return false; };
      const drawn = [...document.querySelectorAll('#view > div *')].filter(e => e.getClientRects().length && !e.closest('.sr-only'));
      return {out: drawn.filter(e => e.getBoundingClientRect().right > page.right + 1 && !scrolls(e)).map(e => e.tagName + '.' + e.className + ': ' + e.textContent.slice(0, 60)).slice(0, 5),
        pushed: [...document.querySelectorAll('#view .scroll')].filter(e => e.scrollWidth > e.clientWidth + 1).map(e => `${e.scrollWidth} in ${e.clientWidth}: ${e.textContent.slice(0, 40)}`)}; }, screen === 'phone');
    if(process.argv[5]) await p.screenshot({path: path.join(process.argv[5], `moves-${screen}.png`), fullPage: true});
    ok('on_a_' + screen, !seen.out.length && !seen.pushed.length, JSON.stringify(seen));
    await p.close();
  }
  await browser.close();
}
main();
