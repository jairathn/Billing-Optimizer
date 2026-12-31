// RemitWatch Data tab: the three panels of the parts that run by themselves (remitwatch.selfcheck, runlog, repair, diagnose,
// archive), drawn into the empty <section id="ops-panels"> data.js leaves for them, after (on the Vercel site only) the
// panel "Analysis on this site" with its "Run the analysis now" button (the owner's decision 1: that site analyses only on
// a press; the server analyses on its own schedule and shows no such panel):
//   "Running on its own"       the checks every run makes and their history, safe mode, the weekly self-audit and its lists,
//                              money given up without a decision, what the app cannot see, the self-regulation
//   "Logs and diagnostics"     the last runs in words, problems the self-repair could not fix, the diagnostic bundle
//   "Store size and memory"    the store's size and memory against their limits, the archive, the horizon
// Every figure that stands for a list opens that list. Loaded after data.js; uses index.html's helpers ($, api, esc, money,
// openDetail, notice, state) and today.js's pl. Names here start with op (one global scope with the other scripts).

const OP_STATUS = {ok: ['Passed', 'ok'], fail: ['Failing', 'sev-high'], error: ['Could not run', 'sev-high'], skip: ['Not checked', 'muted'],
  warn: ['Warning', 'sev-medium']};
// the self-audit's categories in plain words (selfcheck.CATEGORY_WORDS says the same; selfcheck.CATEGORY_ROWS names the
// kinds of money they count in)
const OP_CATEGORY = {era_payment_not_posted: 'an 835 payment EMA never posted', auto_written_off_appealable: 'written off by EMA, still appealable',
  denial_in_window: 'a denial inside its window', second_payer_denied: 'a second payer\'s denial inside its window',
  short_vs_payer_rate: 'paid below the payer\'s own rate',
  secondary_not_billed: 'a second payer never billed', open_balance_in_window: 'an open balance nobody answered',
  unanswered_in_filing_limit: 'never answered, still inside the filing limit', taken_back_in_window: 'a payment taken back, never paid again',
  credit_owed_back: 'a credit to refund or fix', fee_withheld: 'payment fees withheld'};
// the reason a line with no item is on the list, in plain words (any other: its code with spaces)
const OP_REASON = {check_not_posted: 'a check EMA never posted', posted_short: 'EMA posted less than the check paid',
  below_own_rate: 'paid below the payer\'s own rate', taken_back: 'taken back', credit_balance: 'a credit on the claim',
  insurer_asks: 'an insurer paid too much and has to ask for it',
  fee: 'fees kept from the payments', '209_to_second_payer': 'the payer says the patient cannot be billed: bill the second payer',
  second_payer: 'the second payer was never billed', crossover_no_answer: 'crossed over, no answer', posting_rule: 'EMA\'s posting rule',
  share_written_off: 'EMA wrote off the share the next payer owes'};
// a line's reason in words: a payer's reason codes as codes; a timely-filing denial with its proof as words (the day the
// 837 went out stays in the store: exact dates of one claim show nowhere on this tab)
function opReasonWords(r){
  const s = String(r);
  if(OP_REASON[s]) return OP_REASON[s];
  // one line, several reasons (a check EMA never posted and one it posted short, on one service): each in words
  if(s.includes('+')) return s.split('+').filter(Boolean).map(opReasonWords).join(' and ');
  if(/: sent \d{4}-\d{2}-\d{2}$/.test(s)) return 'denied as filed late, with a timely send on file';
  if(/^[A-Z]{0,2}\d{1,3}(,[A-Z]{0,2}\d{1,3})*$/.test(s)) return (s.includes(',') ? 'reasons ' : 'reason ') + s.split(',').join(', ');
  return s.replace(/_/g, ' ');
}
const OP_OUTCOME = {ok: 'finished', partial: 'finished with errors it contained', failed: 'failed', killed: 'was stopped before it finished',
  skipped: 'was skipped', safe_mode: 'finished in safe mode', running: 'is running'};

