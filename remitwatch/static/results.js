// RemitWatch Results tab: the money RemitWatch brings back (split by how strongly it can claim it), lift against similar
// unworked items, cost and return, the work done, what became of the open book, hours saved (an estimate), denials by month
// and the daily spot checks. Every number opens the exact list of items behind it, and an item opened from a list walks the
// list (Next, j and k) and comes back to it. Loaded after index.html's helpers (api, esc, money, money2, qs, state, render,
// openDetail); every name here starts with rs or RS_, and resultsTab(v) is the page. It never redraws the whole page for an
// answer or a save: the part that changed is drawn again in place.

// the scoreboard's figures open their own lists: lost to deadlines and given up are the year's, since Jan 1, 2026 (one
// definition of each on every page, GET /api/results/scoreboard)
const RS_KEY_OF = {recovered: 'returned:a', lost: 'lost:since', at_risk: 'at_risk', given_up: 'given_up:since', spot: 'spot'};
// the three groups of the money after the flag, named as results.BUCKET_LABELS names them (the tiles, "How this is counted",
// the CSV): only the first is RemitWatch's (the owner, 29 Nov 2026)
const RS_GROUP = {a: 'After work in RemitWatch', b: 'Missed by your systems, not worked in time', c: 'Flagged, not worked in time'};
const RS_NAME_KEY = 'rw:results:name';
const RS_PER = 50;

function rsPct(x){ return x == null ? '–' : Math.round(x * 100) + '%'; }
function rsNum(n){ return n == null ? '–' : Number(n || 0).toLocaleString(); }
function rsPl(n, one, many){ return `${rsNum(n)} ${Number(n) === 1 ? one : (many || one + 's')}`; }
// money to the cent (a 40-cent recovery is 40 cents, and rows add up to the figure they open); a large headline may round
// to whole dollars, with the exact amount on hover
function rsM(c){ return c == null ? '–' : (c < 0 ? '-' : '') + money2(Math.abs(c)); }
function rsBig(c){ return c == null ? '–' : (Math.abs(c) >= 10000 ? money(c) : rsM(c)); }
function rsName(){ try { return localStorage.getItem(RS_NAME_KEY) || ''; } catch(e){ return ''; } }
function rsSetName(v){ try { localStorage.setItem(RS_NAME_KEY, v || ''); } catch(e){} }
// the practice's own day (the browser's date), so the day's spot checks do not change in the evening when the server's
// UTC date does; times are shown in the browser's own time
// the practice's day (today.js siteDay, from the brief), the day the server keys the spot checks by; the browser's own
// day only before the brief has loaded (the server keeps the practice's day whatever the page sends)
function rsDay(){ if(typeof siteDay === 'function' && typeof state !== 'undefined' && state.brief && state.brief.today) return siteDay(); const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; }
function rsWhen(iso){ if(!iso) return ''; const d = new Date(iso); return isNaN(d) ? String(iso).slice(0, 16).replace('T', ' ') : d.toLocaleString(undefined, {dateStyle: 'medium', timeStyle: 'short'}); }
function rsDate(iso){ if(!iso) return ''; const d = new Date((typeof practiceDate === 'function' ? practiceDate(iso) : String(iso).slice(0, 10)) + 'T12:00:00'); return isNaN(d) ? String(iso) : d.toLocaleDateString(undefined, {month: 'short', day: 'numeric', year: 'numeric'}); }
function rsMonth(m){ const d = new Date(String(m).slice(0, 7) + '-15T12:00:00'); return isNaN(d) ? String(m) : d.toLocaleDateString(undefined, {month: 'long', year: 'numeric'}); }
function rsLink(key, text, title, note){ return `<a href="#" class="rs-open" data-key="${esc(key)}"${note ? ` data-note="${esc(note)}"` : ''}${title ? ` title="${esc(title)}"` : ''}>${text}</a>`; }
// the owner's password the page holds (typed in the Providers tab or here) rides along on this page's own loads and saves
function rsHeaders(extra){ const h = Object.assign({}, extra || {}); if(state.ownerKey) h['X-Owner-Password'] = state.ownerKey; return h; }
function rsLoad(){ return api('/api/results?' + qs({day: rsDay()}), {headers: rsHeaders()}); }
// every dollar figure says on hover where it comes from (the 835s, EMA's postings, a person's mark, or an estimate)
const RS_BASIS = {
  returned: 'Everything paid after RemitWatch first flagged the item, worked or not (only the part after work in RemitWatch counts as RemitWatch\'s): 835 remittances and EMA postings dated after the flag, plus money your own systems had missed; a person\'s Paid mark only where no payment record after the flag shows anything',
  'returned:a': '835 remittances and EMA postings after a person\'s work in RemitWatch on the same service, inside the payer\'s answer time for that work',
  'returned:b': 'Money your own systems missed: a second payer never billed (paid by that other payer), an 835 payment EMA never posted, a claim that never left EMA; no work in RemitWatch inside the payer\'s answer time: not counted as RemitWatch\'s',
  'returned:c': '835 remittances and EMA postings after the flag with no work recorded in RemitWatch inside the payer\'s answer time: not counted as RemitWatch\'s',
  taken_back: '835 reversals and EMA takebacks dated after the flag that later money has not paid back',
  lost: 'The items\' own dollars when they expired in Work now (the registry since the first run)',
  at_risk: 'Work now items whose filing date is in the next 14 days, at their dollars at stake',
  given_up: 'Every write-off standing now with no person\'s decision and no owner-approved policy, whenever EMA made it (service from 2025 on)',
  roi: 'Money recovered through RemitWatch (paid after work in RemitWatch) over the monthly costs the owner entered (an estimate of the return)',
  roi_cons: 'Estimate: the share of the money after work in RemitWatch that similar unworked items do not explain, over the costs',
  lift: '835 remittances and EMA postings on worked and unworked items of the same pattern',
  state: 'Items by state now, from the findings table',
  owner_work: "The owner's open questions now (Work now and Waiting): a contract question or a payment vendor's fees, settled once with the payer or the vendor, or a drug billed at a token charge that the practice may have bought. In none of the billers' figures",
  'owner_lost:since': "Since Jan 1, 2026: what the owner's contract questions lost when their claims' windows closed. In none of the billers' figures",
  'audit:listed': "The weekly self-audit's lines with money still to recover that an item in Work now or Waiting holds, at the audit's own dollars for each line (835 remittances and EMA's Production report)",
  'audit:gap': "The weekly self-audit's lines with money still to recover inside a window that no item in Work now or Waiting holds, at the audit's own dollars for each line",
  'audit:held': "The weekly self-audit's lines a person or the owner's policy decided (let go, accepted or marked paid): beside the figure, never in its share",
  'audit:unseen': "The weekly self-audit's lines nothing on file can judge yet: the answer was due after the newest files end, or the line's own item says it can't be checked. Beside the figure, never in its share; newer files settle them"};
function rsBasisOf(key){ const k = String(key || ''); return RS_BASIS[key] || (k.startsWith('state:') ? RS_BASIS.state : k.startsWith('lift:') ? RS_BASIS.lift : k.startsWith('audit:') ? (RS_BASIS[k.split(':').slice(0, 2).join(':')] || '') : ''); }
// a figure tile: it opens its list when it has one (a dash before the first run opens nothing; it says why on hover)
function rsTile(label, value, sub, key, cls, basis, exact, note){
  const t = [basis || rsBasisOf(key), exact != null ? 'Exactly ' + rsM(exact) : ''].filter(Boolean).join('. ');
  const open = key && value !== '–';
  const why = !open && key ? 'Worked out by the daily run: the first one after this update fills it.' : '';
  const hover = [why, t].filter(Boolean).join(' ');
  return `<div class="kpi rs-tile${cls ? ' ' + cls : ''}${open ? '' : ' rs-static'}"${open ? ` data-key="${esc(key)}" tabindex="0" role="button"` : ''}${note ? ` data-note="${esc(note)}"` : ''}${hover ? ` title="${esc(hover)}"` : ''}><div class="l">${label}</div><div class="v">${value}</div><div class="s">${sub || ''}</div></div>`;
}
async function rsSend(path, method, body){
  const r = await fetch(path, {method, headers: rsHeaders({'Content-Type': 'application/json', 'X-Requested-With': 'remitwatch'}), body: JSON.stringify(body || {})});
  let j = {}; try { j = await r.json(); } catch(e){}
  if(!r.ok){ const err = new Error((j && j.detail) || ('The server did not answer as expected (' + r.status + ').')); err.status = r.status; throw err; }
  return j;
}

// ---------------------------------------------------------------- the titles of the lists (plain words for every key)
function rsTitle(key){
  const d = state.rsData || {}, L = d.labels || {}, ST = L.states || {}, CL = L.closures || {}, WK = L.work || {}, SG = L.signals || {};
  const fixed = {returned: 'Paid after RemitWatch flagged the item, worked or not', 'returned:a': 'Recovered through RemitWatch: paid after work in RemitWatch',
    'returned:b': 'Money your own systems had missed, not worked in RemitWatch in time', 'returned:c': 'Paid after the flag with no work in RemitWatch in time', taken_back: 'Taken back after the flag',
    mark_taken_back: 'Marked Paid, but the payer took the payment back', lost: 'Expired while in Work now, since the first run', at_risk: 'At risk in the next 14 days',
    given_up: 'Write-offs nobody decided, standing now', 'given_up:recoverable': 'Write-offs nobody decided, still inside a window',
    'given_up:past': 'Write-offs nobody decided, past every window', book: 'The open book: every item that was ever in Work now or Waiting',
    'closed:any': 'The open book: closed', 'cant:any': 'The open book: cannot be checked', waiting_no_money: 'Worked, waiting, no money yet',
    denied_again: 'Worked and denied again', 'lift:worked': 'Worked items', 'lift:worked:paid': 'Worked items that brought money',
    'lift:unworked': 'Similar items nobody worked', 'lift:unworked:paid': 'Similar items nobody worked that brought money',
    'lift:z': 'Similar items with no work (the comparison behind "may have come back anyway")', 'lift:z:paid': 'Similar items with no work that were paid',
    'work:any': 'Items with work recorded in RemitWatch', 'work:let_go': 'Let go with a reason', 'work:policy': 'Accepted by the owner\'s policy or a hide rule',
    'hours:investigate': 'Items RemitWatch proved settled or closed by itself', 'hours:packet': 'Items with an appeal packet built',
    'hours:fax': 'Items with a fax sent and followed up by RemitWatch', 'hours:duplicate': 'Items that carry repeat listings folded into them',
    owner_work: 'Contract questions for the owner, open now', 'owner_lost:since': "Contract questions for the owner: what their windows took since Jan 1, 2026"};
  if(fixed[key]) return fixed[key];
  const [a, b, ...rest] = String(key).split(':'), c = rest.join(':');
  if(a === 'mistake') return rsMistakeTitle(b, c);
  if(a === 'audit'){
    // money on the table (rsTableHtml): the row's own name and the day of the self-audit that counted it
    const T = (d.table && d.table.latest) || {}, row = (T.rows || []).find(r => r.key === c), label = row ? row.label : 'Money on the table';
    const when = T.today ? `, by the self-audit of ${rsDate(T.today)}` : '';
    return b === 'gap' ? `${label} with no item${when}` : b === 'held' ? `${label}: a person decided${when}`
      : b === 'unseen' ? `${label}: cannot be judged until newer files come${when}` : `${label} on the lists${when}`;
  }
  if(a === 'state') return `Items now in ${ST[b] || b}`;
  if(a === 'closed') return `The open book, closed: ${CL[b] || b}`;
  if(a === 'cant') return `Cannot be checked: ${b}${c ? ':' + c : ''}`;
  if(a === 'book' && b === 'open') return `The open book, still open: ${ST[c] || 'still listed, no state yet'}`;
  if(a === 'work' && b === 'person') return `Work by ${c}`;
  if(a === 'work') return `Work done: ${WK[b] || b}`;
  if(a === 'denial_fix') return 'The item where the fix was recorded';
  if(a === 'returned' && b === 'week'){
    const w = (state.rsWeeks || {})[c];
    return `Paid after the flag in the week of ${rsDate(c)}` + (w && w.frozen ? ` (as frozen${w.frozen_at ? ' on ' + rsDate(w.frozen_at) : ''})` : '');
  }
  if(a === 'returned' && b === 'week_now') return `Paid after the flag in the week of ${rsDate(c)}, as read today`;
  if(a === 'returned' && b === 'month') return `Paid after the flag in ${rsMonth(c)}`;
  if(a === 'returned' && b === 'a_month') return `Recovered through RemitWatch in ${rsMonth(c)}`;
  if(a === 'returned' && b === 'payer') return `Paid after the flag by ${c}`;
  if(a === 'returned' && b === 'signal') return `Paid after the flag on ${SG[c] || c}`;
  if(a === 'returned' && b === 'action') return c === 'found' ? 'Money your own systems had missed, not worked in RemitWatch in time' : c === 'none' ? 'Paid with no work in RemitWatch in time' : `Recovered after ${(WK[c] || c).toLowerCase()}`;
  if(a === 'returned' && b === 'person') return `Recovered after work by ${c}`;
  // the scoreboard's columns from Jan 1, 2026: a week's own list (as frozen, or as read today) and the Since line's
  const since = (state.rsScore && state.rsScore.since && state.rsScore.since.label) || 'Since Jan 1, 2026';
  const COL = {worked: 'Items worked', back: 'Money back', lost: 'Lost to deadlines', given_up: 'Given up without a decision',
    returned: 'Money back after RemitWatch flagged it'};
  if(COL[a] && b === 'since') return `${COL[a]}, ${since.charAt(0).toLowerCase() + since.slice(1)}`;
  if(COL[a] && b === 'week_now') return `${COL[a]} in the week of ${rsDate(c)}, as read today`;
  if(COL[a] && b === 'week'){
    const w = (state.rsWeeks || {})[c];
    return `${COL[a]} in the week of ${rsDate(c)}` + (w && w.frozen && !w.from_files ? ` (as frozen${w.frozen_at ? ' on ' + rsDate(w.frozen_at) : ''})`
      : w && w.from_files ? ', worked out from the files' : '');
  }
  return 'Items';
}

