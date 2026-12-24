/* The practice's contracts with insurers: those on file, one of them code by code, and the form to add one (contracts.py has every field
   of every answer, and the rules; this page only draws them).
   A page of the Insurers map: it adds itself to the tables of insurers.js (IM_VIEWS, IM_MORE, IM_ACTS, IM_ON_PLAN...).

   What is typed into the form is in the view's `add`, its file too: the file stays in the browser, is read again whenever a choice
   changes, and is sent once more to be saved. The lock drops it with all of state.im. What a person is asked once more is in the view's
   `ask`. Both get the sentence of a refusal (`said`), and keep what was typed. */

// the words of contracts.py's own tables (tests/test_contracts_page.py keeps them the same)
const CT_COLUMNS = {code: 'Billing code', modifier: 'Modifier (26 or TC)', office: 'Fee in the office', facility: 'Fee in a facility', every: 'Fee, the same everywhere', none: 'Not used'};
const CT_PLACES = {'': 'Everywhere', office: 'Office', facility: 'Facility'};
const CT_STATES = {draft: () => 'Draft', ahead: c => `Starts ${dayName(c.starts)}`, now: () => 'In use', past: c => `Ended ${dayName(c.ends)}`};
const CT_FROM = {file: 'A file of fees', text: 'Fees pasted as text', percent: "A percent of Medicare's fee"};
// what the form takes: the percents, the letters of a name and of a note, the exceptions, and the megabytes of a file
const CT_PCT = [1, 1000], CT_PA = [50, 100], CT_NAME = 80, CT_NOTE = 500, CT_EXCEPT = 20, CT_MB = 10;
const CT_HOW = "Each payment at full price is checked against the contract's fee for its code, part and place, or against your own charge where that is lower: no insurer pays more than you charge. It is as agreed when what was allowed for one unit is within 1% of that. Full price means the insurer paying first, the first procedure of the day, and no modifier that changes the price. Only payments for services inside the contract's dates count, and they reach at most 24 months back. A PA or NP is checked against their share of the fee. Where the remittance does not say who the clinician was, a payment is short only when it is under the PA and NP fee. Where two contracts have a fee for a code, the one for one plan counts first, then the one for a price list, then the one for every plan of the insurer. What was paid over a fee is never taken off what was short.";
const ctHow = now => imFold(now, 'ctHow', 'How a payment is checked against a contract', `<p class="im-text">${esc(CT_HOW)}</p>`);

/* ------------------------------------------------------------------ a contract in words */
const ctState = c => (CT_STATES[c.contract_state] || CT_STATES.draft)(c);
const ctDates = c => c.ends ? `${dayName(c.starts)} to ${dayName(c.ends)}` : `From ${dayName(c.starts)}`;
const ctWhom = c => (c.scope === 'list' ? 'the price list ' : '') + esc(c.scope_words);
const ctPrices = c => esc(c.prices_words) + (c.except || []).map(x => `, ${esc(x.pct)}% for ${esc(x.codes)}`).join('');
const ctAnd = words => [words.slice(0, -1).join(', '), ...words.slice(-1)].filter(Boolean).join(' and ');
const ctUpper = s => s.charAt(0).toUpperCase() + s.slice(1);
const ctStamp = t => new Date(t).toLocaleDateString('en-US', {month: 'short', day: 'numeric', year: 'numeric'});
const ctOpen = c => imBtn('contract', esc(c.name), {contract: c.contract_id});
// how the payments compare with it, in sentences: Of 71 payments for services from Jan 5, 2026 to Nov 28, 2026, 64 were as agreed...
const ctWere = n => `${n0(n)} ${n === 1 ? 'was' : 'were'}`;
function ctFits(k){
  const of = `for ${k.from === k.to ? `services on ${dayName(k.to)}` : `services from ${dayName(k.from)} to ${dayName(k.to)}`}`;
  if(k.at_n === k.lines) return k.lines === 1 ? `The one payment ${of} was as agreed.` : `All ${n0(k.lines)} payments ${of} were as agreed.`;
  return `Of ${plural(k.lines, 'payment', 'payments')} ${of}, ${k.at_n ? ctWere(k.at_n) : 'none was'} as agreed. ${
    k.under_n ? `<b>${ctWere(k.under_n)} under it, ${imLess(k.short_cents)} short in all.</b>` : 'None was under it.'}${k.over_n ? ` ${ctWere(k.over_n)} over it, by ${imLess(k.over_cents)} in all.` : ''}`;
}
const ctWithout = k => k.without_codes ? ` It has no fee for ${plural(k.without_codes, 'code that was', 'codes that were')} paid in those days (${imLess(k.without_cents)} allowed), so this contract says nothing of ${k.without_codes === 1 ? 'it' : 'them'}.` : '';
// second procedures of a day paid at about half: beside the check, so that nobody takes them for short payments
const ctHalves = k => k.half_n ? ` ${plural(k.half_n, 'more payment', 'more payments')} ${k.half_n === 1 ? 'was' : 'were'} for a procedure done beside another one that day, and came to about half its usual price, as insurers pay a second procedure. ${k.half_n === 1 ? 'It is' : 'They are'} not counted here.` : '';
// payments it has a fee for too, which a contract that counts first checks: that one is named, so that nobody reads that there are none
function ctElsewhere(c, here){
  const n = c.elsewhere.reduce((sum, x) => sum + x.lines, 0), more = c.check ? 'more ' : '';
  return n ? ` ${plural(n, more + 'payment', more + 'payments')} it has a fee for${here} ${n === 1 ? 'is' : 'are'} checked against ${ctAnd(c.elsewhere.map(ctOpen))}, which ${c.elsewhere.length === 1 ? 'counts' : 'count'} first.` : '';
}
const ctNoCheck = 'No payment can be checked against it yet: none is on file at full price for a service inside its dates and a code it has a fee for.';
// all that a contract's payments say of it: on its own page, and of one plan's payments on that plan's page (`here`, and what is said there where none can be checked)
const ctFound = (c, here, none) => (c.check ? ctFits(c.check) + ctHalves(c.check) + ctElsewhere(c, here) + ctWithout(c.check)
  : c.elsewhere.length ? `${ctElsewhere(c, here)} No other payment${here} can be checked against it yet.` : none).trim();