function opPl(n, word){ return typeof pl === 'function' ? pl(n, word) : `${n} ${word}${n === 1 ? '' : 's'}`; }
// a figure of money on n lines, the un lines no usual payment sizes named with their charge uc, never "$0" (the server's
// selfcheck._figure): '$X on N lines', 'U lines with no usual payment on file ($C charged)', or both joined by "and"
// whole dollars as words (the server's selfcheck._dollars): an amount that is not zero but rounds to no dollar is "under $1"
function opDollars(c){ return c && Math.abs(c) < 50 ? 'under $1' : money(c || 0); }
function opFig(c, n, un, uc, onLines){
  un = un || 0; n = n || 0;
  const sized = Math.max(0, n - un), dollars = onLines === false ? opDollars(c) : `${opDollars(c)} on ${opPl(sized, 'line')}`;
  if(!un) return dollars;
  const none = `${opPl(un, 'line')} with no usual payment on file (${opDollars(uc)} charged)`;
  return sized ? `${dollars} and ${none}` : none;
}
// the self-audit's money on the table in one line (its totals; Results' panel shows it by kind): the share rounded down
function opTableLine(au, s){
  const t = au && au.totals;
  if(!t || t.on_table_cents == null) return '';
  const pct = t.share_cents == null ? null : Math.floor(Math.round(t.share_cents * 10000) / 100);
  const un = t.unsized_n || 0, fig = t.on_table_n ? opFig(t.on_table_cents, t.on_table_n, un, t.unsized_charge_cents, false) : 'nothing';
  // an audit of an earlier ISO week than the practice's day (selfcheck.panel's audit_this_week): its figure is last week's
  if(s && s.audit_this_week === false)
    return `<div class="small"><a href="#results" data-op-table="1">${esc(`Not measured this week (the last self-audit${s.audit_day ? ', of ' + s.audit_day : ''}, found ${fig} on the table)`)}</a></div>`;
  if(!t.on_table_n) return `<div class="small"><a href="#results" data-op-table="1">No money on the table (Results shows it by kind)</a></div>`;
  return `<div class="small"><a href="#results" data-op-table="1">${esc(fig)} on the table${pct == null ? '' : `, ${pct}% of ${un ? 'its dollars' : 'it'} on the lists`} (Results shows it by kind)</a></div>`;
}
// the self-audit's gaps of money to recover: a line no usual payment sizes is named with its charge, never as $0
function opGapWords(au){
  const unsized = au.gaps_unsized_n || 0, sized = Math.max(0, (au.gaps_n || 0) - unsized);
  const more = `with no usual payment on file (${opDollars(au.gaps_unsized_charge_cents)} charged)`;
  if(sized && unsized) return `${opPl(sized, 'line')} with money to recover and no item (${opDollars(au.gaps_cents)}), and ${unsized} more ${more}`;
  if(unsized) return `${opPl(unsized, 'line')} with money to recover and no item, ${more}`;
  return `${opPl(au.gaps_n, 'line')} with money to recover and no item (${opDollars(au.gaps_cents)})`;
}
// credits owed back and payment fees withheld with no item: said beside the money to recover, never added to it
function opBesideLine(au){
  const parts = [au.gaps_owed_back_n ? `${opPl(au.gaps_owed_back_n, 'credit')} to refund or fix (${opDollars(au.gaps_owed_back_cents)})` : '',
    au.gaps_withheld_n ? `${opPl(au.gaps_withheld_n, 'month')} of payment fees withheld (${opDollars(au.gaps_withheld_cents)})` : ''].filter(Boolean);
  if(!parts.length) return '';
  const words = esc(parts.join(' and '));
  return `<div class="small">Beside it, with no item: ${au.gaps_n ? words : `<button class="linkish" data-op-audit="gap">${words}</button>`}. Never in the money on the table.</div>`;
}
// the lines nothing on file can judge yet (an answer due after the newest files end, or an item that says it can't be checked): never
// among the lines with no item, and never silent
function opUnseenLine(au){
  const t = au.totals || {}, n = t.unseen_n || 0;
  if(!n) return '';
  return `<div class="small"><button class="linkish" data-op-audit="unseen">${esc(`Cannot be judged until newer files come: ${opFig(t.unseen_cents, n, t.unseen_unsized_n, t.unseen_unsized_charge_cents)}`)}</button></div>`;
}
// the lines past their window by RemitWatch's own window rules: counted, never dropped; the last 90 days' open as a list
function opPastLine(au){
  const pw = (au.totals || {}).past_window || {};
  if(!pw.n) return '';
  const all = ['n', 'cents', 'unsized_n', 'unsized_charge_cents'].every(f => (pw['recent_' + f] || 0) === (pw[f] || 0));
  const recent = !pw.recent_n ? 'none' : all ? 'all' : opFig(pw.recent_cents, pw.recent_n, pw.recent_unsized_n, pw.recent_unsized_charge_cents, false);
  return `<div class="small"><button class="linkish" data-op-audit="past_window">${esc(`Past its window by RemitWatch's window rules: ${opFig(pw.cents, pw.n, pw.unsized_n, pw.unsized_charge_cents)} (${recent} closed in the last 90 days)`)}</button></div>`;
}
function opWhen(iso){ return iso ? esc(String(iso).slice(0, 16).replace('T', ' ')) : ''; }
function opNarrow(){ return typeof window !== 'undefined' && window.innerWidth > 0 && window.innerWidth <= 640; }