// ---------------------------------------------------------------- the list behind a number
// It opens over the page with the keyboard inside it (Tab stays in the window), closes on Escape, Back or ✕ and gives
// the focus back to the figure that opened it. Opening an item makes the panel walk the list (its Next, j and k), and
// closing the panel opens the list again at the same page with the item's row in focus.
function rsListOpen(){ return $('#modal').classList.contains('open') && $('#modalBox').dataset.rs === '1'; }
function rsCloseList(back){ if(!rsListOpen()) return; $('#modal').classList.remove('open'); $('#modalBox').dataset.rs = ''; if(back !== false) rsFocusBack(); }
function rsFocusBack(){ const o = state.rsOpener; state.rsOpener = null; if(o && o.isConnected) o.focus(); }
function rsWatch(){
  if(state.rsWatching) return;
  state.rsWatching = true;
  // the list's window was closed some other way (Escape, a click outside): the focus goes back to the figure
  new MutationObserver(() => { if(!$('#modal').classList.contains('open') && $('#modalBox').dataset.rs === '1'){ $('#modalBox').dataset.rs = ''; if(!state.rsToItem) rsFocusBack(); } })
    .observe($('#modal'), {attributes: true, attributeFilter: ['class']});
  // the item's panel: remember the item it shows; when it closes, the list it came from opens again where it was
  const dr = $('#drawer');
  new MutationObserver(() => {
    if(dr.classList.contains('open')){ if(state.detailId) state.rsLast = state.detailId; return; }
    const L = state.rsList;
    if(!L || !L.waiting || state.tab !== 'results' || rsListOpen()) return;
    L.waiting = false;
    const page = (L.pageOf && state.rsLast && L.pageOf[state.rsLast] != null) ? L.pageOf[state.rsLast] : L.page;
    rsOpenList(L.key, L.title, page, L.note, state.rsLast);
  }).observe(dr, {attributes: true, attributeFilter: ['class'], childList: true});
  // Back (or any change of address) closes the list: it belongs to the page it was opened on
  window.addEventListener('hashchange', () => { if(rsListOpen()) rsCloseList(false); if(state.rsList) state.rsList.waiting = false; });
  // Tab stays inside the list's window while it is open
  $('#modal').addEventListener('keydown', e => {
    if(e.key !== 'Tab' || !rsListOpen()) return;
    const f = [...$('#modalBox').querySelectorAll('a[href], button:not([disabled]), input, select, [tabindex="0"]')].filter(x => x.offsetParent !== null);
    if(!f.length) return;
    const i = f.indexOf(document.activeElement);
    if(e.shiftKey && i <= 0){ e.preventDefault(); f[f.length - 1].focus(); }
    else if(!e.shiftKey && i === f.length - 1){ e.preventDefault(); f[0].focus(); }
  });
}
async function rsOpenList(key, title, page, note, focusId){
  rsWatch();
  page = page || 0;
  // the figure that opened the list gets the focus back when it closes (a list opened again after an item keeps the first one)
  if(!focusId && !rsListOpen() && document.activeElement && !document.activeElement.closest('#modal') && !document.activeElement.closest('#drawer')) state.rsOpener = document.activeElement;
  const box = $('#modalBox'); box.dataset.rs = '1'; $('#modal').classList.add('open');
  box.innerHTML = '<div class="muted">loading…</div>';
  let r;
  try { r = await api('/api/results/list?' + qs({key, page, per: RS_PER})); }
  catch(e){ box.innerHTML = `<div class="dr-head" style="display:flex;justify-content:space-between;gap:8px"><h2 style="margin:0">${esc(title || 'Items')}</h2><button id="rsClose" aria-label="Close">✕</button></div><div class="note">${esc(e.message)}</div>`;
    box.querySelector('#rsClose').onclick = () => rsCloseList(); box.querySelector('#rsClose').focus(); return; }
  const pages = Math.max(1, Math.ceil(r.total / r.per));
  const rows = r.items.map(it => {
    // the groups' own names are long: they wrap inside the number column (which keeps its figures on one line), so a phone
    // still shows the dollars beside each item
    const split = it.returned != null ? `<div class="small muted rs-split">${['a','b','c'].filter(b => it[b]).map(b => (RS_GROUP[b] + ' ' + rsM(it[b]))).join(' · ')}${it.taken_back ? ' · taken back ' + rsM(it.taken_back) : ''}</div>` : '';
    const why = (it.events || []).filter(e => e.rule).slice(0, 2).map(e => `<div class="small">${esc(e.rule)}</div>`).join('');
    // a self-audit gap is a line, not an item: it opens the item RemitWatch set aside when there is one, and its "why"
    // says how RemitWatch holds it
    const where = it.listed ? `<a href="#" class="rs-item" data-id="${esc(it.finding_id)}">${esc(it.label || it.signal || 'Item')}</a>`
      : it.gap ? esc(it.label || 'A line') : `${esc(it.label || it.signal || 'Item')} <span class="chip">no longer listed</span>`;
    const st = (state.rsData && state.rsData.labels && state.rsData.labels.states[it.work_state]) || it.work_state || '';
    return `<tr><td>${where}<div class="small muted">${esc(it.payer_group || '')}${it.procedure_code ? ' · ' + esc(it.procedure_code) : ''}${typeof skinTagHtml === 'function' && it.skin_kind ? ' ' + skinTagHtml(it) : ''}${it.service_date ? ' · ' + esc(it.service_date) : ''}${it.claim_id ? ' · claim ' + esc(it.claim_id) : ''}</div>${why}</td>
      <td class="small">${esc(st)}${it.first_flagged ? `<div class="muted">flagged ${esc(rsDate(it.first_flagged))}</div>` : ''}</td>
      <td class="num">${it.sized === false ? '' : it.cents ? rsM(it.cents) : (it.shortfall_cents ? `<span class="muted">${rsM(it.shortfall_cents)}</span>` : '')}${split}${it.returned == null && it.expected_value_cents != null ? `<div class="small muted" title="${esc(it.recovery_basis || 'Its dollars times its pattern\'s recovery rate')}">likely ${rsM(it.expected_value_cents)}</div>` : ''}</td></tr>`;
  }).join('');
  box.innerHTML = `<div class="dr-head" style="display:flex;justify-content:space-between;gap:8px;align-items:baseline"><h2 style="margin:0">${esc(title || 'Items')}</h2><button id="rsClose" aria-label="Close">✕</button></div>
    ${note ? `<div class="note">${esc(note)}</div>` : ''}
    <div class="note">${rsPl(r.total, 'item')}. Open an item to see its story and why RemitWatch counts it; Next in its panel goes down this list. <a href="/api/results/list.csv?${qs({key})}">Download as CSV</a></div>
    ${r.total ? `<div class="scroll"><table><thead><tr><th>Item</th><th>State</th><th class="num">Dollars</th></tr></thead><tbody>${rows}</tbody></table></div>` : '<div class="muted">No items.</div>'}
    ${pages > 1 ? `<div class="pager"><button id="rsPrev" ${page ? '' : 'disabled'}>Previous</button><span>Page ${page + 1} of ${pages}</span><button id="rsNext" ${page + 1 < pages ? '' : 'disabled'}>Next</button></div>` : ''}`;
  box.querySelector('#rsClose').onclick = () => rsCloseList();
  const prev = box.querySelector('#rsPrev'), next = box.querySelector('#rsNext');
  if(prev) prev.onclick = () => rsOpenList(key, title, page - 1, note);
  if(next) next.onclick = () => rsOpenList(key, title, page + 1, note);
  const listed = r.items.filter(it => it.listed).map(it => it.finding_id);
  box.querySelectorAll('.rs-item').forEach(a => a.onclick = e => { e.preventDefault(); rsWalk(key, title, page, note, listed, r.total, a.dataset.id); });
  const target = focusId && box.querySelector(`.rs-item[data-id="${CSS.escape(focusId)}"]`);
  (target || box.querySelector('#rsClose')).focus();
}
// the panel walks the list: this page's items, and the next pages fetched as Next reaches the end
function rsWalk(key, title, page, note, ids, total, id){
  const pageOf = {}; ids.forEach(x => { pageOf[x] = page; });
  const L = state.rsList = {key, title, page, note, pageOf, next: page + 1, waiting: true};
  state.worklist = ids.slice(); state.wlTotal = total; state.wlKey = 'results:' + key;
  state.wlNext = async () => {
    if(state.wlKey !== 'results:' + key || state.rsList !== L) return 0;
    const more = await api('/api/results/list?' + qs({key, page: L.next, per: RS_PER}));
    const seen = new Set(state.worklist || []);
    const fresh = more.items.filter(it => it.listed && !seen.has(it.finding_id)).map(it => it.finding_id);
    fresh.forEach(x => { L.pageOf[x] = L.next; });
    L.next += 1;
    state.worklist = (state.worklist || []).concat(fresh);
    return fresh.length;
  };
  state.rsToItem = true;
  rsCloseList(false);
  state.rsToItem = false;
  openDetail(id);
}

