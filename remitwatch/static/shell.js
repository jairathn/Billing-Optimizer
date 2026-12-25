// RemitWatch's app shell, the same on every page (the app, Upload and Setup): the sidebar with the places; the header
// with the search, the health pill, the alerts bell and Help; the phone's tab bar and its More sheet; the theme (System,
// Light or Dark) and the sidebar's width, kept on this computer; each page's title, with the count of what closes within
// 7 days; and Search and go to (Ctrl K, or Cmd K on a Mac).
// One global name, RWShell: the pages share one scope, and Upload and Setup have their own helpers ($, api, esc).
// Browser storage holds only the theme, the sidebar's width and the person's own name (per-viewer conveniences), never a
// patient detail, and every read and write is wrapped so the page works without it. A page title carries counts, never
// patient data.
(function(){
  'use strict';
  const ICON = (n, cls) => `<svg class="i${cls ? ' ' + cls : ''}" aria-hidden="true"><use href="/static/icons.svg#i-${n}"/></svg>`;
  const escH = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
  const store = {
    get(k){ try { return localStorage.getItem(k); } catch(e){ return null; } },
    set(k, v){ try { if(v == null) localStorage.removeItem(k); else localStorage.setItem(k, v); } catch(e){} },
  };
  // The places. `tab` is the app's route (#today ...), `href` a page of its own. Work's views keep their routes; the red
  // number on a view is what closes there within 7 days (desk.js updateBadges fills [data-bdg]).
  const GROUPS = [
    {items: [
      {tab: 'today', label: 'Today', icon: 'today'},
      {tab: 'worklist', label: 'Work', icon: 'work', count: 'work', sub: [
        {tab: 'denials', label: 'Denials', bdg: true}, {tab: 'bundling', label: 'Bundling', bdg: true},
        {tab: 'downcoding', label: 'Downcoding', bdg: true}, {tab: 'contracts', label: 'Contracts', bdg: true},
        {tab: 'fees', label: 'Fees and takebacks'}]},
      {tab: 'faxes', label: 'Faxes', icon: 'fax'},
      {tab: 'results', label: 'Results', icon: 'results'}]},
    {label: 'Insights', items: [
      {tab: 'wins', label: 'Bigger wins', icon: 'wins'},
      {tab: 'progress', label: 'Progress', icon: 'health'},
      {tab: 'insurers', label: 'Insurers', icon: 'payers'},
      {tab: 'more', label: 'Analysis', icon: 'grid'}]},
    {label: 'Settings', items: [
      {tab: 'data', label: 'Data', icon: 'database', dot: true},
      {href: '/upload', id: 'uploadLink', label: 'Upload from EMA', icon: 'upload', hidden: true},
      {href: '/setup', id: 'setupLink', label: 'Setup', icon: 'setup'}]},
    {label: 'Owner', lock: true, items: [
      {tab: 'policy', label: 'Write-off policy', icon: 'policy'},
      {tab: 'providers', label: 'Providers', icon: 'provider'},
      {tab: 'calculator', label: 'Calculator', icon: 'calc'}]},
  ];
  // pages reached from another place: the place that holds them is the one marked
  const PARENT = {overview: 'more', alerts: 'more', explorer: 'more', payers: 'more'};
  const NAMES = {today: 'Today', worklist: 'Work', denials: 'Denials', bundling: 'Bundling and modifiers', downcoding: 'Downcoding',
    contracts: 'Contracts and underpayment', fees: 'Fees and takebacks', faxes: 'Faxes', results: 'Results', wins: 'Bigger wins',
    progress: 'Progress', more: 'Analysis', data: 'Data', policy: 'Write-off policy', providers: 'Providers', calculator: 'Calculator', insurers: 'Insurers', rates: 'Average paid by payer and code',
    overview: 'Overview', alerts: 'Alerts', explorer: 'Who and what', payers: 'Findings by payer and clinician', upload: 'Upload from EMA', setup: 'Setup'};
  const WORK_VIEWS = new Set(['denials', 'bundling', 'downcoding', 'contracts', 'fees']);
  const TABBAR = [{tab: 'today', label: 'Today', icon: 'today'}, {tab: 'worklist', label: 'Work', icon: 'work', count: 'work'},
    {tab: 'results', label: 'Results', icon: 'results'}, {act: 'find', label: 'Find', icon: 'search'}, {act: 'more', label: 'More', icon: 'menu'}];
  const MAC = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || '');

  let opts = {page: 'app', link: '#', live: true}, current = 'today', last = {};

  // ---------------------------------------------------------------- the sidebar, the tab bar and the More sheet
  function navItem(it, sub){
    const href = it.href || (opts.link + it.tab);
    const attrs = it.tab ? ` data-tab="${it.tab}"` : '';
    const id = it.id ? ` id="${it.id}"` : '';
    const badge = it.bdg ? `<span class="bdg" data-bdg="${it.tab}" hidden></span>` : (it.count ? `<span class="nav-count urgent" data-count="${it.count}" hidden></span>` : '');
    const dot = it.dot ? `<span class="nav-dot" data-dot="${it.tab}" hidden></span>` : '';
    return `<a class="nav-item${sub ? ' sub' : ''}" href="${href}"${id}${attrs}${it.hidden ? ' hidden' : ''} title="${escH(it.label)}">${sub ? '' : ICON(it.icon)}<span>${escH(it.label)}</span>${badge}${dot}</a>`;
  }
  function sidebarHtml(){
    const groups = GROUPS.map(g => {
      const head = g.label ? `<div class="nav-label">${g.lock ? ICON('lock') : ''}<span>${escH(g.label)}</span>${g.lock ? '<button id="lockBtn" class="ghost small" title="Forget the owner\'s password on this page: Insurers, the Providers and Calculator tabs and lines billed by provider close again">Lock</button>' : ''}</div>` : '';
      return head + g.items.map(it => navItem(it) + (it.sub ? `<div class="nav-sub">${it.sub.map(s => navItem(s, true)).join('')}</div>` : '')).join('');
    }).join('');
    const theme = themeChoice();
    const seg = [['system', 'monitor', 'Follow this computer'], ['light', 'sun', 'Light'], ['dark', 'moon', 'Dark']]
      .map(([k, ic, l]) => `<button type="button" data-theme-set="${k}" aria-pressed="${theme === k}" title="${l}" aria-label="Theme: ${l}">${ICON(ic)}</button>`).join('');
    return `<a class="brand" href="${opts.link}today" data-tab="today" aria-label="RemitWatch, Today">${markSvg()}<span>RemitWatch</span></a>
      <button type="button" class="icon-btn nav-close" id="navClose" aria-label="Close the menu">${ICON('x', 'i-lg')}</button>
      ${groups}
      <div class="nav-foot">
        <div class="person-slot" id="personSlot">${personHtml()}</div>
        <div class="theme-seg" role="group" aria-label="Theme">${seg}</div>
        <button type="button" class="icon-btn" id="railBtn" title="Narrow the sidebar ([)" aria-label="Narrow or widen the sidebar">${ICON('sidebar')}</button>
      </div>`;
  }
  function tabbarHtml(){
    return TABBAR.map(t => t.tab
      ? `<a href="${opts.link}${t.tab}" data-tab="${t.tab}">${ICON(t.icon)}<span>${t.label}</span>${t.count ? `<span class="bdg" data-count="${t.count}" hidden></span>` : ''}</a>`
      : `<a href="#" data-act="${t.act}" role="button">${ICON(t.icon)}<span>${t.label}</span></a>`).join('');
  }
  // the mark: a remittance slip with a check (static/brand/icon.svg draws the same at favicon size)
  function markSvg(){
    return `<span class="brand-mark" aria-hidden="true"><svg viewBox="0 0 24 24" width="18" height="18"><path d="M6.5 3.5h11a1 1 0 0 1 1 1v15.2l-2.4-1.5-2.3 1.5-1.8-1.5-1.8 1.5-2.3-1.5-2.4 1.5V4.5a1 1 0 0 1 1-1z" fill="currentColor"/><path class="cut" d="m8.6 11.6 2.3 2.3 4.6-4.9" fill="none" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg></span>`;
  }

  // ---------------------------------------------------------------- the theme: System, Light or Dark, kept on this computer
  function themeChoice(){ const t = store.get('rw:theme'); return t === 'light' || t === 'dark' ? t : 'system'; }
  function themeIsDark(){ const t = themeChoice(); return t === 'dark' || (t === 'system' && typeof matchMedia === 'function' && matchMedia('(prefers-color-scheme: dark)').matches); }
  function setTheme(k){
    if(k === 'light' || k === 'dark'){ document.documentElement.setAttribute('data-theme', k); store.set('rw:theme', k); }
    else { document.documentElement.removeAttribute('data-theme'); store.set('rw:theme', null); }
    document.querySelectorAll('[data-theme-set]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.themeSet === themeChoice())));
    themeChanged();
  }
  function themeChanged(){ if(typeof opts.onTheme === 'function') try { opts.onTheme(themeIsDark()); } catch(e){} }

  // ---------------------------------------------------------------- who is working here: the person's own name, on this computer
  // Everyone signs in with one password, so each person picks their own name once per computer. It is kept here (the only
  // thing kept about them) and sent with every change (api.PERSON_HEADER, URI-encoded): the item's history keeps it, the
  // panel and Work say "Sent by <name>". The rules are actions.person_name's: letters (accents too), spaces and . ' -,
  // starting with a letter, 2 to 40 characters, never a word the app writes as an actor itself.
  const APP_WORDS = ['system', 'hide rule', 'packets', 'fax', 'remitwatch', 'retry', 'cli', 'anonymous', 'owner', 'a person', 'someone',
    'the run', 'nobody'];
  function personName(v){
    let s = String(v == null ? '' : v).normalize('NFC').split(/\s+/).filter(Boolean).join(' ');
    if(!s || s.length > 40 || !/^\p{L}/u.test(s) || !/^[\p{L}\p{M} .'’-]+$/u.test(s)) return '';
    if((s.match(/\p{L}/gu) || []).length < 2 || APP_WORDS.includes(s.toLowerCase())) return '';
    // typed all in lower case ("grace", "mark o'brien"): a name's capitals, as the server keeps it (actions.person_name),
    // so the card, the history and the scrubber read one spelling (review p-2)
    if(s === s.toLowerCase() && s !== s.toUpperCase()) s = s.replace(/(^|[ .'’-])(\p{L})/gu, (m, a, b) => a + b.toUpperCase());
    return s;
  }
  function person(){ return personName(store.get('rw:person')); }
  function initials(n){ const w = String(n || '').split(/[\s-]+/).filter(Boolean); return ((w[0] || '')[0] || '') + (w.length > 1 ? (w[w.length - 1][0] || '') : ''); }
  // the headers a change carries: the person's name when one is set on this computer (Upload and Setup's own calls too)
  function headers(h){ const out = Object.assign({}, h || {}); const n = person(); if(n) out['X-RemitWatch-Person'] = encodeURIComponent(n); return out; }
  // Every change a page sends carries the name: one wrapper around fetch for every page's own helper (the app's api(),
  // Results, Upload, Setup), so a call added later carries it too. Only this site's own changes (never a GET, never
  // another host), and never over a header the call set itself.
  if(typeof window.fetch === 'function' && !window.fetch.rwPerson){
    const plain = window.fetch.bind(window);
    const withName = function(input, init){
      try {
        const n = person();
        const method = String((init && init.method) || (input && typeof input === 'object' && input.method) || 'GET').toUpperCase();
        if(n && method !== 'GET' && method !== 'HEAD'){
          const url = new URL(typeof input === 'string' ? input : (input && input.url) || String(input), location.href);
          if(url.origin === location.origin){
            const h = new Headers((init && init.headers) || (input && typeof input === 'object' && input.headers) || undefined);
            if(!h.has('X-RemitWatch-Person')) h.set('X-RemitWatch-Person', encodeURIComponent(n));
            init = Object.assign({}, init || {}, {headers: h});
          }
        }
      } catch(e){}
      return plain(input, init);
    };
    withName.rwPerson = true;
    window.fetch = withName;
  }
  function setPerson(n){
    const v = personName(n);
    store.set('rw:person', v || null);
    drawPerson();
    try { document.dispatchEvent(new CustomEvent('rw:person', {detail: {name: v}})); } catch(e){}
    return v;
  }
  function personHtml(){
    const n = person();
    if(n) return `<button type="button" class="person-me" id="personBtn" aria-haspopup="dialog" aria-expanded="false" title="You are working as ${escH(n)}. Change the name">
        <span class="avatar" aria-hidden="true">${escH(initials(n).toUpperCase())}</span><span class="person-name">${escH(n)}</span></button>`;
    return `<button type="button" class="person-me ask" id="personBtn" aria-haspopup="dialog" aria-expanded="false" title="Who is working here?">
        <span class="avatar" aria-hidden="true">${ICON('people')}</span><span class="person-name">Who is working here?</span></button>`;
  }
  function drawPerson(){ const b = document.getElementById('personSlot'); if(!b) return; b.innerHTML = personHtml();
    const btn = document.getElementById('personBtn'); if(btn) btn.addEventListener('click', e => { e.stopPropagation(); personCard(); }); }
  let peopleKnown = null;
  async function knownNames(){
    if(peopleKnown) return peopleKnown;
    try { const r = await fetch('/api/people?days=1', {credentials: 'same-origin', cache: 'no-store'}); peopleKnown = r.ok ? ((await r.json()).names || []) : []; }
    catch(e){ peopleKnown = []; }
    return peopleKnown;
  }
  function closePersonCard(){ const c = document.getElementById('personCard'); if(c) c.hidden = true;
    const b = document.getElementById('personBtn'); if(b) b.setAttribute('aria-expanded', 'false'); }
  async function personCard(){
    let card = document.getElementById('personCard');
    if(!card){
      card = document.createElement('div'); card.id = 'personCard'; card.className = 'person-card'; card.hidden = true;
      card.setAttribute('role', 'dialog'); card.setAttribute('aria-label', 'Who is working here?');
      document.body.appendChild(card);
      document.addEventListener('mousedown', e => { if(!card.hidden && !card.contains(e.target) && !(e.target.closest && e.target.closest('#personBtn'))) closePersonCard(); });
      card.addEventListener('keydown', e => { if(e.key === 'Escape'){ e.stopPropagation(); closePersonCard(); const b = document.getElementById('personBtn'); if(b) b.focus(); } });
    }
    if(!card.hidden){ closePersonCard(); return; }
    const n = person();
    card.innerHTML = `<div class="person-card-head"><b>Who is working here?</b>
        <button type="button" class="icon-btn" data-person="close" aria-label="Close">${ICON('x')}</button></div>
      <p>Your name goes beside each change you make, so the team sees who has an item. It stays on this computer. This is not a sign-in: anyone using this computer can change it.</p>
      <div class="person-names" id="personNames"></div>
      <form class="person-form" id="personForm" autocomplete="off">
        <label for="personIn">Your name</label>
        <div class="person-row"><input id="personIn" maxlength="40" value="${escH(n)}" placeholder="First name is enough" spellcheck="false">
          <button type="submit">Save</button></div>
        <div class="person-err" id="personErr" role="alert"></div>
      </form>${n ? `<button type="button" class="ghost small" data-person="clear">Someone else is working here</button>` : ''}`;
    card.hidden = false;
    const b = document.getElementById('personBtn'); if(b) b.setAttribute('aria-expanded', 'true');
    const input = card.querySelector('#personIn'); input.focus(); input.select();
    card.querySelector('[data-person="close"]').addEventListener('click', closePersonCard);
    const clear = card.querySelector('[data-person="clear"]');
    if(clear) clear.addEventListener('click', () => { setPerson(''); closePersonCard(); });
    card.querySelector('#personForm').addEventListener('submit', e => { e.preventDefault();
      const v = personName(input.value);
      if(!v){ card.querySelector('#personErr').textContent = 'Use letters, 2 to 40 of them. Spaces, dashes and apostrophes are fine.'; input.focus(); return; }
      setPerson(v); closePersonCard(); });
    // the names people here already use, so one person keeps one spelling
    const names = (await knownNames()).filter(x => personName(x) && x !== n).slice(0, 8);
    const box = card.querySelector('#personNames');
    if(box && names.length){
      box.innerHTML = `<span>Pick yours</span>` + names.map(x => `<button type="button" class="chip-btn" data-name="${escH(x)}">${escH(x)}</button>`).join('');
      box.querySelectorAll('[data-name]').forEach(x => x.addEventListener('click', () => { setPerson(x.dataset.name); closePersonCard(); }));
    }
  }

  // ---------------------------------------------------------------- the sidebar's width: the person's choice, never automatic
  function setRail(on){ if(on) document.documentElement.setAttribute('data-sidebar', 'rail'); else document.documentElement.removeAttribute('data-sidebar');
    store.set('rw:sidebar', on ? 'rail' : null); }
  function toggleRail(){ setRail(document.documentElement.getAttribute('data-sidebar') !== 'rail'); }

  // ---------------------------------------------------------------- the phone's More sheet (the sidebar, over the page)
  function openSheet(on){ document.body.classList.toggle('nav-open', !!on); const n = document.getElementById('nav'); if(n) n.setAttribute('aria-modal', on ? 'true' : 'false');
    if(on){ const c = document.getElementById('navClose'); if(c) c.focus(); } }

  // ---------------------------------------------------------------- Help
  function menu(btn, box, open){ if(!btn || !box) return; const on = open == null ? box.hidden : open; box.hidden = !on; btn.setAttribute('aria-expanded', String(on));
    if(on){ const f = box.querySelector('button, a'); if(f) f.focus(); } }

  // ---------------------------------------------------------------- the bell: the five newest alerts and "See all"
  // (CRITIQUE_premium change 17). A short list under the bell instead of leaving the page; each alert in plain words
  // (its kind as the Alerts page names it, never a code), its payer and the day it was last seen. An alert that has lines
  // to see opens them (features.js seeAlert); the others, and "See all", open the Alerts page.
  const ALERT_SEEN = a => String((a && (a.last_seen || a.first_seen)) || '');
  function bellMenu(open){
    const bell = document.getElementById('bellBtn'); if(!bell) return;
    let m = document.getElementById('bellMenu');
    if(!m){ m = document.createElement('div'); m.id = 'bellMenu'; m.className = 'menu bell-menu'; m.hidden = true;
      m.setAttribute('role', 'dialog'); m.setAttribute('aria-label', 'New alerts'); document.body.appendChild(m);
      m.addEventListener('keydown', e => { if(e.key === 'Escape'){ e.stopPropagation(); bellMenu(false); bell.focus(); } });
      document.addEventListener('click', e => { if(!m.hidden && !m.contains(e.target) && !bell.contains(e.target)) bellMenu(false); }); }
    const on = open == null ? m.hidden : open;
    m.hidden = !on; bell.setAttribute('aria-expanded', String(on)); bell.setAttribute('aria-haspopup', 'dialog');
    if(!on) return;
    const all = last.alerts || [], five = all.slice().sort((a, b) => ALERT_SEEN(b).localeCompare(ALERT_SEEN(a))).slice(0, 5);
    const words = a => (typeof ALERT_KIND !== 'undefined' && ALERT_KIND[a.kind]) || '';
    const day = a => { const t = new Date(ALERT_SEEN(a)); return isNaN(t) ? '' : t.toLocaleDateString('en-US', {month: 'short', day: 'numeric'}); };
    const href = opts.page === 'app' ? '#alerts' : '/#alerts';
    m.innerHTML = `<div class="bell-head"><b>Alerts</b><span>${all.length ? all.length + ' new' : 'nothing new'}</span></div>`
      + (five.length ? five.map((a, i) => `<a class="bell-item" href="${href}" data-i="${i}"><span class="dot${a.severity === 'high' ? ' sev-high' : (a.severity === 'medium' ? ' sev-medium' : '')}"></span>
          <span class="bell-t"><span>${escH(a.title || 'An alert')}</span><span class="bell-s">${escH([words(a), a.payer_group, day(a)].filter(Boolean).join(' · '))}</span></span></a>`).join('')
        : '<p class="bell-none">No new alerts. Each analysis looks again.</p>')
      + `<a class="bell-all" href="${href}">See all alerts</a>`;
    const r = bell.getBoundingClientRect();
    m.style.top = Math.round(r.bottom + 6) + 'px'; m.style.right = Math.max(8, Math.round(innerWidth - r.right)) + 'px';
    const go = () => { bellMenu(false); if(opts.page === 'app' && typeof opts.go === 'function'){ opts.go('alerts'); return true; } return false; };
    m.querySelectorAll('.bell-item').forEach(it => it.addEventListener('click', e => { const a = five[+it.dataset.i];
      const can = a && (a.kind === 'DEADLINE' || (a.family && !['feed', 'rate', 'reason_code', 'swing'].includes(a.family)));
      if(opts.page === 'app' && can && typeof seeAlert === 'function'){ e.preventDefault(); bellMenu(false); seeAlert(a); return; }
      if(go()) e.preventDefault(); }));
    const sa = m.querySelector('.bell-all'); sa.addEventListener('click', e => { if(go()) e.preventDefault(); });
    const f = m.querySelector('.bell-item, .bell-all'); if(f) f.focus();
  }

  // ---------------------------------------------------------------- the health pill: what the app cannot check, in dollars
  const money = c => (c == null ? '' : (c < 0 ? '-' : '') + '$' + Math.round(Math.abs(c) / 100).toLocaleString('en-US'));
  function longDay(d){ const x = new Date(String(d || '').slice(0, 10) + 'T00:00:00Z'); return isNaN(x) ? String(d || '') : x.toLocaleDateString('en-US', {month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC'}); }
  function when(iso, tz){ const t = new Date(iso); if(!iso || isNaN(t)) return '';
    const fmt = z => t.toLocaleString('en-US', {month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: z});
    if(tz){ try { return fmt(tz); } catch(e){} } return fmt('UTC') + ' UTC'; }
  const FEED_SHORT = {'835': 'Remittances', ar: "EMA's A/R", production: "EMA's Production report"};
  // Everything the pill says, from the answers the page has (any may be missing): {cls, text, title, anchor}. Safe mode
  // first, then what the app cannot see in dollars, then a feed that reaches less far than the newest payment, payments
  // with no remittance, remittances that never came, overdue EMA exports. On the Vercel site it always says when the site last analysed and that it
  // analyses only on a press (the owner's decision 1).
  function pill(x){
    x = x || {}; const meta = x.meta || {}, st = x.sync || {}, b = x.brief || {}, bl = x.blind && x.blind.blind ? x.blind : null;
    const parts = [], titles = []; let cls = 'ok', anchor = null;
    const worse = c => { const rank = {ok: 0, busy: 1, press: 1, stale: 2, safe: 3}; if(rank[c] > rank[cls]) cls = c; };
    const banner = meta.banner || null, safe = banner && (banner.safe_mode || banner.level === 'safe_mode');
    if(safe){ parts.push('Safe mode'); worse('safe'); titles.push(typeof safe === 'string' ? safe : 'Safe mode: the worklist is the one from before the last run'); }
    if(bl){
      const stale = (bl.feeds || []).filter(f => f.stale);
      const what = stale.length === 1 ? `${FEED_SHORT[stale[0].feed] || 'A feed'} ${stale[0].days != null ? stale[0].days + ' days old' : 'behind'}` : stale.length ? `${stale.length} feeds behind` : 'A feed is behind';
      parts.push(`${what} · ${money(bl.cents)} unchecked`); worse('stale');
      titles.push(...(bl.lines || []).slice(0, 2));
      anchor = stale.some(f => f.feed === '835') ? 'dtMissing' : 'dtReports';
    }
    const reach = st.feed_date && st.newest_payment_date && st.feed_date < st.newest_payment_date;
    if(!bl && (reach || (st.days_behind != null && st.days_behind > 10))){
      parts.push(reach ? `Remittances reach ${longDay(st.feed_date)} for most payers` : `No remittance since ${longDay(st.newest_payment_date)}`);
      worse('stale'); anchor = anchor || 'dtMissing';
    }
    const rm = (b.health || []).find(h => h && h.key === 'remits_missing' && h.ok === false && h.cents);
    if(rm && !bl){ parts.push(`${money(rm.cents)} paid with no remittance`); worse('stale'); titles.push(rm.title || ''); anchor = anchor || 'dtMissing'; }
    // a payer goes on paying and part of its remittances never came (remitwatch.missing_remits): no feed looks old then
    const nc = (b.health || []).find(h => h && h.key === 'missing_remits' && h.ok === false);
    if(nc){ parts.push('Some remittances never came' + (nc.cents ? ` · ${money(nc.cents)} billed with no answer` : '')); worse('stale'); titles.push(nc.title || ''); anchor = anchor || 'checks'; }
    const late = ((x.exports || {}).exports || []).filter(e => e && e.overdue);
    if(late.length && cls === 'ok'){ parts.push(`${late.length} EMA ${late.length === 1 ? 'export' : 'exports'} overdue`); worse('stale'); titles.push(late.map(e => e.title).join(', ')); anchor = anchor || 'dtReports'; }
    if(st.press_only){
      // the Vercel site analyses only when someone presses Run the analysis now (Data tab): every page says when it last did
      const an = st.analysed || {}, un = st.unchecked;
      const rd = un && un.read && un.read.claims ? `${un.read.claims} remittance claim${un.read.claims === 1 ? '' : 's'} read since (${money(un.read.cents)} not paid)` : '';
      const notChecked = un && un.read_since !== false && (un.n || rd) ? [un.n ? `${un.n} open item${un.n === 1 ? '' : 's'} (${money(un.cents)})` : '', rd].filter(Boolean).join(' and ') : '';
      const press = `Analysis: ${st.running ? 'analysing now · ' : ''}${an.at ? 'last analysed ' + when(an.at, b.tz) : 'not analysed yet'} · only when someone presses Run the analysis now`
        + (st.last_failed && !st.running ? ' · the last run stopped before it finished' : '') + (notChecked ? ` · the last run could not check ${notChecked}` : '');
      parts.unshift(press); worse(st.last_failed && !st.running || notChecked ? 'stale' : 'press');
    } else if(x.freshening && cls === 'ok'){ parts.push('Looking for new payments'); cls = 'busy'; }
    if(!parts.length){ parts.push(x.metaFailed ? 'No data yet' : 'Data current'); if(x.metaFailed) cls = 'stale'; }
    if(st.newest_payment_date) titles.push(`Newest payment ${longDay(st.newest_payment_date)}${st.days_behind != null ? ` (${st.days_behind} ${st.days_behind === 1 ? 'day' : 'days'} ago)` : ''}.`);
    const run = (meta.runs || [])[0];
    if(run && run.finished_at) titles.push(`Last analysis ${when(run.finished_at, b.tz)}.`);
    return {cls, text: parts.join(' · '), title: titles.filter(Boolean).join(' '), anchor, press: !!st.press_only};
  }

  // ---------------------------------------------------------------- the page's title: the place, with what closes in 7 days
  function title(tab, x){
    const b = (x || {}).brief || {}, n = ((b.work || {}).total || {}).due7_n || 0;
    const name = NAMES[tab] || 'RemitWatch';
    const where = WORK_VIEWS.has(tab) ? `Work · ${name}` : name;
    return `${n ? `(${n}) ` : ''}${where === 'RemitWatch' ? '' : where + ' · '}RemitWatch`;
  }

  // ---------------------------------------------------------------- what the shell shows from the page's answers
  function update(x){
    last = Object.assign({}, last, x || {});
    const p = pill(last), h = document.getElementById('health'), t = document.getElementById('feedChip');
    if(h && t){ h.className = `health ${p.cls}${p.press ? ' press' : ''}`; t.textContent = p.text; h.title = p.title || '';
      h.dataset.anchor = p.anchor || ''; h.setAttribute('aria-label', `Data: ${p.text}`); }
    const alerts = last.alerts || [], hi = alerts.some(a => a && a.severity === 'high');
    const bell = document.getElementById('bellBtn');
    if(bell){ const d = bell.querySelector('.dot-count'); if(d){ d.hidden = !alerts.length; d.textContent = alerts.length > 99 ? '99+' : String(alerts.length); d.classList.toggle('quiet', !hi); }
      bell.setAttribute('aria-label', alerts.length ? `Alerts, ${alerts.length} new` : 'Alerts'); }
    const b = last.brief || {}, due7 = ((b.work || {}).total || {}).due7_n || 0;
    document.querySelectorAll('[data-count="work"]').forEach(el => { el.hidden = !due7; el.textContent = String(due7); });
    document.querySelectorAll('a[data-tab="worklist"]').forEach(a => { a.title = due7 ? `Work: ${due7} ${due7 === 1 ? 'item closes' : 'items close'} within 7 days` : 'Work'; });
    const bad = (b.health || []).filter(c => c && c.ok === false).length;
    document.querySelectorAll('[data-dot="data"]').forEach(el => { el.hidden = !bad; el.title = bad ? `${bad} data ${bad === 1 ? 'check needs' : 'checks need'} a look` : ''; });
    if(opts.page !== 'app' || current) document.title = title(opts.page === 'app' ? current : opts.page, last);
  }
  function setActive(tab){
    current = tab;
    const mark = PARENT[tab] || tab;
    document.querySelectorAll('#nav a[data-tab], #tabbar a[data-tab]').forEach(a => { const on = a.dataset.tab === mark && !a.classList.contains('brand');
      a.classList.toggle('active', on); if(on) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
    document.querySelectorAll('#nav a[data-tab="worklist"]').forEach(a => a.classList.toggle('within', WORK_VIEWS.has(mark)));
    [['upload', 'uploadLink'], ['setup', 'setupLink']].forEach(([k, id]) => { const a = document.getElementById(id); if(!a) return;
      a.classList.toggle('active', tab === k); if(tab === k){ a.setAttribute('aria-current', 'page'); a.hidden = false; } else a.removeAttribute('aria-current'); });
    const t = document.getElementById('pageTitle'); if(t) t.textContent = NAMES[tab] || '';
    document.title = title(tab, last);
    openSheet(false);
  }

  // ---------------------------------------------------------------- Search and go to (Ctrl K or Cmd K; Find on a phone)
  function palette(){
    let box = document.getElementById('palette');
    if(!box){
      box = document.createElement('div'); box.id = 'palette'; box.className = 'palette'; box.hidden = true;
      box.innerHTML = `<div class="palette-box" role="dialog" aria-modal="true" aria-label="Search and go to">
        <div class="palette-in">${ICON('search')}<input type="search" id="palQ" autocomplete="off" maxlength="200" placeholder="${opts.find ? 'Find a claim, or go to a page' : 'Go to a page'}" aria-label="Search and go to"><kbd>Esc</kbd></div>
        <div class="palette-list" id="palList" role="listbox"></div></div>`;
      document.body.appendChild(box);
      box.addEventListener('mousedown', e => { if(e.target === box) closePalette(); });
      const q = box.querySelector('#palQ');
      q.addEventListener('input', () => drawPalette(q.value));
      q.addEventListener('keydown', e => {
        const items = [...box.querySelectorAll('.palette-item')], i = items.findIndex(x => x.classList.contains('on'));
        if(e.key === 'ArrowDown' || e.key === 'ArrowUp'){ e.preventDefault(); if(!items.length) return;
          const n = e.key === 'ArrowDown' ? (i + 1) % items.length : (i - 1 + items.length) % items.length;
          items.forEach((x, k) => x.classList.toggle('on', k === n)); items[n].scrollIntoView({block: 'nearest'}); }
        else if(e.key === 'Enter'){ e.preventDefault(); const it = items[i >= 0 ? i : 0]; if(it) it.click(); }
        else if(e.key === 'Escape'){ e.preventDefault(); closePalette(); }
      });
    }
    box.hidden = false; document.body.classList.add('palette-open');
    const q = box.querySelector('#palQ'); q.value = ''; drawPalette(''); q.focus();
  }
  function closePalette(){ const box = document.getElementById('palette'); if(box) box.hidden = true; document.body.classList.remove('palette-open'); }
  function drawPalette(text){
    const box = document.getElementById('palette'); if(!box) return;
    const t = String(text || '').trim(), low = t.toLowerCase();
    const places = Object.keys(NAMES).filter(k => opts.page === 'app' || !['upload', 'setup'].includes(k))
      .map(k => ({k, name: NAMES[k]})).filter(p => !low || p.name.toLowerCase().includes(low) || p.k.includes(low));
    const rows = [];
    // a place whose name matches what was typed comes first (Enter goes there); otherwise Enter finds the claim typed
    const find = opts.find && t.length >= 3 ? `<button class="palette-item" data-find="1">${ICON('search')}<span>Find a claim: <b>${escH(t)}</b></span></button>` : '';
    if(find && !(low && places.length)) rows.push(find);
    if(places.length) rows.push(`<div class="palette-head">Go to</div>` + places.slice(0, 12).map(p => {
      const href = p.k === 'upload' ? '/upload' : p.k === 'setup' ? '/setup' : opts.link + p.k;
      return `<a class="palette-item" href="${href}" data-go="${p.k}">${ICON('arrow-r')}<span>${escH(p.name)}</span></a>`; }).join(''));
    if(find && low && places.length) rows.push(`<div class="palette-head">Claims</div>` + find);
    if(!rows.length) rows.push(`<div class="palette-empty">Nothing matches. ${opts.find ? 'A claim ID needs three characters or more.' : 'Find a claim from the app\'s search.'}</div>`);
    const list = box.querySelector('#palList'); list.innerHTML = rows.join('');
    const first = list.querySelector('.palette-item'); if(first) first.classList.add('on');
    list.querySelectorAll('.palette-item').forEach(it => it.addEventListener('click', e => {
      if(it.dataset.find){ e.preventDefault(); closePalette(); opts.find(t); return; }
      const k = it.dataset.go;
      if(opts.page === 'app' && k !== 'upload' && k !== 'setup' && typeof opts.go === 'function'){ e.preventDefault(); closePalette(); opts.go(k); }
      else closePalette();
    }));
  }

  // ---------------------------------------------------------------- mount: draw the shell and bind its controls
  function mount(o){
    opts = Object.assign({page: 'app', link: '#', live: true}, o || {});
    const nav = document.getElementById('nav'); if(!nav) return;
    nav.className = 'sidebar'; nav.setAttribute('aria-label', 'Places');
    nav.innerHTML = sidebarHtml();
    const lb = document.getElementById('lockBtn'); if(lb) lb.style.display = 'none';      // shown while the owner's password is held (providers.js)
    const tb = document.getElementById('tabbar'); if(tb) tb.innerHTML = tabbarHtml();
    nav.querySelectorAll('[data-theme-set]').forEach(b => b.addEventListener('click', () => setTheme(b.dataset.themeSet)));
    drawPerson();
    const rb = document.getElementById('railBtn'); if(rb) rb.addEventListener('click', toggleRail);
    const nc = document.getElementById('navClose'); if(nc) nc.addEventListener('click', () => openSheet(false));
    if(tb) tb.querySelectorAll('[data-act]').forEach(a => a.addEventListener('click', e => { e.preventDefault();
      if(a.dataset.act === 'more') openSheet(!document.body.classList.contains('nav-open')); else palette(); }));
    const hb = document.getElementById('helpBtn'), hm = document.getElementById('helpMenu');
    if(hb && hm){
      hb.addEventListener('click', e => { e.stopPropagation(); menu(hb, hm); });
      hm.addEventListener('click', () => menu(hb, hm, false));
      document.addEventListener('click', e => { if(!hm.hidden && !hm.contains(e.target) && e.target !== hb) menu(hb, hm, false); });
    }
    const bb = document.getElementById('bellBtn'); if(bb) bb.addEventListener('click', e => { e.preventDefault(); e.stopPropagation(); bellMenu(); });
    const fb = document.getElementById('findBtn'); if(fb) fb.addEventListener('click', () => palette());
    const sb = document.getElementById('searchBtn'); if(sb) sb.addEventListener('click', () => palette());      // Upload and Setup: no claim search there
    const fk = document.getElementById('findKey'); if(fk) fk.textContent = MAC ? '⌘ K' : 'Ctrl K';
    if(typeof matchMedia === 'function'){ const mq = matchMedia('(prefers-color-scheme: dark)');
      const on = () => { if(themeChoice() === 'system') themeChanged(); };
      if(mq.addEventListener) mq.addEventListener('change', on); else if(mq.addListener) mq.addListener(on); }
    document.addEventListener('keydown', e => {
      if((e.ctrlKey || e.metaKey) && !e.altKey && (e.key === 'k' || e.key === 'K')){ e.preventDefault(); palette(); return; }
      if(e.key === 'Escape'){ if(hm && !hm.hidden){ menu(hb, hm, false); hb.focus(); return; }
        const p = document.getElementById('palette'); if(p && !p.hidden){ closePalette(); return; }
        if(document.body.classList.contains('nav-open')){ openSheet(false); return; } }
      const t = e.target, typing = t && (/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable);
      if(!typing && !e.ctrlKey && !e.metaKey && !e.altKey && e.key === '['){ e.preventDefault(); toggleRail(); }
      if(!typing && !e.ctrlKey && !e.metaKey && !e.altKey && e.key === '/' && sb){ e.preventDefault(); palette(); }
    });
    if(opts.page !== 'app'){ setActive(opts.page); current = opts.page; }
  }
  // Upload and Setup: the pill and the bell from the site's own answers, once the page knows the person is signed in
  async function live(){
    const get = p => fetch(p, {credentials: 'same-origin', cache: 'no-store'}).then(r => r.ok ? r.json() : null).catch(() => null);
    const [meta, sync, blind, alerts] = await Promise.all([get('/api/meta'), get('/api/sync/status'), get('/api/ema/blind'), get('/api/alerts?status=new')]);
    update({meta, sync, blind, alerts: alerts && alerts.items, metaFailed: !meta});
    const ups = document.getElementById('uploadLink'); if(ups && meta) ups.hidden = !(meta.uploads || meta.report_uploads) && opts.page !== 'upload';
    const [brief, exports] = await Promise.all([get('/api/brief'), get('/api/ema/exports')]);
    update({brief, exports});
  }

  // ---------------------------------------------------------------- no browser boxes (CRITIQUE_biller change 4, review d-3)
  // A page never opens alert, confirm or prompt: such a box stops the whole page, takes none of its look and words, and a
  // browser may stop showing it. say: a toast at the foot of the page (error: red, stays longer). ask: a question beside
  // the button that asked it, answered with a second button there (Cancel or Esc is a no); it resolves true or false.
  // askText: the same with a text field (a reason, kept in the item's history) and optional reason chips; an empty answer
  // is refused with a plain sentence; it resolves the text, or null when cancelled.
  function say(text, o) {
    o = o || {};
    if (typeof document === 'undefined' || !document.body) return;
    let box = document.getElementById('rwToasts');
    if (!box) { box = document.createElement('div'); box.id = 'rwToasts'; box.className = 'toasts'; box.setAttribute('role', 'status'); box.setAttribute('aria-live', 'polite'); document.body.appendChild(box); }
    const t = document.createElement('div');
    t.className = 'toast' + (o.error ? ' error' : '');
    if (o.error) t.setAttribute('role', 'alert');          // a failure is said at once, not when the reader is idle
    t.innerHTML = '<span class="t-icon" aria-hidden="true"></span><span class="t-text"></span><button type="button" class="t-close" aria-label="Close">&times;</button>';
    t.querySelector('.t-text').textContent = String(text == null ? '' : text);
    while (box.children.length > 2) box.firstElementChild.remove();
    box.appendChild(t);
    const gone = () => t.remove();
    t.querySelector('.t-close').onclick = gone;
    if (!o.stay && !o.error) setTimeout(gone, o.ms || 8000);      // a failure stays until closed, as the browser box did
  }
  // A question is asked again from the same place (a second press): the one before settles as a no, so no await hangs.
  // Its words name the group and describe its Yes, so a screen reader on Yes says the question too.
  let askSeq = 0;
  function inlineBar(anchor, html) {
    const near = anchor.parentElement, tr = anchor.closest('tr');
    const prev = tr && tr.nextElementSibling && tr.nextElementSibling.classList.contains('inline-ask-row') ? [tr.nextElementSibling.querySelector('.inline-ask')]
      : near ? [...near.querySelectorAll(':scope > .inline-ask')] : [];
    prev.forEach(x => x && (x._settle ? x._settle() : x.remove()));
    const bar = document.createElement('span');
    bar.className = 'inline-ask';
    bar.setAttribute('role', 'group');
    bar.innerHTML = html;
    const t = bar.querySelector('.ia-text');
    if (t) { t.id = 'iaText' + (++askSeq); bar.setAttribute('aria-labelledby', t.id); const y = bar.querySelector('.ia-yes'); if (y) y.setAttribute('aria-describedby', t.id); }
    // in a table the question takes a row of its own under the row it was asked in, held at the table's visible left
    // edge: a cell is too narrow and a table that scrolls sideways cuts it (the policy page's Decision column, the Faxes
    // page's numbers on a phone)
    if (tr && tr.parentElement) {
      const row = document.createElement('tr'), cell = document.createElement('td');
      row.className = 'inline-ask-row'; cell.colSpan = [...tr.cells].reduce((n, c) => n + (c.colSpan || 1), 0) || 1; cell.appendChild(bar); row.appendChild(cell);
      tr.insertAdjacentElement('afterend', row);
      const sc = tr.closest('.scroll, .segs, table'); bar.style.maxWidth = Math.max(240, ((sc && sc.parentElement || document.body).clientWidth || 600) - 24) + 'px';
      const remove = bar.remove.bind(bar); bar.remove = () => { remove(); row.remove(); };
    } else anchor.insertAdjacentElement('afterend', bar);
    return bar;
  }
  // Escape cancels the open question. A question whose bar has left the page or is no longer shown (the list drawn again,
  // another page, a window closed, the bulk bar hidden) lets go of the key at once and settles as a no: it never takes an
  // Escape from the page.
  function escFor(bar, no) {
    const esc = e => {
      if (!bar.isConnected || !bar.getClientRects().length) { off(); no(true); return; }
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); no(false); }
    };
    const off = () => document.removeEventListener('keydown', esc, true);
    document.addEventListener('keydown', esc, true);
    return off;
  }
  // o.still: what was asked about is still what the page shows (the ticked rows, the number typed). When it is not, Yes
  // does nothing and says so (o.changed): the answer is never applied to something else than the question named.
  function ask(anchor, text, o) {
    o = o || {};
    return new Promise(resolve => {
      if (!anchor || !anchor.isConnected) { resolve(false); return; }
      const bar = inlineBar(anchor, '<span class="ia-text"></span><button type="button" class="ia-yes"></button><button type="button" class="ghost ia-no"></button>');
      bar.querySelector('.ia-text').textContent = text;
      bar.querySelector('.ia-yes').textContent = o.yes || 'Yes';
      bar.querySelector('.ia-no').textContent = o.no || 'Cancel';
      let settled = false;
      const done = (v, quiet) => { if (settled) return; settled = true; bar.remove(); off(); resolve(v); if (!v && !quiet && anchor.isConnected) anchor.focus(); };
      const off = escFor(bar, quiet => done(false, quiet));
      bar._settle = () => done(false, true);
      bar.querySelector('.ia-yes').onclick = () => {
        if (o.still && !o.still()) { done(false); say(o.changed || 'It changed while it was asked: nothing was done. Press it again.', {error: true}); return; }
        done(true); };
      bar.querySelector('.ia-no').onclick = () => done(false);
      bar.querySelector('.ia-yes').focus();
    });
  }
  function askText(anchor, o) {
    o = o || {};
    return new Promise(resolve => {
      if (!anchor || !anchor.isConnected) { resolve(null); return; }
      const chips = (o.chips || []).map((c, i) => `<button type="button" class="chip ia-chip" data-i="${i}">${escH(c)}</button>`).join('');
      const bar = inlineBar(anchor, `<span class="ia-text"></span>${chips ? `<span class="ia-chips">${chips}</span>` : ''}`
        + '<input type="text" class="ia-input" maxlength="500"><button type="button" class="ia-yes"></button><button type="button" class="ghost ia-no">Cancel</button><span class="ia-err small" role="alert"></span>');
      bar.querySelector('.ia-text').textContent = o.text || '';
      const input = bar.querySelector('.ia-input'), err = bar.querySelector('.ia-err');
      input.setAttribute('aria-label', o.label || o.text || 'Why');
      input.placeholder = o.placeholder || 'Why (kept in the history)';
      bar.querySelector('.ia-yes').textContent = o.yes || 'Save';
      bar.querySelectorAll('.ia-chip').forEach(c => c.onclick = () => { input.value = (o.chips || [])[Number(c.dataset.i)] || ''; input.focus(); });
      let settled = false;
      const done = (v, quiet) => { if (settled) return; settled = true; bar.remove(); off(); resolve(v); if (v === null && !quiet && anchor.isConnected) anchor.focus(); };
      const off = escFor(bar, quiet => done(null, quiet));
      bar._settle = () => done(null, true);
      const yes = () => { const v = input.value.trim(); if (!v) { err.textContent = o.empty || 'Not saved: say why. The reason is kept in the history.'; input.focus(); return; }
        if (o.still && !o.still()) { done(null); say(o.changed || 'It changed while it was asked: nothing was done. Press it again.', {error: true}); return; }
        done(v); };
      input.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); yes(); } };
      bar.querySelector('.ia-yes').onclick = yes;
      bar.querySelector('.ia-no').onclick = () => done(null);
      input.focus();
    });
  }

  window.RWShell = {mount, setActive, update, pill, title, palette, closePalette, setTheme, themeIsDark, live, bellMenu, names: NAMES, groups: GROUPS,
    person, personName, setPerson, headers, initials, say, ask, askText};
})();
