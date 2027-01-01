// RemitWatch write-off policy page (#policy): the owner's decisions on what EMA writes off, one row per key:
//  - write-off patterns (payer, code, modifier and reason of denials written off in EMA, by its posting rules or later by
//    a person): Pursue (the default: they stay in the work queue) or Accept (the next run takes them off the queue as
//    written off by the policy; they stay findable, and Pursue brings them back);
//  - codes a payer almost never pays, or that its published rule does not pay: their denials stay in the Worklist, pursued
//    (nothing is accepted by default, the owner's decision 4); each row says why the payer does not pay the code (the run's
//    evidence, the researched rule and its source); Accept takes them off Work now at the next run. The lines a remittance of
//    the payer left out have no denial to appeal: they are counted beside them, on no list until someone presses Pursue;
//  - denial reasons EMA posts as contractual (the payer's reason on every code): Accept as policy, or Pursue (have EMA
//    post the reason as non-contractual so its lines reach the denial queue).
// Any signed-in person may decide, as with the hide rules; the name given and the date are kept. A decision changes its
// row in place, so the filter, "Show all" and the place on the page stay. Loaded after today.js; uses index.html's helpers
// ($, api, esc, money, money2, qs, state, render, openDetail) and today.js's (longDate, pl, closesText). Names here start
// with pol (one global scope with the other scripts).

const POL_NAME_KEY = 'rw:policy:name';
const POL_PAGE = 50;
const POL_SHOW = 40;        // patterns shown before "Show all" (what waits for a decision, then most dollars still appealable); the filter searches all
const POL_KIND = {write_off: 'Written off in EMA', payer_policy: 'A code the payer almost never pays', contractual: 'Posted by EMA as contractual'};

function polName(){ try { return localStorage.getItem(POL_NAME_KEY) || ''; } catch(e){ return ''; } }
// a phone (390 px): one card per pattern, so the decision buttons stay on screen
function polNarrow(){ return typeof window !== 'undefined' && window.innerWidth > 0 && window.innerWidth <= 640; }
function polRemember(n){ try { localStorage.setItem(POL_NAME_KEY, n); } catch(e){} }
function polShare(p){
  const x = p.later_paid_share;
  if(p.kind === 'payer_policy') return p.answered ? `<span title="Of the lines this payer answered for this code, the share it paid">${Math.round(100 * (x || 0))}% paid</span><div class="small muted">${Number(p.paid||0).toLocaleString()} of ${Number(p.answered).toLocaleString()} lines</div>` : '<span class="muted">–</span>';
  if(x == null) return '<span class="muted" title="Not known for this pattern: too few earlier denials like it, or a pattern too small for the run to size">–</span>';
  const pc = Math.round(100 * x);
  return `<span title="Of this pattern's earlier unpaid denials, the share the payer paid later">${pc}%</span>${pc === 0 ? '<div class="small muted">never paid later</div>' : (pc >= 20 ? '<div class="small ok">often paid later</div>' : '')}`;
}
// a code nobody has decided whose payer's remittances left lines out: those lines wait for the decision, though its denials
// are pursued meanwhile
function polLeftOpen(p){ return p.kind === 'payer_policy' && Number(p.left_out_n) > 0 && !p.decided_by && !p.decided_at; }
function polLeftOut(p){
  if(!(Number(p.left_out_n) > 0)) return '';
  return `${esc(pl(p.left_out_n, 'line'))} a remittance left out, ${money(p.left_out_cents)} est.: ${polLeftOpen(p) ? 'on no list until you press Pursue' : p.decision === 'accept' ? 'set aside with them at the next run' : 'listed at the next run'}`;
}
function polWhen(p){
  if(polLeftOpen(p) && p.decision !== 'decide') return `<div class="small sev-medium">Waits for your decision${p.items ? '. Its denials stay in the Worklist meanwhile' : ''}</div>`;
  if(p.decision === 'decide') return `<div class="small sev-medium">Waits for your decision${p.kind === 'payer_policy' ? ': out of Work now until then' : ''}</div>`;
  if(!p.decided_by) return '';
  return `<div class="small muted">${esc(p.decision === 'accept' ? 'Accepted' : 'Set to pursue')} by ${esc(p.decided_by)} on ${esc(longDate(practiceDate(p.decided_at)))}${p.decided_on ? ` for ${esc(p.code || 'this code')} at every date` : ''}${p.pending ? '; the next run applies it' : ''}</div>`;
}
function polCode(p){ return p.kind === 'payer_policy' ? (p.code || '') + (p.modifier ? ` (services ${p.modifier})` : '') : (p.code ? p.code + (p.modifier ? '-' + p.modifier : '') : ''); }
function polWho(p){ return `${p.payer_group}, ${p.code ? polCode(p) : 'every code'}${p.reason ? ', ' + p.reason : ''}`; }

// what only a later window still holds (a corrected claim, a dispute or a reopening, past the item's own last day): never
// "still appealable", and said beside it wherever the owner reads what a pattern can still bring, the Accept question too
function polLater(p){
  return p.later_only ? `${pl(p.later_only, 'item')} (${money(p.later_only_cents)}) past ${p.later_only === 1 ? 'its' : 'their'} own deadline, with a later window still open` : '';
}

function polTotalsHtml(t, pats){
  const tot = t.totals || {}, dc = tot.decide || {}, c7 = tot.contractual || {};
  return `<b>${esc(pl(pats.length, 'pattern'))}</b> · <span title="Estimate: the shortfall against the payer's usual rate">${money(tot.cents)} written off in all (est.)</span> · <b>${money(tot.appealable_cents)}</b> still appealable (${esc(pl(tot.appealable, 'item'))})${tot.legal_only_cents ? `, of it ${money(tot.legal_only_cents)} only inside the payer's own limit` : ''}${tot.later_only ? ` · ${esc(polLater(tot))}` : ''} · ${esc(pl(tot.accepted||0, 'pattern'))} accepted`
    + (dc.patterns ? ` · <b class="sev-medium">${esc(pl(dc.patterns, 'code'))} a payer almost never pays ${dc.patterns === 1 ? 'waits' : 'wait'} for your decision</b> (${esc(policyWaits(dc))}, ${money(dc.cents)} est.)` : '')
    + (c7.patterns ? ` · ${esc(pl(c7.patterns, 'reason'))} EMA posts as contractual, ${money(c7.written_off_cents)} written off that way (in no total)` : '');
}

