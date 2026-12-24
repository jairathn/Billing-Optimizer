/* The surgery center's own fees, from EMA's books (insurer_center.py): what each insurer allows the center for a code, against
   Medicare's fee for a surgery center, and what EMA shows open on its bills.
   A page of the Insurers map: it adds its view, presses and box to the tables of insurers.js, and its button to the list where a
   center's bill is on file. */

// (each word of the two folds is a rule of insurer_center.py)
const SC_HOW = d => `The center's bills are the claims EMA marks as the facility's, and those EMA holds beside a surgeon's bill of the same patient, day and code. A price is what the first insurer allowed for one unit: its own part plus the patient's, on lines it paid and did not take back. What a second insurer allowed is never a price. A service billed again is counted once. The second and later procedures of an operation can be paid at half, so the price of such a code is read where it was the largest procedure of the day. A price needs at least 5 lines, and at least 60% of them at the same amount. Medicare's fee is the one it publishes for a surgery center in ${d.place}, the same as on the ASC final rule page. What Medicare's fee would bring is what the year's services would have been allowed at it, less what they were. No code is compared with more than the center's own average charge for it, because no insurer pays more than it is charged. Drugs, skin substitutes and radiation are in the money allowed, and in no percent. An insurer with fewer than 11 patients at the center in the year is added up with others and not named.`;
const SC_CANNOT = "Why a bill was denied, or why a balance is still open: the reasons are on the center's remittances, and those do not come here. What the center's contracts say: these are the prices the insurers paid, not the prices they agreed to. A center's bill that EMA does not mark as the facility's, and that stands beside no surgeon's bill, is not known as the center's and is not on this page. A service nobody has paid yet, or that was all the patient's share, tells no price.";
const SC_WHY = "RemitWatch cannot say why it is open, because the center's remittances do not come to it. They would with the center's 835 files in the Dropbox folder RemitWatch reads, or with a TriZetto login of the center's own: ask whoever set up your remittance files. Until then this is worked in EMA. It makes no item on the Worklist.";
const scDay = day => imLongDay(day, {day: 'numeric'});
const scLines = n => plural(n, 'line', 'lines');
const scFee = d => d.fee_years.includes(d.year);         // Medicare's fees of the year shown are on file: without them there is nothing to compare with
const scName = i => esc(i.name) + (i.folded ? ` (${n0(i.folded)})` : '');

