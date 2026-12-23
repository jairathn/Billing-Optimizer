/* RemitWatch dashboard: the Rates tab. What each payer allows per unit of each code, and what the practice actually
   collects (the insurer's payment plus the patient's share), by payer and plan type, from /api/rates (remitwatch.ratebook).
   Loaded after features.js and before the inline script in index.html; uses its helpers (api, esc, money2, state).

   The answer is kept in state.rb.data, so typing in the three boxes redraws from memory. */

const RB_CAP = 1500;        // rows drawn at once; the boxes narrow the rest

async function ratesTab(v){
  const rb = state.rb = Object.assign({code: '', payer: '', plan: '', help: false}, state.rb || {});
  rb.el = v;
  if(!rb.data) rb.data = await api('/api/ratebook');
  rbDraw();
}

function rbCol(name){ return rbCol.cols ? rbCol.cols[name] : -1; }

function rbDraw(){
  const rb = state.rb, v = rb.el, d = rb.data;
  rbCol.cols = Object.fromEntries((d.columns || []).map((c, i) => [c, i]));
  if(!d.ready){
    v.innerHTML = `<div class="panel"><b>Rates</b><p class="muted">${d.error ? 'The rate book could not be built in the last run. The Data tab\'s logs say why; the next run tries again.'
      : 'The rate book is built by the next analysis run. Come back once it has run.'}</p></div>`;
    return;
  }
  const C = n => rbCol(n), med = d.medicare || {}, info = d.info || {};
  const uniq = i => [...new Set(d.rows.map(r => r[i]))].sort();
  const want = (val, s) => !val || String(s).toUpperCase().includes(val.toUpperCase());
  const rs = d.rows.filter(r => (!rb.code || String(r[C('code')]).toUpperCase().startsWith(rb.code.toUpperCase())) && want(rb.payer, r[C('payer')]) && want(rb.plan, r[C('plan')]));
  const pct = r => { const m = med[r[C('code')]], y = r[C('year_allowed_median_cents')]; if(!m || y == null) return '';
    const p = Math.round(100 * y / m); return `<span class="${p < 90 ? 'rb-low' : p > 110 ? 'rb-high' : ''}">${p}%</span>`; };
  const gap = r => {
    const n = r[C('lines')], law = r[C('law_gap_cents')], named = r[C('named_gap_cents')], ul = r[C('unexplained_lines')], uc = r[C('unexplained_cents')];
    const parts = [];
    if(ul) parts.push(`<b class="rb-low">${ul.toLocaleString()} line${ul === 1 ? '' : 's'}, ${money2(uc)} with no reason given</b>`);
    if(named) parts.push(`${money2(named)} named reductions`);
    if(law > 0) parts.push(`${money2(law)} Medicare sequestration and quality adjustments`);
    if(law < 0) parts.push(`${money2(-law)} added by quality-program bonuses, net of sequestration`);
    return parts.length ? parts.join('<br>') : (n ? '<span class="muted">none</span>' : '');
  };
  let body = '', last = '';
  for(const r of rs.slice(0, RB_CAP)){
    if(!rb.payer && !rb.plan && r[C('code')] !== last){
      last = r[C('code')];
      body += `<tr class="rb-code"><td colspan="8">${esc(last)}${med[last] ? ` <span class="small muted">Medicare Part B allowed ${money2(med[last])} in ${esc(info.year || '')}</span>` : ''}</td></tr>`;
    }
    body += `<tr><td>${esc(r[C('code')])}</td><td>${esc(r[C('payer')])}</td><td>${esc(r[C('plan')])}</td>
      <td class="num">${r[C('lines')].toLocaleString()}</td>
      <td class="num"><b>${money2(r[C('collected_avg_cents')])}</b> <span class="muted">(${money2(r[C('allowed_avg_cents')])})</span></td>
      <td class="num">${r[C('year_allowed_median_cents')] == null ? '<span class="muted">none this year</span>' : money2(r[C('year_allowed_median_cents')])}</td>
      <td class="num">${pct(r)}</td><td class="small">${gap(r)}</td></tr>`;
  }
  let answer = '';
  if(rb.code && (rb.payer || rb.plan) && rs.length){
    const n = rs.reduce((s, r) => s + r[C('lines')], 0), w = k => Math.round(rs.reduce((s, r) => s + r[C(k)] * r[C('lines')], 0) / n);
    const ul = rs.reduce((s, r) => s + r[C('unexplained_lines')], 0), uc = rs.reduce((s, r) => s + r[C('unexplained_cents')], 0);
    const codes = [...new Set(rs.map(r => r[C('code')]))];
    answer = `<div class="panel"><div class="small muted">${esc(codes.join(', '))} · ${esc(rb.payer || 'any insurer')}${rb.plan ? ' · ' + esc(rb.plan) : ''} · ${n.toLocaleString()} paid lines</div>
      <div class="rb-big">${money2(w('collected_avg_cents'))} <span class="muted">(${money2(w('allowed_avg_cents'))} allowed)</span></div>
      <div class="small">Insurer paid ${money2(w('paid_avg_cents'))}, the patient owed ${money2(w('patient_avg_cents'))}.
      ${ul ? `<b class="rb-low">${ul.toLocaleString()} line${ul === 1 ? '' : 's'} came up ${money2(uc)} short with no reason on the remittance.</b>` : 'Every line adds up to the allowed amount or carries the reason it does not.'}
      ${codes.length === 1 && med[codes[0]] ? ` Medicare Part B allowed ${money2(med[codes[0]])} for this code in ${esc(info.year || '')}.` : ''}</div></div>`;
  }
  const recon = (d.recon || []).map(([b, n, c]) => `<tr><td>${esc(b)}</td><td class="num">${n.toLocaleString()}</td><td class="num">${money2(c)}</td></tr>`).join('');
  const focus = document.activeElement && document.activeElement.id;
  v.innerHTML = `
    <div class="panel rb-head"><h2>Rates</h2>
      <p class="small muted">What each insurer allows per unit of each code, and what you actually collect, by payer and plan type. From every line a primary payer paid at its full rate${info.last_payment ? `, payments through ${esc(info.last_payment)}` : ''}.</p>
      <p class="small">This tab averages every payment under a payer's name. For each plan's price, open <a href="#insurers">Insurers</a>.</p></div>
    <div class="panel rb-bar">
      <label class="small">Code<br><input id="rbCode" list="rbCodes" value="${esc(rb.code)}" placeholder="99214" autocomplete="off"></label>
      <label class="small">Insurer<br><input id="rbPayer" list="rbPayers" value="${esc(rb.payer)}" placeholder="Humana" autocomplete="off"></label>
      <label class="small">Plan type<br><input id="rbPlan" list="rbPlans" value="${esc(rb.plan)}" placeholder="Any" autocomplete="off"></label>
      <button id="rbClear" type="button">Clear</button>
      <button id="rbHelp" type="button" aria-expanded="${rb.help}" title="What these numbers mean">i</button>
    </div>
    <datalist id="rbCodes">${uniq(C('code')).map(x => `<option value="${esc(x)}">`).join('')}</datalist>
    <datalist id="rbPayers">${uniq(C('payer')).map(x => `<option value="${esc(x)}">`).join('')}</datalist>
    <datalist id="rbPlans">${uniq(C('plan')).map(x => `<option value="${esc(x)}">`).join('')}</datalist>
    <div class="panel small" id="rbHelpText" ${rb.help ? '' : 'hidden'}>
      <p><b>Collected (allowed).</b> The first figure is what you actually got for one unit: the insurer's payment plus what it put on the patient (deductible, coinsurance, copay). The figure in brackets is the payer's allowed amount, the price it says it pays. When the payer keeps its word the two are equal to the cent.</p>
      <p><b>Gap.</b> When collected is less than allowed, the remittance should say why. Medicare's 2% sequestration (CARC 253) and its quality-program adjustment (CARC 144, which can also add) are the law. Other reductions the remittance names are shown as named. A line that comes up short with no reason given is money the payer kept without saying why, and is shown in red.</p>
      <p><b>This year's median allowed and vs Medicare.</b> The middle allowed amount this year, and that as a share of what Medicare Part B allowed a physician for the same code this year (the 85% Medicare pays a PA or NP is left out). Commercial contracts are usually written as a percent of Medicare. Red is under 90%, green over 110%.</p>
      <p><b>What this cannot show.</b> Whether the allowed amount matches your contract. The remittance only carries the payer's own figure. Compare this year's median with the fee schedule in the contract.</p>
    </div>
    ${answer}
    <div class="panel rb-wrap"><table class="tbl"><thead><tr><th>Code</th><th>Payer</th><th>Plan</th><th class="num">Lines</th>
      <th class="num">Collected (allowed) per unit</th><th class="num">This year's median allowed</th><th class="num">vs Medicare</th><th>Short of allowed, all lines</th></tr></thead>
      <tbody>${body || '<tr><td colspan="8" class="muted">Nothing matches. Clear a box to see more.</td></tr>'}</tbody></table>
      <div class="small muted">${rs.length > RB_CAP ? `Showing the first ${RB_CAP.toLocaleString()} of ${rs.length.toLocaleString()} rows. Type a code or insurer to narrow it.` : `${rs.length.toLocaleString()} rows.`}</div></div>
    <div class="panel"><b>Every line accounted for</b>
      <p class="small muted">Each remittance line in the store is counted once, in the table or in the one reason it was left out. These add up to the store's ${(info.lines || 0).toLocaleString()} lines and ${money2(info.paid_cents)} paid, to the cent.${info.copies_lines ? ` Not counted twice: ${info.copies_lines.toLocaleString()} line${info.copies_lines === 1 ? '' : 's'} (${money2(info.copies_paid_cents)} paid) on earlier copies of remittances the payer sent again. Their claims are counted once, on the copy that stands.` : ''}</p>
      <table class="tbl"><thead><tr><th>Lines</th><th class="num">Count</th><th class="num">Insurer paid</th></tr></thead><tbody>${recon}</tbody></table></div>`;
  const bind = (id, key) => { const el = document.getElementById(id); el.addEventListener('input', () => { rb[key] = el.value.trim(); rbDraw(); }); };
  bind('rbCode', 'code'); bind('rbPayer', 'payer'); bind('rbPlan', 'plan');
  document.getElementById('rbClear').onclick = () => { rb.code = rb.payer = rb.plan = ''; rbDraw(); };
  document.getElementById('rbHelp').onclick = () => { rb.help = !rb.help; rbDraw(); };
  if(focus){ const el = document.getElementById(focus); if(el && el.tagName === 'INPUT'){ el.focus(); const n = el.value.length; el.setSelectionRange(n, n); } }
}
