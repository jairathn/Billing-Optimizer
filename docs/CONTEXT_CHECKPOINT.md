# Context checkpoint (resume here after compaction)

Last updated: 2026-11-22 (the fixes from the review of the last 25 commits). Read the last section first.

## Mission
Rebuild the Billing-Optimizer repo (currently "DermBill AI", an LLM note-analysis tool) into a
hands-off dashboard that ingests TriZetto ERA (X12 835 ".RMT") files and ModMed EMA exports from
Dropbox, links paid lines back to billed lines, and makes payer downcoding (and other
underpayment) obvious with evidence, dollars, trends, and ready-to-send appeal packets.
Weekly automatic Dropbox pull. No new staff. Owner: the practice's physician-owner.

## What exists (inputs)
- Repo branch: claude/ecstatic-fermi-orfcgo. Old app = FastAPI + static HTML on Vercel (api/index.py
  -> dermbill.api:app). Old corpus (CPT_Master_Reference.xlsx, rules/, scenarios/) is about note
  coding, not remits. To be replaced.
- Dropbox (connector works, the owner's account). Root has one mount: "/Trizetto Data".
  Subfolders: Trizetto (the 30K+ .RMT 835 files), Trizetto.zip (43.5 MB
  archive of the same), Reports, Sept Reports, 9_21-_25, 9_28-10_2, 9-14-26 to 9-18-26,
  10-5-26 - 10-9-26 (weekly EMA xlsx exports + new RMT files), .AU.SUZzP.nosync (ignore).
- RMT filename pattern: P<payerid>D<...>U<835 ctrl>-<check/trace>-<PayerName>-<practice id>.RMT
  (the last part is the practice's own id with TriZetto).
- EMA export families (xlsx): "Encounter and Charge Lines" (42 cols, billed CPT per line),
  "ERA and Payment Line Adjustments" (24 cols), "Claim and Claim Status" (23 cols); annual
  2024/2025/2026 files live in Reports/; weekly pilot exports in dated folders.
- Uploaded zip = scrape of a prior ChatGPT-built "the practice financial integrity" dashboard (Oct 12 2026).
  Extracted to scratchpad zip_extract/. Its findings: 33,615 RMT files -> 32,617 unique 835s,
  193,043 CLP claim events, 419,389 SVC lines; 835 CLP01 -> EMA Claim ID matches 94%;
  835 SVC -> EMA charge exact-composite 72% (90% in recent cohort);
  116 claims where SVC06 (submitted E/M) > SVC01 (paid E/M) = downcoding candidates it refused
  to confirm without 837s; 10,724 CARC 59 lines; monthly 835 primary payments ~0.5-1.5M.
  Payer mix: Medicare KY J15, BCBS/Anthem, Humana Medicare, UHC (several), Medicare IN J8,
  UMR, Optum, Cigna, supplements. 3 locations, ~10 providers.

## Key domain facts (from the billing lead's texts + prior dashboard)
- Downcoding does not appear as a denial. 835 shows paid code in SVC01 and the submitted code in
  SVC06 when they differ; CAS adjustments carry CARC (e.g., 150, 186, 16, 97, 45, 59) and RARC
  (e.g., N22, M127, N657, N381) that hint at it. Must compare billed vs paid per line.
- Billers were adjusting these off as "insurance adjustments" instead of appealing.
- Payers stop for a while after enough successful appeals, then resume months later.

## Decisions so far
- Treat EMA Encounter/Charge export + 835 SVC06 as sufficient evidence of downcoding (two
  independent sources agree on what was billed). 837s are nice-to-have, not a blocker.
- Keep Python (FastAPI) backend; add local store (SQLite/DuckDB); dashboard as static web app.
- Hands-off: the deployed app needs its own Dropbox app credentials (refresh token), not the
  Claude connector, for weekly pulls.


## Data findings so far (from 32,215 archived 835s, payments 2024-01 to 2026-09; parser remitwatch/x12_835.py, store remitwatch/store.py)
- Parsed 31,627 unique 835 transactions, 188K claims, 409K lines in 59 s; 0 parse problems; 28 unbalanced txns.
- Classic E/M downcoding (SVC06 original > SVC01 paid) = 155 lines, est. allowed shortfall ~$3.7K, 145 of them Anthem.
  Charge-amount inference (remitwatch/fees.py) agrees with SVC06 in 151/155 and finds only 1 hidden case. Rate-level
  downcodes (allowed = lower level's rate) = 0. CONCLUSION: code-level downcoding is NOT the big leak at the practice.
- Big leaks found instead:
  1. Anthem commercial PPO (cfi 12, 42K claims, $3.4M paid) allows 99213 ~$51-53 and 99214 ~$64-66 in 2025 = 61-64% of
     KY Medicare; procedures at 106-109%, 88305 at 153%. UHC pays 108% of Medicare for 99214. Contract problem.
  2. MIPS (CARC 144, negative = bonus): 2024 +$308K (~6.5%), 2025 +$82K (1.6%), 2026 +$13.5K (0.5%). Bonus collapsed.
  3. Medicare takebacks (PLB WO): KY Medicare $58K (2024), $130K (2025), $165K (2026 YTD); Medicare IN $47K/$71K.
  4. E/M bundled (CO-97/B10/236) ~1,000+ lines/yr; many with NO modifier 25 or with modifier 57 (correctable errors).
  5. Radiation therapy (77401/77280/77600/77436/G6001) line denials: auth (197), frequency (151), duplicate (18), B7.
  6. Anthem claim-level denials: 1,765 claims ($566K charges), 1,095 never paid.
  7. Zelis "transaction fee" PLB CS $47.8K + origination fees (AH) $20K over the period; ~$30K/yr skim.
  8. G2211: commercial payers (Anthem, UHC, UMR, Cigna) deny nearly all; Medicare denies when billed with mod 25.
  9. CARC 59 MPPR: no reductions on add-on codes found; KY Medicare ~$295K/yr reductions, looks rule-consistent.
- Medicare below-usual-rate E/M lines are explained by PA/NP 85% payment, not underpayment (stratify by rendering NPI).
- EMA exports: Claim ID (e.g. CB00ABCD1C017) == 835 CLP01. REF*6R is NOT the EMA Bill Item Identifier (different
  number ranges). Line matching must be composite (claim id + DOS + CPT + modifiers + units + charge).
- Annual EMA exports (the practice - 2024/2025/2026.xlsx etc.) are NOT in Dropbox; only Jul 27 2026 onward exists. Missing data.
- 837 claim files exist: 87 PROFESSIONAL_Claims_*.txt in 10-5-26 - 10-9-26 (Oct 5-9 2026 only).

## Progress log
- [x] Scouted repo, zip, Dropbox root
- [~] Deep research workflows running (wf_00156c6f-279 domain, wf_ee7fd1ce-70c tech) -> docs/RESEARCH_DOMAIN.md, docs/RESEARCH_TECH.md
- [x] Schema discovery on real files (see remitwatch/ema_exports.py)
- [x] Architecture (ARCHITECTURE.md), README, docs/OPERATIONS.md, docs/MISSING_DATA.md, docs/DATA_FINDINGS.md
- [x] Parser, store, EMA loader, fee inference, detection engine v1.1, API, dashboard, appeals, Dropbox sync, weekly job, tests (8 passing)
- [x] Dashboard (remitwatch/static/index.html) verified in a headless browser against the full store
- [x] Scheduler: cli weekly + docker compose cron + crontab example; Dropbox refresh-token client
- [ ] Commit/push

## Run book for this session (where files live)
- Scratch store with everything parsed: <scratchpad>
- Dropbox mirror + unzipped archive: .../scratchpad/data/dropbox and .../scratchpad/data/zip_extract
- Rebuild: python -m remitwatch.cli --db $DB ingest-835 <dir>; ingest-ema <dir>; detect; serve
- Regenerate findings doc: python scripts/leak_report.py --db $DB > docs/DATA_FINDINGS.md
- Pending: recent RMT/837 files from the download agent (1,399 + 87), research docs from the two workflows.

## Headline numbers (archive through 2026-09-10, detection v1.1)
- Total detectable leakage ~$3.26M (2024-2026). Downcoding $61K (Anthem 99204->99203 x108, 99214->99213), bundling $435K,
  denials never paid $1.18M, contract gaps $877K at Medicare parity (Anthem commercial E/M 59-72% of Medicare = $616K;
  MA below Medicare $261K), underpayment vs own rate $183K, fees $67K (~$30K/yr), takebacks $460K.
- Skin substitutes (Q-codes): Medicare paid ~$2.5M in 2025; reversals of ~$1.4M charges / ~$700K paid; takebacks likely tied.
- MIPS bonus: +$308K (2024) -> +$82K (2025) -> +$14K (2026).
- Still appealable now (deadline not passed): ~1,339 findings, ~$146K; expired ~$1.2M.
## Pending when this checkpoint was written
- Download agent (ac41a9a060e3b3cc7): recent RMT (1,399) + 837 (87) files into scratchpad/data/dropbox; then: ingest-835 + ingest 837s, detect, regenerate docs/DATA_FINDINGS.md, commit.
- Workflows wf_00156c6f-279 (domain) and wf_ee7fd1ce-70c (tech): write docs/RESEARCH_DOMAIN.md and docs/RESEARCH_TECH.md; then integrate
  deadlines/statutes into appeals.py and detect.py APPEAL_DAYS, update OPERATIONS.md hosting recommendation, commit.

## Update after reading the prior app's source (the practice-Financial-Dashboard-Source)
- Adopted: payload fingerprint excludes ST/SE control numbers; supersede key includes payment date; composite 835->EMA charge
  linkage (remitwatch/link.py: exact_composite / fallback_candidate / ambiguous / unmatched) and ERA handling join (line_handling);
  claim ids = 9-char bill id + suffix (C017/C024/C031 = submission sequence), so later-payment checks key on the bill prefix.
- New: findings auto-resolve when a later remit paid the same bill/code/DOS (status 'resolved', note 'Paid on a later remittance');
  ~5,540 findings / ~$816K were rework the billers did do. Open leakage in downcoding+bundling+denial+underpayment ~ $1.03M.
- EMA link coverage for DOS >= 2026-07-27: ~87% exact composite (matches the prior app's 90%).

## State at 2026-11-06 ~15:45 UTC (commit 5c92313)
- Store now holds 32,043 remits (payments through 2026-10-09) after ingesting 496 new recent RMT files; 101 recent files were
  byte-identical to archive members. 837 .txt files are routed to x12_837.ingest_837_file by store.ingest_835_paths; the
  835 parser skips non-835 ST sets. Recent cohort (DOS 2026-09-14..10-02) links 1,430 exact / 1,646 (6 ambiguous) after
  collapsing identical charges repeated across overlapping daily/weekly EMA exports.
- Open leakage (open findings only) ~$2.47M; recovered on later remits ~$816K (auto-resolved; rule reversible).
- Still pending: remaining recent RMT (Sept Reports/Trizetto files ~600+, rest of 10-5 folder incl. 87 x 837 .txt) from the
  download agent; research docs from both workflows (then: appeal deadlines/statutes into appeals.py + detect.py
  APPEAL_DAYS, OPERATIONS.md hosting recommendation, final summary to the user).


## State at 2026-11-12 (third request delivered)

The third request asked for: breakdowns by provider, NPI, procedure, code and anything else useful; a living site that pulls from
Dropbox continuously and shows progress in the fight; alerts when downcoding ramps again; and a small feature to upload a clinical
note and produce an appeal report to email. All four are built, tested (34 tests), independently reviewed (two review agents, 19
verified defects, all fixed) and pushed to claude/ecstatic-fermi-orfcgo.

New modules
- remitwatch/alerts.py    AlertEngine: RAMP, RISING, RESUMED, NEW_BEHAVIOR, PROVIDER_TARGETED, RATE_CUT, NEW_REASON_CODE, DEADLINE, STALE_FEED
- remitwatch/pipeline.py  run_cycle (sync, ingest, detect, alerts, notify, report), owned lock with heartbeat, Scheduler thread, status()
- remitwatch/notes.py     extract_text, scrub, review_note (Claude API, structured output), build_from_note, render_pdf, email_packet
- remitwatch/static/features.js   Alerts, Who & what (explorer), Progress, feed panel, note-based appeal builder
- tests/test_features.py  19 tests for all of the above (synthetic data)
Changed: detect.py (version 2.1), codes.py (appeal_rule, LEGAL, payer_group_kind, pos_class), appeals.py, api.py, cli.py (cycle, alerts),
report.py, x12_837.py, index.html, deploy files, docs.

Things a future session must know
- Reason code 186 is Anthem's downcoding mark. Commercial: with SVC06. Medicare Advantage and Medicaid: billed code kept, allowed
  amount cut to the next level down (signal DOWNCODE_LEVEL_REDUCED).
- Anthem Kentucky commercial reconsideration window is two years from the EOP (read in the manual). This took Anthem's still-appealable
  open findings from 224 ($18.7K) to 1,498 ($83.9K).
- Rate baselines are keyed by place-of-service class. Facility-setting visits are paid less and must not be compared with office rates.
- Findings keep recorded work across runs: notes and auto_note are separate columns, prev_status allows exact undo, work follows the
  line when its signal changes, stale rows are excluded from totals.
- The live Claude API call in notes.review_note was never run (no API key in the build environment). It is tested with a stand-in client.
- The newest remittance in Dropbox is dated 2026-10-09. The feed has stopped or is uploaded monthly. The STALE_FEED alert says so.
- docs/RESEARCH_SUMMARY.md lists exactly what was checked against a primary source. The two RESEARCH_*.md files are raw, mostly
  unverified notes salvaged from research runs that ran out of usage credits. Be frugal with agents: the user ran out of credits twice.

Numbers on the full archive (32,550 remittances, payments 2024-01-01 to 2026-10-09, $30.0M paid)
- Open leakage $2.40M: contracts below Medicare $897K, denials $633K, fees and takebacks $531K, bundling $162K, underpayment $128K,
  downcoding and code changes $52K.
- Recovered on later remittances: $1.16M across 5,574 lines. Open and inside the filing window: 3,236 findings, $254K.
- Visit downcoding: 229 of 93,878 office visits (0.24 percent), $7.7K. Anthem commercial 122 (0.40 per 100), Anthem Medicare Advantage
  85 (2.63 per 100). 99204 paid as 99203 is half of it. One provider carries 44 percent. A quarter is out-of-state Blue plans.
- Anthem recoding of radiation codes since April 2026: 126 lines, $43K. This is the 2026 "ramp".
- Active alerts at build time: feed stopped; one provider singled out by Anthem Medicare Advantage (8 of 13 level 4 and 5 visits in
  90 days); Humana Medicare Advantage bundling climbing (3.3 percent of lines against 1.7); Anthem procedure code changes climbing;
  340 findings worth $24K reaching their deadline within 30 days.

What the user still has to do (see docs/OPERATIONS.md)
1. Put it on a BAA-covered host (small AWS, Google Cloud or Azure VM, 4 GB) with docker compose.
2. Create the Dropbox app, run `remitwatch.cli oauth`, set the three DROPBOX_ variables and REMITWATCH_SYNC_INTERVAL_MINUTES, add the webhook.
3. Set SMTP_HOST and REPORT_TO for alerts and the summary.
4. Done (November 2026): the practice's BAA with Anthropic is signed. Do not raise it again.
5. Restart the remittance uploads, and route 837 claim files and annual EMA exports to the same Dropbox folder (docs/MISSING_DATA.md).

Scratch (session only, not in the repository): store at <scratchpad>/data/remitwatch.sqlite, Dropbox mirror at <scratchpad>/data/dropbox,
payer manuals at <scratchpad>/manuals, statutes at <scratchpad>/statutes, screenshots at <scratchpad>/shots.

## State at 2026-11-12, later (Vercel mode; pushed to main)

The user said a push to main deploys automatically (a Vercel project whose production address is its vercel.app domain, named
after this repository; most likely the Hobby plan: 2 GB, 300 s, one scheduled run a day) and asked for an instruction sheet
for an intern. The app now runs there with its store in a private Dropbox folder. Read docs/VERCEL_SETUP.md first.

- New: remitwatch/cloud.py (the serverless cycle), state.py, actions.py, runtime.py, static/setup.html, tests/test_cloud.py,
  tests/fakes.py (FakeDropbox), scripts/cloud_bench.py, public/robots.txt, .vercelignore. vercel.json rewritten (framework null,
  fluid, functions maxDuration 300, catch-all rewrite, one cron). pandas removed (ema_exports reads with openpyxl).
- The intern sheet is a Claude Doc titled "RemitWatch on Vercel: setup sheet" (private to the user). The repository is PUBLIC:
  no secrets, no provider-level figures, no site-specific addresses in committed files.
- Proven on the real archive through a local stand-in for Dropbox: first load in two runs, 1.42 GB peak, results equal to the
  disk-based store to the cent (17,407 findings, open $2,403,995, recovered $1,330,153). NOT proven: the real Vercel runtime, real
  Dropbox writes, the webhook from Dropbox, the live Claude note review.
- Found and fixed while proving it: unmatched-line shortcut dropped biller handling (link.py); scratch-file prefixes leaked into
  source names; an idle run rewrote the whole store; a due weekly report could repeat; order-dependent ties (usual_amount, top_of,
  mark_superseded now breaks ties by file date then key).
- The setup flow the user's intern follows: create a Dropbox app (Scoped, Full Dropbox, three file permissions), add
  REMITWATCH_PASSWORD, CRON_SECRET, DROPBOX_APP_KEY, DROPBOX_APP_SECRET in Vercel, redeploy, /setup, Connect Dropbox, add
  DROPBOX_REFRESH_TOKEN, redeploy, Run the first load, add the webhook.
- GitHub Pages is also enabled on this repository and rebuilds from main on every push.
- To check a deployment from a session: GET /api/health on the production address (no login) shows version, commit and runtime.
  Commit statuses are not readable without a pull request. (Since November 22 the AWS server's /api/health shows the commit
  its image was built from as well: docs/SERVER_RUNBOOK.md, "Which commit runs".)

Review of the Vercel mode (same day). An independent reviewer reproduced, and the following commits closed: a self-call loop on
one unreadable file (and two other loop routes through notifications); status changes dropped when the dashboard's copy was ahead
of the store (the store is now saved first, with a version marker in serving.json); alert mail and the weekly report repeating
(mail now goes after the saves, markers in notified.json keyed by the alert's first_seen); pages waiting behind Dropbox retries
(reads use a one-attempt client, writes a patient one); a partly applied bulk change not saved; a self-test that could fail for
good under simultaneous first requests; an empty dashboard after one failed storage call on a cold start. The reviewer's
reproduction scripts are in the session scratchpad under rv_cycle. Production checks after each push: /api/health (commit,
self-test), / redirects to /setup, data routes 503 until a password is set, /api/cron/cycle 401 without the secret, webhook
challenge echoed, no repository file served.
Known and accepted: a run killed by the platform (memory or the 300 s limit) leaves its lock for seven minutes and is not
restarted by anything but the daily run or the button; SQLite 3.40 on Vercel (no newer SQL is used; building 3.40 locally to
test against it was not permitted in the session, the live self-test passes).
Proven on the live Vercel deployment (no credentials needed): the build and routing (framework null, catch-all rewrite keeps the
original path, nothing from the repository is served), Python 3.12.16 with SQLite 3.40.0, about 2.2 GB of memory, the self-test
(store in memory, grown, saved, reopened, dashboard copy built; about 120 ms, faster than the test machine), and that a request's
work finishes after the caller hangs up (a temporary probe, since removed). Still unproven until the settings are added: real
Dropbox reads and writes, the first load on Vercel, the webhook from Dropbox, mail, and the live Claude note review.

## Provider view (November 12, 2026)

(First version. The fold, the EMA pull time and several measures were changed the next day: see the section after this one.)

The user asked whether the same data can show what each provider is doing, and pasted a productivity memo from another assistant
built on one EMA charge export. Answer: yes, for almost three years of insured visits. Provider-level figures are NOT written in
this repository (it is public); they are in the password-protected dashboard and in the conversation.

- New: `remitwatch/activity.py` (tables `provider_roster`, `provider_days`, `provider_services`, `provider_payers`,
  `provider_panels`, `provider_cohorts`, `provider_ema_days`, `provider_ema_lag`; `activity:info` in `meta`),
  `remitwatch/static/providers.js` (the Providers tab), `tests/test_activity.py`, endpoints `/api/activity/overview|trend|recent`
  and `/api/activity/provider/{id}`, CLI `activity`. Built after detection in both pipelines (`activity.refresh`, never fatal), copied
  into the dashboard's copy (`cloud.SERVING_TABLES`; `serving.json` now carries a `build` number so a copy made by another build is
  remade). `ACTIVITY_VERSION` bumps drop and rebuild the tables.
- Method, in order of how much it matters:
  1. A bill is the first nine characters of CLP01. The same billed line returns on several remittances; lines fold into one service
     by REF*6R, and payers that omit it are matched on date, billed code and charge. Allowed is the newest primary decision (a
     reversal voids the earlier one; a later duplicate denial does not). Paid is every insurer payment added up.
  2. The clinician is the rendering NPI when it is a person. Supplement and secondary payers send the group NPI with each
     clinician's name beside it, so an NPI seen under many names is the group; then the name, the line-level provider reference,
     another remittance for the same bill and last the EMA export decide. About 3 percent of encounters stay unassigned.
  3. Encounters are typed. Pathology is billed on its own bill under the physician who read the slide and radiation as a
     treatment series; neither is a patient seen. Counting bills instead of typed encounters overstates physicians' volume.
  4. Patients seen per clinic day uses days with at least five patients, median and middle half. Two bills for one person on one
     day are one patient (the name is used in memory only; nothing about a patient is stored).
  5. Skin substitute products and drugs are kept out of "allowed per patient seen": they are paid mostly to cover their cost.
  6. Panels (distinct patients in twelve months), the share of the previous year's panel seen again, new-patient return within 90
     and 365 days, and patients biopsied who had a skin cancer treated here within 120 days (a floor: treatment elsewhere is
     invisible) come from following each patient through the store.
  7. Biopsy rates are shown within Medicare and within everyone else, because age drives biopsies and payer is the only proxy.
- What was learned about the inputs: the EMA charge exports are truncated by billing lag (a visit is absent until its bill
  exists, and the lag differs widely between clinicians), which is why a one-month export made some clinicians look half as busy
  as they are. The later weekly exports come in a thin layout with no bill date, bill id or patient id, pulled as the week ends, so
  none of their days can be shown as captured. Remittance lag: median 19 days, 90 percent within 37, 98 percent within 62.
- Measured on the real archive: the build takes about 7 seconds and adds no memory. A routine re-analysis peaks at about 1.5 GB;
  the 1.42 GB written earlier was a first load, which peaks lower. Docs corrected.
- Not in any file: schedule fill and no-shows (needs the EMA appointment export), staff cost, pay terms. Listed in MISSING_DATA.md.

## Provider view, second pass (November 13, 2026; activity version 2)

Five independent reviewers checked the first version: one recomputed every per-clinician figure from the raw tables, one argued
against the conclusions drawn from them, one tested the method, one read the engine and one drove the screen and checked the diff
for leaks. The per-clinician counts held (within 5 percent everywhere). What changed as a result:

- **The fold** (`activity.py`, `_fold` and `_settle`). About one service in ten was counted twice, because a second payer often
  returns its own line control number or its own charge for the same billed line, and a reversal from any payer wiped what another
  payer had allowed. Lines now fold per billed line across payers (control number within a payer, then date and billed code), each
  payer's decision is kept apart, and the amount allowed is the first payer's that still stands. Two checks are stored with every
  build (`activity:info`, key `checks`): visit codes per patient visit (1.004 on the archive) and insurer paid over allowed by
  family and quarter.
- **Typed contacts.** A patient-day whose only service is a post-operative check, a light-box session or a staff injection is no
  longer a patient seen (`other_contacts`). More biopsy codes count as biopsies (nail, lip, ear, eyelid and similar sites).
- **Office state.** Each clinic day carries the state of the Medicare contractor that paid its Medicare claims (`place`), which
  follows the office. Every clinician with days in two states can be compared between them.
- **Who comes back.** `provider_panels` now holds kept by anyone, kept among established patients only, and kept by the same
  clinician. The first figure mostly measured how many first-time patients a clinician had the year before.
- **What biopsies find.** Only a first biopsy counts (none in the 120 days before, no cancer treated in the year before), and the
  screen prints the fixed period it covers. It stays a floor and is not a quality measure; pathology results are.
- **Missing payer weeks** (`find_gaps`). Weeks in which a payer that pays weekly sent under a quarter of its usual claims and then
  resumed are found, listed on the Data tab (`/api/coverage`) and subtracted from the completeness of the months they would have
  paid. Five such spans exist in the archive (listed in MISSING_DATA.md, item 2).
- **EMA pull time.** An export's pull time is the workbook's creation time (`ema_exports.export_created`, table `ema_sources`,
  recorded at ingestion), not a guess from its contents. A later export moves a day's pull date forward even when all its rows are
  repeats, and an export by transaction date covers no day. This released several weeks the first version held back as "waiting".
- **Screen** (`static/providers.js`). Answers are kept in `state.pv.data` and a change of filter, metric, theme or pick redraws
  from memory without moving the reader; a late answer can no longer draw over a newer one; month boxes ignore half-typed values;
  fixed-period columns say so; the call-back table no longer depends on the window; charts whose canvas has gone are released.
- **Owner's password.** `REMITWATCH_OWNER_PASSWORD` (optional) keeps what each clinician is doing for the owner. It is typed into
  the Providers tab, kept in the page's memory, and sent in `X-Owner-Password` with `/api/activity/*`, `/api/breakdown` and the
  rate routes. Without it the activity routes answer 403, and the breakdown and rate routes leave out line counts wherever a cell
  is three quarters or more one clinician's work (the provider dimension, and stand-ins such as a provider type with one person in
  it). Wrong tries have their own brake and are tried with one call. The page forgets the password on Lock (also in the page
  header), on leaving the page (so the browser's Back cannot bring it back open), on reload and after half an hour; the box is
  marked so that password managers leave it alone. Two designs were thrown away on the way: a second Basic login at `/owner`
  (it signed billers out in Chromium and stayed in the browser), and hiding only the provider dimension (one physician alone
  in the "unknown" provider type still showed). It is a screen for the dashboard, not encryption: the state folder in Dropbox
  holds the same tables, and the docs say so.
- The practice's own name, address, tax ID and NPI are no longer defaults in `appeals.py`; they are `PRACTICE_*` settings, and
  letters show bracketed words until they are set. `/setup` lists them.
- **Speed.** The readers pull thousands of rows into Python and crawled when several ran at once (six together took about seven
  seconds each on the archive, against 0.05 alone). The API now runs one at a time (`_ACTIVITY_LOCK`).
- A second review (three reviewers: an independent recomputation, the gate and a leak check, the screen) found the engine sound
  (every per-clinician figure within 0.15 percent of an independent derivation) and asked for refinements, now in version 3:
  missing payer weeks are measured by payer and month of service instead of spread by the lag curve (the first method put the hole
  in the wrong month); a payer keeps every decision and a reversal cancels the one it matches; payers are told apart by payer id;
  a payer that writes 0 for units billed no longer hides units; a line with no allowed amount counts what was paid plus the
  patient's share; one Medicare claim is enough to give a clinic day its state; EMA patients are typed like remittance patients;
  an export that holds a sliver of a day does not vouch for it.
- `ACTIVITY_VERSION` is "3" and `SERVING_BUILD` "4". Measured on the simulated Dropbox with version 2: a site holding state from
  the previous release rebuilds its provider tables in one run of 27 seconds (peak 1.33 GB, no detection); a first load from
  nothing takes two runs (54 and 36 seconds, peak 1.43 GB). The cloud-built store and the CLI-built store differ by two findings
  in 17,400 and about a hundred dollars, and four clinicians' paid totals differ by a few hundred dollars: eight pairs of duplicate
  remittances from October and November 2024 survive as different copies depending on the order files are read in. Known, small,
  not fixed.
- A site whose first load ran on the previous release has exports with no pull time on record. The cycle fetches each such
  export once more and reads it from the workbook (`cloud.backfill_export_times`), then rebuilds the provider tables. Measured
  on a state written by the previous release: one run of 19 seconds, peak 1.33 GB, fourteen exports dated, and the same
  recent-weeks figures as a clean build.
- Older files held real identifiers and were cleaned in this pass (tests, research notes, this file): two claim ids, a bill item
  id, the practice's tax id, payment trace numbers, one clinician NPI, the owner's name and work email, a staff member's name, a
  Dropbox namespace id. They remain in the repository's history. The owner decides whether to rewrite it or make the repository
  private.

Things a later session should not redo or get wrong:

- Provider-level figures, clinician names and office names stay out of this repository. Tests use made-up people.
- Do not compare clinicians on "kept from the year before" without the established-only column, on biopsy yield across offices, or
  on a recent EMA export without checking when it was pulled.
- The memo the owner pasted was right about its own arithmetic and wrong about two clinicians because its export was pulled three
  days after the period ended. The pattern in the data is an office effect, not a clinician effect.
- Still not built: the EMA appointment export (no sample exists yet), pathology results, cost per clinician.
- Known and left: the Who and what denominators count remittance lines, not folded services, so a line two payers report
  counts twice there; the Providers tab counts each service once. Rates by provider on the two tabs differ by a few percent.
- Known and left: on a VM behind Caddy the brakes now count per visitor (uvicorn trusts the proxy header); on Vercel the
  address is the caller's as Vercel reports it. Someone on the owner's own network can still hold the owner's tab closed.

## Daily screens and category pages (November 13 and 14, 2026)

The owner asked for the site to be used every day, with what is actionable obvious, then said the home page (Today: the
numbered plan, batches, what changed, the Bigger wins teaser, the missed line, the first-visit guide) is right, that the earlier
category headers were better for a billing team, and that inside those dashboards there was too much to read. What stands now:

- Tabs: Today (landing page, unchanged) | Denials | Bundling & modifiers | Downcoding | Contracts & underpayment | Fees &
  takebacks | Worklist | Bigger wins, then Progress | Data | Providers | More in smaller type. Between 641 and 1,359 px only
  More shows on the right; the More page lists the other three there. `#appeals` opens the Worklist.
- `static/desk.js` draws the four claim categories and the Worklist on one template (title, one Start button, tiles, What to do
  by kind of work, at most two fix-once notes, 20 rows with Show 20 more, one Details fold that loads when opened and is
  remembered per browser) and Fees & takebacks with its own tiles. `/api/desk` gives a page's tiles and kinds of work with payer
  piles; the brief carries `badges` (closes within 7 days per category).
- The rule that holds it together: every number you can click opens a list whose count line is that number. Counts go through
  the list's own `_filters`; `tests/test_desk.py` and `tests/test_insights.py` check it. On the archive copy the badges were
  19 + 25 + 1 + 36 = 81 (Today's step 1), window open 2,521 items, to decide 268, missed in the last 30 days 240.
- The drawer leads with the What to do box (one filled button: Mark sent and open the next; the letter button beside it; none of
  either once a window has closed), then the status row, then three closed folds: Claim details, Build the appeal from the visit
  note (open for "Appeal with the visit note" items), Technical details.
- Short labels (six words at most) live in `insights.SHORT_LABELS` and are shared with the recurring causes on Bigger wins; the
  instruction for each kind of work is `WORK_TYPES[...]["short"]`.
- Payment fees on Fees & takebacks count the 12 full months before the newest payment's month (`insights.fee_months`).
- Design work for this ran on a copy of the real archive with names hidden, never on invented data; tests use invented data.

Not done from the merged design, on purpose or for later: folding the Data and Providers pages into one-line summaries, the
per-category trend table on Progress, rebuilding Payers & rates as one table and moving its clinician table behind the owner's
password, a by-payer table inside each Details fold.

Later the same day (Find a claim, two more independent reviews):
- The owner asked whether a biller can dig into any claim's row-level detail and history intuitively. Answer built: "Find a
  claim" in the header and "See the whole claim" in every item's drawer open `/api/claims/view` (claim in the `X-Claim`
  header): every submission and remittance of the bill in the payer's order, every line, adjustment and remark in words,
  the items on it (its own, takebacks naming it, routine-rate patterns it is in), money taken back naming it, EMA rows (also
  of unanswered submissions), and a CSV of all of it. `tests/test_claims.py`.
- Takebacks now have a dispute-by date (payer's appeal window from the remittance that took the money; the payer's letter
  may start the clock earlier, which the 835 does not show). A detection change: the archive re-analyses once; on a copy
  every money number was identical afterwards.
- Payment fees: one letter per payer as the remittance names it (`appeals.fee_request_letter`); Mark asked moves its fee
  months to Sent, counts once on Today with no dollars, keeps the fees in every history total, and can be undone.
- Overview's signal table is one row per signal; category pages take a year; tiles follow the chosen kind and reason; the
  kinds follow the search; a tab's red number opens its 7-day list. The page uses the site's date (UTC, as the lists do):
  windows roll over at midnight UTC, about 7 to 8 pm in Kentucky and Indiana.


## Collections calculator and strategy lab (November 14, 2026)

What was asked: a per-clinician collections calculator (physician or APP), sliders for Mohs stages, 99214, biopsies, LN2 and so on, the practice's payer mix, "correctable" contracts brought to Medicare parity, where a clinician is against where they could be, the value of one more Mohs case or more flaps, and a schedule that reaches a collections target. Then a Strategy lab for super-users: stage closures to avoid the multiple-procedure reduction, bring biopsies back to avoid Medicare's 2027 same-day rule, Newburgh cases in the ASC, APP leverage, time and cost inputs, salary targets for providers.

Built (owner only, Calculator tab): see ARCHITECTURE.md, Calculator. Key decisions, each from a review:
- No new pipeline table: everything comes from the serving copy, so it works while the daily run is down. Checked on a copy of the live serving file (built 2026-11-13): it runs and gives back history.
- Default window = last 6 complete months (skin-substitute payment collapsed in January 2026; radiation fell); pace from the last 12 months. Averages by role over clinicians with regular clinic days, without pathology/radiation-dominant clinicians.
- The clinician's own production is apart from ancillary and product revenue (Stark: no productivity credit for DHS referrals).
- Medicare multiple-procedure pairing is modelled per case: with a flap or graft the Mohs first stage is paid at 50%, with a layered closure the closure is (confirmed on the archive: 99% of Medicare Mohs+flap claims). k carries the rest per code.
- Medicare fee table for KY/IN 2025-2027 from CMS files; 2027 assumes the 1.0 work GPCI floor lapses; CF 32.6286.
- 2027 same-day rule: Medicare FFS only by default (MA by contract), trigger E/M with modifier 25 + 0-day code; add-on treatment and MPPR stacking are open (switches).
- Contracts corrected as a whole contract at T% of Medicare (default), visits only, or a floor (upper bound); Medicaid and 'other' not correctable.
- Goal seek moves only volume and calendar levers; intensity levers are what-ifs.
- Strategy lab, Practice figures (saved via /api/activity/assumptions), Provider sheet. Compliance tiers: staging closures and biopsy return visits are 'audit exposure' (CMS CY2027 rule: scheduling to maximize payment is not appropriate).

Measured on the archive (practice level; shapes the defaults): most biopsied Medicare encounters carry an E/M with modifier 25, so the 2027 same-day rule bites mainly on visit + biopsy days; ASC vs office for Medicare at Newburgh favours only cases closed with a flap or graft, and only with the facility fee. The figures are in the session's scratch notes, not in this public repository.

Open: practice minutes, costs and pay plans to be entered by the owner. The live serving copy was from 2026-11-13 until the daily run was fixed (below).


## Daily run fixed (November 14, 2026)

The Vercel daily run of 2026-11-14 died with its lock written and no status. Cause: time, not memory. Two queries added in
the third review (`detect.py`, the takeback list and the whole-claim payment check) ask per claim whether it has lines or a
later reversal; the compact cloud store had no secondary indexes, so each question scanned a whole table. Replayed on the
live image it ran past 10 minutes, against a 300-second function.

Fix: the compact store keeps two indexes (`store.COMPACT_INDEXES`, 19 MB). Full re-analysis of the live image: 56 s, peak
1.37 GB (load 1.03, detection 1.37, save 1.36). Detection's own memory cut by about 150 MB by sharing repeated per-line
values (no change to any output: every table compared row by row on the live image). `cloud.deadline_guard` stops a
statement at the run budget so a run that cannot finish says so. `tests/test_efficiency.py` fails if any statement the
analysis runs rescans a table per row on a compact store.

Headroom: about 3 KB per line, 13K lines a month; the 2 GB limit is near 640K lines (early 2028). Next lever: a rolling
analysis window, or a 4 GB function (Vercel Pro).


## Calculator review round and the ASC question (November 14, 2026)

- Five-lens review of the calculator and lab found about 66 issues; fixed by three agents (engine, page/model, lab/API),
  then the ASC strategy was rebuilt. A second independent re-check runs before deploy.
- Owner's facts: Mohs (17311-17315) is only ever done and billed in the clinic. Newburgh already closes most Mohs wounds the
  same day in an Indiana ASC (POS 24, the ASC's own location in EMA) on a separate claim under the
  same NPI; the Kentucky offices close in the clinic. Whether the practice receives that ASC's facility fee is unknown (the
  835s are professional only): it decides whether today's routing gains or loses. Asked the owner.
- Verified rules (CPM ch.12 §40.6, Addendum AA, the practice's own WPS remittances): the 50% professional cut applies across
  the clinic and ASC claims, each line ranked at its own setting's amount (grafts and some large flaps flip it onto the
  Mohs first stage); add-ons never cut; the ASC fee is paid in full for a lone ASC procedure, N1 add-ons pay the ASC
  nothing; only physicians may operate in an ASC; later-day closures escape the cut but are the staging pattern CMS says
  it will monitor.
- Exposures surfaced for the owner: modifier 57 on about 45% of Mohs patient-days (25 on about 4%), and E/M-57 on the ASC
  claim on most same-day transfers, largely denied by WPS; the site of the closure follows the office rather than the
  patient. Recommend a coding review.
- Lab ASC strategy: Mohs in clinic, starts from each surgeon's current routing (activity v5 stores the case counts in
  provider_payers.asc_cases), required inputs for the facility-fee share and ASC cost per case, MA cross-claim switch,
  ASCQR, the open 2027 E/M switch, coinsurance shown. Activity v5 also stores Medicare visit counts beside Mohs/biopsies
  and own-read pathology; versions 3-4 stay readable until the next run rebuilds.
- Daily run with activity v5 on the live image: about 61 s, peak 1.40 GB.


## ASC final rule (November 17, 2026)

Asked: build ASCA's "Medicare ASC final rule rate calculator" for 2027 (version 77, set up 2026-11-06; the file the owner
uploaded is dated 2026-11-10) into the Calculator, then: "We already know what payers are paying us - use this to estimate
2027 CMS final rule impact on those payments."

Built (see ARCHITECTURE.md, ASC final rule view):
- `scripts/build_ascfs.py --asca <workbook> --wage 2026:...` reads the workbook's own CMS columns by header (CY 2027 AA, BB,
  DD1; Oct 2026 AA, BB; the 2027 ASC wage index and county crosswalk; Addendum B for the APC) and writes `remitwatch/ascfs.py`
  (unchanged amounts; now with `OFFICE_COUNTY`) and `remitwatch/cms/` (asc_rates.csv: 8,224 codes, both years; asc_counties.csv:
  3,224 places; asc_meta.json). The older CSV route still works.
- `remitwatch/ascrates.py`: the rate lookup, worked as the workbook works it. `calculator.asc_rule` and three owner-only routes:
  `/api/activity/asc_rule`, `/api/activity/asc_rates`, `/api/activity/asc_places`.
- `static/asc_model.js` (pure, node-tested) and `static/asc.js`: the "ASC final rule" view of the Calculator tab.
- `tests/test_asc_rates.py` (9 tests).

What was checked:
- The workbook agrees with what the lab already used: all 205 dermatology codes for 2027 and 202 for October 2026 (indicator,
  rate, discounting) and the offices' wage indexes (Warrick 0.9555, Daviess 0.8650, Henderson rural Kentucky 0.8145 in 2027).
- The generated table matches the workbook's cached Pay_Rates results for every one of its 8,186 codes (indicator, rate,
  copayment, Medicare's part, discounting, comment indicator, APC, New/Revised text). One trap found on the way: '***' marks
  a non-opioid alternative (CAA 2023 sec. 4135) that keeps its copayment; only an exact '**' waives it.
- Local amounts: LibreOffice recalculated the workbook's Calculator sheet for six places (Warrick IN, Henderson KY, San
  Francisco CA, San Juan PR, Guam, the Virgin Islands): 8,186 codes x 12 amounts each, zero differences. LibreOffice 24.2 has
  no XLOOKUP, so the lookup sheet was frozen to its cached values for that check. The harness lived in the session scratchpad.