const ctDoubt = k => !!k && 2 * k.at_n < k.lines;       // most payments were another amount: the fees may be another plan's, or the days wrong

/* ------------------------------------------------------------------ every contract on file */
function ctAllHtml(im){
  const now = im.now, d = now.data;
  const head = imHead('Your contracts', "Add the prices you agreed with an insurer, and each payment for a service inside the contract's dates is checked against them. The pages then say how many payments were as agreed, and how much the others were short.", d,
    now.add ? '' : imBtn('ctadd', 'Add a contract', {}, 'primary'));
  if(now.add) return head + ctFormHtml(now.add, d);
  const row = c => `<tr class="im-go"><td>${ctOpen(c)}</td><td>${ctUpper(ctWhom(c))}${c.plans_n ? '' : '<span class="sub">no plan on file fits it any more, so it is compared with nothing</span>'}</td><td>${ctPrices(c)}</td><td>${ctDates(c)}</td><td>${ctState(c)}</td>${
    imNum(c.check ? n0(c.check.lines) : c.elsewhere.length ? 'none<span class="sub">another contract counts first</span>' : 'none yet')}${imNum(c.check ? n0(c.check.under_n) : imNone)}${imNum(c.check ? imLess(c.check.short_cents) : imNone)}</tr>`;
  return head + (d.contracts.length ? imTable(['Contract', 'For', 'Prices', 'Dates', 'State', '#Payments checked', '#Under it', '#Short'], d.contracts.map(row), 'pvt ct-all')
      + (d.contracts.some(c => c.contract_state === 'draft') ? '<p class="im-text">No page compares with a draft. Open it to see how it fits what was paid, and to use it.</p>' : '')
    : `<div class="panel ct-none"><h2>No contract is on file yet</h2><p>With one, the page says, payment by payment, whether you were paid what was agreed. For that it needs the contract's fee schedule: the insurer sends it when you ask for it, or its provider portal has it.</p></div>`)
    + (d.removed_n ? `<p class="im-text">${plural(d.removed_n, 'contract was', 'contracts were')} removed. No page compares with ${d.removed_n === 1 ? 'it' : 'them'}.</p>` : '')
    + `<div class="im-folds">${ctHow(now)}</div>`;
}

/* ------------------------------------------------------------------ adding one */
const ctNew = more => Object.assign({ctof: '', ctwhom: 'all', ctstarts: '', ctends: '', ctfrom: 'file', file: null, cttext: '', ctsheet: null, columns: null, got: null, stale: false,
  ctpct: '', ctyear: '', except: [], ctpa: '85', ctname: '', ctnote: '', said: '', bad: '', busy: ''}, more);
