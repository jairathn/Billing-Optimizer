/* RemitWatch dashboard: the Insurers page. What each insurer and plan pays the practice for each code, against Medicare's
   fee and the other insurers, down to one clinician at one office and the lines behind a price, and the sheet for a
   contract meeting. Every figure comes from /api/insurers* (remitwatch/insurer_map.py lists every field of every answer);
   this page only draws them. Loaded after providers.js, whose owner's password opens it; uses the helpers of index.html
   (api, esc, money, money2, qs, state, openDetail), providers.js (pv..., n0, plural, monthName, dayName) and claim.js
   (openClaim).

   All the page remembers is state.im, so the lock (providers.js pvForget) drops it in one line:
     now    the view on the screen: what it asks for, its answer, how it is sorted
     trail  the views behind it, each with its answer, for the way back
     cmp    what prices are compared with, on the list and on a plan's page
   An answer that comes after a newer question, or after the lock, is never kept.

   The map's other pages have scripts of their own, loaded after this one. Each adds what it brings to the tables here: its views
   to IM_VIEWS, its presses, boxes and forms to IM_ACTS, IM_CHANGES, IM_INPUTS and IM_SUBMITS, a button on the list to IM_MORE,
   and what it shows on a plan's page to IM_ON_PLAN. A form's fields are kept in the view as they are typed (imKept): the page can be
   drawn again at any moment. */

// the words of insurer_map.py's own tables (tests/test_desk.py keeps them the same)
const IM_PARTS = {'': 'Whole service', '26': 'Reading only (26)', TC: 'Technical part only (TC)'};
const IM_PLACES = {office: 'Office', facility: 'Facility', center: "Surgery center's own fee"};
const IM_CLINICIANS = {physician: 'Physician', pa_np: 'PA or NP', any: 'Any', unnamed: 'Clinician not named'};
const IM_SHOW = {negotiable: 'Insurers you can negotiate with', government: 'Prices set by the government', all: 'All insurers'};
const IM_PCT = [50, 300];                        // the percent of Medicare's fee a person may type
const IM_AGREE = 0.6;                            // of a few payments, the share at one amount that makes it a price (PRICE_SHARE)
const IM_STATES = {work_now: 'Work now', waiting: 'Waiting for an answer'};
const IM_CODE = /^[A-Z0-9]\d{3}[A-Z0-9]$/;       // what a billing code looks like: 99213, J3301, 0054T
const IM_HOW = "A price is what the insurer allows for one unit of a code: its own part plus the patient's. We read it on payments at full price only: the insurer paying first, the first procedure of the day, no modifier that changes the price. Physicians are kept apart from PAs and NPs, and the office from a surgery center or hospital. A price is compared only when at least 5 payments back it and at least 60% of them are the same amount. The page says so where there are fewer than 20. 'Of Medicare's fee' weighs each code by what this plan allowed on it in the months shown. What another price would bring is what those same services would allow at it, less what they allow at the prices now. Codes where this plan pays more are taken off. No code is compared with more than your own average charge for it, because no insurer pays more than you charge. It is a measure of the months shown, not a promise about next year. The Providers tab counts by the day of the visit; this page counts by the month of payment, so their totals differ.";
const IM_CANNOT = "The name of a network, unless the plan's own name says it. Whether a clinician is in the network. What your contract says: these are the prices the insurer paid, not the prices it agreed to. When a contract starts, ends or renews. Who owns the price when a company only handles claims for an employer: the network it rents may set it. Two price lists at one insurer mean two sets of prices, and nothing more.";
const IM_CONTRACT = "These are the prices this plan paid. Your contract's own fees are not on file, so this page cannot say whether it paid what it agreed to. Ask the insurer for the fee schedule of your contract.";

const imPhone = () => window.matchMedia('(max-width: 640px)').matches;       // as rw.css: a row is a card, and a panel a view of its own
const imNone = '<span class="muted">–</span>';

/* ------------------------------------------------------------------ figures and words */
// more or less, in whole dollars: +$40,108, -$1,001, $0
const imSigned = c => { if(c == null) return '–'; const d = Math.round(Math.abs(c) / 100); return (d ? (c > 0 ? '+' : '-') : '') + '$' + d.toLocaleString('en-US'); };
// "about": three figures, as a person would say it: $40,108 is about $40,100
const imAbout = c => { const d = Math.abs(c) / 100, step = Math.pow(10, Math.max(0, Math.floor(Math.log10(d || 1)) - 2)); return '$' + (Math.round(d / step) * step).toLocaleString('en-US'); };
const imPct = x => x == null ? '–' : (x > 0 && x < 0.005 ? '&lt;1%' : Math.round(100 * x) + '%');
const imMoved = x => { if(x == null) return '–'; const r = Math.round(100 * x); return (r > 0 ? '+' : '') + (r || 0) + '%'; };
const imCents = c => c == null ? '–' : money2(c);
// a figure in a column headed by a year, with its own year under it where the row's price was last read the year before
const imOld = (r, d) => !!r.price_year && r.price_year !== d.price_year;
const imAt = (r, d, words, more) => words === '–' || !imOld(r, d) ? words : `${words}<span class="sub">in ${Number(r.price_year) + (more || 0)}</span>`;
const imSince = (r, d) => r.change == null || !imOld(r, d) ? imMoved(r.change) : `${imMoved(r.change)}<span class="sub">${Number(r.price_year) - 1} to ${esc(r.price_year)}</span>`;
const imMonth = m => monthName(m).slice(0, 3);
// Dec 2025 to Nov 2026; Jun to Nov 2026
const imSpan = m => m.from === m.to ? monthName(m.to) : (m.from.slice(0, 4) === m.to.slice(0, 4) ? imMonth(m.from) : monthName(m.from)) + ' to ' + monthName(m.to);
const imLongDay = (day, o) => new Date(day + 'T00:00:00Z').toLocaleDateString('en-US', Object.assign({month: 'long', year: 'numeric', timeZone: 'UTC'}, o));
// A file shorter than twelve months has figures for the months it has, and they say so: nothing is scaled up to a year
function imTerm(d){
  const n = d.months ? d.months.n : 12, months = plural(n, 'month', 'months');
  if(n === 12) return {n: '12 months', col: 'A year', per: 'a year', more: 'more a year', year: true};
  return {n: months, col: `In ${months}`, per: `in ${months}`, more: n === 1 ? 'more in that month' : `more in those ${n} months`, year: false};
}
// after "No payment": from Dec 2025 to Nov 2026. A plan whose first payment came this month is not one that stopped paying
const imWhen = d => !d.months ? 'in a full month yet' : (d.months.n === 1 ? 'in ' : 'from ') + imSpan(d.months);
const imAbove = d => imCompared(d) ? ' ' + imCompared(d).about : '';
const imPayments = d => d.months ? `Payments of ${imSpan(d.months)}${d.months.n < 12 ? ` (${imTerm(d).n})` : ''}.` : 'No full month of payments is on file yet.';
// The comparison as a heading names it (of, at) and inside a sentence (pays): the page always says which one it is
function imCmpWords(a){
  const w = a.words;
  if(a.kind === 'others') return {of: 'Of ' + w, at: 'the middle of ' + w, pays: `what the middle of ${w} pays`};
  if(a.kind === 'plan') return {of: 'Of the prices of ' + w, at: 'the prices of ' + w, pays: `what ${w} pays`};
  return {of: 'Of ' + w, at: w, pays: a.pct === 1 ? w : `what ${w} would be`};
}
// A comparison with a page of its own, by its kind: {about: what its figures are, for the head; lead(d); under: the words below the rows; help(now): a fold}
const IM_COMPARED = {};
const imCompared = d => IM_COMPARED[((d || {}).against || {}).kind];
// The last figure of a row: what a year would bring at another price; for the practice's own contract what was short of it, and that is no year
const imLess = c => c && Math.abs(c) < 1000 ? money2(c) : money(c);
const imGain = d => { const at = esc(imCmpWords(d.against).at), t = imTerm(d); return d.against.kind === 'contract' ? {h: 'Short of ' + at, f: imLess, per: 'short of ' + at} : {h: `${t.col} at ${at}`, f: imSigned, per: `${t.per} at ${at}`}; };
const imYear = (d, more) => d.price_year ? String(Number(d.price_year) + more) : '';
const imPlace = r => IM_PLACES[r.place] || r.place;
const imWhere = r => esc(imPlace(r)) + (r.part ? `<span class="sub">${esc(IM_PARTS[r.part] || r.part)}</span>` : '');
const imKind = r => esc(IM_CLINICIANS[r.clinician] || r.clinician || '');
const imWay = r => [imPlace(r), r.part ? IM_PARTS[r.part] || r.part : '', IM_CLINICIANS[r.clinician]].filter(Boolean).join(', ');      // Office, PA or NP

// A button of the page: what it does, and with what, as data attributes that one listener reads (imClick)
function imBtn(act, words, data, cls, extra){
  const at = Object.entries(data || {}).map(([k, v]) => ` data-${k}="${esc(v)}"`).join('');
  return `<button type="button" class="${cls || 'link'}" data-im="${act}"${at}${extra || ''}>${words}</button>`;
}
const imPlanLink = p => imBtn('plan', esc(p.name), {plan: p.plan_id});
const imFold = (now, key, title, body) => `<details class="dfold" data-fold="${key}"${(now.folds || {})[key] ? ' open' : ''}><summary>${title}</summary>${body}</details>`;
const imHelp = now => (imCompared(now.data) ? imCompared(now.data).help(now) : '') + imFold(now, 'how', `How ${imCompared(now.data) ? 'the other' : 'these'} figures are worked out`, `<p class="im-text">${esc(IM_HOW)}</p>`)
  + imFold(now, 'cannot', 'What the remittances cannot tell', `<p class="im-text">${esc(IM_CANNOT)}</p>`);
