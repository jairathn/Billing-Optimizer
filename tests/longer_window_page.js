// The pages' own drawing of an expired item a longer window of its payer's may still cover (tests/test_longer_window_pages.py):
// the page's scripts run here and ask the site itself, on a port of this machine, so the row, the count beside Expired, the list
// it opens, the panel and the fax are what a person sees. Prints one JSON line.
// Usage: node longer_window_page.js <static dir> <port> <finding id of a marked item with its packet built>. Every item is invented.
const fs = require('fs'), vm = require('vm'), path = require('path');
const [stat, port, fid] = process.argv.slice(2);
const read = f => fs.readFileSync(path.join(stat, f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /function qs\([^\n]*\n/,
  /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n');
// the stand-in page of the owner's work test: a root element that holds its HTML as text and finds its elements in it
const El = vm.runInNewContext(grab(fs.readFileSync(path.join(__dirname, 'owner_work_page.js'), 'utf8'), /const VOID = [\s\S]*?\n\}\n(?=const calls)/) + '\nEl');
const base = `http://127.0.0.1:${port}`, XHR = { 'X-Requested-With': 'remitwatch' };
const got = async (p, o) => { const r = await fetch(base + p, o); if (!r.ok) throw new Error(r.status + ' for ' + p); return r.json(); };
// the panel's own window (the fax preview): every element by its id
const els = {};
const node = id => els[id] || (els[id] = { id, innerHTML: '', className: '', dataset: {}, disabled: false, checked: false, kids: [], said: '',
  get textContent() { return this.said; }, set textContent(t) { this.said = t; this.innerHTML = ''; this.kids = []; },      // (its text put anew clears it)
  classList: { add() {}, remove() {}, contains: () => true }, scrollIntoView() {}, querySelector: q => node(q.slice(1)), querySelectorAll: () => [],
  appendChild(k) { this.kids.push(k); }, insertAdjacentHTML(at, h) { this.innerHTML += h; } });
const posts = [], asked = [], opened = [];
let bulk = true;            // a bulk change is only written down here; the fax is really sent (to the test's own fax line)
const sent = async (p, o) => {
  if (!o || o.method !== 'POST') return got(p);
  const body = JSON.parse(o.body);
  posts.push([p, body]);
  return bulk ? { ok: true, updated: (body.ids || []).length, changed: [], in_flight: [] } : got(p, Object.assign({}, o, { headers: Object.assign({}, o.headers, XHR) }));
};
const ctx = { console, Date, Math, JSON, Promise, Set, Map, URLSearchParams, setTimeout, clearTimeout, Number, String, Object, Array, RegExp, Intl, isNaN,
  encodeURIComponent, decodeURIComponent, location: { hash: '' }, navigator: {}, alert() {}, confirm: () => false, showPhi: () => false,
  state: { tab: 'worklist', filt: {}, page: {}, lim: {}, meta: {} }, api: (p, o) => sent(p, o), render: async () => {}, openDetail: id => { opened.push(id); },
  closeDetail() {}, localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, window: {}, $: q => node(q.slice(1)),
  RWShell: { say() {}, ask: async (el, text) => { asked.push(text); return true; }, askText: async () => null },
  document: { querySelector: () => null, querySelectorAll: () => [], createTextNode: t => ({ text: t }),
    createElement: t => ({ tag: t, id: '', textContent: '', remove() {} }) } };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js'), read('faxes.js')]) vm.runInContext(src, ctx);
const ev = { preventDefault() {}, stopPropagation() {} };
const plain = x => JSON.parse(JSON.stringify(x === undefined ? null : x));
const until = async f => { for (let i = 0; i < 400 && !f(); i++) await new Promise(ok => setTimeout(ok, 25)); };
async function list(filt) {
  if (filt) ctx.state.filt = { worklist: filt };
  const v = new El('main');
  await ctx.deskTab(v, 'worklist');
  const rows = v.querySelectorAll('tr.row').map(tr => { const d = tr.querySelector('td.day');
    return { id: tr.dataset.id, l1: d.querySelector('.l1').text, l2: d.querySelector('.l2').text, title: d.attrs.title,
      closed: tr.dataset.closed === '1', longer: tr.dataset.longer === '1' }; });
  const notes = v.querySelectorAll('tr.wk-longer').map(tr => ({ id: tr.dataset.for, text: tr.text, how: tr.querySelector('td').attrs.title }));
  const q = v.querySelector('.wk-quiet'), link = v.querySelector('.see-longer'), go = v.querySelector('#startFirst');
  return { v, rows, notes, quiet: q ? q.text : '', link, start: go ? go.text : null,
    bulk: v.querySelectorAll('#bulk [data-bulk]').map(b => b.dataset.bulk), bulk_fax: !!v.querySelector('#bulkFax'),
    everything: !!v.querySelector('#fxEverything'), chips: v.querySelectorAll('.fchip').map(c => c.text),
    how: v.querySelectorAll('.wk-how').map(c => c.text), kinds: v.querySelectorAll('.todo-row .tr-do').map(c => c.text),
    on: v.querySelectorAll('.see-state').filter(a => a.cls.includes('on')).map(a => a.text) };
}
const said = l => { const { v, link, ...rest } = l; return Object.assign(rest, { link: link ? { text: link.text, title: link.attrs.title } : null }); };
(async () => {
  const out = {};
  ctx.state.brief = await got('/api/brief');
  ctx.state.meta = Object.assign(await got('/api/meta'), { bulk_appeal: true });
  // Work now, as the page opens; and the link beside Expired opens the list of just the marked items
  let l = await list({});
  out.work = said(l);
  if (l.link) { l.link.onclick(ev); out.goes = plain(ctx.state.filt.worklist); }
  l = await list();
  out.longer = said(l);
  // its filing date: chosen here, and what another choice, or another state, does to the list
  const pick = async (f, value) => { const x = await list({ state: 'expired', status: 'all', deadline: 'longer', sort: 'shortfall' });
    const s = x.v.querySelector(`select[data-f="${f}"]`); s.value = value; s.onchange(); const n = ctx.state.filt.worklist; return { state: n.state, status: n.status, deadline: n.deadline }; };
  out.options = l.v.querySelector('select[data-f="deadline"]').querySelectorAll('option').map(o => [o.attrs.value, o.text, 'selected' in o.attrs]);
  out.to = { week: await pick('deadline', 'week'), any: await pick('deadline', ''), closed: await pick('deadline', 'expired'), waiting: await pick('state', 'waiting'), expired: await pick('state', 'expired') };
  const w = await list({}), s = w.v.querySelector('select[data-f="deadline"]');
  s.value = 'longer'; s.onchange(); const n = ctx.state.filt.worklist; out.to.longer = { state: n.state, status: n.status, deadline: n.deadline };
  // the chosen kind of work says what to do
  const kind = l.v.querySelector('.todo-row').dataset.kind;
  out.kind_line = said(await list({ state: 'expired', status: 'all', deadline: 'longer', sort: 'shortfall', kind })).how;
  // ticked and started in one press: every marked row goes; among all the items the ones whose windows closed for good stay
  const start = async x => { posts.length = asked.length = 0; await x.v.querySelectorAll('#bulk [data-bulk]').find(b => b.dataset.bulk === 'in_progress').onclick();
    return { asked: asked.slice(), ids: posts.length ? posts[0][1].ids.slice().sort() : [] }; };
  out.start_longer = await start(await list({ state: 'expired', status: 'all', deadline: 'longer', sort: 'shortfall' }));
  const every = await list({ state: '', status: 'all', deadline: '', sort: 'shortfall' });
  out.every = said(every);
  out.start_every = await start(every);
  out.expired = said(await list({ state: 'expired', status: 'all', deadline: '', sort: 'shortfall' }));
  // a payer whose expired items have no longer window: its Expired list, and the filter's own
  out.none = { expired: said(await list({ state: 'expired', status: 'all', deadline: '', sort: 'shortfall', payer: 'Anthem Medicare Advantage' })),
    longer: said(await list({ state: 'expired', status: 'all', deadline: 'longer', sort: 'shortfall', payer: 'Anthem Medicare Advantage' })) };
  // the visit notes' batch, on a site joined to EMA: offered over Work now's appeals, never over these
  const joined = ctx.state.meta.modmed, batch = async f => !!(await list(f)).v.querySelector('#emaBatch');
  ctx.state.meta.modmed = true;
  out.batch = { work: await batch({ kind: 'note' }), longer: await batch({ state: 'expired', status: 'all', deadline: 'longer', sort: 'shortfall', kind: 'note' }) };
  ctx.state.meta.modmed = joined;
  // the panel of one marked item: the due date beside its name, the next step's box, and the box shown when the story cannot be told
  const r = await got('/api/findings/' + fid), x = await got('/api/findings/' + fid + '/explain'), f = r.finding;
  out.due = plain(ctx.panelDue(f, x));
  const box = new El('div'); box.innerHTML = ctx.xpBoxHtml(f, x, r);
  out.box = { text: box.text, main: (box.querySelector('#xpMain') || { dataset: {} }).dataset.xp || null, buttons: box.querySelectorAll('[data-xp]').map(b => b.dataset.xp) };
  const plainBox = new El('div'); plainBox.innerHTML = ctx.whatToDoHtml(f, '<button id="btnLetter">Letter</button>');
  out.plain_box = { text: plainBox.text, letter: !!plainBox.querySelector('#btnLetter') };
  // the fax: each answer the page asks for is given as a person gives it, until it is sent
  bulk = false; posts.length = 0; out.fax = { asked: [] };
  await ctx.xpFaxPreview(f, r.packets, null);
  const msg = node('xpFaxMsg');
  await node('xpFaxGo').onclick();
  for (let i = 0; i < 4 && !opened.length; i++) {
    const again = msg.kids.find(k => k.tag === 'button'), n = posts.length;
    out.fax.asked.push([msg.textContent, again ? again.textContent : /xpNoteOk/.test(msg.innerHTML) ? 'the note' : null]);
    if (again) again.onclick();
    else if (/xpNoteOk/.test(msg.innerHTML)) { node('xpNoteOk').checked = true; node('xpNoteOk').onchange(); node('xpNoteGo').onclick(); }
    else break;
    await until(() => opened.length || (posts.length > n && !node('xpFaxGo').disabled));
  }
  out.fax.sent = opened.slice(); out.fax.posts = posts.map(p => p[1]);
  console.log(JSON.stringify(out));
  process.exit(0);
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