// the owner's skin substitute policy (28 Nov 2026): off until the owner turns it on (the owner's newer decision of 29 Nov 2026:
// skin substitutes are worked inside their windows, each with a Skin substitute label). The switch is the owner's alone (the
// owner's password, as the Providers tab asks it; with none set on the site, nobody can switch it); every change is kept with
// who and when, and the next analysis applies it (on a serverless host, when someone presses Run the analysis now)
function polSkinHtml(sk){
  if(!sk) return '';
  const it = sk.items || {}, last = (sk.history || []).slice(-3).reverse();
  const said = sk.default ? "Off: the owner's decision of Nov 29, 2026. It has never been turned on."
    : last.map(h => `${h.on ? 'Turned on' : 'Turned off'} by ${esc(h.by || 'someone')} on ${esc(longDate(practiceDate(h.at)))}`).join('; ') + '.';
  // turned off and not analysed since (pending): the items it holds whose windows are open go back to Work now at the next
  // analysis; only the others, whose windows closed while it was on, stay let go by it. One link opens the policy's list
  const back = !sk.on && sk.pending ? (it.recoverable_n || 0) : 0, gone = Math.max(0, (it.n || 0) - back);
  const goneCents = Math.max(0, (it.cents || 0) - (back ? (it.recoverable_cents || 0) : 0));
  const link = (n, cents) => `<a href="#" id="polSkinList">${esc(pl(n, 'item'))}, ${money(cents)} (est.)</a>`;
  const plain = (n, cents) => `${esc(pl(n, 'item'))}, ${money(cents)} (est.)`;
  // never turned on (the owner's decision of 29 Nov 2026): what the billers see, and what turning it on would do
  const never = sk.default && !sk.on ? " Every item that involves a skin substitute carries a Skin substitute label, so a biller "
    + "sees the special case and chooses whether to work it. Turning the policy on (the owner's password) sets aside the skin "
    + "substitute items nobody has worked as Not pursued at the next analysis: off Work now and Today's plan, counted apart as "
    + "let go by the owner's policy, never as given up." : '';
  const now = sk.on ? (it.n ? `${link(it.n, it.cents)} ${it.n === 1 ? 'is' : 'are'} set aside, ${money(it.recoverable_cents)} of it still inside a window.` : 'No open item is set aside now.')
    : 'Off: skin substitute items are worked like any other, in Work now while inside their windows, with their label.' + never
      + (back ? ` The next analysis puts ${link(back, it.recoverable_cents || 0)} back in Work now.` : '')
      + (gone ? ` ${back ? plain(gone, goneCents) : link(gone, goneCents)} whose windows closed while it was on ${gone === 1 ? 'stays' : 'stay'} let go by it.` : '');
  const press = state.meta && state.meta.mode === 'serverless' ? ' Press Run the analysis now on the Data tab to apply it.' : '';
  const who = sk.owner_set === false
    ? "Only the owner can switch it, with the owner's password, and this site has none set (REMITWATCH_OWNER_PASSWORD): nobody can switch it until one is."
    : "Only the owner: the owner's password is asked.";
  return `<div class="panel" id="polSkin"><div class="panel-head"><h2>Skin substitutes: ${sk.on ? 'not pursued' : 'pursued'}</h2></div>
    <div>${now}${sk.pending ? ' The next analysis applies the change.' + press : ''}</div>
    <div class="small muted mt-1">${esc(sk.scope || '')} ${said}</div>
    <div class="mt-2"><button class="ghost" id="polSkinSwitch"${sk.owner_set === false ? ' disabled' : ''}>${sk.on ? 'Turn it off' : (sk.history || []).length ? 'Turn it on again' : 'Turn it on'}</button> <span class="small muted">${esc(who)}</span></div>
    <div class="small mt-1" id="polSkinAsk"></div>
    <div class="todo-err sev-high small" id="polSkinErr" role="alert"></div></div>`;
}
// The owner's rule for a code from every payer (the owner's decision of 1 Dec 2026: 77600 is never pursued, from any payer):
// the codes not pursued, each with the owner's words and what it lets go, and the form that adds one. The owner's alone (the
// owner's password where the site has one, asked as the skin switch asks it); a typed reason and the number of items typed
// back, as a hide for one payer asks them (POST /api/hide, payer '*')
function polCodesHtml(k){
  if(!k) return '';
  const fig = k.figure || {}, by = {};
  (k.by_code || []).forEach(x => { by[x.code] = x; });
  const rows = (k.rules || []).map((r, i) => { const x = by[r.code] || {n: 0, cents: 0};
    return `<div class="mt-1"><b>Code ${esc(r.code)}</b>: not pursued from any payer since ${esc(longDate(practiceDate(r.at)))}${r.actor ? ` (${esc(r.actor)})` : ''}. <span class="muted">${esc(r.note || '')}</span>
      <div class="small">${esc(pl(x.n, 'item'))} let go, ${money(x.cents)}. <button class="ghost" data-code-again="${i}">Pursue it again</button></div></div>`; }).join('');
  const who = k.owner_set ? "Only the owner: the owner's password is asked." : "This site has no owner's password set: anyone signed in can make it.";
  return `<div class="panel" id="polCodes"><div class="panel-head"><h2>Codes not pursued from any payer</h2></div>
    ${rows || '<div class="small muted">None. A code entered here is never pursued, from any payer.</div>'}
    ${fig.n || fig.parts_n ? `<div class="small mt-1">${esc(fig.words || '')}</div>` : ''}
    <div class="small mt-2">Every open item on the code goes to Let go with your words, and so does every future one. A claim that also holds other codes stays listed for them, without this code. Your contract questions leave it out too. Money owed back (a credit balance, a refund) stays listed. ${esc(who)}</div>
    <div class="mt-1"><label class="small">Code <input id="polCode" maxlength="60" placeholder="77600" class="w-8rem" aria-label="The code not to pursue"></label>
      <label class="small">Why (your words, kept with the rule) <input id="polCodeWhy" maxlength="300" class="minw-16rem" aria-label="Why this code is not pursued"></label>
      <button class="ghost" id="polCodeLook">See what it lets go</button></div>
    <div class="small mt-1" id="polCodeAsk"></div><div class="todo-err sev-high small" id="polCodeErr" role="alert"></div></div>`;
}
function polBindCodes(v, k){
  const look = v.querySelector('#polCodeLook'), ask = v.querySelector('#polCodeAsk'), err = v.querySelector('#polCodeErr');
  if(!look || !k) return;
  look.onclick = async () => {
    const code = String(v.querySelector('#polCode').value || '').replace(/\s+/g, '').toUpperCase();
    const why = String(v.querySelector('#polCodeWhy').value || '').trim();
    err.textContent = ''; ask.innerHTML = '';
    if(!/^[A-Z0-9]{3,7}(,[A-Z0-9]{3,7})*$/.test(code)){ err.textContent = 'Type a code, such as 77600 (or several, with commas).'; return; }
    if(!why){ err.textContent = 'Type why this code is not pursued: it is shown on each item.'; return; }
    let p;
    try { p = await api('/api/hide/preview?' + qs({payer_group: '*', code})); }
    catch(e){ err.textContent = 'Could not count them: ' + e.message; return; }
    ask.innerHTML = `It lets go <b>${esc(pl(p.n, 'open item'))}</b> now, worth <b>${money2(p.cents)}</b>; ${esc(pl(p.in_window_n, 'item'))} (${money2(p.in_window_cents)}) still inside a filing window. ${p.claims ? `${esc(pl(p.claims, 'item'))} with other codes too stay listed for them: the next analysis leaves code ${esc(code)} out of their amounts. ` : ''}Every future item on it is let go too.
      <div class="mt-1"><label>Type the number of items it lets go (${esc(String(p.n))}) to confirm <input id="polCodeCount" inputmode="numeric" autocomplete="off" class="w-6rem"></label>
        <button class="primary" id="polCodeGo">Stop pursuing code ${esc(code)}</button></div><div id="polCodeOwner" class="small"></div>`;
    const go = ask.querySelector('#polCodeGo');
    go.onclick = async () => {
      if(go.disabled) return;
      if(String(ask.querySelector('#polCodeCount').value || '').trim() !== String(p.n)){ err.textContent = `Type ${p.n}, the number of items it lets go, to confirm.`; return; }
      go.disabled = true; err.textContent = '';
      try { await polOwnerPost('/api/hide', {payer_group: '*', code, note: why, confirm: p.n}, ask.querySelector('#polCodeOwner')); }
      catch(e){ go.disabled = false; err.textContent = 'Not saved: ' + (e.message || 'no answer'); return; }
      state.brief = null; state.dirty = true;
      await policyTab(v);
    };
  };
  v.querySelectorAll('[data-code-again]').forEach(b => b.onclick = async () => {
    const r = (k.rules || [])[Number(b.dataset.codeAgain)]; if(!r) return;
    const ok = typeof RWShell === 'undefined' || await RWShell.ask(b, `Pursue code ${r.code} again? What the rule let go goes back to the lists, and the next analysis gives the claims their ${r.code} lines back.`, {yes: 'Pursue it again'});
    if(!ok) return;
    b.disabled = true; err.textContent = '';
    try { await polOwnerPost('/api/hide', {payer_group: '*', signal: '*', code: r.code, modifier: '*', reason: '*', remove: true}, ask); }
    catch(e){ b.disabled = false; err.textContent = 'Not changed: ' + (e.message || 'no answer'); return; }
    state.brief = null; state.dirty = true;
    await policyTab(v);
  });
}
function polAskOwner(where, why){
  return new Promise(resolve => {
    where.innerHTML = `<div>${esc(why || "This is the owner's decision: type the owner's password.")}</div>
      <input type="password" autocomplete="off" placeholder="Owner's password" aria-label="The owner's password"> <button data-pol-ok>Use it</button> <button data-pol-no>Cancel</button>`;
    const inp = where.querySelector('input'); inp.focus();
    where.querySelector('[data-pol-ok]').onclick = () => resolve(inp.value);
    inp.onkeydown = e => { if(e.key === 'Enter') resolve(inp.value); };
    where.querySelector('[data-pol-no]').onclick = () => { where.innerHTML = ''; resolve(''); };
  });
}
// `where`: a plain line to ask the owner's password in (never the red error line: a question is not an error)
async function polOwnerPost(path, body, where){
  const send = key => api(path, {method: 'POST', headers: Object.assign({'Content-Type': 'application/json'}, key ? {'X-Owner-Password': key} : {}), body: JSON.stringify(body || {})});
  try { return await send(state.ownerKey || ''); }
  catch(e){
    if(e.status !== 403 || !where) throw e;
    const key = await polAskOwner(where, e.message);
    where.innerHTML = '';
    if(!key) throw new Error("the owner's password was not given.");
    const r = await send(key);
    state.ownerKey = key;
    if(typeof pvKeyUi === 'function') pvKeyUi();
    if(typeof pvArmIdle === 'function') pvArmIdle();
    return r;
  }
}
function polBindSkin(v, sk){
  const b = v.querySelector('#polSkinSwitch'), err = v.querySelector('#polSkinErr'), ask = v.querySelector('#polSkinAsk');
  const l = v.querySelector('#polSkinList');
  if(l) l.onclick = e => { e.preventDefault(); goWork({state: 'skin_policy', status: 'all', deadline: '', sort: 'shortfall'}); };
  if(!b || !sk) return;
  b.onclick = async () => {
    const on = !sk.on;
    const again = (sk.history || []).length ? ' again' : '';
    const ok = typeof RWShell === 'undefined' || await RWShell.ask(b, on ? `Turn the skin substitute policy on${again}? The skin substitute items nobody has worked leave Work now at the next analysis.`
      : 'Turn the skin substitute policy off? Its items go back to their ordinary rules, and to Work now, at the next analysis.', {yes: on ? 'Turn it on' : 'Turn it off'});
    if(!ok) return;
    b.disabled = true; err.textContent = '';
    try {
      await polOwnerPost('/api/ema/policy/skin', {on, name: polName()}, ask || err);
      await policyTab(v);
      const nb = v.querySelector('#polSkinSwitch'); if(nb) nb.focus();      // the switch keeps the keyboard where it was
    }
    catch(e){ err.textContent = 'Not changed: ' + (e.message || 'no answer'); b.disabled = false; }
  };
}