// ---------------------------------------------------------------- sections
function rsMoneyHtml(d){
  const m = d.money;
  if(!m) return `<div class="panel" id="rs-money"><h2>Recovered through RemitWatch</h2><div class="note">${esc(d.note || 'The figures are being worked out. This page fills them in by itself.')}</div></div>`;
  // RemitWatch claims only the money paid after someone worked the item in it (the owner, 29 Nov 2026: "RemitWatch hasn't
  // saved us any money because nothing has been worked on the platform yet"); what came back with no work there is said
  // apart and never added to it
  // an item can hold money of both groups: counted once (bc_items; figures stored before it add the two)
  const other = (m.b_cents || 0) + (m.c_cents || 0), otherN = m.bc_items != null ? m.bc_items : (m.b_items || 0) + (m.c_items || 0);
  const said = !m.returned_cents ? 'Nothing has come back on flagged items yet.'
    : `${m.a_cents ? '' : 'Nothing has been paid yet after work in RemitWatch, inside the payer\'s answer time. '}${other ? `${rsLink('returned', rsM(m.returned_cents), RS_BASIS.returned)} in all was paid on flagged items after the flag; ${rsM(other)} of it on ${rsPl(otherN, 'item')} came back with no work in RemitWatch inside the payer's answer time, so it is not counted as RemitWatch's.` : ''}`;
  return `<div class="panel" id="rs-money">
    <div class="panel-head"><h2>Recovered through RemitWatch</h2><span class="small muted">since ${esc(rsDate(m.first_flag) || 'the first flag')}</span></div>
    <div class="rs-top">${rsLink('returned:a', `<span class="rs-big">${rsBig(m.a_cents)}</span>`, RS_BASIS['returned:a'] + '. Exactly ' + rsM(m.a_cents))}
      <span class="muted">on ${rsPl(m.a_items, 'item')}, paid after someone worked them in RemitWatch</span></div>
    <div class="note">${said}</div>
    <div class="grid kpis">
      ${rsTile(RS_GROUP.a, rsBig(m.a_cents), rsPl(m.a_items, 'item') + ' paid inside the payer\'s answer time after the work: counted', 'returned:a', '', '', m.a_cents)}
      ${rsTile(RS_GROUP.b, rsBig(m.b_cents), rsPl(m.b_items, 'item') + '; not counted as RemitWatch\'s', 'returned:b', '', '', m.b_cents)}
      ${rsTile(RS_GROUP.c, rsBig(m.c_cents), rsPl(m.c_items, 'item') + '; no work in RemitWatch inside the payer\'s answer time: not counted as RemitWatch\'s', 'returned:c', '', '', m.c_cents)}
      ${m.taken_back_cents ? rsTile('Taken back after the flag', rsBig(m.taken_back_cents), rsPl(m.taken_back_items, 'item') + ' not paid back since', 'taken_back', '', '', m.taken_back_cents) : ''}
    </div>
    ${m.above_flagged_cents ? `<div class="small mt-2">${rsLink('above_flagged', rsPl(m.above_flagged_items, 'item'))} paid ${rsM(m.above_flagged_cents)} more than the amount flagged: counted above. Each item's own Paid amount stops at the amount flagged.</div>` : ''}
    ${m.mark_taken_back_items ? `<div class="small mt-2">${rsLink('mark_taken_back', rsPl(m.mark_taken_back_items, 'item'))} marked Paid by a person, but the payer took the payment back: not counted.</div>` : ''}
    <details class="small mt-2"><summary>How this is counted</summary>
      <p>RemitWatch counts as its own only the money paid after someone worked the item in RemitWatch. The three groups below are every dollar a payer paid on an item's line after RemitWatch first flagged the item, plus money the practice's own systems had missed. Money paid before the flag never counts, and money the payer paid before the flag and took back after it is paid back first by any later payment: only what comes beyond it counts. One payment counts once, on the earliest item of its line.</p>
      <p><b>${RS_GROUP.a}</b>: paid after a fax, a claim or appeal marked Sent, a call or portal check, or a bill to the patient or second payer recorded in RemitWatch on the same service, and inside that payer's usual answer time (marking a payment posted in EMA is bookkeeping, never this work). <b>${RS_GROUP.b}</b>: money from a second payer nobody had billed, an 835 payment EMA never posted, a claim that never left EMA, with no work in RemitWatch inside the payer's answer time. <b>${RS_GROUP.c}</b>: everything else paid after the flag, with no work in RemitWatch or paid after the payer's answer time. A payment the payer later took back is not counted, and money the payer took back and paid again is counted in the group it was first counted in (a payer reprocessing a claim after the work never makes money it had paid before the work RemitWatch's). A refund, fee or unposted-payment item marked Paid never counts.</p>
      ${m.median_days_work_to_money != null ? `<p>From the work to the money: ${Math.round(m.median_days_work_to_money)} days at the middle.</p>` : ''}
    </details></div>`;
}

// the owner's open questions (a contract question, a payment vendor's fees: results.owner_work_figure, the line the weekly
// email gives them), once, beside the four figures and in none of them, with what their windows took since Jan 1, 2026
function rsOwnerHtml(o){
  if(!o || !(o.n || o.lost_cents)) return '';
  const lost = o.lost_cents ? ` Since Jan 1, 2026, ${rsLink(o.lost_key || 'owner_lost:since', rsM(o.lost_cents), RS_BASIS['owner_lost:since'])} of their money passed its filing windows (${rsPl(o.lost_n, 'item')}).` : '';
  return `<div class="note mt-2" id="rs-owner" title="${esc(o.basis || '')}"><b>${esc(o.label || 'Contract questions for the owner')}: ${o.n ? rsLink(o.key || 'owner_work', rsNum(o.n), RS_BASIS.owner_work) : '0'}, ${rsM(o.cents)}</b>. In none of the four figures above: no biller can appeal them; the owner settles each once with the payer or the vendor.${lost}</div>`;
}
// the money the owner's skin substitute policy lets go (results.skin_policy_figure, the figure Today and the weekly summary
// show): apart from the four figures above, never in given up or lost, by payer and reason with what is still inside a window
function rsSkinHtml(k){
  if(!k || !(k.n || k.other_written_off_cents)) return '';
  const top = (k.by_payer || []).slice(0, 3).map(p => `${esc(p.payer_group)} ${rsM(p.cents)}`).join(', ');
  const why = (k.by_reason || []).slice(0, 3).map(r => `${esc(r.reason ? 'reason ' + r.reason : 'no reason given')}${r.text ? ' (' + esc(r.text) + ')' : ''} ${rsM(r.cents)}`).join(', ');
  // written off in EMA while the policy was in force, on items it does not hold: the policy's money too, never given up
  const other = k.other_written_off_cents ? ` EMA also wrote off ${rsM(k.other_written_off_cents)} on ${rsPl(k.other_written_off_n, 'item')} it does not hold while it was in force: let go by the policy too, not in given up.` : '';
  const held = k.n ? `<b>Let go by the owner's policy: skin substitutes, ${rsM(k.cents)} on ${rsPl(k.n, 'item')}</b>, ${rsM(k.recoverable_cents)} of it still inside a window. The owner decided on Nov 28, 2026 not to pursue them: they are in none of the four figures above. By payer: ${top}. By reason: ${why}.`
    : "<b>Let go by the owner's policy: skin substitutes.</b> No item is set aside now.";
  return `<div class="note mt-2" id="rs-skin" title="${esc(k.basis || '')}">${held}${other}</div>`;
}
// what the owner's rule for a code from every payer lets go (results.owner_rule_figure, the figure Today and the weekly
// summary show): an owner-approved policy, on its own line, in none of the four figures above
function rsOwnerRuleHtml(k){
  if(!k || !(k.n || k.parts_n)) return '';
  const top = (k.by_payer || []).slice(0, 3).map(p => `${esc(p.payer_group)} ${rsM(p.cents)}`).join(', ');
  return `<div class="note mt-2" id="rs-owner-rule"><b>${esc(k.words || '')}</b> The owner decided these are not pursued: they are in none of the four figures above.${top ? ` By payer: ${top}.` : ''}</div>`;
}
// The Since line: each column's total from Jan 1, 2026 (the owner's decision of 29 Nov 2026), as read today, every figure
// opening the list behind it and saying on hover what it counts (GET /api/results/scoreboard, its 'since')
function rsSinceHtml(s){
  const y = s && s.since; if(!y) return '';
  const b = y.basis || {}, k = y.keys || {};
  const fig = (label, value, sub, hover, tone) => `<div class="rs-fig${tone ? ' is-' + tone : ''}" title="${esc(hover || '')}"><span class="rs-fig-l">${esc(label)}</span><span class="rs-fig-v">${value}</span><span class="rs-fig-s">${sub}</span></div>`;
  const link = (key, text, hover) => rsLink(key, text, hover);
  const part = y.returned_cents == null ? 'the part after RemitWatch flagged it: worked out by the first run'
    : `${y.returned_cents ? link(k.returned || 'returned:since', rsM(y.returned_cents), b.returned) : rsM(0)} of it after RemitWatch flagged it`;
  return `<div class="mt-2" id="rsSince"><div class="small"><b>${esc(y.label || 'Since Jan 1, 2026')}</b> <span class="muted">every week below, as read today</span></div>
    <div class="rs-figs">
      ${fig('Items worked', y.worked_n ? link(k.worked || 'worked:since', rsNum(y.worked_n), b.worked) : '0', 'a person worked each one; the least that was done', b.worked)}
      ${fig('Money back', y.back_cents ? link(k.back || 'back:since', money(y.back_cents), b.back) : rsM(0), part, b.back)}
      ${fig('Lost to deadlines', y.lost_cents ? link(k.lost || 'lost:since', money(y.lost_cents), b.lost) : rsM(0), rsPl(y.lost_n, 'item') + ', windows closed, nobody decided', b.lost, y.lost_cents ? 'bad' : '')}
      ${fig('Given up, no decision', y.given_up_cents ? link(k.given_up || 'given_up:since', money(y.given_up_cents), b.given_up) : rsM(0), rsPl(y.given_up_n, 'item') + ', written off, nobody decided', b.given_up, y.given_up_cents ? 'bad' : '')}
    </div></div>`;
}
function rsScoreHtml(s){
  if(!s) return '<div class="panel" id="rs-score"><h2>Week by week</h2><div class="note">The week by week figures could not be read just now. Reload the page in a minute.</div></div>';
  // every week since Jan 1, 2026, newest first (the current week on top), in a box that scrolls
  const w = (s.weeks || []).slice().reverse();
  state.rsWeeks = {}; (s.weeks || []).forEach(x => { state.rsWeeks[x.week] = x; });
  const gu = s.given_up_check ? `<div class="small muted mt-1">A cross-check: the self-check counts ${rsM(s.given_up_check.cents)} on ${rsPl(s.given_up_check.n, 'item')} by its own rule (every write-off standing now, whenever EMA made it, any kind of item).</div>` : '';
  const cell = (r) => {
    const frozen = r.frozen ? ` title="${esc('Frozen' + (r.frozen_at ? ' on ' + rsDate(r.frozen_at) : '') + ': this figure never changes')}"` : '';
    const main = r.after_flag_cents ? `<span${frozen}>${rsLink('returned:week:' + r.week, rsM(r.after_flag_cents))}</span>` : rsM(0);
    const why = r.older_rules ? 'This week\'s money as read today, under the counting rules in use now: the week was frozen under earlier rules, so the two can differ with nothing new since'
      : 'This week\'s money as read today: money dated in it that came or was taken back after it was frozen';
    const now = r.now_cents != null ? ` <span class="small muted">(now ${r.now_cents ? rsLink('returned:week_now:' + r.week, rsM(r.now_cents), why) : rsM(0)})</span>` : '';
    return main + now;
  };
  const sb = (s.since && s.since.basis) || {}, from = s.scoreboard_from || '2026-01-01';
  // a week's words: a frozen week says nothing (its figures never change), a week that ended before the first run is worked
  // out from the files, a settled week no run has frozen yet freezes at the next run, a newer one is still moving; the week
  // holding Jan 1 counts from Jan 1 on
  const weekWords = r => (r.week < from ? ` <span class="small muted">from ${esc(rsShort(from))}</span>` : '')
    + (r.from_files ? ' <span class="small muted" title="This week ended before RemitWatch\'s first run: nothing was measured while it went, so it is worked out from the files each time it is read">worked out from the files</span>'
      : r.frozen ? '' : r.settled ? ' <span class="small muted" title="This week ended more than two weeks ago and no analysis has run since: the next one freezes it, and its figures never change after that">freezes at the next run</span>'
      : ' <span class="small muted">still moving</span>');
  // today's reading beside a frozen figure where something moved since, opening its own list
  const nowOf = (r, k, col, fmt) => r.now && r.now[k] != null ? ` <span class="small muted">(now ${r.now[k] ? rsLink(col + ':week_now:' + r.week, fmt(r.now[k]), r.older_rules ? 'As read today, under the counting rules in use now (the week was frozen under earlier rules)' : 'As read today') : fmt(0)})</span>` : '';
  return `<div class="panel" id="rs-score"><h2>Week by week</h2>
    <div class="grid kpis">
      ${rsTile('Recovered through RemitWatch', s.recovered_cents == null ? '–' : rsBig(s.recovered_cents), s.counts.recovered == null ? 'after the first run' : rsPl(s.counts.recovered, 'item') + ' paid after work in RemitWatch', (s.keys && s.keys.recovered) || RS_KEY_OF.recovered, '', (s.basis && s.basis.recovered) || RS_BASIS['returned:a'], s.recovered_cents)}
      ${rsTile('Lost to deadlines', s.lost_cents == null ? '–' : rsBig(s.lost_cents), (s.counts.lost == null ? '' : rsPl(s.counts.lost, 'item') + ', ') + 'since Jan 1, 2026', (s.keys && s.keys.lost) || 'lost:since', '', (s.basis && s.basis.lost) || '', s.lost_cents)}
      ${rsTile('At risk in 14 days', rsBig(s.at_risk_cents), rsPl(s.counts.at_risk, 'item') + ' in Work now' + (s.at_risk_expected_cents != null ? `; about ${rsM(s.at_risk_expected_cents)} likely to come back if worked` : ''), 'at_risk', '', s.at_risk_expected_cents != null ? RS_BASIS.at_risk + '. Likely: ' + ((s.basis && s.basis.at_risk_expected) || '') : '', s.at_risk_cents)}
      ${rsTile('Given up without a decision', s.given_up_cents == null ? '–' : rsBig(s.given_up_cents), (s.counts.given_up == null ? '' : rsPl(s.counts.given_up, 'item') + ', ') + 'since Jan 1, 2026', (s.keys && s.keys.given_up) || 'given_up:since', '', (s.basis && s.basis.given_up) || '', s.given_up_cents)}
    </div>${gu}${rsOwnerHtml(s.owner_work)}${rsSkinHtml(s.skin_policy)}${rsOwnerRuleHtml(s.owner_rule)}${rsSinceHtml(s)}
    <div class="rs-chart mt-2" id="rsChart" hidden></div>
    ${w.length ? `<div class="scroll rs-weeks"><table><thead><tr><th>Week of</th><th class="num" title="${esc(sb.worked || '')}">Worked</th><th class="num" title="${esc(sb.back || '')}">Money back</th><th class="num" title="${esc(sb.lost || '')}">Lost</th><th class="num">At risk</th><th class="num" title="${esc('Given up: ' + (s.given_up_weeks || ''))}">Given up</th></tr></thead><tbody>
      ${w.map(r => `<tr><td>${esc(rsDate(r.week))}${weekWords(r)}</td><td class="num">${r.worked_n ? rsLink('worked:week:' + r.week, rsNum(r.worked_n)) : '0'}${nowOf(r, 'worked_n', 'worked', rsNum)}</td>
        <td class="num">${r.back_cents ? rsLink('back:week:' + r.week, rsM(r.back_cents)) : rsM(0)}${nowOf(r, 'back_cents', 'back', rsM)}${r.after_flag_cents || r.now_cents ? `<div class="small muted">after flag ${cell(r)}</div>` : ''}</td>
        <td class="num">${r.lost_cents ? rsLink('lost:week:' + r.week, rsM(r.lost_cents)) : rsM(0)}${nowOf(r, 'lost_cents', 'lost', rsM)}</td><td class="num">${r.at_risk_cents == null ? '–' : rsM(r.at_risk_cents)}</td>
        <td class="num">${r.given_up_cents ? rsLink('given_up:week:' + r.week, rsM(r.given_up_cents)) : rsM(0)}${nowOf(r, 'given_up_cents', 'given_up', rsM)}</td></tr>`).join('')}
    </tbody></table></div>` : ''}
    <div class="note">Every week since Jan 1, 2026, newest first. Weeks freeze two weeks after they end, so a trend never changes after the fact: a frozen week opens the items it counted, with today's reading beside it where something moved since. A week that ended before RemitWatch's first run is worked out from the files each time; newer weeks say "still moving" until they freeze, and one that should have frozen while no analysis ran says "freezes at the next run". Worked counts each item once a week; EMA's A/R keeps only the newest note of a line, so it is the least that was done.</div></div>`;
}

function rsLiftHtml(d){
  const l = d.lift; if(!l) return '';
  const enough = l.enough;
  return `<div class="panel" id="rs-lift"><h2>Did the work make the difference?</h2>
    <div class="grid kpis">
      ${rsTile('Worked items paid', rsPct(l.worked.rate), `${rsNum(l.worked.paid)} of ${rsPl(l.worked.n, 'item')}`, 'lift:worked:paid')}
      ${rsTile('Similar unworked items paid', rsPct(l.unworked.rate), `${rsNum(l.unworked.paid)} of ${rsPl(l.unworked.n, 'item')}`, 'lift:unworked:paid')}
      ${rsTile('Money the work added', enough ? rsM(l.incremental_cents) : 'not enough cases yet', `worked items brought ${rsM(l.worked.returned_cents)}; the unworked rate predicts ${rsM(l.predicted_cents)} (an estimate)`, 'lift:worked', '', '', null,
        `These are the worked items: together they brought ${rsM(l.worked.returned_cents)}. Similar items nobody worked were paid at a rate that predicts ${rsM(l.predicted_cents)} of it; the difference, ${rsM(l.incremental_cents)}, is what the work added (an estimate).`)}
    </div>
    <div class="note">${enough ? esc(l.basis) : 'Not enough cases yet: these rates need 20 worked and 20 unworked items. ' + esc(l.basis)} An item counts as worked only by work done before its money came.</div></div>`;
}

function rsRoiHtml(d){
  const r = d.roi; if(!r) return '<div id="rs-roi"></div>';
  const cons = r.enough ? (r.roi_conservative == null ? '–' : r.roi_conservative + '×') : 'not enough cases yet';
  const head = r.costs_set ? `<div class="grid kpis">
      ${rsTile('Return on cost', r.roi == null ? '–' : r.roi + '×', `${rsBig(r.returned_cents)} recovered through RemitWatch for ${rsBig(r.cost_cents)} spent`, 'returned:a', '', RS_BASIS.roi)}
      ${rsTile('Return counting only what the work added', cons, r.enough ? `counting only what the work added: ${rsM(r.conservative_cents)}` : 'needs 20 worked and 20 unworked items', r.enough ? 'returned:a' : '', '', RS_BASIS.roi_cons, null,
        `This list is the money after RemitWatch work. The return counting only what the work added keeps ${Math.round((r.factor || 0) * 100)}% of it (the share similar unworked items do not explain) and divides by the costs.`)}
    </div>` : `<div class="note">Enter what RemitWatch costs each month (below, under Costs) to see the return on it.</div>`;
  const added = x => x.roi_conservative == null ? '–' : x.roi_conservative + '×';
  const rows = (r.months || []).slice(-12).reverse().map(x => `<tr><td>${esc(rsMonth(x.month))}<div class="small muted rs-narrow">${rsNum(x.fax_pages)} pages, ${rsNum(x.ai_calls)} AI calls${r.enough ? '; only what the work added: ' + added(x) : ''}</div></td><td class="num">${x.returned_cents ? rsLink('returned:a_month:' + x.month, rsM(x.returned_cents)) : rsM(0)}</td><td class="num">${rsM(x.cost_cents)}</td><td class="num">${x.roi == null ? '–' : x.roi + '×'}</td><td class="num rs-wide">${added(x)}</td><td class="num small rs-wide">${rsNum(x.fax_pages)} pages, ${rsNum(x.ai_calls)} AI calls</td></tr>`).join('');
  return `<div class="panel" id="rs-roi"><h2>Cost and return</h2>${head}
    ${rows ? `<div class="scroll"><table><thead><tr><th>Month</th><th class="num">Recovered through RemitWatch</th><th class="num">Cost</th><th class="num">Return</th><th class="num rs-wide">Only what the work added</th><th class="num rs-wide">Counted by the app</th></tr></thead><tbody>${rows}</tbody></table></div>` : ''}
    <div class="note">${esc(r.basis)}</div></div>`;
}

