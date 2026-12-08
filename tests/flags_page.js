// The flags and the default order on the pages (tests/test_flags_pages.py): Today (today.js todayTab), the Worklist
// (desk.js deskTab, and faxes.js's Appeal everything appealable from it) and the item's panel head (features.js
// panelHeadHtml), drawn by the pages' own code from the server's
// own answers (argv[3], a JSON file: 'path prefix|part|part' -> answer, the longest key that matches wins), at a desk's
// width and a phone's, with flagged items shown and hidden. It prints what a person sees and what each press sends.
// Usage: node flags_page.js <static dir> <answers.json>. Every item is invented.
const fs = require('fs'), vm = require('vm'), path = require('path');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const answers = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /function qs\([^\n]*\n/,
  /const SIGNAL_HELP = \{[\s\S]*?\n\};/].map(re => grab(html, re)).join('\n');
// A stand-in page (tests/test_ema_pages2.py's): a root element holds its HTML as text; the elements in it are its tags with
// the range each spans, matched by tag, #id, .class and [attr] / [attr="value"], with descendant selectors; setting an
// element's innerHTML rewrites its range, the elements outside it staying the same objects (their handlers stay bound).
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
  _shift(a, b, d) {
    return this._kids().filter(e => !(e.start >= a && e.start < b)).map(e => {
      if (e.start >= b) { e.start += d; e.innerStart += d; e.innerEnd += d; e.end += d; } else if (e.end > a) { e.innerEnd += d; e.end += d; }
      return e; });
  }
  set innerHTML(h) {
    h = String(h);
    if (!this.root) { this._html = h; this.kids = null; return; }
    const t = this.root; if (!this._kids().includes(this)) return;
    const a = this.innerStart, b = this.innerEnd, keep = this._shift(a, b, h.length - (b - a));
    t._html = t._html.slice(0, a) + h + t._html.slice(b);
    t.kids = keep.concat(t._scan(a, a + h.length)).sort((x, y) => x.start - y.start);
  }
  get innerHTML() { return this.root ? this.root._html.slice(this.innerStart, this.innerEnd) : this._html; }
  remove() {
    if (!this.root || !this._kids().includes(this)) return;
    const t = this.root, a = this.start, b = this.end, keep = this._shift(a, b, -(b - a));
    t._html = t._html.slice(0, a) + t._html.slice(b); t.kids = keep;
  }
  get isConnected() { return !this.root || this._kids().includes(this); }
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
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  setAttribute() {} addEventListener() {} focus() {} scrollIntoView() {}
}
const calls = [], posts = [], went = [], stored = [], replaced = [], toasts = [], fetched = [];
const answer = p => {
  const keys = Object.keys(answers).filter(k => { const [pre, ...need] = k.split('|');
    return (p === pre || p.startsWith(pre.endsWith('?') ? pre : pre + '?')) && need.every(x => p.includes(x)); }).sort((a, b) => b.length - a.length);
  if (keys[0] === undefined) { const e = new Error('no answer for ' + p); e.status = 404; throw e; }
  return JSON.parse(JSON.stringify(answers[keys[0]]));
};
function makeCtx(o) {
  o = o || {};
  const over = o.over || {};           // answers of this run's own, by path (a brief with nothing flagged)
  const store = Object.assign({}, o.local || {});
  const ctx = { console, Date, Math, JSON, Promise, Set, Map, URLSearchParams, setTimeout: () => 0, Number, String, Object, Array, RegExp,
    encodeURIComponent, decodeURIComponent, Intl,
    state: { tab: o.tab || 'today', filt: {}, page: {}, lim: {}, meta: answers['/api/meta'] || {} },
    location: { hash: '#' + (o.tab || 'today'), search: o.search || '', pathname: '/' },
    history: { replaceState: (_s, _t, url) => { replaced.push(String(url)); } },
    api: async (p, opt) => { calls.push(p); if (opt && opt.method === 'POST') { posts.push({ path: p, body: JSON.parse(opt.body || '{}') });
        if (o.postFails) { const e = new Error('This item changed since the list was drawn.'); e.status = 409; e.code = o.postFails; throw e; }
        return { ok: true, change: 'c0ffee12' }; }
      const own = Object.keys(over).find(k => p === k || p.startsWith(k + '?')); return own ? JSON.parse(JSON.stringify(over[own])) : answer(p); },
    render: async () => { went.push({ tab: ctx.state.tab, filt: ctx.state.filt.worklist ? JSON.parse(JSON.stringify(ctx.state.filt.worklist)) : null }); },
    openDetail: id => went.push({ open: id }), closeDetail: () => {},
    localStorage: { getItem: k => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); stored.push([k, String(v)]); },
                    removeItem: k => { delete store[k]; stored.push([k, null]); } },
    navigator: {}, RWShell: { say() {}, ask: async () => false, askText: async () => null }, alert() {}, confirm: () => false, showPhi: () => false,
    fetch: async (u) => { fetched.push(String(u)); return { ok: true, blob: async () => ({}) }; },
    URL: { createObjectURL: () => 'blob:x', revokeObjectURL() {} },
    // the export's download link is made, clicked and removed on a body of its own (only the fetched address is read)
    document: { querySelector: () => null, querySelectorAll: () => [], getElementById: () => null, body: { appendChild() {} },
                createElement: () => Object.assign(new El('a'), { click() {} }) },
    window: { innerWidth: o.narrow ? 390 : 1400, addEventListener() {}, scrollY: 0, scrollTo() {} } };
  ctx.panelToast = (text, opts) => toasts.push({ text, undo: !!(opts && opts.undo) });
  // the page's one window (index.html #modal, #modalBox): faxes.js draws Appeal everything appealable in it
  const modal = new El('div'), modalBox = new El('div');
  ctx.$ = sel => sel === '#modal' ? modal : sel === '#modalBox' ? modalBox : modalBox.querySelector(sel);
  vm.createContext(ctx);
  for (const src of [helpers, read('features.js'), read('today.js'), read('desk.js'), read('faxes.js')]) vm.runInContext(src, ctx);
  ctx.panelToast = (text, opts) => toasts.push({ text, undo: !!(opts && opts.undo) });       // features.js's own, drawn in a body this page has not
  return ctx;
}
const rowsOf = v => v.querySelectorAll('.tw-row').map(r => ({ id: r.dataset.id, flags: r.dataset.flags || '',
  boxes: r.querySelectorAll('.flag-box').map(b => b.text), button: (r.querySelector('button.flag-off') || { text: null }).text,
  button_title: (r.querySelector('button.flag-off') || { attrs: {} }).attrs.title || null,
  chance: (r.querySelector('.tw-chance') || { text: null }).text, chance_title: (r.querySelector('.tw-chance') || { attrs: {} }).attrs.title || null,
  due: (r.querySelector('.tw-due') || { text: null }).text, due_cls: (r.querySelector('.tw-due') || { cls: [] }).cls }));