/* ------------------------------------------------------------------ prices */
// Whatever it says is true of every row of the table under it: that has insurers no practice negotiates with, and small ones added up under no name
function scLead(d){
  const l = d.lead, told = d.insurers.filter(i => i.pct != null), small = told.filter(i => i.fold && i.negotiable === 'yes'), below = small.filter(i => i.pct < 1);
  const card = (head, text, more) => `<div class="panel act im-lead"><div><h2>${head}</h2><p>${text}</p></div>${more || ''}</div>`;
  const together = below.length ? ` Small insurers together pay under Medicare's fee: ${below.map(i => `${scName(i)}, at <b>${imPct(i.pct)}</b>`).join('; ')}.` : '';
  if(!l) return !scFee(d) ? '' : card(!told.length ? 'No insurer can be compared yet' : small.length ? 'No insurer named here that you can negotiate with can be compared yet' : 'No insurer you can negotiate with can be compared yet',
    `A price is compared once at least 5 lines tell it and most of them agree. The table shows what each insurer allowed so far.${together}`);
  const on = s => `on ${plural(s.compared_operations, 'operation', 'operations')}`, open = s => imBtn('scpayer', `Its codes`, {payer: s.payer_id, lead: 1}, 'primary', ` aria-label="The codes of ${esc(s.name)}"`);
  const u = l.under, over = l.over ? ` Of those insurers, ${esc(l.over.name)} is furthest over it, at <b>${imPct(l.over.pct)}</b>, ${on(l.over)}.` : '';
  const some = d.insurers.filter(i => !i.fold && i.negotiable === 'yes' && i.below_cents > 0), less = some.length ? ` For some codes ${some.length === 1 ? esc(some[0].name) + ' pays' : 'some of them pay'} less: the table shows how much, where it pays less.` : '';
  if(!u) return card("No insurer named here that you can negotiate with pays under Medicare's fee over all its codes", `As far as prices can be read.${over}${less}${together}`, l.over ? open(l.over) : '');
  const held = d.insurers.find(i => i.payer_id === u.payer_id), charge = held && held.codes.some(c => c.at_charge && c.pct != null) ? ', or of your own average charge where that is lower,' : '';
  const parts = u.above_cents ? ` That is ${imSigned(u.below_cents)} where it pays less, and ${imSigned(u.above_cents)} where it pays more.` : '';
  return card(`Of the insurers named here that you can negotiate with, ${esc(u.name)} is furthest under Medicare's fee`, `It allowed the center <b>${imPct(u.pct)}</b> of Medicare's surgery center fee${charge} in ${esc(d.year)}, ${on(u)}. At ${charge ? 'that' : "Medicare's fee"} those services would have been allowed <b>about ${imAbout(u.below_cents + u.above_cents)} more</b>, the patients' part included.${parts} This is a contract question: none of it can be appealed.${over}`, open(u));
}
function scInsurers(d, now){
  if(!d.insurers.length) return '<p class="im-line">No insurer has enough patients at the center in this year to be shown.</p>';
  const fee = scFee(d), rows = d.insurers.map(i => {
    const kind = i.fold ? '' : PAYER_LABEL[i.kind] || '', on = now.payer === i.payer_id;
    const under = [kind, fee && i.note].filter(Boolean).map(x => `<span class="sub">${esc(x)}</span>`).join('');
    return `<tr class="im-go${on ? ' is-open' : ''}"><td>${imBtn('scpayer', scName(i), {payer: i.payer_id}, 'link', ` aria-expanded="${on}"`)}${under}</td>${imNum(n0(i.patients))}${imNum(n0(i.operations))}${imNum(money(i.allowed_cents))}${fee ?
      imNum(imPct(i.pct)) + imNum(i.below_cents == null ? '–' : imSigned(i.below_cents)) + imNum(i.above_cents == null ? '–' : imSigned(i.above_cents)) + imNum(imMoved(i.next_change)) : ''}</tr>`; });
  return imTable(['Insurer', '#Patients', '#Operations', '#Allowed', ...(fee ? ["#Of Medicare's fee", "#At Medicare's fee, where it pays less", '#Where it pays more', `#Medicare's fee in ${Number(d.year) + 1}`] : [])], rows, 'pvt sc-payers');
}
const scSaid = words => `<span class="sc-said">${words}</span>`;            // a sentence where a figure would stand
// (insurer_center.PRICE_FROM, word for word)
const SC_BESIDE = {beside: 'Paid only beside a larger procedure of the day, so its full price is not known.', mostly: 'Its usual amount was paid only beside other procedures of the day, so its full price is not known.'};
function scPrice(c){
  if(c.price_from === 'differ') return scSaid(imDiffer(c.amounts));
  if(SC_BESIDE[c.price_from]) return scSaid(SC_BESIDE[c.price_from]);
  if(c.price_cents == null) return '<span class="muted">too few payments</span>';
  return `<span class="im-price">${money2(c.price_cents)}</span><span class="sub">on ${scLines(c.price_lines)}</span>`;
}
function scCodes(d, now){
  const i = d.insurers.find(x => x.payer_id === now.payer);
  if(!i) return '';
  const fee = scFee(d), rows = i.codes.map(c => `<tr><td>${esc(c.code) || 'No code'}<span class="sub">${esc(c.family)}</span>${c.note ? `<span class="sub">${esc(c.note)}</span>` : ''}</td>${imNum(n0(c.units))}${imNum(scPrice(c))}${!fee ? '' :
    imNum(c.fee_cents == null ? scSaid(esc(c.no_fee)) : money2(c.fee_cents)) + imNum(imPct(c.pct) + (c.at_charge ? `<span class="sub">of your own charge, ${money2(c.against_cents)}</span>` : ''))
    + imNum(imSigned(c.gain_cents)) + imNum(c.next_cents == null ? '–' : `${money2(c.next_cents)}${c.next_change == null ? '' : `<span class="sub">${imMoved(c.next_change)}</span>`}`)}</tr>`);
  return `<section class="sc-codes"><div class="sec-head"><h2 id="scCodes" tabindex="-1">${scName(i)}: ${plural(i.codes.length, 'code', 'codes')} in ${esc(d.year)}</h2><span class="im-ctl">${imBtn('scpayer', 'Close', {payer: i.payer_id, shut: 1}, 'small')}</span></div>${
    i.codes.length ? imTable(['Code', '#Units', '#Allowed for one unit', ...(fee ? [`#Medicare ${esc(d.year)}`, "#Of Medicare's fee", "#The year at Medicare's fee", `#Medicare ${Number(d.year) + 1}`] : [])], rows)
      : '<p class="im-text">It has paid nothing in this year that tells a price.</p>'}</section>`;
}

/* ------------------------------------------------------------------ what is open */
function scOpen(d){
  const o = d.open, ages = r => [r.new_cents, r.year_cents, r.old_cents].map(c => imNum(money(c))).join(''), heads = ['#Up to 90 days old', '#Up to a year', '#Older'];
  const said = [
    o.patient_cents ? `Up to ${money(o.patient_cents)} of it may be paid already: patients paid that much for the same code and day, and EMA's report does not say whether it was for the center's bill or the surgeon's.` : '',
    o.credit_lines ? `${scLines(o.credit_lines)} ${o.credit_lines === 1 ? 'has' : 'have'} more paid or written off than was billed, ${money(-o.credit_cents)} in all. That is not taken off here.` : '',
    o.left_lines ? `Not counted, because the claim is void or it is another bill of a service that is counted once: ${money(o.left_cents)} on ${scLines(o.left_lines)}.` : ''].filter(Boolean);
  const none = 'Nothing that is counted here is open';
  if(!o.lines) return `<div class="sec-head"><h2>What is open on the center's bills</h2></div><p class="im-text">${said.length ? `${none}. ${said.join(' ')}` : 'EMA shows nothing open on them.'}</p>`;
  return `<div class="sec-head"><h2>What is open on the center's bills: ${money(o.cents)}</h2></div>
    <p class="im-text">This is what EMA still shows open on ${scLines(o.lines)}. Its age runs from the day of service to the day of the report. ${SC_WHY}</p>
    ${imTable(['Services of', '#Open', '#Lines', ...heads], o.years.map(y => `<tr><td>${esc(y.year)}</td>${imNum(money(y.cents))}${imNum(n0(y.lines))}${ages(y)}</tr>`))}
    ${o.insurers.length ? `<h3>By insurer, services of ${esc(d.year)}</h3>
    ${imTable(['Insurer', '#Open', '#Lines', "What EMA's status says", ...heads], o.insurers.map(i => `<tr><td>${esc(i.name)}</td>${imNum(money(i.cents))}${imNum(n0(i.lines))}<td>${
      i.statuses.map(s => `<div>${esc(s.words)}: ${money(s.cents)} on ${scLines(s.lines)}</div>`).join('') || imNone}</td>${ages(i)}</tr>`), 'pvt sc-open')}` : `<p class="im-text">${none} for services of ${esc(d.year)}.</p>`}
    ${said.length ? `<p class="im-text">${said.join(' ')}</p>` : ''}`;
}