async function opPanels(el){
  el.innerHTML = '<div class="panel"><h2>Running on its own</h2><div class="muted small">loading…</div></div>';
  let p;
  try { p = await api('/api/ops/panels'); }
  catch(e){ el.innerHTML = `<div class="panel"><h2>Running on its own</h2><div class="note">These panels did not come back (${esc(e.message || 'no answer')}). Reload in a minute.</div></div>`; return; }
  el.innerHTML = opAnalysisHtml(p.analysis || {}) + opSelfcheckHtml(p.selfcheck || {}) + opLogsHtml(p.logs || {}) + opStoreHtml(p.archive || {});
  opBind(el, p);
  opBindRun(el);
}

// "Analysis on this site" (Vercel only): when the site last analysed, that it analyses only on a press, what it reads of
// EMA's reports (the A/R only, so its lists can differ from the server's), a run going now, what the last run could not
// check (open items and dollars), and the button that starts the run chain.
function opAnalysisHtml(a){
  if(!a.press_only) return '';
  const an = a.analysed || {}, run = a.running, un = a.unchecked, lists = a.lists;
  // the open items the lists hold now (the dashboard's copy), not every item the analysis found
  const onLists = lists && lists.n != null ? `: ${esc(opPl(Number(lists.n), 'open item'))} (${money(lists.cents)}) on its lists` : '';
  const last = an.at ? `This site last analysed ${opWhen(an.at)} UTC${onLists}.` : 'This site has not analysed yet.';
  const stopped = a.failed && a.failed.text ? `<div class="warnbox small"><b class="sev-high">${a.failed.halted ? 'The run chain stopped before it finished.' : 'The last run stopped before it finished.'}</b> ${esc(a.failed.text)}</div>` : '';
  return `<div class="panel" id="opAnalysis"><div class="panel-head"><h2>Analysis on this site</h2>
      <span class="small muted">${esc(a.text || '')}</span></div>
    <div class="small"><b>${last}</b></div>
    ${a.ema ? `<div class="note small" data-op-ema>${esc(a.ema)}</div>` : ''}
    ${run ? `<div class="note small">A run is going (asked for or started ${opWhen(run.since)} UTC). It finishes by itself, and the lists change when it has.</div>` : ''}
    ${stopped}
    ${un && un.text ? `<div class="warnbox small"><b>What the last run could not check.</b> ${esc(un.text)}</div>` : ''}
    <div class="mt-2"><button class="primary" data-op-press="1" ${run ? 'disabled' : ''}>Run the analysis now</button>
      <span class="small muted" data-op-press-said></span></div>
  </div>`;
}