async function today(o) {
  const ctx = makeCtx(o), v = new El('main');
  calls.length = 0; went.length = 0; stored.length = 0; replaced.length = 0; posts.length = 0; toasts.length = 0;
  await ctx.todayTab(v);
  await new Promise(r => setImmediate(r));
  const ctl = v.querySelector('#tdHideFlagged');
  const out = { rows: rowsOf(v), calls: calls.filter(p => p.startsWith('/api/findings')),
    ctl: ctl ? { text: ctl.text, pressed: ctl.attrs['aria-pressed'] || null } : null,
    flagged_head: (v.querySelector('.tw-flagged-head') || { text: null }).text,
    wins_go: (v.querySelector('#tdWinsGo') || { text: null }).text, wins_go_primary: !!(v.querySelector('#tdWinsGo') || { cls: [] }).cls.includes('primary'),
    plan_html: (v.querySelector('#tdPlan') || { innerHTML: '' }).innerHTML, steps: [], replaced: replaced.slice(),
    wins_text: (v.querySelector('#tdWins') || { text: null }).text };
  // where each of the plan's buttons goes: its list and the filter it opens with
  const go = v.querySelector('#tdWinsGo');
  if (go) { went.length = 0; await go.onclick({ preventDefault() {} }); out.wins_goes = went.map(w => w.filt).filter(Boolean)[0] || null; }
  for (const b of v.querySelectorAll('#tdPlan button[data-step]')) { went.length = 0; await b.onclick({ preventDefault() {} });
    out.steps.push(went.map(w => w.filt).filter(Boolean)[0] || null); }
  return { out, ctx, v };
}
(async () => {
  const res = {};
  // a desk's width, flagged shown (nothing in this browser, no link)
  let t = await today({});
  res.wide = t.out;
  // the press on a flagged row: one change, sent as the panel's own status, the toast with Undo, the page drawn again
  const btn = t.v.querySelector('.tw-row button.flag-off');
  if (btn) { posts.length = 0; went.length = 0; toasts.length = 0; await btn.onclick({ preventDefault() {}, stopPropagation() {} });
    res.press = { posts: JSON.parse(JSON.stringify(posts)), toasts: JSON.parse(JSON.stringify(toasts)), redrawn: went.length > 0 }; }
  // the press on an item changed elsewhere since the page was drawn: nothing saved, said, the page drawn again as it now is
  t = await today({ postFails: 'changed' });
  const btn2 = t.v.querySelector('.tw-row button.flag-off');
  if (btn2) { posts.length = 0; went.length = 0; toasts.length = 0; await btn2.onclick({ preventDefault() {}, stopPropagation() {} });
    res.press_changed = { posts: posts.length, toasts: JSON.parse(JSON.stringify(toasts)), redrawn: went.length > 0, enabled: !btn2.disabled }; }
  // the control: one press hides them, kept in this browser and in the link
  t = await today({});
  const ctl = t.v.querySelector('#tdHideFlagged');
  if (ctl) { stored.length = 0; replaced.length = 0; went.length = 0; await ctl.onclick({ preventDefault() {} });
    res.toggle = { stored: stored.slice(), replaced: replaced.slice(), redrawn: went.length > 0 }; }
  // hidden by this browser's choice, then by the link alone, then shown by the link over the browser
  res.hidden = (await today({ local: { 'rw:flagged': 'hide' } })).out;
  res.linked = (await today({ search: '?flagged=hide' })).out;
  res.link_shows = (await today({ local: { 'rw:flagged': 'hide' }, search: '?flagged=show' })).out;
  // a phone
  res.narrow = (await today({ narrow: true })).out;
  // nothing flagged, though this browser kept Hide flagged: Today says nothing of flags
  const bare = Object.assign({}, answers['/api/brief'], { flags: { n: 0, cents: 0, kinds: [], go: {} } });
  res.no_flags = (await today({ over: { '/api/brief': bare }, local: { 'rw:flagged': 'hide' } })).out;
  // every item in Work now flagged, and flagged items hidden: the list says so, never "Nothing in Work now"
  const B = answers['/api/brief'], allFlagged = Object.assign({}, B, { likely: Object.assign({}, B.likely, { n: B.flags.n, cents: B.flags.cents }) });
  res.all_hidden = (await today({ over: { '/api/brief': allFlagged, '/api/findings': { items: [], total: 0, work: { n: 0, cents: 0 } } },
                                  local: { 'rw:flagged': 'hide' } })).out;
  // the Worklist on its default view: its own calls, rows, sub-rows, the Flags filter with its counts
  for (const [name, filt] of [['worklist', {}], ['worklist_out', { flag: 'out' }], ['worklist_skin', { flag: 'skin_sub' }],
                              ['worklist_last', { deadline: 'week', sort: 'deadline', flags_last: '1' }]]) {
    const ctx = makeCtx({ tab: 'worklist' }), v = new El('main');
    ctx.state.brief = answers['/api/brief'];
    ctx.state.meta = Object.assign({}, ctx.state.meta, { bulk_appeal: true });     // a site that faxes appeals in bulk
    ctx.state.filt.worklist = filt;
    calls.length = 0; fetched.length = 0;
    await ctx.deskTab(v, 'worklist');
    const sel = v.querySelector('select[data-f="flag"]');
    const w = { list_call: calls.find(p => p.startsWith('/api/findings?')) || null, desk_call: calls.find(p => p.startsWith('/api/desk?')) || null,
      counts_calls: calls.filter(p => p.startsWith('/api/worklist/counts?')),
      rows: v.querySelectorAll('tr.row').map(tr => ({ id: tr.dataset.id, flags: tr.dataset.flags || '', boxes: tr.querySelectorAll('.flag-box').map(b => b.text),
        likely: (tr.querySelector('.lk') || { text: null }).text, likely_ph: (tr.querySelector('.lk-ph') || { text: null }).text })),
      subrows: v.querySelectorAll('tr.wk-flag').map(tr => ({ for: tr.dataset.for, boxes: tr.querySelectorAll('.flag-box').map(b => b.text),
        words: (tr.querySelector('.flag-words') || { text: '' }).text, button: (tr.querySelector('button.flag-off') || { text: null }).text })),
      options: sel ? sel.querySelectorAll('option').map(op => ({ value: op.attrs.value, text: op.text, selected: 'selected' in op.attrs })) : null,
      chips: v.querySelectorAll('.fchip').map(c => c.text), sorts: (v.querySelector('select[data-f="sort"]') || { querySelectorAll: () => [] })
        .querySelectorAll('option').map(op => ({ value: op.attrs.value, text: op.text, selected: 'selected' in op.attrs })) };
    const ex = v.querySelector('#wlCsv');
    if (ex) { await ex.onclick(); w.export_call = fetched[0] || null; }
    // Appeal everything appealable: what it counts is the list's own (its payer, services and flags)
    const fe = v.querySelector('#fxEverything');
    if (fe) { calls.length = 0; await fe.onclick(); w.appeal_call = calls.find(p => p.startsWith('/api/appeals/appealable')) || null; }
    const off = v.querySelector('tr.wk-flag button.flag-off');
    if (off) { posts.length = 0; await off.onclick({ preventDefault() {}, stopPropagation() {} }); w.press = JSON.parse(JSON.stringify(posts)); }
    res[name] = w;
  }
  // the item's panel: its red boxes at the top, with the one press
  const ctx = makeCtx({});
  ctx.state.brief = answers['/api/brief'];
  const f = (answers['/api/findings/panel'] || {}).finding;
  if (f) { const h = new El('div'); h.innerHTML = ctx.panelHeadHtml(f, {}, {});
    res.panel = { boxes: h.querySelectorAll('.dr-flags .flag-box').map(b => b.text), words: (h.querySelector('.dr-flags .flag-words') || { text: '' }).text,
                  button: (h.querySelector('.dr-flags button.flag-off') || { text: null }).text };
    // the press in the panel (features.js panelBindHead): the same status and note, the toast with Undo, the next item
    posts.length = 0; toasts.length = 0; went.length = 0;
    ctx.state.detailId = f.finding_id; ctx.state.worklist = [f.finding_id, 'next-item']; ctx.panelBindHead(f, h, null);
    const fo = h.querySelector('.dr-flags button.flag-off');
    if (fo && fo.onclick) { await fo.onclick();
      res.panel.press = { posts: JSON.parse(JSON.stringify(posts)), toasts: JSON.parse(JSON.stringify(toasts)), went: JSON.parse(JSON.stringify(went)) }; } }
  console.log(JSON.stringify(res));
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
