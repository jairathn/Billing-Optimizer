export const meta = {
  name: 'review-insurer-map',
  description: 'Six reviewers try to break the insurer map before its release, two more try to refute what they found',
  phases: [
    { title: 'Break', detail: 'six reviewers, one part each' },
    { title: 'Refute', detail: 'two skeptics check every finding' },
  ],
}

const S = '/tmp/claude-0/s/878973820359/scratchpad'
const TREE = args.tree
const BRIEF = `Read ${S}/imap/review_brief.md first and keep to it. The tree to review: ${TREE} (a snapshot of the head named im-6). `

const FINDINGS = {
  type: 'object',
  properties: {
    findings: {
      type: 'array', maxItems: 8,
      items: {
        type: 'object',
        properties: {
          title: { type: 'string', description: 'the fault in one plain sentence' },
          where: { type: 'string', description: 'file:line, repo-relative' },
          what_happens: { type: 'string', description: 'the input or the steps, then what goes wrong for the practice' },
          how_shown: { type: 'string', description: 'what was run and what it printed, or "read only, not run"' },
          proven: { type: 'boolean' },
          harm: { enum: ['wrong_figure', 'lost_money', 'privacy', 'stops', 'untrue_words', 'weak_test', 'other'] },
          weight: { enum: ['must_fix', 'should_fix', 'minor'] },
          fix: { type: 'string', description: 'the smallest fix' },
        },
        required: ['title', 'where', 'what_happens', 'how_shown', 'proven', 'harm', 'weight', 'fix'],
      },
    },
    held: { type: 'array', maxItems: 12, items: { type: 'string' }, description: 'parts that held, each with how it was attacked' },
  },
  required: ['findings', 'held'],
}
const VERDICTS = {
  type: 'object',
  properties: {
    verdicts: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          id: { type: 'string' },
          holds: { enum: ['yes', 'partly', 'no', 'not_settled'] },
          why: { type: 'string', description: 'what was run or read, and what it showed' },
          weight: { enum: ['must_fix', 'should_fix', 'minor', 'none'] },
          fix: { type: 'string', description: 'the smallest right fix, or why the one proposed is wrong' },
        },
        required: ['id', 'holds', 'why', 'weight', 'fix'],
      },
    },
  },
  required: ['verdicts'],
}

