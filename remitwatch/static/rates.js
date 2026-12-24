/* RemitWatch dashboard: the rate book. What each payer allows per unit of each code, and what the practice actually
   collects (the insurer's payment plus the patient's share), averaged over every payment under the payer's name, by plan
   type, from /api/ratebook (remitwatch.ratebook). It was a page of its own (#rates). Now it is one of the pages of Insurers:
   a button over the list opens it, and so does #rates. It is the part of Insurers that everyone signed in may read, so it
   also stands under the owner's lock there, and under the word that this site has no map of the plans (rbUnder).
   Loaded after insurers.js, whose tables it adds itself to; uses the helpers of index.html and providers.js.

   The answer and what is typed in the three boxes are kept in state.rb, which the lock leaves as it is. */

const RB_CAP = 1500;                     // rows drawn at once; the boxes narrow the rest
const RB_AGAIN_MS = 10 * 60 * 1000;      // an answer held longer than this is asked again when the page is opened
const RB_NAME = 'Average paid by payer and code';
const RB_BOXES = {code: ['Code', '99214'], payer: ['Insurer', 'Humana'], plan: ['Plan type', 'Any']};
const RB_HELP = [
  ['Collected (allowed).', "The first figure is what you actually got for one unit: the insurer's payment plus what it put on the patient (deductible, coinsurance, copay). The figure in brackets is the payer's allowed amount, the price it says it pays. When the payer keeps its word the two are equal to the cent."],
  ['Gap.', "When collected is less than allowed, the remittance should say why. Medicare's 2% sequestration (CARC 253) and its quality-program adjustment (CARC 144, which can also add) are the law. Other reductions the remittance names are shown as named. A line that comes up short with no reason given is money the payer kept without saying why, and is shown in red."],
  ["This year's median allowed and vs Medicare.", 'The middle allowed amount this year, and that as a share of what Medicare Part B allowed a physician for the same code this year (the 85% Medicare pays a PA or NP is left out). Commercial contracts are usually written as a percent of Medicare. Red is under 90%, green over 110%.'],
  ['What this cannot show.', "Whether the allowed amount matches your contract. The remittance only carries the payer's own figure."]];
// ... and where that is told: each payment is checked against the contracts that were added. Without a map of the plans there is no such page
const RB_CHECK = {view: () => `Add the contract under ${imBtn('contracts', 'Your contracts')}, and each payment is checked against it.`,
  locked: () => "The owner can add the contract under Your contracts, which opens with the owner's password: each payment is then checked against it.",
  nomap: () => "Compare this year's median with the fee schedule in the contract."};

