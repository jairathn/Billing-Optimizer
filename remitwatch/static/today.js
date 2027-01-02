// RemitWatch daily screens: Today (what to do now), Bigger wins (money fixed once, collected on every future claim), More
// (the analysis pages), the first-visit guide and the What to do box of an item. The category pages and the Worklist are in
// desk.js. Loaded after features.js and before the page's own script; uses its helpers (api, esc, money, money2, state,
// render, openDetail, setFindingStatus).

const KIND_STYLE = {fix:'k-fix', auth:'k-auth', note:'k-note', rule:'k-rule', rate:'k-rate', chase:'k-chase', follow:'k-chase', check:'k-check', bill:'k-bill', post:'k-post'};
const STATUS_WORDS = {open:'To do', in_progress:'Started', appealed:'Sent', resolved:'Paid', lost:'Lost', dismissed:'Let go'};
const OWNER_OF = {fix:'Billing', auth:'Front desk', note:'Clinicians and coder', rule:'Billing', rate:'Billing', check:'Front desk and billing', bill:'Billing', post:'Payment posting'};
const GUIDE_KEY = 'rw:guide:v1';

function guideSeen(){ try { return localStorage.getItem(GUIDE_KEY) === '1'; } catch(e){ return false; } }
function guideDone(){ try { localStorage.setItem(GUIDE_KEY, '1'); } catch(e){} }
function guideReset(){ try { localStorage.removeItem(GUIDE_KEY); } catch(e){} }

async function brief(force){
  if(force || !state.brief || Date.now() - state.briefAt > 60000){
    state.brief = await api('/api/brief'); state.briefAt = Date.now();
    if(typeof updateBadges === 'function') updateBadges(state.brief);
    if(typeof shellHeader === 'function') shellHeader();      // the sidebar's counts and the page's title (index.html)
  }
  return state.brief;
}
function kindOf(b, k){ return (b.work_types||[]).find(t=>t.key===k) || {key:k, label:k, how:'', needs:''}; }
function labelOf(b, sig){ return (b.labels||{})[sig] || {label: sig, next: '', work: null}; }
// a credit nobody is owed (the rules' posting rules: a takeback EMA never posted, EMA's own posting) is named on the Work list
// as what it is, a posting problem in EMA, never as money to refund (the owner, 4 Dec 2026)
const POSTING_CREDIT = new Set(['credit_unposted_takeback', 'credit_posting_gap']);
const POSTING_LABEL = {label: 'Posting problem in EMA: nothing is owed back', short: 'Posting problem in EMA',
  next: 'Fix the posting in EMA as the item shows. Nobody is owed the credit: do not refund it.'};