const PARTS = [
  {
    key: 'build',
    prompt: `Your part: what the build writes (remitwatch/insurer_map.py: refresh, the build's class and its checks), against detection
(remitwatch/detect.py, run_detection, read_rate, _rate_lines, _build_yardsticks). Write remittances with invented data (the builders in
tests/test_features.py, tests/test_insurer_map.py and tests/imap_world.py), run a real analysis on a server's store file, and check by your
own count, not by the build's own checks:
- every line on file is in exactly one use, and lines and dollars per plan and in all add up to the cent: reversals and corrections, a
  claim sent twice, two remittances of one claim, a second payer's line, zero and negative amounts, an interest or bonus line with no code,
  a claim refused whole with no service lines, several units, a line dated after its payment, a payment with no date or a day no calendar has;
- which plan a line goes to: one payer under several names, an employer's group of its own, a plan that changes its name mid-year, a plan
  with 10 and with 11 patients (a patient under two spellings or two member numbers), the small plans' row of each kind;
- the price of a code: the plan's own, its price list's, no one price, few payments; a contract that changed mid-year; physician against
  PA or NP; a line that names no clinician; office against facility; 26 and TC; a second procedure at half; a drug by units; a lab code;
  a price read in the year before; in January, when this year has few payments;
- the months: a feed that stopped, the first and the last month, a year end, a leap day.`,
  },
  {
    key: 'figures',
    prompt: `Your part: the arithmetic of every answer (remitwatch/insurer_map_read.py: list, plan, code, who, lines, sheet, levers) and the
pages that read the same figures (insights.contract_levers, ask_rates.py). Write your own small calculation of each figure straight from the
imap_ tables, without reading how the readers do it first, and compare on the invented practice (tests/imap_world.py), on hand-made maps
(class Map in tests/test_insurer_map_read.py) and on a few hundred random maps with awkward values: percents, gains, above and below, the
insurer's and the patients' part, the cap at the practice's own charge, the middle of the other insurers (at least three of the same kind,
never the insurer itself), comparing with another plan, 50 to 300 percent, sums of an insurer and of the whole page, change since last year,
Medicare's change, the first box in both forms, the sheet's rows and its three columns of 100, 110 and 120 percent, a clinician under the
plan's price, the lines behind a price and their count. Check that a figure is never shown where its own rule says it may not be (half of
the services money, 5 or 20 payments, 60 percent agreeing, 11 patients), that rounding never makes parts and total differ by more than the
page can explain, and that nulls and zeros never raise. Then: is any figure right by its rule and still misleading to a practice manager who
takes it to a contract meeting? Name the input that shows it.`,
  },
  {
    key: 'privacy',
    prompt: `Your part: who can see what. The Insurers page is the owner's (password), Ask answers everyone signed in, the meeting sheet leaves
the practice. Attack:
- api_insurers.py: every address without the owner's password, with a wrong one, with none set, on the serverless site, and what an error
  or an unknown id gives away; whether the answers are kept by a browser or a proxy; the CSV file (formula injection, names, quoting);
- names: an employer's group, a plan with fewer than 11 patients, a payer name that holds a person's name, a clinician; whether two answers
  taken together tell what one of them leaves out (a total less its rows, a list's price less its plans, a count of payments);
- the sheet to hand over: another insurer's price or name, a clinician, a code with fewer than 11 patients, the practice's own charge;
- Ask: the insurers tool (remitwatch/ask_insurers.py), and what its other tools can read of the new imap_ tables and of imap:key and
  imap:info in the meta table (ask_query.py's read-only SQL and what it refuses); questions that try to get at one patient or one clinician;
- logs, run manifests, the diagnostic bundle, error messages and the event log after a build that fails on a value from a file (plant an
  invented name, member number and claim number and search every byte written);
- the page's HTML: a plan, payer or clinician name with quotes, angle brackets, an ampersand, very long or in another script.`,
  },
  {
    key: 'page',
    prompt: `Your part: the page itself in a real browser (Playwright and Chromium are installed; \`require('playwright')\` works from any folder;
take screenshots only for yourself). Serve the app on a store file with the invented practice's map (tests/imap_world.py writes it; see how
tests/test_insurers_api.py and plans/tools/ui start the app) on a free port of 127.0.0.1, with an owner's password. Use it as a practice
manager would, at 1280 and 390 pixels wide, in light and dark: open the list, read the first box, change the comparison (110 percent, the
other insurers, one plan), show the government's plans, find a plan and a code, sort by every column, open a plan, a code, who bills it, the
lines behind a price, the short payments, the meeting sheet, both print buttons (print to PDF and read what is on the paper), the CSV file,
back and forward, reload, a deep link, a second press before the first answer arrives, the password asked again after it ran out, the server
answering 401, 403, 404, 500, "no map yet", "a map that is behind", an empty practice, a very long plan name, 300 plans. Keyboard only:
every button and heading reachable, focus never lost. Compare the figures drawn with the address's own answer. Read every sentence as
somebody who has never seen the page: is it true for the figures beside it, and does it say what to do? node tests/insurers_view_check.js
remitwatch/static is the page's own check: which wrong drawing would it not notice?`,
  },
  {
    key: 'running',
    prompt: `Your part: the map in the daily run on the server (detect.run_detection, insurer_map.refresh, stale, last_error; pipeline.run_cycle;
selfcheck's plan that sheds optional steps; archive.py; the backup; cloud.py for the site that has no map). Attack with a real store file:
- a build that raises at each step, is killed half way, meets a full disk, meets a store that another connection holds for writing, or runs
  while a person records work: the lists of the analysis are kept, the last good map stays readable, the failure is told on the page and in
  the run's log, and the next cycle does not run a full analysis for ever;
- the first run after this release on a store the release before it left (git show q-owner:... for its code), and the release before it on a
  store this one left (going back must work); an older version of the map's tables; a store with no remittance; with one line; with 300,000
  lines (time, memory beside the analysis, size of the store, how long people's writes wait);
- the same store analysed twice gives the same map; an analysis that leaves out the optional steps; a store whose old claims are archived;
- reading while the build writes: never half a map, never an error;
- that detection's own results are the same with and without the map's changes to detect.py (read_rate, allowed_with_patient, whole_pt_share,
  _newest_fees): run both codes on several invented stores and compare every item;
- the serverless site: nothing of the map is built, copied or shown, and nothing there got slower or fails.`,
  },
  {
    key: 'agreement',
    prompt: `Your part: that everything says the same. (1) The other pages that read the map's figures: Bigger wins "Raise the rates", Contracts,
Today, Ask's rates tool and Ask's insurers tool, the weekly summary: the same percent, dollars, months and words as the Insurers page for
the same insurer, and what they show while there is no map, while it is behind, and on the serverless site. (2) The words: every sentence
about the map in README.md, ARCHITECTURE.md, docs/OPERATIONS.md, docs/TROUBLESHOOTING.md, docs/SERVER_RUNBOOK.md, the page's help and Ask's tool
description against what the code does (numbers, thresholds, months, where a thing is found, what to press). (3) The independent check
(scripts/check_insurer_map.py): run it on invented stores; does it work the figures out by its own reading, does it notice each of ten faults
you plant in the map's tables, does it print any name or id, and are its usage and its place in the documents right? (4) The tests: break
twelve rules of insurer_map.py, insurer_map_read.py, ask_insurers.py and api_insurers.py one at a time in a copy in your scratch folder and
name every one no test notices.`,
  },
]