// (its own attribute: the owner's "Accept what run ... found" carries data-op-run, the id of the run it accepts)
function opBindRun(el){
  const b = el.querySelector('#opAnalysis [data-op-press]');
  if(!b) return;
  b.addEventListener('click', async () => {
    const said = el.querySelector('#opAnalysis [data-op-press-said]');
    b.disabled = true; if(said) said.textContent = 'Asking…';
    try { const r = await api('/api/ops/run', {method: 'POST'}); if(said) said.textContent = r.text || (r.started ? 'Started.' : '');
      if(r.started && typeof refreshHeader === 'function') setTimeout(refreshHeader, 3000); }
    catch(e){ if(said) said.textContent = 'Not started: ' + (e.message || 'no answer'); b.disabled = false; }
  });
}

function opSelfcheckHtml(s){
  // a summary the server could not read (api_ops._selfcheck_panel): said, never drawn as "has not run yet"
  if(s.error) return `<div class="panel" id="opRunning"><div class="panel-head"><h2>Running on its own</h2></div><div class="note">${esc(s.error)}</div></div>`;
  const checks = s.checks || [], safe = s.safe_mode || {}, au = (s.audit || {}).latest || {}, last = s.last_check || {};
  const rows = checks.map(c => {
    const st = OP_STATUS[c.status] || [c.status || '', ''];
    const many = (c.status === 'fail' && c.n) ? `<button class="linkish" data-op-check="${esc(c.id)}">${esc(opPl(c.n, 'item'))}${c.cents ? ', ' + money(c.cents) : ''}</button>` : '';
    const hist = (c.history || []).map(h => h === 'ok' ? '·' : h === 'fail' ? '✗' : h === 'error' ? '!' : '-').join('');
    return `<div class="check"><div><b>${esc(c.title || c.id)}</b> <span class="${st[1]}">${esc(st[0])}</span> ${many}
      <div class="small muted">${esc(c.status === 'ok' ? (c.sentence || '') : (c.what_to_check || c.sentence || ''))}</div>
      ${hist ? `<div class="small muted" title="The last runs, oldest first: · passed, ✗ failed, ! could not run">Last runs: ${esc(hist)}</div>` : ''}
      <div class="op-list" data-op-list="${esc(c.id)}"></div></div></div>`;
  }).join('');
  const failing = checks.filter(c => c.status === 'fail').map(c => c.id);
  // Accept takes the list a failing critical check keeps (a warning keeps none: it holds no run and keeps no item), once
  // per run: what the owner accepted for the run shown is said instead of offering the same Accept again
  const acc = s.acceptances || [], asked = (state.opAsked || {})[last.run_id] || [];
  const took = new Set([].concat(...acc.filter(x => !x.stale && x.run_id === last.run_id).map(x => Object.keys(x.checks || {}))).concat(asked));
  const acceptable = checks.filter(c => c.status === 'fail' && c.severity === 'critical' && !took.has(c.id)).map(c => c.id);
  const tookLine = took.size && last.run_id ? `<div class="small ok mt-2">Accepted: what run ${esc(last.run_id)} found (${esc(checks.filter(c => took.has(c.id)).map(c => c.title || c.id).join('; ') || [...took].join(', '))}).${asked.length ? ' The next run takes it.' : ''}</div>` : '';
  const refused = acc.filter(x => x.stale).slice(-1)[0];
  const refusedLine = refused && refused.run_id !== last.run_id ? `<div class="warnbox small">Not accepted: the acceptance of what run ${esc(refused.run_id)} found (${opWhen(refused.at)} UTC) reached the store after the checks ran again. Look at the new results below, then accept them if they are intended.</div>` : '';
  const accept = acceptable.length && last.run_id ? `<div class="small mt-2">If these changes are what you intended (a new rule, a payer's new policy), the owner can accept exactly what this run found:
      <button class="btn" data-op-accept="${esc(acceptable.join(','))}" data-op-run="${esc(last.run_id)}">Accept what run ${esc(last.run_id)} found</button>
      <div class="small" data-op-owner></div></div>` : '';
  const audit = au.today ? `<div class="check"><div><b>The weekly self-audit</b> <span class="small muted">of ${esc(au.today)}</span>
      <div class="small">${au.gaps_n ? `<button class="linkish" data-op-audit="gap">${esc(opGapWords(au))}</button>` : `Every line with money to recover ${(au.totals || {}).unseen_n ? 'that can be judged now ' : ''}has an item.`}
      ${au.wasted_n ? ` · <button class="linkish" data-op-audit="wasted">${esc(opPl(au.wasted_n, 'item'))} on Work now that look settled</button>` : ''}</div>
      ${opBesideLine(au)}${opTableLine(au, s)}${opUnseenLine(au)}${opPastLine(au)}
      <div class="op-list" data-op-list="audit"></div></div></div>` : `<div class="small muted">${esc(`The weekly self-audit has not run yet: it runs once a week${s.audit_when ? ' ' + s.audit_when : ''}.`)}</div>`;
  return `<div class="panel" id="opRunning"><div class="panel-head"><h2>Running on its own</h2>
      <span class="small muted">After every run RemitWatch checks its own work: nothing closed without proof, nothing dropped without a reason, every dollar accounted for.</span></div>
    ${safe.on ? `<div class="warnbox"><b>Safe mode.</b> ${esc(safe.text || '')}</div>` : ''}
    ${(s.lines || []).map(t => `<div class="small">${esc(t)}</div>`).join('')}
    ${refusedLine}
    <details class="dfold" ${failing.length ? 'open' : ''}><summary>${esc(opPl(checks.length, 'check'))} after the last run</summary>${rows}${tookLine}${accept}</details>
    ${audit}
    <div class="small"><button class="btn" data-op-audit-now="1">Run the self-audit now</button> <span class="small muted" data-op-audit-said></span></div>
  </div>`;
}