function rsWorkHtml(d){
  const w = d.work; if(!w) return '';
  const kinds = (w.kinds || []).map(k => `<tr><td>${esc(k.label)}</td><td class="num">${rsLink('work:' + k.key, rsNum(k.items))}</td><td class="num">${rsNum(k.n)}</td></tr>`).join('');
  const people = (w.people || []).slice(0, 12).map(p => `<tr><td>${esc(p.key)}</td><td class="num">${rsLink('work:person:' + p.key, rsNum(p.items))}</td><td class="num">${rsNum(p.n)}</td></tr>`).join('');
  const costs = (d.settings && d.settings.values && d.settings.values.costs) || {};
  const faxCost = Math.round((w.fax_pages || 0) * (costs.fax_page || 0) * 100);
  return `<div class="panel" id="rs-work"><h2>Work done in RemitWatch</h2>
    <div class="grid two"><div><table><thead><tr><th>Kind of work</th><th class="num">Items</th><th class="num">Times</th></tr></thead><tbody>${kinds || '<tr><td colspan="3" class="muted">No work recorded yet.</td></tr>'}</tbody></table>
      <div class="small mt-2">Faxes sent: ${rsNum(w.faxes_sent)} (${rsNum(w.fax_pages)} pages${faxCost ? ', ' + rsM(faxCost) : ''}).
      Let go with a reason: ${rsLink('work:let_go', rsNum(w.let_go))}. Accepted by the owner's policy or a hide rule: ${rsLink('work:policy', rsNum(w.policy))}.</div></div>
    <div><table><thead><tr><th>Who</th><th class="num">Items</th><th class="num">Times</th></tr></thead><tbody>${people || '<tr><td colspan="3" class="muted">No one yet.</td></tr>'}</tbody></table></div></div></div>`;
}

function rsStatesHtml(d){
  const st = (d.live || {}).states || {}, L = (d.labels && d.labels.states) || {}, ow = (d.live || {}).owner_work;
  // Work now and Waiting are the billers' items: the owner's open questions are one tile of their own, so each item is in one tile
  return Object.keys(L).map(k => rsTile(esc(L[k]), rsNum((st[k] || {}).n), rsM((st[k] || {}).cents), 'state:' + k)).join('')
    + (ow && ow.n ? rsTile('Contract questions for the owner', rsNum(ow.n), rsM(ow.cents), 'owner_work') : '');
}
function rsOutcomesHtml(d){
  const o = d.outcomes;
  const now = `<div class="small muted mt-3">Every item by its state right now (all items, not only the open book):</div><div class="grid kpis">${rsStatesHtml(d)}</div>`;
  if(!o) return `<div class="panel" id="rs-book"><h2>The items by state</h2>${now}</div>`;
  const since = d.first_run ? ` since the first run on ${esc(rsDate(d.first_run))}` : '';
  const open = (o.open_by || []).map(c => `<tr><td>${esc(c.label)}</td><td class="num">${rsLink('book:open:' + c.key, rsNum(c.n))}</td></tr>`).join('');
  const closed = (o.closed_by || []).map(c => `<tr><td>${esc(c.label)}</td><td class="num">${rsLink('closed:' + c.key, rsNum(c.n))}</td><td class="num">${rsPct(c.rate)}</td></tr>`).join('');
  const cant = (o.cant_by || []).map(c => `<tr><td>${esc(c.key)}</td><td class="num">${rsLink('cant:' + c.key, rsNum(c.n))}</td></tr>`).join('');
  const wins = (o.win_by_kind || []).map(k => `<tr><td>${esc(k.label)}</td><td class="num">${rsNum(k.won)}</td><td class="num">${rsNum(k.lost)}</td><td class="num">${rsPct(k.rate)}</td></tr>`).join('');
  return `<div class="panel" id="rs-book"><h2>The open book</h2>
    <div class="note">Every item that was ever in Work now or Waiting${since}: ${rsLink('book', rsNum(o.book))}. Still open, closed and cannot be checked add up to it.</div>
    <div class="grid two mt-2"><div>
      <div><b>Still open</b> (${rsNum(o.still_open)}):</div>
      <table><tbody>${open || '<tr><td class="muted">None.</td></tr>'}</tbody></table>
      <div class="mt-2"><b>${rsPct(o.closed_rate)}</b> closed${since} (${rsLink('closed:any', rsNum(o.closed))}):</div>
      <table><tbody>${closed || '<tr><td class="muted">None yet.</td></tr>'}</tbody></table>
      <div class="mt-2"><b>${rsPct(o.cant_rate)}</b> cannot be checked (${rsLink('cant:any', rsNum(o.cant_check))}), because:</div>
      <table><tbody>${cant || '<tr><td class="muted">None.</td></tr>'}</tbody></table></div>
    <div>
      <div>Worked and waiting with no money yet: ${rsLink('waiting_no_money', rsNum(o.waiting_no_money))} (${rsPct(o.waiting_no_money_rate)} of ${rsPl(o.worked, 'worked item')}${o.waiting_median_days != null ? `; ${Math.round(o.waiting_median_days)} days since the work, at the middle` : ''}).</div>
      <div class="mt-1">Worked and denied again: ${rsLink('denied_again', rsNum(o.denied_again))} (${rsPct(o.denied_again_rate)}).</div>
      ${wins ? `<table class="mt-2"><thead><tr><th>Kind of work</th><th class="num">Won</th><th class="num">Denied again</th><th class="num">Win rate</th></tr></thead><tbody>${wins}</tbody></table>` : ''}
    </div></div>${now}</div>`;
}

function rsUnlockHtml(d, what){
  if(d.owner_open || !d.owner_locked) return '';
  return `<form class="rs-unlock filters mt-2"><span class="small">The owner sets the ${what}. Owner:</span> <input type="password" autocomplete="one-time-code" data-1p-ignore data-lpignore="true" aria-label="owner's password" placeholder="owner's password" style="width:12em"> <button class="primary">Open</button> <span class="small sev-medium rs-unlock-msg" role="alert"></span></form>`;
}
function rsHoursHtml(d){
  const h = d.hours; if(!h) return '<div id="rs-hours"></div>';
  const can = d.owner_open;
  const rows = h.rows.map(r => {
    const count = r.n == null ? '–' : (r.items != null && r.items !== r.n ? `${rsNum(r.n)} on ${rsLink('hours:' + r.key, rsPl(r.items, 'item'))}` : rsLink('hours:' + r.key, rsNum(r.n)));
    return `<tr><td>${esc(r.label)}<div class="small muted rs-narrow">${r.hours == null ? '' : rsNum(r.hours) + ' hours'}</div></td><td class="num">${count}</td>
      <td class="num">${can ? `<input type="number" min="0" max="600" step="1" class="rs-min" data-k="${esc(r.key)}" value="${esc(r.minutes)}" style="width:5em" aria-label="${esc(((d.labels || {}).minutes || {})[r.key] || 'Minutes')}">` : esc(r.minutes)}</td><td class="num rs-wide">${r.hours == null ? '–' : rsNum(r.hours)}</td></tr>`;
  }).join('');
  return `<div class="panel" id="rs-hours"><h2>Hours saved: ${h.hours == null ? '–' : rsNum(h.hours)} <span class="small muted">(an estimate)</span></h2>
    <div class="scroll"><table><thead><tr><th>What RemitWatch did</th><th class="num">How many</th><th class="num">Minutes each</th><th class="num rs-wide">Hours</th></tr></thead><tbody>${rows}
    <tr><td><b>Total</b></td><td></td><td></td><td class="num rs-wide"><b>${h.hours == null ? '–' : rsNum(h.hours)}</b></td></tr></tbody></table></div>
    ${h.hours == null ? '<div class="note">Worked out by the daily run: the first one after this update fills these counts.</div>' : ''}
    <div class="note">Each thing counts at the minutes in force when it happened: a changed figure prices what happens from then on, and the earlier figures stay in the history.</div>
    ${can ? '<div class="actions mt-2"><button class="primary" id="rsSaveMin">Save minutes</button><span class="small muted rs-msg" id="rsMinMsg" role="status"></span></div>'
      : (rsUnlockHtml(d, 'minutes') || '<div class="note">The owner sets the minutes.</div>')}</div>`;
}

function rsDenialsHtml(d){
  const x = d.denials; if(!x || !(x.months || []).length) return '';
  const months = x.months.slice(-12).reverse().map(m => `<tr><td>${esc(rsMonth(m.month))}</td><td class="num">${rsPct(m.line_rate)}</td><td class="num">${rsNum(m.denied)} of ${rsNum(m.answered)}</td><td class="num">${rsPct(m.dollar_rate)}</td></tr>`).join('');
  const groups = (x.by_group || []).slice(0, 10).map(g => {
    const last = (g.months || []).slice(-6).map(m => rsPct(m.line_rate)).join(' · ');
    return `<tr><td>${esc(g.key)}</td><td class="num">${rsPct(g.line_rate)}</td><td class="small">${esc(last)}</td></tr>`; }).join('');
  const reasons = r => (r || []).map(z => `<li>${esc(z.reason)} ${esc(z.meaning ? '(' + z.meaning.slice(0, 80) + ')' : '')}: ${rsNum(z.before)} to ${rsNum(z.recent)} lines</li>`).join('');
  const marks = (x.markers || []).map((mk, i) => `<li>${esc(rsDate(mk.date))}: ${esc(mk.kind)} fix for ${esc(mk.payer_group || 'a payer')} (${rsLink('denial_fix:' + i, 'the item')}). Denied before: ${rsPct(mk.before.line_rate)}; after: ${rsPct(mk.after.line_rate)}.</li>`).join('');
  return `<div class="panel" id="rs-denials"><h2>Denials, month by month</h2><div class="note">${esc(x.definition || '')}</div>
    <div class="grid two"><div class="scroll"><table><thead><tr><th>Month</th><th class="num">Lines denied</th><th class="num">Lines</th><th class="num">Dollars denied</th></tr></thead><tbody>${months}</tbody></table></div>
    <div class="scroll"><table><thead><tr><th>Payer group</th><th class="num">Denied</th><th>Last six months</th></tr></thead><tbody>${groups}</tbody></table></div></div>
    <div class="grid two mt-2"><div><b>Rising reasons</b> (last 90 days against the 90 before)<ul class="small">${reasons(x.reasons && x.reasons.rising) || '<li class="muted">None.</li>'}</ul></div>
    <div><b>Falling reasons</b><ul class="small">${reasons(x.reasons && x.reasons.falling) || '<li class="muted">None.</li>'}</ul></div></div>
    ${marks ? `<div><b>Fixes recorded</b><ul class="small">${marks}</ul></div>` : '<div class="note">When someone records a credentialing, authorization or coding fix on an item, it shows here with the rate before and after.</div>'}
    <div class="small"><a href="#" id="rsClin">Denials by clinician</a> (the owner's password, when one is set)</div><div id="rsClinBox"></div></div>`;
}

function rsSpotChip(p, reasons){
  return p.answer ? `<span class="chip">${p.answer === 'agree' ? 'Agreed' : 'Disagreed: ' + esc(reasons[p.reason] || p.reason || '')}</span> <span class="small muted">${esc(p.who || '')}</span>` : '';
}
function rsSpotSummaryHtml(s){
  s = s || {};
  const strata = (s.by_stratum || []).map(r => `<tr><td>${esc(r.label)}</td><td class="num">${rsPct(r.rate)}</td><td class="num">${rsNum(r.agree)} of ${rsNum(r.n)}</td></tr>`).join('');
  const weeks = (s.by_week || []).slice(-8).reverse().map(r => `<tr><td>${esc(rsDate(r.key))}</td><td class="num">${rsPct(r.rate)}</td><td class="num">${rsNum(r.agree)} of ${rsNum(r.n)}</td></tr>`).join('');
  const L = ((state.rsData || {}).labels || {}).signals || {};
  const dis = (s.disagreements || []).slice(-10).reverse().map(x => `<li>${esc(rsDate(x.day))}: <a href="#" class="rs-item" data-id="${esc(x.finding_id)}">${esc(L[x.signal] || x.signal || 'item')}</a>, ${esc(x.reason_label || x.reason || '')}${x.note ? ': ' + esc(x.note) : ''}</li>`).join('');
  return `<div class="grid two mt-3"><div><b>${rsPct(s.rate)}</b> agreement (${rsNum(s.agree)} of ${rsNum(s.answered)} answered)
      <table><thead><tr><th>Picked from</th><th class="num">Agreed</th><th class="num">Checks</th></tr></thead><tbody>${strata || '<tr><td colspan="3" class="muted">No answers yet.</td></tr>'}</tbody></table></div>
    <div><table><thead><tr><th>Week of</th><th class="num">Agreed</th><th class="num">Checks</th></tr></thead><tbody>${weeks || '<tr><td colspan="3" class="muted">No answers yet.</td></tr>'}</tbody></table></div></div>
    ${dis ? `<div class="mt-2"><b>Recent disagreements</b> (each goes to the people who fix the rules)<ul class="small">${dis}</ul></div>` : ''}`;
}
function rsSpotHtml(d){
  const sp = d.spot || {}, reasons = sp.reasons || {};
  const L = (d.labels && d.labels.signals) || {};
  const items = (sp.today || []).map(p => `<div class="change rs-spot" data-id="${esc(p.finding_id)}" data-day="${esc(p.day || d.day || d.today)}"><div>
      <a href="#" class="rs-item" data-id="${esc(p.finding_id)}">${esc(L[p.signal] || p.signal || 'Item')}</a>
      <div class="small muted">${esc((sp.strata || {})[p.stratum] || p.stratum)} · ${esc(p.payer_group || '')} · ${rsM(p.cents)}</div>
      ${p.basis ? `<div class="small">${esc(p.basis)}</div>` : ''} <span class="rs-done">${rsSpotChip(p, reasons)}</span>
      <div class="rs-dis" hidden><select class="rs-reason" aria-label="What is wrong"><option value="">Pick what is wrong</option>${Object.entries(reasons).map(([k, v]) => `<option value="${esc(k)}">${esc(v)}</option>`).join('')}</select>
        <input class="rs-note" maxlength="500" placeholder="What did you find? (optional)" style="width:min(100%,22em)"> <button class="rs-send" disabled>Save</button></div>
      <div class="small sev-high rs-err" role="alert"></div></div>
      <div class="actions"${p.answer ? ' hidden' : ''}><button class="rs-agree">Agree</button><button class="rs-disagree">Disagree</button></div></div>`).join('');
  return `<div class="panel" id="rs-spot"><div class="panel-head"><h2>Spot checks</h2><span class="small muted">check each against EMA and the payer, then say if RemitWatch is right</span></div>
    ${sp.error ? `<div class="warnbox">${esc(sp.error)}</div>` : ''}
    <div class="small" style="margin-bottom:6px"><label>Your name <input id="rsWho" maxlength="80" value="${esc(rsName())}" placeholder="optional" style="width:12em"></label></div>
    ${items || '<div class="muted">No item to check today.</div>'}
    <div id="rsSpotSummary">${rsSpotSummaryHtml(sp.summary)}</div></div>`;
}

