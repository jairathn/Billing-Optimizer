// "Every dollar on your remittances" (Results; remitwatch.every_dollar_report): GET /api/results/every-dollar, what the last
// run of the check kept. Does every account close to the cent, who has the money that needs someone, what nobody is working
// by payer and reason (each row opens its services, each service its claim), where every charge went, week by week, and how
// complete the lists are. The labels are the server's; a figure is [services, cents billed, cents at the payer's usual price,
// services with no usual price, their charges], and a service with no usual price is said with its charge, never "$0".
const ED_COLS = [['nobody', 'Nobody is working it', 'No item holds it and nothing on file explains it, and it is not past a known last day'],
  ['listed', 'On the worklist', 'An item on Work now or Waiting holds it'], ['decided', 'Decided or done', 'A person, the owner\'s policy or a proof on file settled its item'],
  ['explained', 'Explained', 'The rows on file prove why nobody has to work it (below: why)'], ['past', 'Too late', 'Past its last day'],
  ['unchecked', 'Cannot be checked', 'Nothing on file can show the payer\'s answer, or its item cannot be checked yet']];
const ED_FIRST = 15, ED_PER = 50;
function edDate(iso){ return iso ? rsDate(iso) : ''; }
function edMonth(ym){ const d = new Date(String(ym || '') + '-15T12:00:00'); return isNaN(d) ? '' : d.toLocaleDateString('en-US', {month: 'short', year: 'numeric'}); }
function edFig(v){
  const [n, , value, un, uc] = v || [0, 0, 0, 0, 0];
  if(!n) return '<span class="muted">none</span>';
  const none = un ? `<div class="small muted">${n > un ? 'and ' : ''}${esc(rsPl(un, 'service'))} with no usual price (${rsM(uc)} billed)</div>` : '';
  return n > un ? `${rsM(value)}<div class="small muted">${esc(rsPl(n - un, 'service'))}</div>${none}` : none;
}
function edPartsHtml(p){
  if(!(p.parts || []).length) return '';
  const head = ED_COLS.map(([, label, why]) => `<th class="num" title="${esc(why)}">${esc(label)}</th>`).join('');
  const rows = p.parts.map(r => `<tr><td><b>${esc(r.label)}</b></td>${ED_COLS.map(([k]) => `<td class="num">${edFig(r[k])}</td>`).join('')}</tr>`).join('');
  return `<h3 class="small">The money that needs someone, and who has it</h3>
    <div class="small muted">At what each payer usually allows for the code.</div>
    <div class="scroll"><table class="small ed-parts"><thead><tr><th>What happened to it</th>${head}</tr></thead><tbody>${rows}</tbody></table></div>`;
}
function edRowHtml(r, i){
  const many = r.figure[0];
  return `<tr data-ed="${i}"${i >= ED_FIRST ? ' hidden' : ''}><td><b>${esc(r.payer_group || 'Payer not known')}</b>${r.facility ? '<div class="small muted">the surgery center\'s</div>' : ''}</td>
    <td>${esc(r.label)}<div class="small muted">${esc(r.reason || '')}${r.reason_words ? ': ' + esc(r.reason_words) : ''}</div>
      ${r.what_to_do ? `<div class="small ed-do"><b>To do:</b> ${esc(r.what_to_do)}</div>` : ''}
      <button class="linkish ed-row" data-i="${i}" aria-expanded="false">See ${many === 1 ? 'the service' : 'the ' + rsNum(many) + ' services'}</button>
      <span class="muted">·</span> <a class="small ed-csv" href="/api/results/every-dollar/lines.csv?${esc(edAsk(r))}">Download the list for a biller</a></td>
    <td class="num">${edFig(r.figure)}</td><td>${esc(r.deadline_words)}${r.first_day ? `<div class="small muted">${r.deadline === 'past' ? 'since' : 'the first on'} ${esc(edDate(r.first_day))}</div>` : ''}</td></tr>`;
}
function edRowsHtml(p){
  const rows = p.rows || [];
  if(!rows.length) return '';
  const more = rows.length > ED_FIRST ? `<button class="btn ed-more">Show all ${rsNum(rows.length)} rows</button>` : '';
  return `<h3 class="small">What nobody is working, by payer and reason</h3>
    <div class="scroll"><table class="small ed-rows"><thead><tr><th>Payer</th><th>What happened</th><th class="num">Worth</th><th>Deadline</th></tr></thead><tbody>${rows.map(edRowHtml).join('')}</tbody></table></div>
    ${more}${p.rows_more ? `<div class="small muted">And ${esc(rsPl(p.rows_more, 'smaller row'))}, in the totals above.</div>` : ''}`;
}
function edAsk(r, more){
  return qs(Object.assign({part: r.part, deadline: r.deadline, facility: r.facility ? 'true' : 'false'}, more || {},
    r.payer_group == null ? {} : {payer: r.payer_group}, r.reason == null ? {} : {reason: r.reason}));
}
function edLinesHtml(d, from){
  const row = x => {
    const who = x.claim_id ? (x.opens ? `<a href="#" class="ed-claim" data-bill="${esc(x.claim_id)}">${esc(x.claim_id)}</a>` : esc(x.claim_id))
      : x.ema_claim ? 'EMA claim ' + esc(x.ema_claim) : '';
    return `<tr><td>${who || '<span class="muted">names are off</span>'}</td><td>${esc(x.service_date ? edDate(x.service_date) : edMonth(x.month))}</td><td class="code">${esc(x.code || '')}</td>
      <td class="num">${x.value_cents == null ? '<span class="muted">no usual price</span>' : rsM(x.value_cents)}</td><td class="num">${rsM(x.cents)}</td><td>${esc(edDate(x.last_day))}</td><td>${esc(x.ema || '')}</td></tr>`; };
  const rows = (d.items || []).map(row).join('');
  if(from) return rows;
  const left = (d.n || 0) - (d.items || []).length;
  return `<div class="ed-lines">
    <div class="scroll"><table class="small"><thead><tr><th>Claim</th><th>Service</th><th>Code</th><th class="num">Worth</th><th class="num">Billed</th><th>Last day</th><th>In EMA</th></tr></thead><tbody>${rows}</tbody></table></div>
    ${left > 0 ? `<button class="btn ed-next">Show ${rsNum(Math.min(left, ED_PER))} more</button>` : ''}</div>`;
}
function edWhereHtml(p){
  const line = (label, n, cents, cls) => `<tr${cls ? ` class="${cls}"` : ''}><td>${label}</td><td class="num">${rsNum(n)}</td><td class="num">${rsM(cents)}</td></tr>`;
  const where = (p.where || []).filter(g => g.n || g.cents).map(g => line(`<b>${esc(g.label)}</b>`, g.n, g.cents) + ((g.of || []).length > 1 ? g.of.map(x => line(`<span class="muted">${esc(x.label)}</span>`, x.n, x.cents, 'small')).join('') : '')).join('');
  const none = (p.no_remit || []).map(x => line(esc(x.label), x.n, x.cents)).join('');
  const why = (p.explained || []).map(x => line(esc(x.why), x.figure[0], x.figure[1])).join('');
  const table = (first, body) => `<div class="scroll"><table class="small"><thead><tr><th>${first}</th><th class="num">Services</th><th class="num">Billed</th></tr></thead><tbody>${body}</tbody></table></div>`;
  return `<details class="dfold"><summary>Where every charge on your remittances went</summary>${table('Place', where)}<div class="small muted">One service can be in several places: its charge is split between them.</div></details>
    ${none ? `<details class="dfold"><summary>Billed, with no remittance on file</summary>${table('What is on file', none)}</details>` : ''}
    ${why ? `<details class="dfold"><summary>Why the explained money needs nobody</summary>${table('What the rows on file prove', why)}</details>` : ''}`;
}
function edWeeksHtml(p){
  const ws = p.weeks || [];
  if(!ws.length) return '';
  const rows = ws.slice().reverse().map(w => `<tr><td>Week of ${esc(rsDate(rsIsoMonday(w.week)))}${w.rules_changed ? '<div class="small muted">counted by other rules than the week before</div>' : ''}</td>
    <td class="num">${edFig(w.nobody)}</td><td class="num">${edFig(w.listed)}</td><td class="num">${edFig(w.nobody_past)}</td></tr>`).join('');
  return `<h3 class="small">Week by week</h3><div class="scroll"><table class="small"><thead><tr><th>Last check of the week</th><th class="num">Nobody is working it</th><th class="num">On the worklist</th><th class="num">Too late, and never worked</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}
function edSharesHtml(p){
  const pct = x => x == null ? '–' : x + '%';
  const full = (p.shares || []).map(s => `<tr${s.part === 'all' ? ' class="rs-table-all"' : ''}><td>${s.part === 'all' ? '<b>' + esc(s.label) + '</b>' : esc(s.label)}</td><td class="num">${pct(s.pct)}</td><td class="num">${rsM(s.held_cents)}</td><td class="num">${rsM(s.nobody_cents)}</td></tr>`).join('');
  const r = p.listed_right || {}, right = (r.rows || []).map(x => `<tr><td>${esc(x.label)}</td><td class="num">${pct(x.pct)}</td><td class="num">${rsM(x.cents)}<div class="small muted">${esc(rsPl(x.n, 'item'))}</div></td>
    <td class="num">${x.doubt_n ? `${rsM(x.doubt_cents)}<div class="small muted">${esc(rsPl(x.doubt_n, 'item'))}</div>` : '<span class="muted">none</span>'}</td></tr>`).join('');
  return `${full ? `<h3 class="small">How complete the lists are, by dollars</h3><div class="scroll"><table class="small"><thead><tr><th>What happened</th><th class="num">Share held</th><th class="num">On the worklist or decided</th><th class="num">Nobody is working it</th></tr></thead><tbody>${full}</tbody></table></div>` : ''}
    <h3 class="small">How right Work now is, by dollars</h3>${right ? `<div class="scroll"><table class="small"><thead><tr><th>Kind</th><th class="num">No sign of being settled</th><th class="num">On Work now</th><th class="num">Looks settled or worked</th></tr></thead><tbody>${right}</tbody></table></div>
    <div class="small muted">By the rules of the weekly self-audit of ${esc(edDate(r.audit))}. What people found on their own checks is under Spot checks.</div>` : '<div class="small muted">Not measured yet: it comes with the weekly self-audit.</div>'}`;
}
function edHtml(p){
  const head = `<div class="panel-head"><h2>Every dollar on your remittances</h2>${p && p.ready ? `<span class="small muted">checked ${esc(edDate(p.today))}, EMA's reports to ${esc(p.ema_as_of ? edDate(p.ema_as_of) : 'no day on file')}</span>` : ''}</div>`;
  if(!p) return `<div class="panel" id="rs-every">${head}<div class="note">This check could not be read just now. Reload the page in a minute.</div></div>`;
  if(!p.ready) return `<div class="panel" id="rs-every">${head}<div class="note">${esc(p.text || '')}</div></div>`;
  const lead = p.lead || [];
  return `<div class="panel" id="rs-every">${head}
    ${(p.notes || []).map(x => `<div class="warnbox">${esc(x)}</div>`).join('')}
    <div>${esc(lead[0] || '')}</div>${p.closes ? `<div class="small">${esc(lead[1] || '')}</div>` : `<div class="warnbox">${esc(lead[1] || '')}</div>`}
    <div class="mt-2"><b>Nobody is working:</b> ${esc(p.nobody_words)}. <span class="muted">Too late already, and never worked: ${esc(p.past_words)}.</span></div>
    ${edPartsHtml(p)}${edRowsHtml(p)}${edWeeksHtml(p)}${edSharesHtml(p)}${edWhereHtml(p)}</div>`;
}
async function edLoad(v){
  const slot = v.querySelector('#rsEvery'); if(!slot) return;
  let p = null; try { p = await api('/api/results/every-dollar'); } catch(e){ p = null; }
  if(!slot.isConnected) return;
  slot.innerHTML = edHtml(p);
  if(p && p.ready) edBind(slot, p);
  if(state.everyGo){ state.everyGo = false; slot.scrollIntoView({block: 'start'}); }     // Today's line opened it
}
function edBind(slot, p){
  const more = slot.querySelector('.ed-more');
  if(more) more.onclick = () => { slot.querySelectorAll('tr[data-ed][hidden]').forEach(tr => { tr.hidden = false; }); more.remove(); };
  slot.querySelectorAll('.ed-row').forEach(b => { b.onclick = () => edOpen(b, p.rows[+b.dataset.i]); });
}
// the services behind one row, under it: a second press closes them
async function edOpen(b, r){
  const tr = b.closest('tr'), next = tr.nextElementSibling;
  if(next && next.classList.contains('ed-open')){ next.remove(); b.setAttribute('aria-expanded', 'false'); return; }
  const at = document.createElement('tr'); at.className = 'ed-open'; at.innerHTML = '<td colspan="4" class="small muted">loading…</td>';
  tr.after(at); b.setAttribute('aria-expanded', 'true');
  const cell = at.firstElementChild;
  const ask = page => api('/api/results/every-dollar/lines?' + edAsk(r, {page, per: ED_PER}));
  const claims = () => cell.querySelectorAll('.ed-claim').forEach(a => { a.onclick = e => { e.preventDefault(); openClaim(a.dataset.bill); }; });
  let page = 0, d = null;
  try { d = await ask(0); } catch(e){ cell.textContent = 'The services could not be read just now. Press again in a minute.'; return; }
  cell.classList.remove('muted'); cell.innerHTML = edLinesHtml(d); claims();
  const go = cell.querySelector('.ed-next');
  if(go) go.onclick = async () => {
    go.disabled = true;
    try { const m = await ask(page + 1); page += 1; cell.querySelector('tbody').insertAdjacentHTML('beforeend', edLinesHtml(m, true)); claims();
      const left = m.n - (page + 1) * ED_PER; if(left > 0){ go.disabled = false; go.textContent = `Show ${rsNum(Math.min(left, ED_PER))} more`; } else go.remove(); }
    catch(e){ go.disabled = false; }
  };
}