function opLogsHtml(l){
  const runs = (l.runs || []).slice(0, 10), probs = l.open_problems || [];
  const runRow = r => {
    const words = OP_OUTCOME[r.outcome] || r.outcome || '';
    const errs = Number(r.errors || 0) + Number(r.logged_errors || 0);
    const bits = [r.seconds != null ? `${esc(r.seconds)} s` : '', r.peak_mb ? `peak ${Number(r.peak_mb).toLocaleString()} MB` : '',
      errs ? `${esc(opPl(errs, 'error'))} contained` : '', r.repairs ? `${esc(opPl(r.repairs, 'repair'))}` : '',
      r.outcome === 'killed' && r.last_step ? `stopped during ${esc(r.last_step)}` : ''].filter(Boolean).join(' · ');
    return opNarrow() ? `<div class="check"><div><b>${opWhen(r.started_at)}</b> ${esc(words)}<div class="small muted">${bits}</div></div></div>`
      : `<tr><td class="small">${opWhen(r.started_at)}</td><td>${esc(words)}</td><td class="small">${bits}</td></tr>`;
  };
  const table = runs.length ? (opNarrow() ? runs.map(runRow).join('')
    : `<table><thead><tr><th>Started</th><th>Outcome</th><th>Time, memory, errors</th></tr></thead><tbody>${runs.map(runRow).join('')}</tbody></table>`)
    : '<div class="small muted">No run has been logged yet.</div>';
  const problems = probs.map(x => `<div class="warnbox small"><b>${esc(x.what || x.target || 'A problem')}</b>${x.since ? ` since ${opWhen(x.since)}` : ''}. ${esc(x.next_step || '')}</div>`).join('');
  const bundle = (l.bundle || {});
  return `<div class="panel" id="opLogs"><div class="panel-head"><h2>Logs and diagnostics</h2>
      <span class="small muted">${esc(l.sentence || '')}</span></div>
    ${l.error ? `<div class="note">${esc(l.error)}</div>` : ''}
    ${problems}
    ${table}
    <div class="mt-2"><a class="btn" href="/api/ops/diagnostic-bundle?days=7" download>Download the diagnostic bundle</a>
      <div class="small muted">${esc(bundle.what || 'Give this file and the repository to Claude to find the cause of a problem. It holds no patient data.')}</div></div>
  </div>`;
}