const rbHeld = () => state.rb = state.rb || {code: '', payer: '', plan: '', help: false, data: null, at: 0, failed: ''};
const rbLines = n => plural(n, 'line', 'lines');
// what it is, and from which payments; then where each plan's own price is, by where this stands
function rbLead(d, where){
  const paid = ((d || {}).info || {}).last_payment;
  return `What each insurer allows per unit of each code, and what you actually collect, by payer and plan type. From every line a primary payer paid at its full rate${paid ? `, payments through ${dayName(paid)}` : ''}.
    It averages every payment under a payer's name. ${{view: "Each plan's own price is on the list of insurers.", locked: "Each plan's own price opens with the owner's password, above."}[where] || ''}`;
}
// the rows the three boxes leave, and what a row's cell is called
function rbRows(rb){
  const d = rb.data, C = Object.fromEntries(d.columns.map((c, i) => [c, i])), box = k => rb[k].trim().toUpperCase();
  const code = box('code'), has = (want, s) => !want || String(s).toUpperCase().includes(want);
  return {C, rows: d.rows.filter(r => String(r[C.code]).toUpperCase().startsWith(code) && has(box('payer'), r[C.payer]) && has(box('plan'), r[C.plan]))};
}
// what a row came up short of the allowed amount, and why
function rbGap(r, C){
  const law = r[C.law_gap_cents], named = r[C.named_gap_cents], none = r[C.unexplained_lines], parts = [];
  if(none) parts.push(`<b class="rb-low">${rbLines(none)}, ${money2(r[C.unexplained_cents])} with no reason given</b>`);
  if(named) parts.push(`${money2(named)} named reductions`);
  if(law > 0) parts.push(`${money2(law)} Medicare sequestration and quality adjustments`);
  if(law < 0) parts.push(`${money2(-law)} added by quality-program bonuses, net of sequestration`);
  return parts.join('<br>') || (r[C.lines] ? '<span class="muted">none</span>' : '');
}
// a code and an insurer (or a plan type) typed: the one figure asked for, over the table
function rbAnswer(rb, rows, C){
  if(!rb.code.trim() || !(rb.payer.trim() || rb.plan.trim()) || !rows.length) return '';
  const n = rows.reduce((s, r) => s + r[C.lines], 0), avg = k => Math.round(rows.reduce((s, r) => s + r[C[k]] * r[C.lines], 0) / n), sum = k => rows.reduce((s, r) => s + r[C[k]], 0);
  const codes = [...new Set(rows.map(r => r[C.code]))], none = sum('unexplained_lines'), fee = codes.length === 1 ? (rb.data.medicare || {})[codes[0]] : null;
  return `<div class="panel"><div class="small muted">${esc(codes.join(', '))} · ${esc(rb.payer.trim() || 'any insurer')}${rb.plan.trim() ? ' · ' + esc(rb.plan.trim()) : ''} · ${plural(n, 'paid line', 'paid lines')}</div>
    <div class="rb-big">${money2(avg('collected_avg_cents'))} <span class="muted">(${money2(avg('allowed_avg_cents'))} allowed)</span></div>
    <div class="small">Insurer paid ${money2(avg('paid_avg_cents'))}, the patient owed ${money2(avg('patient_avg_cents'))}.
    ${none ? `<b class="rb-low">${rbLines(none)} came up ${money2(sum('unexplained_cents'))} short with no reason on the remittance.</b>` : 'Every line adds up to the allowed amount or carries the reason it does not.'}
    ${fee ? ` Medicare Part B allowed ${money2(fee)} for this code in ${esc((rb.data.info || {}).year || '')}.` : ''}</div></div>`;
}
// what the boxes change: the answer, the table and its count
function rbFound(rb){
  const d = rb.data, med = d.medicare || {}, year = esc((d.info || {}).year || ''), {C, rows} = rbRows(rb), out = [];
  const share = r => { const m = med[r[C.code]], y = r[C.year_allowed_median_cents]; if(!m || y == null) return '';
    const p = Math.round(100 * y / m); return `<span class="${p < 90 ? 'rb-low' : p > 110 ? 'rb-high' : ''}">${p}%</span>`; };
  let last = '';
  for(const r of rows.slice(0, RB_CAP)){
    const code = r[C.code];
    if(!rb.payer.trim() && !rb.plan.trim() && code !== last){
      last = code;
      out.push(`<tr class="rb-code"><td colspan="8">${esc(code)}${med[code] ? ` <span class="small muted">Medicare Part B allowed ${money2(med[code])} in ${year}</span>` : ''}</td></tr>`);
    }
    out.push(`<tr><td>${esc(code)}</td><td>${esc(r[C.payer])}</td><td>${esc(r[C.plan])}</td>${imNum(n0(r[C.lines]))}
      ${imNum(`<b>${money2(r[C.collected_avg_cents])}</b> <span class="muted">(${money2(r[C.allowed_avg_cents])})</span>`)}
      ${imNum(r[C.year_allowed_median_cents] == null ? '<span class="muted">none this year</span>' : money2(r[C.year_allowed_median_cents]))}${imNum(share(r))}<td class="small">${rbGap(r, C)}</td></tr>`);
  }
  const heads = ['Code', 'Payer', 'Plan', '#Lines', '#Collected (allowed) per unit', "#This year's median allowed", '#vs Medicare', 'Short of allowed, all lines'];
  return `${rbAnswer(rb, rows, C)}<div class="panel">${rows.length ? imTable(heads, out, 'rb-t') : '<p class="muted">Nothing matches. Clear a box to see more.</p>'}
    <div class="small muted">${rows.length > RB_CAP ? `Showing the first ${n0(RB_CAP)} of ${n0(rows.length)} rows. Type a code or insurer to narrow it.` : `${plural(rows.length, 'row', 'rows')}.`}</div></div>`;
}
// every line of the store once, in the table or in the one reason it was left out
function rbEvery(d){
  const info = d.info || {}, twice = info.copies_lines;
  return `<div class="panel"><b>Every line accounted for</b>
    <p class="small muted">Each remittance line in the store is counted once, in the table or in the one reason it was left out. These add up to the store's ${rbLines(info.lines || 0)} and ${money2(info.paid_cents)} paid, to the cent.${twice ? ` Not counted twice: ${rbLines(twice)} (${money2(info.copies_paid_cents)} paid) on earlier copies of remittances the payer sent again. Their claims are counted once, on the copy that stands.` : ''}</p>
    ${imTable(['Lines', '#Count', '#Insurer paid'], (d.recon || []).map(([b, n, c]) => `<tr><td>${esc(b)}</td>${imNum(n0(n))}${imNum(money2(c))}</tr>`), 'rb-t')}</div>`;
}
function rbHtml(where){
  const rb = rbHeld(), d = rb.data;
  const head = where === 'view' ? '' : `<div class="panel rb-head"><h2 tabindex="-1">${RB_NAME}</h2><p class="small muted">${rbLead(d, where)}</p></div>`;
  const say = words => `<section class="rb-book im-page" data-where="${where}">${head}<div class="panel"><p class="muted">${words}</p></div></section>`;
  if(!d) return say(rb.failed ? `${esc(rb.failed)} <button type="button" class="small" data-rb="again">Try again</button>` : 'Reading the averages.');
  if(!d.ready) return say(d.error ? "The rate book could not be built in the last run. The Data tab's logs say why; the next run tries again." : 'The rate book is built by the next analysis run. Come back once it has run.');
  const at = Object.fromEntries(d.columns.map((c, i) => [c, i])), names = k => [...new Set(d.rows.map(r => r[at[k]]))].sort();
  return `<section class="rb-book im-page" data-where="${where}">${head}
    <div class="panel rb-bar no-print">
      ${Object.entries(RB_BOXES).map(([k, [label, eg]]) => `<label class="small">${label}<br><input data-rb="${k}" data-im="rb-${k}" list="rb-${k}s" value="${esc(rb[k])}" placeholder="${eg}" autocomplete="off"></label><datalist id="rb-${k}s">${names(k).map(x => `<option value="${esc(x)}">`).join('')}</datalist>`).join('')}
      <button type="button" data-rb="clear">Clear</button>
      <button type="button" data-rb="help" aria-expanded="${rb.help}" title="What these numbers mean" aria-label="What these numbers mean">i</button>
    </div>
    <div class="panel small rb-help"${rb.help ? '' : ' hidden'}>${RB_HELP.map(([b, words], i) => `<p><b>${b}</b> ${words}${i === RB_HELP.length - 1 ? ' ' + RB_CHECK[where]() : ''}</p>`).join('')}</div>
    <div class="rb-out">${rbFound(rb)}</div>${rbEvery(d)}</section>`;
}
// Where it stands under something else: drawn with what is held, and asked for when nothing is, or nothing newer
function rbUnder(where){
  const rb = rbHeld();
  if(!rb.asking && !(rb.data && rb.data.ready && Date.now() - rb.at < RB_AGAIN_MS)) rbAsk();
  return rbHtml(where);
}
async function rbAsk(){
  const rb = rbHeld();
  rb.asking = true; rb.failed = '';
  try { rb.data = await api('/api/ratebook'); rb.at = Date.now(); }
  catch(e){ rb.failed = e.status ? e.message : 'The site did not answer just now.'; }
  rb.asking = false;
  const el = document.querySelector('.rb-book'), out = el && el.querySelector('.rb-out');
  if(out && rb.data && rb.data.ready) out.innerHTML = rbFound(rb);       // a person already typing keeps the box they are in
  else if(el){
    const here = !!document.activeElement.closest('.rb-head');
    el.outerHTML = rbHtml(el.dataset.where);
    if(here) rbTitle();
  }
}
const rbTitle = () => { const h = document.querySelector('.rb-head h2'); h.focus({preventScroll: true}); h.scrollIntoView({block: 'start'}); };
// #rates on a locked page: the averages are what was asked for, so they come into sight and the password's box waits
function rbLand(){
  if(!state.imAt || state.imAt.view !== 'book') return;
  state.imAt = null;
  rbTitle();
}
document.addEventListener('input', e => {
  const book = e.target.closest && e.target.closest('.rb-book'), k = e.target.dataset ? e.target.dataset.rb : '';
  if(!book || !RB_BOXES[k]) return;
  const rb = rbHeld();
  rb[k] = e.target.value;
  book.querySelector('.rb-out').innerHTML = rbFound(rb);       // the boxes stay as they are: nobody loses their place in one
});
document.addEventListener('click', e => {
  const b = e.target.closest && e.target.closest('.rb-book button[data-rb]'), rb = rbHeld();
  if(!b) return;
  const book = b.closest('.rb-book');
  if(b.dataset.rb === 'again'){ rbAsk(); book.outerHTML = rbHtml(book.dataset.where); return; }
  if(b.dataset.rb === 'help'){ rb.help = !rb.help; book.querySelector('.rb-help').hidden = !rb.help; b.setAttribute('aria-expanded', String(rb.help)); return; }
  for(const k of Object.keys(RB_BOXES)){ rb[k] = ''; book.querySelector(`input[data-rb="${k}"]`).value = ''; }
  book.querySelector('.rb-out').innerHTML = rbFound(rb);
});

/* ------------------------------------------------------------------ one of the pages of Insurers */
IM_VIEWS.book = {at: '/api/ratebook', prints: true, name: () => RB_NAME, ask: () => ({}),
  html: im => { const rb = rbHeld(); rb.data = im.now.data; rb.at = Date.now(); return imHead(RB_NAME, rbLead(rb.data, 'view')) + rbHtml('view'); }};
IM_ACTS.book = () => imGo({view: 'book', data: rbHeld().data});
// #rates (index.html render), typed or a bookmark, while Insurers is on the screen: a step in from what is open there, as the button's press is, but
// one that the browser's history has already. Says whether that was so: on another page, or a locked one, render opens them
function rbTyped(){
  const im = state.im;
  if(!im || !im.el.isConnected) return false;
  state.tab = 'insurers';
  if(im.now.view !== 'book') imGo({view: 'book', data: rbHeld().data}, true);
  else { history.replaceState({im: im.trail.length}, '', '#insurers'); history.back(); }       // open already: the browser's step was one too many
  return true;
}
IM_MORE.push({act: 'book', words: RB_NAME});