// Is what the page shows what was read? Not after a choice that was refused: it is read once more before it can be saved
const ctUnread = add => add.ctfrom !== 'percent' && (!add.got || add.stale);
const ctTarget = (add, d) => d.targets.find(t => `${t.insurer_id}|${t.lob}` === add.ctof);
// the plan or price list chosen may not be there any more, or never was (small plans together are no plan of their own): then every plan
function ctWhomOf(add, t){
  const [kind, id] = add.ctwhom.split('|'), one = t && (kind === 'plan' ? t.plans.find(p => p.plan_id === id) : kind === 'list' ? t.lists.find(l => l.list_id === id) : null);
  return one ? {kind, id, name: one.name} : {kind: 'all', id: '', name: t ? t.name : ''};
}
// what it is called where the person types no name: Aetna commercial, from Jan 2026
function ctNamed(add, d){
  const name = ctWhomOf(add, ctTarget(add, d)).name, month = monthName(add.ctstarts.slice(0, 7));
  return (name + (name && month ? ', from ' + month : '')).slice(0, CT_NAME);
}
// a box with its name, what helps to fill it, and what is wrong with it (what the page itself finds: `bad` is the box, `said` the sentence)
const ctWrong = (add, k) => add.bad === k ? `<span class="error" id="${k}Bad" role="alert">${esc(add.said)}</span>` : '';
function ctField(add, k, words, box, help){
  const bad = add.bad === k, by = [help && k + 'Help', bad && k + 'Bad'].filter(Boolean).join(' ');
  return `<div class="field"><label for="${k}">${words}</label>${box.replace('<!>', `id="${k}" data-im="${k}"${bad ? ' aria-invalid="true"' : ''}${by ? ` aria-describedby="${by}"` : ''}`)}${ctWrong(add, k)}${help ? `<span class="help" id="${k}Help">${help}</span>` : ''}</div>`;
}
const ctNumber = (value, range, more) => `<input type="number" ${more || '<!>'} min="${range[0]}" max="${range[1]}" step="0.01" inputmode="decimal" value="${esc(value)}">`;
function ctFormHtml(add, d){
  const t = ctTarget(add, d), whom = ctWhomOf(add, t), option = (v, words) => imOption(v, words, v === (whom.kind === 'all' ? 'all' : `${whom.kind}|${whom.id}`)), day = k => `<input type="date" <!> min="2000-01-01" max="2100-12-31" value="${esc(add[k])}">`;
  const part = (words, body) => `<fieldset class="ct-part"${add.busy === 'save' ? ' disabled' : ''}><legend>${words}</legend>${body}</fieldset>`;       // (what is being saved is not changed under it)
  const who = `<div class="field-row">${ctField(add, 'ctof', 'Insurer', `<select <!>>${t ? '' : imOption('', 'Pick an insurer', true)}${d.targets.map(x => imOption(`${x.insurer_id}|${x.lob}`, x.name, x === t)).join('')}</select>`)}${
    t ? ctField(add, 'ctwhom', 'Which of its plans', `<select <!>>${option('all', `Every ${t.name} plan`)}${t.lists.length ? `<optgroup label="One price list">${t.lists.map(l => option(`list|${l.list_id}`, `${l.name} (${plural(l.plans_n, 'plan', 'plans')})`)).join('')}</optgroup>` : ''}${
      t.plans.length ? `<optgroup label="One plan">${t.plans.map(p => option(`plan|${p.plan_id}`, p.name)).join('')}</optgroup>` : ''}</select>`, 'The plans of a price list are paid the same prices.') : ''}</div>`;
  const dates = `<div class="field-row">${ctField(add, 'ctstarts', 'Its first day', day('ctstarts'))}${ctField(add, 'ctends', 'Its last day, if it has one', day('ctends'))}</div><p class="im-text">Only payments for services on these days are checked.</p>`;
  const from = `<div class="ct-from">${Object.entries(CT_FROM).map(([k, w]) => `<label class="check-row"><input type="radio" name="ctfrom" data-im="ctfrom" data-k="${k}" value="${k}"${add.ctfrom === k ? ' checked' : ''}> ${w}</label>`).join('')}</div>`;
  const file = `<div class="field"><div class="ct-file">${imBtn('ctpick', add.file ? 'Choose another file' : 'Choose a file', {}, ' ')} <span class="ct-named">${add.file ? esc(add.file.name) : 'CSV, Excel (.xlsx), or a PDF whose text can be marked and copied'}</span>
      <input type="file" class="sr-only" data-im="ctfile" tabindex="-1" aria-hidden="true" accept=".csv,.tsv,.txt,.xlsx,.pdf"></div>${ctWrong(add, 'ctpick')}</div>`;
  const text = ctField(add, 'cttext', 'The fees', `<textarea <!> rows="6" spellcheck="false" placeholder="99213, 112.00&#10;11102, 26, 45.50">${esc(add.cttext)}</textarea>`, 'One fee a line: the billing code, 26 or TC where it is only that part, then the fee. A table copied from a page or a spreadsheet works too.');
  const percent = `<div class="ct-pct">${ctField(add, 'ctpct', "Percent of Medicare's fee", ctNumber(add.ctpct, CT_PCT))}${
      ctField(add, 'ctyear', 'Of which year', `<select <!>>${imOption('', 'The year of each service', !add.ctyear)}${d.medicare_years.map(y => imOption(y, `${y}, whatever the year of service`, y === add.ctyear)).join('')}</select>`)}</div>
    <p class="im-text">${d.medicare_years.length ? `Medicare's fees of ${esc(ctAnd(d.medicare_years))} are on file.` : "No year of Medicare's fees is on file."} Does your contract go by the fee of another year? Then add its fees as a file.</p>
    ${add.except.map((x, n) => `<div class="ct-pct ct-except"><div class="field"><label for="ctexcodes${n}">Codes with a percent of their own</label><input type="text" id="ctexcodes${n}" data-im="ctexcodes" data-n="${n}" value="${esc(x.codes)}" placeholder="11102-11107, 88305" maxlength="200" autocomplete="off" spellcheck="false"${add.bad === `ctex${n}` ? ' aria-invalid="true"' : ''}></div>
      <div class="field"><label for="ctexpct${n}">Their percent</label>${ctNumber(x.pct, CT_PCT, `id="ctexpct${n}" data-im="ctexpct" data-n="${n}"`)}</div>${imBtn('ctexless', 'Take out', {n}, 'small', ` aria-label="Take out the codes of line ${n + 1}"`)}</div><div class="field">${ctWrong(add, `ctex${n}`)}</div>`).join('')}
    ${add.except.length < CT_EXCEPT ? imBtn('ctexmore', add.except.length ? 'Add more codes' : 'Add codes with a percent of their own', {}, 'small') : ''}`;
  const read = ctUnread(add), busy = add.busy ? ' aria-busy="true"' : '';
  return `<form class="panel ct-form" data-imform="ctadd" novalidate>
    ${part('Whom it is for', who)}${part('Its dates', dates)}
    ${part('Its prices', from + (add.ctfrom === 'percent' ? percent : add.ctfrom === 'text' ? text : file) + (add.ctfrom !== 'percent' && add.got ? ctReadHtml(add) : ''))}
    ${part('PAs and NPs', ctField(add, 'ctpa', 'Percent of these fees they are paid', ctNumber(add.ctpa, CT_PA), 'Medicare pays them 85% of its fee. Type 100 where your contract pays them the full fee.'))}
    ${part('What to call it', `<div class="field-row">${ctField(add, 'ctname', 'Name', `<input type="text" <!> maxlength="${CT_NAME}" value="${esc(add.ctname)}" placeholder="${esc(ctNamed(add, d))}" autocomplete="off">`, 'Left empty, it is called what the box shows.')}${
      ctField(add, 'ctnote', 'Note, if you want one', `<input type="text" <!> maxlength="${CT_NOTE}" value="${esc(add.ctnote)}" autocomplete="off">`)}</div>`)}
    ${add.said && !add.bad ? `<p class="im-bad" role="alert">${esc(add.said)}</p>` : ''}
    <div class="actions"><button class="primary" data-im="ctgo"${busy}>${read ? (add.busy ? 'Reading it' : 'Read it') : add.busy === 'save' ? 'Saving it' : 'Save as a draft'}</button> ${imBtn('ctcancel', 'Cancel')}</div>
    <p class="im-text">${read ? 'Nothing is saved yet. You see first how the fees were read.' : 'A draft is compared with nowhere. Its page opens next and shows how it fits what was paid.'}</p></form>`;
}
// how the file was read: which column is which, the first fees, what is left out and why, and how many of the codes paid have a fee
function ctReadHtml(add){
  const g = add.got, more = (rows, n) => rows.length ? ` Row${n === 1 ? '' : 's'} ${rows.map(n0).join(', ')}${n > rows.length ? ` and ${n0(n - rows.length)} more` : ''}.` : '', out = g.left.reduce((n, l) => n + l.n, 0), c = g.covers;
  const column = x => `<tr><td>${esc(x.head)}</td><td>${x.samples.map(esc).join(', ') || imNone}</td><td><select data-im="ctcolumn" data-n="${esc(x.n)}" aria-label="What the column ${esc(x.head)} is">${Object.entries(CT_COLUMNS).map(([k, w]) => imOption(k, w, k === add.columns[x.n])).join('')}</select></td></tr>`;
  const sheet = g.sheets.length > 1 ? `<label class="small ct-sheet">Sheet <select data-im="ctsheet">${g.sheets.map(s => imOption(s, s, s === add.ctsheet)).join('')}</select></label>` : '';
  const columns = add.columns ? imTable(['Column', 'Its first values', 'What it is'], g.columns.map(column), 'pvt ct-cols') : '';
  // refused: the choice stays, so that it can be changed; the fees of the one before it are not its own
  if(add.stale) return sheet || columns ? `<div class="ct-read"><h2>What to read</h2>${sheet}${columns}</div>` : '';
  return `<div class="ct-read" tabindex="-1"><h2>How it was read</h2>
    <p class="im-line"><b>${plural(g.fees_n, 'fee', 'fees')}</b> on ${n0(g.fees_rows)} of ${plural(g.rows_n, 'row', 'rows')}${g.source ? ` of ${esc(g.source)}` : ''}.${g.fees_n ? '' : ' Say which column is which, or choose another file.'}</p>
    ${sheet}${columns}
    ${g.fees.length ? `<h3>${g.fees_n > g.fees.length ? `The first ${n0(g.fees.length)}, as they would be saved` : 'As they would be saved'}</h3>${imTable(['Code', 'Part', 'Where', '#Fee'], g.fees.map(f => `<tr><td>${esc(f.code)}</td><td>${esc(IM_PARTS[f.part] || f.part)}</td><td>${esc(CT_PLACES[f.place] || f.place)}</td>${imNum(money2(f.cents))}</tr>`), 'pvt ct-fees').replace('im-s ', '')}` : ''}
    ${out ? `<h3>Left out: ${plural(out, 'row', 'rows')}</h3><ul class="ct-left">${g.left.map(l => `<li><b>${plural(l.n, 'row', 'rows')}</b>: ${esc(l.why)}${more(l.rows, l.n)}</li>`).join('')}</ul>` : '<p class="im-text">No row is left out.</p>'}
    <p class="im-line">${!c ? 'Pick the insurer above, and this says how many of the codes it paid have a fee here.' : !c.codes ? 'These plans paid no code at full price in the last months, so nothing can be compared yet.'
      : `${c.with_fee === c.codes ? `All ${plural(c.codes, 'code', 'codes')} these plans paid have a fee here.` : `<b>${n0(c.with_fee)} of the ${plural(c.codes, 'code', 'codes')}</b> these plans paid have a fee here.`}${
        c.without.length ? ` No fee for ${c.without.map(esc).join(', ')}${c.codes - c.with_fee > c.without.length ? ` and ${n0(c.codes - c.with_fee - c.without.length)} more` : ''}.` : ''}${2 * c.with_fee < c.codes ? ' That is less than half: is this the whole fee schedule, and of this insurer?' : ''}`}</p></div>`;
}
// The form as the server takes it. To read a file it needs no more than what the reading goes by; saved is what the person has seen: every column as it
// stands on the page, where a kind of column that is left out is one the file does not have
function ctSent(add, d, saving){
  const whom = ctWhomOf(add, ctTarget(add, d)), percent = add.ctfrom === 'percent', number = x => Number(String(x).trim()), form = new FormData(), about = {kind: percent ? 'percent' : 'fees'};
  if(add.ctof){ const [insurer_id, lob] = add.ctof.split('|'); about.target = Object.assign({insurer_id, lob}, whom.kind === 'all' ? {} : {[whom.kind + '_id']: whom.id}); }
  if(!percent && add.ctsheet != null) about.sheet = add.ctsheet;
  if(!percent && add.columns) about.columns = Object.fromEntries(Object.entries(add.columns).filter(([, k]) => k !== 'none').map(([n, k]) => [k, Number(n)]));
  if(saving) Object.assign(about, {name: add.ctname.trim() || ctNamed(add, d), starts: add.ctstarts, ends: add.ctends, pa_np_pct: number(add.ctpa), note: add.ctnote.trim()},
    percent ? {pct: number(add.ctpct), medicare_year: add.ctyear, except: add.except.filter(x => x.codes.trim() || String(x.pct).trim()).map(x => ({codes: x.codes.trim(), pct: number(x.pct)}))} : {});
  form.append('about', JSON.stringify(about));
  if(add.ctfrom === 'file') form.append('file', add.file); else if(add.ctfrom === 'text') form.append('text', add.cttext);
  return form;
}
// what is still missing: [the box, the sentence], or null
function ctMissing(add, saving){
  const pct = (x, [low, high]) => /^\d{1,4}(\.\d{1,2})?$/.test(String(x).trim()) && Number(x) >= low && Number(x) <= high;
  if(add.ctfrom === 'file' && !add.file) return ['ctpick', 'Choose the file with the fees first.'];
  if(add.ctfrom === 'file' && add.file.size > CT_MB * 1024 * 1024) return ['ctpick', `That file is larger than ${CT_MB} MB. Save only the sheet with the fees as a file of its own, and choose that.`];
  if(add.ctfrom === 'text' && !add.cttext.trim()) return ['cttext', 'Paste the fees first.'];
  if(!saving) return null;
  if(!add.ctof) return ['ctof', 'Pick the insurer it is with.'];
  if(!add.ctstarts) return ['ctstarts', 'Type its first day.'];
  if(add.ctends && add.ctends < add.ctstarts) return ['ctends', 'Its last day is before its first day.'];
  if(add.ctfrom === 'percent' && !pct(add.ctpct, CT_PCT)) return ['ctpct', `Type the percent of Medicare's fee, from ${CT_PCT[0]} to ${CT_PCT[1]}, with two decimals at most.`];
  const half = add.ctfrom === 'percent' ? add.except.findIndex(x => (x.codes.trim() || String(x.pct).trim()) && !(x.codes.trim() && pct(x.pct, CT_PCT))) : -1;
  if(half >= 0) return [`ctex${half}`, 'Codes with a percent of their own need both: the codes, and their percent.'];
  if(add.ctfrom !== 'percent' && !add.got.fees_n) return ['', 'No fee could be read, so there is nothing to save. Say which column is which, or choose another file.'];
  if(!pct(add.ctpa, CT_PA)) return ['ctpa', `Type what PAs and NPs are paid of these fees, from ${CT_PA[0]} to ${CT_PA[1]} percent.`];
  return null;
}