function opStoreHtml(a){
  const health = (a.health || []).filter(h => h && h.title);
  const hist = (a.history || []).slice(-7).reverse();
  const histRows = hist.map(h => `<div class="small">${esc(h.day || (typeof practiceDate === 'function' ? practiceDate(h.at) : String(h.at || '').slice(0, 10)))}: the store ${h.hot_mb != null ? Number(h.hot_mb).toLocaleString() + ' MB' : '?'}${h.peak_mb ? `, peak memory ${Number(h.peak_mb).toLocaleString()} MB` : ''}${h.share != null ? ` (${Math.round(h.share * 100)}% of its limit)` : ''}${h.retired && h.retired.bills ? `; ${Number(h.retired.bills).toLocaleString()} older claims moved to the archive` : ''}</div>`).join('');
  return `<div class="panel" id="opStore"><div class="panel-head"><h2>Store size and memory</h2>
      <span class="small muted">Older settled claims move to an archive the daily run never loads; Find a claim still opens them.</span></div>
    ${(a.lines || []).map(t => `<div class="small">${esc(t)}</div>`).join('') || '<div class="small muted">No run has measured the store yet.</div>'}
    ${health.map(h => `<div class="check"><div><span class="${h.ok ? 'ok' : 'sev-medium'}">${esc(h.title)}</span>${h.detail ? `<div class="small muted">${esc(h.detail)}</div>` : ''}${h.who ? `<div class="small muted">${esc(h.who)}</div>` : ''}</div></div>`).join('')}
    ${histRows ? `<details class="dfold"><summary>The last runs</summary>${histRows}</details>` : ''}
  </div>`;
}

function opItemsHtml(items, label, noItem){
  if(!items || !items.length) return '<div class="small muted">Nothing to list.</div>';
  return `<div class="small muted">${esc(label)}</div>` + items.slice(0, 200).map(x => {
    const fid = x.finding_id || (/^[0-9a-f]{24}$/.test(String(x.key || '')) ? x.key : null);
    // a line its rule could not size (no usual payment on file) says so with its charge, never "$0"
    const cents = x.sized === 0 || x.sized === false ? esc(`no usual payment on file (${money(x.charge_cents)} charged)`)
      : x.cents != null ? money(x.cents) : (x.shortfall_cents != null ? money(x.shortfall_cents) : '');
    const what = x.category ? esc(OP_CATEGORY[x.category] || String(x.category).replace(/_/g, ' ')) : (x.accepted ? 'accepted' : '');
    const why = noItem || (x.reason ? opReasonWords(x.reason) : 'a line with no item');
    return `<div class="small">${fid ? `<button class="linkish" data-op-open="${esc(fid)}">Open the item</button>` : esc(why)} ${cents} ${what}</div>`;
  }).join('') + (items.length > 200 ? `<div class="small muted">and ${esc(opPl(items.length - 200, 'more'))}</div>` : '');
}