- The view, in Chromium on an invented store (desktop and phone widths): no console errors from it, no sideways page scroll.

What the 2027 rule does to the dermatology codes (CMS's published figures, no practice data): flaps and full-thickness grafts
(APC 5054) fall 6.4% nationally and 7.2% at Newburgh, where the wage index drops from 0.9727 to 0.9555; the office-based (P3)
repairs and excisions fall a median 6.6% nationally (7.4% at Newburgh); the larger excisions paid as A2 (11604, 11606) about
3.5 to 3.8%; 13132 is flat nationally (+0.1%) and -0.8% at Newburgh; 15100 rises 68% (a higher APC); skin-substitute products
(indicator S2) stay at $127.14 a unit.

Decisions:
- The tables live in `remitwatch/cms/`: `.gitignore` ignores every `data/` folder because that is where PHI lives, and that
  rule was left alone.
- No CPT or CDT descriptions anywhere (the repository is public).
- The lookup reproduces ASCA to the cent (Medicare's part and the copayment wage-adjusted apart); the lab and the view's
  estimate keep `ascfs.asc_amount` (the whole rate adjusted first, as Medicare's pricer does). They can differ by a cent a line.
- The ASC's own remittances are not in the feed, so its fees are priced, never read. Each kind of payer pays the ASC a share of
  Medicare's rate that starts at what that kind pays the practice's physicians against Medicare for the same codes (payer_rates),
  or the lab's ASC card figure where entered; Medicare Advantage and commercial follow Medicare's yearly rates by default,
  Medicaid and other payers do not. Settings last for the visit.
- Counted: same-day Mohs closures and excisions with a repair billed on the ASC's claim (POS 24). Not counted: later-day
  closures, excisions without a repair, anything else done at the ASC; cases billed partly at each site are set apart.
- The view follows the Calculator's window (six months by default), a year at that pace, and covers the whole practice.

Open: the ASC's own 835s, if routed to the same Dropbox folder, would let the view read each payer's real facility payments
instead of pricing them. The practice-wide professional 2027 change by payer is still per clinician (the Calculator's waterfall).
In this sandbox three page tests fail because the network policy blocks cdnjs (Chart.js); they are unrelated to this work.


## ModMed EMA connection, and the owner's direction (November 20, 2026)

Settled, do not raise again: the practice's BAA with Anthropic is signed (November 2026); the owner has practice consent
for EMA (it is the owner's practice); moving the site to AWS for its BAA is acceptable if needed. The owner wants
automation over caution: every claim with evidence appealed, by fax at volume, followed up weekly and escalated until
paid. State such facts once, then build.

Built: `remitwatch/modmed.py` (ModMed's ONC-certified FHIR R4 API: SMART Backend Services sign-in with an ES384/RS384
key, or a client secret plus x-api-key; discovery; search with fallbacks; Bulk FHIR export for an export-only app; the
claim-to-note matcher), routes `/api/appeals/from_ema`, `/api/appeals/ema_queue`, `/api/modmed/test`,
`/.well-known/jwks.json`, the drawer's "Get the note from EMA and build the packet", the Worklist's "Build packets from
EMA (next 10)" (on "Appeal with the visit note"), the /setup panel with "Test the ModMed connection", CLI `modmed-key`,
`modmed-check`, `prepare-appeals`. 18 tests against a stand-in ModMed (`tests/fake_modmed.py`); the UI flow was driven in
Chromium on an invented store (batch built the packet; drawer built it, offered the day's other note, switched).

Not verified (no credentials, and this sandbox's network blocks ModMed's sites): ModMed's real behaviour. From search
summaries of ModMed's own pages: production token endpoint https://sso.ema.md/auth/realms/fhir/protocol/openid-connect/token
(Keycloak), FHIR base https://fhirmp.mmi.prod.fhir.ema-api.com/fhir/r4, Bulk FHIR apps use private_key_jwt (ES384 in
their July 2024 document), the practice consents in EMA Admin, Manage Bulk FHIR, the API is free (support may cost);
one ModMed page instead describes client_secret plus an x-api-key, so both are supported. Unknown until connected:
whether a Bulk FHIR app may search (else exports are used), the assertion audience ModMed wants (token URL, then FHIR
base), how notes are attached (Binary, inline, PDF or HTML), whether unsigned notes are visible (they are never used for
appeals). The /setup test reports each step.

Next, asked for by the owner:
1. Fax: a RemitWatch fax number (a HIPAA fax API service with a BAA) that sends appeal packets and receives payer
   letters; incoming faxes read and matched to the claim and appeal; a weekly follow-up on everything sent and not yet
   paid or decided, escalating level by level (Medicare: redetermination, then QIC reconsideration; commercial: first
   and second level, external review, state insurance department prompt-pay complaints).
2. A pre-billing documentation check: RemitWatch learns each payer's rules from denials, publishes per payer and code the
   elements a note must show, the EMA admin builds them into EMA templates as required fields (outside software cannot
   edit EMA's templates or block signing), and RemitWatch checks each signed note before its claim goes out and holds the
   ones missing something. It prompts the provider to document what was done, or to change the code; it never writes
   clinical text (padded notes are what payers' auditors claw back). Whether it can run before signing depends on
   whether ModMed's API exposes unsigned notes.

## Appeals by fax, follow-ups and suggested templates (November 20, 2026)

The owner asked: "select all, appeal" on whatever is appealable, with the note and its justification pulled from EMA
into the fax; a RemitWatch fax number that receives faxes, tracks what comes in and follows up every week on what has
not closed, escalating until paid; and suggested templates for denials lost because the note was not complete enough.

Built: `remitwatch/fax.py` (SRFax adapter, cover sheet, follow-up letters, `followups`, `classify`, `match_inbound`),
`remitwatch/lessons.py` (lessons by code, the elements each kind of note must carry, Claude-written EMA templates),
`notes.build_letter_only` and `notes.lesson`, routes `/api/appeals/send`, `/api/appeals/appealable`, `/api/faxes*`,
`/api/lessons*`, `/api/cron/faxes` (daily in `vercel.json`), journal kinds fax, payer_fax, lesson, event; the Worklist's
"Appeal by fax" (ticked items) and "Appeal everything appealable", the Faxes tab, the item's faxes and "Appeal by fax"
in its panel, "Suggested templates for next time" on Bigger wins, the /setup fax panel, CLI `send-appeals` and
`fax-cycle`. Letters now use `clinical` paragraphs for bundled procedures and for the medical-necessity, level, frequency
and whole-claim denials, and give the SRFax number as the practice's fax so answers come back to it. 17 tests in
`tests/test_fax.py` (fake line, fake SRFax web service, one serverless run through the journal); the flow was driven in
Chromium on an invented store (ticked, held for a number, number typed, faxed, the payer's answer read and matched, the
next level queued, the template written).

Not done for the owner, on purpose: signing up for SRFax (it takes a card and a business associate agreement signed by
the practice), and typing payers' fax numbers (each must come from the payer's own papers: a wrong number with a
patient's record on it is a breach). Not verified: SRFax's real answers (this sandbox's network blocks srfax.com; the
adapter follows its published web-service contract: POST action, access_id, access_pwd, JSON {Status, Result}).

Holds that stop a fax, by design: the item is not settled by a letter (fix, auth, check kinds); window closed; practice
details missing; no fax line; no saved payer number; EMA not connected or no signed note or several notes that day;
Claude's review says do not appeal or correct and resubmit (counted as a lesson); a bracketed blank left in the letter.
Two downcode kinds rest on inference (DOWNCODE_CHARGE, and DOWNCODE_VS_BILLED when the higher code comes from EMA's charge
rather than the 837 claim file): they are held ("check_code") until a person confirms in EMA that the higher level went
out, then sent with one click ("It went out as billed: fax it"). `letter_blanks` catches prompts of any length (eight
template prompts are over 80 characters) and ignores the scrub's placeholders ([DATE], [REDACTED]) in quoted paragraphs.

## Keeping the lists current: TriZetto direct, EMA's payments, hide rules (November 20, 2026)

The owner reported that the practice manager found every item she checked had been paid, some after October 9 (the
newest remittance in Dropbox: the TriZetto files stopped being copied there), and asked for the fullest ModMed
integration, a TriZetto integration instead of Dropbox, and (from the biller) filters, e.g. modifier 57 on visits
for payers known not to pay it.

Built:
- `remitwatch/trizetto.py`: read-only SFTP pull of TriZetto's remittance files (default host sftp.gatewayedi.com, from a
  vendor's guide; TriZetto writes remits every 3 to 4 hours when Auto Generate Remittances is on), in both cycles, with a
  /setup check. Not verified against TriZetto itself (no account here; this sandbox's network blocks it).
- What EMA has posted as paid now closes a denial or bundled visit (was a hint): `detect.EMA_CLOSES`, reversible,
  `REMITWATCH_EMA_CLOSES=0` restores the hint. Two tests that pinned the old rule were changed on purpose.
- Opening the dashboard starts a run when none has looked for files in 3 hours (`/api/sync/freshen`).
- Appeal by fax holds every item while the newest remittance is over 14 days old (`stale`), "Fax it anyway" overrides.
- Hide rules by payer and reason (`hide_rules`, journal kind `hide_rule`): open untouched items go to Let go with the
  note (event kind `hidden`, not counted as work done), new ones after each analysis, "Show again" reopens them.

ModMed, what exists (search summaries, not verified with ModMed): the certified FHIR API (free; clinical: built); the
proprietary synapSYS API (partner-gated, paid): production https://mmapi.ema-api.com/ema-prod/firm/{firm prefix}/ema/fhir/v2/,
token at .../ema/ws/oauth2/grant with an x-api-key; resources include Patient, Appointment, ChargeItem (with a
financialTransaction extension "designed to replicate HL7 DFT"), Account (outstanding balances); no documented claim,
EOB or payment resource (a 2020 spec listed PaymentReconciliation). The EHI population export (support case, pipe-
delimited CSV per table, possibly a fee) has every PM financial table (payments posted, payer adjustments with CARC/RARC,
ERA received, claim and claim log). Not built: a reader for the proprietary API's financial data, because its payment
fields are not documented; ask ModMed which financial resources a synapSYS key can read before building it.

## The manual ModMed workflow: the Upload page (November 21, 2026)

The owner's assistant (running the AWS move; AWS account live, BAA signed, cutting over to the new domain) asked for
a manual workflow while ModMed's Bulk FHIR app and synapSYS application are pending: what a person can export from EMA by
hand, an upload page behind the login landing in the same pipeline and tables, idempotent, a plain summary per upload,
an in-app guide, files kept under /data, tests, Vercel unbroken.

What EMA gives by hand (ModMed's own report documentation is behind its customer login; nothing public names the menu
paths, so the guide names the reports the practice already saves to Dropbox): the three report families the code reads
("Encounter and Charge Lines" full layout, "ERA and Payment Line Adjustments", "Claim and Claim Status" with Patient ID),
visit notes printed or saved as PDF, and ERA 835 files from TriZetto's portal. The owner promised example ModMed
reports: check `ema_exports.header_row`, the totals/footer rule (`_row_kind`) and `uploads.WANT` against them, and make
any test fixtures from their column layout only (made-up rows; never the real files).

Built (server only; Vercel answers 409 and the page says so; `/api/meta` has `uploads`):
- `remitwatch/uploads.py`, `static/upload.html` (`/upload`), header link "Upload from EMA". Exports and remittance files
  are queued and read by `pipeline.run_cycle` with `dropbox_sync.ingest_new_files` (the Dropbox loader); a visit note is
  matched to its visit (patient name + date of service from its text; EMA patient ID to tell two patients apart; a person
  picks otherwise) and offered to `modmed.find_note` as `UploadSource`; `api._note_lookup` checks uploaded notes before
  EMA's API for from_ema, send and ema_queue?ready=1. Notes attached in an item's drawer are kept the same way.
- `ema_exports`: CSV/TSV/pipe exports typed as a spreadsheet would (same fingerprints as the .xlsx), the column names
  found by known names (a report's title lines above them), blank/totals/footer lines left out and counted.
- Behaviour change on purpose: on a server with no ModMed connection, from_ema answers not_found pointing to the Upload
  page instead of 503 (test_modmed updated).
- Caddy: 260 MB on /api/uploads only. `.gitignore`: uploads/, *.csv, *.tsv (cms/ kept).
- Tests: `tests/test_uploads.py` (12): Dropbox route vs upload route give the same store and pages; FHIR note vs uploaded
  note give the same review text, packet and fax; the same file twice leaves every table unchanged; CSV == XLSX.

## Auto-deploy on the AWS server, and standing items (November 21, 2026)

The owner's assistant: the migration is done (the new domain live on AWS, compare-cloud zero differences, Dropbox webhook re-pointed).
Built at the owner's request: `deploy/auto-deploy.sh` + `deploy/systemd/remitwatch-deploy.{service,timer}` +
`deploy/install-auto-deploy.sh`: every 5 minutes as root, fetch main; docs-only diffs are checked out without a rebuild;
otherwise build first and `up -d` only after a good build. Log: /var/log/remitwatch-deploy.log (time, from, to, result,
detail); marker /var/lib/remitwatch-deploy/deployed; builds/ keeps the last 30 build outputs. configure.sh offers it and
holds the deploy lock; CloudFormation first boot runs `install-auto-deploy.sh --mark-current`. As changed by the review
fixes (November 22; docs/SERVER_RUNBOOK.md, "Automatic deploys", is the reference):
- The timer runs a copy the installer puts in /usr/local/lib/remitwatch, never the checkout's script. A change to the deploy
  script, its installer or the timer's files takes effect only after a person runs `install-auto-deploy.sh --update`.
- No swap while a data cycle, a fax run or a backup is going (it waits up to 5 minutes, then puts everything back and a
  later check tries again); a stopped app is not deployed; hand-changed tracked files, or a commit that would overwrite
  an untracked file, stop it.
- Health is checked in the app and through Caddy (HTTPS on the server's own port 443), and `caddy validate` runs before the
  swap. A failed swap rolls back to the images and files that ran before, and holds the commit.
- Failures go to `ALERT_WEBHOOK_URL`; old images, build cache and build logs are pruned. Nightly Amazon Linux updates
  (08:40 to 09:00 UTC, a reboot only when needed) come with the current template; on an older server a person runs the
  runbook's "System updates" block once.
Switch it on (it notes the commit running first, so a failed first deploy can go back to it):
`sudo bash -c 'cd /opt/remitwatch && mkdir -p /var/lib/remitwatch-deploy && git rev-parse HEAD > /var/lib/remitwatch-deploy/deployed && git pull --ff-only && bash deploy/install-auto-deploy.sh'`.
From then on every push to main deploys itself to the live site.

STANDING ITEM, to remind the owner in every reply until done: the sample AR report (and a collections report) from the
practice, for the AR reconciliation (every open claim, why, next step) and write-offs checked against what the payer said.
Next builds asked by the owner: (1) "written off but still workable" (findings whose disputed money EMA shows written off or
moved to the patient, still inside their window) and (2) "open in EMA, no answer from the payer" (claims EMA shows open
with no remittance, past the payer's answer time and before its filing limit; rejected-before-the-payer claims). Plus an
exact list for the practice's admin of what to request from TriZetto (SFTP access, auto-generated remittances, ERA
enrollment gaps, rejection reports).

## Builds 1 and 2, the written TriZetto request, and the feed's sign-in safeguards (November 21, 2026)

Built and reviewed in four adversarial rounds (each round's confirmed findings fixed and re-checked with the reviewers' own
probes; the reports and probes were kept in the session's scratchpad):
- Build 1, "Written off in EMA, still workable" (`detect.written_off_of`, `findings.written_off_cents/written_off_on`, the
  Worklist filter `handling=written_off`, Today's step "Work what EMA wrote off"). Counts only the payer's own reasons for not
  paying, written off or moved on; routine contractual posting (IGNORE_CARCS) and PR are left out unless the reason is the
  item's own (CO-59 on MPPR_EXCESS); deduplicated, netted in the direction EMA posts write-offs, capped at the shortfall.
- Build 2, "Claims the payer never answered" (`Detector.run_ema_open_claims`, `_emit_open_claim`; NO_ANSWER under "Chase the
  payer", REJECTED_PRE_PAYER under "Fix and resubmit"). Principle after round three: when in doubt a claim stays listed; a
  visit leaves a claim only for a payment still standing on its own line under another bill, or when the same visit is
  chased under a newer bill. Never hidden for a payer (`actions.NEVER_HIDDEN`). Notes follow only to the claim's own first
  remittance or the bill's claim sent again to the same payer family (`Detector.save`). Status words are matched by words
  (EMA_REJECTED / EMA_DENIED / EMA_SETTLED / EMA_GAVE_UP / EMA_NOT_SENT): check them against the practice's sample reports.
- TriZetto feed (`remitwatch/trizetto.py`): a refused password is not tried again for 24 h (two unclear sign-ins in a row:
  6 h), kept on Vercel too and ended by a passing setup test; fingerprints may be a list (SHA256 or MD5); the data checks
  warn 20 days before the password expires (`TRIZETTO_SFTP_PASSWORD_SET`, `TRIZETTO_SFTP_PASSWORD_DAYS`).
- `docs/TRIZETTO_REQUEST.md` is now the email the owner sends the TriZetto administrator: one written request inside it
  (portal Contact Us, or physiciansupport@cognizant.com), rules that protect ModMed's login, settings and files, and a form
  back. The owner fills the four OWNER brackets (fee limits, name and email for an order form) before sending.

Still open: the sample AR report and collections report (STANDING ITEM above); EMA's export layouts and status words to
confirm against them; TriZetto's answers (login, folders, fingerprints, password lifetime) for configure.sh.

## Review fixes (November 22, 2026)

An independent review of the 25 commits before b3c05a5 found 175 problems. Two waves of fixes followed, one owner per set
of files, each fix with a test on invented data. The docs now describe the code as it is; what a later session must know:

- Faxes: one site sends (`REMITWATCH_FAX_SENDER`: `server`, the default; `serverless`; `none` pauses). Fax runs hold a lock
  (`fax:lock`), each send is written down before it goes, and a send cut off is checked against SRFax's outbox. Payer
  numbers take the owner's password where one is set, keep their history, and a replaced number waits for Confirm before
  retries and follow-ups use it. A payer's fax is tied by itself only on a number that names the claim and only from a
  number known for that payer. Reviews with doubts (`review_caution`) and unchecked quotes (`quotes`) are never faxed by
  themselves.
- The server is closed without `REMITWATCH_PASSWORD`, as Vercel is; `REMITWATCH_ALLOW_OPEN=1` is for a developer's own
  machine only. A short password already in use keeps working on the server, with a warning.
- TriZetto: only the server reads it (`TRIZETTO_SFTP_SERVERLESS` is off by default); the /setup test keeps to the refusal
  hold and has no "try anyway"; requests to TriZetto go in writing; the Site ID's password is never touched and remittances
  are never downloaded in the portal.
- Visit notes go into an appeal by themselves only when two of the claim's identifiers agree (EMA's patient ID or the
  record number, with the full name). The member ID is not used.
- Deploys: the timer runs an installed copy (`--update` to change it), waits for every run's lock, checks health through
  Caddy and rolls back; nightly system updates; `/api/health` names the commit on both sites. The runbook's restore removes
  the old `-wal` and `-shm` files, `.env` changes take `docker compose up -d`, and every server command starts with `sudo`.
- `import-cloud` stops while the Vercel site's journal still waits for items (`--drop-waiting` moves without them).
  Uploads: 240 MB per upload, 60 MB per EMA export. The ASC tables are generated from CMS's own CSVs and checked against them.
- `tests/test_docs.py` holds the docs to the code (the settings lists of both hosts, the commands, the limits, the restore
  run on a store with a stale `-wal`) and checks the public-repo rules.
- The sample A/R and production reports arrived (the STANDING ITEM above). Their readers (`remitwatch/ema_reports.py`,
  `remitwatch/ema_ledger.py`) were being built in the same round and were not yet part of the cycle.

Owner decisions still open:

- Git history still holds the TriZetto Site ID and the practice's tax ID, and older commits hold names the current files no
  longer carry. Removing them means rewriting the public history (a force push to main). That is the owner's decision.
- The default dashboard user name is the practice's initials. Changing it changes the login of every site that does not
  set `REMITWATCH_USER`, so each live site's settings come first.
- Protecting main with a required review also makes the changes a Claude session pushes wait for an approval.
- Package versions are pinned (requirements.txt names every library at one exact version, since 5 Dec 2026): both
  sites run the same libraries, and a version moves only when that file changes.

## Release of the review fixes, and what the EMA wiring still needs (November 22, 2026, evening)

- Vercel's runtime reports Python 3.12.16 with SQLite 3.40.0 (`/api/health`, `runtime`). AWS and CI run Python 3.12 with
  SQLite 3.45.1. The suite now runs under four interpreters before a release: Python 3.13 with SQLite 3.53, the newest
  libraries, Python 3.12 with SQLite 3.45.1, and a standalone Python 3.11.1 build that carries SQLite 3.40.0 (it has no
  `Connection.serialize`, so only the tests that serialize a store image cannot run there). SQLite 3.45 and older cannot
  name the outer table inside a correlated subquery's `ORDER BY`; `ema_ledger._marks` compares inside a derived table instead.
  No SQL newer than 3.40 is used (`unhex`, `concat`, `string_agg`, `jsonb_*`, an `ORDER BY` inside an aggregate).
- Fixture workbooks are byte-stable (`tests/ema_fixtures.py`, `FIXED_SAVE_TIME`): openpyxl stamps every save with the
  clock, so two tests that wrote the same rows a second apart used to fail about one run in three.
- `remitwatch/ema_reports.py`, `ema_ledger.py` and `ema_checks.py` are in the tree, tested, and not yet part of the
  cycle. Until the wiring lands, the Dropbox sync downloads no `.csv` file and leaves the A/R workbooks unread and
  unrecorded; the Dropbox cursor moves past all four report files, so the wiring has to look for them again.
- Three reviews of the modules (correctness, safety, scale on the real files in both modes) found problems to fix before
  the wiring: a date that cannot be real must not empty the posting ledger, the ledger must stay inside Vercel's 512 MB
  `/tmp`, and the dashboard's routes must read the figures the run stored instead of recomputing them from the
  dashboard's copy. Measured on Vercel's limits: an apply run peaks at about 1.33 GB of 2.28 GB.