/* ------------------------------------------------------------------ one contract */
const CT_CODES = 40;        // rows of the codes' table before all are asked for
function ctOneHtml(im){
  const now = im.now, d = now.data, c = d.contract, k = c.check, draft = c.contract_state === 'draft', ask = now.ask;
  const said = ask && ask.said ? `<p class="im-bad" role="alert">${esc(ask.said)}</p>` : '', busy = ask && ask.busy ? ' aria-busy="true"' : '';
  const sure = (words, yes, no, cls) => `<div class="ct-sure"><p>${words}</p>${said}<div class="actions">${imBtn('ctyes', yes, {}, cls || 'danger', busy)} ${imBtn('ctno', no)}</div></div>`;
  const asked = !ask ? '' : ask.what === 'use' ? sure(`${ctDoubt(k) ? 'Most of those payments were another amount. Use it all the same?' : 'Use it?'} The pages compare with it from then on, and call each payment under it short.`, 'Yes, use it', 'Not yet', 'primary')
    : ask.what === 'remove' ? sure(`Remove ${esc(c.name)}? ${draft ? 'It is only a draft, so no page changes.' : 'No page compares with it after that.'} To have it back you would add it again.`, 'Yes, remove it', 'Keep it')
    : `<form class="ct-sure" data-imform="ctend" novalidate><p>${c.ends ? `Its last day is ${dayName(c.ends)}.` : 'It has no last day.'} Payments for services after the day you type are no longer checked against it.</p>
        <div class="field ct-day"><label for="ctday">It ends on</label><input type="date" id="ctday" data-im="ctday" min="${esc(c.starts)}" max="2100-12-31" value="${esc(ask.ctday)}"></div>${said}
        <div class="actions"><button class="primary" data-im="ctgo"${busy}>Save its last day</button> ${imBtn('ctno', 'Cancel')}</div></form>`;
  const press = asked || `${now.since ? `<p class="im-bad" role="alert">${esc(now.since)}</p>` : ''}<div class="actions">${draft ? imBtn('ctask', 'Use this contract', {k: 'use'}, 'primary') : imBtn('ctask', c.ends ? 'Change its last day' : 'It ends on...', {k: 'end'}, ' ')} ${imBtn('ctask', 'Remove', {k: 'remove'}, 'danger-quiet')}</div>`;
  const fact = (h, words) => words ? `<div><dt>${h}</dt><dd>${words}</dd></div>` : '';
  const facts = `<dl class="ct-facts">${fact('For', ctUpper(ctWhom(c)) + (!c.plans_n ? '. No plan on file fits it any more, so it is compared with nothing.' : c.scope === 'plan' ? '' : ` (${plural(c.plans_n, 'plan', 'plans')} on file now)`))}${fact('Prices', ctPrices(c))}${
    fact('PAs and NPs', c.pa_np_pct === 100 ? 'the full fee' : `${esc(c.pa_np_pct)}% of the fee`)}${fact('Dates', `${ctDates(c)}${c.ends ? '' : ', with no last day'}`)}${fact('Note', c.note ? esc(c.note) : '')}${
    fact('Added', `${ctStamp(c.saved_at)} by ${esc(c.saved_by)}${c.source ? `, from ${esc(c.source)}` : ''}`)}${fact('In use since', c.used_at ? `${ctStamp(c.used_at)}${c.used_by ? ` by ${esc(c.used_by)}` : ''}` : '')}</dl>`;
  // a draft: does it fit what was paid? In use: what it found
  const fit = `<div class="panel act ct-fit"><h2>${draft ? 'How it fits what was paid' : 'What it found'}</h2><p>${ctFound(c, '', ctNoCheck)}</p>${ctDoubt(k) ? `<p class="ct-doubt">Most of them were another amount. The fees may be another plan's, or its dates may be wrong. ${draft ? 'Look at both before you use it.' : 'Look at both before you ask the insurer.'}</p>` : ''}${
    draft && k ? '<p class="im-text">It is checked here as if it were your only contract. Nothing compares with it until you use it.</p>' : ''}${press}</div>`;
  const paidBy = r => r.plans.slice(0, 2).map(p => imBtn('ctwho', esc(p.name), {plan: p.plan_id, code: r.code, part: r.part, place: r.place, clinician: r.clinician}, 'link', ` title="Who is paid what for ${esc(r.code)} at this plan"`)).join('<br>') + (r.plans.length > 2 ? `<span class="sub">and ${n0(r.plans.length - 2)} more</span>` : '');
  const row = r => `<tr><td>${esc(r.code)}</td><td>${esc(r.family)}</td><td>${imWhere(r)}</td><td>${imKind(r)}</td>${imNum(money2(r.fee_cents))}${imNum(money2(r.usual_cents))}${imNum(n0(r.lines))}${imNum(n0(r.under_n))}${
    imNum(r.under_n ? `<span class="im-bad">${imLess(r.short_cents)}</span>` : imLess(0))}${imNum(r.over_n ? `${n0(r.over_n)}, ${imLess(r.over_cents)}` : '0')}<td>${paidBy(r)}</td></tr>`;
  const some = d.rows.length > CT_CODES + 5 && !now.all, shown = some ? d.rows.slice(0, CT_CODES) : d.rows;
  const codes = d.rows.length ? `<div class="sec-head"><h2>Its ${plural(d.rows.length, 'code', 'codes')} with a payment</h2>${d.rows.length > CT_CODES + 5 ? imBtn('all', some ? `Show all ${n0(d.rows.length)}` : `Show the first ${CT_CODES}`, {}, 'small') : ''}</div>
      <p class="im-text">The most short first. A fee is for one unit, for the newest of the services. Press a plan to see who was paid what, and the claims.</p>
      ${imTable(['Code', 'Service', 'Where', 'Clinician', '#Its fee', '#Usually allowed', '#Payments', '#Under it', '#Short', '#Over it', 'Paid by'], shown.map(row), 'pvt ct-codes')}` : '';
  // the codes it has no fee for: another contract in use may have one. What to do about it is said only of those that none has
  const held = d.without_n - d.nowhere_n, addWhole = which => `Where the insurer has a fee for ${which}, add the whole schedule as a new contract and remove this one.`, another = d.without.some(r => r.elsewhere_n);
  const covered = r => r.elsewhere_n >= r.lines ? 'Yes' : r.elsewhere_n ? `For ${n0(r.elsewhere_n)} of ${plural(r.lines, 'payment', 'payments')}` : 'No';
  const without = d.without.length ? imFold(now, 'without', `Codes it has no fee for (${n0(d.without_n)})`, `<p class="im-text">The same plans paid these in those days. ${!held ? `Without a fee this contract says nothing of them. ${addWhole('them')}`
      : !d.nowhere_n ? 'This contract says nothing of them, but another contract in use has a fee for each, and their payments are checked against that.'
      : `This contract says nothing of them. For ${held === 1 ? 'one' : n0(held)} of them another contract in use has a fee, and ${held === 1 ? 'its' : 'their'} payments are checked against that. For the other ${
        d.nowhere_n === 1 ? 'one' : n0(d.nowhere_n)} no contract in use has a fee, or not on all the days. ${addWhole(d.nowhere_n === 1 ? 'it' : 'those')}`}</p>${
      imTable(['Code', 'Service', 'Where', 'Clinician', '#Payments', '#Allowed', ...another ? ['Another contract has a fee'] : []], d.without.map(r => `<tr><td>${esc(r.code)}</td><td>${esc(r.family)}</td><td>${imWhere(r)}</td><td>${imKind(r)}</td>${imNum(n0(r.lines))}${imNum(money(r.allowed_cents))}${another ? `<td>${covered(r)}</td>` : ''}</tr>`))}${
      d.without_n > d.without.length ? `<p class="im-text">The ${n0(d.without.length)} with the most allowed are listed, of ${n0(d.without_n)}.</p>` : ''}`) : '';
  const others = d.others.length ? `<div class="sec-head"><h2>Other contracts for the same plans and days</h2></div><ul class="ct-left">${d.others.map(o => `<li>${ctOpen(o)}: where both have a fee for a code, ${o.first ? 'that one' : 'this one'} counts first.</li>`).join('')}</ul>` : '';
  return imHead(c.name, ctState(c) + (draft ? ': no page compares with it yet.' : '.'), d) + fit + facts + codes + others + `<div class="im-folds">${without}${ctHow(now)}</div>`;
}

/* ------------------------------------------------------------------ on a plan's own page, and as what prices are compared with */
function ctOnPlan(d){
  const p = d.plan, on = d.contracts || [], own = p.lob && p.insurer_id;       // small insurers together: no one contract is for them
  if(!on.length && p.negotiable === 'no') return `<p class="im-text">These are the prices this plan paid. The government sets them, so there is no contract of yours to check them against.</p>`;
  const add = words => own ? imBtn('ctfor', words, Object.assign({of: `${p.insurer_id}|${p.lob}`}, !p.fold ? {whom: `plan|${p.plan_id}`} : p.fold === 'list' ? {whom: `list|${p.list_id}`} : {}), 'small') : '';
  if(!on.length) return `<p class="im-text ct-on">These are the prices this plan paid. No contract of yours is on file for it, so this page cannot say whether it paid what it agreed to. ${add('Add its contract')}</p>`;
  return `<div class="sec-head"><h2>Your contract${on.length > 1 ? 's' : ''}</h2></div>${on.map(c => `<p class="im-line ct-on"><b>${ctOpen(c)}</b>. ${ctState(c)}. ${c.scope === 'plan' ? '' : `For ${ctWhom(c)}. `}${ctPrices(c)}. ${ctDates(c)}.<br>${
      ctFound(c, ' here', c.contract_state === 'ahead' ? 'No payment is checked against it until then.' : 'No payment of this plan can be checked against it: none is on file at full price for a service inside its dates and a code it has a fee for.')}</p>`).join('')}${
    on.every(c => c.contract_state === 'past') ? `<p class="im-text">${on.length > 1 ? 'They have' : 'It has'} ended, so later payments are checked against nothing. ${add('Add the contract that followed it')}</p>` : ''}`;
}
IM_ON_PLAN.push(ctOnPlan);
IM_COMPARED.contract = {
  about: "The percent and the money short are of payments for services inside each contract's dates, at most 24 months back.",
  under: 'Each of these payments was under the fee of a contract you added. Open a plan to see which codes, and check the fee before you ask the insurer to pay the rest.',
  help: ctHow,
  lead: d => {
    const l = d.lead, card = (head, text, button) => `<div class="panel act im-lead"><div><h2>${head}</h2><p>${text}</p></div>${button}</div>`;
    const beside = l && l.unread_n ? ` Nothing is said of ${plural(l.unread_n, 'other: no contract in use covers what it', 'others: no contract in use covers what they')} paid.` : '';
    if(!l) return card('No payment can be checked against a contract yet', 'No contract in use has a fee for what these plans paid inside its dates.', imBtn('contracts', 'Your contracts', {}, 'primary'));
    const many = l.plans_n > 1, who = esc(many ? plansOf(l.insurer, l.payer_kind) : l.name), open = imBtn('plan', `Open ${esc(l.name)}`, {plan: l.plan_id}, 'primary');
    if(!(l.gain_cents > 0)) return card('No payment was under your contracts', `Every payment that could be checked was as agreed or over it.${beside}`, open);
    return card(`Start with ${who}`, `${many ? 'They' : 'It'} allowed <b>${imPct(l.pct)}</b> of what your contract says, on the payments it covers. Those under it were <b>${imLess(l.gain_cents)} short</b> in all.${
      many ? ` The largest part is ${esc(l.name)}: ${imLess(l.plan_gain_cents)}.` : ''} Open it to see which codes, and check the fee before you ask the insurer to pay the rest.${beside}`, open);
  },
};

/* ------------------------------------------------------------------ what a press does */
// What is said where no answer came, or only that of what stands before the site (502, 504). Of a file or a text that was read the page knows that nothing was
// saved. The rest may have been saved and its answer lost on the way: `held.lost` then has the page asked again before anybody goes by what it shows
const ctNoAnswer = e => !e.status || [500, 502, 504].includes(e.status);
function ctUnsure(path, e, file){
  const said = e.status ? e.message : `The site did not answer just now${file ? ', or the file has changed since you chose it' : ''}.`;
  if(path !== 'read') return `${said} It may have been saved. Look at your contracts before you press again.${file ? ' If it is not there, choose the file again.' : ''}`;
  return e.status ? said : `${said} Nothing was saved. ${file ? 'Choose the file again, or try' : 'Try'} again in a moment.`;
}
// Sends what a person did. `held` is what it was typed into. The answer; null where it was refused (`held.changed`: another person changed the contract
// since the page showed it, and nothing was done); undefined where the page was locked, or a newer choice sent, before it came. A reader who has gone on to
// another view is left where they are
async function ctSend(path, body, held){
  const im = state.im, now = im.now, seq = held.seq = (held.seq || 0) + 1, form = body instanceof FormData;
  Object.assign(held, {said: '', bad: '', busy: path}); imDraw();
  let got = null, said = '', changed = false, lost = false;
  try { got = await api('/api/insurers/contracts/' + path, form ? {method: 'POST', body} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)}); }
  catch(e){ changed = e.status === 409; lost = path !== 'read' && ctNoAnswer(e); said = ctNoAnswer(e) ? ctUnsure(path, e, form && body.has('file')) : e.message; }
  if(imDown) await imDown;
  if(state.im !== im || held.seq !== seq) return;
  Object.assign(held, {busy: '', said, changed, lost: held.lost || lost});
  if(im.now === now) imDraw();
  return got;
}
const ctBox = k => state.im && state.im.el.querySelector(k.startsWith('.') ? k : `[data-im="${k}"]`);
const ctLand = k => { const box = ctBox(k); if(box) box.focus(); };
// refused by the page itself: the sentence, and the box it is about
function ctRefuse(add, [bad, said]){
  Object.assign(add, {bad, said}); imDraw();
  if(bad.startsWith('ctex')){ const box = state.im.el.querySelector(`[data-im="ctexcodes"][data-n="${bad.slice(4)}"]`); if(box) box.focus(); } else if(bad) ctLand(bad);
}
async function ctRead(now, add, land){
  const no = ctMissing(add, false);
  if(no) return ctRefuse(add, no);
  const got = await ctSend('read', ctSent(add, now.data, false), add);
  if(got === undefined) return;
  Object.assign(add, got ? {got, stale: false, ctsheet: got.sheet, columns: got.columns.length ? Object.fromEntries(got.columns.map(c => [c.n, c.column])) : null} : {stale: true});
  if(state.im.now !== now) return;
  imDraw();
  if(got && land) ctLand('.ct-read');
}
const ctAgain = (now, add) => { if(add.got && add.ctfrom !== 'percent') return ctRead(now, add); imDraw(); };       // what it covers goes by whom it is for
const ctForget = add => { const had = add.got; Object.assign(add, {got: null, columns: null, ctsheet: null}); return had; };
for(const k of ['ctends', 'ctpct', 'ctpa', 'ctname', 'ctnote']) IM_INPUTS[k] = (b, now) => { pvArmIdle(); imKept(now.add, b); };
Object.assign(IM_INPUTS, {
  ctstarts: (b, now) => { pvArmIdle(); imKept(now.add, b); const name = ctBox('ctname'); if(name) name.placeholder = ctNamed(now.add, now.data); },        // (not drawn again: a year is typed a digit at a time)
  cttext: (b, now) => { pvArmIdle(); imKept(now.add, b); if(ctForget(now.add)) imDraw(); },
  ctday: (b, now) => { pvArmIdle(); now.ask.ctday = b.value; },
  ctexcodes: (b, now) => { pvArmIdle(); now.add.except[b.dataset.n].codes = b.value; },
  ctexpct: (b, now) => { pvArmIdle(); now.add.except[b.dataset.n].pct = b.value; },
});
Object.assign(IM_CHANGES, {
  ctof: (b, now) => { imKept(now.add, b); now.add.ctwhom = 'all'; return ctAgain(now, now.add); },
  ctwhom: (b, now) => { imKept(now.add, b); return ctAgain(now, now.add); },
  ctyear: (b, now) => { imKept(now.add, b); },
  ctfrom: (b, now) => { now.add.ctfrom = b.value; Object.assign(now.add, {said: '', bad: ''}); ctForget(now.add); imDraw(); },
  ctfile: (b, now) => { if(!b.files.length) return; now.add.file = b.files[0]; Object.assign(now.add, {said: '', bad: ''}); ctForget(now.add); imDraw(); ctLand('ctgo'); },
  ctsheet: (b, now) => { now.add.ctsheet = b.value; now.add.columns = null; return ctRead(now, now.add); },       // (its columns are others)
  ctcolumn: (b, now) => {       // one column for each kind: the one that was it before is then not used
    const add = now.add, to = b.value;
    for(const n of Object.keys(add.columns)) if(add.columns[n] === to) add.columns[n] = 'none';
    add.columns[b.dataset.n] = to;
    return ctRead(now, add);
  },
});
Object.assign(IM_SUBMITS, {
  ctadd: async now => {
    const add = now.add;
    if(add.busy) return;
    if(ctUnread(add)) return ctRead(now, add, true);
    const no = ctMissing(add, true);
    if(no) return ctRefuse(add, no);
    ctLand('ctgo');                      // Enter in a box sends the form too: the boxes are shut while it is saved, and what is said of it stands by the button
    const got = await ctSend('save', ctSent(add, now.data, true), add);
    if(!got && (now.add === add || !add.lost)) return;
    if(now.add === add) now.add = null; else if(state.im && state.im.now === now) return imAsk();       // left with Cancel while it was saved: it is on the list
    if(got && state.im.now === now) return imGo({view: 'contract', contract: got.contract_id});
  },
  ctend: now => { const ask = now.ask; if(!ask.ctday){ ask.said = 'Type its last day.'; imDraw(); return ctLand('ctday'); } return ctDone(now, 'end', {day: ask.ctday}); },
});
// What is done to the contract on the page, sent with how it stands there; then the page as it is now. A refusal stays in the question, unless it is that another
// person changed the contract since: then the page shows it as it is now, with what happened (`now.since`) until something is pressed again. So it does where
// the question was closed before its answer came
async function ctDone(now, path, more){
  const ask = now.ask, c = now.data.contract;
  if(ask.busy) return;
  const got = await ctSend(path, Object.assign({contract: c.contract_id, state: c.contract_state, ends: c.ends}, more), ask);
  if(got === undefined || got === null && !ask.changed && now.ask === ask) return;
  Object.assign(now, {ask: null, since: ask.said});
  if(state.im.now !== now) return;
  if(got && path === 'remove') return IM_ACTS.back();
  imDraw(); imFocus(state.im.el, 'title');
  await imAsk();
}
Object.assign(IM_ACTS, {
  contracts: () => imGo({view: 'contracts'}),
  contract: x => imGo({view: 'contract', contract: x.contract}),
  ctadd: (x, now) => { now.add = ctNew(); now.direct = false; imDraw(); ctLand('ctof'); },
  ctfor: x => imGo({view: 'contracts', add: ctNew({ctof: x.of, ctwhom: x.whom || 'all'}), direct: true}),        // from a plan's page: Cancel leads back there
  // (after a save whose answer was lost the list is asked again, also where the form was opened from a plan's page: a draft is on no other page)
  ctcancel: (x, now) => { const lost = now.add.lost; now.add = null; if(now.direct && !lost) return IM_ACTS.back(); imDraw(); ctLand('ctadd'); if(lost) return imAsk(); },
  ctpick: () => ctBox('ctfile').click(),
  ctgo: () => {},       // the form's own button: the press sends the form. (named, so that the focus finds it again)
  ctexmore: (x, now) => { now.add.except.push({codes: '', pct: ''}); imDraw(); const all = state.im.el.querySelectorAll('[data-im="ctexcodes"]'); if(all.length) all[all.length - 1].focus(); },
  ctexless: (x, now) => { now.add.except.splice(Number(x.n), 1); imDraw(); ctLand('ctexmore'); },
  // these change what the pages say, so each is asked once more: the focus then stands on the way out, or in the box
  ctask: (x, now) => { Object.assign(now, {since: '', ask: {what: x.k, ctday: now.data.contract.ends || '', said: '', busy: ''}}); imDraw(); ctLand(x.k === 'end' ? 'ctday' : 'ctno'); },
  ctno: (x, now) => { const {what: k, lost} = now.ask || {}; now.ask = null; imDraw(); const b = [...state.im.el.querySelectorAll('[data-im="ctask"]')].find(e => e.dataset.k === k); if(b) b.focus(); if(lost) return imAsk(); },
  ctyes: (x, now) => ctDone(now, now.ask.what === 'use' ? 'confirm' : 'remove'),
  ctwho: x => imGo({view: 'who', plan: x.plan, code: x.code, part: x.part, place: x.place, clinician: x.clinician}),
});
IM_VIEWS.contracts = {html: ctAllHtml, ask: () => ({}), name: () => 'Your contracts'};
IM_VIEWS.contract = {html: ctOneHtml, ask: x => ({contract: x.contract}), name: v => v.data ? v.data.contract.name : 'The contract'};
IM_MORE.push({act: 'contracts', words: 'Your contracts'});