function opBind(el, p){
  el.querySelectorAll('[data-op-check]').forEach(b => b.addEventListener('click', async () => {
    const id = b.getAttribute('data-op-check'), box = el.querySelector(`[data-op-list="${id}"]`);
    if(!box) return;
    if(box.innerHTML){ box.innerHTML = ''; return; }
    box.innerHTML = '<div class="small muted">loading…</div>';
    try { const r = await api('/api/ops/selfcheck/offenders/' + encodeURIComponent(id)); box.innerHTML = opItemsHtml(r.items, `What run ${r.run_id || ''} found, largest first:`); opBindOpen(box); }
    catch(e){ box.innerHTML = `<div class="small sev-high">The list did not come back (${esc(e.message || 'no answer')}).</div>`; }
  }));
  el.querySelectorAll('[data-op-audit]').forEach(b => b.addEventListener('click', async () => {
    const which = b.getAttribute('data-op-audit'), box = el.querySelector('[data-op-list="audit"]');
    if(!box) return;
    box.innerHTML = '<div class="small muted">loading…</div>';
    const label = which === 'gap' ? 'Lines with no item working them (money to recover, and beside it credits and payment fees):'
      : which === 'unseen' ? 'Lines nothing on file can judge until newer files come: their answers were due after the newest files end, or their items say they cannot be checked.'
      : which === 'past_window' ? 'Lines past their window by RemitWatch\'s window rules, closed in the last 90 days: never on the table. A window that is too short shows here.'
      : 'Items on Work now that look settled already: check them before working them.';
    try { const r = await api('/api/ops/selfcheck/audit/' + which); box.innerHTML = opItemsHtml(r.items, label, which === 'unseen' ? 'an answer due after the newest files end' : ''); opBindOpen(box); }
    catch(e){ box.innerHTML = `<div class="small sev-high">The list did not come back (${esc(e.message || 'no answer')}).</div>`; }
  }));
  // money on the table: Results' panel shows it by kind (results.js rsTableHtml)
  el.querySelectorAll('[data-op-table]').forEach(a => a.addEventListener('click', e => {
    e.preventDefault(); state.resultsOpen = 'table'; state.tab = 'results'; location.hash = 'results'; if(typeof render === 'function') render(); }));
  const now = el.querySelector('[data-op-audit-now]');
  if(now) now.addEventListener('click', async () => {
    const said = el.querySelector('[data-op-audit-said]'); now.disabled = true; if(said) said.textContent = 'Checking…';
    try { const r = await api('/api/ops/selfcheck/audit', {method: 'POST'}); if(said) said.textContent = r.asked ? r.text : 'Done: the panel shows the new figures.'; if(r.ran) opPanels(el); }
    catch(e){ if(said) said.textContent = 'It did not run: ' + (e.message || 'no answer'); now.disabled = false; }
  });
  el.querySelectorAll('[data-op-accept]').forEach(b => b.addEventListener('click', async () => {
    const checks = b.getAttribute('data-op-accept').split(',').filter(Boolean), run = b.getAttribute('data-op-run');
    if(!(await RWShell.ask(b, 'Accept exactly what this run found? The items it lists leave the worklist as the newest analysis says.', {yes: 'Yes, accept it'}))) return;
    b.disabled = true;
    const where = b.parentElement.querySelector('[data-op-owner]');
    try { const r = await opOwnerPost('/api/ops/selfcheck/accept', {checks, run_id: run}, where);
      if(r.asked){ state.opAsked = Object.assign({}, state.opAsked, {[run]: checks}); }      // on Vercel the next run takes it
      notice(r.text || (r.stale ? 'The checks ran again after this page was opened: look at the new list first.' : 'Accepted.')); opPanels(el); }
    catch(e){ notice('Not accepted: ' + (e.message || 'no answer')); b.disabled = false; }
  }));
}

// Accepting is the owner's (api_ops._owner): the owner's password the page holds (typed into the Providers tab or here)
// goes with the request, as the Providers tab sends it; refused (403), the panel asks for it with what it is for, tries
// once more with it, and keeps it in the page's memory as the Providers tab does (Lock forgets it).
function opAskOwner(where, why){
  return new Promise(resolve => {
    if(!where){ resolve(''); return; }
    where.innerHTML = `<div>${esc(why || "Accepting is the owner's decision: type the owner's password.")}</div>
      <input type="password" autocomplete="off" placeholder="Owner's password" style="width:180px"> <button data-op-owner-ok>Accept with it</button> <button data-op-owner-no>Cancel</button>`;
    const inp = where.querySelector('input'); inp.focus();
    where.querySelector('[data-op-owner-ok]').onclick = () => resolve(inp.value);
    inp.onkeydown = e => { if(e.key === 'Enter') resolve(inp.value); };
    where.querySelector('[data-op-owner-no]').onclick = () => { where.innerHTML = ''; resolve(''); };
  });
}
async function opOwnerPost(path, body, where){
  const send = key => api(path, {method: 'POST', headers: Object.assign({'Content-Type': 'application/json'}, key ? {'X-Owner-Password': key} : {}), body: JSON.stringify(body || {})});
  try { return await send(state.ownerKey || ''); }
  catch(e){
    if(e.status !== 403 || !where) throw e;
    const key = await opAskOwner(where, e.message);
    if(!key) throw new Error('nothing was accepted.');
    const r = await send(key);
    state.ownerKey = key;
    if(typeof pvKeyUi === 'function') pvKeyUi();
    if(typeof pvArmIdle === 'function') pvArmIdle();
    return r;
  }
}

