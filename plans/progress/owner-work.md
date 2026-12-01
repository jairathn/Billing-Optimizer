# Unit owner-work: the owner's work out of the billers' ranking and money (progress)

Branch `wip/owner-work` (base 52cf5eb), worktree `$S/fx/owner`. Private measure folder `$S/fx/owner_measure` (mode 700; the
store copies are deleted after each run). Invented data only in the tests. Not pushed.

Commits: 15cb8e1 and 9bdde6c (the failing tests), 1540959 (the fix, the docs, plans/tools/owner_measure.py), 9da5998 (the
existing tests the rule changed, each keeping what it guards), 8ec27fb (this file). Mend 1 (the checker's finding, see
"Mend 1" below): bba3cac (the failing test), 57e73ce (the fix, docs/OPERATIONS.md), 3bfc6df (the test reads Today's strip
and the server's own pages too, and a loss in the week being read), 14ace0b (this file and
plans/tools/owner_hosts_measure.py). A usage limit stopped that run while the newest libraries ran; the next run kept all
four commits, checked them again on the branch head and finished the four environments ("Mend 1, finished" below), then
this file.

## The problem (measured on main's run of the private copy, 2026-11-24 data, read 2026-12-01)

Items of category 'contract' (CONTRACT_RATE_GAP, MA_BELOW_MEDICARE, MPPR_POLICY, CHARGE_BELOW_RATE, PROVIDER_RATE_GAP,
EMA_DENIAL_AS_CONTRACTUAL) carry their full dollars as their value. Each such payer pays its contracted fee on 97 to 99%
of lines: no biller can appeal them. With FEE_SKIM and the two rate patterns they were 473 items, $973,761 of Work now's
$1,818,101 (54%), and 24 of the 25 rows first in Work now ranked by value. The app kept only the two rate patterns
(SECOND_RATE, OLD_FEE_SCHEDULE) out of the billers' ranking (change 19), on the Worklist only, and still counted them in
every biller's figure.

## Decisions

- **One definition**: `detect.OWNER_WORK_SIGNALS` = the two rate patterns + every 'contract' signal + FEE_SKIM, beside
  `PATTERN_SIGNALS`. `OWNER_WORK_SQL`, `owner_work_sql(alias)`, `owner_open_sql(alias)`, `OWNER_OPEN_STATES` (work_now,
  waiting) and `OWNER_WORK_WORDS` ("Contract questions for the owner") sit beside it. tests/test_owner_work.py scans
  detect.py and ema_checks.py for every signal emitted in the 'contract' category and README's table, and compares the
  list with the owner's rule as the test states it. The pages keep no list: each row from /api/findings carries
  `owner_work`. detect.py and ema_checks.py are rule files: the first run after the release re-analyses once (no item
  changes; the stored untouched-work figure and the blind spot follow the new rule).
- **FEE_SKIM is in**: a payment vendor's fees are the owner's decision about a vendor (said in the code comment). No
  decision of the owner's in plans/HANDOFF.md or plans/owner_notes_2026-11-26.md says otherwise (searched: FEE_SKIM,
  Zelis, fees, vendor, opt out, PLB). TAKEBACK and REMIT_NOT_POSTED stay a biller's work.
- **The Worklist lists every item of the owner's work**, whatever its category, after the claims: `_filters` takes the
  category 'owner'; `api.WORKLIST_CATEGORIES` = the four claim pages + 'owner' (desk.js and today.js MONEY_CATS,
  api_ema.MONEY_CATS). Contracts = 'underpayment,owner'. Before, the contract items were on no Work page (only on Results'
  Work now list, ranked first by dollars).