// the owner's named switches (remitwatch.settled: staff write-offs, a patient's full payment) and the list of what staff
// settled by a write-off in EMA: each one counted with what can still be recovered (the owner's rule 2: a person decided it).
// The switches are the owner's alone, kept with who and when, applied at the next analysis
function polSwitchesHtml(sws, staff){
  if(!sws || !sws.length) return '';
  const rows = sws.map(w => {
    const last = (w.history || []).slice(-1)[0];
    const said = w.default ? 'On by default; never changed.' : `${w.on ? 'Turned on' : 'Turned off'} by ${esc((last && last.by) || 'someone')} on ${esc(longDate(practiceDate((last && last.at) || w.at)))}.`;
    return `<div class="mt-2"><b>${esc(w.title)}: ${w.on ? 'on' : 'off'}</b>${w.pending ? ' <span class="small">(the next analysis applies it)</span>' : ''}
      <div class="small">${esc(w.on ? w.on_words : w.off_words)}</div>
      <div class="small muted">${said} <button class="ghost" data-switch="${esc(w.name)}" data-on="${w.on ? '0' : '1'}">${w.on ? 'Turn it off' : 'Turn it on'}</button></div></div>`;
  }).join('');
  const st = staff || {};
  const list = st.items ? `<a href="#" id="polStaffList">${esc(pl(st.items, 'item'))}, ${money(st.cents)} (est.)</a>, ${money(st.recoverable_cents)} still inside a window`
    : 'none now';
  const by = (st.rows || []).slice(0, 8).map(r => `${esc(r.payer_group)} ${esc(r.reason)}: ${esc(pl(r.items, 'item'))}, ${money(r.recoverable_cents)} recoverable`).join('; ');
  return `<div class="panel" id="polSwitches"><div class="panel-head"><h2>Decided by staff, settled by the patient</h2></div>
    <div>Written off by staff in EMA, a charge taken off a claim, a patient's share taken off, or a decision not to appeal in EMA's billing notes: ${list}.${by ? ` <span class="small">${by}.</span>` : ''}</div>
    ${rows}<div class="small mt-1" id="polSwAsk"></div><div class="todo-err sev-high small" id="polSwErr" role="alert"></div></div>`;
}
function polBindSwitches(v, sws){
  const l = v.querySelector('#polStaffList'), err = v.querySelector('#polSwErr'), ask = v.querySelector('#polSwAsk');
  if(l) l.onclick = e => { e.preventDefault(); goWork({state: 'staff_writeoff', status: 'all', deadline: '', sort: 'shortfall'}); };
  v.querySelectorAll('[data-switch]').forEach(b => b.onclick = async () => {
    const on = b.dataset.on === '1', w = (sws || []).find(x => x.name === b.dataset.switch) || {};
    const ok = typeof RWShell === 'undefined' || await RWShell.ask(b, `${on ? 'Turn on' : 'Turn off'}: ${w.title || ''}? The next analysis applies it.`, {yes: on ? 'Turn it on' : 'Turn it off'});
    if(!ok) return;
    b.disabled = true; if(err) err.textContent = '';
    try { await polOwnerPost('/api/ema/policy/switch', {switch: b.dataset.switch, on, name: polName()}, ask || err); await policyTab(v); }
    catch(e){ if(err) err.textContent = 'Not changed: ' + (e.message || 'no answer'); b.disabled = false; }
  });
}

