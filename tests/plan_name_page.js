// The practice's own name for a plan, given by two people at once on its page of Insurers, in Chromium on the app itself over the invented
// store of tests/test_insurer_names.py, which starts it. Usage: node plan_name_page.js <port> <plan> <user> <password> [folder for pictures].
// Prints {checks, wrong: {name: detail}}.
const { chromium } = require('playwright'), path = require('path');
const [port, plan, username, password, shots] = process.argv.slice(2), out = {};
const same = (name, got, want) => { out[name] = JSON.stringify(got) === JSON.stringify(want) ? '' : 'wrong: ' + JSON.stringify({ got, want }).slice(0, 1500); };

(async () => {
  const browser = await chromium.launch(), thrown = [];
  // a person with the plan's page open: its title, the form as it stands ('' where it is closed), what is said by it
  async function person(){
    const ctx = await browser.newContext({ httpCredentials: { username, password } }), p = await ctx.newPage();
    await ctx.addInitScript(() => { try { localStorage.setItem('rw:guide:v1', '1'); localStorage.setItem('rw:person', 'Quorvalda Tisbenwick'); } catch (e) {} });
    p.on('pageerror', e => thrown.push(e.message));
    await p.goto(`http://127.0.0.1:${port}/#today`); await p.waitForFunction(() => typeof imOpen === 'function' && state.meta);
    const s = { p,
      open: async () => { await p.evaluate(plan => imOpen({ view: 'plan', plan, sort: { k: 'gain', dir: -1 } }), plan); await p.waitForSelector('.im-codes'); },
      named: () => p.evaluate(() => document.querySelector('#view h1').textContent.split(' (')[0]),
      form: async () => { await p.click('[data-im="rename"]'); await p.waitForSelector('[data-im="ownname"]'); },
      save: async (name, how) => { await p.fill('[data-im="ownname"]', name); await p.evaluate(() => { document.querySelector('.im-page').id = 'old'; });
        await (how ? p.press('[data-im="ownname"]', how) : p.click('.im-name-it .primary')); await p.waitForFunction(() => !document.querySelector('#old, #view.busy')); },
      box: () => p.evaluate(() => { const b = document.querySelector('[data-im="ownname"]'), no = document.querySelector('.im-name-it .im-bad'); return b ? [b.value, no ? no.textContent : '', document.activeElement === b] : ''; }),
      shot: name => shots ? p.screenshot({ path: path.join(shots, name + '.png') }) : null };
    await s.open();
    return s;
  }
  const one = await person(), two = await person(), known = await one.named();
  await one.form(); await two.form();
  await one.save('North Works');
  same('the_first_is_saved', [await one.named(), await one.box()], ['North Works', '']);
  await two.save('South Works');
  const by = 'Somebody else named it North Works meanwhile. Look at it before you change it.';
  same('the_second_is_told_whose_name_stands', [await two.named(), await two.box()], ['North Works', ['South Works', by, true]]);
  await two.shot('named-meanwhile');
  await one.open();
  same('and_it_stands_for_the_first', await one.named(), 'North Works');
  // looked at, then changed all the same: a second press is over the name it was shown
  await two.save('South Works', 'Enter');
  same('a_second_press_is_over_it', [await two.named(), await two.box()], ['South Works', '']);
  // the first, whose page still says North Works, takes it away: the same
  await one.form(); await one.save('');
  same('taking_it_away_too', [await one.named(), await one.box()], ['South Works', ['', by.replace('North', 'South'), true]]);
  await one.save('');
  same('a_second_press_takes_it_away', [await one.named(), await one.box()], [known, '']);
  // the second still sees the name that was taken away
  await two.form(); await two.save('West Works');
  same('a_name_taken_away_meanwhile_is_said', [await two.named(), await two.box()], [known, ['West Works', 'Somebody else took its name away meanwhile. Look at it before you change it.', true]]);
  // a refusal for another reason leaves the form as it was
  await two.save('Group #12');
  same('another_refusal', [await two.named(), await two.box()], [known, ['Group #12', 'A name can hold letters, digits and ordinary signs only.', true]]);
  same('nothing_is_thrown', thrown, []);
  await browser.close();
  const wrong = Object.fromEntries(Object.entries(out).filter(([, d]) => d));
  console.log(JSON.stringify({ checks: Object.keys(out).length, wrong }));
  process.exit(Object.keys(wrong).length ? 1 : 0);
})().catch(e => { console.log(JSON.stringify({ checks: Object.keys(out).length, wrong: Object.assign(Object.fromEntries(Object.entries(out).filter(([, d]) => d)), { stopped: String(e.stack || e).slice(0, 1500) }) })); process.exit(1); });
