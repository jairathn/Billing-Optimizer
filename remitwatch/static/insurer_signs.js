/* The signs that a clinician is not set up with a plan (remitwatch/insurer_signs.py lists every field of both answers).
   A page of the Insurers map: it adds itself to the tables of insurers.js. Its views are "signs" and "signs/lines", as their
   addresses are; a button on the list opens the first, and a plan's own page says in one line when it still happens there. */

const SG_NAME = 'Clinicians not set up';
// what each state means, in the order of the page (insurer_signs.state_of gives it, and STATES its name). `part`: a card under it counts some
// of the services as put right, and the others not
const SG_MEANS = {
  now: (d, part) => part ? `It happened in ${monthName(d.lately)} or later, and nothing since says that all of it was put right. Worth a call.`
    : `It happened in ${monthName(d.lately)} or later, and nothing since says it was put right. Worth a call.`,
  some: (d, part) => part ? 'The plan has paid the clinician in full since, but it refused these services 3 times or more and has not paid all of them since.'
    : 'The plan has paid the clinician in full since, but it refused these services 3 times or more and has not paid them since.',
  untold: (d, part) => part ? `The last time was before ${monthName(d.lately)}, and nothing since tells whether all of it was put right. Ask when you have the plan on the phone.`
    : `The last time was before ${monthName(d.lately)}, and nothing since tells whether it was put right. Ask when you have the plan on the phone.`,
  settled: () => 'Something since says it was put right: a service paid in full, what was refused paid later, or patients who pay their usual part again. Where services are still unpaid, ask the plan to correct the first day it has for the clinician and to work those claims again.',
};
const SG_ITEM = {work_now: 'Work now', waiting: 'Waiting for an answer', done: 'Done', accepted: 'Accepted', expired: 'Expired', cant_check: "Can't be checked"};
const SG_CODES = 6;                              // the codes a row names; the others are counted
const sgServices = n => plural(n, 'service', 'services');
const sgMonths = s => s.first_month && s.last_month ? imSpan({from: s.first_month, to: s.last_month}) : '';
const sgSaid = s => s.says.map(r => `${esc(r.words)} <span class="muted">(${esc(r.code)}, ${sgServices(r.lines)})</span>`);
const sgSee = (s, words) => imBtn('signlines', words, {sign: s.sign_id}, 'small');

// what the unpaid services would be allowed, and at which price that is read
function sgWorth(s){
  if(!s.unpaid) return '';
  if(!s.worth_lines) return 'no price here for them';
  const listed = s.worth_lines - s.worth_own, none = s.unpaid - s.worth_lines;
  return `about ${money(s.worth_cents)} at ${listed ? 'the price list it shares' : "the plan's own price"}${
    listed && s.worth_own ? ` (${n0(listed)}) and the plan's own price (${n0(s.worth_own)})` : ''}${none ? `, with no price for ${n0(none)}` : ''}`;
}
// what the worklist has of the services now, so that nobody works a claim twice
function sgList(s){
  const i = s.items, parts = [i.waiting_n ? `${n0(i.waiting_n)} waiting` : '', i.closed_n ? `${n0(i.closed_n)} closed` : '', i.unlisted_n ? `${sgServices(i.unlisted_n)} on no list` : ''].filter(Boolean);
  return [i.open_n ? plural(i.open_n, 'item', 'items') : 'none', `${i.open_n ? `${money(i.open_cents)} to work now` : 'to work now'}${parts.length ? '; ' + parts.join(', ') : ''}`];
}
function sgFigures(s){
  if(s.share){
    const x = s.share, part = imPct(x.allowed_cents ? x.patient_cents / x.allowed_cents : null);
    return `<p class="sg-share">In ${sgMonths(s)} patients paid <b>${part}</b> of the allowed amount on ${n0(s.lines)} of the ${sgServices(x.services)} of this clinician that the plan paid a part of: ${money(x.patient_cents)} of ${money(x.allowed_cents)}. With your other clinicians they paid 40% or more on ${x.others_high ? n0(x.others_high) : 'none'} of ${n0(x.others)}.</p>`;
  }
  const [open, more] = sgList(s), before = [s.before_n ? `${n0(s.before_n)} before` : '', s.between_n ? `${n0(s.between_n)} between` : ''].filter(Boolean).join(', ');
  return `<div class="im-figs">${imFig('Refused', n0(s.lines), `${s.lines === 1 ? 'service' : 'services'}, ${money(s.charge_cents)} charged, ${sgMonths(s)}`)}${
    imFig('Put right later', n0(s.answered), s.answered ? 'paid, or left to the patient' : 'none of them so far')}${
    s.elsewhere ? imFig('Paid by another insurer', n0(s.elsewhere), 'after the refusal, or left to the patient') : ''}${
    imFig('Still unpaid', money(s.unpaid_cents), s.unpaid ? `${sgServices(s.unpaid)}; ${sgWorth(s)}` : 'nothing')}${
    imFig('Paid in full since', n0(s.since_n), `${s.since_n === 1 ? 'service' : 'services'}${before ? `; ${before}` : '; none before'}`)}${
    imFig('On the worklist', open, more)}</div>`;
}
const sgCodes = s => !s.codes.length ? '' : `<p class="im-text">${s.sign_state === 'some' ? 'Still refused' : 'Services'}: ${s.codes.slice(0, SG_CODES).map(c =>
  `${esc(c.code)} ${esc(c.family)} (${n0(c.lines)})`).join(', ')}${s.codes.length > SG_CODES ? `, and ${plural(s.codes.length - SG_CODES, 'other code', 'other codes')}` : ''}${
  s.claims && s.sign_kind === 'refused' ? `; and ${plural(s.claims, 'claim', 'claims')} refused whole, with no service named` : ''}.</p>`;