function rsCostsHtml(d){
  const s = d.settings || {}, v = (s.values || {}).costs || {}, labels = d.cost_labels || {};
  const can = d.owner_open;
  const rows = Object.keys(labels).map(k => `<tr><td>${esc(labels[k])}</td><td class="num">${can ? `$<input type="number" min="0" step="0.01" class="rs-cost" data-k="${esc(k)}" value="${esc(v[k])}" style="width:7em" aria-label="${esc(labels[k])}">` : '$' + esc(v[k])}</td></tr>`).join('');
  const hist = (s.history || []).slice(-8).reverse().map(h => `<li>${esc(rsWhen(h.at))} by ${esc(h.by || 'someone')}</li>`).join('');
  return `<div class="panel" id="rs-costs"><h2>Costs</h2>
    <table><tbody>${rows}</tbody></table>
    ${can ? '<div class="actions mt-2"><button class="primary" id="rsSaveCost">Save costs</button><span class="small muted" id="rsCostMsg" role="status"></span></div>'
      : (rsUnlockHtml(d, 'costs') || '<div class="note">The owner sets the costs.</div>')}
    ${hist ? `<details class="small"><summary>Earlier versions</summary><ul>${hist}</ul></details>` : ''}</div>`;
}

// ---------------------------------------------------------------- the page
// the page's own look lives in rw.css (section 23, "Results"); nothing is injected any more
function rsStyle(){ const el = document.getElementById('rsStyle'); if(el) el.remove(); }

// ---------------------------------------------------------------- the manager's Summary (CRITIQUE_biller change 10)
// The phone's first screen for the owner: this week's four scoreboard figures, what only the manager can settle, and who
// did what today. The figures are the scoreboard's own (GET /api/results/scoreboard, its current week and its live at
// risk), so each one has the same definition here, on the board under it and on Today.
function rsShort(iso){ const d = new Date(String(iso || '').slice(0, 10) + 'T12:00:00'); if(isNaN(d)) return '';
  const now = new Date(); return d.toLocaleDateString('en-US', d.getFullYear() === now.getFullYear() ? {month: 'short', day: 'numeric'} : {month: 'short', day: 'numeric', year: 'numeric'}); }
function rsSumHtml(){
  return `<section class="rs-sum" id="rsSummary" aria-labelledby="rsSumH"><div class="sec-head"><h2 id="rsSumH">This week</h2><span class="sec-sub" id="rsSumWeek"></span></div>
    <div class="rs-figs" id="rsSumFigs"></div><div class="rs-sum-grid"><div id="rsNeeds"></div><div id="rsTeam" hidden></div></div></section>`;
}
function rsSumFigsHtml(s){
  const ws = (s && s.weeks) || [], cw = ws.find(w => w.week === (s && s.this_week)) || ws[ws.length - 1];
  if(!s || !cw) return '<p class="muted">This week\'s figures could not be read just now. Reload the page in a minute.</p>';
  const b = s.basis || {}, c = s.counts || {};
  const fig = (label, cents, key, tone, sub, hover) => {
    const body = `<span class="rs-fig-l">${label}</span><span class="rs-fig-v">${cents == null ? '–' : money(cents)}</span><span class="rs-fig-s">${sub}</span>`;
    const cls = 'rs-fig' + (cents && tone ? ' is-' + tone : '');
    return key && cents ? `<a href="#" class="${cls} rs-open" data-key="${esc(key)}" title="${esc(hover)}">${body}</a>` : `<div class="${cls}" title="${esc(hover)}">${body}</div>`; };
  return fig('Back', cw.after_flag_cents, 'returned:week:' + cw.week, '', 'came back after flagging', RS_BASIS.returned)
    + fig('Lost to deadlines', cw.lost_cents, 'lost:week:' + cw.week, 'bad', 'windows closed, unworked', b.lost || '')
    + fig('At risk in 14 days', s.at_risk_cents, 'at_risk', 'warn', c.at_risk == null ? 'windows closing soon' : rsPl(c.at_risk, 'item') + ' to work', b.at_risk || '')
    + fig('Given up, no decision', cw.given_up_cents, '', 'bad', 'written off, nobody decided', (b.given_up || '') + (s.given_up_weeks ? ' This week: ' + s.given_up_weeks + '.' : ''));
}
// what only the manager can settle: write-off patterns nobody decided, money given up with no decision, a late feed,
// payers with letters to send and no fax number. Each line opens the place that settles it; a part that cannot be read
// just now is left out (the pages it links to say it in full).
async function rsNeedsFill(el, s){
  if(!el) return;
  const [pol, bl, fp] = await Promise.all([api('/api/ema/policy').catch(() => null),
    (state.blind !== undefined && state.blind !== null) ? Promise.resolve(state.blind) : api('/api/ema/blind').catch(() => null),
    api('/api/faxes/payers').catch(() => null)]);
  if(!el.isConnected) return;
  const rows = [], dec = pol && pol.totals && pol.totals.decide;
  if(dec && dec.patterns) rows.push(['#policy', '', `${rsPl(dec.patterns, 'write-off pattern')} to decide`, `${money(dec.cents)} on ${rsPl(dec.items, 'item')}`, 'warn']);
  if(s && s.given_up_cents) rows.push(['', (s.keys && s.keys.given_up) || 'given_up:since', 'Given up with no decision', money(s.given_up_cents) + (s.counts && s.counts.given_up != null ? ' on ' + rsPl(s.counts.given_up, 'item') : ''), 'bad']);
  if(bl && bl.blind) rows.push(['#data', '', 'A feed is late', bl.cents ? money(bl.cents) + ' cannot be checked' : 'what came since is not checked', 'warn']);
  const nofax = ((fp && fp.payers) || []).filter(p => p.n && !p.by_hand && !p.no_fax && !Object.values(p.numbers || {}).some(x => x && x.number));
  if(nofax.length) rows.push(['#faxes', '', `${rsPl(nofax.length, 'payer')} with letters and no fax number`, money(nofax.reduce((a, p) => a + (p.cents || 0), 0)) + ' waiting', 'warn']);
  const row = ([href, key, words, amt, tone]) => {
    const inner = `<span class="dot sev-${tone === 'bad' ? 'high' : 'medium'}"></span><span class="grow">${esc(words)}</span><span class="amt">${esc(amt)}</span>`;
    return key ? `<a href="#" class="rs-need rs-open" data-key="${esc(key)}">${inner}</a>` : `<a href="${href}" class="rs-need">${inner}</a>`; };
  el.innerHTML = `<h3>Needs you</h3>${rows.length ? rows.map(row).join('') : '<p class="rs-need-none">Nothing needs you this week.</p>'}`;
  rsBind(el, state.rsData);
}
// who did what today and this week, by the names people chose on their computers (GET /api/people, unit ui-words): items
// moved and what they set. Until a site has that route the part stays hidden.
async function rsTeamFill(el){
  if(!el) return;
  let p; try { p = await api('/api/people?days=7'); } catch(e){ el.hidden = true; return; }
  if(!el.isConnected) return;
  const who = ((p && p.people) || []).filter(x => x && x.days && (x.days.items || x.days.lines));
  const un = (p && p.unnamed) || {};
  const said = t => { const st = (t && t.statuses) || {}; const parts = Object.keys(st).filter(k => st[k]).map(k => `${STATUS_WORDS[k] || k} ${st[k]}`);
    if(t && t.paid_cents) parts.push(money(t.paid_cents) + ' paid'); return parts.join(', '); };
  const row = x => `<div class="rs-need rs-person"><span class="grow"><b>${esc(x.name)}</b><span class="rs-said">${esc(said(x.today) || 'nothing yet today')}</span></span>
    <span class="amt">${rsPl(x.today.items, 'item')} today · ${rsNum(x.days.items)} this week</span></div>`;
  el.innerHTML = `<h3>The team</h3>${who.length ? who.slice(0, 6).map(row).join('') : '<p class="rs-need-none">No one has recorded work under their name this week.</p>'}
    ${un.days && un.days.items ? `<p class="rs-need-none">${rsPl(un.days.items, 'item')} this week were changed with no name.</p>` : ''}`;
  el.hidden = false;
}
function rsSumFill(v, s){
  const w = v.querySelector('#rsSumWeek'), f = v.querySelector('#rsSumFigs'); if(!f) return;
  const ws = (s && s.weeks) || [], cw = ws.find(w => w.week === (s && s.this_week)) || ws[ws.length - 1];
  if(w) w.textContent = cw ? `Week of ${rsShort(cw.week)}, so far` : '';
  f.innerHTML = rsSumFigsHtml(s);
  rsBind(f, state.rsData);
  rsNeedsFill(v.querySelector('#rsNeeds'), s);
  rsTeamFill(v.querySelector('#rsTeam'));
}