function opBindOpen(box){
  box.querySelectorAll('[data-op-open]').forEach(b => b.addEventListener('click', () => { if(typeof openDetail === 'function') openDetail(b.getAttribute('data-op-open')); }));
}

// ---------------------------------------------------------------- what the archive took (remitwatch.archive)
// An older, settled claim or item moved to the archive opens from it (Find a claim, an item's link): it says so, since
// when, and offers to bring it back to the lists with the next analysis (POST /api/archive/reopen).
function opArchivedHtml(text, at){
  return `<div class="note" data-op-archived="1"><b>In the archive${at ? ' since ' + esc(String(at).slice(0, 10)) : ''}.</b> ${esc(text || '')}
    <div class="mt-2"><button class="btn" data-op-reopen="1">Bring it back to the lists</button> <span class="small muted" data-op-reopen-said></span></div></div>`;
}

function opBindReopen(root, body){
  const b = root.querySelector('[data-op-reopen]');
  if(!b) return;
  b.addEventListener('click', async () => {
    const said = root.querySelector('[data-op-reopen-said]');
    b.disabled = true;
    try { const r = await api('/api/archive/reopen', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(Object.assign({reason: 'brought back from the page'}, body))});
      if(said) said.textContent = r.text || 'Asked: it comes back with the next analysis.'; }
    catch(e){ if(said) said.textContent = 'Not asked: ' + (e.message || 'no answer'); b.disabled = false; }
  });
}

// An item the archive took, opened by its id (the item's panel): its own facts, its history ending in why it left, the
// whole claim, and the button that brings it back. Its status cannot be changed while it is in the archive.
function opArchivedItem(d, r){
  const f = r.finding || {}, events = r.events || [], last = events[events.length - 1] || {};
  const plain = (typeof labelOf === 'function' && state.brief && state.brief.labels) ? (labelOf(state.brief, f.signal).label || f.signal) : (f.title || f.signal || 'An item');
  d.innerHTML = `<div class="dr-head"><div><h2>${esc(plain)}</h2><div class="small muted">${esc([f.payer_group, f.procedure_code, f.service_date].filter(Boolean).join(' · '))}${f.shortfall_cents ? ' · ' + money(f.shortfall_cents) : ''}${typeof skinTagHtml === 'function' && f.skin_kind ? ' ' + skinTagHtml(f) : ''}</div></div><button id="closeD" aria-label="Close">✕</button></div>
    ${opArchivedHtml(last.kind === 'archived' ? last.note : '', r.archived_at)}
    ${r.bill ? '<div class="small" style="margin:6px 0"><a href="#" id="opArchivedClaim">See the whole claim: every remittance, line and adjustment</a></div>' : ''}
    <details class="dfold"><summary>Its history</summary>${events.map(e => `<div class="small">${opWhen(e.at)} ${esc(String(e.kind || '').replace(/_/g, ' '))}${e.to_status ? ' · ' + esc(e.to_status) : ''}</div>`).join('') || '<div class="small muted">Nothing recorded.</div>'}</details>`;
  const c = d.querySelector('#closeD'); if(c && typeof closeDetail === 'function') c.onclick = closeDetail;
  const go = d.querySelector('#opArchivedClaim'); if(go) go.onclick = e => { e.preventDefault(); if(typeof openClaim === 'function') openClaim(r.bill, f.finding_id); };
  opBindReopen(d, {finding_id: f.finding_id});
}

// data.js draws the Data tab and leaves <section id="ops-panels"> empty: fill it each time it appears
(function opWatch(){
  if(typeof document === 'undefined' || typeof MutationObserver === 'undefined') return;
  const fill = () => { const el = document.getElementById('ops-panels'); if(el && !el.dataset.opFilled){ el.dataset.opFilled = '1'; opPanels(el); } };
  new MutationObserver(fill).observe(document.documentElement, {childList: true, subtree: true});
  fill();
})();