const sgWho = s => `${esc(s.name)}${s.clinician ? ` <span class="muted">(${esc(IM_CLINICIANS[s.clinician])})</span>` : ''}`;
// one that is worth a call: what the plan said, what to ask, and the figures
const sgCard = s => `<section class="panel act sg-sign"><h3>${sgWho(s)} at ${imPlanLink({plan_id: s.plan_id, name: s.plan})}</h3>${
  s.share ? sgFigures(s) : `<ul class="sg-said">${sgSaid(s).map(x => `<li>${x}</li>`).join('')}</ul>${
    s.answered ? `<p class="im-text">The plan has put ${n0(s.answered)} of these ${sgServices(s.lines)} right since, not the others.</p>` : ''}`}
  <div class="sg-ask"><b>On the call</b>${s.ask.map(x => `<p>${esc(x)}</p>`).join('')}</div>
  ${s.share ? '' : sgFigures(s)}${sgCodes(s)}${sgSee(s, s.share ? `See the ${n0(s.lines)} services` : `See ${s.lines === 1 ? 'the service' : `the ${n0(s.lines)} services`}`)}</section>`;
// one that looks settled: a row; its first button opens its services
const sgRow = s => `<tr class="im-go"><td>${imBtn('signlines', esc(s.name), {sign: s.sign_id})}<span class="sub">${imPlanLink({plan_id: s.plan_id, name: s.plan})}</span></td><td>${
  s.share ? `Patients paid 40% or more on ${n0(s.lines)} of ${sgServices(s.share.services)}` : sgSaid(s).map(x => `<div>${x}</div>`).join('')}</td>${
  s.share ? `${imNum(imNone)}${imNum(imNone)}${imNum(imNone)}` : `${imNum(n0(s.lines))}${imNum(n0(s.answered))}${imNum(`${money(s.unpaid_cents)}<span class="sub">${sgServices(s.unpaid)}</span>${s.elsewhere ? `<span class="sub">${n0(s.elsewhere)} paid by another insurer</span>` : ''}`)}`}${
  imNum(n0(s.since_n))}<td>${sgMonths(s)}</td></tr>`;

function sgHtml(im){
  const d = im.now.data, all = Object.keys(SG_MEANS).map(k => [k, d.signs.filter(s => s.sign_state === k)]).filter(([, rows]) => rows.length);
  const section = ([k, rows]) => { const unpaid = rows.reduce((n, s) => n + s.unpaid_cents, 0);
    return `<div class="sec-head"><h2>${esc(rows[0].state_words)} (${n0(rows.length)}${unpaid ? `, ${money(unpaid)} still unpaid` : ''})</h2></div><p class="im-text">${SG_MEANS[k](d, rows.some(s => s.answered))}</p>${
      k === 'settled' ? imTable(['Clinician and plan', 'What it was', '#Refused', '#Put right later', '#Still unpaid', '#Paid in full since', 'When'], rows.map(sgRow), 'pvt sg-settled') : rows.map(sgCard).join('')}`; };
  const left = d.left.reduce((n, r) => n + r.lines, 0);
  return imHead(im.now.plan ? `${SG_NAME} at ${im.now.name}` : SG_NAME, 'A plan that has a clinician wrong on its list refuses their claims until someone calls. These are the refusals that speak of a clinician or of the plan\'s network, and what the plan paid since.', d)
    + (all.length ? all.map(section).join('') : d.failed ? '' : `<p class="im-line">No sign of it${im.now.plan ? ' at this plan' : ''}: nothing here says that a plan has one of your clinicians wrong.</p>`)
    + (left ? `<div class="sec-head"><h2>Left out, and why (${sgServices(left)})</h2></div>${imTable(['Why', '#Services', '#Charged'], d.left.map(r => `<tr><td>${esc(r.words)}</td>${imNum(n0(r.lines))}${imNum(money(r.charge_cents))}</tr>`), 'pvt sg-left')}` : '')
    + '<p class="im-text sg-end">Only the plan can say whether a clinician is on its list, and since when. The remittances say what it refused, why, and what it paid. Nothing on this page changes your worklist.</p>';
}
// where one refused service stands: put right since, paid by another insurer since, on the worklist, or on no list
const sgStands = r => [r.answered ? 'Put right later' : r.elsewhere ? 'Paid by another insurer since' : '',
  r.finding_id ? imBtn('item', SG_ITEM[r.item_state] || esc(r.item_state), {id: r.finding_id}) : ''].filter(Boolean).join('. ') || 'On no list';