// ---------------------------------------------------------------- the chart: money after the flag by week (CRITIQUE_premium change 11)
// It stands in Week by week, beside the weeks' own after-flag figures, never under "Recovered through RemitWatch": the money
// it draws came after the flag, worked or not, and its key says so (review rv2-3)
// One series by week: the last complete week in the accent, the weeks before it in gray, the current week outlined and
// labeled "so far" (it is still moving, so it never reads as a drop), and a line for the money back since the first flag
// that ends on the to-date figure. Colors are the stylesheet's --viz-* tokens through classes, so both themes follow; the
// chart's own label says the latest weeks in words and the week-by-week table under it says every week.
function rsChartDraw(box, s, m){
  if(!box) return;
  const all = ((s && s.weeks) || []).filter(w => w && w.week);
  if(all.length < 2 || !all.some(w => w.after_flag_cents)){ box.hidden = true; box.innerHTML = ''; return; }
  box.hidden = false;
  const W = Math.max(280, Math.round(box.clientWidth || 640)), narrow = W < 560;
  // every week from the one before the first money came back to the current week, a week with nothing at zero, so the
  // bars stand at even steps of time (the scoreboard lists only the weeks that have a figure)
  const by = {}; all.forEach(w => { by[w.week] = w; });
  const day = k => Date.UTC(+k.slice(0, 4), +k.slice(5, 7) - 1, +k.slice(8, 10)), iso = t => new Date(t).toISOString().slice(0, 10);
  const firstMoney = all.find(w => w.after_flag_cents || w.now_cents), endT = day(all[all.length - 1].week);
  const span = [];
  for(let t = day(firstMoney.week) - 7 * 864e5; t <= endT && span.length < 400; t += 7 * 864e5){ const k = iso(t); span.push(by[k] || {week: k, after_flag_cents: 0}); }
  const weeks = span.slice(narrow ? -12 : -26), n = weeks.length;
  const H = narrow ? 176 : 208, top = 30, bottom = 24, left = 44, right = narrow ? 8 : 96, plotW = W - right - left, plotH = H - top - bottom;
  const val = weeks.map(w => Math.max(0, w.after_flag_cents || 0));
  const step = (mx => { const raw = mx / 3, p = Math.pow(10, Math.floor(Math.log10(Math.max(raw, 1)))); return [1, 2, 2.5, 5, 10].map(k => k * p).find(k => k >= raw) || raw; })(Math.max(100, ...val));
  const yMax = step * 3, y = c => top + plotH - (c / yMax) * plotH, slot = plotW / n, bw = Math.max(4, Math.min(24, slot * 0.62));
  const x = i => left + i * slot + (slot - bw) / 2;
  // the line: today's reading of each week, from what came before the first week shown, so it ends on the to-date figure
  const read = weeks.map(w => Math.max(0, w.now_cents != null ? w.now_cents : (w.after_flag_cents || 0)));
  const inWin = read.reduce((a, c) => a + c, 0), total = m && m.returned_cents != null ? m.returned_cents : null;
  const whole = total != null && total >= inWin, base = whole ? total - inWin : 0;
  const cum = []; read.reduce((a, c, i) => (cum[i] = a + c), base);
  const cMax = Math.max(1, ...cum), cy = c => top + plotH - (c / cMax) * plotH * 0.92;
  const last = n - 1, done = n - 2, since = (m && m.first_flag) ? rsShort(m.first_flag) : '';
  const grid = [0, 1, 2, 3].map(k => `<line class="${k ? 'grid-line' : 'base-line'}" x1="${left}" x2="${left + plotW}" y1="${y(k * step).toFixed(1)}" y2="${y(k * step).toFixed(1)}"/>`
    + `<text class="tick" x="${left - 8}" y="${(y(k * step) + 4).toFixed(1)}" text-anchor="end">${esc(money(k * step))}</text>`).join('');
  const bars = weeks.map((w, i) => { const h = Math.max(val[i] ? 2 : 0, y(0) - y(val[i])), cls = i === last ? 'bar now' : (i === done ? 'bar' : 'bar past');
    const tip = `Week of ${rsShort(w.week)}${i === last ? ', so far' : ''}: ${money(val[i])}`;
    return `<rect class="${cls}" data-key="returned:week:${esc(w.week)}" x="${x(i).toFixed(1)}" y="${(y(0) - (i === last ? Math.max(h, 2) : h)).toFixed(1)}" width="${bw.toFixed(1)}" height="${(i === last ? Math.max(h, 2) : h).toFixed(1)}" rx="3"><title>${esc(tip)}</title></rect>`; }).join('');
  const lab = (i, words) => `<text class="bar-label" x="${(x(i) + bw / 2).toFixed(1)}" y="${(y(val[i]) - 8).toFixed(1)}" text-anchor="middle">${esc(words)}</text>`;
  const months = weeks.map((w, i) => { const d = new Date(w.week + 'T12:00:00'), p = i ? new Date(weeks[i - 1].week + 'T12:00:00') : null;
    return (!p || p.getMonth() !== d.getMonth()) && !isNaN(d) && x(i) < left + plotW - 20 ? `<text class="tick" x="${x(i).toFixed(1)}" y="${H - 6}">${esc(d.toLocaleDateString('en-US', {month: 'short'}))}</text>` : ''; }).join('');
  const pts = cum.map((c, i) => `${(x(i) + bw / 2).toFixed(1)},${cy(c).toFixed(1)}`).join(' ');
  const endWords = whole ? `${money(cum[last])} since ${since || 'the first flag'}` : `${money(cum[last])} over these weeks`;
  const end = narrow ? '' : `<text class="cum-label" x="${(x(last) + bw / 2 + 8).toFixed(1)}" y="${(cy(cum[last]) + 4).toFixed(1)}">${esc(money(cum[last]))}</text>`;
  const said = `Paid after RemitWatch flagged the item, worked or not, by week. ${done >= 0 ? `Last complete week, week of ${rsShort(weeks[done].week)}: ${money(val[done])}. ` : ''}This week so far: ${money(val[last])}. ${endWords}.`;
  box.innerHTML = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-labelledby="rsChartT"><title id="rsChartT">${esc(said)}</title>
      ${grid}${bars}<polyline class="cum" points="${pts}"/><circle class="cum-dot" cx="${(x(last) + bw / 2).toFixed(1)}" cy="${cy(cum[last]).toFixed(1)}" r="3"/>${end}
      ${done >= 0 && val[done] ? lab(done, money(val[done])) : ''}${months}</svg>
    <div class="rs-key"><span>Paid after RemitWatch flagged the item, worked or not:</span><span><i class="k-bar"></i>Last complete week${done >= 0 ? ': ' + esc(money(val[done])) : ''}</span><span><i class="k-now"></i>This week so far: ${esc(money(val[last]))}</span><span><i class="k-cum"></i>${esc(endWords)}</span></div>`;
  box.querySelectorAll('rect[data-key]').forEach(r => r.addEventListener('click', () => { if(r.getAttribute('height') !== '0.0') rsOpenList(r.dataset.key, rsTitle(r.dataset.key)); }));
}
function rsChartWatch(){
  if(state.rsChartWatch) return; state.rsChartWatch = true;
  let t = 0, wide = innerWidth;
  addEventListener('resize', () => { clearTimeout(t); t = setTimeout(() => { if(innerWidth === wide) return; wide = innerWidth;
    const b = document.getElementById('rsChart'); if(b && state.tab === 'results') rsChartDraw(b, state.rsScore, (state.rsData || {}).money); }, 150); });
}
// ---------------------------------------------------------------- money on the table (selfcheck.money_table)
// The weekly self-audit's money still to collect or to post, by kind: what the lists hold, what no item works, what a
// person decided and what nothing on file can judge yet, each opening the lines behind it (audit:<listed|held|gap|unseen>:<row>);
// the share of the dollars and of the lines on the lists; what RemitWatch cannot check; and 26 weeks of the share. Its words are the server's own (Today's line
// and the weekly email say the same), dollars whole with the exact cents on hover, shares rounded down.
const RS_KIND_WORDS = {post: 'paid by the payer, to post in EMA', owed_back: 'owed back: said beside the figure, never in it',
  withheld: 'withheld: said beside the figure, never in it',
  move: 'posted under the right check to other lines: a posting to move in EMA, said beside the figure, never in it'};
// whole dollars as words (the server's selfcheck._dollars): an amount that is not zero but rounds to no dollar is "under $1"
function rsDollars(c){ return c && Math.abs(c) < 50 ? 'under $1' : money(c || 0); }
// shown: the cents said (a part of a whole, rsPartsSaid), the exact cents on hover
function rsWhole(c, shown){ return `<span title="${esc('Exactly ' + rsM(c || 0))}">${rsDollars(shown == null ? c : shown)}</span>`; }
// the parts of a whole as they are said, so they add up to the whole as it is said (the server's selfcheck._parts_said):
// each part's dollars rounded down, and the dollars the whole has beyond their sum given first to a part with money but
// no whole dollar, then to the largest remainders; a part with money that took no dollar is said "under $1"
function rsPartsSaid(whole, parts){
  const w = whole || 0, cents = parts.map(x => x || 0);
  if(w <= 0 || cents.some(c => c < 0) || cents.reduce((a, b) => a + b, 0) !== w) return cents;
  const down = cents.map(c => Math.floor(c / 100));
  const extra = Math.floor((w + 50) / 100) - down.reduce((a, b) => a + b, 0);
  const bare = i => (cents[i] && !down[i]) ? 0 : 1;
  const order = cents.map((_c, i) => i).sort((i, j) => bare(i) - bare(j) || (cents[j] % 100) - (cents[i] % 100) || i - j);
  for(const i of order.slice(0, Math.max(0, extra))) down[i] += 1;
  return down.map((d, i) => d ? d * 100 : Math.min(cents[i], 49));
}
// a figure of money on n lines, the un lines no usual payment sizes named with their charge uc, never "$0" (the server's
// selfcheck._figure says the same in words): its hover, and the figure itself
function rsExact(c, n, un, uc){
  un = un || 0;
  if(!un) return 'Exactly ' + rsM(c || 0);
  const none = `${rsPl(un, 'line')} with no usual payment on file (${rsM(uc || 0)} charged)`;
  return (n || 0) > un ? `Exactly ${rsM(c || 0)}, and ${none}` : none;
}
function rsFig(c, n, un, uc, shown){
  un = un || 0;
  if(!un) return rsWhole(c, shown);
  const none = `<span title="${esc(rsExact(0, un, un, uc))}">${esc(rsPl(un, 'line'))} with no usual payment on file (${rsDollars(uc)} charged)</span>`;
  return (n || 0) > un ? `<span title="${esc(rsExact(c, n, un, uc))}">${rsDollars(shown == null ? c : shown)}</span> and ${none}` : none;
}
function rsIsoMonday(w){
  const m = /^(\d{4})-W(\d{2})$/.exec(String(w || '')); if(!m) return '';
  const jan4 = Date.UTC(+m[1], 0, 4), back = (new Date(jan4).getUTCDay() + 6) % 7;
  return new Date(jan4 + ((+m[2] - 1) * 7 - back) * 86400000).toISOString().slice(0, 10);
}
function rsTableRowHtml(r){
  const what = `<b>${esc(r.label)}</b>${RS_KIND_WORDS[r.kind] ? `<div class="small muted">${esc(RS_KIND_WORDS[r.kind])}</div>` : ''}`;
  const lines = r.listed_n + r.gap_n + r.held_n + (r.unseen_n || 0);
  if(!r.has_rule && !lines){
    const why = r.key === 'owner' ? 'no money rule: its list is counted on Today' : r.key === 'other' ? 'nothing this week: any kind the rows above do not name shows here' : 'no money rule yet';
    return `<tr data-row="${esc(r.key)}"><td>${what}${(r.notes || []).map(x => `<div class="small muted">${esc(x)}</div>`).join('')}</td><td colspan="5" class="small muted">${esc(why)}</td></tr>`;
  }
  if(r.kind === 'move'){
    // money EMA posted under the right check to other lines or claims: its lines and dollars, counted apart (no list, no
    // share), beside the money on the table and never in it; the server's words say what to do
    const fig = r.moved_n ? `${rsWhole(r.moved_cents)} <span class="small muted">(${esc(rsPl(r.moved_n, 'line'))})</span>` : '<span class="muted">none</span>';
    return `<tr data-row="${esc(r.key)}"><td>${what}${(r.notes || []).map(x => `<div class="small muted">${esc(x)}</div>`).join('')}</td><td colspan="5" class="small">${fig}</td></tr>`;
  }
  // each figure opens its lines; a line no usual payment sizes is named with its charge, never "$0", and a figure with no
  // line reads "none"; the listed and the no-item dollars are said so they add up to the row's money on the table said
  // whole (the email's line says the same)
  const said = rsPartsSaid((r.listed_cents || 0) + (r.gap_cents || 0), [r.listed_cents, r.gap_cents]);
  const open = (list, hover) => {
    const n = r[list + '_n'] || 0, un = r[list + '_unsized_n'] || 0;
    if(!n) return '<span class="muted">none</span>';
    const lines = n > un ? ` <span class="small muted">(${esc(rsPl(n, 'line'))})</span>` : '';
    const shown = list === 'listed' ? said[0] : list === 'gap' ? said[1] : null;
    return rsLink(`audit:${list}:${r.key}`, rsFig(r[list + '_cents'], n, un, r[list + '_unsized_charge_cents'], shown) + lines, hover);
  };
  const share = r.pct == null && r.pct_n == null ? '–' : `${r.pct == null ? '–' : r.pct + '%'}<div class="small muted">${r.pct_n == null ? '' : r.pct_n + '% of the lines'}</div>`;
  const owner = r.listed_owner_n ? `<div class="small muted">${rsFig(r.listed_owner_cents, r.listed_owner_n, r.listed_owner_unsized_n, r.listed_owner_unsized_charge_cents)} of it on the owner's line</div>` : '';
  const blind = r.blind && r.blind.cents ? `${rsWhole(r.blind.cents)}${r.blind.since ? `<div class="small muted">since ${esc(rsDate(r.blind.since))}</div>` : ''}` : '';
  // an answer due after the newest files end is neither missed nor on the lists: its lines and dollars stand here
  const unseen = r.unseen_n ? `<div>${open('unseen', RS_BASIS['audit:unseen'])}<div class="small muted">until newer files come</div></div>` : '';
  const unchecked = r.unchecked_n ? `<div class="small muted">${rsWhole(r.unchecked_cents)} of ${esc(rsPl(r.unchecked_n, 'payment'))} too recent or too old to check</div>` : '';
  const unsized = r.unsized_n ? `<div class="small muted">${esc(rsPl(r.unsized_n, 'line'))} with no usual payment to size ${r.unsized_n === 1 ? 'it' : 'them'} (${rsWhole(r.unsized_charge_cents)} charged)</div>` : '';
  // what the row's rules counted apart (part paid, filed late, paid twice, past its window, the payments' own adjustments):
  // the server's words, never in the row's dollars
  const notes = (r.notes || []).map(x => `<div class="small muted">${esc(x)}</div>`).join('');
  return `<tr data-row="${esc(r.key)}"><td>${what}${unsized}${notes}</td><td class="num">${open('listed', RS_BASIS['audit:listed'])}${owner}</td>
    <td class="num">${open('gap', RS_BASIS['audit:gap'])}</td><td class="num">${share}</td>
    <td class="num">${open('held', RS_BASIS['audit:held'])}</td><td class="num">${unseen}${blind || (unseen || unchecked ? '' : '–')}${unchecked}</td></tr>`;
}
function rsTableHtml(t){
  const title = '<div class="sec-head"><h2>Money on the table</h2><span class="sec-sub">the weekly self-audit: money to collect or to post that still needs work, services from Jan 1, 2025</span></div>';
  if(!t || t.error) return `<div class="panel" id="rs-table">${title}<div class="note">${esc((t && t.error) || 'The money on the table could not be read just now.')} Reload the page in a minute.</div></div>`;
  const w = t.words || {}, L = t.latest, tot = (L && L.totals) || null;
  const lead = `<div class="rs-table-lead"><b${tot ? ` title="${esc(rsExact(tot.on_table_cents, tot.on_table_n, tot.unsized_n, tot.unsized_charge_cents))}"` : ''}>${esc(w.head || '')}</b></div>${(w.lines || []).map(x => `<div class="small">${esc(x)}</div>`).join('')}`;
  const rows = L ? (L.rows || []).map(rsTableRowHtml).join('') : '';
  // the listed and the no-item dollars said so they add up to the lead's money on the table (the exact cents on hover)
  const allSaid = tot ? rsPartsSaid(tot.on_table_cents, [tot.listed_cents, tot.gap_cents]) : [];
  const allFig = k => !tot[k + '_n'] ? '<span class="muted">none</span>' : rsFig(tot[k + '_cents'], tot[k + '_n'], tot[k + '_unsized_n'],
    tot[k + '_unsized_charge_cents'], k === 'listed' ? allSaid[0] : k === 'gap' ? allSaid[1] : null);
  const all = tot ? `<tr class="rs-table-all"><td><b>All money on the table</b><div class="small muted">to collect and to post</div></td><td class="num">${allFig('listed')}</td><td class="num">${allFig('gap')}</td>
    <td class="num">${tot.pct == null ? '–' : tot.pct + '%'}<div class="small muted">${tot.pct_n == null ? '' : tot.pct_n + '% of the lines'}</div></td><td class="num">${allFig('held')}</td><td class="num">${tot.unseen_n ? `<div>${allFig('unseen')}<div class="small muted">until newer files come</div></div>` : ''}${tot.blind_cents ? rsWhole(tot.blind_cents) : tot.unseen_n ? '' : '–'}</td></tr>` : '';
  const table = L ? `<div class="scroll"><table class="rs-table"><thead><tr><th>What</th><th class="num" title="${esc(RS_BASIS['audit:listed'])}">On the lists</th><th class="num" title="${esc(RS_BASIS['audit:gap'])}">No item</th>
    <th class="num" title="The dollars on the lists over the dollars on the lists and with no item (rounded down)">Share on the lists</th><th class="num" title="${esc(RS_BASIS['audit:held'])}">Decided by a person</th>
    <th class="num" title="What the feeds behind each kind cannot show (a late remittance feed, an old Production report): not counted in the figure">Cannot check</th></tr></thead><tbody>${rows}${all}</tbody></table></div>` : '';
  const weeks = (t.weeks || []).map(x => {
    const day = rsIsoMonday(x.week), when = day ? 'Week of ' + rsDate(day) : x.week;
    if(!x.measured) return `<div class="rs-week is-none" title="${esc(when + ': not measured')}"><span class="rs-wk-v">–</span><span class="rs-wk-s">${esc(day ? rsShort(day) : '')}</span></div>`;
    // a week whose lines have no usual payment on file to size them says so with their charge, never "$0"
    const un = x.unsized_n || 0, allNone = un && !((x.on_table_n || 0) > un);
    const said = x.on_table_cents == null ? 'no figure by kind (an audit from before it)'
      : (un ? rsExact(x.on_table_cents, x.on_table_n, un, x.unsized_charge_cents).replace(/^Exactly/, 'exactly') : 'exactly ' + rsM(x.on_table_cents)) + ' on the table';
    const hover = `${when}: ${said}${x.pct == null ? '' : ', ' + x.pct + '% of ' + (un ? 'its dollars' : 'it') + ' on the lists'}${x.safe_mode ? '; safe mode was on' : ''}${x.rules_changed ? '; counted by other rules than the weeks before it' : ''}`;
    return `<div class="rs-week${x.safe_mode ? ' is-safe' : ''}${x.rules_changed ? ' is-rules' : ''}" title="${esc(hover)}"><span class="rs-wk-v">${x.pct == null ? '–' : x.pct + '%'}</span><span class="rs-wk-s">${x.on_table_cents == null ? esc(rsShort(day)) : allNone ? esc(rsPl(un, 'line')) : money(x.on_table_cents)}</span></div>`;
  }).join('');
  return `<div class="panel" id="rs-table">${title}${lead}${table}
    <div class="rs-strip mt-2" aria-label="The share of the dollars on the lists, week by week">${weeks}</div>${w.weeks ? `
    <div class="small mt-1">${esc(w.weeks)}</div>` : ''}
    <div class="note">Each box is one week, oldest first: the share of the money on the table that the lists hold, and the money on the table. A dash is a week the self-audit did not measure. On this site's own schedule it runs once a week; a run by hand that week replaces that week's figure. Each figure in the table opens its lines; a line with no item opens the item RemitWatch set aside, when there is one. Denials here include what EMA wrote off by itself that can still be appealed, by the self-audit's own rule; the scoreboard's Given up without a decision counts every write-off nobody decided, inside a window or not: two different figures.</div></div>`;
}
function rsDueHtml(d){
  const due = (d.spot || {}).due || {};
  if(!due.due) return '';
  return `<div class="panel act rs-due" id="rs-due"><b>${rsPl(due.due, 'spot check')} for today</b><span class="small muted">about ${rsPl(due.due, 'minute')}: check each against EMA and the payer, then say if RemitWatch is right</span><button id="rsGoSpot">Check them</button></div>`;
}
const RS_BOARD_HEAD = '<div class="sec-head rs-board-head"><h2>Scoreboard</h2><span class="sec-sub">since Jan 1, 2026; the items as they stand now</span></div>';
function rsDraw(v, d, score){
  const head = d.as_of ? `Figures as of ${esc(rsWhen(d.as_of))}.` : 'Not worked out yet.';
  const upd = d.updating ? ` <span class="sev-medium">Updating after the analysis of ${esc(rsWhen(d.detect_run))}: reload in a minute to see the new figures.</span>` : '';
  v.innerHTML = `<div class="secs rs-page"><div class="page-head"><h1 class="page-title">Results</h1><span class="small muted rs-asof">${head}${upd}</span></div>
    ${rsSumHtml()}${RS_BOARD_HEAD}<div id="rsBoard"></div>${rsTableHtml(d.table)}
    ${(d.errors || []).length ? `<div class="warnbox">Part of these figures could not be worked out: ${esc(d.errors[0])}</div>` : ''}
    ${d.update_error ? `<div class="warnbox">The figures could not be brought up to date (${esc(d.update_error)}): these are the last ones worked out.</div>` : ''}
    ${rsDueHtml(d)}${rsMoneyHtml(d)}${rsRoiHtml(d)}${rsScoreHtml(score)}${rsLiftHtml(d)}${rsWorkHtml(d)}${rsOutcomesHtml(d)}${rsHoursHtml(d)}${rsDenialsHtml(d)}<div id="rsEvery"></div><div id="rsColl"></div>${rsSpotHtml(d)}<div id="rsMistakes"></div>${rsCostsHtml(d)}</div>`;
  rsBind(v, d);
  rsMistakesLoad(v);
  if(typeof edLoad === 'function') edLoad(v);       // "Every dollar on your remittances" (static/every.js)
  rsCollLoad(v);
  // the money scoreboard and the items by state, under the week (moved here from Today: static/today.js tdBoard)
  if(typeof tdBoard === 'function') tdBoard(v.querySelector('#rsBoard'));
  state.rsScore = score; rsSumFill(v, score); rsChartWatch(); rsChartDraw(v.querySelector('#rsChart'), score, d.money);
}
// one panel drawn again in place (after a save or an unlock), never the whole page
function rsRedraw(v, id, html){
  const el = v.querySelector('#' + id); if(!el) return;
  const tmp = document.createElement('div'); tmp.innerHTML = html;
  const fresh = tmp.firstElementChild; if(!fresh) return;
  el.replaceWith(fresh);
  rsBind(fresh, state.rsData);
}