// the owner's floor for nothing at stake (remitwatch.stakes, guard JLM): a line charged under it that no payer's rate gives an
// amount is accepted, never listed; the owner's alone to change, kept with who and when, applied at the next analysis
function polFloorHtml(fl){
  if(!fl) return '';
  const last = (fl.history || []).slice(-1)[0];
  const said = fl.default ? `${money(fl.cents)} by default; never changed.` : `Set to ${money(fl.cents)} by ${esc((last && last.by) || fl.by || 'someone')} on ${esc(longDate(practiceDate((last && last.at) || fl.at)))}.`;
  return `<div class="panel" id="polFloor"><div class="panel-head"><h2>${esc(fl.title || 'Nothing at stake')}: under ${money(fl.cents)}</h2></div>
    <div class="small">${esc(fl.words || '')}${fl.pending ? ' <span class="small">(the next analysis applies it)</span>' : ''}</div>
    <div class="small mt-1">Accepted by it now: ${esc(pl(fl.items || 0, 'item'))}, ${money(fl.charged_cents || 0)} charged.</div>
    <div class="small muted mt-1">${said} <label>New floor in dollars <input id="polFloorIn" type="number" min="0" max="100" step="0.01" value="${((fl.cents || 0) / 100).toFixed(2)}" aria-label="The floor in dollars" class="w-6rem"></label>
      <button class="ghost" id="polFloorSave">Save the floor</button></div>
    <div class="small mt-1" id="polFloorAsk"></div><div class="todo-err sev-high small" id="polFloorErr" role="alert"></div></div>`;
}
function polBindFloor(v, fl){
  const b = v.querySelector('#polFloorSave'), inp = v.querySelector('#polFloorIn'), err = v.querySelector('#polFloorErr'), ask = v.querySelector('#polFloorAsk');
  if(!b || !inp) return;
  b.onclick = async () => {
    const cents = Math.round(parseFloat(inp.value) * 100);
    if(!Number.isFinite(cents) || cents < 0 || cents > 10000){ if(err) err.textContent = 'Not changed: say an amount from $0 to $100.'; return; }
    const ok = typeof RWShell === 'undefined' || await RWShell.ask(b, `Set the floor to ${money(cents)}? The next analysis applies it.`, {yes: 'Set it'});
    if(!ok) return;
    b.disabled = true; if(err) err.textContent = '';
    try { await polOwnerPost('/api/ema/policy/floor', {cents, name: polName()}, ask || err); await policyTab(v); }
    catch(e){ if(err) err.textContent = 'Not changed: ' + (e.message || 'no answer'); b.disabled = false; }
  };
}