// a small table that does not sort: its headings (a number's begin with '#') and its rows, already drawn. On a phone each row
// is a card named by its first cell (rw.css, table.im-s), where the headings are out of sight: so each other cell carries its
// own, but for one that only a screen reader hears
const imTable = (heads, rows, cls) => {
  const said = heads.map((h, i) => i && !h.includes('sr-only') ? h.replace(/^#|<[^>]*>/g, '').replace(/"/g, '&quot;') : '');
  const labelled = row => { let i = 0; return row.replace(/<td(?=[ >])/g, td => { const h = said[i++]; return h ? `${td} data-label="${h}"` : td; }); };
  return `<div class="scroll"><table class="im-s ${cls || 'pvt'}"><thead><tr>${heads.map(h => `<th scope="col"${h[0] === '#' ? ' class="num"' : ''}>${h.replace(/^#/, '')}</th>`).join('')}</tr></thead><tbody>${rows.map(labelled).join('')}</tbody></table></div>`;
};
const imNum = html => `<td class="num">${html}</td>`;

/* ------------------------------------------------------------------ tables that sort */
// A column: k its key, h its heading, v what it sorts by, f what it shows, text: words, not a number, low: its first press
// puts the lowest on top (the lowest pay and the price cuts are what is looked for), pairs: the words of its heading
// stay two by two, so that no "Of" stands on a line of its own
function imSorted(rows, val, dir){
  return rows.map((r, i) => [val(r), i, r]).sort((a, b) => (a[0] == null) - (b[0] == null) || (a[0] == null ? 0        // no figure: last, either way
    : dir * (typeof a[0] === 'string' ? a[0].localeCompare(b[0]) : a[0] - b[0])) || a[1] - b[1]).map(x => x[2]);
}
const imFirst = c => c.low || c.text ? 1 : -1;
const imHeads = (cols, sort, more) => `<thead><tr>${cols.map(c => `<th scope="col" class="${c.text ? '' : 'num'}"${sort.k === c.k ? ` aria-sort="${sort.dir > 0 ? 'ascending' : 'descending'}"` : ''}>${imBtn('sort', c.pairs ? c.h.replace(/\S+ \S+/g, '<span class="im-nw">$&</span>') : c.h, {k: c.k}, 'im-h')}</th>`).join('')}${more || ''}</tr></thead>`;
// a phone's cards have no headings to press: the same choices in a box
const imSortBox = (cols, sort) => `<label class="small im-ph">Sort by <select data-im="sortby">${cols.map(c => `<option value="${c.k}"${c.k === sort.k ? ' selected' : ''}>${c.h}</option>`).join('')}</select></label>`;
const imColsOf = now => IM_VIEWS[now.view].cols(now.data);

/* ------------------------------------------------------------------ the list */
// the map's other pages, each a button on the list: {act: a press (IM_ACTS), words}. In the order they are to stand
const IM_MORE = [];
const imMore = () => IM_MORE.length ? `<p class="im-more no-print">${IM_MORE.map(m => imBtn(m.act, m.words, {}, 'small')).join(' ')}</p>` : '';
// an insurer that sends no allowed amounts shows what it paid instead
const imAllowed = r => !r.year_allowed_cents && r.no_allowed_cents ? `${money(r.no_allowed_cents)} paid` : money(r.year_allowed_cents);
function imListCols(d){
  const c = imCmpWords(d.against), t = imTerm(d), g = imGain(d);
  return [{k: 'name', h: 'Insurer and plan', text: true, v: r => r.name},
    {k: 'allowed', h: `Allowed, ${t.n}`, v: r => r.year_allowed_cents, f: imAllowed},
    {k: 'share', h: 'Of your money', v: r => r.share, f: r => imPct(r.share)},
    {k: 'pct', h: esc(c.of), pairs: true, low: true, v: r => r.pct, f: r => imPct(r.pct)},
    d.against.kind === 'others' ? null : {k: 'others', h: 'Of your other insurers', pairs: true, low: true, v: r => r.others_pct, f: r => imPct(r.others_pct)},       // else it is the column before
    {k: 'change', h: 'Since last year', pairs: true, low: true, v: r => r.change, f: r => imMoved(r.change)},
    {k: 'gain', h: g.h, v: r => r.gain_cents, f: r => g.f(r.gain_cents)},
    {k: 'open', h: 'Short payments still open', pairs: true, v: r => r.open_cents, f: r => r.open_n ? `${n0(r.open_n)}, ${money(r.open_cents)}` : '0'}].filter(Boolean);
}
// a plan's name under its insurer's own row: "Commercial PPO", not the insurer's name again
function imShort(p){
  const own = String(p.insurer) + ' ', s = String(p.name), rest = s.startsWith(own) ? s.slice(own.length).trim() : '';
  return rest ? rest[0].toUpperCase() + rest.slice(1) : s;
}
// the row as a phone's card says it, in words, under its name; an insurer's sum in fewer
function imCard(r, d, sum){
  const c = imCmpWords(d.against), g = imGain(d), lines = [!r.year_allowed_cents && r.no_allowed_cents ? imAllowed(r) : `${money(r.year_allowed_cents)} allowed, ${imPct(r.share)} of your money`];
  if(!sum && r.pct != null) lines.push(`${imPct(r.pct)} ${esc(c.of.replace(/^O/, 'o'))}`);
  if(!sum && r.change != null) lines.push(`${imMoved(r.change)} since last year`);
  if(r.gain_cents != null) lines.push(`<b>${g.f(r.gain_cents)}</b> ${g.per}`);
  if(r.open_n) lines.push(`${plural(r.open_n, 'short payment', 'short payments')} open, ${money(r.open_cents)}`);
  return `<div class="im-card">${lines.map(x => `<div>${x}</div>`).join('')}</div>`;
}
// An insurer, or a price list, can have fifty plans. More than seven, and the first five are shown until all are asked for:
// the next row stays in sight, and the row the plans stand under is the figure of every one. `of` says whose plans they are
const IM_FIRST = 5;
const imCut = (of, plans, now) => plans.length > IM_FIRST + 2 && !(now.wide || []).includes(of) ? IM_FIRST : plans.length;
const imHowMany = (of, plans, now) => plans.length <= IM_FIRST + 2 ? '' : imCut(of, plans, now) < plans.length
  ? `${IM_FIRST} of ${n0(plans.length)} shown ${imBtn('plans', `Show all ${n0(plans.length)}`, {of})}` : `${n0(plans.length)} plans shown ${imBtn('plans', `Show the first ${IM_FIRST}`, {of})}`;
// `as`: 'sum' an insurer's own row, 'plan' a plan under it, 'one' a plan by itself: an insurer's only one (one row, not the
// same figures twice) or one a search found
function imListRow(r, cols, d, as, ins, many){
  const name = as === 'sum' ? `<b>${esc(r.name)}</b>` : imBtn('plan', esc(as === 'plan' ? imShort(r) : r.name), {plan: r.plan_id});
  const under = [many || '', r.folded ? `${plural(r.folded, 'plan', 'plans')} too small to show alone` : '', r.note && !(as === 'plan' && ins.note === r.note) ? esc(r.note) : ''].filter(Boolean);
  const sheet = ins && as !== 'plan' && ins.insurer_id && ins.plans.some(p => p.negotiable !== 'no')
    ? imBtn('sheet', 'Sheet', {insurer: ins.insurer_id}, 'small', ` aria-label="Meeting sheet for ${esc(ins.name)}"`) : '';
  return `<tr class="im-${as}${as === 'sum' ? '' : ' im-go'}"><td class="im-name">${name}${under.map(x => `<span class="sub">${x}</span>`).join('')}${imCard(r, d, as === 'sum')}</td>`
    + cols.slice(1).map(c => `<td class="num im-wide">${c.f(r)}</td>`).join('') + `<td class="im-end">${sheet}</td></tr>`;
}
function imListRows(im){
  const now = im.now, d = now.data, cols = imListCols(d), sort = now.sort, col = cols.find(c => c.k === sort.k) || cols[1], q = now.find.trim().toLowerCase();
  const none = words => `<tr><td colspan="${cols.length + 1}" class="muted">${words}</td></tr>`;
  let body;
  if(q){       // the plans alone: an insurer's sum over plans that are not on the screen would only puzzle
    const plans = d.insurers.flatMap(i => i.plans).filter(p => (p.insurer + ' ' + p.name).toLowerCase().includes(q));
    body = imSorted(plans, col.v, sort.dir).map(p => imListRow(p, cols, d, 'one')).join('') || none(IM_CODE.test(q.toUpperCase())
      ? `Press Find to see what every insurer pays for ${esc(q.toUpperCase())}.` : 'No plan shown here has that in its name. Type a code, such as 99213, to see what every insurer pays for it.');
  } else {
    // An insurer's place in the list: by its own sum for money; for a percent or a change by its lowest (or highest) plan, so
    // the plan with the price cut is on top even where the insurer's other plans hide it
    const place = i => { const v = col.low ? i.plans.map(col.v).filter(x => x != null) : []; return v.length ? Math[sort.dir > 0 ? 'min' : 'max'](...v) : col.v(i); };
    body = imSorted(d.insurers, place, sort.dir).map(i => i.plans.length === 1 ? imListRow(i.plans[0], cols, d, 'one', i)
      : imListRow(i, cols, d, 'sum', i, imHowMany(i.insurer_id || i.name, i.plans, now)) + imSorted(i.plans, col.v, sort.dir).slice(0, imCut(i.insurer_id || i.name, i.plans, now)).map(p => imListRow(p, cols, d, 'plan', i)).join('')).join('')
      || none('No insurer of this kind paid you in these months.');
    if(d.insurers.length > 1) body += imListRow(Object.assign({name: 'Together'}, d.together), cols, d, 'sum').replace('im-sum', 'im-sum im-all');
  }
  return `<div id="imRows"><div class="im-box"><table class="im-t im-list">${imHeads(cols, sort, '<th scope="col"><span class="sr-only">Meeting sheet</span></th>')}<tbody>${body}</tbody></table></div>${
    !q && d.together.gain_cents > 0 ? `<p class="im-text">${imCompared(d) ? imCompared(d).under : 'No practice gets all of this. Use it to choose where to start.'}</p>` : ''}</div>`;
}
// Where to start: a contract is with an insurer, so its commercial or its Medicare Advantage plans together; one plan by its own name
function imLead(d){
  if(imCompared(d)) return imCompared(d).lead(d);
  const l = d.lead, many = l && l.plans_n > 1, c = imCmpWords(d.against), card = (head, text) => `<div class="panel act im-lead"><div><h2>${head}</h2><p>${text}</p></div>${l ? imBtn('plan', `Open ${esc(l.name)}`, {plan: l.plan_id}, 'primary') : ''}</div>`;
  if(!l) return card('No plan can be compared yet', 'A price is compared once at least 5 payments back it. The table shows what each insurer allowed so far.');
  const who = esc(many ? plansOf(l.insurer, l.payer_kind) : l.name), held = l.at_charge_n ? ', or of your own average charge where that is lower' : '';
  if(l.kind === 'none') return card(l.unread_n ? `No insurer that can be compared pays under ${esc(c.at)}` : `No insurer pays under ${esc(c.at)}`,
    `Every insurer you can negotiate with pays at least this${held ? ', or your own average charge where that is lower' : ''}, as far as its prices can be read. The lowest ${many ? 'are' : 'is'} ${who}, at ${imPct(l.pct)}.${
      l.unread_n ? ` Nothing is known yet of ${plural(l.unread_n, 'other: too little of what it paid has', 'others: too little of what they paid has')} a price.` : ''}`);
  const parts = l.patient_part_cents > 0 ? `about ${imAbout(l.insurer_part_cents)} from the insurer, the rest from patients` : 'all of it from the insurer';
  return card(`Start with ${who}`, `On the services you bill ${many ? 'them, they pay' : 'it, it pays'} <b>${imPct(l.pct)}</b> of ${esc(c.pays)}${held}. At ${esc(c.at)} the same services would allow <b>about ${imAbout(l.gain_cents)} ${imTerm(d).more}</b>: ${parts}.${
    many ? ` The largest part is ${esc(l.name)}: about ${imAbout(l.plan_gain_cents)}.` : ''} This is a contract question. None of it can be appealed.`);
}
// no insurer pays more than it is charged. Above Medicare's fee most codes stop there, so 300% is not three times as far away as 100%
const imHeld = m => m.at_charge_n ? `<p class="im-text">No code is compared with more than your own average charge for it. That holds ${plural(m.at_charge_n, 'price', 'prices')} here.</p>` : '';
const imOption = (v, words, on) => `<option value="${esc(v)}"${on ? ' selected' : ''}>${esc(words)}</option>`;
function imControls(im){
  const now = im.now, d = now.data, cmp = im.cmp, plans = d.insurers.flatMap(i => i.plans).filter(p => !p.fold).map(p => [p.plan_id, p.name]);
  if(cmp.with && !plans.some(p => p[0] === cmp.with)) plans.unshift([cmp.with, d.against.plan_id === cmp.with ? d.against.words : 'The plan you picked']);       // it is not of the kind shown now
  return `<form class="filters im-ctl">
    <label class="small">Compare with <select data-im="against">${[['medicare', "Medicare's published fee"], ['others', 'The middle of your other insurers'], ['plan', 'One plan you pick'], ['contract', 'Your contract']].map(([k, w]) => imOption(k, w, k === cmp.kind)).join('')}</select></label>
    ${cmp.kind === 'medicare' ? `<label class="small">at <span><input type="number" data-im="pct" min="${IM_PCT[0]}" max="${IM_PCT[1]}" step="1" inputmode="numeric" value="${esc(cmp.pct)}" aria-label="Percent of Medicare's fee"> %</span></label>` : ''}
    ${cmp.kind === 'plan' ? `<select data-im="with" aria-label="The plan to compare with">${cmp.with ? '' : imOption('', 'Pick a plan', true)}${plans.map(([k, w]) => imOption(k, w, k === cmp.with)).join('')}</select>` : ''}
    <label class="small">Show <select data-im="show">${Object.entries(IM_SHOW).map(([k, w]) => imOption(k, w, k === now.show)).join('')}</select></label>${imSortBox(imListCols(d), now.sort)}
    <span class="im-find"><label class="small">Find <input type="text" data-im="find" value="${esc(now.find)}" placeholder="plan or code" autocomplete="off" spellcheck="false"></label> <button class="small">Find</button></span></form>`;
}
function imAccounting(d){
  const a = d.accounting, t = imTerm(d), sum = k => a.uses.reduce((n, u) => n + u[k], 0);
  const row = (words, u, last, cls) => `<tr${cls || ''}><td>${words}</td>${imNum(n0(u.lines))}${imNum(money2(u.paid_cents))}${imNum(n0(u.year_lines))}${imNum(money2(u.year_allowed_cents))}<td>${last}</td></tr>`;
  return `<p class="im-text">Every remittance line on file is counted once, in the first row that fits it. The figures on this page are made from the rows marked yes.</p>
    ${imTable(['What the line is', '#Lines on file', '#Insurer paid', `#Lines, ${t.n}`, `#Allowed, ${t.n}`, 'In the figures'], a.uses.map(u => row(esc(u.words), u, u.in_year ? 'yes' : 'no'))
      .concat(row('<b>Every line</b>', {lines: a.lines, paid_cents: a.paid_cents, year_lines: sum('year_lines'), year_allowed_cents: sum('year_allowed_cents')}, '', ' class="im-all"')))}
    ${a.small_lines ? `<p class="im-text">${plural(a.small_lines, 'of these lines is', 'of these lines are')} in plans too small to name (${money2(a.small_paid_cents)} paid).</p>` : ''}
    ${a.copies_lines ? `<p class="im-text">Not counted twice: ${plural(a.copies_lines, 'line', 'lines')} (${money2(a.copies_paid_cents)} paid) of remittances that were sent twice.</p>` : ''}
    ${a.claims_beyond_n ? `<p class="im-text">On no line: ${plural(a.claims_beyond_n, 'claim was paid another amount than its lines add up to', 'claims were paid another amount than their lines add up to')}. In all, ${money2(Math.abs(a.claims_beyond_cents))} was ${a.claims_beyond_cents < 0 ? 'taken off' : 'paid'} at the claims themselves. With the lines, that is all the claims were paid. Money an insurer adds or takes on a check, outside its claims, is not counted here.</p>` : ''}`;
}
function imListHtml(im){
  const now = im.now, d = now.data, t = imTerm(d);
  const quiet = () => imTable(['Plan', '#Patients', 'Last payment'], d.quiet.map(p => `<tr><td>${imPlanLink(p)}</td>${imNum(n0(p.patients))}<td>${p.last_month ? monthName(p.last_month) : 'dated ahead of today'}</td></tr>`));
  const second = () => `<p class="im-text">These plans paid after another insurer had. What they paid is not in the figures above.</p>${
    imTable(['Plan', `#Lines, ${t.n}`, `#Paid, ${t.n}`], d.second.map(p => `<tr><td>${esc(p.name)}</td>${imNum(n0(p.year_lines))}${imNum(money2(p.year_paid_cents))}</tr>`))}`;
  return imHead('Insurers', `What each plan pays you, read from its own remittances. ${imPayments(d)}${imAbove(d)}`, d) + imMore() + imLead(d) + imControls(im) + (imCompared(d) ? '' : imHeld(d.together)) + imListRows(im)
    + `<div class="im-folds">${d.quiet.length ? imFold(now, 'quiet', `No payment ${imWhen(d)} (${plural(d.quiet.length, 'plan', 'plans')})`, quiet()) : ''}${
      d.second.length ? imFold(now, 'second', 'Pays second (what second insurers paid)', second()) : ''}${imFold(now, 'lines', 'Every line accounted for', imAccounting(d))}${imHelp(now)}</div>`;
}

/* ------------------------------------------------------------------ one plan */
// what the map's other pages show of a plan, between its codes and the folds: functions of (the plan's answer, the view), '' for nothing
const IM_ON_PLAN = [];
// The practice's own name for a plan. Many plans have only a group's number or a code on their remittances, and the practice can know whose it is
const IM_NAME_MAX = 60;
const imNaming = (p, now) => p.fold ? '' : !now.naming ? imBtn('rename', p.own_name ? 'Change your name for it' : 'Give it your own name', {}, 'small')
  : `<form class="im-name-it" data-imform="name"><label class="small">Your name for this plan <input type="text" data-im="ownname" maxlength="${IM_NAME_MAX}" value="${esc(now.naming.name)}" autocomplete="off"></label>
    <button class="small primary">Save</button> ${imBtn('rename', 'Cancel', {}, 'small')}${now.naming.said ? `<div class="im-bad small mt-2" role="alert">${esc(now.naming.said)}</div>` : ''}
    <p class="im-text">Not sure whose plan it is? Open a code below, press a price, and open one of its claims: the patient's insurance card names it. ${p.own_name ? 'Leave the box empty to go back to the name the remittances give. ' : ''}Your name shows on these pages and in Ask. It is never on the sheet for an insurer.</p></form>`;
function imDiffer(a){
  if(!a) return 'no one price';       // the lines that show it are in the archive
  return `no one price: ${a.rows.slice(0, 3).map((x, i) => `${money2(x.per_cents)} on ${n0(x.lines)}${i ? '' : ' lines'}`).join(', ')}${
    a.n > 3 ? `, and ${plural(a.n - 3, 'other amount', 'other amounts')}. Half of the lines are between ${money2(a.middle_from_cents)} and ${money2(a.middle_to_cents)}` : ''}`;
}
// a few payments, and most of them not the same: no price, and nobody's lowest
const imSplit = r => r.price_from === 'few' && r.price_share < IM_AGREE;
const imTold = r => imSplit(r) ? null : r.price_cents;
// a price, and what a reader has to know about it
function imPriced(r, d){
  const amounts = r.price_from === 'differ' ? imDiffer(r.amounts)
    : imSplit(r) && `no one price: ${money2(r.price_cents)} on ${n0(Math.round(r.price_share * r.price_lines))} of ${plural(r.price_lines, 'payment', 'payments')}`;
  if(amounts) return [`<span class="im-said">${amounts}</span>`, []];
  const moved = r.moved_month ? `since ${monthName(r.moved_month)}` : '', was = moved ? `${money2(r.moved_from_cents)} before` : '';       // it moved inside the year. Nothing here says why
  if(r.price_cents == null) return [`<span class="muted">too few payments${moved && ' ' + moved}</span>`, was ? [was] : []];
  const under = [], few = r.price_from === 'few', off = r.price_from === 'plan' && r.list_cents ? Math.round(100 * (r.price_cents - r.list_cents) / r.list_cents) : 0;
  if(few) under.push(`on ${plural(r.price_lines, 'payment', 'payments')} only`);
  if(moved) under.push(`${moved}; ${was}`);
  if(r.price_from === 'list') under.push('from the price list it shares');
  if(off) under.push(`${Math.abs(off)}% ${off < 0 ? 'under' : 'over'} the price list it shares`);
  if(r.price_year && r.price_year !== d.price_year) under.push(`its ${r.price_year} price`);
  return [`<span class="${few ? 'muted' : 'im-price'}">${money2(r.price_cents)}</span>`, under];
}
const imPrice = (r, d) => { const [price, under] = imPriced(r, d); return price + under.map(x => `<span class="sub">${esc(x)}</span>`).join(''); };
// the same in one sentence of a phone's card, with what it is held against after it
const imPriceLine = (r, d, after) => { const [price, under] = imPriced(r, d); return price + (under.length ? ` (${esc(under.join(', '))})` : '') + (after ? (imTold(r) == null ? '. ' : ', ') + after : ''); };
// the fee of the practice's own contract, where one of the rows has it: today's, or the last that was in force and until when. And how the payments
// compare, each with the fee of its own day (contracts.js says more): where the newest was held to another fee than the one shown, that is said
const imOwnFee = rows => rows.some(r => r.contract_cents != null);
const imFeeUntil = r => r.contract_until ? `until ${dayName(r.contract_until)}` : '';
const imFeeThen = r => r.contract_held_cents == null ? '' : `the fee then was ${money2(r.contract_held_cents)}`;
const imFeeHeld = r => r.contract_under_n ? `${n0(r.contract_under_n)} of ${n0(r.contract_lines)} short, ${imLess(r.contract_short_cents)}` : `none of ${n0(r.contract_lines)} short`;
const imFee = r => imCents(r.contract_cents) + [imFeeUntil(r), !r.contract_lines ? '' : r.contract_under_n ? `<span class="im-bad">${imFeeHeld(r)}</span>` : imFeeHeld(r), imFeeThen(r)].map(x => x && `<span class="sub">${x}</span>`).join('');
function imCodeCols(d){
  const c = imCmpWords(d.against), g = imGain(d), said = ['others', 'contract'].includes(d.against.kind) || d.against.pct === 1;       // the comparison price is a column of its own already
  return [{k: 'code', h: 'Code', text: true, v: r => r.code}, {k: 'family', h: 'Service', text: true, v: r => r.family, f: r => esc(r.family) + (r.note ? `<span class="sub">${esc(r.note)}</span>` : '')},
    {k: 'place', h: 'Where', text: true, v: imPlace, f: imWhere}, {k: 'clinician', h: 'Clinician', text: true, v: r => IM_CLINICIANS[r.clinician], f: imKind},
    {k: 'units', h: 'Units', v: r => r.units, f: r => n0(r.units)}].concat(imOwnFee(d.rows) ? {k: 'contract', h: 'Your contract', v: r => r.contract_cents, f: imFee} : [], [{k: 'price', h: 'Price now', v: imTold, f: r => imPrice(r, d)},
    {k: 'medicare', h: `Medicare ${imYear(d, 0)}`, v: r => r.medicare_cents, f: r => imAt(r, d, imCents(r.medicare_cents)) + (r.medicare_from === 'paid' ? '<span class="sub">what Medicare paid you</span>' : '')},
    {k: 'pct', h: esc(c.of), low: true, v: r => r.pct, f: r => imPct(r.pct) + (r.pct == null || said && !r.at_charge ? '' : `<span class="sub">of ${r.at_charge ? 'your own charge, ' : ''}${money2(r.against_cents)}</span>`)},
    {k: 'others', h: 'Other insurers', v: r => r.others_cents, f: r => imCents(r.others_cents)},
    {k: 'change', h: `Since ${imYear(d, -1) || 'last year'}`, low: true, v: r => r.change, f: r => imSince(r, d)},
    {k: 'gain', h: g.h, v: r => r.gain_cents, f: r => g.f(r.gain_cents)}]);
}
function imCodeCard(r, d){
  const c = imCmpWords(d.against), lines = [esc(r.family), esc(imWay(r))];
  if(r.note) lines.push(esc(r.note));
  lines.push(imPriceLine(r, d, r.medicare_cents == null ? '' : `Medicare ${money2(r.medicare_cents)}${imOld(r, d) ? ` in ${esc(r.price_year)}` : ''}`));
  if(r.pct != null) lines.push(`${imPct(r.pct)} ${r.at_charge ? `of your own charge, ${money2(r.against_cents)}` : esc(c.of.replace(/^O/, 'o'))}`);
  lines.push(plural(r.units, 'unit', 'units') + (r.change == null ? '' : `, ${imMoved(r.change)} ${imOld(r, d) ? `from ${Number(r.price_year) - 1} to ${esc(r.price_year)}` : 'since last year'}`));
  if(r.contract_cents != null) lines.push(`Your contract: ${[[imCents(r.contract_cents), imFeeUntil(r)].filter(Boolean).join(' '), r.contract_lines && imFeeHeld(r)].filter(Boolean).join(', ')}${imFeeThen(r) && ` (${imFeeThen(r)})`}`);
  if(r.gain_cents != null && !(imCompared(d) && r.contract_lines)) lines.push(`<b>${imGain(d).f(r.gain_cents)}</b> ${imGain(d).per}`);       // (said in the line before)
  return `<div class="im-card">${lines.map(x => `<div>${x}</div>`).join('')}</div>`;
}
const imRowKey = r => [r.code, r.part, r.place, r.clinician].join('|');
const imWhoBtn = (r, own, extra) => imBtn('who', esc(r.code), Object.assign({code: r.code, part: r.part, place: r.place, clinician: r.clinician}, own ? {own: 1} : {}), 'link im-code', ` title="Who is paid what, and where"${extra || ''}`);
function imCodeRows(im){
  const now = im.now, d = now.data, cols = imCodeCols(d), sort = now.sort, col = cols.find(c => c.k === sort.k) || cols[cols.length - 1], price = cols.findIndex(c => c.k === 'price');
  const most = d.rows.filter(r => r.most_money), some = most.length > 0 && most.length < d.rows.length;
  if(!d.rows.length) return `<div id="imRows"><div class="sec-head"><h2>Its codes</h2></div><p class="im-text">${d.plan.note ? esc(d.plan.note)
    : d.apart.length ? 'It paid only for drugs, skin substitutes or radiation' : `No service of this plan was paid ${imWhen(d)}`}.</p></div>`;
  const cell = (c, r) => `<td class="${c.text ? '' : 'num '}im-wide">${c.f(r)}</td>`;
  const body = imSorted(some && !now.all ? most : d.rows, col.v, sort.dir).map(r => {
    const open = now.open && now.open.key === imRowKey(r) && !imPhone();
    const cells = r.price_from === 'differ' ? cols.slice(1, price).map(c => cell(c, r)).join('') + `<td class="im-wide" colspan="${cols.length - price}">${imPrice(r, d)}</td>` : cols.slice(1).map(c => cell(c, r)).join('');
    return `<tr class="im-go${open ? ' is-open' : ''}"><td class="im-name">${imWhoBtn(r, false, ` aria-expanded="${!!open}"`)}${imCodeCard(r, d)}</td>${cells}</tr>${open ? `<tr class="im-under"><td colspan="${cols.length}">${imWhoHtml(now.open)}</td></tr>` : ''}`;
  }).join('');
  return `<div id="imRows"><div class="sec-head"><h2>${some && !now.all ? `The codes that make 90% of its money: ${n0(most.length)} of ${n0(d.rows.length)}` : `Its ${plural(d.rows.length, 'code', 'codes')}`}</h2>
      <span class="im-ctl">${imSortBox(cols, sort)}${some ? imBtn('all', now.all ? 'Show the largest only' : `Show all ${n0(d.rows.length)}`, {}, 'small') : ''}</span></div>
    <div class="im-box"><table class="im-t im-codes">${imHeads(cols, sort)}<tbody>${body}</tbody></table></div></div>`;
}
const imFig = (label, value, under) => `<div class="im-fig"><span class="rs-fig-l">${label}</span><span class="im-fig-v">${value}</span>${under ? `<span class="rs-fig-s">${under}</span>` : ''}</div>`;
function imFigures(d){
  const p = d.plan, c = imCmpWords(d.against), t = imTerm(d), g = imGain(d), own = d.against.kind === 'contract', dollars = x => 100 * Math.round(x / 100);
  // the two parts under the gain add up to it as shown, to the dollar
  const split = p.gain_cents == null ? (p.note ? esc(p.note) : '') : own ? (p.above_cents ? `${imLess(-p.above_cents)} over it on other payments, not taken off` : '') : p.above_cents ? `<span class="im-nw">below it ${imSigned(p.below_cents)},</span> <span class="im-nw">above it ${imSigned(dollars(p.gain_cents) - dollars(p.below_cents))}</span>` : '';
  return `<div class="im-figs">${imFig(`Allowed, ${t.n}`, imAllowed(p), `${imPct(p.share)} of your money${p.year_allowed_cents && p.no_allowed_cents ? `; ${money(p.no_allowed_cents)} more was paid with no allowed amount given` : ''}`)}${
    imFig(esc(c.of), imPct(p.pct), p.pct == null ? '' : own ? `on ${plural(p.compared_lines, 'payment', 'payments')}` : `read on ${imPct(p.compared_share)} of its services${p.at_charge_n ? `; ${plural(p.at_charge_n, 'price', 'prices')} compared with your own charge, which is lower` : ''}`)}${
    d.against.kind === 'others' ? '' : imFig('Of your other insurers', imPct(p.others_pct), p.others_n ? `the middle of ${n0(p.others_n)}` : '')}${
    imFig('Since last year', imMoved(p.change), p.medicare_change == null ? '' : `Medicare's fee: ${imMoved(p.medicare_change)}`)}${
    imFig('Patients', n0(p.patients))}${imFig(g.h, g.f(p.gain_cents), split)}</div>`;
}
// the items behind a figure, the largest first; each opens its own panel, as on the Worklist (the j, k and o keys find tr.row there too)
const IM_ITEMS = 25;
const imItems = (rows, all) => imTable(['Item', 'State', 'Due', '#Amount'], rows.slice(0, all ? rows.length : IM_ITEMS).map(r => `<tr class="row" tabindex="0" data-id="${esc(r.finding_id)}"><td>${esc(r.title)}</td><td>${esc(IM_STATES[r.state] || r.state)}</td><td>${
  r.past_usual ? 'Now<span class="sub">past the usual limit</span>' : r.due ? dayName(r.due) + (r.days_left == null ? '' : `<span class="sub">${r.days_left < 0 ? 'the date has passed' : r.days_left === 0 ? 'today' : `in ${plural(r.days_left, 'day', 'days')}`}</span>`) : imNone}</td>${imNum(money2(r.cents))}</tr>`), 'im-items')
  + (rows.length > IM_ITEMS && !all ? `<div class="mt-2">${imBtn('allitems', `Show all ${n0(rows.length)}`, {}, 'small')}</div>` : '');
function imShortOpen(d, now){
  const p = d.plan, see = d.items.length ? ' ' + imBtn('items', now.items ? 'Hide them' : 'See them', {}, 'link', ` aria-expanded="${!!now.items}"`) : '';
  const wait = p.waiting_n === 1 ? 'waits for an answer' : 'wait for an answer';
  const words = p.open_n ? `<b>${n0(p.open_n)}, worth ${money(p.open_cents)}</b>. These can be appealed, and ${d.against.kind === 'contract' ? 'some can be in the figure above too' : 'they are not part of the figure above'}.${p.waiting_n ? ` ${n0(p.waiting_n)} more ${wait}.` : ''}`
    : p.waiting_n ? `none to work now, ${n0(p.waiting_n)} ${wait}.` : 'none.';
  return `<p class="im-line">Short payments still open: ${words}${see}</p>${now.items ? imItems(d.items, now.allItems) : ''}`;
}
function imSpread(s, d){
  if(!s) return '';
  const words = s.flat != null ? `It pays a flat ${imPct(s.flat)} of Medicare's ${s.year ? esc(s.year) + ' ' : ''}fee.` : imPct(s.low) === imPct(s.high) ? `It pays ${imPct(s.low)} of Medicare's fee.`
    : `Its prices run from ${imPct(s.low)} to ${imPct(s.high)} of Medicare's fee, code by code.`;
  return `<p class="im-line">${words}</p>`;
}
const imService = r => `<td>${imWhoBtn(r, true)}</td><td>${esc(r.family)}</td><td>${imWhere(r)}</td><td>${imKind(r)}</td>`;
function imChanges(d){
  const cut = d.cut ? `<p class="im-text">An alert is open for this insurer: <a href="#alerts">${esc(d.cut.title)}</a>. The alert compares the last 60 days with the months before. This table compares two years.</p>` : '';
  const both = d.rows.filter(r => r.change != null).length, takes = 'That takes 20 payments in both years.';
  if(!both) return cut + `<p class="im-text">None of its prices can be compared with last year's. ${takes}</p>`;
  if(!d.changes.length) return cut + `<p class="im-text">No price that can be compared with last year's moved by 1% or more: ${n0(both)} of its ${plural(d.rows.length, 'code', 'codes')}. ${takes}</p>`;
  return cut + `<p class="im-text">${n0(both)} of its ${plural(d.rows.length, 'code', 'codes')} can be compared with last year's. ${takes}</p>` + imTable(['Code', 'Service', 'Where', 'Clinician', `#Price ${imYear(d, -1)}`, '#Price now', '#Change', "#Medicare's fee", `#Allowed, ${imTerm(d).n}`], d.changes.map(r => `<tr>${imService(r)}${imNum(imAt(r, d, money2(r.last_cents), -1))}${imNum(imAt(r, d, money2(r.price_cents)))}${imNum(imMoved(r.change))}${imNum(imMoved(r.medicare_change))}${imNum(money(r.allowed_cents))}</tr>`));
}
// (a contract can have fees for drugs too: their payments are checked like every other one)
const imApart = d => { const own = imOwnFee(d.apart); return `<p class="im-text">These are in the allowed amount above${imCompared(d) ? '. Where your contract has a fee for one, its payments are checked too: they are in the percent and in what was short'
    : ', but not in the percent or in what another price would bring'}. Drugs and skin substitutes are priced by the product, and radiation is counted apart.</p>${
  imTable(['Code', 'Service', 'Where', 'Clinician', '#Units', '#Allowed', '#Price now', ...own ? ['#Your contract'] : [], `#Medicare ${imYear(d, 0)}`], d.apart.map(r => `<tr>${imService(r)}${imNum(n0(r.units))}${imNum(money(r.allowed_cents))}${imNum(imPrice(r, d))}${own ? imNum(imFee(r)) : ''}${imNum(imAt(r, d, imCents(r.medicare_cents)))}</tr>`))}`; };
function imPlanHtml(im){
  const now = im.now, d = now.data, p = d.plan, names = d.payer_names.map(esc), last = names.pop();
  const paid = p.folded ? `${plural(p.folded, 'small plan', 'small plans')} together: each has too few patients to be shown alone.` : last ? `Paid under the ${names.length ? `names ${names.join(', ')} and ` : 'name '}${last}.` : '';
  const shares = d.shares_with.length ? `<details class="im-shares"><summary>Its price list is shared with ${plural(d.shares_with.length, 'other plan', 'other plans')}: see them</summary><ul>${d.shares_with.map(x => `<li>${imPlanLink(x)}</li>`).join('')}</ul></details>` : '';
  return imHead(p.name, `${paid} ${imPayments(d)}${imAbove(d)}`, d, p.negotiable !== 'no' && !p.fold ? imBtn('sheet', 'Meeting sheet', {plan: p.plan_id}, 'primary') : '') + shares + imNaming(p, now)
    + imFigures(d) + imShortOpen(d, now) + imSpread(d.spread, d) + imCodeRows(im) + (IM_ON_PLAN.map(f => f(d, now)).join('') || `<p class="im-text">${esc(IM_CONTRACT)}</p>`) + `<div class="im-folds">${
      d.questions.length ? imFold(now, 'questions', `Contract questions on its price list (${n0(d.questions.length)})`, `<p class="im-text">These add up every year on file.${imCompared(d) ? '' : ` The figure above is ${imTerm(d).year ? 'one year' : `for ${imTerm(d).n}`}.`}</p>${imItems(d.questions, now.allItems)}`) : ''}${
      d.apart.length ? imFold(now, 'apart', `Drugs, skin substitutes and radiation (kept apart, ${money(d.apart.reduce((n, r) => n + r.allowed_cents, 0))} of the ${money(p.year_allowed_cents)})`, imApart(d)) : ''}${
      imFold(now, 'changes', 'What changed since last year', imChanges(d))}${imHelp(now)}</div>`;
}

/* ------------------------------------------------------------------ one code at one plan: who is paid what, and where */
const imOffice = o => o === '' ? 'Office not known' : o;
// A clinician's prices against the plan's own, in words. Red only where detection itself calls it short
function imAgainst(r, d){
  const p = d.prices, own = r.clinician && p[r.clinician] != null ? p[r.clinician] : p.any, all = v => v != null && r.cells.every(c => !c || c.per_cents === v);
  if(!r.clinician && p.any == null) return all(p.physician) ? 'the physician price' : all(p.pa_np) ? 'the PA and NP price' : imNone;       // nothing tells which of the two it is held to
  if(own == null) return '<span class="muted">no price of the plan to compare with</span>';       // that year: too few payments, or no one amount
  const to = c => c.until ? c.price_cents : own, before = r.cells.every(c => !c || c.until) && r.cells.find(c => c);       // (none since the price moved: held to the one before)
  if(r.cells.every(c => !c || c.per_cents === to(c))) return before ? `the price before ${monthName(before.until)}` : own === p.pa_np ? 'the PA and NP price' : 'the same';
  return r.cells.map((c, i) => {
    if(!c || c.per_cents === to(c)) return '';
    const words = `${money2(Math.abs(to(c) - c.per_cents))} ${c.per_cents < to(c) ? 'under' : 'over'}${c.until ? ` the price before ${monthName(c.until)}` : ''} ${d.offices[i] === '' ? 'where the office is not known' : 'at ' + esc(d.offices[i])}`;
    return c.under_cents == null ? `<div>${words}</div>` : `<div><b class="im-bad">${words}</b> ${c.finding_id ? imBtn('item', 'Open the item', {id: c.finding_id}) : c.why ? `<span class="sub">${esc(c.why)}</span>` : ''}</div>`;
  }).join('');
}
// `w`: what was asked (a plan, a code, a year) and its answer: a view of its own, or open under the row `key` of the plan's table
function imWhoHtml(w){
  if(w.error) return `<div class="notice">${esc(w.error)}</div>`;
  if(!w.data) return '<div class="loading-line">Reading who is paid what</div>';
  const d = w.data, ask = {code: d.code, part: d.part, place: d.place, year: d.year};
  const lines = (cents, more, cls) => imBtn('lines', money2(cents), Object.assign({amount: cents}, more, ask), cls, ' title="See these lines"');
  const cell = (c, who, office) => c ? `${lines(c.per_cents, {who, office}, c.under_cents == null ? 'link' : 'link im-bad')} <span class="muted">(${n0(c.lines)}${c.lines < c.all_lines ? ` of ${n0(c.all_lines)}` : ''})</span>` : imNone;
  const way = [d.place === 'office' ? '' : imPlace(d), d.part ? IM_PARTS[d.part] : ''].filter(Boolean).join(', ');
  const months = a => a.from === a.to || a.from.slice(0, 4) !== a.to.slice(0, 4) ? imSpan(a) : `${imMonth(a.from)} to ${imMonth(a.to)}`;
  return `<div class="im-who"><div class="sec-head">${w.key ? `<h3>${esc(d.code)} at ${esc(d.name)}: who is paid what, and where</h3>` : ''}
      <label class="small">Year ${d.years.length > 1 ? `<select data-im="year">${d.years.map(y => imOption(y, y, y === d.year)).join('')}</select>` : esc(d.year)}</label></div>
    ${d.rows.length ? `${imTable(['Clinician', 'Type'].concat(d.offices.map(o => esc(imOffice(o))), "Against the plan's price"), d.rows.map(r => `<tr><td>${esc(r.name)}</td><td>${r.clinician ? imKind(r) : ''}</td>${r.cells.map((c, i) => `<td class="im-nw">${cell(c, r.who, d.offices[i])}</td>`).join('')}<td>${imAgainst(r, d)}</td></tr>`))}
    <p class="im-text">${way ? esc(way) + '. ' : ''}Each figure is what most of that clinician's lines there were allowed for one unit, with the number of lines.${d.moved_month ? ` The price moved in ${monthName(d.moved_month)}: a figure is of the lines since then, or of those before where a clinician has none since.` : ''} Press a figure to see the lines.</p>
    <p class="im-text">Amounts allowed: ${d.amounts.map(a => `${lines(a.per_cents)} on ${plural(a.lines, 'line', 'lines')}, ${months(a)}`).join('. ')}.</p>` : `<p class="im-text">No payment at full price is on file for ${esc(d.year)}.</p>`}
    <p class="im-text">${imBtn('code', `${esc(d.code)} at every insurer`, {code: d.code, part: d.part, place: d.place, clinician: w.clinician})}</p></div>`;
}

/* ------------------------------------------------------------------ the lines behind a price */
function imLinesHtml(im){
  const d = im.now.data, page = (words, n, ok) => imBtn('page', words, {page: n}, 'small', ok ? '' : ' disabled');
  const what = `${d.who == null ? 'Every clinician' : esc(d.who_name || d.who)}${d.office == null ? '' : d.office === '' ? ', office not known' : ` at ${esc(d.office)}`}${d.per_cents == null ? '' : `, allowed ${money2(d.per_cents)} for one unit`}: ${plural(d.lines, 'line', 'lines')}.`;
  return imHead(`${d.code} at ${d.name}, ${d.year}`, `${what}${d.archived ? ` ${plural(d.archived, 'of them is', 'of them are')} in the archive: counted here, not listed.` : ''}`, d)
    + `${d.rows.length ? imTable(['Service day', 'Clinician', 'Office', '#Units', '#Charge', '#Allowed', '#Paid', '#Patient', '<span class="sr-only">Claim</span>'],
      d.rows.map(r => `<tr class="im-go"><td>${r.service_date ? dayName(r.service_date) : imNone}</td><td>${esc(r.clinician) || imNone}</td><td>${esc(r.office) || imNone}</td>${imNum(n0(r.units))}${[r.charge_cents, r.allowed_cents, r.paid_cents, r.patient_cents].map(x => imNum(money2(x))).join('')}<td>${imBtn('claim', 'Open the claim', {bill: r.bill})}</td></tr>`), 'pvt im-lines')
      : `<p class="im-text">${d.archived ? 'All of them are in the archive.' : 'No line is on file for this.'}</p>`}
    ${d.pages > 1 ? `<div class="pager">${page('Previous', d.page - 1, d.page > 1)} Page ${n0(d.page)} of ${n0(d.pages)} ${page('Next', d.page + 1, d.page < d.pages)}</div>` : ''}`;
}

/* ------------------------------------------------------------------ one code at every insurer */
// (a row of several plans is their price list itself: its price is its own)
const imAtRow = r => r.plans.length > 1 && r.price_from === 'list' ? Object.assign({}, r, {price_from: 'plan'}) : r;
const imAtCols = d => [{k: 'name', h: 'Insurer and plan', text: true, v: r => r.name}, {k: 'price', h: 'Price now', low: true, v: imTold, f: r => imPrice(imAtRow(r), d)},
  {k: 'pct', h: "Of Medicare's fee", low: true, v: r => r.pct, f: r => imPct(r.pct)}, {k: 'units', h: `Units, ${imTerm(d).n}`, v: r => r.units, f: r => n0(r.units)},
  {k: 'last', h: 'A year ago', low: true, v: r => r.last_cents, f: r => imCents(r.last_cents)}];
const imNames = (plans, now) => { const of = plans[0].plan_id, many = imHowMany(of, plans, now);
  return `<span class="im-plans">${plans.slice(0, imCut(of, plans, now)).map(imPlanLink).join('')}${many ? `<span class="sub">${many}</span>` : ''}</span>`; };
function imCodeHtml(im){
  const now = im.now, d = now.data, cols = imAtCols(d), col = cols.find(c => c.k === now.sort.k) || cols[1], fees = d.medicare.map(m => `${money2(m.cents)} in ${esc(m.state)}`).join(', ');
  // how the practice bills the code: a box only where there is a choice
  const pick = (k, words, names, from) => { const all = [...new Set(from.map(c => c[k]))]; return all.length > 1 ? `<label class="small">${words} <select data-im="way" data-k="${k}">${all.map(x => imOption(x, names[x] || x, x === d[k])).join('')}</select></label>` : ''; };
  const picks = pick('part', 'Part', IM_PARTS, d.choices) + pick('place', 'Where', IM_PLACES, d.choices) + pick('clinician', 'Clinician', IM_CLINICIANS, d.choices.filter(c => c.place === d.place && c.part === d.part));
  const cell = (c, r) => `<td class="num im-wide">${c.f(r)}</td>`;
  const row = r => `<tr><td class="im-name">${r.plans.length === 1 ? imPlanLink(r.plans[0]) : `<b>${esc(r.name)}</b>${imNames(r.plans, now)}`}
      <div class="im-card"><div>${imPriceLine(imAtRow(r), d, r.pct == null ? '' : `${imPct(r.pct)} of Medicare's fee`)}</div><div>${plural(r.units, 'unit', 'units')}${r.last_cents == null ? '' : `, ${money2(r.last_cents)} a year ago`}</div></div></td>${
    r.price_from === 'differ' ? `<td class="num im-wide" colspan="2">${imPrice(r, d)}</td>${cell(cols[3], r)}${cell(cols[4], r)}` : cols.slice(1).map(c => cell(c, r)).join('')}</tr>`;
  return imHead(`${d.code} at every insurer`, `${esc(d.family)}. ${esc(imWay(d))}. ${fees ? `Medicare's published fee in ${imYear(d, 0)}: ${fees}.` : d.no_state ? "Medicare's fee depends on the state, and no payment of Medicare's shows yet which state an office is in." : 'No published Medicare fee is on file for this.'}`, d)
    + (d.rows.length ? `<div class="filters im-ctl${picks ? '' : ' im-ph'}">${picks}${imSortBox(cols, now.sort)}</div><div id="imRows"><div class="im-box"><table class="im-t">${imHeads(cols, now.sort)}<tbody>${imSorted(d.rows, col.v, now.sort.dir).map(row).join('')}</tbody></table></div></div>
      <p class="im-text">Plans on one price list share a row. A plan whose own payments show another price has its own.</p>` : `<p class="im-line">No insurer has paid you for ${esc(d.code)} billed this way.</p>`) + `<div class="im-folds">${imHelp(now)}</div>`;
}

/* ------------------------------------------------------------------ the meeting sheet: two halves, printed one at a time */
// What may be handed over is drawn from the answer's `hand` alone. A plan is never named by its number (#...): that can be
// an employer's group, and a price list's name is the software's own word
const IM_READ = 'How it was read: the usual allowed amount for one unit, first procedure of the day, on at least 20 payments each. Where plans are paid the same prices, their payments are read together.';
const imPaidUs = r => r.medicare_from === 'paid';       // (the insurer can look up a published fee, so the paper says where a figure is not one)
const imPlain = s => String(s).replace(/\s*#\S*/g, '');
const imPlainNames = p => [...new Set(p.plans.map(imPlain))];       // two plans told apart by their numbers alone read as one
const imPartName = (d, i) => {       // a few names are the heading; many stand under it in small text
  const names = imPlainNames(d.parts[i]), one = d.parts.length < 2, words = esc(names.join(', '));
  if(one && names.length < 2) return '';
  return names.length <= IM_FIRST ? `<h3>${one ? 'Plans: ' : `Price list ${i + 1} of ${d.parts.length}: `}${words}</h3>`
    : `<h3>${one ? '' : `Price list ${i + 1} of ${d.parts.length}: `}${n0(names.length)} plans</h3><p class="im-names">${words}</p>`;
};
function imHand(d){
  const t = imTerm(d), of = d.months ? `, paid ${imLongDay(d.months.from + '-01')} to ${imLongDay(d.months.to + '-01')}` : '';
  const heads = ['Code', 'Service', 'Where', 'Clinician', `#Units, ${t.n}`, '#Price now', `#Medicare ${imYear(d, 0)}`, '#Of Medicare', `#Medicare ${imYear(d, 1)}`, `#Price in ${imYear(d, -1)}`, '#Change'];
  const row = r => `<tr><td>${esc(r.code)}</td><td>${esc(r.family)}${r.plan ? `<span class="sub">${esc(imPlain(r.plan))} only</span>` : ''}</td><td>${imWhere(r)}</td><td>${imKind(r)}</td>${imNum(n0(r.units))}${
    imNum(imAt(r, d, `<b>${money2(r.price_cents)}</b>`))}${imNum(imAt(r, d, imCents(r.medicare_cents)) + (imPaidUs(r) ? '<span class="sub">what Medicare paid us</span>' : ''))}${imNum(imPct(r.pct))}${imNum(imAt(r, d, imCents(r.medicare_next_cents), 1))}${imNum(imAt(r, d, imCents(r.last_cents), -1))}${imNum(imMoved(r.change))}</tr>`;
  return `<div class="im-top"><b>${esc(d.practice || '')}</b><span>${imLongDay(d.printed, {day: 'numeric'})}</span></div><h2>What ${esc(imPlain(d.title))} pays us</h2>
    <p>From ${esc(d.insurer)}'s own remittances${of}.${d.patients == null ? '' : ` Patients seen: ${n0(d.patients)}.`}</p>${d.parts.map((p, i) => `${imPartName(d, i)}${imTable(heads, p.hand.rows.map(row), 'im-paper')}
    <p>The services listed: ${money(p.hand.allowed_cents)} allowed.${p.hand.pct == null ? '' : ` The prices now are ${imPct(p.hand.pct)} of Medicare's fee for the same services${p.hand.rows.some(imPaidUs) ? ', or of what Medicare paid us where a row says so' : ''}.`}</p>`).join('')}
    <p>${IM_READ}</p>`;
}
function imOwn(d){
  const t = imTerm(d), others = r => r.others_cents == null ? `<span class="muted">${r.others_n ? `only ${n0(r.others_n)} ${r.others_n === 1 ? 'has' : 'have'} a price` : 'none has a price'}</span>` : `${money2(r.others_cents)}<span class="sub">the middle of ${n0(r.others_n)}</span>`;
  const table = rows => imTable(['Code', 'Service', 'Where', 'Clinician', `#${t.col} at Medicare's fee`, '#Your other insurers pay'], rows.map(r => `<tr><td>${esc(r.code)}</td><td>${esc(r.family)}${r.plan ? `<span class="sub">${esc(r.plan)} only</span>` : ''}</td><td>${imWhere(r)}</td><td>${imKind(r)}</td>${imNum(imSigned(r.gain_cents))}${imNum(others(r))}</tr>`), 'im-paper');
  return d.parts.map((p, i) => { const o = p.own, at = o.at.filter(a => a.gain_cents != null); return `${imPartName(d, i)}
    ${o.top.length ? `<h3>Ask for these first: the codes worth the most</h3>${table(o.top)}` : `<p>${at.length ? "No code here pays under Medicare's fee." : `No gain is worked out for ${p.plans.length > 1 ? 'these plans' : 'this plan'}: the prices are not negotiated, or no published Medicare fee is on file for these codes.`}</p>`}
    ${at.length ? `<h3>What a percent of Medicare's fee would bring ${t.per}</h3><p>${at.map(a => `At ${imPct(a.pct)}: <b>${imSigned(a.gain_cents)}</b>`).join('. ')}.${at.some(a => a.at_charge_n) ? ' No code is counted at more than your own average charge for it.' : ''}</p>` : ''}
    ${o.above.length ? `<h3>Codes where it already pays more than Medicare</h3><p>If every price moved to Medicare's fee, these would go down.</p>${table(o.above)}` : ''}
    <h3>Short payments still open</h3><p>${o.open_n ? `${n0(o.open_n)}, worth ${money(o.open_cents)}. These can be appealed now, whatever the contract says.` : 'None.'}</p>`; }).join('');
}
function imSheetHtml(im){
  const d = im.now.data, head = `<div class="no-print">${imHead(`Meeting sheet: ${d.title}`, 'Two halves, printed one at a time, so that yours is never handed over by accident. A price that rests on fewer than 20 payments or 11 patients is left out.', d)}</div>`;
  if(!d.parts.length) return head + '<p class="im-line">No price here rests on enough payments to print.</p>';
  const half = (cls, title, buttons, body) => `<section class="panel act sheet im-sheet ${cls}"><div class="sec-head no-print"><h2>${title}</h2><span class="actions">${buttons}</span></div>${body}</section>`;
  return head + half('im-hand', 'To hand over', imBtn('csv', 'Download (CSV)') + imBtn('print', 'Print this half', {half: 'hand'}, 'primary'), imHand(d))
    + half('im-own', 'For you only: do not hand this over', imBtn('print', 'Print your half', {half: 'own'}, 'small'),       // on paper the first row is said again on every page (rw.css)
      `<div class="im-every"><div class="im-mark">For you only: ${esc(d.title)}, ${imLongDay(d.printed, {day: 'numeric'})}. Do not hand this over.</div><div>${imOwn(d)}</div></div>`);
}
// The half to hand over as a file for a spreadsheet, made here from the same answer. A cell of words that begins as a
// formula does gets an apostrophe in front, so that a spreadsheet shows it and never runs it
function imCsv(d){
  const text = x => { const s = (/^[=+\-@\t\r]/.test(x) ? "'" : '') + x; return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s; };
  const usd = c => c == null ? '' : (c / 100).toFixed(2), share = x => x == null ? '' : (100 * x).toFixed(2) + '%';
  const head = ['Plans', 'Code', 'Service', 'Part', 'Where', 'Clinician', `Units, ${imTerm(d).n}`, 'Price now', 'Price read in', 'Medicare that year', 'Medicare figure', 'Of Medicare', 'Medicare the year after', 'Price the year before', 'Change'];
  const rows = d.parts.flatMap(p => p.hand.rows.map(r => [...[r.plan ? imPlain(r.plan) : imPlainNames(p).join('; '), r.code, r.family, IM_PARTS[r.part] || r.part, imPlace(r), IM_CLINICIANS[r.clinician] || r.clinician].map(x => text(String(x))),
    Number(r.units), usd(r.price_cents), text(String(r.price_year)), usd(r.medicare_cents), r.medicare_cents == null ? '' : imPaidUs(r) ? 'what Medicare paid us' : 'published fee', share(r.pct), usd(r.medicare_next_cents), usd(r.last_cents), share(r.change)]));
  return [head.map(text)].concat(rows, [[], [text(IM_READ)]]).map(r => r.join(',')).join('\r\n') + '\r\n';
}
function imSave(d){
  const url = URL.createObjectURL(new Blob([imCsv(d)], {type: 'text/csv'})), a = document.createElement('a');
  a.href = url; a.download = `prices-${imPlain(d.title).toLowerCase().replace(/[^a-z0-9]+/g, '-')}-${d.printed}.csv`;
  document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 10000);
}
// Without this button's mark on the page (Ctrl P, too) only the half to hand over prints (rw.css)
function imPrint(half){
  const own = document.body.classList;
  own.toggle('im-print-own', half === 'own');
  window.addEventListener('afterprint', () => own.remove('im-print-own'), {once: true});
  window.print();
}

/* ------------------------------------------------------------------ the page: its head, its views, the way back */
const imCodeAsk = x => ({plan: x.plan, code: x.code, part: x.part, place: x.place});
// Every view by its name: html draws it, ask is what its address asks (of the view, and of the comparison for those that have one), name is what the
// button that goes back to it says, and cols its columns, for one whose rows sort. Its address is /api/insurers/ and its name; the list's has none
const IM_VIEWS = {
  list: {html: im => imListHtml(im), cols: d => imListCols(d), ask: (x, cmp) => Object.assign({show: x.show === 'negotiable' ? '' : x.show}, cmp), name: () => 'All insurers'},
  plan: {html: im => imPlanHtml(im), cols: d => imCodeCols(d), ask: (x, cmp) => Object.assign({plan: x.plan}, cmp), name: v => v.data ? v.data.plan.name : 'The plan'},
  code: {html: im => imCodeHtml(im), cols: d => imAtCols(d), ask: x => Object.assign({clinician: x.clinician}, imCodeAsk(x)), name: v => `${v.code} at every insurer`},
  who: {html: im => imHead(`${im.now.data.code} at ${im.now.data.name}: who is paid what, and where`, '', im.now.data) + imWhoHtml(im.now), ask: x => Object.assign({year: x.year}, imCodeAsk(x)), name: v => `${v.code}: who is paid what`},
  lines: {html: im => imLinesHtml(im), ask: x => Object.assign({year: x.year, amount: x.amount, who: x.who, office: x.office, page: x.page > 1 ? x.page : ''}, imCodeAsk(x)), name: v => `${v.code}: its lines`},
  sheet: {html: im => imSheetHtml(im), ask: x => ({plan: x.plan, insurer: x.insurer}), name: () => 'Meeting sheet', prints: true},
};
const imName = v => IM_VIEWS[v.view].name(v);
// `sub` and `action` come drawn, `title` as the server wrote it
function imHead(title, sub, d, action){
  const im = state.im, last = im.trail[im.trail.length - 1] || (im.now.view === 'list' ? null : imList()), at = d && d.built_at && !d.message && !last ? new Date(d.built_at) : null;
  return `${last ? `<div class="im-back">${imBtn('back', `‹ ${esc(imName(last))}`)}</div>` : ''}<div class="page-head"><div><h1 class="page-title" tabindex="-1">${esc(title)}</h1>${sub ? `<div class="page-sub">${sub}</div>` : ''}</div>${
    action ? `<div class="page-actions">${action}</div>` : at ? `<div class="page-actions"><span class="small muted">Figures of ${at.toLocaleDateString('en-US', {month: 'short', day: 'numeric'})}</span></div>` : ''}</div>${d && d.message ? `<div class="notice">${esc(d.message)}</div>` : ''}`;
}
function imHtml(im){
  const now = im.now, d = now.data;
  if(now.error) return `${imHead('Insurers')}<div class="notice">${esc(now.error)}</div>${imBtn('again', 'Try again', {}, 'small')}`;
  if(!d) return `${imHead('Insurers')}<div class="loading-line">Reading what your insurers pay</div>`;
  if(!d.ready && !IM_VIEWS[now.view].at) return `${imHead('Insurers')}<div class="empty"><p>${esc(d.message).replace('the Data tab', '<a href="#data">the Data tab</a>')}</p></div>${typeof rbUnder === 'function' ? rbUnder('nomap') : ''}`;
  return IM_VIEWS[now.view].html(im);
}
// The address a view asks. An office sent empty is the office not known; left out, it is every office
function imPath(im, x){
  if(IM_VIEWS[x.view].at) return IM_VIEWS[x.view].at;
  // ("one plan you pick" with none picked yet compares nothing: until then a view keeps the comparison with Medicare's fee)
  const c = im.cmp, kind = c.kind === 'plan' && !c.with ? 'medicare' : c.kind;
  const cmp = {against: kind === 'medicare' ? '' : kind, pct: kind === 'medicare' && c.pct !== 100 ? c.pct : '', with: kind === 'plan' ? c.with : ''}, ask = IM_VIEWS[x.view].ask(x, cmp);
  const q = [qs(ask), ask.office === '' ? 'office=' : ''].filter(Boolean).join('&');
  return '/api/insurers' + (x.view === 'list' ? '' : '/' + x.view) + (q ? '?' + q : '');
}
const imList = () => ({view: 'list', show: 'negotiable', find: '', sort: {k: 'allowed', dir: -1}});
async function insurersTab(v){           // called by render(): the page was opened, or the whole site is being drawn again
  Object.assign(v, {onclick: imClick, onchange: imChange, oninput: imInput, onsubmit: imSubmit, onkeydown: imKeydown});
  v.addEventListener('toggle', imToggle, true);        // toggle does not bubble: it is caught on its way down
  if(pvLocked() && !state.ownerKey){ state.im = null; pvUnlockForm(v); return; }
  const im = state.im = state.im || {now: imList(), trail: [], cmp: {kind: 'medicare', pct: 100, with: ''}, seq: 0};
  im.el = v;
  if(state.imAt){ Object.assign(im, {now: state.imAt, trail: []}); state.imAt = null; }        // opened at a view: #rates, a plan named on another page
  if(!im.trail.length) history.replaceState({im: 0}, '');        // marked as every step in is (imGo), so that the browser's Back finds this one too
  imDraw();                              // what is held already stays on the screen while it is asked again
  await imAsk();
}
// Asks for the view on the screen again, then for who is paid what under its open row: both can have changed since they were
// drawn (a short payment marked sent, another percent typed), and an answer the reader did not wait for was never kept
async function imAsk(){
  const im = state.im, now = im.now;
  await imLoad(now);
  if(state.im === im && im.now === now && now.open && !now.error) await imLoad(now.open);
}
// While a button of the mouse or a finger is down nothing is drawn under it: a button drawn anew in the middle of its press is
// not pressed. An answer that comes then waits until it is let go, or a second (a menu can swallow the letting go)
let imDown = null;
window.addEventListener('pointerdown', () => { let go; imDown = new Promise(done => { go = done; }); imDown.go = go; setTimeout(go, 1000); }, true);
for(const k of ['pointerup', 'pointercancel']) window.addEventListener(k, () => { if(imDown) setTimeout(imDown.go, 0); imDown = null; }, true);
// Asks for `x` (the view, or who is paid what under one of its rows) and draws the page with the answer
async function imLoad(x){
  const im = state.im, seq = im.seq = im.seq + 1, late = () => state.im !== im || seq !== im.seq;       // locked since, or a newer question asked
  im.el.classList.add('busy');
  let got = null, failed = '';
  try { got = await api(imPath(im, x)); }
  catch(e){
    if(late()) return;
    if(pvLocked() && [403, 429, 503].includes(e.status)){ const v = im.el; pvForget(); pvUnlockForm(v, e.message); return; }
    // the plan compared with is not on file any more (the figures were made again): held to Medicare's fee, and asked once more
    if([400, 404].includes(e.status) && ['list', 'plan'].includes(x.view) && im.cmp.kind === 'plan' && im.cmp.with){ im.cmp = {kind: 'medicare', pct: 100, with: ''}; return imLoad(x); }
    failed = e.status ? e.message : 'The site did not answer just now. Try again in a moment.';
    if(e.status === 404) im.trail.forEach(t => { t.data = null; });       // the figures were made again: the way back asks for the new ones
  }
  if(imDown) await imDown;
  if(late()) return;
  im.el.classList.remove('busy');
  x.error = failed; if(got) x.data = got;
  pvArmIdle();
  imDraw();
}
// What the reader stands on (a button, a box, the title), so that the same one has the focus after the page is drawn again
const imKey = el => !el || !el.closest ? '' : el.closest('.page-title') ? 'title' : (el = el.closest('[data-im], tr.row')) ? JSON.stringify(Object.assign({}, el.dataset)) : '';
function imFocus(v, key){
  const to = !key ? null : key === 'title' ? v.querySelector('.page-title') : [...v.querySelectorAll('[data-im], tr.row')].find(x => imKey(x) === key);
  if(to) to.focus({preventScroll: true});
  return to;
}
// Paper takes the meeting sheet alone. Any other view holds what may not leave the screen: a clinician's price, a code with
// few patients behind it, single claims. Ctrl P there gives this sentence, not an empty page
const IM_PAPER = '<p class="im-on-paper">What is on this screen can point at one clinician or at a few patients, so it does not print. To print prices, open a plan and press Meeting sheet.</p>';
function imDraw(){
  const im = state.im, v = im.el, on = document.activeElement, key = v.contains(on) ? imKey(on) : '', caret = key ? on.selectionStart : null;
  const d = im.now.data, keep = d && d.ready && !IM_VIEWS[im.now.view].prints;
  v.innerHTML = `<div class="secs im-page${keep ? ' no-print' : ''}">${imHtml(im)}</div>${keep ? IM_PAPER : ''}`;
  const to = imFocus(v, key);
  if(to && caret != null) to.setSelectionRange(caret, caret);        // a person typing in Find goes on typing where they were
}
// Into a view: the one left stays in the trail as it was. The browser's own Back (a phone's swipe) then goes back one view
// before it leaves the page: each step in is one entry of its history, marked with how deep it is; the address says only #insurers.
// `made`: the browser has made the entry already (an address typed: rbTyped)
function imGo(x, made){
  const im = state.im;
  Object.assign(im.now, {scroll: window.scrollY, stood: imKey(document.activeElement)});
  im.trail.push(im.now); im.now = x;
  if(!made){ history.replaceState({im: im.trail.length - 1}, ''); history.pushState(null, ''); }
  history.replaceState({im: im.trail.length}, '', '#insurers');
  imDraw(); window.scrollTo(0, 0); imFocus(im.el, 'title');
  return imLoad(x);
}
function imBack(depth){
  const im = state.im;
  while(im.trail.length > depth) im.now = im.trail.pop();
  im.seq++;                              // an answer still on its way was for the view just left
  imDraw(); window.scrollTo(0, im.now.scroll || 0); imFocus(im.el, im.now.stood);
  return imAsk();
}
// Pressed in the sidebar (index.html goTab), and by a link of another page, the page opens at its list; the browser's own Back opens it where
// it was. A page of another name opens it at a view (imOpen): nothing is behind that one but the list, which the way back makes (imTop)
function imHome(){
  const im = state.im, n = im ? im.trail.length : 0;
  state.imAt = null;
  if(!im) return;
  const first = n ? im.trail[0] : im.now;
  im.now = first.view === 'list' ? first : imList(); im.trail = [];
  if(n && state.tab === 'insurers' && history.state && history.state.im === n) history.go(-n);       // its steps leave the browser's Back too
}
window.addEventListener('click', e => { if(e.target.closest && e.target.closest('a[href="#insurers"]')) imHome(); }, true);
function imOpen(x){ state.imAt = x; state.tab = 'insurers'; location.hash = 'insurers'; render(); }
function imTop(){
  const im = state.im;
  im.now = imList(); im.seq++;
  imDraw(); window.scrollTo(0, 0); imFocus(im.el, 'title');
  return imAsk();
}
window.addEventListener('popstate', e => {
  const to = e.state && e.state.im, im = state.im;
  if(im && state.tab === 'insurers' && to != null && to < im.trail.length) imBack(to);
});

/* ------------------------------------------------------------------ what a press does */
// What a person changes on these pages: sent, and the view asked again. `held` keeps what is typed (imKept) and gets the sentence of a refusal
async function imSend(path, body, held){
  const im = state.im, now = im.now;
  held.said = '';
  try { await api('/api/insurers/' + path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)}); }
  catch(e){
    if(state.im !== im || im.now !== now) return false;
    held.said = e.status ? e.message : 'The site did not answer just now. Nothing was saved. Try again in a moment.';
    held.stands = e.code === 'changed' ? e.body.own_name : null;       // somebody else changed it since the form was opened
    imDraw();
    return false;
  }
  return state.im === im && im.now === now;       // else locked or left since: it is saved, and the page asks for it when it is opened
}
const imNameBox = () => { const box = state.im && state.im.el.querySelector('[data-im="ownname"]'); if(box) box.focus(); };
// a form's fields as they are typed, kept in `held` under their data-im: {name of the box: what is in it}
const imKept = (held, b) => { held[b.dataset.im] = b.type === 'checkbox' ? b.checked : b.value; };
const IM_CHANGES = {}, IM_INPUTS = {ownname: (b, now) => { now.naming.name = b.value; }}, IM_SUBMITS = {
  name: async now => {
    const form = now.naming;
    if(!await imSend('name', {plan: now.data.plan.plan_id, name: form.name, was: form.was}, form)){
      if(!state.im || state.im.now !== now) return;
      // the page shows the name that stands now, beside what was typed: a second press is over the name the person was told of
      if(form.stands != null){ form.was = form.stands; await imAsk(); }
      return imNameBox();
    }
    now.naming = null;
    await imAsk();
    if(state.im && state.im.now === now) imFocus(state.im.el, 'title');
  },
};
const IM_ACTS = {
  rename: (x, now) => { const own = now.data.plan.own_name || ''; now.naming = now.naming ? null : {name: own, was: own, said: ''}; imDraw(); imNameBox(); },
  plan: x => imGo({view: 'plan', plan: x.plan, sort: {k: 'gain', dir: -1}}),
  sheet: x => imGo({view: 'sheet', plan: x.plan, insurer: x.insurer}),
  code: x => imGo({view: 'code', code: x.code, part: x.part, place: x.place, clinician: x.clinician, sort: {k: 'price', dir: 1}}),
  // the lines behind a figure of the clinicians' table; the plan is that table's
  lines: (x, now) => imGo({view: 'lines', plan: (now.view === 'who' ? now : now.open).data.plan_id, code: x.code, part: x.part, place: x.place, year: x.year, amount: x.amount, who: x.who, office: x.office}),
  who: (x, now) => {       // under its row; on a phone, and from a fold, a view of its own
    const ask = {view: 'who', plan: now.data.plan.plan_id, code: x.code, part: x.part, place: x.place, clinician: x.clinician};
    if(x.own || imPhone()) return imGo(ask);
    const key = imRowKey(x);
    now.open = now.open && now.open.key === key ? null : Object.assign(ask, {key});
    imDraw();
    if(now.open) return imLoad(now.open);
  },
  back: () => { const n = state.im.trail.length; if(!n) return imTop(); if(history.state && history.state.im === n) history.back(); else imBack(n - 1); },
  sort: (x, now) => { now.sort = {k: x.k, dir: now.sort.k === x.k ? -now.sort.dir : imFirst(imColsOf(now).find(c => c.k === x.k))}; imDraw(); },
  all: (x, now) => { now.all = !now.all; imDraw(); },
  plans: (x, now) => { const w = now.wide || []; now.wide = w.includes(x.of) ? w.filter(of => of !== x.of) : w.concat(x.of); imDraw(); },
  items: (x, now) => { now.items = !now.items; imDraw(); },
  allitems: (x, now) => { now.allItems = true; imDraw(); },
  page: async (x, now) => { now.page = Number(x.page); await imLoad(now); if(state.im && state.im.now === now){ window.scrollTo(0, 0); imFocus(state.im.el, 'title'); } },       // the button pressed is not on the next page
  again: () => imAsk(),
  item: x => openDetail(x.id),
  claim: (x, now, b) => { state.detailFrom = b; openClaim(x.bill); },
  print: x => imPrint(x.half),
  csv: (x, now) => imSave(now.data),
};
function imClick(e){
  if(!state.im) return;
  pvArmIdle();                           // using the page counts as use
  const item = e.target.closest('tr.row[data-id]');
  if(item) return openDetail(item.dataset.id);
  let b = e.target.closest('[data-im]');
  if(!b){                                // anywhere on a row is its first button, but not at the end of marking its text
    const tr = e.target.closest('tr.im-go');
    b = tr && !String(window.getSelection() || '') ? tr.querySelector('[data-im]') : null;
  }
  if(b && b.tagName === 'BUTTON' && !b.disabled) return IM_ACTS[b.dataset.im](b.dataset, state.im.now, b);
}
function imChange(e){
  const im = state.im, b = e.target.closest('[data-im]');
  if(!im || !b) return;
  const now = im.now, k = b.dataset.im, x = b.value;
  if(IM_CHANGES[k]) return IM_CHANGES[k](b, now);
  if(k === 'against' || k === 'with' || k === 'pct'){
    const n = Math.round(Number(x)) || 100;
    if(k === 'pct') im.cmp.pct = Math.min(IM_PCT[1], Math.max(IM_PCT[0], n)); else im.cmp[k === 'with' ? 'with' : 'kind'] = x;
    if(im.cmp.kind === 'plan' && !im.cmp.with){ imDraw(); im.el.querySelector('[data-im="with"]').focus(); return; }        // no plan picked yet: the figures stay as they are
    return imLoad(now);
  }
  if(k === 'show'){ now.show = x; return imLoad(now); }
  if(k === 'sortby'){ now.sort = {k: x, dir: imFirst(imColsOf(now).find(c => c.k === x))}; return imDraw(); }
  if(k === 'year'){ const w = now.view === 'who' ? now : now.open; w.year = x; return imLoad(w); }
  if(k === 'way'){       // of the ways the practice bills it, the one nearest to what is shown
    const d = now.data, of = b.dataset.k, same = c => ['part', 'place', 'clinician'].filter(j => c[j] === d[j]).length;
    const to = d.choices.filter(c => c[of] === x).sort((a, c) => same(c) - same(a))[0];
    Object.assign(now, {part: to.part, place: to.place, clinician: to.clinician});
    return imLoad(now);
  }
}
function imInput(e){       // only the rows are drawn again, so that the box being typed in stays as it is
  const im = state.im;
  if(im && IM_INPUTS[e.target.dataset.im]) return IM_INPUTS[e.target.dataset.im](e.target, im.now);
  if(!im || e.target.dataset.im !== 'find') return;
  im.now.find = e.target.value;
  im.el.querySelector('#imRows').outerHTML = imListRows(im);
}
function imSubmit(e){
  if(!state.im) return;
  e.preventDefault();
  const now = state.im.now, form = e.target && e.target.dataset ? e.target.dataset.imform : '';
  if(form) return IM_SUBMITS[form](now, e.target);
  const code = now.find.trim().toUpperCase();
  if(!IM_CODE.test(code)) return;
  now.find = '';                         // the way back leads to the whole list
  return IM_ACTS.code({code});
}
function imKeydown(e){ const tr = e.key === 'Enter' && e.target.matches('tr.row[data-id]') ? e.target : null; if(tr) openDetail(tr.dataset.id); }
function imToggle(e){ const now = state.im && state.im.now, k = e.target.dataset.fold; if(now && k) (now.folds = now.folds || {})[k] = e.target.open; }