async function resultsTab(v){
  rsStyle(); rsWatch();
  // both answers are asked for at once; each part is drawn as soon as what it needs has come
  const [dr, sr] = await Promise.allSettled([rsLoad(), api('/api/results/scoreboard?' + qs({day: rsDay()}))]);
  if(v !== $('#view') && !v.isConnected) return;
  const score = sr.status === 'fulfilled' ? sr.value : null;
  if(dr.status !== 'fulfilled'){
    v.innerHTML = `<div class="secs rs-page"><div class="page-head"><h1 class="page-title">Results</h1></div>${rsSumHtml()}${RS_BOARD_HEAD}<div id="rsBoard"></div><div class="warnbox">The figures could not be read just now (${esc(dr.reason && dr.reason.message || 'no answer')}). Reload the page in a minute.</div>${rsScoreHtml(score)}</div>`;
    rsBind(v, {});
    if(typeof tdBoard === 'function') tdBoard(v.querySelector('#rsBoard'));
    state.rsScore = score; rsSumFill(v, score);
    return;
  }
  const d = dr.value;
  // a password the page holds that the site no longer takes: stop sending it (each wrong one is counted)
  if(state.ownerKey && d.owner_locked && !d.owner_open && typeof pvForget === 'function') pvForget();
  state.rsData = d;
  rsDraw(v, d, score);
  if(!d.ready && d.host === 'server') setTimeout(async () => {      // the first working out finishes: draw it once
    if(state.tab !== 'results' || !v.isConnected) return;
    try { const again = await rsLoad(); if(again.ready && state.tab === 'results' && v.isConnected){ state.rsData = again; rsDraw(v, again, score); } } catch(e){}
  }, 15000);
  if(state.resultsOpen){
    const k = RS_KEY_OF[state.resultsOpen] || state.resultsOpen; state.resultsOpen = null;
    if(k === 'spot'){ const s = v.querySelector('#rs-spot'); if(s) s.scrollIntoView({block: 'start'}); const b = v.querySelector('.rs-spot .actions:not([hidden]) .rs-agree'); if(b) b.focus(); }
    else if(k === 'table'){ const s = v.querySelector('#rs-table'); if(s) s.scrollIntoView({block: 'start'}); }   // Today's line
    else if(k === 'every'){ state.everyGo = true; const s = v.querySelector('#rsEvery'); if(s) s.scrollIntoView({block: 'start'}); if(s && s.firstElementChild) state.everyGo = false; }
    else rsOpenList(k, rsTitle(k));
  }
}

function rsBind(v, d){
  d = d || {};
  v.querySelectorAll('.rs-open').forEach(a => a.onclick = e => { e.preventDefault(); rsOpenList(a.dataset.key, rsTitle(a.dataset.key), 0, a.dataset.note || ''); });
  v.querySelectorAll('.rs-tile[data-key]').forEach(t => {
    const go = () => rsOpenList(t.dataset.key, rsTitle(t.dataset.key), 0, t.dataset.note || '');
    t.onclick = go; t.onkeydown = e => { if(e.key === 'Enter' || e.key === ' '){ e.preventDefault(); go(); } }; });
  v.querySelectorAll('.rs-item').forEach(a => a.onclick = e => { e.preventDefault(); openDetail(a.dataset.id); });
  const go = v.querySelector('#rsGoSpot'); if(go) go.onclick = () => { const s = $('#rs-spot'); if(s) s.scrollIntoView({block: 'start'}); const b = document.querySelector('.rs-spot .actions:not([hidden]) .rs-agree'); if(b) b.focus(); };
  const who = v.querySelector('#rsWho') || document.querySelector('#rsWho');      // a panel drawn again in place keeps the page's own name box
  if(who) who.onchange = () => rsSetName(who.value.trim());
  v.querySelectorAll('.rs-spot').forEach(row => {
    const err = row.querySelector('.rs-err'), sel = row.querySelector('.rs-reason'), sendBtn = row.querySelector('.rs-send');
    const send = async (answer, reason, note) => {
      err.textContent = '';
      const btns = row.querySelectorAll('button'); btns.forEach(b => { b.disabled = true; });
      try {
        const r = await rsSend('/api/results/spot', 'POST', {day: row.dataset.day, finding_id: row.dataset.id, answer, reason, note, name: (who && who.value.trim()) || ''});
        // the row says what was recorded and the rates are drawn again in place: the page stays where it is
        row.querySelector('.rs-done').innerHTML = rsSpotChip({answer, reason, who: r.who}, ((d.spot || {}).reasons) || {});
        row.querySelector('.rs-dis').hidden = true; row.querySelector('.actions').hidden = true;
        const sum = document.querySelector('#rsSpotSummary'); if(sum && r.summary){ sum.innerHTML = rsSpotSummaryHtml(r.summary); rsBind(sum, d); }
        const due = document.querySelector('#rs-due'); const left = document.querySelectorAll('.rs-spot .actions:not([hidden])').length;
        if(due){ if(!left) due.remove(); else { const b = due.querySelector('b'); if(b) b.textContent = rsPl(left, 'spot check') + ' for today'; } }
        const nextBtn = document.querySelector('.rs-spot .actions:not([hidden]) .rs-agree'); if(nextBtn) nextBtn.focus();
      } catch(e){ err.textContent = e.message; }
      finally { btns.forEach(b => { b.disabled = false; }); if(sendBtn) sendBtn.disabled = !sel.value; }
    };
    row.querySelector('.rs-agree').onclick = () => send('agree');
    row.querySelector('.rs-disagree').onclick = () => { row.querySelector('.rs-dis').hidden = false; sel.focus(); };
    sel.onchange = () => { sendBtn.disabled = !sel.value; };
    sendBtn.onclick = () => { if(!sel.value){ err.textContent = 'Pick what is wrong first.'; return; } send('disagree', sel.value, row.querySelector('.rs-note').value.trim()); };
  });
  const root = document.querySelector('#view') || v;
  const saveVals = async (group, sel, msgId) => {
    const vals = {}; v.querySelectorAll(sel).forEach(i => { vals[i.dataset.k] = Number(i.value); });
    const msg = v.querySelector('#' + msgId);
    if(msg){ msg.className = 'small muted'; msg.textContent = 'Saving…'; }
    try {
      await rsSend('/api/results/settings', 'PUT', {values: {[group]: vals}, base_version: (d.settings || {}).version || '', name: rsName()});
      const fresh = await rsLoad(); state.rsData = fresh;
      rsRedraw(root, 'rs-hours', rsHoursHtml(fresh)); rsRedraw(root, 'rs-roi', rsRoiHtml(fresh)); rsRedraw(root, 'rs-costs', rsCostsHtml(fresh));
      const m2 = root.querySelector('#' + msgId); if(m2){ m2.className = 'small ok'; m2.textContent = 'Saved.'; }
    } catch(e){ if(msg){ msg.className = 'small sev-high'; msg.textContent = e.message; } }
  };
  const sm = v.querySelector('#rsSaveMin'); if(sm) sm.onclick = () => saveVals('minutes', '.rs-min', 'rsMinMsg');
  const sc = v.querySelector('#rsSaveCost'); if(sc) sc.onclick = () => saveVals('costs', '.rs-cost', 'rsCostMsg');
  // the owner's password typed here: tried once (a wrong try counts once), then kept in the page's memory like the
  // Providers tab's, and the two panels it opens are drawn again
  v.querySelectorAll('.rs-unlock').forEach(f => f.onsubmit = async e => {
    e.preventDefault();
    const inp = f.querySelector('input'), msg = f.querySelector('.rs-unlock-msg'), key = inp.value;
    if(!key) return;
    if(/[^\x20-\x7e]/.test(key)){ msg.textContent = "That is not the owner's password."; return; }
    state.ownerKey = key;
    try {
      await api('/api/activity/unlock');
      if(typeof pvKeyUi === 'function') pvKeyUi();
      if(typeof pvArmIdle === 'function') pvArmIdle();
      const fresh = await rsLoad(); state.rsData = fresh;
      rsRedraw(root, 'rs-hours', rsHoursHtml(fresh)); rsRedraw(root, 'rs-costs', rsCostsHtml(fresh));
    } catch(err){ if(typeof pvForget === 'function') pvForget(); else state.ownerKey = ''; msg.textContent = err.message; }
  });
  const cl = v.querySelector('#rsClin'); if(cl) cl.onclick = async e => { e.preventDefault();
    const box = v.querySelector('#rsClinBox');
    try {
      const r = await fetch('/api/results/denials/clinicians', {headers: rsHeaders()}); const j = await r.json();
      if(!r.ok) throw new Error(j.detail || 'Refused.');
      box.innerHTML = `<div class="scroll"><table><thead><tr><th>Clinician</th><th class="num">Lines</th><th class="num">Denied</th><th class="num">Dollars denied</th></tr></thead><tbody>${(j.clinicians || []).map(c => `<tr><td>${esc(c.name || c.npi || 'Unknown')}</td><td class="num">${rsNum(c.answered)}</td><td class="num">${rsPct(c.line_rate)}</td><td class="num">${rsPct(c.dollar_rate)}</td></tr>`).join('')}</tbody></table></div>`;
    } catch(err){ box.innerHTML = `<div class="note">${esc(err.message)}</div>`; }
  };
}