// a refusal whose payer's own answer says another thing than its signal's label (r.said: a coverage policy, the wrong payer, no
// coverage that day: api._with_said) is named by it
// an item's payer: its group, or the company's own name where the group is our label for many of them (api._with_said)
function payerOf(r){ return r.payer_said || r.payer_group || ''; }
function rowLabelOf(b, r){ return r.signal === 'CREDIT_BALANCE' && POSTING_CREDIT.has(r.state_rule) ? POSTING_LABEL : Object.assign({}, labelOf(b, r.signal), r.said || {}); }
// today as the site counts it: the brief's date, the practice's day (a window stays open until midnight where the practice
// is), so the page agrees with the lists on which windows are still open. Before the brief is read: the reader's own day.
function localDay(){ const n = new Date(); return `${n.getFullYear()}-${String(n.getMonth()+1).padStart(2,'0')}-${String(n.getDate()).padStart(2,'0')}`; }
function siteDay(){ return (state.brief && state.brief.today) || localDay(); }
// the practice's date of a stored moment (an ISO time with its zone, as the server writes them): a send at 9:30 PM Eastern
// is that day's, as the server dates it (runtime.practice_date), in the zone the brief names. A plain day, a time with no
// zone, or a page with no brief yet (or a zone this browser does not know) say the day as written.
function practiceDate(iso){ const s = String(iso || ''), tz = state.brief && state.brief.tz, t = /T\d\d:\d\d.*([zZ]|[+-]\d\d:?\d\d)$/.test(s) ? new Date(s) : null; if(!t || isNaN(t) || !tz) return s.slice(0, 10); try { const p = Object.fromEntries(new Intl.DateTimeFormat('en-US', {timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit'}).formatToParts(t).map(x => [x.type, x.value])); return `${p.year}-${p.month}-${p.day}`; } catch(e){ return s.slice(0, 10); } }
// a stored moment's date and time where the practice is ('2026-11-24 21:30'), in the zone the brief names, as the server
// dates it; with no brief yet (or a zone this browser does not know) UTC's, said as UTC. A time with no zone, as written.
function practiceTime(iso){ const s = String(iso || ''), tz = state.brief && state.brief.tz, t = /T\d\d:\d\d.*([zZ]|[+-]\d\d:?\d\d)$/.test(s) ? new Date(s) : null; if(!t || isNaN(t)) return s.replace('T', ' ').slice(0, 16); if(tz){ try { const p = Object.fromEntries(new Intl.DateTimeFormat('en-US', {timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'}).formatToParts(t).map(x => [x.type, x.value])); return `${p.year}-${p.month}-${p.day} ${p.hour}:${p.minute}`; } catch(e){} } const u = t.toISOString(); return `${u.slice(0, 10)} ${u.slice(11, 16)} UTC`; }
function daysUntil(d){ if(!d) return null; const t = new Date(d+'T00:00:00Z'), n = new Date(siteDay()+'T00:00:00Z'); return Math.round((t-n)/86400000); }
function closesText(d){
  const n = daysUntil(d);
  if(n==null) return {text:'no date', cls:'muted'};
  if(n < 0) return {text: n===-1 ? 'passed yesterday' : `passed ${-n} days ago`, cls:'muted'};
  if(n === 0) return {text:'closes today', cls:'due-now'};
  if(n === 1) return {text:'tomorrow', cls:'due-now'};
  return {text:`in ${n} days`, cls: n < 7 ? 'due-now' : (n < 30 ? 'due-soon' : '')};
}
function rwMonth(m){ const x = new Date((m||'')+'-15T00:00:00Z'); return isNaN(x) ? esc(m||'') : x.toLocaleDateString('en-US', {month:'long', year:'numeric', timeZone:'UTC'}); }
function longDate(d){ const x = new Date((d||'')+'T00:00:00Z'); return isNaN(x) ? esc(d||'') : x.toLocaleDateString('en-US', {month:'short', day:'numeric', year:'numeric', timeZone:'UTC'}); }
function goWork(filt){ state.tab = 'worklist'; location.hash = 'worklist'; state.filt.worklist = Object.assign({status:'open,in_progress', deadline:'valid'}, filt||{}); state.page.worklist = 0; if(state.lim) state.lim.worklist = 0; render(); }
// Today's Start (CRITIQUE_premium change 1, review d-5): the step's list is drawn behind and its first item opens in the
// panel at once, the panel saying where the person is ("Step 1 · Item 1 of 9"); j and k walk the step's list. The step's
// title still opens the list alone.
async function goWorkFirst(filt, label){
  state.tab = 'worklist'; location.hash = 'worklist'; state.filt.worklist = Object.assign({status:'open,in_progress', deadline:'valid'}, filt||{});
  state.page.worklist = 0; if(state.lim) state.lim.worklist = 0;
  await render();
  const ids = state.worklist || [];
  if(state.tab !== 'worklist' || !ids.length || typeof openDetail !== 'function') return;
  state.queueLabel = label;
  openDetail(ids[0], {walk: true});
}
// the kind of work an item takes, as insights.work_type decides it: an item back in Work now after its work goes by what is
// due now (b.work_again, from states.WORK_AGAIN: follow up with the payer, or check first); else by its signal and its later
// window (signalKindFor). A claim no payer ever answered stays "chase" while its follow-up has had no answer either
// (b.still_unanswered, from states.STILL_UNANSWERED), as Today's "Chase claims the payer never answered" counts it
function kindFor(b, r){
  const own = signalKindFor(b, r), again = ((b && b.work_again) || {})[r.state_rule];
  if(!again || (own === 'chase' && ((b && b.still_unanswered) || []).includes(r.state_rule))) return own;
  return again;
}
// the kind its signal names (ownKindFor), whatever its state says is due now, as the server's send reads it
// (api._letter_kind): an item open only under a later window goes by that window's work, under the rules route_of reads it
// under (b.late_kind_rules, states.LATE_KIND_RULES: open_late, a person's Started...; the review of 14 Dec 2026, M1). One
// open only under a later window for a corrected claim, or for Medicare's reopening (late_kind 'corrected', 'reopening':
// insights.LATE_FIX_KINDS), takes that, whatever its signal's own appeal or check, except a denial only EMA saw (its EOB first); a corrected claim's denial open
// only under a later dispute window (late_kind 'appeal': insights.LATE_DISPUTE_FROM) takes a dispute with the note, except a
// denial only EMA saw and a claim that never reached a payer. A person's own appeal by fax goes by it, as the server's send does
// (api.appeals_send): the item's panel offers its fax, its packet and its letter's preview by it, so an appeal sent again
// after every fax failed, or a letter a person sends after checking the item, is never refused by the page while the server
// takes it (the review of 11 Dec 2026). The lists, the counts and a bulk send go by kindFor. No rule of b.work_again is
// one of b.late_kind_rules, so the two readings never meet on one item.
function signalKindFor(b, r){
  const k = ownKindFor(b, r), late = ((b && b.late_kind_rules) || ['open_late']).includes(r.state_rule);
  if(late && ['corrected', 'reopening'].includes(r.late_kind) && r.signal !== 'EMA_DENIED' && ['note', 'rule', 'check'].includes(k)) return 'fix';
  if(late && r.late_kind === 'appeal' && !['EMA_DENIED', 'REJECTED_PRE_PAYER', 'NOT_SENT'].includes(r.signal) && k === 'fix') return 'note';
  return k;
}
// the kind its signal's problem takes (insights._signal_kind): a modifier denial detection gives a dispute (its payer paid
// others like it as billed: insights.AS_BILLED_SIGNALS) is the dispute with the note; a share whose second payer has the claim
// already (insights.ASKED_SIGNALS) is a follow-up with it, never a bill to send; a whole claim denied, and a denial only
// EMA saw, by its action and reason (b.claim_denials, insights.CLAIM_DENIALS; the review of 11 Dec 2026: an EMA denial's row
// named another kind than its list and count)
function ownKindFor(b, r){
  if(r.signal === 'DENIED_MISSING_MODIFIER' && r.actionable === 'appeal') return 'note';
  if(r.signal === 'SECONDARY_NOT_BILLED' && r.actionable === 'ask_second') return 'follow';
  if(((b && b.claim_denials) || ['CLAIM_DENIED_UNPAID']).includes(r.signal)){
    if(r.actionable === 'correct_and_resubmit') return 'fix';
    const ck = (b && b.claim_kinds) || {};
    return Object.keys(ck).find(k => (ck[k]||[]).includes(String(r.carc||''))) || 'check';
  }
  const lb = labelOf(b || {}, r.signal);
  return lb.work || ({correct_and_resubmit:'fix', appeal:'rule'}[r.actionable] || 'check');
}
const pl = (n, one, many) => `${Number(n||0).toLocaleString()} ${Number(n) === 1 ? one : (many || one + 's')}`;
// what waits under the codes a payer almost never pays: denials, and the lines a remittance left out (on no list until decided)
const policyWaits = dc => { const lo = Number(dc.left_out_n || 0), n = Number(dc.items || 0) - lo;
  return [n || !lo ? pl(n, 'denial') : '', lo ? pl(lo, 'line') + ' a remittance left out' : ''].filter(Boolean).join(' and '); };
function kindBadge(b, k){ return `<span class="kind ${KIND_STYLE[k]||''}">${esc(kindOf(b,k).label)}</span>`; }

// ---------------------------------------------------------------- the first-visit guide
function guideHtml(b){
  const w = (b && b.work && b.work.total) || {};
  return `<div class="guide" id="guide">
    <div class="guide-head"><h2>How RemitWatch works</h2><button class="ghost" id="guideClose" aria-label="Close the guide">✕</button></div>
    <p class="lead">RemitWatch reads every payment your payers send and lists the money they kept that you can still get back, with what to do about each item and the date it must be done by.</p>
    <ol class="steps">
      <li><b>Start at the top of Today.</b> Most likely to win lists the work most likely to be paid, first. A red box such as SKIN SUB or BILL THE PATIENT marks an item seldom worth your time, with one button that takes it off the list. Then the plan: step 1 is always what closes soonest. ${w.n ? `Right now ${Number(w.n).toLocaleString()} items worth ${money(w.cents)} are still inside their filing windows.` : ''}</li>
      <li><b>Open an item.</b> The box at the top says what happened and what to do. Do it in EMA or the payer's portal, then press <b>Mark sent</b>. The next item opens.</li>
      <li><b>When the payer pays,</b> RemitWatch sees it in the next remittance and marks the item Paid by itself. If the payer says no, press <b>Lost</b>.</li>
    </ol>
    <div class="guide-more"><b>Work</b> in the sidebar has every claim item in one list, most likely to win first. Its views (<b>Denials</b>, <b>Bundling</b>, <b>Downcoding</b>, <b>Contracts</b>, <b>Fees and takebacks</b>) hold the same work by category; the red number beside a view is what in it closes within 7 days. <b>Bigger wins</b> is money you fix once and collect on every future claim: contracts, your fees, payment fees and denial causes. <b>Data</b> tells you when the numbers cannot be trusted yet.</div>
    <div class="actions"><button class="primary" id="guideGo">Show me the first item</button><button id="guideOk">Got it</button></div>
  </div>`;
}
function bindGuide(v){
  const g = v.querySelector('#guide'); if(!g) return;
  const close = () => { guideDone(); g.remove(); };
  g.querySelector('#guideClose').onclick = close;
  g.querySelector('#guideOk').onclick = close;
  // the first item to work: in Work now (never one that waits on the payer or a question for the owner), soonest first
  g.querySelector('#guideGo').onclick = () => { guideDone(); goWork({state:'todo', deadline:'valid', sort:'deadline', first:'1'}); };
}
function openGuide(){ guideReset(); if(state.tab !== 'today'){ state.tab = 'today'; location.hash = 'today'; } render(); }

// ---------------------------------------------------------------- Today
// One banner only when a feed is late (safe mode has its own bar above every page); the page head; one strip whose
// figures add up (Work now as the whole, its new items and follow-ups due as parts, what closes within 7 days inside it,
// and beside it the week's progress and what deadlines took); the plan; What changed and Bigger wins side by side; the
// batches last. The money scoreboard and the items by state are on Results (tdBoard), EMA's exports line on Data
// (tdEmaInto), the self-checks on Data with a dot on Data in the sidebar.
async function todayTab(v){
  // The plan comes from the brief and is drawn as soon as the brief answers. EMA's counts by state (/api/ema/today) fill
  // the strip when they come: a slow answer never holds the plan back, a failed one says so in one line, and step 1 never
  // says all clear before an answer says no feed is behind
  const tdP = api('/api/ema/today').catch(()=>null);
  const b = await brief(true);
  if(!b.ready){ v.innerHTML = '<div class="panel"><h2>Nothing analysed yet</h2><div class="note">The first analysis run has not finished. Open Data and press Sync and analyse now.</div></div>'; return; }
  const look = {blind: undefined};       // undefined: no answer yet; null: none came back; true or false: what it said
  // the day the lists count by (the brief's), not the browser's: the eyebrow and "closes today" agree
  const day = new Date(siteDay()+'T12:00:00Z').toLocaleDateString('en-US', {weekday:'long', month:'long', day:'numeric', timeZone:'UTC'});
  const alerts = (state.alertsNew||[]).filter(a=>!['DEADLINE','STALE_FEED','PROVIDER_TARGETED','SWING'].includes(a.kind) && a.severity!=='info').slice(0,3);   // a big change in one run has the banner above every page
  const steps = tdSteps(b, look);
  // the likeliest wins are asked at once (the rows wait on nothing else); the flagged ones only while they are shown
  const hidden = tdHidden(b), wins = twAsk(b, hidden);
  if(hidden) flaggedLink(true);                 // the link says what the page shows, whichever kept the choice
  v.innerHTML = `${guideSeen() ? '' : guideHtml(b)}
    <div id="tdBlind"></div>
    <div id="tdHealth">${tdHealthHtml(b, look.blind)}</div>
    <div class="today-head"><div><span class="eyebrow">${esc(day)}</span><h1 class="page-title">Today</h1></div></div>
    <div id="tdCountsSlot">${tdStripHtml(undefined, b)}</div>
    <div id="tdOwnerSlot">${tdOwnerHtml(b)}</div>
    <div id="tdSkinSlot">${tdSkinHtml(b)}${tdOwnerRuleHtml(b)}${tdTableHtml(b)}${tdEveryHtml(b)}</div>
    <div id="tdMoreSlot"></div>
    ${wins ? twHeadHtml(b, hidden) + '<div class="tw" id="tdWins" aria-live="polite"><div class="tw-wait muted small">Ranking the work…</div></div>' : ''}
    <div class="section-head"><h2 id="tdPlanHead">${tdPlanHead(steps)}</h2></div>
    <div class="plan" id="tdPlan">${tdPlanHtml(steps, !!wins)}</div>
    <div class="grid two td-pair">
      <section class="panel td-changed"><div class="panel-head"><h2>What changed</h2><a href="#alerts" class="small">All alerts</a></div>
        ${alerts.length ? alerts.map(a=>`<a href="#" class="change seeA" data-id="${esc(a.alert_id)}"><span class="dot sev-${esc(a.severity)}" aria-hidden="true"></span><div>${esc(a.title)}</div>${TD_CHEV}</a>`).join('')
          : '<div class="muted small">No payer changed how it pays in the newest runs.</div>'}</section>
      <section class="panel wins-teaser"><div class="panel-head"><h2>Bigger wins</h2><a href="#wins" class="small" id="goWins">Open Bigger wins</a></div>
        <div class="muted small">Fixed once, collected on every future claim.</div>${winsTeaser(b)}</section>
    </div>
    <div class="section-head"><h2>Batches</h2><span class="hint">One kind of work for one payer, so one person can clear a pile in one sitting. ${pl(b.batches.length, 'batch')}, ${money(b.work.total.cents)} inside a filing window.</span></div>
    <div class="list-card batches" id="batchList">${batchRows(b, b.batches.slice(0, 8))}</div>
    ${b.batches.length > 8 ? `<button class="ghost" id="allBatches">Show all ${b.batches.length} batches</button>` : ''}`;
  bindGuide(v);
  tdBindPlan(v, b, look);
  tdBindLinks(v.querySelector('#tdHealth'));
  tdBindStrip(v.querySelector('#tdCountsSlot'), null);
  bindBatches(v, b);
  const sk = v.querySelector('[data-skin-go]'); if(sk) sk.onclick = e => { if(e) e.preventDefault(); goWork({state:'skin_policy', status:'all', deadline:'', sort:'shortfall'}); };
  tdBindTable(v);
  tdBindEvery(v);
  tdBindOwner(v, b);
  const all = v.querySelector('#allBatches'); if(all) all.onclick = () => { v.querySelector('#batchList').innerHTML = batchRows(b, b.batches); bindBatches(v, b); all.remove(); };
  v.querySelectorAll('.seeA').forEach(x=>x.onclick=e=>{ if(e) e.preventDefault(); const a = alerts.find(y=>y.alert_id===x.dataset.id); if(a && typeof seeAlert==='function') seeAlert(a); });
  const gw = v.querySelector('#goWins'); if(gw) gw.onclick = e => { if(e) e.preventDefault(); state.tab='wins'; location.hash='wins'; render(); };
  twBindHead(v, b, hidden);
  const drawn = wins ? twFill(v, b, wins, hidden) : Promise.resolve();
  // what the blind spot says decides step 1 and whether the late-feed banner says it (the blind spot says it in dollars)
  const seen = blind => { look.blind = blind;
    const h = v.querySelector('#tdHealth'); if(h){ h.innerHTML = tdHealthHtml(b, blind); tdBindLinks(h); }
    tdBindPlan(v, b, look, true); };
  const td = await tdP;
  const el = v.querySelector('#tdCountsSlot'), bb = v.querySelector('#tdBlind');
  if(td){
    if(el){ el.innerHTML = tdStripHtml(td, b); tdBindStrip(el, td); }
    const more = v.querySelector('#tdMoreSlot'); if(more){ more.innerHTML = tdMoreHtml(td); tdBindCounts(more, td); }
    if(bb){ bb.innerHTML = tdBlindHtml(td.blind); tdBindLinks(bb); }
    seen(!!(td.blind && td.blind.blind));
    await drawn;
    return;
  }
  // the counts did not come back (a store busy with a run, a cold start): the blind spot is asked on its own, as every
  // other page asks it, and nothing is ticked as clear while it is not known
  if(el){ el.innerHTML = tdStripHtml(null, b) + `<div class="oneline sev-medium" id="tdCountsFail">Today's EMA counts did not come back. Reload in a minute.</div>`; tdBindStrip(el, null); }
  const bl = await tdBlindBanner(bb);
  seen(bl ? !!bl.blind : null);
  await drawn;
}

// ---------------------------------------------------------------- Today: the likeliest wins and the flags
// The owner's orders of 8 Dec 2026. The plan leads with the work most likely to be paid: the Worklist's own default list
// ("Most likely to win", api.findings sort=likely, remitwatch/flags.py: money already received first, then the payer's
// recovery rate weighed by how many past cases it rests on, then the dollars, then the day due), each row with its chance in
// words (its basis on hover) and a deadline mark when its window closes within 7 days. The flagged items (SKIN SUB, 77600
// RADIATION, RADIATION, BILL THE PATIENT) come after every other one, each with its red box in words and the one press that
// takes it off the list. "Hide flagged" takes them off Today and out of the lists the plan opens in one press; this browser
// keeps the choice (localStorage), and so does the link (?flagged=hide, which wins over the browser's choice).
const TW_ROWS = [10, 5], TW_FLAGGED = [5, 3];           // rows at a desk's width, and at a phone's
const FLAGGED_KEY = 'rw:flagged';
function flaggedHidden(){
  let said = null;
  try { said = new URLSearchParams(location.search || '').get('flagged'); } catch(e){}
  if(said === 'hide' || said === 'show') return said === 'hide';
  try { return localStorage.getItem(FLAGGED_KEY) === 'hide'; } catch(e){ return false; }
}
function flaggedLink(hide){
  try {
    const q = new URLSearchParams(location.search || ''), was = q.get('flagged');
    if(hide ? was === 'hide' : !was) return;
    if(hide) q.set('flagged', 'hide'); else q.delete('flagged');
    const s = q.toString();
    history.replaceState(null, '', (location.pathname || '/') + (s ? '?' + s : '') + (location.hash || ''));
  } catch(e){}
}
function flaggedRemember(hide){ try { localStorage.setItem(FLAGGED_KEY, hide ? 'hide' : 'show'); } catch(e){} flaggedLink(hide); }
// hidden only while something is flagged: with nothing flagged Today says nothing of flags (the choice is kept for later)
function tdHidden(b){ return !!((b && b.flags) || {}).n && flaggedHidden(); }
// a list Today opens: its flagged items after every other one, or left out while they are hidden (the Worklist says so)
function tdFlagGo(go, b){
  if(!((b && b.flags) || {}).n) return Object.assign({}, go);
  return Object.assign({}, go, flaggedHidden() ? {flag: 'out'} : {flags_last: '1'});
}
// the two lists the rows come from, as the Worklist lists them (its billers' items): the unflagged ones, most likely to win
// first, and the flagged ones in the same order. null when the site has no likely list (nothing in Work now)
function twAsk(b, hidden){
  if(!b || !b.likely || !b.likely.n) return null;
  const i = tdNarrow() ? 1 : 0;
  const url = (flag, n) => '/api/findings?' + qs({category: MONEY_CATS, live: 1, state: 'todo', status: 'all', sort: 'likely', owner: 'out', flag, limit: n, offset: 0});
  const one = (flag, n) => api(url(flag, n)).then(x => (x && x.items) || []);
  return Promise.all([one('out', TW_ROWS[i]), hidden || !(b.flags || {}).n ? Promise.resolve([]) : one('only', TW_FLAGGED[i])]);
}
function twHeadHtml(b, hidden){
  const lk = b.likely || {}, fl = b.flags || {}, what = `${pl(fl.n || 0, 'item')}, ${money(fl.cents || 0)}`;
  const n = hidden ? Math.max(0, (lk.n || 0) - (fl.n || 0)) : (lk.n || 0);
  const ctl = fl.n ? `<button type="button" class="tw-hide" id="tdHideFlagged" aria-pressed="${hidden}" title="${esc(hidden
      ? 'Show the flagged items again, on Today and in the lists it opens.'
      : 'Take the flagged items off Today and out of the lists it opens. They stay in Work now and in every count.')}">${hidden ? `Show flagged (${what} hidden)` : `Hide flagged (${what})`}</button>` : '';
  return `<div class="section-head tw-head"><h2>Most likely to win</h2><span class="hint tw-hint">Money received first, then what each payer pays most often${hidden ? '' : '; flagged items last'}.</span>
    <span class="tw-ctl">${ctl}<button type="button" class="primary" id="tdWinsGo" title="Open this list in the Worklist with its first item; j and k walk it">Start (${Number(n).toLocaleString()})</button></span></div>`;
}
// the last day the money can still be asked for, as the Worklist's Due column reads it (desk.js dueOf): our target, then the
// payer's own limit once our target passed, then a later window still open; null when every window has closed
function twLastDay(r){
  const today = siteDay(), own = r.next_deadline || r.appeal_deadline, legal = r.legal_deadline;
  if(pastUsual(r)) return null;          // (no day is known past a limit nobody confirmed)
  if(r.state_rule === 'open_late' && (r.late_until || r.closes_on)) return r.closes_on || r.late_until;
  if(!own) return null;
  if(own >= today) return own;
  if(legal && legal >= today) return legal;
  return r.closes_on && r.closes_on > own && r.closes_on >= today ? r.closes_on : null;
}
// the deadline mark: only on work not sent yet whose window closes within 7 days
function twDue(r){
  if(r.status && !['open', 'in_progress'].includes(r.status)) return '';
  const d = twLastDay(r), n = d ? daysUntil(d) : null;
  if(n == null || n < 0 || n >= 7) return '';
  return `<span class="tw-due due-now" title="${esc('Its filing window closes on ' + longDate(d))}">${n === 0 ? 'Closes today' : n === 1 ? 'Closes tomorrow' : `Closes in ${n} days`}</span>`;
}
function twRowHtml(b, r){
  const lb = rowLabelOf(b, r), lk = r.likely || {}, on = !!(r.flags || []).length;
  const where = [r.patient || '', payerOf(r), r.procedure_code || '', r.patient_control_number ? 'Claim ' + r.patient_control_number : ''].filter(Boolean).map(esc).join(' · ');
  return `<div class="tw-row${on ? ' is-flagged' : ''}" data-id="${esc(r.finding_id)}" data-flags="${esc(flagKeys(r))}">
    <span class="tw-chance" title="${esc(lk.basis || '')}">${esc(lk.words || '')}</span>
    <a href="#item=${esc(r.finding_id)}" class="tw-open">${on ? `<span class="tw-flags">${flagBoxesHtml(r)}</span>` : ''}<span class="tw-l1">${kindBadge(b, kindFor(b, r))}<span class="tw-what">${esc(lb.short || lb.label)}</span></span><span class="tw-l2">${where}</span></a>
    <span class="tw-amt"><b>${r.shortfall_cents ? money(r.shortfall_cents) : '–'}</b>${twDue(r)}</span>${on ? flagOffHtml(r) : ''}</div>`;
}
// the flagged rows' own heading: how many and what, each kind opening its own list in the Worklist
function twFlaggedHead(b){
  const fl = b.flags || {};
  const kinds = (fl.kinds || []).map(k => `<a href="#" data-flag-kind="${esc(k.key)}" title="${esc(k.words || '')}">${esc(k.label)} ${Number(k.n).toLocaleString()}</a>`).join(' · ');
  return `<div class="tw-flagged-head"><b>Flagged: ${esc(pl(fl.n || 0, 'item'))}, ${money(fl.cents || 0)}.</b> Seldom paid, or the bill goes to the patient. Each stays in Work now; one press takes one off the list.${kinds ? ` <span class="tw-kinds">${kinds}</span>` : ''}</div>`;
}
async function twFill(v, b, wins, hidden){
  const box = v.querySelector('#tdWins');
  let got;
  try { got = await wins; }
  catch(e){ if(box && box.isConnected) box.innerHTML = '<div class="oneline sev-medium">The likeliest wins did not come back. Reload in a minute.</div>'; return; }
  if(!box || !box.isConnected) return;
  const [top, flagged] = got, lk = b.likely || {}, fl = b.flags || {};
  const rest = Math.max(0, (lk.n || 0) - (fl.n || 0) - top.length), restF = Math.max(0, (fl.n || 0) - flagged.length);
  const rows = top.concat(flagged);
  state.twRows = {}; rows.forEach(r => { state.twRows[r.finding_id] = r; });
  box.innerHTML = (top.map(r => twRowHtml(b, r)).join('')
    + (rest ? `<div class="tw-more"><a href="#" data-tw-go="likely">The next ${esc(pl(rest, 'item'))} in Work now, in this order</a></div>` : '')
    + (flagged.length ? twFlaggedHead(b) + flagged.map(r => twRowHtml(b, r)).join('')
      + (restF ? `<div class="tw-more"><a href="#" data-tw-go="flagged">Every flagged item (${Number(fl.n).toLocaleString()})</a></div>` : '') : ''))
    || `<div class="tw-more muted">${hidden ? 'Every item in Work now is flagged, and flagged items are hidden: Show flagged lists them.' : 'Nothing in Work now.'}</div>`;
  // a row opens its item; the panel walks Today's rows in their order (j and k)
  const ids = rows.map(r => r.finding_id);
  box.querySelectorAll('a.tw-open').forEach(a => a.onclick = e => { if(e) e.preventDefault(); const id = a.closest('.tw-row').dataset.id;
    state.worklist = ids.slice(); state.wlTotal = ids.length; state.wlNext = null; state.queueLabel = 'Most likely to win'; openDetail(id); });
  // the one press: off the list at once, then the page drawn again with every figure as it now is
  box.querySelectorAll('button.flag-off').forEach(bt => bt.onclick = e => { if(e && e.stopPropagation) e.stopPropagation();
    const r = (state.twRows || {})[bt.dataset.flagOff]; if(!r) return;
    return flagPress(r, bt, () => { const row = bt.closest('.tw-row'); if(row && row.isConnected) row.remove(); render(); }); });
  box.querySelectorAll('[data-tw-go]').forEach(a => a.onclick = e => { if(e) e.preventDefault();
    goWork(a.dataset.twGo === 'flagged' ? Object.assign({}, fl.go) : Object.assign({}, lk.go, {flag: 'out'})); });
  box.querySelectorAll('[data-flag-kind]').forEach(a => a.onclick = e => { if(e) e.preventDefault();
    const k = (fl.kinds || []).find(x => x.key === a.dataset.flagKind); if(k && k.go) goWork(Object.assign({}, k.go)); });
}
function twBindHead(v, b, hidden){
  const go = v.querySelector('#tdWinsGo');
  if(go) go.onclick = e => { if(e && e.preventDefault) e.preventDefault();
    goWorkFirst(Object.assign({}, (b.likely || {}).go, hidden ? {flag: 'out'} : {}), 'Most likely to win'); };
  const ctl = v.querySelector('#tdHideFlagged');
  if(ctl) ctl.onclick = e => { if(e && e.preventDefault) e.preventDefault(); flaggedRemember(!hidden); render(); };
}
// the owner's open questions (a contract question, a payment vendor's fees: detect.OWNER_WORK_SIGNALS), once, in one quiet
// line (api.brief owner_work, counted as the list its link opens): in none of the figures of the strip or the plan
function tdOwnerHtml(b){
  const o = b && b.owner_work;
  if(!o || !o.n) return '';
  // its parts by service that are not zero, each opening its own list (nothing when the rest alone is the whole line)
  const parts = tdPartLinks(o.parts, o, 'owner-part'), week = o.week || {};
  return `<div class="oneline"><a href="#" data-owner-go="1" title="A payer's rates against its contract or Medicare, a fee schedule loaded late, a payment vendor's fees, a drug billed at a token charge: the owner settles each once with the payer or the vendor, so no biller appeals them.">${esc(o.label || 'Contract questions for the owner')}: ${Number(o.n).toLocaleString()}, ${money(o.cents)}</a>.${week.n ? ` <a href="#" class="due-now" data-owner-week="1" title="A claim of theirs reaches its last day within 7 days. The dollars are those claims' alone.">${Number(week.n).toLocaleString()} with ${money(week.cents)} close${Number(week.n) === 1 ? 's' : ''} within 7 days</a>.` : ''} Not in Work now or the plan: the owner settles each once with the payer or the vendor.${parts ? ` By service: ${parts}.` : ''}</div>`;
}
// the owner's line opens its list, and each of its parts its own
function tdBindOwner(el, b){
  const o = (b && b.owner_work) || {};
  const og = el.querySelector('[data-owner-go]'); if(og) og.onclick = e => { if(e) e.preventDefault(); goWork(Object.assign({}, o.go || {})); };
  const ow = el.querySelector('[data-owner-week]'); if(ow) ow.onclick = e => { if(e) e.preventDefault(); goWork(Object.assign({}, (o.week || {}).go || {})); };
  el.querySelectorAll('[data-owner-part]').forEach(x => { const p = (o.parts || []).find(q => q.family === x.dataset.ownerPart); if(!p || !p.go) return;
    x.onclick = e => { if(e) e.preventDefault(); goWork(Object.assign({}, p.go)); }; });
}
// The service split (the owner's goal of 5 Dec 2026: skin substitutes and radiation apart, money the owner counts as not
// coming back, for the owner's own analysis only; the lists keep working them). A figure's parts come from the server
// (api.family_parts: each with its count, its exact cents and its own filter). Words: api.FAMILY_WORDS
const SERVICE_WORDS = {other: 'Without skin substitutes and radiation', radiation: 'Radiation', skin_substitute: 'Skin substitutes', unlabeled: 'Not labeled yet'};
const SERVICE_PICK = ['other', 'radiation', 'skin_substitute'];     // the Worklist's Service select ("Not labeled yet" while chosen)
const UNLABELED_TIP = 'Saved before the service label: the next analysis labels these items.';
function serviceWords(fam){ return String(fam || '').split(',').filter(Boolean).map(k => SERVICE_WORDS[k] || k).join(', '); }
// whole dollars for parts that add up to the whole as money() shows it: each part's cents rounded down to dollars, then
// the dollars still missing go one each to the parts with the most cents left over (ties in the parts' order). null
// when that cannot be done (parts that do not add up to the whole)
function splitDollars(cents, whole){
  const W = Number(whole) || 0, target = (W < 0 ? -1 : 1) * Math.round(Math.abs(W) / 100);
  const base = cents.map(c => Math.floor((Number(c) || 0) / 100)), rest = cents.map((c, i) => (Number(c) || 0) - 100 * base[i]);
  let left = target - base.reduce((s, x) => s + x, 0);
  if(left < 0 || left > cents.length) return null;
  rest.map((r, i) => i).sort((a, c) => rest[c] - rest[a] || a - c).slice(0, left).forEach(i => { base[i] += 1; });
  return base;
}
// a figure's parts as links (data-<attr> is the family), in whole dollars that add up to the whole shown, the exact cents
// on hover. Nothing when there is one part and it is labeled (it would say the figure again), or when the parts are not
// the whole to the item and the cent
function tdPartLinks(parts, whole, attr){
  const ps = (parts || []).filter(p => p && p.n);
  // a part alone is shown when it names a service the line does not (radiation, skin substitutes, not labeled yet); the
  // rest alone is the line's own figure again
  if(!whole || !ps.length || (ps.length < 2 && ps[0].family === 'other')) return '';
  if(ps.reduce((s, p) => s + (p.n || 0), 0) !== whole.n || ps.reduce((s, p) => s + (p.cents || 0), 0) !== whole.cents) return '';
  const d = splitDollars(ps.map(p => p.cents || 0), whole.cents);
  if(!d) return '';
  const exact = c => (c < 0 ? '-' : '') + '$' + (Math.abs(c) / 100).toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2});
  const shown = x => (x < 0 ? '-' : '') + '$' + Math.abs(x).toLocaleString();
  return ps.map((p, i) => `<a href="#" data-${attr}="${esc(p.family)}" title="${esc(exact(p.cents || 0) + (p.family === 'unlabeled' ? '. ' + UNLABELED_TIP : ''))}">${esc(SERVICE_WORDS[p.family] || p.label || p.family)} ${shown(d[i])} (${Number(p.n).toLocaleString()})</a>`).join(' · ');
}
// Today's line under Work now: its parts by service
function tdSplitHtml(whole){
  const links = whole ? tdPartLinks(whole.parts, whole, 'td-part') : '';
  return links ? `<div class="td-sub td-split">${links}</div>` : '';
}
// the owner's skin substitute policy (28 Nov 2026): what it sets aside, in one quiet line (results.skin_policy_figure, the one
// figure Results and the weekly summary show); never in Work now or the plan
function tdSkinHtml(b){
  const s = b && b.skin_policy;
  if(!s || !s.n) return '';
  // turned off and not analysed since: the items it holds that are still inside a window go back to Work now at the next
  // analysis (after it, only those whose windows closed while it was on are held, none inside a window: the line below)
  if(s.on === false && s.recoverable_n) return `<div class="oneline"><a href="#" data-skin-go="1" title="${esc(s.basis || '')}">Skin substitutes: the owner turned the policy off</a>. The next analysis puts ${esc(pl(s.recoverable_n, 'item'))}, ${money(s.recoverable_cents)}, back in Work now.</div>`;
  return `<div class="oneline"><a href="#" data-skin-go="1" title="${esc(s.basis || '')}">Skin substitutes, not pursued: ${money(s.cents)} (${esc(pl(s.n, 'item'))})</a>, set aside by the owner's decision of Nov 28, 2026${s.recoverable_cents ? `; ${money(s.recoverable_cents)} of it still inside a window` : ''}. Not in Work now or the plan.</div>`;
}
// the owner's rule for a code from every payer (1 Dec 2026: 77600 is never pursued): what it lets go, in one quiet line
// (results.owner_rule_figure, the one figure Results and the weekly summary show); never in Work now, given up or lost
function tdOwnerRuleHtml(b){
  const r = b && b.owner_rule;
  if(!r || !(r.n || r.parts_n)) return '';
  return `<div class="oneline"><a href="#policy" title="The owner's rule, on the Write-off policy page">${esc(r.words || '')}</a> Not in Work now or the plan, never counted as given up or lost.</div>`;
}
// money on the table, in one line (selfcheck.money_table's words, the figure Results' panel and the weekly email show):
// it opens Results' panel "Money on the table"
function tdTableHtml(b){
  const m = b && b.money_table;
  if(!m || !m.text) return '';
  return `<div class="oneline"><a href="#results" data-table-go="1" title="Results shows it by kind, week by week">${esc(m.text)}</a></div>`;
}
function tdBindTable(v){
  const a = v.querySelector('[data-table-go]'); if(!a) return;
  a.onclick = e => { if(e) e.preventDefault(); state.resultsOpen = 'table'; state.tab = 'results'; location.hash = 'results'; render(); };
}
// every dollar on the remittances, in one line (every_dollar_report.home_line): it opens Results' panel of that name
function tdEveryHtml(b){
  const m = b && b.every_dollar;
  if(!m || !m.text) return '';
  return `<div class="oneline"><a href="#results" data-every-go="1" title="Results shows where every charge went, and each service nobody is working">${esc(m.text)}</a></div>`;
}
function tdBindEvery(v){
  const a = v.querySelector('[data-every-go]'); if(!a) return;
  a.onclick = e => { if(e) e.preventDefault(); state.resultsOpen = 'every'; state.tab = 'results'; location.hash = 'results'; render(); };
}
const TD_CHEV = '<svg class="i chev" aria-hidden="true"><use href="/static/icons.svg#i-chev-r"/></svg>';

// The strip: Work now as the whole (its count opens the Worklist's own default list), cut into what is new and the
// follow-ups that came due, and inside it in red what closes within 7 days; beside it the week (sent or paid) and what
// passed its filing window unworked in the last 30 days. `td` undefined: the counts have not answered yet (the whole
// shows a dash; the week's figures come from the brief at once).
function tdStripHtml(td, b){
  const st = (td && td.states) || {}, whole = td && td.ready ? st.todo : null, fu = st.followup_due || {n: 0, cents: 0};
  // the money back and the lost to deadlines are the scoreboard's own for this week (Results' figures and words, the
  // brief's score_week): one definition of each on every page (review d-2)
  const bs = (td && td.basis) || {}, done = b.done || {}, sw = b.score_week || null;
  let left;
  if(whole){
    const newN = Math.max(0, (whole.n||0) - (fu.n||0)), newC = Math.max(0, (whole.cents||0) - (fu.cents||0));
    // the parts are shown in whole dollars that add up to the whole as shown (a reader adds them): the new part is the
    // whole's dollars less the follow-ups' dollars, never off by a rounding
    const newShown = Math.max(0, Math.round((whole.cents||0) / 100) - Math.round((fu.cents||0) / 100)) * 100;
    const part = whole.cents > 0 ? Math.round(newC / whole.cents * 1000) / 10 : (whole.n ? Math.round(newN / whole.n * 1000) / 10 : 100);
    const due = whole.due7;
    left = `<div class="td-whole">
      <a href="#" data-td="todo" title="${esc(TD_STATES[0][3] + '. ' + (bs.shortfall || ''))}"><span class="lbl">Work now</span>
        <span class="fig">${money(whole.cents)}<small>${esc(pl(whole.n, 'item'))}</small></span></a>
      <svg class="td-comp" viewBox="0 0 100 6" preserveAspectRatio="none" role="img" aria-label="New ${esc(money(newC))}, follow-ups due ${esc(money(fu.cents||0))}"><rect class="new" width="${part}" height="6"/><rect class="fu" x="${part}" width="${100 - part}" height="6"/></svg>
      <div class="td-legend"><span><i class="new"></i>New ${money(newShown)} (${Number(newN).toLocaleString()})</span>
        <a href="#" data-td="followup_due" title="${esc(TD_STATES[1][3])}"><i class="fu"></i>Follow-ups due ${money(fu.cents||0)} (${Number(fu.n||0).toLocaleString()})</a></div>
      ${due && due.n ? `<a href="#" class="td-due" data-td="todo_week" title="Inside Work now: not sent yet, and the filing window closes within 7 days (step 1 of the plan)">Of which closes in 7 days: ${money(due.cents)} (${Number(due.n).toLocaleString()})</a>`
        : (due ? '<span class="td-sub">Nothing in it closes within 7 days.</span>' : '')}
      ${tdSplitHtml(whole)}
    </div>`;
  } else left = `<div class="td-whole"><span class="lbl">Work now</span><span class="fig">–</span><span class="td-sub">${td === undefined ? 'Counting…' : ''}</span></div>`;
  const back = sw && sw.after_flag_cents ? ` · ${money(sw.after_flag_cents)} came back after flagging` : '';
  const week = `<div><span class="lbl">Sent or paid this week</span><span class="fig">${money(done.week_cents||0)}<small>${esc(pl(done.week_n||0, 'item'))}</small></span>
      <span class="td-sub">${Number(done.today_n||0).toLocaleString()} changed today${back}</span></div>`;
  const lostFig = `<span class="lbl">Lost to deadlines, this week</span><span class="fig">${sw && sw.lost_cents != null ? money(sw.lost_cents) : '–'}</span>`;
  const lost = `<div>${sw ? `<a href="#" id="seeLost" title="Items whose last window closed this week while they waited for work, as Results' scoreboard counts them">${lostFig}</a>` : lostFig}
      <span class="td-sub">windows closed, unworked</span></div>`;
  return `<div class="td-strip"${whole ? ' id="tdStates"' : ''} aria-label="Today in figures">${left}${week}${lost}</div>`;
}
function tdBindStrip(el, td){
  if(!el) return;
  const sl = el.querySelector('#seeLost'); if(sl) sl.onclick = e => { if(e) e.preventDefault(); state.tab = 'results'; location.hash = 'results'; render(); };
  if(td) tdBindCounts(el, td);
}

// the plan's steps from the brief. Step 1 is ticked "nothing closes this week" only once the blind spot is known to be
// clear (look.blind === false) and the self-check's line (/api/meta banner: safe mode, or what the app cannot see) is not up.
// Each step carries its money and count apart from its words, so they line up in their own column.
function tdSteps(b, look){
  const blind = look.blind === true;
  const held = look.blind !== false || !!((state.meta || {}).banner);
  const w = b.work.total, top = b.batches[0], dec = b.decide, fu = b.follow_ups;
  const byKind7 = (b.work.types||[]).filter(t=>t.due7_n).sort((x,y)=>y.due7_cents-x.due7_cents);
  const steps = [];
  // never "all clear" while blind: what closes is what the files on hand show
  // on a phone the three kinds worth most and how many more, so Start stays on the first screen; the list has them all
  const kinds7 = tdNarrow() && byKind7.length > 3 ? byKind7.slice(0, 3) : byKind7, more7 = byKind7.length - kinds7.length;
  steps.push(w.due7_n ? {n:1, title:'Work what closes this week', line:`Their filing window closes within 7 days.`,
      chips: kinds7.map(t=>`${kindBadge(b,t.key)} ${t.due7_n}`).join(' ') + (more7 ? ` <span class="muted small">and ${more7} more</span>` : ''), count: w.due7_n, cents: w.due7_cents, btn: true, go:{deadline:'week', sort:'deadline'}}
    : {n:1, title: blind ? 'Nothing closes this week in the payments on file' : 'Nothing closes this week', line: w.due30_n ? `${pl(w.due30_n, 'item')} worth ${money(w.due30_cents)} close within 30 days.` : 'No filing window closes in the next 30 days.', done:!held,
       count: w.due30_n || 0, cents: w.due30_n ? w.due30_cents : null, btn: !!w.due30_n, label: 'See the next 30 days', go:{deadline:'month', sort:'deadline'}});
  // money the biller wrote off in EMA while the payer can still be asked for it: the quiet loss
  const wo = b.written_off || {};
  if(wo.n) steps.push({n:steps.length+1, title:'Work what EMA wrote off', line:`Written off in EMA but still inside the filing window${(wo.payers||[])[0] ? ` (most: ${esc(wo.payers[0].payer_group)}, ${money(wo.payers[0].cents)})` : ''}. Reverse the write-off in EMA when the payer pays.`,
      count: wo.n, cents: wo.cents, btn: true, go:{handling:'written_off', state:'todo', sort:'shortfall'}});
  // claims EMA shows sent and unpaid that no remittance answers: nobody is chasing them, and their filing limit runs
  const na = (b.no_answer || {}).chase || {}, rj = (b.no_answer || {}).rejected || {};
  if(na.n) steps.push({n:steps.length+1, title:'Chase claims the payer never answered', line:`Sent and never answered: look ${na.n===1?'it':'them'} up on the payer's portal or call${na.first_deadline ? `; the soonest must be filed by ${esc(longDate(na.first_deadline))}` : ''}.${rj.n ? ` ${Number(rj.n).toLocaleString()} more never reached the payer: rejected, or still in EMA's print batch (under Fix and resubmit).` : ''}`,
      chips: kindBadge(b, 'chase'), count: na.n, cents: na.cents, unit: 'claim', btn: true, go:{kind:'chase', state:'todo', sort:'deadline'}});
  if(fu && fu.n) steps.push({n:steps.length+1, title:'Follow up on what you sent', line:`Sent more than ${fu.days} days ago and still unpaid. Check the portal or call.${fu.note ? ' <b>' + esc(fu.note) + '</b>' : ''}`, count: fu.n, cents: fu.cents, btn: true, go:{status:'appealed', deadline:'followup', sort:'deadline'}});
  if(top) steps.push({n:steps.length+1, title:'Clear the biggest batch', line:`${esc(kindOf(b,top.kind).label)}, ${esc(top.payer_group)}, on ${pl(top.claims, 'claim')}${top.top_code?`, mostly ${esc(top.top_code)}`:''}. The first window ${closesText(top.first_deadline).text === 'closes today' ? 'closes today' : 'closes '+closesText(top.first_deadline).text}.`,
      chips: kindBadge(b, top.kind), count: top.n, cents: top.cents, btn: true, go:{kind: top.kind, payer: top.payer_group, state:'todo', sort:'deadline'}});
  const older_n = Math.max(0, (b.work.undated_n||0) - (dec ? dec.n : 0)), older_c = Math.max(0, (b.work.undated_cents||0) - (dec ? dec.cents : 0));
  if(dec && dec.n){ const g = dec.groups[0]; steps.push({n:steps.length+1, title:'Decide on new items with no filing date', line:`Paid in the last ${dec.days||120} days${dec.since ? ` (since ${esc(longDate(dec.since))})` : ''}: say what each one is (bill another payer or the patient, appeal, or let go).${g?` Biggest: ${esc(labelOf(b,g.signal).label.toLowerCase())}, ${esc(g.payer_group)} (${g.n}, ${money(g.cents)}).`:''}${older_n?` <a href="#" class="see-undated">${pl(older_n, 'older one')} (${money(older_c)})</a> ${older_n===1?'has':'have'} no filing date either.`:''}`,
      count: dec.n, cents: dec.cents, btn: true, go:{deadline:'decide', state:'todo', status:'open,in_progress', sort:'shortfall'}}); }
  else if(older_n) steps.push({n:steps.length+1, title:'Items with no filing date', line:'A person has to say what they are.', count: older_n, cents: older_c, btn: true, go:{deadline:'older', state:'todo', status:'open,in_progress', sort:'shortfall'}});
  return steps;
}
function tdPlanHead(steps){ const d = steps.filter(s => s.done).length; return `Plan <span class="muted">· ${d} of ${steps.length} done</span>`; }
// One row per step on fixed columns (number, words, money, button), so money and buttons line up. The first step not done
// is the next one: tinted, its button "Start (N)", the page's one filled button unless the likeliest wins lead the plan
// (`quiet`: their Start is it); the others say "Start". A done step is one line with a check and a quiet Review link.
function tdPlanHtml(steps, quiet){
  const next = steps.find(s => !s.done && s.btn);
  return steps.map(s => {
    const cell = s.cents != null && s.count ? `<div class="money"><b>${money(s.cents)}</b><span>${esc(pl(s.count, s.unit || 'item'))}</span></div>` : '<div class="money"></div>';
    if(s.done) return `<div class="step is-done"><div class="num"><svg class="i" aria-hidden="true"><use href="/static/icons.svg#i-check"/></svg></div><div class="body"><div class="title">${esc(s.title)}</div><div class="line">${s.line}</div></div>${cell}${s.btn ? `<a href="#" class="review" data-step="${s.n}">Review</a>` : ''}</div>`;
    const isNext = s === next, label = s.label || 'Start';
    const btn = s.btn ? `<button class="${isNext && !quiet ? 'primary' : ''}" data-step="${s.n}">${esc(isNext && s.count ? `${label} (${Number(s.count).toLocaleString()})` : label)}</button>` : '';
    return `<div class="step${isNext ? ' is-next' : ''}"><div class="num">${s.n}</div><div class="body"><div class="title">${esc(s.title)}</div><div class="line">${s.line}</div>${s.chips?`<div class="chips">${s.chips}</div>`:''}</div>${cell}${btn}</div>`;
  }).join('');
}
// each step opens its list with the flagged items after every other one (or without them while they are hidden: tdFlagGo)
function tdBindPlan(v, b, look, redraw){
  const el = v.querySelector('#tdPlan'); if(!el) return;
  const steps = tdSteps(b, look);
  if(redraw){ el.innerHTML = tdPlanHtml(steps, !!v.querySelector('#tdWinsGo')); const h = v.querySelector('#tdPlanHead'); if(h) h.innerHTML = tdPlanHead(steps); }
  el.querySelectorAll('[data-step]').forEach(bt=>bt.onclick=e=>{ if(e && e.preventDefault) e.preventDefault(); const s = steps.find(x=>String(x.n)===bt.dataset.step); if(!s) return;
    if(bt.tagName === 'BUTTON') goWorkFirst(tdFlagGo(s.go, b), 'Step ' + s.n); else goWork(tdFlagGo(s.go, b)); });
  el.querySelectorAll('.see-undated').forEach(a=>a.onclick = e => { e.preventDefault(); goWork(tdFlagGo({deadline:'older', state:'todo', status:'open,in_progress', sort:'shortfall'}, b)); });
}
// A feed that is late, when the blind spot does not already say it in dollars: the one banner Today shows of its own (the
// other self-checks are on the Data tab, with a dot on Data in the sidebar). Held back until the blind spot is known.
function tdHealthHtml(b, blind){
  if(blind !== false) return '';
  const late = (b.health||[]).filter(h=>!h.ok && TD_BLIND_KEYS.has(h.key));
  if(!late.length) return '';
  const anchor = late[0].key === 'feed' ? 'dtMissing' : 'dtReports';
  return `<div class="banner stale"><b>Before you start:</b> ${esc(late[0].title)}.${tdNarrow() ? '' : ' ' + esc(late[0].detail||'')} <a href="#data" class="go-data" data-anchor="${anchor}">How to fix</a>${late.length>1?` · <a href="#data" class="go-data" data-anchor="dtReports">${late.length-1} more late ${late.length-1===1?'feed':'feeds'}</a>`:''}</div>`;
}

// Results' top: the money scoreboard and the items by state, each figure opening the list it was counted with (they were
// Today's tiles; Today keeps the one figure that adds up). Each part is drawn when its answer comes.
async function tdBoard(el){
  if(!el) return;
  el.innerHTML = '<div id="tdScoreSlot"></div><div id="tdBoardStates"></div>';
  const sbP = api('/api/results/scoreboard').catch(()=>null), tdP = api('/api/ema/today').catch(()=>null);
  await Promise.all([
    sbP.then(sb => { const s = el.querySelector('#tdScoreSlot'); if(s){ s.innerHTML = tdScoreHtml(sb); tdBindScore(s, sb); } }),
    tdP.then(td => { const c = el.querySelector('#tdBoardStates'); if(!c) return;
      if(td){ c.innerHTML = tdStatesHtml(td); tdBindCounts(c, td); }
      else c.innerHTML = '<div class="oneline sev-medium">The counts by state did not come back. Reload in a minute.</div>'; }),
  ]);
}
// Data's top: what EMA's exports and reports say (overdue exports, payments with no remittance, reports that wait)
async function tdEmaInto(el){
  if(!el) return;
  const [td, ex] = await Promise.all([api('/api/ema/today').catch(()=>null), api('/api/ema/exports').catch(()=>null)]);
  el.innerHTML = (td || ex) ? tdEmaLine(td, ex) : '';
  tdBindLinks(el);
}

// ---------------------------------------------------------------- Today: the blind spot, the scoreboard, the counts by state
// The health checks the blind-spot banner already says, in dollars, while a feed is behind
const TD_BLIND_KEYS = new Set(['feed', 'ema_ar_stale', 'ema_production_stale']);
// [figure, label, one-line hint under the number, the longer words on hover]
const TD_SCORE = [['recovered_cents', 'Recovered through RemitWatch', 'after work in RemitWatch', 'Money paid after someone worked the item in RemitWatch; money that came back with no work there is not counted'],
  ['lost_cents', 'Lost to deadlines', 'windows closed, unworked', 'Items whose last window closed while they waited for work'],
  ['at_risk_cents', 'At risk in 14 days', 'windows closing soon', 'Items to work now whose window closes within 14 days'],
  ['given_up_cents', 'Given up without a decision', 'written off, nobody decided', 'Written off with no person deciding and no owner policy covering it']];
const TD_STATES = [['todo', 'Work now', 'to work, follow-ups due included', 'Items that need a person; the follow-ups that came due included'],
  ['followup_due', 'Follow-ups due', 'the payer had its time', "Part of Work now: work was done and the payer's usual time to answer has passed"],
  ['waiting', 'Waiting', 'on the payer', 'Sent or worked; the payer still has time to answer']];
const TD_QUIET = [['done', 'done'], ['accepted', 'accepted'], ['expired', 'expired'], ['cant_check', "can't be checked"]];
// where a link into the Data tab lands (data.js scrolls to it once its panels are drawn)
const TD_DATA = {post: 'dtPostList'};
// a phone (640 px or less): the board's figures in two compact lines, and step 1 names three kinds at most
function tdNarrow(){ return typeof window !== 'undefined' && window.innerWidth > 0 && window.innerWidth <= 640; }

// What the site cannot check while a feed (the remittances, EMA's A/R or Production report) is behind, in dollars. Any page
// may show it: tdBlindBanner(el) asks the site, or takes the answer it already has, and gives back what it showed.
function tdBlindHtml(bl){
  if(!bl || !bl.blind) return '';
  const lines = (bl.lines && bl.lines.length) ? bl.lines : [bl.basis || 'A feed is behind: what arrived since is not checked.'];
  // each part its own dollars and what they rest on; one figure only when there is one part
  const parts = (bl.parts || []).filter(p => p.cents);
  const head = parts.length > 1 ? `: ${parts.map(p => `<span title="${esc(p.basis || '')}">${money(p.cents)} ${esc(p.words || '')}</span>`).join(' and ')}`
    : (bl.cents ? `: <span title="${esc((parts[0] || {}).basis || bl.basis || '')}">${money(bl.cents)}</span> the site cannot check` : '');
  const anchor = (bl.feeds || []).some(f => f.stale && f.feed === '835') ? 'dtMissing' : 'dtReports';
  const go = `<a href="#data" class="go-data" data-anchor="${anchor}">What to do</a>`;
  // on a phone the headline keeps its dollars and the link; why folds away, so the plan stays on the first screen
  if(tdNarrow()) return `<div class="banner stale" role="status"><b>Blind spot${head}.</b> ${go}<details class="why"><summary>Why</summary>${lines.map(esc).join(' ')}</details></div>`;
  return `<div class="banner stale" role="status"><b>Blind spot${head}.</b> ${lines.map(esc).join(' ')} ${go}</div>`;
}
async function tdBlindBanner(el, given){
  if(!el) return undefined;
  let bl = given;
  if(bl === undefined){ try { bl = await api('/api/ema/blind'); } catch(e){ return undefined; } }
  el.innerHTML = tdBlindHtml(bl);
  tdBindLinks(el);
  return bl;
}
// into the Data tab, landing on what the link names; on the Data tab itself, a scroll to it (no redraw)
function tdGoData(anchor){
  if(state.tab === 'data' && anchor && typeof document !== 'undefined'){ const el = document.querySelector('#' + anchor); if(el && el.scrollIntoView){ el.scrollIntoView({block:'start'}); return; } }
  state.dataAnchor = anchor || null; state.tab = 'data'; location.hash = 'data'; render();
}
function tdBindLinks(el){
  if(!el) return;
  el.querySelectorAll('.go-data').forEach(a=>a.onclick=e=>{ if(e) e.preventDefault(); tdGoData(a.dataset.anchor || null); });
  el.querySelectorAll('.go-policy').forEach(a=>a.onclick=e=>{ if(e) e.preventDefault(); state.tab='policy'; location.hash='policy'; render(); });
}
const TD_EST = ' (an estimate)';
function tdTile(key, label, hint, x, cls, more, basis){
  const n = x && x.n != null ? x.n : null;
  const upper = x && x.upper_n ? ` Not in this total: up to ${money(x.upper_cents)} EMA wrote off on ${pl(x.upper_n, 'item')} no rate prices (the charge less what was paid).` : '';
  const title = [more || hint, basis || '', upper.trim()].filter(Boolean).join(' ');
  return `<div class="tile ${cls||''}" role="button" tabindex="0" data-td="${esc(key)}" title="${esc(title)}"><span class="t-l">${esc(label)}</span>
    <span class="t-v">${n == null ? '–' : Number(n).toLocaleString()}${n ? `<small>${short$(x.cents)} est.</small>` : ''}</span><span class="t-s">${esc(hint)}</span></div>`;
}
function tdScoreHtml(sb){
  // unit R's scoreboard: a figure the route does not give yet shows a dash, never a zero
  const s = sb || {}, basis = s.basis || {};
  if(tdNarrow()) return `<div class="oneline td-compact" id="tdScore" aria-label="The money scoreboard">${TD_SCORE.map(([k, label, hint, more]) => {
    const c = s[k], key = k.replace(/_cents$/, '');
    return `<a href="#" data-score="${esc(key)}" title="${esc(basis[key] || more)}">${esc(label)} <b>${c == null ? '–' : money(c)}</b></a>`; }).join(' · ')}</div>`;
  return `<div class="tiles" id="tdScore" aria-label="The money scoreboard">${TD_SCORE.map(([k, label, hint, more]) => {
    const c = s[k], key = k.replace(/_cents$/, '');
    return `<div class="tile ${k==='lost_cents'&&c?'t-red':''}${k==='at_risk_cents'&&c?' t-amber':''}" role="button" tabindex="0" data-score="${esc(key)}" title="${esc(basis[key] || more)}">
      <span class="t-l">${esc(label)}</span><span class="t-v">${c == null ? '–' : money(c)}</span><span class="t-s">${esc(hint)}</span></div>`; }).join('')}</div>`;
}
function tdStatesHtml(td){
  if(!td.ready) return '';
  const st = td.states || {}, aw = td.auto_written_off, un = td.unworked, bs = td.basis || {};
  const aT = ["EMA's posting rule wrote the denial off the day it posted, nobody worked it since, and its safe date to appeal has not passed", bs.auto_written_off || ''].join(' ');
  const uT = `No work in EMA or here in the 21 days to ${longDate(un ? un.data_through : '')}. ${bs.unworked || ''}`;
  if(tdNarrow()){
    const one = (key, label, x) => x ? `<a href="#" data-td="${key}" title="${esc(key === 'unworked' ? uT : key === 'auto_written_off' ? aT : (bs.shortfall || ''))}">${esc(label)} <b>${Number(x.n||0).toLocaleString()}</b>${x.n ? ' ' + short$(x.cents) + ' est.' : ''}</a>` : '';
    const cells = TD_STATES.map(([k, label]) => one(k, label, st[k])).concat([one('auto_written_off', 'Auto write-offs still appealable', aw), one('unworked', 'Nobody has worked these', un)]).filter(Boolean);
    return `<div class="oneline td-compact" id="tdStates" aria-label="Items by state">${cells.join(' · ')}</div>`;
  }
  return `<div class="tiles" id="tdStates" aria-label="Items by state">
      ${TD_STATES.map(([k, label, hint, more]) => tdTile(k, label, hint, st[k], k==='followup_due' && (st[k]||{}).n ? 't-amber' : '', more, bs.shortfall)).join('')}
      ${aw ? tdTile('auto_written_off', 'Auto write-offs still appealable', "written off by EMA's rule, unworked", aw, aw.n ? 't-red' : '', aT) : ''}
      ${un ? tdTile('unworked', 'Nobody has worked these', 'of Work now, nothing done in 21 days', un, '', uT) : ''}
    </div>`;
}
// what is not on today's list, the money that is not claim work, and the patterns that wait for the owner: one line
function tdMoreHtml(td){
  if(!td.ready) return '';
  const st = td.states || {}, bs = td.basis || {};
  const quiet = TD_QUIET.filter(([k]) => (st[k]||{}).n).map(([k, word]) => `<a href="#" data-td="${k}">${Number(st[k].n).toLocaleString()} ${esc(word)}</a>`);
  // money paid too much is no work of the billers': its three lines are on the Data tab alone (data.js dtCreditsHtml)
  const other = td.other || {}, post = other.post || {}, dc = td.decide || {};
  const also = [post.n ? `<a href="#" data-td="post" title="${esc(bs.post || '')}">${esc(pl(post.n, 'payment'))} to post in EMA</a>` : ''].filter(Boolean);
  // codes a payer almost never pays: out of Work now until the owner decides (PLAN decision 14), never out of sight
  const decide = dc.patterns ? `<a href="#policy" class="go-policy" title="${esc(bs.payer_policy || '')}">${esc(pl(dc.patterns, 'write-off pattern'))} worth ${money(dc.cents)} (est.) ${dc.patterns===1?'waits':'wait'} for the owner's decision</a>` : '';
  if(!quiet.length && !also.length && !decide) return '';
  return `<div class="oneline">${quiet.length ? 'Not on today\'s list: ' + quiet.join(', ') + '.' : ''}${also.length ? ' Also: ' + also.join(', ') + '.' : ''}${decide ? ' ' + decide + '.' : ''}</div>`;
}
function tdEmaLine(td, ex){
  const parts = [];
  ((ex && ex.exports) || []).forEach(e => { if(e.waiting) parts.push(`${esc(e.title)}: uploaded, waiting to be read`);
    else if(e.overdue){
      // the age is of what RemitWatch read: a file that arrived and is held or not read yet has none (needs_A2 F.5)
      const age = e.age_days != null ? esc(pl(e.age_days, 'day')) + ' old' : e.held ? 'the newest file is held' : (e.unread || e.stuck || e.arrived) ? 'none read yet' : 'never arrived';
      parts.push(`<span class="sev-high">${esc(e.title)}: ${age}</span>`); }
    else if(e.stuck) parts.push(`${esc(e.title)}: an upload has not been read yet`); });
  const rm = td && td.remits_missing;
  // the run's own judgment of last month (ema_checks data health), said in words: the month by name, the dollars
  const missing = rm && rm.ok === false ? `<a href="#data" class="go-data" data-anchor="dtMissing">${rm.month && rm.cents != null
    ? `EMA posted ${money(rm.cents)} of insurance payments in ${rwMonth(rm.month)} with no remittance` : esc(rm.title || 'Payments with no remittance')}</a>` : '';
  // a report that waits says why and what to do (the catalog's own words); a held one needs a person's decision, unless
  // someone chose Apply since the newest run (then it waits for the next run)
  const names = {ar_report: 'The A/R report', production: 'A Production report'};
  const waits = ((td && td.reports_waiting) || []).map(w => `${esc(names[w.report] || 'A report')} waits: ${esc(w.reason || 'the next run reads it')}`)
    .filter((t, i, a) => a.indexOf(t) === i);
  const held = td && td.reports_held ? `<a href="#data" class="go-data" data-anchor="dtReports">${esc(pl(td.reports_held, 'EMA report'))} ${td.reports_held === 1 ? 'waits' : 'wait'} for a decision</a>` : '';
  const pending = td && td.reports_pending ? `<a href="#data" class="go-data" data-anchor="dtReports">${esc(pl(td.reports_pending, 'EMA report'))} ${td.reports_pending === 1 ? 'waits' : 'wait'} for the next run</a>` : '';
  const extra = [held, pending].concat(waits).filter(Boolean);
  if(!parts.length && !missing && !extra.length) return ex && (ex.exports||[]).length ? `<div class="oneline">EMA's exports are up to date (A/R within 8 days, Production within 14, the weekly exports within 8).</div>` : '';
  return `<div class="oneline">${parts.length ? `EMA's exports: ${parts.join(' · ')}. <a href="/upload">Upload</a>` : ''}${parts.length && missing ? ' · ' : ''}${missing}`
    + `${extra.length ? `${parts.length || missing ? ' · ' : ''}${extra.join(' · ')}` : ''}</div>`;
}
// each count opens the list it was counted with: a state opens the Worklist in the Worklist's own order (the same list
// whichever door), the payments to post open their list on the Data tab
function tdBindCounts(el, td){
  const st = (td && td.states) || {}, other = (td && td.other) || {};
  const goOf = k => k === 'todo_week' ? ((st.todo || {}).due7 || {}).go : (st[k] || (td||{})[k] || other[k] || {}).go;
  el.querySelectorAll('[data-td]').forEach(x => { const key = x.dataset.td, go = goOf(key); if(!go) return;
    const open = e => { if(e) e.preventDefault();
      if(TD_DATA[key]){ tdGoData(TD_DATA[key]); return; }
      goWork(Object.assign({}, go)); };
    x.onclick = open; x.onkeydown = e => { if(e.key === 'Enter' || e.key === ' ') open(e); }; });
  // Work now's parts by service (the line under it): each opens its own list
  const parts = (st.todo || {}).parts || [];
  el.querySelectorAll('[data-td-part]').forEach(x => { const p = parts.find(q => q.family === x.dataset.tdPart); if(!p || !p.go) return;
    x.onclick = e => { if(e) e.preventDefault(); goWork(Object.assign({}, p.go)); }; });
  tdBindLinks(el);
}
function tdBindScore(el, sb){
  el.querySelectorAll('[data-score]').forEach(x => { const key = x.dataset.score, o = ((sb||{}).open||{})[key];
    const open = e => { if(e) e.preventDefault();
      if(o && typeof o === 'object'){ goWork(o); return; }
      state.resultsOpen = key; const h = (typeof o === 'string' && o.startsWith('#')) ? o.slice(1) : 'results';
      state.tab = h.split('/')[0]; location.hash = h; render(); };
    x.onclick = open; x.onkeydown = e => { if(e.key === 'Enter' || e.key === ' ') open(e); }; });
}
function batchRows(b, rows){
  if(!rows.length) return '<div class="muted">No open work inside a filing window.</div>';
  return rows.map((x,i)=>{ const k = kindOf(b, x.kind), c = closesText(x.first_deadline), done = x.started_n + x.sent_n;
    return `<div class="batch"><div class="b-main">${kindBadge(b, x.kind)} <b>${esc(x.payer_group)}</b>
        <div class="small muted">You need: ${esc(k.needs||'')}${x.top_code?` · mostly ${esc(x.top_code)}`:''}</div></div>
      <div class="b-num"><b>${money(x.cents)}</b><div class="small muted">${pl(x.n, 'item')} · ${pl(x.claims, 'claim')}</div></div>
      <div class="b-due"><span class="${c.cls}">${esc(c.text === 'closes today' ? 'first one closes today' : 'first one closes ' + c.text)}</span><div class="small muted">${x.due14_n} ${x.due14_n===1?'closes':'close'} within 14 days</div></div>
      <div class="b-prog small muted">${done ? [x.started_n ? `${x.started_n} started` : '', x.sent_n ? `${x.sent_n} sent` : ''].filter(Boolean).join(' · ') : 'not started'}</div>
      <button data-batch="${i}">Open the batch</button></div>`; }).join('');
}
function bindBatches(v, b){ v.querySelectorAll('[data-batch]').forEach(bt=>bt.onclick=()=>{ const x = b.batches[Number(bt.dataset.batch)]; if(x) goWork(tdFlagGo({kind:x.kind, payer:x.payer_group, state:'todo', sort:'deadline'}, b)); }); }
// Insurers against Medicare (brief's contracts): the Insurers page's own figures and months where there is a map of the plans, else
// the last full year's as they were worked out before there was one. Bigger wins, Contracts and Today say them in the same words
const vsMedicareOf = c => ({when: c.when || c.year || '', all: c.months ? 'All services' : 'All office services', who: c.months ? 'Insurer' : 'Payer',
  below: c.months && c.months.n < 12 ? 'Below Medicare in these months' : 'A year below Medicare', year: !c.months || c.months.n >= 12,
  name: p => c.months ? plansOf(p.payer_group, p.payer_kind) : p.payer_group,      // (a payer's own name said its kind before there was a map)
  behind: c.message ? `<p class="small">${esc(c.message)}</p>` : '',
  none: c.months ? 'No insurer can be compared yet. A price is compared once at least 5 payments back it, and an insurer once half of its money is in prices that can be told.'
    : "No payer to compare yet. This fills in once a full year of remittances for office services is on file, with Medicare's own payments for the same codes to compare with (the rates RemitWatch reads from the 835s)."});
const plansLink = c => c.months ? '<a href="#insurers" class="small">Each plan and what it pays</a>' : '';
function winsTeaser(b){
  const c = (b.contracts.payers||[]).filter(p=>p.gap_cents>0), f = b.fees || {}, cw = vsMedicareOf(b.contracts);
  const parts = [];
  const more = new Set(c.map(p=>p.payer_group)).size - 1;       // (an insurer can have two rows: its commercial plans, its Medicare Advantage ones)
  if(c.length) parts.push(`<li><b>Contracts:</b> ${esc(cw.name(c[0]))} paid about ${Math.round(c[0].pct_of_medicare*100)}% of Medicare ${b.contracts.months ? 'from' : 'in'} ${esc(cw.when)}, ${money(c[0].gap_cents)} ${cw.year ? 'a year ' : ''}below Medicare${more?`, and ${pl(more, cw.who.toLowerCase()).replace(' ', ' more ')}`:''}.</li>`);
  if(f.payment_fee_cents) parts.push(`<li><b>Payment fees:</b> ${money(f.payment_fee_cents)} taken out of payments by payment vendors${f.payment_fee_since?' since '+rwMonth(f.payment_fee_since):''}.</li>`);
  if(f.charge_cap_cents) parts.push(`<li><b>Your fees:</b> ${f.charge_caps.length} ${f.charge_caps.length===1?'code is':'codes are'} billed below what a payer allows, ${money(f.charge_cap_cents)} left unpaid so far${f.charge_caps[0]&&f.charge_caps[0].top_rate_cents?` (${esc(f.charge_caps[0].code)}: your fee ${money2(f.charge_caps[0].charge_cents)}, a payer allows ${money2(f.charge_caps[0].top_rate_cents)})`:''}.</li>`);
  parts.push(`<li><b>January 1, 2027:</b> when a modifier-25 visit and a 0-day procedure fall on the same day, Medicare pays the most expensive service in full and every other service that day at 80%; G2211 becomes modifier B1.</li>`);
  return `<ul class="wins-list">${parts.join('')}</ul>`;
}

// ---------------------------------------------------------------- Worklist
const WL_DEADLINES = [['valid','Window still open'],['week','Closes within 7 days'],['month','Closes within 30 days'],['decide','To decide (no filing date, paid in the last 120 days)'],['older','No filing date, paid before that'],
  ['followup','Sent over 30 days ago, not paid'],['missed','Window closed in the last 30 days'],['none','No filing date'],['expired','Window closed'],['longer','Expired, a longer window may be open'],['','Any date']];
// the Worklist's Service select (the service split): any service, the three families, and "Not labeled yet" while chosen
function wlServices(cur){
  const opts = [['', 'Any service']].concat(SERVICE_PICK.map(k => [k, SERVICE_WORDS[k]]));
  return cur && !opts.some(o => o[0] === cur) ? opts.concat([[cur, serviceWords(cur)]]) : opts;
}
const WL_STATUSES = [['open,in_progress','To do and started'],['open','To do'],['in_progress','Started'],['appealed','Sent'],['in_progress,appealed','Started and sent'],['resolved','Paid'],['lost','Lost'],['dismissed','Let go'],['all','Everything']];
// the Worklist's scope (api.WORKLIST_CATEGORIES): the four claim pages, and the owner's work of any category ('owner'),
// listed after them under "For the owner"
const MONEY_CATS = 'denial,bundling,downcoding,underpayment,owner';
// the "What to do" box at the top of an item, and stepping through the list
function whatToDoHtml(f, letter){
  const b = state.brief; if(!b || !b.labels) return '';
  const lb = rowLabelOf(b, f), kk = kindFor(b, f), k = kindOf(b, kk), est = /not confirmed/.test(f.deadline_basis||'');
  const ev = (f.evidence && typeof f.evidence === 'object') ? f.evidence : {}, today = siteDay();
  // an item, and each claim of one that stands for many, is dated by its last day (states.last_day, release check F1): our
  // target until it passes, then the payer's own last day where that is later ('deadlines' rows [due, claims, cents, last
  // day]), so past the date shown the box names the day still open, as the item's own words do (9e4ea8e)
  const lastOf = (due, own) => due && due < today && own && own > due ? own : due;
  const wins = (ev.deadlines||[]).filter(x=>Array.isArray(x) && x[0]).map(x=>[lastOf(x[0], x[3]), x[1], x[2]]).filter(x=>x[0] >= today);
  const open = [...new Set(wins.map(x=>x[0]))].sort();      // two rows can close on one day (one due date, two last days)
  // past the item's own last day, the last day a later window stays open (closes_on: a corrected claim after the window to
  // appeal closed, a Medicare reopening), as its row is dated (desk.js rowDay): never "closed" over a claim that can still go
  const own = lastOf(f.appeal_deadline, f.legal_deadline), late = !open.length && own && own < today && f.closes_on > own;
  const due = open[0] || (late ? f.closes_on : own), c = closesText(due);
  const asReason = (f.signal === 'CLAIM_DENIED_UNPAID' && kk !== 'check') ? k.how : lb.next;
  const next = f.longer ? asReason : (f.next_step || asReason);      // (what to check of a longer window is said before it)
  const openCents = wins.reduce((s,x)=>s+(x[2]||0), 0);
  const stake = (ev.deadlines||[]).length ? `${money2(openCents)} at stake on the claims still inside their windows (of ${money2(f.shortfall_cents)} in all).`
    : (f.shortfall_cents ? money2(f.shortfall_cents)+' at stake.' : 'The amount is not known: this payer has no usual rate for the code to compare with.');
  const ids = state.worklist||[], i = ids.indexOf(f.finding_id);
  const more = i>=0 && (i < ids.length-1 || (!!state.wlNext && (state.wlTotal||0) > ids.length)), decide = kk === 'check' || !due;
  const waiting = {appealed: f.faxed_at ? `Faxed on ${longDate(practiceDate(f.faxed_at))}. It waits on the payer: once the payer's time to answer has passed, the follow-ups are faxed by themselves every week until it is paid or decided (Faxes page).`
      : `Sent${f.appealed_at?' on '+longDate(practiceDate(f.appealed_at)):''}. It waits on the payer: if it is still unpaid 30 days after sending, follow up by portal or phone.`,
    resolved:'Paid. Nothing more to do.', lost:'Lost: the payer upheld its decision.', dismissed:'Let go.'}[f.status];
  // a closed window: nothing to send, so no send button and no letter; unless a longer window of the payer's may still cover
  // the item (f.longer, states.longer_mark), which a person checks first
  // an item that is Expired while a day of its own is still ahead (filed too late: desk.js lostWhy) says why, and no day
  const lost = !waiting && typeof lostWhy === 'function' ? lostWhy(f) : '', lw = f.longer, shut = !waiting && !lw && (!!lost || !!due && due < today);
  const now = !open.length && typeof pastUsual === 'function' && pastUsual(f);       // (open only past a limit nobody confirmed: no day is known)
  // an item already sent, paid or let go: its filing date is history, not an alarm
  const head = now && !waiting ? `<span class="due-soon">${esc(NOW_VERB[f.late_kind] || 'Act now')}, ${PAST_USUAL}</span>` : waiting ? `<span class="muted">${esc(STATUS_WORDS[f.status]||f.status)}${f.status==='appealed' && f.appealed_at ? ' '+longDate(practiceDate(f.appealed_at)) : ''}${due ? ` · filing date ${longDate(due)}` : ''}</span>`
    : lost ? `<span class="muted">Window closed: ${esc(lost)}</span>` : lw ? `<span class="muted">Window closed ${longDate(due)}</span>` : `<span class="${c.cls}">${due ? `File by ${longDate(due)} (${esc(c.text)})${est?', estimated rule':''}${open.length>1?`; its last claim by ${longDate(open[open.length-1])}`:''}${late && due >= today ? `; its own deadline passed on ${longDate(own)}` : ''}` : 'No filing date'}</span>`;
  return `<div class="todo-box"><div class="todo-top">${kindBadge(b, kk)}${head}
      ${i>=0 ? `<span class="muted small">Item ${i+1} of ${Number(Math.max(state.wlTotal||0, ids.length)).toLocaleString()}</span>` : ''}</div>
    <div class="todo-what">${stake}</div>
    ${f.carc_text ? `<div class="small muted">Payer's reason: ${esc(f.carc)} ${esc(f.carc_text)}${f.rarc_text?' · '+esc(f.rarc)+' '+esc(f.rarc_text):''}</div>` : ''}
    ${shut ? `<div class="todo-next">${lost ? 'This claim can no longer be won' : `The filing window closed on ${longDate(due)}`}. Nothing to send: keep it for the record, or mark it Lost or Let go.</div>` : waiting ? `<div class="todo-next"><b>Status:</b> ${esc(waiting)}</div>` : `${lw ? `<div class="todo-next">${esc(lw.words)} ${esc(lw.how)}</div>` : ''}<div class="todo-next"><b>What to do${lw ? ' if it covers this item' : ''}:</b> ${esc(next)}</div>
    <div class="small muted">You need: ${esc(f.signal === 'REJECTED_PRE_PAYER' ? ((f.evidence||{}).not_sent ? "EMA's print batch (print and mail the claim, or send it electronically)" : "EMA and the rejection's reason (on the clearinghouse's rejection report)") : (k.needs||''))}</div>`}
    <div class="todo-err sev-high small" id="todoErr" role="alert"></div>
    <div class="actions todo-actions">${more && !waiting && !shut ? `<button class="primary" id="sentNext" data-to="appealed">Mark sent and open the next</button>` : ''}
      ${more && !waiting && !shut && decide ? `<button id="letGoNext" title="Billed to the patient or another payer, or the payer was right">Let go and open the next</button>` : ''}
      ${shut ? '' : (letter||'')}${i>0 ? '<button class="ghost" id="prevItem">‹ Previous</button>' : ''}${more ? '<button class="ghost" id="nextItem">Next ›</button>' : ''}</div></div>`;
}
function bindWhatToDo(f, d, seq){
  // the item's place is read at the moment of the click: the list behind may have been redrawn while the drawer was open
  // (a bulk change, another tile, another tab), and an item no longer on the list on screen ends the walk
  const pos = () => (state.worklist||[]).indexOf(f.finding_id);
  const next = async () => {
    const i = pos(); if(i < 0) return null;
    if(i < state.worklist.length - 1) return state.worklist[i+1];
    if(state.wlNext){ try { await state.wlNext(); } catch(e){ return null; } }
    return (state.worklist||[])[i+1] || null;
  };
  // the panel still shows this item (not one the person opened since, nor closed): then, and only then, it moves on
  const here = () => typeof panelShows !== 'function' || panelShows(seq, f.finding_id);
  const go = async () => { const id = await next(); if(!here()) return; if(id) openDetail(id, {walk: true}); else closeDetail(); };
  const walk = [...d.querySelectorAll('#sentNext, #letGoNext, #prevItem, #nextItem')];
  const decideAndGo = (bt, status) => async () => {
    if(bt.disabled || (typeof walkGuarded === 'function' && walkGuarded())) return;      // a second click, or a double click's second half
    const why = await letGoNote(f.signal, status, bt);   // let go only with a reason, asked beside the button (desk.js)
    if(why === null) return;
    walk.forEach(x => x.disabled = true);             // one decision per click: nothing else in the walk until the answer is back
    const body = why === undefined ? {status} : {status, notes: why};
    body.seen_status = f.status;                      // the status this panel shows: a change made elsewhere since is not undone
    try { await post('/api/findings/'+f.finding_id+'/status', body); }
    catch(e){
      if(e.code === 'changed' || e.code === 'in_flight') state.dirty = true;
      if(!here()){ if(typeof notice === 'function') notice('Not saved: ' + (e.message || 'no answer from the site')); return; }
      walk.forEach(x => x.disabled = false); const er = d.querySelector('#todoErr');
      if(er) er.textContent = 'Not saved: ' + (e.message || 'no answer from the site') + (e.code ? '' : ' Try again.'); return; }
    state.brief = null; state.dirty = true;
    if(here()) go(); else if(typeof notice === 'function') notice(`Saved: ${f.title || 'the item'} is now ${STATUS_WORDS[status] || status}.`); };
  const sn = d.querySelector('#sentNext'); if(sn) sn.onclick = decideAndGo(sn, sn.dataset.to || 'appealed');
  const lg = d.querySelector('#letGoNext'); if(lg) lg.onclick = decideAndGo(lg, 'dismissed');
  const pv = d.querySelector('#prevItem'); if(pv) pv.onclick = () => { if(pv.disabled) return; pv.disabled = true; const i = pos(); if(i > 0) openDetail(state.worklist[i-1]); else closeDetail(); };
  const nx = d.querySelector('#nextItem'); if(nx) nx.onclick = () => { if(nx.disabled || (typeof walkGuarded === 'function' && walkGuarded())) return; nx.disabled = true; go(); };
}

// ---------------------------------------------------------------- Bigger wins
async function winsTab(v){
  const b = await brief();
  const c = b.contracts || {payers:[]}, cw = vsMedicareOf(c), f = b.fees || {}, causes = (b.causes||[]).slice(0, 10);
  const trend = x => !x.n_prev ? '' : (x.cents90 > x.cents_prev * 1.15 ? '<span class="sev-high">rising</span>' : (x.cents90 < x.cents_prev * 0.85 ? '<span class="ok">falling</span>' : '<span class="muted">steady</span>'));
  const why = text => `<details class="why-fold"><summary>Why</summary><div class="note">${text}</div></details>`;
  v.innerHTML = `<div class="page-head"><h1 class="page-title">Bigger wins</h1><span class="muted small">Money you fix once and collect on every future claim. None of it is appealed claim by claim, so it never shows up on Today.</span></div>
    <div class="grid two">
      <div class="panel" id="wins-rates"><h2>Raise the rates</h2><div class="small"><b>Next step:</b> get the signed fee schedule for the payers at the top and bring this to the contract talk.</div>
        ${why(c.months ? `What each insurer's commercial and Medicare Advantage plans allowed from ${esc(cw.when)}, as a share of Medicare's published fee for the same services (100% is Medicare's fee; "office visits" is the 99202 to 99215 codes alone). These are the Insurers page's own figures, added up by insurer. Skin substitutes, drugs and radiation are left out, and so is an insurer when less than half of its money is in services whose price we can tell. Below Medicare is a contract question, not an error the site can appeal.`
          : `What each commercial and Medicare Advantage payer allowed for office services in ${esc(c.year||'the last full year')}, as a share of what Medicare paid you for the same codes and volume (100% is Medicare's rate; "office visits" is the 99202 to 99215 codes alone). Below Medicare is a contract question, not an error the site can appeal.`)}
        ${cw.behind}<table><thead><tr><th>${cw.who}</th><th class="num">${cw.all}</th><th class="num">Office visits</th><th class="num">${cw.below}</th></tr></thead>
        <tbody>${(c.payers||[]).slice(0,8).map(p=>`<tr><td>${esc(p.payer_group)}<div class="small muted">${esc(p.payer_kind==='medicare_advantage'?'Medicare Advantage':'commercial')} · ${Number(p.lines).toLocaleString()} lines</div></td><td class="num ${p.pct_of_medicare<0.9?'sev-high':(p.pct_of_medicare<1?'sev-medium':'ok')}">${Math.round(p.pct_of_medicare*100)}%</td><td class="num">${p.visit_pct_of_medicare!=null?Math.round(p.visit_pct_of_medicare*100)+'%':'–'}</td><td class="num"><b>${p.gap_cents>0?money(p.gap_cents):'–'}</b></td></tr>`).join('')}${(c.payers||[]).length ? '' : `<tr><td colspan="4" class="empty wins-empty">${cw.none}</td></tr>`}</tbody></table>
        <a href="#contracts" class="small" id="ratesLink">Rates by code and payer</a> ${plansLink(c)}</div>
      <div class="panel" id="wins-2027"><h2>What changes on January 1, 2027</h2>
        <ul class="wins-list"><li><b>Same-day visits:</b> a modifier-25 visit with a 0-day procedure: the most expensive service is paid in full, every other service that day at 80%.</li>
          <li><b>G2211 ends:</b> it becomes modifier B1 on the visit itself. Change the charge setup in EMA before January.</li>
          <li><b>Rates fall</b> about 4 to 6% on common dermatology codes (99213 in Kentucky goes from $89.52 to $85.54).</li>
          <li><b>Indiana Medicaid</b> moves to 100% of the January 2026 Medicare rates, and its managed-care plans must match.</li></ul>
        ${why(`From Medicare's 2027 physician fee schedule (final rule, November 2026). Same-day visits: biopsy, shave, injection and Mohs are 0-day procedures. When one is done with a modifier-25 visit, every other service that day is paid at 80%, a destruction or excision on the same claim included; a visit with only a destruction (17000, 17110) or an excision, which have 10- or 90-day globals, does not bring the rule in. G2211: without the change, those add-on payments will be denied. Rates: the conversion factor drops 2.3% and Kentucky's and Indiana's work adjustment loses its floor. The site already expects the 80% on those lines from January, for Medicare and for Medicare Advantage plans that follow it, so they are not shown as underpaid. How it combines with the multiple-procedure cut on a second procedure awaits CMS's instructions, so those lines are not flagged meanwhile.`)}</div>
    </div>
    <div class="panel" id="wins-templates"><h2>Suggested templates for next time</h2><div class="muted small">Loading…</div></div>
    <div class="panel" id="wins-leaks"><h2>Stop the leaks</h2><div class="small"><b>Next step:</b> give each cause to the person named; it is a habit or a front-desk step to change.</div>
      ${why('Denial causes in the last 90 days of payments against the 90 days before. Appealing them one by one never ends; fixing the cause stops the next ones.')}
      <table><thead><tr><th>Cause</th><th>Who fixes it</th><th class="num">Last 90 days</th><th class="num">Items</th><th>Trend</th><th></th></tr></thead>
      <tbody>${causes.map(x=>`<tr><td>${esc(x.label)}</td><td class="small">${esc(OWNER_OF[x.work]||'Billing')}</td><td class="num"><b>${money(x.cents90)}</b></td><td class="num">${Number(x.n90).toLocaleString()}</td><td class="small">${trend(x)}</td><td><button class="ghost" data-cause="${esc(x.signal)}">See them</button></td></tr>`).join('')}</tbody></table></div>
    <div class="grid two">
      <div class="panel" id="wins-fees"><h2>Your fees</h2><div class="small"><b>Next step:</b> set each fee above the amount a payer allows; every later claim is then paid at the payer's rate.</div>
        ${why('Codes billed below what a payer allows: payers pay the lesser of your charge and their rate, so they paid exactly your charge. Nothing to appeal.')}
        ${(f.charge_caps||[]).length ? `<table><thead><tr><th>Code</th><th class="num">Your fee</th><th class="num">A payer allows</th><th class="num">Left unpaid</th><th>Payers</th></tr></thead><tbody>${f.charge_caps.slice(0,10).map(x=>`<tr><td><b>${esc(x.code)}</b><div class="small muted">${esc(x.first_year===x.year?x.year:x.first_year+' to '+x.year)}</div></td><td class="num">${money2(x.charge_cents)}</td><td class="num">${money2(x.top_rate_cents)}</td><td class="num">${money(x.cents)}<div class="small muted">${Number(x.lines).toLocaleString()} lines</div></td><td class="small">${x.payers.map(esc).join(', ')}</td></tr>`).join('')}</tbody></table><div class="small muted">Fee and allowed amount are from ${esc((f.charge_caps[0]||{}).year||'the newest year')} or the code's newest year.</div>` : '<div class="muted small">No code is capped by your charge.</div>'}</div>
      <div class="panel" id="wins-payfees"><h2>Payment fees</h2><div class="small"><b>Next step:</b> ask each payer or its vendor for standard direct deposit (ACH) with no fee.</div>
        ${why(`Fees payment vendors (Zelis and others) took out of payments${f.payment_fee_since?' since '+rwMonth(f.payment_fee_since):''}: ${money(f.payment_fee_cents||0)} in all.`)}
        ${(f.payment_fees||[]).length ? `<table><thead><tr><th>Payer</th><th class="num">Months with a fee</th><th class="num">Fees</th></tr></thead><tbody>${f.payment_fees.slice(0,8).map(x=>`<tr><td>${esc(x.payer_group)}<div class="small muted">${rwMonth(x.first_month)} to ${rwMonth(x.last_month)}</div></td><td class="num">${x.months}</td><td class="num">${money(x.cents)}</td></tr>`).join('')}</tbody></table>${f.payment_fees.length>8?`<div class="small muted">and ${f.payment_fees.length-8} smaller payers; <a href="#fees" id="feesLink">all of them on Fees & takebacks</a></div>`:''}` : '<div class="muted small">No payment fees found.</div>'}</div>
    </div>`;
  v.querySelectorAll('[data-cause]').forEach(bt=>bt.onclick=()=>goWork({signal: bt.dataset.cause, paid:'90', status:'all', deadline:'', sort:'shortfall'}));
  const rl = v.querySelector('#ratesLink'); if(rl) rl.onclick = e => { e.preventDefault(); goDetails('contracts'); };
  const fl = v.querySelector('#feesLink'); if(fl) fl.onclick = e => { e.preventDefault(); state.filt.feesDesk = {list:'fees'}; state.tab = 'fees'; location.hash = 'fees'; render(); };
  if(state.winsAnchor){ const el = v.querySelector('#'+state.winsAnchor); state.winsAnchor = null; if(el) el.scrollIntoView({block:'start'}); }
  if(typeof lessonsPanel === 'function') lessonsPanel(v.querySelector('#wins-templates'));
}

// ---------------------------------------------------------------- More: the analysis pages
const MORE_PAGES = [
  ['overview','Overview','Every finding by category, month and payer, including money past its filing window.'],
  ['explorer','Who & what','Count any finding by payer, clinician, code, plan or month.'],
  ['payers','Findings by payer and clinician','How many findings each has, and their dollars: open, expired and for the owner.'],
  ['alerts','Alerts','Payers behaving differently from their own past, new and acknowledged.'],
  ['progress','Progress','What came back on listed items, worked or not, and what is being worked.', 'mid-only'],
  ['data','Data','Whether the numbers can be trusted, and who fixes what.', 'mid-only'],
  ['policy','Write-off policy','Denials written off in EMA, by payer, code and reason: pursue or accept each pattern.'],
  ['providers','Providers','What each clinician is doing, behind the owner\'s password where one is set.', 'mid-only'],
];
async function moreTab(v){
  v.innerHTML = `<div class="page-head"><h1 class="page-title">Analysis</h1><span class="muted small">Pages for questions and for the owner. The daily work is on Today and in Work.</span></div>
    <div class="more-grid">${MORE_PAGES.map(([k,t,d,cls])=>`<a class="more-card ${cls||''}" href="#${k}" data-go="${k}"><b>${esc(t)}</b><span class="small muted">${esc(d)}</span></a>`).join('')}</div>`;
  v.querySelectorAll('[data-go]').forEach(a=>a.onclick=e=>{ e.preventDefault(); state.tab=a.dataset.go; location.hash=a.dataset.go; render(); });
}

// ---------------------------------------------------------------- Data: the checklist above the existing page
// remittances and claim files to ask for (remitwatch.missing_remits): a line a payer, a button that copies them as one request, and what shows it, folded
// (never "again" alone: a remittance TriZetto sends the account again can reach ModMed twice, and its payments be posted twice)
function checkAsksText(h){
  return `Please send copies of these ${h.asks_for} to us only, not to ModMed again. If you can't keep them from ModMed, please don't send anything and tell us what else you can do.\n`
    + h.asks.map(a => `- ${a.who}: ${a.what}`).join('\n');
}
function checkAsksHtml(h){
  return `<div class="small asks-head">Ask for these first: <button class="small" data-copy-asks="${esc(h.key)}">Copy the request</button></div>
    <ul class="small asks">${h.asks.map(a => `<li><b>${esc(a.who)}</b>: ${esc(a.what)}</li>`).join('')}</ul>
    ${(h.shown || []).length ? `<details class="dfold small"><summary>What shows it</summary>${h.shown.map(t => `<div class="small asks-why">${esc(t)}</div>`).join('')}</details>` : ''}`;
}
async function dataChecks(el){
  let b; try { b = await brief(); } catch(e){ el.innerHTML = ''; return; }
  const items = b.health || [];
  el.innerHTML = `<div class="panel"><h2>Can the numbers be trusted?</h2><div class="note">Each check says what is wrong, what it hides, and who fixes it.</div>
    ${items.length ? items.map(h=>`<div class="check ${h.ok?'ok':'bad'}"><span class="mark">${h.ok?'✓':'!'}</span><div><b>${esc(h.title)}</b>${(h.asks||[]).length?checkAsksHtml(h):h.detail?`<div class="small">${esc(h.detail)}</div>`:''}${!h.ok&&h.who?`<div class="small muted">${esc(h.who)}</div>`:''}</div></div>`).join('') : '<div class="muted small">No checks yet.</div>'}</div>`;
  el.querySelectorAll('[data-copy-asks]').forEach(x => { x.onclick = () => dtCopy(checkAsksText(items.find(h => h.key === x.dataset.copyAsks)), x); });
}