/* ------------------------------------------------------------------ the page */
const SC_FROM = "The center's own bills are paid to another payee, so their remittances do not come to RemitWatch. These figures are from EMA's books: its Production report.";
// (an old report is said the way the other pages say it: how old, and what is missing because of it)
const scOld = d => !d.old ? '' : `<div class="notice">${d.as_of ? `EMA's Production report is ${plural(d.days_old, 'day', 'days')} old. Nothing billed or paid after ${scDay(d.as_of)} is in these figures.`
  : "The day of EMA's newest Production report is not known, so these figures may be old."} <a href="/upload">Upload a new one</a>.</div>`;
function scHtml(im){
  const now = im.now, d = now.data;
  if(!d.center) return imHead('Surgery center', SC_FROM, d) + `<p class="im-line">${esc(d.why)}${d.as_of || d.failed ? '' : ' <a href="/upload">The Upload page</a> says how to pull it.'}</p>`;
  const sum = k => d.uses.reduce((n, u) => n + u[k], 0);
  const every = imTable(['What the line is', '#Lines', '#Insurers paid'], d.uses.map(u => `<tr><td>${esc(u.words)}</td>${imNum(n0(u.lines))}${imNum(money2(u.paid_cents))}</tr>`)
    .concat(`<tr class="im-all"><td><b>Every line of ${esc(d.year)}</b></td>${imNum(n0(sum('lines')))}${imNum(money2(sum('paid_cents')))}</tr>`));
  return imHead('Surgery center', `${SC_FROM}${d.as_of ? ` The newest one was made on ${scDay(d.as_of)}.` : ''}`, d) + `<div class="sc-page">${scOld(d)}`
    + `<div class="filters im-ctl"><label class="small">Services of ${d.years.length > 1 ? `<select data-im="scyear">${d.years.map(y => imOption(y, y, y === d.year)).join('')}</select>` : `<b>${esc(d.year)}</b>`}</label></div>`
    + (scFee(d) ? '' : `<p class="im-text">Medicare's surgery center fees are on file for ${d.fee_years.map(esc).join(' and ')}. The prices of ${esc(d.year)} are shown without a comparison.</p>`)
    + scLead(d) + scInsurers(d, now) + scCodes(d, now)
    + `<p class="im-text">Medicare's fees for the coming year, and what they do to your own cases, are on the ASC final rule page. ${imBtn('scasc', 'Open the ASC final rule page')}</p>` + scOpen(d)
    + `<div class="im-folds">${imFold(now, 'sclines', 'Every line accounted for', `<p class="im-text">Every line of the center's bills in EMA's report is counted once, in the first row that fits it.</p>${every}`)}${
      imFold(now, 'schow', 'How these figures are worked out', `<p class="im-text">${esc(SC_HOW(d))}</p>`)}${imFold(now, 'sccannot', "What EMA's books cannot tell", `<p class="im-text">${esc(SC_CANNOT)}</p>`)}</div></div>`;
}
IM_VIEWS.center = {html: scHtml, ask: x => ({year: x.year}), name: () => 'Surgery center'};
IM_CHANGES.scyear = (b, now) => { now.year = b.value; return imLoad(now); };
Object.assign(IM_ACTS, {
  center: () => imGo({view: 'center'}),
  // An insurer's codes stand under the table: opened, they are brought into sight, since the table can be longer than the screen
  scpayer: (x, now) => {
    const shut = now.payer === x.payer && !x.lead;
    now.payer = shut ? null : x.payer;
    imDraw();
    const to = shut ? state.im.el.querySelector(`[data-im="scpayer"][data-payer="${x.payer}"][aria-expanded]`) : document.getElementById('scCodes');
    if(to){ to.focus({preventScroll: true}); to.scrollIntoView({block: 'nearest'}); }
  },
  // (the ASC page is a view of the Calculator, with no address of its own)
  scasc: () => { state.calc = Object.assign(state.calc || {}, {view: 'asc'}); goTab('calculator'); },
});

// The button on the list stands only where a center's bill is on file, or where the analysis failed to look. That is asked once, after the list has its own answer; only the yes or no
// is kept, never the figures, since the lock (providers.js pvForget) knows nothing of this file
let scKnown = null;             // null: not asked yet, or no answer; then true or false
async function scAsk(){
  if(scKnown != null) return;
  scKnown = false;
  try { const d = await api('/api/insurers/center'); scKnown = !!(d.center || d.failed); } catch(e){ scKnown = null; return; }       // (the list is whole without it: asked again the next time)
  if(!scKnown) return;
  IM_MORE.push({act: 'center', words: 'Surgery center'});
  if(imDown) await imDown;
  if(state.im && state.im.now.view === 'list') imDraw();
}
const scList = IM_VIEWS.list.html;
IM_VIEWS.list.html = im => { scAsk(); return scList(im); };