// ---------------------------------------------------------------- Listed by mistake (remitwatch.mistakes)
// Items a person said were already worked or paid ("Already worked or paid?", and the spot checks that said so): counted
// apart, never as money recovered, written off, lost or given up. By reason, week by week, and by pattern, each pattern
// with the items like it still on Work now and the link that opens exactly those in the Worklist. Every number opens the
// list behind it (/api/results/list, the mistake:* keys).
const RS_MIS_WEEKS = 8;
function rsMistakeTitle(kind, rest){
  const m = state.rsMistakes || {}, R = m.reasons || {};
  if(kind === 'all') return 'Listed by mistake: every item a person said was already worked or paid';
  if(kind === 'reason') return `Listed by mistake: ${R[rest] || rest}`;
  if(kind === 'week'){ const [w, r] = rest.split(':'); return `Listed by mistake in the week of ${rsDate(w)}${r ? ': ' + (R[r] || r) : ''}`; }
  if(kind === 'group'){
    let g = []; try { g = JSON.parse(rest); } catch(e){}
    const SG = ((state.rsData || {}).labels || {}).signals || {};
    return `Listed by mistake: ${[SG[g[0]] || g[0], g[1] || 'payer not known', g[2] || 'no code', g[3] ? g[3] + ' reason' : '', R[g[4]] || g[4]].filter(Boolean).join(' · ')}`;
  }
  return 'Listed by mistake';
}
function rsMistakesHtml(m){
  if(!m) return '<div class="panel" id="rs-mistakes"><h2>Listed by mistake</h2><div class="note">These figures could not be read just now. Reload the page in a minute.</div></div>';
  const SG = ((state.rsData || {}).labels || {}).signals || {}, R = m.reasons || {};
  const head = `<div class="panel-head"><h2>Listed by mistake</h2><span class="small muted">items people said were already worked or paid</span></div>`;
  if(!m.n) return `<div class="panel" id="rs-mistakes">${head}<div class="note">No item has been reported as already worked or paid. The button is on every item on a list, and in each item's panel.</div></div>`;
  const reasons = (m.by_reason || []).map(r => `<tr><td>${esc(r.label)}</td><td class="num">${rsLink(r.key, rsNum(r.n))}</td><td class="num">${rsLink(r.key, money(r.cents))}</td></tr>`).join('');
  const weeks = (m.weeks || []).slice(0, RS_MIS_WEEKS).map(w => `<tr><td>${esc(rsDate(w.week))}</td><td class="num">${rsLink(w.key, rsNum(w.n))}</td><td class="num">${rsLink(w.key, money(w.cents))}</td>
    <td>${Object.entries(w.by_reason || {}).map(([k, x]) => rsLink(x.key, `${esc(R[k] || k)} ${rsNum(x.n)}`)).join(' · ')}</td></tr>`).join('');
  const pats = (m.patterns || []).map(p => { const sim = p.similar || {n: 0, cents: 0};
    return `<tr><td>${esc(SG[p.signal] || p.signal)}</td><td>${esc(p.payer_group || 'Payer not known')}</td><td>${esc(p.procedure_code || 'No code')}</td><td>${esc(p.carc_group || 'None')}</td>
      <td>${esc(p.label)}</td><td class="num">${rsLink(p.key, rsNum(p.n))}</td><td class="num">${rsLink(p.key, money(p.cents))}</td><td>${esc(rsDate(p.last))}</td>
      <td class="small">${esc(p.rule || 'not recorded')}${p.rule_version ? ' <span class="muted">(rules ' + esc(p.rule_version) + ')</span>' : ''}</td>
      <td>${sim.n ? `<a href="#worklist" class="rs-similar" data-pattern="${esc(p.pattern)}">${rsNum(sim.n)} similar ${sim.n === 1 ? 'item' : 'items'} still listed (${money(sim.cents)})</a>` : '<span class="muted">None still listed</span>'}</td></tr>`; }).join('');
  return `<div class="panel" id="rs-mistakes">${head}
    <div class="note">${esc(m.basis || '')}</div>
    <div class="mt-2"><b>${rsLink(m.key, rsNum(m.n) + (m.n === 1 ? ' item' : ' items'))}</b> · <b>${rsLink(m.key, money(m.cents))}</b> since the first report. This week: ${rsNum((m.week_now || {}).n)} · ${money((m.week_now || {}).cents)}.</div>
    <div class="scroll"><table class="small rs-mis-table"><thead><tr><th>Reason</th><th class="num">Items</th><th class="num">Dollars</th></tr></thead><tbody>${reasons}</tbody></table></div>
    <h3 class="small">Week by week</h3>
    <div class="scroll"><table class="small rs-mis-table"><thead><tr><th>Week of</th><th class="num">Items</th><th class="num">Dollars</th><th>By reason</th></tr></thead><tbody>${weeks}</tbody></table></div>
    <h3 class="small">By pattern: what to turn into a rule next</h3>
    <div class="small muted">One pattern is the same reason, payer group, code and group of the payer's reason. Similar items still listed are on Work now with all four the same: check them in EMA first.</div>
    <div class="scroll"><table class="small rs-mis-table"><thead><tr><th>Reason listed</th><th>Payer</th><th>Code</th><th>Payer's reason group</th><th>What the person said</th><th class="num">Reports</th><th class="num">Dollars</th><th>Last</th><th>The rule that listed them</th><th>Still listed</th></tr></thead><tbody>${pats}</tbody></table></div>
    ${m.patterns_more ? `<div class="small muted">${rsNum(m.patterns_more)} more patterns with fewer reports are in the lists above.</div>` : ''}</div>`;
}
async function rsMistakesLoad(v){
  const slot = v.querySelector('#rsMistakes'); if(!slot) return;
  let m = null; try { m = await api('/api/results/mistakes'); } catch(e){ m = null; }
  if(!slot.isConnected) return;
  state.rsMistakes = m;
  slot.innerHTML = rsMistakesHtml(m);
  rsBind(slot, state.rsData);
  slot.querySelectorAll('a.rs-similar').forEach(a => a.onclick = e => { e.preventDefault();
    // the Worklist with exactly the similar items: Work now and the follow-ups due, this pattern, nothing else left over
    state.filt.worklist = {pattern: a.dataset.pattern, state: 'todo', status: 'all', deadline: '', sort: 'value'};
    state.lim = state.lim || {}; state.lim.worklist = 20;
    state.tab = 'worklist'; location.hash = 'worklist'; render(); });
}


// ---------------------------------------------------------------- Collections (remitwatch.practice_collections)
// The practice's money by the month EMA posted it and by payer (EMA's Production report), and EMA's A/R by age, by who owes
// it and by payer group (EMA's A/R report), with each report's as-of date: GET /api/collections, the same figures Ask's
// collections tool gives. What cannot be had on this site (a site that does not read Production, a report not read yet,
// months outside what the reports hold) is said in words, never shown as $0; a stale report is said in words above its
// figures. The labels are the server's (the module that writes the figures); whole dollars, the exact amount on hover.
const RS_COLL_COLS = [['charges_cents', 'charges'], ['ins_paid_cents', 'insurance_paid'], ['pat_paid_cents', 'patient_paid'],
  ['collected_cents', 'collected'], ['contractual_cents', 'contractual'], ['written_off_cents', 'written_off'], ['late_filing_cents', 'late_filing']];
const RS_COLL_PAYERS = 25;
const RS_COLL_MONTH = /^\d{4}-(0[1-9]|1[0-2])$/;
function rsCollCap(s){ s = String(s || ''); return s.charAt(0).toUpperCase() + s.slice(1); }
function rsCollCell(c){ return `<td class="num" title="Exactly ${esc(rsM(c))}">${esc(money(c))}</td>`; }
function rsCollTable(head, words, rows){
  return `<div class="scroll"><table class="small"><thead><tr><th>${esc(head)}</th>${RS_COLL_COLS.map(([, k]) => `<th class="num">${esc(words[k] || k)}</th>`).join('')}</tr></thead><tbody>${rows}</tbody></table></div>`;
}
function rsCollRow(label, r){ return `<tr><td>${label}</td>${RS_COLL_COLS.map(([k]) => rsCollCell(r[k])).join('')}</tr>`; }
function rsCollArTable(head, bands, rows){
  const cols = bands.map(b => `<th class="num">${esc(b.label)}</th>`).join('');
  const body = rows.map(([label, r]) => `<tr><td>${label}</td>${bands.map(b => rsCollCell((r.bands || {})[b.key] || 0)).join('')}${rsCollCell(r.total_cents)}</tr>`).join('');
  return `<div class="scroll"><table class="small"><thead><tr><th>${esc(head)}</th>${cols}<th class="num">Total</th></tr></thead><tbody>${body}</tbody></table></div>`;
}
function rsCollArHtml(ar){
  if(!ar) return '';
  const head = '<h3 class="small">EMA\'s A/R by age</h3>';
  if(!ar.available) return `${head}<div class="note">${esc(ar.why || 'The A/R cannot be shown on this site.')}</div>`;
  const bands = ar.bands || [];
  const when = ar.as_of ? `Pulled ${esc(rsDate(ar.as_of))}${ar.days != null ? ` (${rsPl(ar.days, 'day')} ago)` : ''}.` : '';
  const ins = (ar.by_payer || []).filter(r => r.party === 'insurance');
  const shown = ins.slice(0, RS_COLL_PAYERS), rest = ins.slice(RS_COLL_PAYERS);
  const restLine = rest.length ? `<div class="small muted">${rsPl(rest.length, 'more payer')} hold ${esc(money(rest.reduce((a, r) => a + (r.total_cents || 0), 0)))} of the insurance A/R.</div>` : '';
  const w4 = ar.data_tab;
  return `${head}<div class="small muted">${when} ${esc(ar.basis || '')}</div>
    ${ar.stale_words ? `<div class="warnbox">${esc(ar.stale_words)}</div>` : ''}${ar.window_words ? `<div class="warnbox">${esc(ar.window_words)}</div>` : ''}
    ${rsCollArTable('Who owes it', bands, (ar.by_party || []).map(r => [esc(r.label || r.party), r]))}
    ${(ar.by_party || []).some(r => r.denied_cents) ? `<div class="small muted">Of these, on lines EMA shows as denied: ${(ar.by_party || []).filter(r => r.denied_cents).map(r => `${esc(r.label || r.party)} ${esc(money(r.denied_cents))}`).join(', ')}.</div>` : ''}
    ${shown.length ? `<h3 class="small">Insurance A/R by payer</h3>${rsCollArTable('Payer', bands, shown.map(r => [esc(r.payer), r]))}${restLine}` : ''}
    ${ar.adds_up ? '' : '<div class="warnbox">The age bands do not add up to the A/R total: the Data tab\'s checks say where.</div>'}
    ${w4 ? (w4.matches ? '<div class="small muted">The insurance total is the Data tab\'s A/R accounted for, to the cent.</div>'
      : `<div class="warnbox">The insurance A/R here is not the Data tab's A/R accounted for (${esc(money(w4.total_cents))}): the next analysis run counts them again.</div>`) : ''}`;
}
function rsCollHtml(c){
  const head = '<div class="panel-head"><h2>Collections</h2><span class="small muted">what EMA posted, by month and payer, and the A/R by age</span></div>';
  if(!c) return `<div class="panel" id="rs-coll">${head}<div class="note">These figures could not be read just now. Reload the page in a minute.</div></div>`;
  const p = c.production || {}, words = c.words || {}, reasons = c.reasons || {}, t = c.totals;
  const span = `<form class="filters rs-coll-span"><label class="small">From <input type="month" class="rs-coll-from" value="${esc(c.from)}" aria-label="First month posted"></label>
    <label class="small">To <input type="month" class="rs-coll-to" value="${esc(c.to)}" aria-label="Last month posted"></label> <button>Show</button>
    <span class="small sev-medium rs-coll-msg" role="alert"></span></form>`;
  let months = '';
  if(!p.available) months = `<div class="note">${esc(p.why || 'The practice\'s money by month cannot be shown on this site.')}</div>`;
  else {
    const asOf = p.as_of ? `Newest posting ${esc(rsDate(p.as_of))}${p.days != null ? ` (${rsPl(p.days, 'day')} ago)` : ''}.` : '';
    const rows = (c.months || []).map(m => rsCollRow(`${esc(rsMonth(m.month))}${m.partial ? ` <span class="muted">(to ${esc(rsDate(p.as_of))})</span>` : ''}`, m)).join('');
    const payers = c.payers || [], pShown = payers.slice(0, RS_COLL_PAYERS), pRest = payers.slice(RS_COLL_PAYERS);
    const wo = t ? (t.by_reason || []).map(r => `<tr><td>${esc(rsCollCap(reasons[r.reason] || 'another reason'))}</td>${rsCollCell(r.cents)}</tr>`).join('') : '';
    const sum = t ? `<p>From ${esc(rsMonth(c.months.length ? c.months[c.months.length - 1].month : c.from))} to ${esc(rsMonth(c.months.length ? c.months[0].month : c.to))}: <b>${esc(money(t.collected_cents))} collected</b>
      (insurance ${esc(money(t.ins_paid_cents))}, patients ${esc(money(t.pat_paid_cents))}) on charges of ${esc(money(t.charges_cents))}${t.products_cents ? ` (products ${esc(money(t.products_cents))})` : ''}.
      Contractual ${esc(money(t.contractual_cents))}; written off ${esc(money(t.written_off_cents))}, of which late filing ${esc(money(t.late_filing_cents))}.</p>` : '';
    months = `<div class="small muted">${asOf}</div>
      ${p.stale_words ? `<div class="warnbox">${esc(p.stale_words)}</div>` : ''}${p.outside_words ? `<div class="note">${esc(p.outside_words)}</div>` : ''}
      ${c.reconciled && c.reconciled.adds_up === false ? `<div class="warnbox">${esc(c.reconciled.words)}</div>` : ''}
      ${t ? `${sum}${rsCollTable('Month posted', words, rows)}
      <h3 class="small">By payer, over these months</h3>${rsCollTable('Payer', words, pShown.map(r => rsCollRow(esc(r.payer), r)).join(''))}
      ${pRest.length ? `<div class="small muted">${rsPl(pRest.length, 'more payer')} collected ${esc(money(pRest.reduce((a, r) => a + (r.collected_cents || 0), 0)))}.</div>` : ''}
      ${wo ? `<h3 class="small">Written off, by the payer's reason (late filing apart)</h3><div class="scroll"><table class="small"><tbody>${wo}<tr><td>${esc(words.late_filing || 'Late filing')}</td>${rsCollCell(t.late_filing_cents)}</tr></tbody></table></div>` : ''}` : ''}
      <div class="note">${esc(c.basis || '')} ${esc(p.coverage_words || '')} ${c.reconciled && c.reconciled.adds_up ? esc(c.reconciled.words) : ''}</div>
      ${(c.checks || []).length ? `<div class="small muted">The last run's money checks: ${(c.checks || []).map(x => esc(x.text)).join('; ')}.</div>` : ''}`;
  }
  return `<div class="panel" id="rs-coll">${head}${span}${months}${rsCollArHtml(c.ar)}<div class="small muted mt-2">${esc(c.clinicians || '')}</div></div>`;
}
async function rsCollLoad(v, from, to){
  const slot = v.querySelector('#rsColl'); if(!slot) return;
  let c = null; try { c = await api('/api/collections' + (from || to ? '?' + qs({from: from || '', to: to || ''}) : '')); } catch(e){ c = null; }
  if(!slot.isConnected) return;
  slot.innerHTML = rsCollHtml(c);
  const f = slot.querySelector('.rs-coll-span'); if(!f) return;
  f.onsubmit = e => { e.preventDefault();
    const a = f.querySelector('.rs-coll-from').value.trim(), b = f.querySelector('.rs-coll-to').value.trim();
    if((a && !RS_COLL_MONTH.test(a)) || (b && !RS_COLL_MONTH.test(b))){ f.querySelector('.rs-coll-msg').textContent = 'Write the months as YYYY-MM, for example 2026-01.'; return; }
    rsCollLoad(v, a, b); };
}