async function policyTab(v){
  const t = await api('/api/ema/policy');
  const pats = t.patterns || [];
  v.innerHTML = `<div class="page-head"><h1 class="page-title">Write-off policy</h1><span class="muted small">What EMA writes off, by payer, code and reason: denials written off by its posting rules or later by a person, codes a payer almost never pays, and reasons EMA posts as contractual. Pursue keeps them in the work queue (or sends them there). Accept takes them off at the next run; they stay findable.</span></div>
    ${polSkinHtml(t.skin)}
    ${polCodesHtml(t.codes)}
    ${polSwitchesHtml(t.switches, t.staff)}
    ${polFloorHtml(t.floor)}
    ${pats.length ? `<div class="panel" style="margin-top:0">
      <div class="wl-bar"><span class="small" id="polTotals">${polTotalsHtml(t, pats)}</span>
        <input id="polFind" data-f="q" type="search" maxlength="80" placeholder="Filter by payer, code or reason" aria-label="Filter the patterns by payer, code or reason" style="min-width:14rem">
        <label class="small">Your name <input id="polName" maxlength="40" value="${esc(polName())}" placeholder="kept with each decision" aria-label="Your name, kept with each decision" style="width:10rem"></label></div>
      ${polNarrow() ? `<div id="polTable">${pats.map((p,i)=>polCard(p, i)).join('')}</div>`
        : `<div class="scroll"><table class="small" id="polTable"><thead><tr><th>Payer</th><th>Code</th><th>Reason</th><th class="num">Items</th><th class="num" title="Estimate: the shortfall against the payer's usual rate">Dollars (est.)</th><th class="num" title="Open items inside the safe date to appeal, or the payer's own limit (one at a time)">Still appealable</th><th class="num">By EMA's rule</th><th class="num">Paid later before</th><th>Decision</th></tr></thead>
      <tbody>${pats.map((p,i)=>polRow(p, i)).join('')}</tbody></table></div>`}
      ${pats.length > POL_SHOW ? `<button class="ghost" id="polAll">Show all ${pats.length.toLocaleString()} patterns</button>` : ''}
      <div class="small muted mt-2">"By EMA's rule": items EMA wrote off the day the payer's answer posted, with nothing paid after. "Paid later before": how often this payer paid such a denial later, from the remittance archive; for a code the payer almost never pays, the share of its answered lines it paid.${t.run_at ? ` Counts as of the run on ${esc(longDate(practiceDate(t.run_at)))}; a decision takes effect at the next run.` : ''}</div>
      <div class="todo-err sev-high small" id="polErr" role="alert"></div></div>`
    : `<div class="panel"><div class="empty">No denial written off in EMA is on file${t.run_at ? '' : ' yet: the run that reads EMA\'s Production report fills this page'}.</div></div>`}`;
  polBindSkin(v, t.skin);
  polBindCodes(v, t.codes);
  polBindSwitches(v, t.switches);
  polBindFloor(v, t.floor);
  polBind(v, pats, t);
}

