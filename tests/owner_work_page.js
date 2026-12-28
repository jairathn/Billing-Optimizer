// The owner's work on the pages (tests/test_owner_work.py): the Worklist (desk.js deskTab) and Today (today.js todayTab) drawn
// from the server's own answers (argv[3], a JSON file: path prefix -> answer). It prints what a person sees: the rows in
// order with whether each is the owner's, the group lines, the segments, the count line, Today's owner line and where its
// click goes. Usage: node owner_work_page.js <static dir> <answers.json>. Every item is invented.
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const answers = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /function qs\([^\n]*\n/,
  /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n') + '\n' + grab(read('faxes.js'), /const FAX_KINDS = [^\n]*\n/);
// A stand-in page (as tests/test_ema_pages2.py's): a root element holds its HTML as text, its elements are its tags with the
// range each spans, matched by tag, #id, .class and [attr] / [attr="value"], with descendant selectors.
const VOID = new Set(['input', 'br', 'img', 'hr', 'meta', 'link', 'col', 'source', 'wbr', 'area', 'base', 'embed', 'param', 'track']);
function closeOf(h, tag, from) {
  const re = new RegExp('<(/?)' + tag + '(?=[\\s>/])[^>]*>', 'gi'); re.lastIndex = from; let depth = 1, m;
  while ((m = re.exec(h))) { if (m[1]) { if (--depth === 0) return { index: m.index, len: m[0].length }; } else if (!/\/>$/.test(m[0])) depth++; }
  return null;
}
class El {
  constructor(tag, attrs, root) {
    this.tag = tag; this.attrs = attrs || {}; this.root = root || null; this.dataset = {};
    for (const [k, v] of Object.entries(this.attrs)) if (k.startsWith('data-')) this.dataset[k.slice(5).replace(/-([a-z])/g, (m, c) => c.toUpperCase())] = v;
    this.id = this.attrs.id || ''; this.cls = (this.attrs.class || '').split(/\s+/).filter(Boolean); this.hidden = 'hidden' in this.attrs;
    this.disabled = 'disabled' in this.attrs; this.value = this.attrs.value === undefined ? '' : this.attrs.value; this.textContent = '';
    this._html = ''; this.kids = root ? null : []; this.start = this.innerStart = this.innerEnd = this.end = 0;
    this.classList = { contains: c => this.cls.includes(c), add() {}, remove() {}, toggle() {} };
    this.style = {};
  }
  get top() { return this.root || this; }
  _kids() { const t = this.top; if (t.kids === null) t.kids = t._scan(0, t._html.length); return t.kids; }
  _scan(from, to) {
    const h = this.top._html, re = /<([a-zA-Z][\w-]*)((?:\s+[\w-]+(?:="[^"]*")?)*)\s*\/?>/g, out = []; re.lastIndex = from; let m;
    while ((m = re.exec(h)) && m.index < to) {
      const attrs = {}; for (const a of m[2].matchAll(/([\w-]+)(?:="([^"]*)")?/g)) attrs[a[1]] = a[2] === undefined ? '' : a[2];
      const e = new El(m[1].toLowerCase(), attrs, this.top); e.start = m.index; e.innerStart = m.index + m[0].length;
      const c = VOID.has(e.tag) || m[0].endsWith('/>') ? null : closeOf(h, e.tag, e.innerStart);
      e.innerEnd = c ? c.index : e.innerStart; e.end = c ? c.index + c.len : e.innerStart; out.push(e);
    }
    return out;
  }
  set innerHTML(h) { if (!this.root) { this._html = String(h); this.kids = null; } }
  get innerHTML() { return this.root ? this.root._html.slice(this.innerStart, this.innerEnd) : this._html; }
  get text() { return this.innerHTML.replace(/<[^>]+>/g, '').replace(/\s+/g, ' ').trim(); }
  _ancestors() { return this._kids().filter(e => e !== this && e.start < this.start && e.end >= this.end && e.innerEnd >= this.end).sort((x, y) => y.start - x.start); }
  matches(sel) {
    const bare = sel.replace(/\[[^\]]*\]/g, ''), tag = (bare.match(/^[a-zA-Z][\w-]*/) || [''])[0].toLowerCase(), id = (bare.match(/#([\w-]+)/) || [])[1];
    const cls = [...bare.matchAll(/\.([\w-]+)/g)].map(x => x[1]), at = [...sel.matchAll(/\[([\w-]+)(?:="([^"]*)")?\]/g)];
    return (!tag || tag === this.tag) && (!id || id === this.id) && cls.every(c => this.cls.includes(c))
      && at.every(([, k, v]) => k in this.attrs && (v === undefined || this.attrs[k] === v));
  }
  _chain(chain) {
    if (!this.matches(chain[chain.length - 1])) return false;
    let i = chain.length - 2;
    for (const a of this._ancestors()) { if (i < 0) break; if (a.matches(chain[i])) i--; }
    return i < 0;
  }
  querySelectorAll(sel) {
    const lo = this.root ? this.innerStart : 0, hi = this.root ? this.innerEnd : this._html.length;
    const chains = sel.split(',').map(x => x.trim().split(/\s*>\s*|\s+/).filter(Boolean));
    return this._kids().filter(e => e !== this && e.start >= lo && e.end <= hi && chains.some(c => e._chain(c)));
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  closest(sel) { if (this.matches(sel)) return this; return this._ancestors().find(a => a.matches(sel)) || null; }
  addEventListener() {} focus() {} scrollIntoView() {}
}
const calls = [];
const answer = p => {
  const key = Object.keys(answers).filter(k => p === k || p.startsWith(k + '?') || p.startsWith(k)).sort((a, b) => b.length - a.length)[0];
  if (key === undefined) { const e = new Error('no answer for ' + p); e.status = 404; throw e; }
  return JSON.parse(JSON.stringify(answers[key]));
};
const ctx = { console, Date, Math, JSON, Promise, Set, Map, URLSearchParams, setTimeout: () => 0, Number, String, Object, Array, RegExp,
  encodeURIComponent, decodeURIComponent, state: { tab: 'worklist', filt: {}, page: {}, lim: {}, meta: answers['/api/meta'] || {} },
  location: { hash: '' }, api: async p => { calls.push(p); return answer(p); }, render: async () => {}, openDetail: () => {},
  closeDetail: () => {}, localStorage: { getItem: () => '1', setItem() {}, removeItem() {} }, navigator: {},
  RWShell: { say() {}, ask: async () => false, askText: async () => null }, alert() {}, confirm: () => false, showPhi: () => false,
  document: { querySelector: () => null, querySelectorAll: () => [] }, window: {} };
vm.createContext(ctx);
for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js'), read('results.js')]) vm.runInContext(src, ctx);
(async () => {
  const out = {};
  ctx.state.brief = answers['/api/brief'];
  const v = new El('main');
  await ctx.deskTab(v, 'worklist');
  out.list_call = calls.find(p => p.startsWith('/api/findings?')) || null;
  out.desk_call = calls.find(p => p.startsWith('/api/desk?')) || null;
  out.rows = v.querySelectorAll('tr.row').map(tr => ({ id: tr.dataset.id, owner: tr.dataset.owner === '1', signal: tr.dataset.signal }));
  out.groups = v.querySelectorAll('tr.wk-owner').map(tr => tr.text);
  out.owner_rows_after_group = (() => { const h = v.innerHTML, g = h.indexOf('wk-owner'), first = h.indexOf('data-owner="1"');
    return g >= 0 && first > g && !h.slice(g).includes('data-signal') ? false : g >= 0 && first > g; })();
  out.owner_seg = (v.querySelector('[data-owner-seg]') || { text: null }).text;
  out.segs = v.querySelectorAll('.wk-segs .seg').map(e => e.text);
  out.count_line = (v.querySelector('.lh-count') || { text: null }).text;
  out.owner_badges = v.querySelectorAll('.k-owner').length;
  // Today: the owner's line, once, and where its link goes
  const tv = new El('main');
  calls.length = 0;
  await ctx.todayTab(tv);
  out.today_owner = tv.querySelectorAll('[data-owner-go]').map(e => e.closest('div') ? e.closest('div').text : e.text);
  out.today_text = tv.text;
  const og = tv.querySelector('[data-owner-go]');
  if (og) { await og.onclick({ preventDefault() {} }); out.today_owner_goes = JSON.parse(JSON.stringify(ctx.state.filt.worklist || null)); }
  // of them, what reaches its last day within 7 days, and the list that link opens
  const week = tv.querySelector('[data-owner-week]');
  out.today_week = week ? week.text : null;
  if (week) { await week.onclick({ preventDefault() {} }); out.today_week_goes = JSON.parse(JSON.stringify(ctx.state.filt.worklist || null)); }
  // Results: the owner's line under the scoreboard's four figures, and the tiles of the items by state
  const rs = new El('main');
  rs.innerHTML = ctx.rsOwnerHtml((answers['/api/results/scoreboard'] || {}).owner_work) + ctx.rsStatesHtml(answers['/api/results'] || {});
  out.results_owner = (rs.querySelector('#rs-owner') || { text: null }).text;
  out.results_tiles = rs.querySelectorAll('.rs-tile').map(e => ({ key: e.attrs['data-key'] || null, text: e.text }));
  console.log(JSON.stringify(out));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