function sgLinesHtml(im){
  const d = im.now.data, s = d.sign, page = (words, n, ok) => imBtn('page', words, {page: n}, 'small', ok ? '' : ' disabled');
  const day = r => `<td>${r.service_date ? dayName(r.service_date) : imNone}</td>`, claim = r => `<td>${imBtn('claim', 'Open the claim', {bill: r.bill})}</td>`, hear = '<span class="sr-only">Claim</span>';
  const table = s.share ? imTable(['Service day', 'Code', '#Charged', '#Allowed', '#Patient', hear], d.rows.map(r => `<tr class="im-go">${day(r)}<td>${esc(r.code)}</td>${
    [r.charge_cents, r.allowed_cents, r.patient_cents].map(x => imNum(money2(x))).join('')}${claim(r)}</tr>`), 'pvt im-lines')
    : imTable(['Service day', 'Refused on', 'Code', 'What the plan said', '#Charged', "#At the plan's price", hear, 'Where it stands'], d.rows.map(r => `<tr class="im-go">${day(r)}<td>${r.payment_date ? dayName(r.payment_date) : imNone}</td><td>${
      r.code ? esc(r.code) : 'the whole claim'}</td><td>${esc(r.words)} <span class="muted">(${esc(r.said)})</span></td>${imNum(money2(r.charge_cents))}${
      imNum(r.worth_cents == null ? imNone : money2(r.worth_cents) + (r.worth_from === 'list' ? '<span class="sub">from its price list</span>' : ''))}${claim(r)}<td>${sgStands(r)}</td></tr>`), 'pvt sg-lines');
  return imHead(`${s.name} at ${s.plan}`, `${s.share ? `${sgServices(s.lines)} where patients pay 40% or more of the allowed amount.` : `${sgServices(s.lines)} refused, each once with its newest refusal.`}${
    d.archived ? ` ${plural(d.archived, 'of them is', 'of them are')} in the archive: counted here, not listed.` : ''}`, d)
    + (d.rows.length ? table : `<p class="im-text">${d.archived ? 'All of them are in the archive.' : 'Nothing is on file for this.'}</p>`)
    + (d.pages > 1 ? `<div class="pager">${page('Previous', d.page - 1, d.page > 1)} Page ${n0(d.page)} of ${n0(d.pages)} ${page('Next', d.page + 1, d.page < d.pages)}</div>` : '');
}

IM_VIEWS.signs = {html: im => sgHtml(im), ask: x => ({plan: x.plan}), name: () => SG_NAME};
IM_VIEWS['signs/lines'] = {html: im => sgLinesHtml(im), ask: x => ({sign: x.sign, page: x.page > 1 ? x.page : ''}), name: v => v.data ? v.data.sign.name : 'The services'};
IM_ACTS.signs = x => imGo({view: 'signs', plan: x.plan, name: x.name});
IM_ACTS.signlines = x => imGo({view: 'signs/lines', sign: x.sign});
IM_MORE.push({act: 'signs', words: SG_NAME});

// On a plan's page: one line where it still happens. The plan's own answer does not hold it, so it is asked for once for each answer
// of the plan, and drawn when it comes, unless the reader has gone on or the page was locked by then
async function sgAsk(now, held){
  const im = state.im;
  try { held.data = await api('/api/insurers/signs?' + qs({plan: held.of.plan.plan_id})); }
  catch(e){ held.data = {signs: [], failed: true, message: 'Whether this plan has a clinician wrong on its list could not be read just now. Open the page again in a moment.'}; }
  if(imDown) await imDown;
  if(state.im === im && im.now === now && now.sg === held && sgOnPlan(held.of, now)) imDraw();
}
function sgOnPlan(d, now){
  if(!now.sg || now.sg.of !== d) sgAsk(now, now.sg = {of: d, data: now.sg && now.sg.data});       // (what it said last stays until then)
  const got = now.sg.data, rows = got && got.ready !== false ? got.signs.filter(s => ['now', 'some'].includes(s.sign_state)) : [];
  if(!rows.length) return got && got.failed ? `<p class="im-line">${esc(got.message)}</p>` : '';
  const what = s => s.share ? `patients pay 40% or more on ${n0(s.lines)} of the services with ${esc(s.name)}` : `${sgServices(s.unpaid || s.lines)} of ${s.who === 'unattributed' ? 'a clinician it does not name' : esc(s.name)} refused${
    s.unpaid ? ` and unpaid, ${money(s.unpaid_cents)}` : ', none of them still unpaid'}`;
  return `<p class="im-line sg-line"><b>It may have a clinician wrong on its list:</b> ${rows.slice(0, 3).map(what).join('; ')}${rows.length > 3 ? `; and ${n0(rows.length - 3)} more` : ''}. ${
    imBtn('signs', 'See what to ask', {plan: d.plan.plan_id, name: d.plan.name})}</p>`;
}
IM_ON_PLAN.push(sgOnPlan);