function polFindText(p){ return (p.payer_group + ' ' + p.code + ' ' + p.reason + ' ' + (p.reason_text||'') + ' ' + (POL_KIND[p.kind]||'')).toLowerCase(); }
function polReason(p){
  const label = p.kind === 'payer_policy' ? 'Payer policy' : (p.reason || '–');
  return `${esc(label)}${p.reason_text ? `<div class="small muted" title="${esc(p.reason_text)}">${esc(p.reason_text.length > 60 ? p.reason_text.slice(0, 57) + '...' : p.reason_text)}</div>` : ''}${p.kind === 'contractual' ? '<div class="small muted">posted by EMA as contractual</div>' : ''}${polWhy(p)}`;
}
// why the payer does not pay the code (the owner's decision 4): the researched verdict and rule with its sources, what the
// note or the claim must show, and the run's evidence from the remittances, folded under the reason
const POL_VERDICT_CLS = {never_payable: 'sev-high', claim: 'sev-medium', note: 'ok', unclear: 'muted'};
function polWhy(p){
  if(p.kind !== 'payer_policy') return '';
  const r = p.research, why = p.why || [];
  if(!r && !why.length) return '<div class="small muted">Not researched yet</div>';
  const src = r ? (r.sources || []).filter((s, i, a) => s && s.title && a.findIndex(x => x && x.title === s.title) === i) : [];
  return `${r ? `<div class="small ${POL_VERDICT_CLS[r.verdict] || 'muted'}">${esc(r.verdict_words || r.verdict)}</div>` : '<div class="small muted">Not researched yet</div>'}
    <details class="small"><summary>Why</summary>
      ${why.length ? `<ul>${why.map(w => `<li>${esc(w)}</li>`).join('')}</ul>` : ''}
      ${r && r.rule ? `<div><b>The payer's rule:</b> ${esc(r.rule)}</div>` : ''}
      ${r && r.what_to_show ? `<div><b>What the note or the claim must show:</b> ${esc(r.what_to_show)}</div>` : ''}
      ${src.length ? `<div class="muted">${src.map(s => /^https:\/\//.test(String(s.url || '')) ? `<a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${esc(s.title)}</a>${s.date ? ', ' + esc(s.date) : ''}` : esc(s.title)).join(' · ')}</div>` : ''}
    </details>`;
}
// the dollars of a row: a write-off pattern's shortfall (an estimate); a code the payer almost never pays, what its
// set-aside denials would bring (an estimate); a reason posted as contractual, what EMA wrote off that way (in no total)
function polMoney(p){
  if(p.kind === 'contractual') return `<span title="${esc(p.basis || '')}">${money(p.written_off_cents)}</span><div class="small muted">written off, in no total</div>`;
  return `<span title="${esc(p.basis || '')}">${money(p.cents)}</span>${polUpper(p)}`;
}
function polAppealable(p){
  if(p.kind === 'contractual') return p.inside_cents ? `<b title="What EMA wrote off as contractual on lines still inside the payer's window">${money(p.inside_cents)}</b><div class="small muted">inside a window</div>` : '<span class="muted">none</span>';
  if(p.appealable == null) return '<span class="muted" title="Worked out line by line once you choose Pursue">–</span>';
  const later = p.later_only ? `<div class="small muted">${esc(polLater(p))}</div>` : '';
  if(!p.appealable) return `<span class="muted">none</span>${later}`;
  return `<b title="${esc(p.basis || '')}">${money(p.appealable_cents)}</b><div class="small muted">${esc(pl(p.appealable, 'item'))}${p.legal_only ? `; ${esc(pl(p.legal_only, 'item'))} only by the payer's own limit, one at a time` : ''}</div>${later}`;
}
function polItemsCell(p, i){
  if(p.kind === 'payer_policy') return `<span title="${p.decision === 'accept' ? 'Denials the run took off Work now as the accepted policy' : 'Denials in the Worklist while this is pursued (the default); Accept takes them off Work now at the next run'}">${Number(p.items||0).toLocaleString()}</span>${p.left_out_n ? `<div class="small muted" title="The payer answered the claim on its other lines and did not name these. There is no denial to appeal, only a call about a code it almost never pays">+ ${polLeftOut(p)}</div>` : ''}`;
  return p.items ? `<a href="#" class="polItems" data-i="${i}" title="List these items">${Number(p.items).toLocaleString()}</a>` : '0';
}
function polRow(p, i){
  return `<tr data-i="${i}"${i >= POL_SHOW ? ' hidden' : ''} data-find="${esc(polFindText(p))}">
    <td>${esc(p.payer_group || '–')}</td><td>${p.code ? esc(polCode(p)) : (p.kind === 'contractual' ? '<span class="muted">every code</span>' : '–')}</td><td>${polReason(p)}</td>
    <td class="num">${polItemsCell(p, i)}</td>
    <td class="num">${polMoney(p)}</td>
    <td class="num">${polAppealable(p)}</td>
    <td class="num">${p.auto == null ? '<span class="muted">–</span>' : Number(p.auto).toLocaleString()}</td><td class="num">${polShare(p)}</td>
    <td class="polDec" data-i="${i}">${polSegs(p, i)}</td></tr>
    <tr class="polItemsRow" data-for="${i}" hidden><td colspan="9"></td></tr>`;
}

// items EMA wrote off on a line no rate prices have no shortfall: what EMA wrote off on them (the charge less what was
// paid) is an upper bound, shown apart and never added to the dollars
function polUpper(p){
  if(!p.upper_n) return '';
  return `<div class="small muted" title="${esc(pl(p.upper_n, 'item'))} no rate prices: EMA wrote off up to this much on them, the charge less what was paid. Not in the dollars.">+ up to ${money(p.upper_cents)} not priced</div>`;
}
function polAmt(x){
  if(x.kind === 'contractual') return `<span title="Written off as contractual (EMA's postings)">${money2(x.written_off_cents)}</span>`;
  if(x.shortfall_cents == null && x.written_off_basis === 'charge_less_paid' && x.written_off_cents)
    return `<span title="No rate prices this line: EMA wrote off this much, the charge less what was paid">up to ${money2(x.written_off_cents)}</span>`;
  return `<span title="Estimate: the shortfall against the payer's usual rate">${money2(x.shortfall_cents)}</span>`;
}
// an item's window, by the days its Work row reads (desk.js dueOf): the safe date; once that passed, the payer's own limit for
// the item's own request (it is still appealed, one at a time); past both, a later window another request still has, by its
// own verb and marked late (a corrected claim after the window to appeal closed), never "passed" over it
function polWindow(x){
  if(x.kind === 'contractual') return x.inside_cents ? `${money(x.inside_cents)} inside a window` : '<span class="muted">none inside a window</span>';
  if(!x.appeal_deadline) return '<span class="muted">no date</span>';
  const c = closesText(x.appeal_deadline), open = d => !!d && d >= siteDay();
  if(c.cls === 'muted' && open(x.legal_deadline)) return `<span class="due-soon" title="The safe date passed; the payer's own limit is later: send it now, one at a time">payer's limit ${esc(longDate(x.legal_deadline))}</span>`;
  if(c.cls === 'muted' && pastUsual(x) && open(x.closes_on))
    return `<span class="due-soon" title="Past the usual limit. Nobody has confirmed this payer's own, so it may still be taken">${esc(NOW_VERB[x.late_kind] || 'Act now')}, ${PAST_USUAL}</span>`;
  if(c.cls === 'muted' && open(x.closes_on)){
    const near = open(x.late_until) ? x.late_until : null;
    return `<span class="due-soon" title="Past its own deadline; a later window is open until ${esc(longDate(x.closes_on))}. Open the item for what can still go">${esc((near && LATE_VERB[x.late_kind]) || 'Act by')} ${esc(longDate(near || x.closes_on))}, late</span>`;
  }
  return `<span class="${c.cls}">${esc(c.text)}</span>`;
}