phase('Break')
const reviews = await parallel(PARTS.map((p) => () =>
  agent(`${BRIEF}Your scratch folder: ${S}/imr_${p.key} (make it; delete it at the end).\n\n${p.prompt}`,
    { label: `break:${p.key}`, phase: 'Break', schema: FINDINGS })
    .then((r) => ({ key: p.key, ...r }))))

const missing = PARTS.filter((p, i) => !reviews[i]).map((p) => p.key)
if (missing.length) log(`No answer from: ${missing.join(', ')}`)
const all = reviews.filter(Boolean).flatMap((r) => r.findings.map((f, i) => ({ id: `${r.key}-${i + 1}`, ...f })))
log(`${all.length} findings; ${all.filter((f) => f.weight === 'must_fix').length} called must fix`)
if (!all.length) return { reviews, all, verdicts: [], missing }

phase('Refute')
const halves = [all.filter((_, i) => i % 2 === 0), all.filter((_, i) => i % 2 === 1)].filter((h) => h.length)
const checked = await parallel(halves.map((h, i) => () =>
  agent(`${BRIEF}Your scratch folder: ${S}/imr_refute_${i + 1} (make it; delete it at the end).\n
Other reviewers report the findings below. Try to refute each: run the case again yourself with invented data, read the rule the design or
the documents give for it, and ask whether a real remittance can meet it. "holds: yes" only where you saw it happen. Two findings that are
one fault: say so in both. Give every id a verdict. A weight of must_fix is for a wrong figure a person would act on, money lost, a privacy
fault, or something that stops; should_fix for what a person would notice and be misled by; minor for the rest; none where it does not hold.\n
${JSON.stringify(h, null, 1)}`, { label: `refute:${i + 1}`, phase: 'Refute', schema: VERDICTS })))
return { reviews, all, verdicts: checked.filter(Boolean).flatMap((c) => c.verdicts), missing }
