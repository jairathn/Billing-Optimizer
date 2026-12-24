/* Prices that moved inside the last months, and plans that began to pay (insurer_moves.py).
   A page of the Insurers map: it adds itself to the tables of insurers.js (IM_VIEWS, IM_MORE, IM_ACTS, IM_ON_PLAN...).
   Its figures come from /api/insurers/moves. They show that a price moved, never why: the words here say no more than that. */
const MV_LINES = 20;                             // payments that make a plan's own price (insurer_map.PRICE_LINES): on fewer a change is a question
const MV_GROUPS = 8, MV_ROWS = 5;                // of the price lists, and of one list's codes, those shown before all are asked for
const MV_WHY = "A payment shows what was paid, not why. A change here can be a new list of prices, a contract that ended, or a mistake. Ask the insurer before you treat it as your new price. A year is what the services of these months come to at the price since, less what they come to at the one before.";
// more than `first` and two, and the first are shown until all are asked for (imCut has the same rule for a list's plans)
const mvCut = (key, all, now, first) => all.length > first + 2 && !(now.wide || []).includes(key) ? all.slice(0, first) : all;
const mvMore = (key, all, now, first, words) => all.length <= first + 2 ? '' : `<div class="mv-more">${imBtn('plans', mvCut(key, all, now, first).length < all.length ? `Show all ${n0(all.length)} ${words}` : `Show the first ${first} ${words}`, {of: key}, 'small')}</div>`;
// what a reader has to know of a change before believing it
function mvDoubt(r){
  const on = [];
  if(r.asked) on.push('the worklist asks for the difference');
  else if(r.lines_now < MV_LINES) on.push('few: a change, or a mistake?');
  if(r.few_patients) on.push('under 11 patients');
  return on.map(x => `<span class="sub">${x}</span>`).join('');
}
function mvGroup(g, d, now, key){
  const t = imTerm(d), rows = mvCut(key + 'rows', g.rows, now, MV_ROWS);
  const row = r => `<tr><td>${imBtn('code', esc(r.code), {code: r.code, part: r.part, place: r.place, clinician: r.clinician}, 'link im-code', ' title="This code at every insurer"')}</td><td>${esc(r.family)}${
    r.plan ? `<span class="sub">${imPlanLink(r.plan)} only</span>` : r.plans_n < g.plans.length ? `<span class="sub">at ${n0(r.plans_n)} of the ${n0(g.plans.length)} plans</span>` : ''}</td><td>${imWhere(r)}</td><td>${imKind(r)}</td>${
    imNum(money2(r.before_cents))}${imNum(`<b>${money2(r.now_cents)}</b>`)}${imNum(imMoved(r.change))}${imNum(imMoved(r.medicare_change))}<td class="im-nw">${monthName(r.month)}</td>${imNum(n0(r.lines_now) + mvDoubt(r))}${imNum(imSigned(r.year_cents))}</tr>`;
  return `<section class="mv-group"><div class="mv-head"><h3>${g.plans.length === 1 ? imPlanLink(g.plans[0]) : esc(g.name)}</h3><span class="mv-sum">${imSigned(g.year_cents)} ${t.per}</span></div>${
    g.plans.length > 1 ? `<p class="im-text">One price list for ${n0(g.plans.length)} plans:</p>${imNames(g.plans, now)}` : ''}${
    imTable(['Code', 'Service', 'Where', 'Clinician', '#Before', '#After', '#Change', "#Medicare's fee", 'Since', '#Payments since', `#${t.col}`], rows.map(row))}${mvMore(key + 'rows', g.rows, now, MV_ROWS, 'codes')}</section>`;
}
function mvPart(key, title, words, groups, d, now){
  if(!groups.length) return '';
  return `<section class="mv-part"><h2>${title}</h2>${words ? `<p class="im-text">${words}</p>` : ''}${
    mvCut(key, groups, now, MV_GROUPS).map((g, i) => mvGroup(g, d, now, key + i)).join('')}${mvMore(key, groups, now, MV_GROUPS, 'of them')}</section>`;
}
function mvNew(d){
  if(!d.long_enough) return `<section class="mv-part"><h2>New plans</h2><p class="im-text">A plan can be told to be new once 12 full months of payments are on file.</p></section>`;
  const row = p => `<tr><td>${imPlanLink(p)}</td><td>${monthName(p.first_month)}</td>${imNum(n0(p.patients))}${imNum(d.months && p.first_month > d.months.to ? '<span class="muted">All of them came after these months</span>' : money(p.allowed_cents))}<td>${
    p.was ? `${n0(p.was_patients)} of them were paid for by ${imPlanLink(p.was)} before.` : p.insurer_new ? `Nothing from ${esc(p.insurer)} is on file before that month.` : imNone}</td></tr>`;
  return `<section class="mv-part"><h2>New plans</h2>${d.new_plans.length ? `<p class="im-text">These plans paid you for the first time in the last months. It may be a plan you know under a new name. A plan with fewer than 11 patients is not named here.</p>${
    imTable(['Plan', 'First payment', '#Patients', `#Allowed, ${imTerm(d).n}`, 'Its patients before'], d.new_plans.map(row))}`
    : '<p class="im-text">No plan with 11 patients or more paid you for the first time in the last months.</p>'}</section>`;
}
function mvHtml(im){
  const now = im.now, d = now.data, moved = [...d.down, ...d.up, ...d.medicare, ...d.apart];
  const head = imHead('Price changes', `What an insurer allowed for a service before, and what it has allowed since. ${d.since ? `Changes from ${monthName(d.since)} on. ` : ''}${imPayments(d)}`, d);
  if(d.failed) return head + `<div class="notice">The newest analysis could not work out the price changes (${esc(d.failed)}). The next one tries again.</div>`;
  return head + (moved.length ? `<p class="im-text">${MV_WHY}</p>` : '<p class="im-line">No price that can be told moved in these months.</p>')
    + mvPart('down', 'Paid less than before', '', d.down, d, now) + mvPart('up', 'Paid more than before', 'Check that your own charge is still above each new amount, so that it does not hold the payment down.', d.up, d, now)
    + mvPart('medicare', "Moved as Medicare's fee did", "These prices moved by about the same percent as Medicare's own fee from one year to the next, as a price does that is set as a share of that fee.", d.medicare, d, now)
    + mvPart('apart', 'Drugs, skin substitutes and radiation', 'Drugs and skin substitutes are priced by the product, and radiation is counted apart. None of this is in the figures above.', d.apart, d, now)
    + mvNew(d) + `<div class="im-folds">${imHelp(now)}</div>`;
}
IM_VIEWS.moves = {html: mvHtml, ask: () => ({}), name: () => 'Price changes'};
IM_ACTS.moves = () => imGo({view: 'moves'});
IM_MORE.push({act: 'moves', words: 'Price changes and new plans'});