function polSegs(p, i){
  const acc = p.decision === 'accept', pur = p.decision === 'pursue' && !polLeftOpen(p);
  const tip = p.kind === 'payer_policy' ? [polLeftOpen(p) ? 'Pursue: its denials stay in the Worklist, and the next run lists the lines a remittance left out too' : 'Pursue (the default): every one of these denials stays in the Worklist', 'Accept: the next run takes them off Work now; they stay counted here']
    : p.kind === 'contractual' ? ['Pursue: have EMA post this reason as non-contractual, so its lines reach the denial queue', 'Accept: EMA is right to post it as contractual']
    : ['Pursue: the items stay in the work queue', 'Accept: the next run takes the items off the work queue; they stay findable'];
  return `<div class="segs" role="group" aria-label="Decision"><button class="seg ${pur?'on':''}" data-dec="pursue" data-i="${i}" aria-pressed="${pur}" title="${esc(tip[0])}">Pursue</button><button class="seg ${acc?'on':''}" data-dec="accept" data-i="${i}" aria-pressed="${acc}" title="${esc(tip[1])}">Accept</button></div>${polWhen(p)}`;
}
function polCard(p, i){
  const what = p.kind === 'contractual' ? `${money(p.written_off_cents)} written off as contractual (in no total)${p.inside_cents ? ` · <b>${money(p.inside_cents)}</b> inside a window` : ''}`
    : p.kind === 'payer_policy' ? `${esc(pl(p.items, 'denial'))} ${p.decision === 'accept' ? 'set aside' : 'in the Worklist'}, ${money(p.cents)} est.${p.left_out_n ? ` · ${polLeftOut(p)}` : ''}${p.answered ? ` · the payer paid ${Number(p.paid||0).toLocaleString()} of ${Number(p.answered).toLocaleString()} lines` : ''}`
    : `${esc(pl(p.items, 'item'))}, ${money(p.cents)} est.${p.upper_n ? ` (+ up to ${money(p.upper_cents)} not priced)` : ''}${p.appealable ? ` · <b>${money(p.appealable_cents)}</b> still appealable${p.legal_only ? ` (${esc(pl(p.legal_only, 'item'))} only by the payer's own limit)` : ''}` : ' · none still appealable'}${p.later_only ? ` · ${esc(polLater(p))}` : ''} · ${Number(p.auto||0).toLocaleString()} by EMA's rule${p.later_paid_share != null ? ` · ${Math.round(100*p.later_paid_share)}% paid later before` : ''}`;
  return `<div class="lab-card" data-i="${i}"${i >= POL_SHOW ? ' hidden' : ''} data-find="${esc(polFindText(p))}">
    <div><b>${esc(p.payer_group || '–')}</b> · ${p.code ? esc(polCode(p)) : 'every code'}${p.reason ? ' · ' + esc(p.reason) : ''}</div>
    ${p.reason_text ? `<div class="small muted">${esc(p.reason_text)}</div>` : ''}${polWhy(p)}
    <div class="small" style="margin:4px 0">${what}</div>
    <div class="polDec" data-i="${i}">${polSegs(p, i)}</div>
    ${p.items && p.kind !== 'payer_policy' ? `<a href="#" class="polItems small" data-i="${i}">List the ${esc(pl(p.items, 'item'))}</a>` : ''}
    <div class="polItemsRow" data-for="${i}" hidden><div></div></div></div>`;
}

function polBind(v, pats, t){
  const find = v.querySelector('#polFind'), all = v.querySelector('#polAll'), nameBox = v.querySelector('#polName');
  let everyone = !all;
  // a typed filter searches every pattern; with no filter, the first POL_SHOW until "Show all"
  const apply = () => { const q = find ? find.value.trim().toLowerCase() : '';
    v.querySelectorAll('#polTable [data-find]').forEach(tr => { const show = q ? tr.dataset.find.includes(q) : (everyone || Number(tr.dataset.i) < POL_SHOW);
      tr.hidden = !show;
      const sub = v.querySelector(`.polItemsRow[data-for="${tr.dataset.i}"]`); if(sub && !show) sub.hidden = true; }); };
  if(find) find.oninput = apply;
  if(all) all.onclick = () => { everyone = true; all.remove(); apply(); };
  if(nameBox) nameBox.onchange = () => polRemember(nameBox.value.trim().slice(0, 40));
  v.querySelectorAll('.polItems').forEach(a=>a.onclick=e=>{ e.preventDefault(); const i = Number(a.dataset.i), row = v.querySelector(`.polItemsRow[data-for="${i}"]`);
    if(!row) return; if(!row.hidden){ row.hidden = true; return; } row.hidden = false; polItems(row.firstElementChild, pats[i], 1); });
  polBindSegs(v, v, pats, t);
}

// the Pursue and Accept buttons: Accept asks once what it does; Pursue asks nothing. The row changes in place (the filter,
// "Show all" and the scroll stay), and the totals line with it
function polBindSegs(v, el, pats, t){
  el.querySelectorAll('[data-dec]').forEach(b=>b.onclick=async()=>{
    const i = Number(b.dataset.i), p = pats[i], dec = b.dataset.dec, err = v.querySelector('#polErr');
    if(!p || (p.decision === dec && !polLeftOpen(p))) return;
    if(dec === 'accept' && !(await RWShell.ask(b, polAcceptWords(p), {yes: 'Yes, accept'}))) return;
    const nameBox = v.querySelector('#polName'), name = (nameBox ? nameBox.value : polName()).trim().slice(0, 40);
    polRemember(name);
    const cell = v.querySelector(`.polDec[data-i="${i}"]`);
    if(cell) cell.querySelectorAll('[data-dec]').forEach(x=>x.disabled = true);
    try {
      const r = await api('/api/ema/policy', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({pattern: p.pattern, decision: dec, name})});
      const was = p.decision, leftOpen = polLeftOpen(p);
      Object.assign(p, {decision: r.decision || dec, decided_by: r.by || name, decided_at: r.at || new Date().toISOString(), pending: true});
      const tot = t.totals || (t.totals = {});
      tot.accepted = (tot.accepted || 0) + (p.decision === 'accept' ? 1 : 0) - (was === 'accept' ? 1 : 0);
      if((was === 'decide' || leftOpen) && p.kind === 'payer_policy' && tot.decide){ const lo = leftOpen ? p.left_out_n : 0, all = was === 'decide';
        tot.decide = {patterns: tot.decide.patterns - 1, items: tot.decide.items - (all ? p.items||0 : 0) - lo, left_out_n: (tot.decide.left_out_n||0) - lo,
          cents: tot.decide.cents - (all ? p.cents||0 : 0) - (lo ? p.left_out_cents||0 : 0)}; }
      const c2 = v.querySelector(`.polDec[data-i="${i}"]`); if(c2){ c2.innerHTML = polSegs(p, i); polBindSegs(v, c2, pats, t); }
      const tl = v.querySelector('#polTotals'); if(tl) tl.innerHTML = polTotalsHtml(t, pats);
      if(err) err.textContent = '';
    } catch(e){ const c3 = v.querySelector(`.polDec[data-i="${i}"]`); if(c3) c3.querySelectorAll('[data-dec]').forEach(x=>x.disabled = false);
      if(err) err.textContent = 'Not saved: ' + (e.message || 'no answer from the site') + '. Try again.'; }
  });
}
function polAcceptWords(p){
  const who = polWho(p);
  if(p.kind === 'payer_policy') return `Accept this payer's policy (${who})?${p.research && p.research.verdict !== 'never_payable' ? `\n\nThe research says this is ${String(p.research.verdict_words || '').toLowerCase()}: some of these may still be paid.` : ''}\n\n${pl(p.items, 'denial')} worth ${money(p.cents)} (est.) leave Work now at the next run and stay counted here.${p.left_out_n ? ` The ${pl(p.left_out_n, 'line')} a remittance left out (${money(p.left_out_cents)}, est.) ${p.left_out_n === 1 ? 'is' : 'are'} counted with them.` : ''} Pursue brings them back.`;
  if(p.kind === 'contractual') return `Accept that EMA posts ${p.reason || 'this reason'} as contractual for ${p.payer_group}?\n\n${money(p.written_off_cents)} was written off that way. The item about it is closed at the next run as the policy. Pursue brings it back.`;
  return `Accept this pattern (${who})?\n\n${pl(p.items, 'item')} worth ${money(p.cents)} (est.)${p.appealable ? `, ${money(p.appealable_cents)} of it still appealable,` : ''} leave the work queue at the next run, as written off by the policy.${p.later_only ? ` ${polLater(p)}, can still be recovered.` : ''} They stay findable, and Pursue brings them back.`;
}