- **The owner's line** ("Contract questions for the owner: N, $X") = the owner's open questions: the owner's work in Work
  now or Waiting, any category, by its dollars short as stored (as Work now counted it). Today (api.brief owner_work,
  api_ema.today owner), the Work pages (desk tiles.owner), the Overview and Progress count it with the Worklist's own
  filter (`api._owner_work_figure`, OWNER_GO: the list it opens); Results, the scoreboard and the weekly email read it
  from the stored states (`results.owner_work_figure`, live key `owner_work`). With no person's status newer than the
  run they are the same set (tested on both hosts).
- **Open states and closed states**: Work now, Waiting, the plan, follow-ups and the money still appealable count the
  billers' items only; on Results' items by state a closed state (done, accepted, expired, can't be checked) keeps every
  item, so each item is in exactly one tile there. The Work pages and Today's state counts are the billers' throughout.
- **Lost to deadlines**: the owner's work whose windows closed moves from Lost to `owner_lost` (year_figures), said on the
  owner's line ("Since Jan 1, 2026, $X of their money passed its filing windows"). results.VERSION 2 -> 3: a week frozen
  before says it was frozen under earlier rules (its Lost kept the owner's losses), never that money moved.
- **The deadline alert** counts the billers' money and names the owner's claims reaching their windows apart; it is
  raised for the owner's part alone too (a routine lower rate due this month never goes silent).
- **Not changed**: Recovered (decision 1 of 29 Nov), the lost-ahead logic (paused), states and story (an owner's item
  keeps its own next step and route), the fax and bulk-appeal rules, "Sent or paid this week", the Overview's leakage
  breakdowns (by category, payer, month, signal: the contract category is its own there), given up without a decision
  (rule 2: every write-off without a decision is counted; on the private copy none of it is the owner's work), the
  Explorer's analysis columns, the Vercel status notes' "open items on the lists" (cloud.open_items: every open item is
  unchecked, the owner's too), the run's self-audit.

## Every place that ranks or totals items, and what it does now

| Place | Now |
|---|---|
| api.findings (every list) | owner_last puts the owner's work last in every order; rows carry owner_work; `work` {n, cents} (the count line) and `owner_work` {n, cents} add up to total and shortfall_cents; payer_money ranks payers by the billers' money and its groups count the billers' items; `owner=only/out` |
| api.findings.csv (worklist view) | the owner's work after the claims, its kind "For the owner"; `owner` filter (the page passes it) |
| api._bucket, _desk_kinds, /api/desk, badges | the billers' items (owner='out' by default); tiles.owner = the owner's open questions; on the owner's own list the kinds are the owner's |
| /api/worklist/counts | the billers' items unless owner=only/all (the page passes the owner's list's own) |
| api.brief: badges, _todo_soon, written-off and never-answered steps | the billers'; owner_work line |
| api.summary (Overview) | Due in 30 days and the appealable/correctable money leave the owner's work out (no pattern windows); owner_work figure |
| api.progress | open, being worked, Window open/closed and the payers' open and still-appealable money the billers'; owner_work figure |
| api.breakdown (Who and what) | Still appealable leaves the owner's work out |
| api.payers | Open $ the billers'; owner_cents its own column |
| api_ema.today, count, blind spot | states the billers' (Worklist scope incl. 'owner', owner 'out'); owner line; the blind spot's Work now is the tile's |
| insights.work, batches, to_decide, missed, follow_ups, data check on unconfirmed windows | the billers' only |
| ema_checks.unworked / unworked_sql (the run's untouched work, the email's line) | the billers' only |
| report.build_report (weekly email) | by status (open statuses), due in 45 days, appealable by payer, correctable, EMA's automatic write-offs: the billers'; one "For the owner" section |
| alerts.deadline_rule | the billers' money; the owner's routine-rate claims closing then named apart, once (detail owner_work); raised for them alone too |
| results.live_sql/live_figures, list_entries | Work now, Waiting, at risk: the billers'; owner_work live key and list |
| results.year_figures, scoreboard, email_lines, year_lines | lost: the billers'; owner_lost apart (owner_lost:since list); scoreboard owner_work line; YEAR_BASIS words. An item is told the owner's by its signal on the findings, else as the run stored it with its figures (year_parts' lost_signals), else in the gone map stored with the lists: never by the registry, which the dashboard's copy does not hold (mend 1) |
| selfcheck.blindness | items to work: the billers' (the Work now tile beside it) |
| desk.js | every Work page asks owner_last=1; "For the owner" segment and group line; count line = the billers' part; rows marked by owner_work; the reason chips and the export follow the owner's own list; the state menu names it |
| today.js, results.js, features.js, index.html | Today's owner line; Results' owner line and tile; Progress and Overview figures; the payers table's owner column |

## Tests

New (tests/test_owner_work.py, 11 tests, the eleventh from mend 1; tests/owner_work_page.js draws the pages from the
server's answers):
- the definition holds every contract signal the code emits, the patterns and FEE_SKIM, no biller's signal, and equals
  the owner's rule as stated; desk.js has no list of its own;
- the Worklist (both hosts) with a contract question worth more than every claim, a routine lower rate due in 5 days and
  a vendor's fees: every claim first in all seven orders; work and owner_work add up to the list; payer groups the
  billers'; the owner's own list; Contracts lists its claim first;
- every list naming the contract category (every money category by name, the Worklist, Contracts) in every order: the
  first row a claim, the contract question listed after every claim (on 52cf5eb: CONTRACT_RATE_GAP first, FEE_SKIM third);
- the Work pages' counts, Today's strip and plan, the badges and batches (both hosts): the billers'; the owner's line one
  figure, equal on the desk, Today and the brief, and its list holds exactly it;
- the Overview's due in 30 days, Progress's open and window open, the payers' open dollars (both hosts): the billers'
  (on 52cf5eb due in 30 days was 3 items $4,215 with the routine lower rate's $3,000); the owner's figure on each;
- the weekly email (file store and compact image): to do, due, appealable by payer, lost, EMA's untouched work and
  automatic write-offs the billers'; the owner's line once with what its windows took;
- Results (both store kinds): Work now, Waiting, at risk, lost the billers' and each list equals its figure; closed
  states keep every item; the owner's list and what its windows took; the scoreboard's owner line; the email lines;
- the owner's loss on an item no longer listed (mend 1, 4 cases): the server's pages, the compact image and the dashboard's
  copy of each put it on the owner's line, never in the billers' Lost to deadlines, on Results, its lists, the week's row
  and Today's strip, and the weekly email says it once on the owner's line;
- the deadline alert counts the billers' money and names the owner's apart; with no biller's appeal due it is raised for
  the owner's claims alone, said as the owner's;
- the pages (node): the Worklist asks owner_last=1 with the 'owner' scope, every claim first, one "For the owner" line,
  owner badges and segment, the billers' Work now; Today's owner line once, opening the owner's own list; Results' owner
  line under the four figures and its own tile.
The first ten fail on 52cf5eb, each for its reason. Broken on purpose (21 breaks, `$S/fx/owner_tools/breaks.py`, in a
separate worktree at the same commit): every break fails its guarding test, and the tree was restored exactly each time.
The eleventh: see "Mend 1".

Existing tests changed because the rule changed (commit 9da5998, each keeping what it guards): test_desk (3),
test_insights, test_skin_label, test_features (owner_work is a yes/no key), test_plan_rates (2, 3 cases),
test_rate_reviews_expire_past_every_window (2, 6 cases), test_scoreboard_year (1, 2 cases), test_review_rates D1 and D2,
review3/test_r3_views (2), review6/test_r6_cov_brief_pattern_windows.

Runs on 9da5998: see "Runs" below; node calc_model_check 79/79 true, lab_review_check 143/143 true.

## Measured on the private copy (main's run, aggregates only; plans/tools/owner_measure.py, base 52cf5eb vs 9da5998)

| Figure | Before | After |
|---|---|---|
| Work now of every category, first 25 by value (the trial's ranking) | 19 CONTRACT_RATE_GAP, 5 MA_BELOW_MEDICARE, 1 claim | 25 billers' items (10 DENIED_MEDICAL_NECESSITY, 7 NO_ANSWER, 5 REMIT_NOT_POSTED, 3 others); the 473 owner's after them |
| Results' Work now list, first 25 by dollars | 13 CONTRACT_RATE_GAP, 1 MA_BELOW_MEDICARE, 11 claims | 25 billers' items |
| Contracts page, first 25 by value | 20 UNDERPAID_VS_OWN_RATE, 5 SECOND_RATE (rows 1, 2, 3, 6, 25) | 25 UNDERPAID_VS_OWN_RATE |
| Worklist, Work now, first 25 (value, shortfall, deadline, by payer) | 25 claims each (contract items were not on it) | the same 25 claims each |
| Worklist count line (Work now) | 3,580 items, $773,448 (30 rate patterns, $4,935, among them) | 3,550 items, $768,512; "For the owner" 473, $973,761 after the claims |
| Today's strip, Work now / closes in 7 days | 3,580 $773,448 / 70 $6,331 | 3,550 $768,512 / 67 $6,296; owner's line 473, $973,761 |
| Today's plan (inside a window) | 3,375 $399,715; 7 days 70 $6,331; 30 days 368 $268,249 | 3,346 $396,615; 67 $6,296; 361 $268,086 |
| Badge, Contracts | 9, $264 | 6, $229 |
| Missed in the last 30 days | 312, $33,592 | 302, $33,371 |
| Overview: due in 30 days / appealable | 138 $12,001 / 3,935 $746,793 | 131 $11,838 / 3,934 $746,655; owner's 473 $973,761 |
| Progress: To do / window open | 8,569 $1,432,410 / 3,375 $399,715 | 8,539 $1,427,474 / 3,346 $396,615; owner's 473 $973,761 |
| Payers' open $ (sum) | $2,519,620 | $1,488,117, owner's column $1,031,504 (status open, any state) |
| Results: Work now / Waiting | 4,133 $1,773,772 / 144 $17,482 | 3,660 $800,012 / 144 $17,482; owner's tile 473 $973,761 |
| At risk in 14 days | 212, $252,084 | 211, $252,043 |
| Lost to deadlines since Jan 1 | $250,202 on 1,678 items | $224,005 on 1,307; owner's $26,197 on 371 |
| Deadline alert (30 days) | 226, $251,335 | 219, $251,172; owner's 7 reviews, $163 |
| Email: to do / due in 45 days / appealable by payer | 8,569 $1,432,410 / 308 / 2,946 $347,723 | 8,539 $1,427,474 / 301 / 2,917 $344,621; owner's line once |
| Email: untouched work (as the next analysis stores it) / EMA's automatic write-offs | 3,406 $401,681 / 757 $77,797 | 3,376 $396,746 / 757 $77,797 |
| Recovered, given up without a decision, Done, Expired states | unchanged | unchanged |

## Mend 1: the owner's loss on an item no longer listed, on both hosts (the checker's finding, 1 Dec 2026)

**What was wrong.** Once the rules stop finding an owner's item whose loss the Results registry counted (gone from the
findings; the registry, results_items, keeps it and its loss), the server and the serverless pages gave different Lost
to deadlines and owner's lines. results._owner_ids looked up the signal of an item no longer listed in the registry,
which the dashboard's copy the serverless pages read does not hold (not in cloud.SERVING_TABLES; cloud.empty_serving does
not make it). So on Vercel such a loss stayed in the billers' Lost to deadlines (its lists, the week rows, Today's strip)
and was missing from the owner's line, while the server's pages and the weekly email (built from the full store or
image) moved it. The checker's example: a vendor's fees and a takeback, $90 each, lost, then the fees no longer listed:
the server said $90 lost and $90 on the owner's line, the copy $180 and $0 (52cf5eb said $180 on both hosts).

**Fix (57e73ce, results.py).** The run keeps, with its figures, the signal of every item whose loss it counted
(year_parts' lost_signals: the findings' own, else the gone map compute builds from the registry). _owner_ids reads only
what both hosts hold: the findings, those stored signals, and, for figures the build before stored without them, the gone
map stored with the lists (meta results:lists, which the copy holds). Never the registry. Each dollar still moves once,
from Lost to the owner's line. docs/OPERATIONS.md says both sites tell the owner's losses the same way. Checked for the
rest of the branch: the only table its own SQL reads is findings (held whole by the copy), and the stored figures and
lists travel in the copy's meta, so the registry read was the one host-specific read on the owner's figures.

**Test** (tests/test_owner_work.py::test_the_owners_loss_on_an_item_no_longer_listed_is_the_owners_on_every_host;
bba3cac, made stronger in 3bfc6df). Invented data (tests/test_results.py's 835 denials): a takeback and a payment
vendor's fees, $90 each, expire in Work now and a run counts each lost; then the rules stop finding the fees. Read on the
server's pages (its routes over the file store), on the compact image (its figures, Today's week as api._score_week reads
it, its weekly email) and on the dashboard's copy of each (the same routes, serverless): Lost to deadlines, the owner's
line, the lists lost:since and owner_lost:since, the row of the loss's week, Today's strip (/api/brief score_week) and
the email's lines. Four cases: this build's figures; the build before's (no lost_signals); the run before's figures (the
run that stopped finding the item had no time left for them, as a serverless run that analysed leaves them; its registry
still lists the item); and a loss in the week the pages are read (Today's strip shows it).

With the code before the fix (bba3cac's results.py put back, then restored exactly) all four cases fail because the
copies disagree with the server: $180 lost on 2 items and $0 on the owner's line; the frozen week reads as moved ($180
now beside the $90 frozen); in the week being read, Today's strip on both copies says $180 lost this week where the
server's says $90. With the fix every host says $90 lost (the takeback) and $90 on the owner's line, and the email says
the owner's $90 once.

Broken on purpose (`$S/fx/owner_mend2/breaks.py`: one break at a time, the guarding tests run, `git checkout` and
`git diff --quiet` after each; every break fails, the tree restored exactly each time):

| Break | Fails |
|---|---|
| B1 the registry lookup back (the code before) | all 4 cases |
| B2 the stored signals ignored | no refresh since |
| B3 no fallback to the gone map | the build before's figures |
| B4 the run stores no signals | this build (both weeks), no refresh since |
| B5 compute passes no gone map | this build (both weeks) |
| B6 year_figures passes no signals | no refresh since |
| B7 the run reads no findings for the signals | this build (both weeks), no refresh since |
| B8 _owner_ids reads no findings | test_results_and_the_scoreboard_leave_the_owners_work_out_and_give_it_one_line |

**Measured on the private copy** (main's run of 2026-11-24, aggregates only, read 2026-12-01 with 3bfc6df's code;
plans/tools/owner_hosts_measure.py; the copies deleted after). After a Results refresh as the server's cycle does it
(6.3 s, no errors), the server's store (its pages and the weekly email) beside the dashboard's copy a run makes
(cloud.build_serving, no registry in it):

| Figure | Server's store | Dashboard's copy |
|---|---|---|
| Lost to deadlines since Jan 1 (and its list, and the week rows) | $224,005 on 1,307 | $224,005 on 1,307 |
| Owner's line: open / what its windows took | 473 $973,761 / $26,197 on 371 | the same |
| At risk in 14 days / given up without a decision | 211 $252,043 / 1,311 $192,853 | the same |
| Weeks read as moved since frozen | 0 | 0 |

On the real copy the hosts agree today: no item is gone yet (16,181 registered, 0 gone) and the registry has counted no
loss since Jan 1 (the losses come from the findings' expired items), so nothing reaches the registry read. A simulation
on the copy's own items shows the case (its dollars are a simulation's, never the practice's losses): the owner's 250
items in Work now and 200 billers' items expire with nobody's work, a run counts their losses (450 items, $40,256), then
the rules stop finding the 250 owner's items. Read before the run works the figures out again and after (the same both
times):

| Reading | Server's store (either code) | Copy, with the fix | Copy, code before the fix |
|---|---|---|---|
| Lost to deadlines | $236,797 on 1,420 | $236,797 on 1,420 | $254,110 on 1,669 |
| Owner's line: what its windows took | $43,510 on 620 | $43,510 on 620 | $26,197 on 371 |

With the code before the fix the copy put 249 of the owner's losses, $17,313, back in the billers' figure.

**Mend 1, finished (after a usage limit stopped the run above).** That run stopped while the newest libraries ran. The
next run read its commits and the worktree (clean), kept all four commits, and checked them again on the branch head
(14ace0b, whose code is 3bfc6df's):
- The checker's own script (`$S/fxc_checks/rv_test_gone_owner_host.py`, invented data: a vendor's fees and a takeback,
  $90 each, the fees no longer listed): the server's store and the dashboard's copy both say $90 lost and $90 on the
  owner's line; the registry keeps the fees' row (gone, $90, FEE_SKIM) and the copy holds no registry. With bba3cac's
  results.py put back (the code before the fix) the copy says $180 lost and $0 on the owner's line while the server says
  $90 and $90. Restored exactly (`git checkout`, then `git diff --quiet`).
- The hosts test with the code before the fix: its four cases fail, each because the dashboard's copy of the file store
  and of the compact image says $180 lost on 2 items and nothing on the owner's line, where the server's pages and the
  image say $90 on 1 and $90 on 1. Restored exactly; on the head tests/test_owner_work.py passes (14 cases).
- Every page that counts the owner's work, compared host by host (`$S/fx/owner_mend3/test_zz_hosts_diff.py`, not
  committed; the owner-work world of the tests after a Results refresh as a run makes it): Results, its scoreboard, Today's
  brief, the Overview, Progress, the payers, EMA's Today, the Work page's counts and the Worklist, and the lists behind
  Work now, Waiting, Expired, Done, at risk, the owner's line, what its windows took, lost, given up, worked and money
  back are the same on the server's store and on the dashboard's copy, before and after two of the owner's items leave
  the findings. Only the moment each spot check was picked differs.
- The four environments: "Runs on the branch head (mend 1)" below.

## Left / next

- Run the whole suite in the four environments and the node checks on a clean checkout before a merge (CLAUDE.md); this
  unit ran the test files the change touches in each environment (see the two Runs sections below), never the whole suite.
- Before this unit, not the owner's work: in tests/test_skin_label.py,
  test_with_the_policy_off_every_figure_is_what_it_was_without_the_policy_or_the_label compares two weekly reports built
  a moment apart, and the report's first line carries the minute it was built. It fails when the two straddle a minute
  (seen once, Python 3.11, 21:58 and 21:59) and passes when run again. The fix belongs to that test (compare the reports
  without their first line), with a failing test first.
- The owner's open dollars count a routine-rate review at its dollars short as stored, as Work now did; a review listed
  again with claims already lost counts those claims in both the open dollars and what its windows took (each dollar
  once holds for the billers' figures). On the private copy the reviews in Work now are 29, $4,797. If the owner wants the
  open figure by claims still inside their windows, live_cents('owner_work') and api._owner_work_figure would both take
  the windowed rule at_risk uses.
- The owner may want the owner's line by kind (rates, fee schedules, vendor fees) and by payer: one more breakdown on the
  owner's own list.
- The first run after the release re-analyses once (detect.py and ema_checks.py are rule files); the Vercel site needs one
  press of Run the analysis now for its stored figures (the untouched work, the blind spot) to follow.
- Mend 1, a short window both hosts read alike: with figures the build before stored (results VERSION 2, no
  lost_signals), an owner's item that leaves the findings before this build's first Results refresh has no signal on
  either host, and its loss counts as a biller's (as on 52cf5eb) until that refresh: the server's first page or next
  cycle (VERSION changed), the Vercel site's next run.
- Before this unit, not the owner's work, left as it is: results._line_mates (Money back: a payment told from the same
  payment on another item of its line) also falls back to the registry for the line of an item no longer listed when the
  pages read the figures. The run stores the days with the line mates it found on the full store (year_parts' paid_days),
  so the hosts can differ only for an item raised after the run's figures on the line of an item no longer listed. If the
  hosts must agree there too, the run can store those lines with its figures, as it now stores lost_signals.

## Runs (on 9da5998)

- python3 3.13 / SQLite 3.53, the 105 test files that touch the changed code (the earlier runs' 78 and 27 more found by
  grep for the routes, functions and pages changed): 1,325 passed and 1 xfailed; 1,809 passed; 998 passed and 1 skipped.
- The owner-work file and the 13 files the change touches most (the 10 changed above, test_ema_checks, test_ema_wiring,
  test_results) in the other three environments: newest libraries 779 passed; Python 3.12 / SQLite 3.45 779 passed;
  Python 3.11.1 / SQLite 3.40.0 757 passed, 15 skipped, and only the store image's cases fail there (no
  Connection.serialize or deserialize in that build: 2 owner-work tests on their compact-image half, 5 test_skin_label
  cases), as CLAUDE.md allows.
- Not run: the whole suite in the four environments (other agents share this machine): run it before a merge.

## Runs on the branch head (mend 1)

On 14ace0b, whose code is 3bfc6df's (the commit after it changes only this file). The lists:
`$S/fx/owner_mend2/files_all.txt` (71 files: every test file that reads the Results figures, the dashboard's copy, the
cycles on both hosts, the pages or the docs) and `$S/fx/owner_mend2/list_focus.txt` (46 files: found by grep for the
results module, its routes, Today's strip, the scoreboard and the weekly email, with test_cloud, test_docs, test_runlog
and test_parity).
- python3 3.13 / SQLite 3.53, the 71 files: 3,259 passed, 1 skipped (on 3bfc6df, by the run before the usage limit).
- Newest libraries (FastAPI 0.165.0, Starlette 1.10.0, httpx 0.29.0, pydantic 2.14.4, pytest 9.2.0; `pip install
  --upgrade -r requirements-dev.txt` found nothing newer on 1 Dec), the 71 files: 3,259 passed, 1 skipped (1,676 passed and
  1 skipped before the usage limit, 1,583 passed after it).
- Python 3.12 / SQLite 3.45, the 46 files: 2,287 passed, 1 skipped.
- Python 3.11.1 / SQLite 3.40.0, the 46 files: 2,114 passed, 36 skipped, 39 failed and 82 errors (121). Run again with
  their reasons, 120 fail because that build has no Connection.serialize or deserialize, as CLAUDE.md allows (117
  serialize; 2 deserialize, the compact-image half of two owner-work tests, whose file half passes first; 1 the runtime
  self-test, which serializes an image). The last one, test_skin_label's [file] case above, passed when run again: the
  minute flake in "Left / next". The hosts test of mend 1 passes there, all four cases, on both store kinds and their
  copies (run again on its own: 4 passed).
- tests/test_docs.py on the final tree (this file included), in the four environments: 40 passed, 1 skipped in each.
- Node: no page changed in mend 1; on 3bfc6df calc_model_check 79 of 79 and lab_review_check 143 of 143 true.

## Next command

    cd $S/fx/owner && python3 -m pytest -q tests/test_owner_work.py