// one page of a pattern's items. Opening one sets the list the item's Next and "Mark sent and open the next" walk
async function polItems(cell, p, page){
  cell.innerHTML = '<div class="muted small">loading…</div>';
  let r; try { r = await api('/api/ema/policy/items?'+qs({pattern: p.pattern, page})); } catch(e){ cell.innerHTML = `<div class="small sev-high">The items did not come back: ${esc(e.message)}.</div>`; return; }
  const pages = Math.max(1, Math.ceil((r.count||0) / (r.size||POL_PAGE)));
  const rows = r.rows || [];
  const when = x => x.kind === 'contractual' ? esc(x.year || '') : esc(longDate(x.service_date));
  // the Skin substitute label beside the code (features.js skinTagHtml; review r-5)
  const code = x => (x.kind === 'contractual' ? esc((x.top_codes || []).join(', ')) : esc(x.procedure_code||''))
    + (typeof skinTagHtml === 'function' && x.skin_kind ? ' ' + skinTagHtml(x) : '');
  const list = polNarrow() ? rows.map(x=>`<div class="row check" tabindex="0" role="button" data-id="${esc(x.finding_id)}"><div><b>${polAmt(x)}</b> · ${code(x)} · ${when(x)}
      <div class="small">${esc(x.state_text||'')} · ${polWindow(x)} · ${esc(x.outcome_text||'')}</div></div></div>`).join('') : '';
  const head = r.note ? `<div class="small">${esc(r.note)}</div>`
    : `<div class="small"><b>${esc(pl(r.count, 'item'))}</b>${r.cents ? `, ${money(r.cents)} (est.)` : ''}${r.written_off_cents ? `${r.cents ? ' and' : ','} ${money(r.written_off_cents)} written off as contractual` : ''}. Open one to see its story and its next step.</div>`;
  cell.innerHTML = `${head}
    ${rows.length ? (list || `<table class="small"><thead><tr><th>Service</th><th>Code</th><th>Claim</th><th class="num">Amount</th><th>Window</th><th>State</th><th>What EMA did</th></tr></thead>
    <tbody>${rows.map(x=>`<tr class="row" tabindex="0" data-id="${esc(x.finding_id)}"><td class="day">${when(x)}</td><td>${code(x)}</td><td>${esc(x.patient_control_number||'')}</td>
      <td class="num">${polAmt(x)}</td><td>${polWindow(x)}</td><td>${esc(x.state_text||'')}</td><td>${esc(x.outcome_text||'')}</td></tr>`).join('')}</tbody></table>`) : ''}
    ${pages > 1 ? `<div class="pager"><button class="polPrev" ${page<=1?'disabled':''}>‹ prev</button><span>page ${page} of ${pages}</span><button class="polNext" ${page>=pages?'disabled':''}>next ›</button></div>` : ''}`;
  const ids = rows.map(x => x.finding_id), wl = 'policy:' + p.pattern;
  cell.querySelectorAll('.row[data-id]').forEach(tr=>{ const open = () => {
      state.worklist = ids.slice(); state.wlTotal = r.count; state.wlKey = wl;
      state.wlNext = async () => { if(state.wlKey !== wl) return 0; const at = (page - 1) * (r.size||POL_PAGE) + (state.worklist||[]).length;
        const more = await api('/api/ema/policy/items?'+qs({pattern: p.pattern, page: Math.floor(at / (r.size||POL_PAGE)) + 1}));
        if(state.wlKey !== wl) return 0; const seen = new Set(state.worklist||[]); const fresh = (more.rows||[]).map(x=>x.finding_id).filter(x=>!seen.has(x));
        state.worklist = (state.worklist||[]).concat(fresh); return fresh.length; };
      if(typeof openDetail === 'function') openDetail(tr.dataset.id); };
    tr.onclick = open; tr.onkeydown = e=>{ if(e.key==='Enter'||e.key===' '){ e.preventDefault(); open(); } }; });
  const pv = cell.querySelector('.polPrev'), nx = cell.querySelector('.polNext');
  if(pv) pv.onclick = () => polItems(cell, p, page-1);
  if(nx) nx.onclick = () => polItems(cell, p, page+1);
}
