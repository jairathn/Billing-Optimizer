# Troubleshooting RemitWatch

For whoever has to find out why something went wrong, with Claude Code and this repository open. RemitWatch repairs
operational failures by itself, by fixed rules, and logs each repair. It never changes its own code: a code bug is
contained (safe mode keeps the last good worklist and holds automatic closures) and written up in a diagnostic bundle
that holds no patient data. Start with the bundle, reproduce on a copy, write a failing test, then fix.

## 1. Get the bundle

- In the app: the Data tab, "Logs and diagnostics", download the diagnostic bundle (the last 7 days of runs).
- On the server: `sudo docker compose exec app python -m remitwatch.diagnose --days 7` writes a zip in
  /data/diagnostics. Copy it out with `sudo docker compose cp app:/data/diagnostics/<file>.zip .`. One run only:
  add `--run <run id>`.
- From a local copy of Vercel's state folder (Dropbox, /RemitWatch-state): `python -m remitwatch.diagnose --state-dir <copy> --days 7`.
  When the runs stopped over the store image (it is not the one the last run saved, it is missing, or it is cut short),
  the bundle is still made: its README.md starts with "Read this first" and the reason, and bundle.json has it in `notes`.

The bundle holds finding ids, payer groups, codes, counts, dollars and the code's own file names and line numbers,
never a patient's name, birth date, member id, record number, claim id or check number. Dates of single items are cut
to their month. It is safe to give to Claude Code.

## 2. Read the bundle

| part | what it answers |
|---|---|
| bundle.json | which runs it covers, the code commit and rules version, the versions of Python and SQLite, the scan of the bundle (`masked_on_second_pass`: what the second pass had to mask, 0 on a clean bundle; `left_out`: errors left out of errors.json) |
| errors.json | every error of those runs: `type`, `message` (scrubbed), `where` (file:line in function), `stack`, `step`, `contained` (true: the run went on; null: raised to the caller; false: it ended the run). Past 2,000 errors it keeps each run's first error and the newest ones, and `left_out` says how many it left out |
| runs/<run_id>.json | one run's manifest, whole: `outcome`, `steps` (each with ms, rss_mb, peak_mb, peak_rise_mb, /tmp on Vercel), `inputs` (files by hash, kind, origin, result), `positions` (Dropbox cursor and ledger revision, as fingerprints), `outputs` (items by state and signal), `invariants`, `repairs`, `sections.decisions`. A killed run's record has its `last_step`, its memory then and the steps it finished |
| events/<run_id>.jsonl | the run's event log, one JSON object per line, all of it: ts, run_id, step, level, event, rule, rule_version, item, counts, ms, mem_mb, detail, error (a killed run: its last 20 events) |
| invariants.json | the self-check results run by run, and the self-check's own history tables |
| examples/<check>.json | for each failing check: up to 20 example items, each with its decision log |
| repairs.json | what was repaired by itself, and the open problems with their next step |
| decisions.json | the automatic changes to items in the window, counted by kind and rule |
| store.json | every table with its columns, indexes and row counts; meta keys (values only where safe) |
| settings.json | the names of the settings in force (never their values) |

Order of attack:
1. The first failing run (`outcome` failed, partial, killed or safe_mode in bundle.json). Its first error is usually the
   cause; later errors are often consequences.
2. Its `where` and `stack` point at the line. The `step` says which part of the cycle it was in; the step's
   `inputs` name what it was working on (by id or hash).
3. A run whose outcome is "killed" was stopped by the platform and wrote nothing at its end. Whoever found its open marker
   first wrote its record (on a server mostly the web process, as soon as the run ended; else the next run, which then also
   logged `previous_run_killed`): runs/<run_id>.json (the step it was in, `last_step`, its memory then and the steps it
   finished) and events/<run_id>.jsonl (its last 20 events).
4. A run that failed before its run log started (a store that could not be opened) has a record with the error's stack
   and its `step` (open_store). A scheduled cycle that ended with an error code before its run log could say why is a
   run with an `exit_code`.
5. A failing self-check: its example items and their decisions show which rule changed them, in which run, from what
   to what. A check that started failing at one run points at what that run changed (its `inputs`, its
   `sections.decisions`, its commit).
6. Item changes nobody expected: decisions.json by rule, then an item's own decisions (the drawer's "Why did this
   change?", or `runlog.decisions_for(conn, finding_id)` on a copy).

## 3. Failure classes, what RemitWatch does about each, and what a person does

**A feed does not answer** (Dropbox, TriZetto or SRFax: a dropped connection, a timeout, HTTP 5xx or 429).
RemitWatch tries the call again after 2, 8 and 30 seconds within the run's time (remitwatch/repair.py, remedy
`network`), then holds that call and carries on with the rest. Later calls to the same service in that run get one
plain try each, with no waiting (a success ends the hold), and after three of those fail, none: an outage costs a run
one wait, not one per file. A run counts once however many of its calls were held, and a service held on three runs
in a row raises the alert "RemitWatch could not repair ... by itself". Only network trouble is tried again: a code bug
is raised at once whatever its message says (a TypeError about a `timeout` argument, a row number that holds "502"),
and so is anything the ingest raises inside a TriZetto pull. A refused token or password is never tried again
(TriZetto keeps its own hold for a day so the login is not locked), and a fax whose sending may have happened is never
sent again by a retry (the fax line's status checks and inbox reads are tried again: they send nothing). To do: run the
service's test on the setup page; fix the setting it names; the next run tries again by itself.

**A file cannot be read** (an export cut short, the wrong report, columns missing, too big for Vercel, too slow three
runs in a row). The reader refuses or holds it with the reason; the other files go on. The registry (remedy
`unreadable_file`) holds a file that failed twice, and a report the reader held, and raises an alert naming its kind
and hash. A refused report (the wrong file, columns missing) is not a hold there: the Data tab and the Upload page say
why, and only a new export helps. To do: open the Data tab, check the held file's reason, export it again from EMA (or
upload it in the app, which compresses it), and discard the held one. The alert clears by itself once the held file
is discarded or applied, or a later export of the same report and years is applied. If a fresh copy is held too, it
is a code bug: reproduce with an invented file of the same shape.

**A run was stopped** (Vercel's 2 GB memory or 300 second limit; a server container restarted). The run's open marker
(logs/open/) is written whenever a step starts (on Vercel also every 20 seconds within a long step), with the run's
memory and its last 20 events. The web process of a server finds it as soon as the run ends, or else the next run does:
the run is recorded as killed in the step it was in, with its record (the bundle's runs/ and events/ have it). The
cycle's own repair paths run (cloud.repair_ledger when the ledger was saved and the store was not; a Production file whose
read was started three times is held). To do: look at the killed run's last step, its memory and its last events, and the
steps before it in earlier runs; the self-regulation (remitwatch/selfcheck.py) spreads the work over more runs when a run
passes 80% of its budget, and for every run killed since the last one that finished, whoever found it, once each. A run
the server ended itself because it stopped is not counted (index.json says `stopped_by`). Two kills at the same step in a
row raise an alert; a later run that finishes and passes that step clears the count by itself.

**A cycle died before its run log started** (a store that cannot be opened or brought up to date, a full disk, a
damaged file). The cycle writes a failed run with the error's stack to the logs folder, which needs no store, and the
scheduler notes a cycle that ended with an error code. The Data tab's panel says so, and also says when no run has
started for twice the usual time between runs (the scheduler or the cron stopped). To do: the bundle's first error;
reproduce on a copy of the store.

**A lock left behind.** Server: a cycle lock whose process is gone is removed at the next start or after its child ends
(pipeline.clear_locks_left_behind, clear_lock_of_pid); a lock with no heartbeat for three hours is taken over. Vercel:
lock.json older than the time budget plus two minutes is taken over (cloud.acquire). Each removal is logged as remedy
`stale_lock`. To do: nothing, unless it happens every day (then look for the run that dies).

**A store missing a column** (a store from an older release). ensure_schema adds it at the start of the run; the repair
log records the columns before and after (remedy `schema`). To do: nothing, unless it repeats.

**A derived table fails its check** (the ledger's summaries against the store, the link map, the dashboard's copy, the
items). It is rebuilt once from its sources and checked again (remedy `derived_table`). If it still fails, the run asks
for safe mode: the worklist people see stays on the last good run and automatic closures are held, and an alert says
which check failed. To do: the bundle's examples/ for that check, then reproduce on a copy.

**Money posted in EMA left the posting ledger** (the self-check `posted_money`, critical: it holds the run). For each
service month, closed posting month, payer group and measure (insurer paid, patient paid, adjustments, patient
adjustments) the check keeps the most the ledger ever held (selfcheck_posted). A cell that falls by more than $1 is a gap
with its dollars: a newer Production export of the same dates lacks postings the one before had (a filtered or partial
export replaced a complete one), or EMA itself removed them. A payer name that changes group is not a fall: the name
rules change on their own (an alias learned or dropped from the weekly exports' payer ids, the owner's
REMITWATCH_EMA_PAYER_ALIASES, a release's name rules), so the check keeps the group each name had when its marks were
made (meta selfcheck:posted_groups), compares each name's money under that group, and moves the marks to the new groups
once nothing is missing. A cell the move changes keeps the fall it already had, so a leak of less than $1 at a time is
still caught while an alias comes and goes. The check's text then says how many names changed group, and a real loss
read in the same run still shows with its own dollars, under the group the marks were made with. To do: compare the
newest Production export of the dates the offending cells name with the one before; send the complete export again, or
accept the change on the Data tab if EMA itself removed those postings. Accepting moves the marks to what the ledger
holds, so a later fall in the same cell is new and holds the run again. Marks made before 2026-11-28 have no record of
each name's group. The first check after the release sums each month across every payer group: a month whose total did
not fall, and whose fall whole payer names now in another group can explain, starts again under the groups of now, and
the check's text says how many dollars moved that way (if no name changed group, compare the exports as above). A month
that also lost money at that check keeps its marks, so its gap includes the moved name's money there: check the export,
then accept. That check records the groups, so this happens once.

**Items kept after a held run.** A run safe mode held leaves the worklist, and the facts the vanished check compares
against (selfcheck_facts and meta selfcheck:facts_input), as the last good run saved them; only the new items the held
run still lists add their own. So an item an answer settled before the held run leaves on the next good run by its new
facts, and is not kept as "nothing explains why". Items kept before this was fixed (2026-11-28) stay until a person
accepts them on the Data tab.

**An item left the list, or left the record, and the self-check says why** (the checks `vanished` for items people were
shown as work, `left_record` for the others). An item the run no longer makes needs a route out found in the store's own
records, or it is kept on the list ("nothing explains why"). The routes: a person's decision; an item this run made for
the same line, claim or service; its remittance superseded; a payment EMA has since posted in full (`posted_in_ema`:
EMA's checks of the item's 835 trace hold its paid amount within $1 or 0.5%); its claim answered by an 835; its claim
sent again, under a later submission number or under the same claim id (`sent_again`: an 837 of it, or EMA's submission
date, after the send the item is about, whenever that 837 was read; for an item that names no send, on or after the
practice's day it was first seen); the owner's accepted pattern; new facts on its own claim (an item about a payment,
such as REMIT_NOT_POSTED or TAKEBACK, also counts EMA's postings of that payment, and one that names no single bill, a
payment of several claims, counts the 835 answers on the bills of the payment's own claims, never the remittance feed as
a whole: since Dec 17, 2026 an 835 about another claim is no new facts on it); a copy of an answer the payer
delivered twice; or a rule that stops raising it on purpose and counts its dollars elsewhere (`retired:<counter>`:
`snb_past_limit`, a second payer's share a month past its last day, named with its dollars on the Data tab's "Running on
its own" panel every run; `snb_ema_voided`, a second payer's share on a claim EMA voided with no other entered for it;
`snb_second_answered_835`, a share the second payer's remittance answered, on the claim EMA entered in the void one's
place, beside a first payment only EMA shows, or for the whole claim with no service lines; `snb_refusal_read`, a refusal of
a whole claim listed at $0.00 whose bill has an item of its own; `second_share_paid_in_ema`, a share a second payer denied and another
plan paid half or more of by a check only EMA shows; `second_share_rest_denied_again`, a second denial of the rest of
such a share, which the first item of that rest carries; `share_on_the_claims_item`, a refused share that the open item
of the whole claim already holds, so that it is not listed twice; `unseen`, a claim no source can show the answer to, when EMA's
claim for it was not found while it waits or its payer sends no ERA and the store has no EMA report;
`unseen_second_send_nothing_left`;
`open_claim_second_nothing_left` and `open_claim_second_patient_paid`, a claim to the visit's second payer with nothing
left for it, or a share the patient paid; `837_paid_under_another_bill`, `export_paid_under_another_bill` and
`visit_answered_on_newer_bill`, a claim whose visit a payer paid, or answered as primary with nothing left to work, on
another bill (a bill made again); `837_paid_under_another_day`, a biopsy's pathology billed again under another service day
and paid there, where the patient has that one biopsy on file; `sent_again_answered`, a claim EMA called rejected or not
sent that went out again, or whose visit went out under a new claim number, and that a payer has answered since (until then
it waits for that answer: `sent_again_waits`); `last_word_answered_since` and `left_emas_ar`, a claim kept on EMA's last word
(`on_emas_last_word`) whose every service a remittance has answered since, or that a newer A/R report on that year's visits no
longer holds; `no_clear_usual_price`, a short payment, or a question on several, whose payer no longer shows one usual amount for the
code on most of its payments;
`payer_policy_open_lines`, a claim whose only open lines are codes the owner accepted as
the payer's policy, or codes the payer never pays that a remittance left out and the owner has not decided;
`left_out_in_837_item`, `left_out_in_exports`, `left_out_answered_elsewhere`, `837_left_out_answered_elsewhere` and
`837_left_out_under_newer_bill`, a claim whose lines a remittance left out, and the other `left_out_` counts, one whose
lines the files can no longer tell about (below); `under_a_dollar`, an item that asks for less than $1 now
(rounding, counted with its cents); `g2211_not_denials`, `g2211_payer_policy`, `g2211_visit_25`, `g2211_no_visit` and
`g2211_per_payer`, a G2211 question or G2211 line the G2211 rules no longer raise (the payer's answers moved across half
paid, a visit with modifier 25 or no visit that day, a group of many payers now asked payer by payer);
`unposted_explained`, a payment to post whose own claims now explain what EMA lacks (nothing left to post, $1 or less),
`unposted_not_listed`, one with money still missing that the check does not list (set against another check of the payer)
or that it can no longer check (an 835 with no trace number none of whose claims has an EMA claim on file any more),
`unposted_copy`, a payment that is a copy or an earlier version of
another 835 of the payer, with no trace number or under the same one (that 835's item carries its money, and takes the
person's Started and their note), and `unposted_bonus`, a payer's bonus
check (every line procedure code BONUS), or a check whose claims EMA holds once the payer's bonus beside them is left
out, never money to post, all counted in meta ema:unposted; the unseen claims are
counted in meta ema:unanswered_unseen and on the Data tab, the others in meta ema:wiring). A claim whose payer's
remittances stop before its due day, and whose answer EMA's Production report does not show either (it ends before that day, or
holds no such claim), is counted unseen too,
but it is not retired: a listed one stays on Work now and an expired one is counted by `left_record`, so an outage of a
payer's remittances never empties the list in silence. Detection hands the check the ids it retired, and the decision
log names the same counter as the rule of the item's "gone" row (`detect:snb_past_limit`, where it used to say
`detect:no_longer_raised`). The retired route is only for an item nobody worked: one a person worked stays on the list.
New facts alone never let go a payment to post (REMIT_NOT_POSTED) that a person is working (in progress or appealed):
only EMA posting it (a payer's bonus beside its claims left out), its remittance superseded, a person's decision, or the
check retiring it as `unposted_explained` (route `unposted_explained`: nothing left to post on its own claims, since
EMA's checks of the 835's own trace never show a payment on a shared number, an 835 with no trace or a payment judged on
part of its claims posted) or `unposted_copy` (route
`unposted_copy`: a copy of another 835, which carries its money) does, the two retired counters that let a worked
item go, so it is kept on the list until then. One retired as `unposted_not_listed` stays.
The fingerprints the facts route compares are made one way per release (meta selfcheck:facts_version, 3; the part only
an item about a payment has, EMA's checks of it and the bills of its own claims, has its own version in meta
selfcheck:facts_payment_version: 1 since 2026-11-28, 2 since 2026-12-17): the first run after a release that changes a
part compares none of the fingerprints that part is in, so
such an item that leaves in that run on new facts alone is kept once and waits for a person on the Data tab. Every other
item's fingerprint is compared as usual. To do: the bundle's examples for the check; an item with no route is a rule
change or a bug.

**A line a remittance left out is on no list** (docs/OPERATIONS.md, "A line the payer's remittance leaves out"). Meta
ema:wiring counts what the analysis did with such lines. Listed: `837_left_out`, the claims listed from their claim files
(837), and among `NO_ANSWER` the ones EMA's Production report shows; `left_out_takes_over`, the items that replaced a "Fix
and resubmit" item. Waiting for the 60 days: `unanswered_claims_in_part_waits`, and `left_out` in the waiting claims' own
record (meta feed:waiting_837). Off the list because the line is worked or answered on another bill:
`837_left_out_answered_elsewhere` and, for a claim only Production shows, `left_out_answered_elsewhere` (a remittance
answers the same service of the patient there, or EMA shows it paid there), and `837_left_out_under_newer_bill` (the
practice billed the visit again, and the newer claim is the one to work). Off the list because EMA's weekly exports show the
line paid, left to the patient, or its charge voided: `left_out_in_exports`, with the dollars billed beside it (`_cents`).

**A claim nobody answered says "EMA has no claim for it now", or names another insurer.** EMA's A/R is newer than the claim and lists its
charge with no claim created (docs/OPERATIONS.md, "A charge with no claim in EMA"). Meta ema:wiring counts them in
`837_no_claim_in_ema`. If EMA does have a claim for it, the A/R on file is older than that claim: load a new one.
A line they show denied stays listed: that denial's remittance is not on file, so no other item has it. Counted and
never listed, each with the dollars billed beside it (`_cents`): `left_out_undated` (the remittance names the code over
several days and gives no day),
`left_out_other_payer` (only another payer answered the claim as its first payer, or none did), `left_out_other_lines`
(the payer's answer names nothing the practice billed), `left_out_before_files` (the claim was answered before its first
send on file), `left_out_g2211_unsure` (nothing on file shows the visit beside the G2211) and `left_out_g2211_policy` (a
payer that paid half or fewer of its G2211 that year). These are counted before EMA's postings are read, so EMA may show
some of them settled; the weekly self-audit names the ones EMA leaves open as money no item holds. A code the payer
never pays is on the Write-off policy page, and in meta ema:payer_policy as `left_out_n` and `left_out_cents`. An item
from Production's check that leaves as `left_out_in_837_item` has its lines on the item from the claim's own 837. To do:
when one count is large, read ten of its claims by hand.

**An item to work was already paid** (the self-check `precision_guard`, critical: it holds the run past 5 new items). It
looks for money paid on the item's bill, date and code after the item's own answer, from the 835s (net of reversals) and
from EMA's postings on checks no 835 carries, covering what the item says is missing. For a downcoding or an underpayment
only its own payer group's money counts (a second payer paying the copay is not the first payer's level or rate). A
payment counts net of what the payer later took back by a provider-level adjustment (PLB WO, FB, J1 or L6 naming the
paying claim by its claim id or the payer's claim number, dated on or after the payment, from the same company: a
Medicare Advantage or Medicaid plan's PLB carries only the company's name), and only for what a reversal of that payment
did not already take back (one takeback counts once). A claim's WO, FB and J1 entries net with the same payer's CS and 72
entries naming it, as the ledger nets them: a recoupment the payer's own adjustment cancels, or a balance carried forward
and recovered later, takes nothing back. A later answer that repeats the item's own (the same claim id, code
and paid amount: a reprocessing at the same amount, or the plan's network answering under another name) is no new
money, nor is a reversal of the item's own amount beside it, whatever order the lines of one remittance come in. To
do: hand-check the examples; a real offender is an item a rule should have closed.

**An insurer prints a new name** (the self-check `payer_names`, a warning). Insurers change the name on their remittances
overnight: Humana's went from HUMANA to HUMANA CARE PLAN in June 2026, for every plan at once. RemitWatch reads a plan from
that name, so a new one can put claims under a plan they are none of, and what EMA holds under the old name then looks like
another insurer's. The check looks at one payer id and one filing indicator at a time. It names a name that took over from
an older one within the last year where the rules read the two as different kinds of plan. To do: compare a few claims from
before and after. If only the name changed, the maintainer teaches remitwatch/codes.py the new one. If the insurer really
moved those patients to another plan, the warning goes away a year after the new name began.

**A claim the link map leaves out** (`ema_link_map.conflict` = 1: EMA's claim is joined to no bill, and its items get no
EMA facts). A link takes the bill that holds at least 2/3 of its payment votes. A split under that is no conflict when
it is one visit's: every vote chose its bill by the patient's name and every vote is for one date of service (the visit
billed to a payer twice, say first as primary in error and then as secondary). The link goes to the bill whose answer
was the payer's denial (835 claim status 4), whatever order EMA posted the answers in: that denial is the item that
needs EMA's facts (the other payer paid before it); of several such answers, the first EMA posted. With none, it keeps
the bill of its first vote, the one it held before the second bill was answered. The visit's other bill reads no EMA
claim (one bill per link). A split between two patients, or over two dates, stays a conflict. The map rule is meta
ema:map_rule (ema_ledger.MAP_RULE): a store mapped by another rule maps its conflicts and the visits with no bill again
at the next refresh, once, with no new report.
To do: for a conflict that stays, compare the two bills' 835 claims (patient, date, codes) with EMA's claim.

**A code bug** (an exception in a step, a category of items gone, a wrong verdict). The exception is logged with its
stack where the step contains it; the self-checks catch the effects they cover (an item with no state, a closure with
no proof, money that does not add up, items that vanished between runs) and hold closures in safe mode. A progress line
the code marks ERROR (a file that failed and was skipped) also makes the run partial, and the panel counts those lines
with the errors. To do: the bundle, a copy, a failing test, the fix, the four environments.

**Every page of one site answers HTTP 500 right after a deploy, and the other site is fine** (the answer is the bare
words "Internal Server Error", even for an address that does not exist). The request never reached RemitWatch's code: a
library the build installed is broken. Since 5 Dec 2026 requirements.txt names every library at an exact version, the
set the four test environments passed with, so this should follow only a change to that file (or a Python the host
changed under it). Before that it named only the lowest versions, and each Vercel build installed whatever was
published that hour: on 4 Dec 2026, opentelemetry-api 1.46.0 (FastAPI requires it) made every request fail with a
TypeError about get_logger() in FastAPI's request telemetry; 1.46.1, out four hours later, fixed it. To confirm: install
requirements.txt in a fresh virtual environment and ask /api/health through FastAPI's TestClient, which shows the error
and the library at once. To fix: put the last version that worked back in requirements.txt (or a fixed release, once
there is one), run the four environments and push to main, which rebuilds both sites. Going back to the last
deployment that worked brings back its libraries too.

**Items changed and nobody knows why.** Every automatic change to an item is in item_decisions with its rule, the rule
version (the rules hash of detect.py and the files it reads), the evidence keys, and before and after: raised, closed
with proof, reopened, hidden by a rule, signal changed, folded into another, no longer raised, state, outcome,
deadline, dollars or follow-up day moved. A change a person made stays in their own history (finding_events): a person's
change is a status line written after the run took its 'before' (its id is newer than the snapshot's newest), so a line
written before the run began is already in the 'before' and the run's own changes on that item are logged. An item the
rules no longer list is a 'state' row with the rule detect:no_longer_listed (detect:listed_again when it comes back);
when a person pressed a status on it while the run ran, the row is kind 'stale' and holds the stale mark and the state
only, never the person's status (never written up as a hide rule or as a payment that no longer stands).

**A step, or a whole run, failed with "database is locked".** Two connections wanted to write to the store at once. The
site waits up to 30 seconds and a run up to 60, so a person's Save during a run is not the cause: the run looks at the store
afresh before it writes (store.Connection: a write into a temporary table leaves no transaction open behind it). Look for
something that holds the store for longer: a program opened on the live file by hand (work on a copy), or a run's own write
left open while it works on (the manifest's step and `where` name it). The next run does the step again.

**An item a person worked changed state, or left the list.** A Started counts as a person's only when a person set it on
that item (a status line in its history). A Started the run handed on from a claim's chase (the payer's answer to a
claim someone was chasing starts Started) keeps its label, but the rules judge it as To do: it expires past its window,
waits on EMA's follow-up, is done when paid, and its basis says where the Started came from (states.person_started). A
person's own Started (or Sent, with its faxes) carried to a line's new id (a new signal on the same line, or the same
claim under its other key) moves to the new id with the save, and the states read it before that, so it decides the item in the very
run that carries it (Detector.save). A second payer's bill a person sent (Mark billed sets Sent; their own Started counts too) is never dropped when the second
payer answers. Paid what it owes, to $1, the run closes it as Paid with that payment as its proof (the payer's 835
lines, else EMA's posting), recovered at what arrived, and the decision log says paid_later:paid_as_second_payer
(paid_later:settled_by_the_patient when the patient paid the share). Paid less, or nothing, it stays listed at what is
left with "work its answer". What it owes is the share billed, or less where its own 835 gives its allowed amount (the
owner's decision 3). The bill is read on the line the person billed even when the first payer later took its payment
back or paid the line again, at any posting date EMA gives the second payer's money, and on the item's own EMA claim
when the link map no longer pairs the bill with it. Only the second payer's answer counts: the patient's other EMA claims
for the date and code are found by name and date of birth together (another patient of the same name is never read),
and the first payer paying the line again under another payer name of its group is never the second payer's answer. A
person who moves it off that closure keeps their status. A row
the run keeps stale is on no list: the Results tab's open book counts it closed (paid when money came back on it, else
no longer listed), never still open.

**A routine-rate review or a clinician's rate gap expired.** SECOND_RATE and PROVIDER_RATE_GAP items stand for claims
with their own filing windows. When nobody worked one and the last claim's window has closed, it expires (Expired, the
day after), its next step says when that window closed, and the Results scoreboard counts as lost the claims whose
windows closed after it was first flagged, each line once (a one-off item of the same line counts that line, not both).
A review the payer's later claims list again counts those claims lost when it expires again, in the week their windows
closed (the first loss keeps its week); while it is listed again, 'at risk in the next 14 days' counts only its claims
still inside their windows. A person's Started or Sent keeps it listed. The self-check past_window names one still Work
now past its last window.

**A loss sits in a week you did not expect.** Each loss gets its day once, from the run that first saw the item closed,
and keeps it (Results' "Lost to deadlines"; docs/OPERATIONS.md says the rule). Where to look: the item's row in the
store's `results_items`. `lost_on` is the day of a loss a run saw leave Work now. In `flag_info`, `closed_on` is the day
an item no run saw leave Work now closed (it was Waiting, or already closed when first flagged, an heir too): a person's
decision made after it takes no loss back. `lost_moved` is the day a loss counts on when the week of its own day froze
without it (`results._frozen_rule`: the day of the run that first counted it after, recorded by that run's Results
step), or the day an older build's row was moved to. `reopened` marks an item back in Work now while a frozen week
counts its loss: the frozen week keeps it, and it counts nowhere else until it closes again. An item back in Work now
that no frozen week holds loses all of these. The figures carry these days to both hosts (`year_parts.closed_days` in
the dashboard's figures, only where a day differs from the item's own last day; `year_parts.window_days`, the day the
window closed where the loss counts on another; `year_parts.frozen` and `year_parts.held` name the frozen weeks and the
losses each holds). A loss dated after its item's own last day was not lost when the week of that day froze (paid then
and taken back, sent in time and marked Started later, or let go after its window closed), so it counts in the week of
the run that first counted it. A week frozen before the scoreboard kept its own columns holds the registry's losses
only, with today's reading beside it: a loss dated in it stays in that reading. The self-check `given_up` counts a
write-off on an item the rules closed as already lost, whatever the item's own date says, as the scoreboard does.

**Reports of "listed by mistake" pile up.** The billers press "Already worked or paid?" on many items: the rules list
work that was already done. Where to look: the Results tab's "Listed by mistake" panel (by reason, week by week and by
pattern, each with the rule that listed the items), and `listed_by_mistake.json` in the diagnostic bundle (the same
counts by pattern, with finding ids; never a note or a person). A pattern with many reports and many similar items still
listed is the next rule to fix: reproduce one of its items on a copy, find the fact that shows the work (an A/R note, a
posting, a second payer's answer) and write the failing test. A sudden jump in one week, all one pattern, usually means a
feed stopped (EMA's reports, the 835s) or a rule changed with the last release: compare the rule version in the panel with
the release. Each report is in the store's `item_reports`, the item's history and the decision log (`item_decisions`,
kind `reported` or `report_undone`). An item that comes back on its follow-up day is a waiting report whose payer has not
answered; a report a person's later status ended shows `ended_how` 'changed'. A report pressed on a page drawn before the
run closed the item by itself is kept out (`ended_how` 'kept_out') and the item keeps the run's decision. A waiting report
the payer then paid shows no "Put it back on the list": the run closed it as Paid on that payment and the Paid stands
(the report stays on record, out of force, with `ended_at` empty: `mistakes.in_force_sql`). A "Put it back on the list"
folded from Vercel's journal after that run is a `not_applied` line in the item's history, and nothing changes.

**An Undo did not undo.** The toast's Undo after a status change is refused, with the reason in words, when anything
changed the item after that change (another person, a second change, an analysis), when it comes too long after the
change, or while a fax for the item is going out; nothing changes then. On Vercel an instance can take an Undo on a copy
drawn before a run that analysed the item: the next run keeps the item as it is, writes a `not_applied` line ("Undo
pressed: not applied, ...") in the item's history and an `undo_refused` event (finding id and reason) in its log. An
undone change stays in the history as `undone` beside its `undo` line; neither counts as work or as a decision. Mark
billed writes two lines, its own `billed` line and then the Sent that says who was billed: the Undo of that Sent keeps the
`billed` line as `undone` too (its kind is kept in its `undo` column), so the press counts as work nowhere. The pairing is
`results.repeated_line`: the same rule that counts the two lines once as work, and only the same person's line nearest the
Sent. "Put it back on the list" is an Undo the same way: the report's line stays as `undone`, the put-back's line is
`undo`, and the day the report's line gave the item's work days goes with it. A day that was real work stays: one
among the item's work days just before the report (`item_reports.work_days_before`, written with each report), or one
the item's evidence on file gives without the report's lines (a note of that day read after the report). A report made
before this record has that column empty: its day goes unless a person's status or a fax that day keeps it, and the
next run keeps the day again if the evidence on file still gives it. A put-back an older release made (before
4 Dec 2026) left both as `manual` lines. `detect.ensure_schema` relabels them the same way, once
(`mistakes.relabel_older_put_backs`): at a server's start and at the start of every run on both hosts. A run that
relabels any logs an `older_put_backs_taken_back` event with the count; a server's start logs nothing. Such a put-back's
`undo` line has an empty `restored` (safe mode puts nothing back for it). On Vercel the dashboard's copy shows them as
work until the next run saves the store and makes the copy again.

**Billing notes read by keywords only** (the Data tab's line under EMA's reports: "... read by the AI, ... by keywords
only"). The A/R note reader (remitwatch/note_reader.py) reads each new billing note once, when the A/R report is read,
on a site whose `ANTHROPIC_API_KEY` is set. A note it did not read keeps the keyword reader's kind, exactly as before
the reader: work can hide in it, so its item says what the keywords found, or to read the note first. The line says
why: no key on that site (set `ANTHROPIC_API_KEY` there, or leave that site to the keywords); the reading turned
off on that site (`REMITWATCH_AR_NOTES_PER_RUN=0`); notes waiting for the next
A/R report (a run reads at most `REMITWATCH_AR_NOTES_PER_RUN` new notes, 400; they are read when the next report
brings them); notes not sent this time (the API failed a whole round of eight, or the reading's time ran out: 90
seconds on Vercel, 15 minutes on the server, and on Vercel the run's time for reading files); or notes the AI could not read, by kind (the API failed, it declined, its
answer was cut short or not in the fixed form: each is sent again with the next A/R report). The run's log has the event `notes_read` at the step
`ar_note_reader` with the counts, and the first failure of each kind with its stack, never the note's words; when
the AI read none of the new notes because the site has no key or the reading is off, the event `notes_not_read` says
which (`no_key`, `off`) and how many. Many API
failures on one run: check the key and Anthropic's status page; the next A/R report tries again by itself. Each note
is sent once per A/R (the SDK's own retries are off, so that a stalled API cannot hold a run past its time), so a few
API failures when the API is busy are expected; those notes are read with the next A/R report. To check one
reading by hand: the item's story says "Note of <date> read as: <sentence> (read by the AI)"; open the note in EMA and
compare. A reading never closes an item and never overrides a person's status. A reading that is wrong in a way the
rules act on (a call read where there was none, holding the item) is a person's call on the item: set its status. To
reproduce it, write an invented note of the same shape in a test with a stand-in client (tests/test_note_reader.py):
never the real note's words, which are patient data.

**A list says one thing to do and the item's page another.** Since Dec 29, 2026 the lists, the export and Ask say the page's own
first line, which the analysis writes down as its last step (`detect.Detector._page_steps`, column `findings.page_step`, with the
day it holds to in `page_step_to`). If that step fails, the run goes on, "page_steps" stands in the run's warnings and in meta
`ema:wiring` (`errors`), and the lists fall back to the usual step for that kind of problem until the next analysis. An item whose page
cannot be put together is counted there too, and only that item falls back. The serverless site writes no such line: it always
shows the usual step. To see the line of one item: `SELECT page_step, page_step_to FROM findings WHERE finding_id = '<id>'` on a copy.

**Many items moved to "Can't be checked" and say "A newer EMA report is needed".** They were on the list only because no
answer had come back, and EMA's reports end before the day that answer was due (the rule `cant_check_files_end`,
remitwatch/silence.py). To do: load EMA's newest A/R and Production reports. The next analysis closes each one or puts it
back on the list. If they stay after that, the reports loaded do not cover those visits: the Production report has to
cover their dates of service, or every posting since the last one (docs/OPERATIONS.md, "When nothing came back").

**The banner says EMA's A/R does not list the claims of so many items.** Every weekly report is fresh, but work done in EMA on
those claims shows only on an export of Production by Service Date, and the newest one is more than five weeks old (or none
covers the visits). To do: pull Production by Service Date for the years the banner names, one file for each year, and load
the files together. The line goes away with the next analysis (docs/OPERATIONS.md, "When nothing came back").

**A claim that was worked in EMA is still on the list.** Look at what the reports on file can show. "The story" in
the item names every claim action, note and claim sent again they hold, with its day. If the work is not there: a claim on
the A/R shows its action on the next A/R; a claim EMA has closed shows it only on an export of Production by Service Date; a
claim sent again whose status never left Payment Pending shows only in the claim file (837); a call with no claim action and
no note shows nowhere. Use Log what happened in the item to record it at once.

**A claim nobody answered left the list, and no remittance came.** EMA closed the visit after the claim went to its second payer. The
item's state rule says how: `staff_writeoff` (a person wrote the visit off, on the owner's list of staff write-offs) or
`second_closed_in_ema` (a contractual posting left nothing open). Its proof row names the day. If the claim is to be chased after
all, set the item back to do: a person's mark is never overruled.

**A payment to post left the list, or its page changed, though no new Production report was loaded.** While that report is more
than 14 days old, the payments listed before are judged again as of the day it ends (`detect.Detector.run_ema_unposted`, step
`unposted_on_the_reports_day` in meta `ema:wiring`). One whose claims now explain what EMA lacks leaves as `unposted_explained`:
the insurer reported more than its check, EMA holds what its newest answer pays, or a person took the overpaid part out. The
others keep their amounts and get the newest words. Nothing new is listed until a newer report is loaded.

**A feed is stale.** STALE_FEED (no new 835 file for more than ten days) and EMA_STALE (a report more than eight days old)
alerts, and the pages say in dollars what cannot be checked. To do: the weekly EMA routine (docs/OPERATIONS.md), the
TriZetto download, the Dropbox folder.

**Every dollar on your remittances says the last run "did not finish" or "took too long"** (Results). The step `every_dollar` of a run failed
or ran past its time budget (`every_dollar_report.BUDGET_SECONDS`). The figures shown are the last good ones, with their day.
Nothing else is touched: the worklist, the alerts and the emails of that run are complete. The run's manifest has the step
with its seconds and its error's name. Under memory pressure the run's `shed` lists `audit`, and this check waits with it.
It is tried again after the next analysis, or the next day. If it stays, the diagnostic bundle has the error for the maintainer.

**Every dollar on your remittances says an account does not close.** The check counts every cent twice, by two roads, and
they do not meet. The panel names the account and the amount. It is a fault for the maintainer, never the biller's: the
bundle's manifest holds the same amounts under `every_dollar`. On a copy, `python -m remitwatch.every_dollar <store.sqlite>`
prints every place, part and reason, with no claim and no patient.

**Money on the table says "Not measured this week"** (Results' panel, Today's line, the Data tab, the weekly email). The
weekly self-audit did not run in this ISO week (Monday to Sunday), so the figure shown is the last one, with its date.
The audit runs once per ISO week, and the words read the same week: a server audits in the first cycle of each week, so
on a server this means that cycle's audit failed or was shed. On Vercel the audit runs only in the run that follows a
press of Run the analysis now (the chain's tidy run; the first press of a week has its email wait for it): nobody
pressed this week, or the chain ended before its tidy run (the Data tab's "Analysis on this site" says why). On either
host the self-regulation may have left the audit for a calmer run under memory pressure (the Data tab's "Running on its
own" says "Working lighter", and the run's `shed` lists `audit`); it never waits more than a week. A run that tried and
failed logs the step `self_audit` (Vercel) or `selfcheck_audit` (server) with its stack. To do: press Run the analysis
now on Vercel (or "Run the self-audit now" on the Data tab, which the next run applies); on a server, `python -m
remitwatch.cli self-audit`. A run by hand replaces this week's figure, and counts the week's new gaps against the last
week's audit, so it never clears their alert. "Not measured yet: the weekly self-audit has not run" means no audit ran
since this build: the first one fills it.

**A large AUDIT_GAPS alert after a release.** The first audit made by newer money rules (its alert says "the first
audit with its new rules" and names them) counts lines the old rules never looked at: takebacks, credits, payment
fees, checks EMA posted only in part, CO-209, CO-24 and CO-29 (version 2); claims denied as a whole, a second payer's
denial, each lesion of one code denied, money paid at the claim's level, checks paid before EMA's Production report
begins and checks a recoupment took to $0 (version 3); a payer's usual rate read from what it allowed beside the
patient's share, where its remittance repeats the payment as the amount allowed, and in the line of business a plan's
contract class names (a Medicare Advantage plan filed as commercial); a whole claim's denial holding only the services
it lists, and a person's decision on an item the rules no longer raise holding only the work it was about; an
automatic write-off dated and sized by the payer that denied it, its window run from that payer's remittance, a
write-off pattern read with the modifier the line was billed with, a Medicaid second payer's denial counted up to
Medicaid's rate, and a denial the payer priced that EMA wrote off counted, its allowed amount the patient's share only
as far as EMA left that money on the patient's side; CO-42 or B6 alone on a line that brought nothing and put nothing
on the patient or a next payer counted as the denial of the whole line; a short payment read in its setting, and a
later procedure held to the payer's own share of its rate (version 4); takebacks judged by what came back for them
(under another code, on another bill or outside the 835s, never another payer's share); a takeback its payer answered
again with a denial counted as that denial; a second payer's denial counted as a line of its own beside the first
payer's money or the patient's deductible; a second payer's share settling a denial or a takeback only where it
reaches half of the usual amount on its own; a second lesion denied as the first's copy; a denial read on the payer's
newest answer, whatever bill or code that answer is under; a claim never answered waited for as long as its item
waits; a claim EMA calls resolved with no answer and a balance open; a claim never answered that EMA entered again
after voiding the first; a claim rejected before it reached the payer; a second payer's share EMA wrote off; a share
left by a first payer that had first answered as the second; a check of money to post judged as one payer's and posted
in full only within $1; an item holding only the money it is about (never another payer's on the service, nor money a
credit gives back: a line an item about other money held is a gap now); and a line with no date of its own read on its
claim's day (version 5); a payment $1 to $2 below the payer's usual one (3% of it or more: these are payments under $67);
a payment its payer cut in part as bundled with another service of the day; a share the first payer put wholly on the
patient where a second payer on file sent no answer (a deductible, or a copay or a coinsurance as large as the price); and
a payment Kentucky Medicaid took back less than 12 months after the service (version 6: the owner's answers of 22 Dec
2026); a share the first payer put wholly on the patient where the second payer is a Medicaid plan (up to Medicaid's own
usual price: version 7); a service EMA wrote off by itself where the payer's allowed amount was counted once for each row
EMA posted it in (the patient seemed to owe the difference: version 8); a claim sent on time that no payer answered
counted for as long as it can go again with proof of its first send (it was past its window before: version 9); and an
insurer's own part of a credit as a line of its own (held: the insurer has to ask for it) and Medicaid's credits due within
60 days, as Medicare's are (version 10: no money to get back is in either); a line whose answer was due after EMA's
reports end counted as held by its item, until a newer report shows whether it came (version 11); a refusal filed under the
patient's group that only asks for something counted as the practice's to work (another plan's answer, a paper, what the
patient has to tell their plan); a second payer's answer counted only for the share the first payer had left by then; a
patient's two plans with one insurer read as two payers; a whole charge printed as allowed on a line that paid nothing
read as no price; and a claim Medicare returned, or refused for coming on paper, dated by the new claim that mends it (version
12); an unanswered claim waited for by the payer its claim file went to; a line nothing on file can judge yet counted apart,
until newer files come; a visit its own claim says belongs to a surgery's care read as paid with the surgery (aftercare, a
dressing, the decision to do a small procedure), whichever insurer refused it last and whether or not EMA wrote it off; and a
payment taken back that the patient owes or has paid, or that its payer answered again at another price, counted as no money
to get back (version 13: these take lines away from the gaps rather than adding any); a limit nobody confirmed counted
as open until a year after the payer's answer; a service under a claim the practice cancelled, or whose payment its
payer kept back from a later check, counted as owed where nothing took its place; a second payer's $0 that went by the
first payer's old remittance, or took the claim for a first payer's, counted as no answer to the share; a Medicare
Advantage plan's payment EMA posted under its company's plain name counted as the first payer's own; and a share only
a Medicaid plan that does not take the clinician could owe left out (version 14); a deductible that EMA alone shows
counted as the second payer's to answer; a share left by a payment EMA alone shows, made after its payer took an older
one back, counted at what the new payment left; a second payer's denial of such a share counted, one of the whole claim
too; what a payer kept of an old payment for another service of the claim counted as no payment of this one; what a
second payer's answer put on the patient itself never counted as refused; a second payer's denial counted too where the
first payer refused before it paid and no usual payment is on file; and a claim called late after the usual wait where
its payer's own time reads over 90 days (version 15); a patient's share a second payer paid and then took back, by an
entry on a later payment, on the very check that says it paid or by a new answer, counted until it is paid again or a
person settles it; a takeback posted in EMA counted as no answer to a new share; and a service printed with a period of
one day dated by that day (version 16); a second payer's $0 that names no payment before it for one service alone,
though it does on the claim's other services, read as an answer to the first payer's refusal (version 17). Most were
there before.
Read the Data tab's gap list by kind; a kind that should not count is a rule to fix, and the next week's audit
counts its new gaps against this one, so the alert does not repeat. Lines with no usual payment on file show with their
charge, not in the dollars; lines past RemitWatch's own windows are counted apart ("Past its window"), never on the table.

**The weekly email did not come this week, or came twice.** It goes out once per ISO week (Monday to Sunday where the
practice is), in the first run of the week that may send it, after that week's self-audit (`report.report_due`; meta
`pipeline:last_report_day` on a server, `last_report_day` in the state folder's marks on Vercel). On Vercel nobody
pressed Run the analysis now this week, or the chain ended before the run that sends it. A run that started before
Sunday midnight sends the week it started in; the next run of the new week sends that week's. Two in one week means
`REMITWATCH_REPORT_EVERY_DAYS` is set to another number than 7 (it then spaces the email that many days).

**The Insurers page has no figures, or says they are of an earlier day.** The page is made by every analysis on the server, after
the lists are saved. "Figures of Dec 20. The newer analysis of Dec 22 is not in them" ends with the reason. "The last build stopped
(...)" names the type of the error; the run's log has it under the step `insurer_map`, with its stack. `TooSlow` is the 60 seconds it
gives itself, `WrongTotal` a total that did not come out, with the check's name. "Cut off before its end" means that the run was killed
while it made the map (no memory left, or the server stopped), or that another program held the store: the Data tab's list of runs
says which. The last good figures stay either way, and the lists are not affected. "That run is not finished yet" and "The insurer map
is being made now" need a few minutes. "That run made no map, as a run short of time or memory does" needs nothing once: such a run
puts the map off, for a week at most. When it stays for more than a week, look at the memory figures on the Data tab. "The insurer
map is made by the next analysis" means that there is none yet: press Sync and analyse now on the Data tab. That press makes it
even after a build that stopped. Bigger wins, Contracts and Ask show the same figures, and say so too when they are behind. The
serverless site has no map and says where the server's is.

**A price or a percent on the Insurers page looks wrong.** Open the code on the plan's page: it shows how many payments the price was
read on, and "the lines behind a price" lists them. The same amounts come from detection's own prices, so an item on the Worklist
would be wrong in the same way: report the plan, the code and what the insurer's own letter or contract says. Compare months before
comparing totals: this page counts by the month of the payment, Providers by the day of the visit, and "Average paid by payer and code"
averages every payment under a payer's name. Every build counts its lines and its dollars again from the store and saves nothing when they
differ, so a wrong figure is a wrong reading of a price, not a line left out. To check the whole map, work it out a second time on a copy of
the store (section 4) with `plans/tools/insurer_map/check_insurer_map.py`, which reads the raw remittances and shares none of the map's code.

**A page of the Insurers tab says that the last analysis could not work something out.** The price changes, the clinicians not set up and
the surgery center's figures are each made on their own, after the prices. When one of them stops on an error, only its page is empty. The
page says so with the type of the error in brackets, for example "The last analysis could not work out these signs (KeyError). The rest of the
map is right. The next analysis tries again." The run's log has the error with its stack under the step `insurer_map.insurer_moves`,
`insurer_map.insurer_signs` or `insurer_map.insurer_center`, and meta `imap:info` keeps the type under `parts` ('' for a part that was made). An
empty page without that sentence is a true "nothing found". Once, there is nothing to do. When the next analysis says the same, it is a
code bug: send the diagnostic bundle. When the whole map was not made, see "The Insurers page has no figures" above.

**A price change on the Insurers page is not one.** A change needs 5 payments or more at full price on each side of a day, 60% of each
side at one amount, the two amounts more than 1% apart, and no more than one payment in 10 on the wrong side (`remitwatch/insurer_moves.py`,
`changes`). It says that the amount changed, never why. Open the code on the plan's page, press the price, and look at the lines on both
sides of the month. What can look like a change: payments of a new group of patients that is priced apart under the same plan name; one
clinician who left and another who began, where the plan pays the two differently and neither the remittances nor your claims name them (where
they do, it is told as no change); a run of payments that the insurer got wrong (where the Worklist asks for the difference, the row says so). On fewer than 20 payments since, the row asks it itself: "few: a change, or a
mistake?" The alerts "Rate cut" and "Rate rise" are another reading (all of a payer's payments together, by the day it paid:
`alerts.rate_rule`), so one can show a change that the other does not. A change that the lines do not show is a rule to fix, test first, with invented days and amounts (tests/test_insurer_moves.py). The Worklist does not go by these changes: detection keeps reading the price of the whole year, so no item
comes or goes with one.

**A contract says "No plan on file fits it any more".** It is then compared with nothing, and its fees are still on its page. A
contract is for one plan, one price list, or every plan of one kind of an insurer, and that is looked up in the newest figures each time:

- One plan: it now has fewer than 11 patients and is added up with the small plans, or it now sends another plan name or number.
- One price list: the insurer's plans are priced in other groups than before.
- Every plan of an insurer: none of that kind has paid in the months on file.

Find the plan on the Insurers tab. If it is there under another name, add the contract again for it and remove the old one. If it is one of
the small plans, add the contract for its price list or for every plan of the insurer.

**Most payments differ from a contract.** The page then says "Most of them were another amount. The fees may be another plan's, or its dates
may be wrong." Take three codes with many payments, hold "Its fee" against "Usually allowed" and the paper, and go through these in order:

1. The fee is not the one on the paper: a column was read for the wrong thing (the office's fee for the facility's, or your own charges for
   the fees). Add the file again and choose the columns yourself.
2. The fee is right, and the payments are of another year's prices: correct the dates. For a percent of Medicare's fee, look at "Of which
   year" too.
3. Every code is off by about the same share: the percent is wrong (110 means 110%, not 1.1), or the contract is another plan's.
4. Only PAs and NPs are off: look at their percent on the contract's page.
5. All of that is right: the insurer pays by other prices than the ones it agreed to. Ask it which fee schedule it has for you, and since when.

A payment of a procedure at about half can be the second procedure of a day. Where the remittances show another procedure of that patient
that day, a payment of 47% to 53% of what the plan pays for the code, of the fee, or of your own charge where that is lower than the fee is
counted beside the check and never called short. Where they do not, it shows as short: open the claim before you ask. Where the plan pays that
amount for the procedure alone too (at least one in five of its payments of that amount), it is the plan's whole price, and the payments are
short. A procedure the insurer refused is no other one, nor is the surgery center's own bill for the room. Several of one procedure on one
line, the first paid in full and the others at about half, are counted beside the check too.

**A contract's file cannot be read, or its columns were guessed wrong.** What the page says is one of a fixed set of sentences
(`remitwatch/contracts.py`), each with what to do: save an old .xls as .xlsx, take the password off, ask for a spreadsheet where a PDF holds
only pictures of its pages, give only the pages with the fees where the file is too large, write 72.50 where the amounts say 72,50. None of
them repeats anything from the file. Where the page took a column for the wrong thing, choose the right one beside it. Where it took none for
the fee, it was not sure, and it leaves that choice to a person:

- Two columns could be the fee, or one more column holds amounts and its heading does not say what they are: the old rates beside the new
  ones, a PA's beside a physician's, a fee for the reading alone. A heading that says charge, Medicare, units, days, limit or patient does
  not make it ask.
- The title over the fees names one place of service alone. Say whether they hold at the office, at a facility or everywhere.
- The file has fees for different plans under titles of their own. Choose the column of the fee when the largest table is your contract's.
  When it is not, give a file with your contract's fees alone.

A file is read table by table, each by its own headings, and the columns you choose are those of the largest one. The rows the page left out
are counted by reason with their row numbers, so look those up in the file. A row is left out for one of these:

- The code: it has none, or several at once, or its code stands among other words. It has another modifier than 26 or TC.
- The words beside it: they say that the fee is for the reading or the technical part alone, that it is a percent of another price, or that
  it is for several units. The row's place of service is not plainly the office or a facility.
- Whom it is for: another column gives the fee to some only, such as one specialty, a PA or NP, one state, one plan, or up to an earlier day
  than the other fees. Give only the rows of your own contract.
- The amount: it is missing, zero, below zero, no number or over $100,000, or a line of text ends in a number without cents. The row has
  another number of amounts or columns than the others.
- The code stands there with two fees. Then neither is used.
- Its table: it stands above the headings of the fees, under a title for other plans, or in another table whose columns are not sure.

A PDF table can come out with its columns run together: ask for a spreadsheet, or paste the rows. Nothing is saved before "Save as a draft",
so a wrong reading costs nothing.

**The first run after the release that finished the insurer map (December 2026) makes EMA's summaries again.** That run shows more time in
the step `ema_refresh`, once. EMA writes an answer's allowed amount on every row it posts of that answer, and the store's summaries added
them up. A payment posted in three rows read three times too high. They hold one answer's amount now (`ema_ledger.KEEP_RULE` 6), so the
summaries are made once more from the posting ledger: a minute or less on a year and a half of postings, on the server. Nothing has to be
read or uploaded again. An item that only EMA shows can be worth less afterwards, where its amount had come from that sum. Meta
`ema:keep_rule` says by which rule the summaries were made. To make them again by hand, on the server:
`python -m remitwatch.cli ema-reports --summarize`.

**The Data tab says "The self-checks could not be read just now"** in "Running on its own" while the other panels show.
The stored self-check summary could not be read; the error is logged under the step `ops:selfcheck` with its stack.
The next run writes the summary again; if it stays, the diagnostic bundle has the error for the maintainer.

**Money on the table looks wrong.** The figure is the self-audit's own rules over the raw tables, never detection's, so
it can disagree with the lists: that is what it is for. Open the kind's "No item" list: each line says how RemitWatch
holds it (no item, or the item it closed or let expire by itself, which opens). A line no item works that should not
count is a rule to fix in remitwatch/selfcheck.py (`_cov_*`), test first with invented data on the three store kinds
(tests/test_money_table.py, tests/test_audit_money_rules.py); one the lists should hold is a detection rule to fix. A kind whose feed is behind shows its
blind dollars in "Cannot check", with the lines the check found and cannot judge until newer files come: bring the feed up to
date, and the next audit judges them.

## 4. Reproduce on a copy

Never on the live store, and never with the live feeds, the fax line or mail on. The copy holds patient data: it stays
on the server (or a machine the practice allows for patient data) and is deleted afterwards. Check out the commit the
runs used (bundle.json, `code.commit`; /api/health shows what each site runs).

Server:
1. A copy: `sudo docker compose exec app python -m remitwatch.cli backup --dir /data/scratch` (or the newest file in
   /data/backups), then `sudo gunzip -k /data/scratch/remitwatch-<stamp>.sqlite.gz`.
2. One cycle on the copy with Dropbox, TriZetto, the fax line and mail switched off for that command:
   `sudo docker compose exec -e REMITWATCH_FAX_SENDER=none -e TRIZETTO_SFTP_USER= -e DROPBOX_REFRESH_TOKEN= -e SMTP_HOST= -e ALERT_WEBHOOK_URL= app python -m remitwatch.cli --db /data/scratch/remitwatch-<stamp>.sqlite cycle --skip-sync --no-email --force-detect`
3. Detection alone: `python -m remitwatch.cli --db /data/scratch/remitwatch-<stamp>.sqlite detect`. The copy's logs go
   to /data/scratch/logs, not the live ones.

Serverless:
1. Copy the state folder (Dropbox, /RemitWatch-state) to a local folder.
2. In a shell with none of the site's settings, run the cycle on the copy with no Dropbox client:
   `python -c "from remitwatch.state import LocalState; from remitwatch import cloud; print(cloud.run_cloud_cycle(LocalState('<copy>'), None, email=False, force_detect=True))"`
3. Its logs are in <copy>/logs. Measure memory the way Vercel limits it: the run's manifest has peak_mb per step.

## 5. Where the logs live and for how long

| | server | Vercel |
|---|---|---|
| event log | /data/logs/events-YYYY-MM-DD.jsonl, written as the run goes | in the run's file, written when it ends |
| manifests | /data/logs/runs-YYYY-MM-DD.jsonl | logs/runs/YYYY-MM-DD/<run_id>.jsonl.gz in the state folder |
| packing | gzipped once the day is over | one gzipped file per run |
| kept | 180 days, then 512 MB at most, oldest first | 90 days, then 100 MB at most, oldest first |
| in the store | run_log (200 days), item_decisions (400 days), repair_log (200 days) | the same, in the store image |
| platform log | the container's log: the progress lines | Vercel's function log: one line per run (run id and outcome) |
| run in progress | logs/open/<run_id>.json, rewritten at each step | the same in the state folder, at each step and every 20 s within one |

Dropping old logs is itself logged (event logs_pruned). Logs are never in git (data/ is ignored).

## 6. Tests

Four environments, all must pass before a release (CLAUDE.md says why each exists): the newest Python with a recent
SQLite; the same with the newest libraries; Python 3.12 with SQLite 3.45 (AWS and CI); Python 3.11 with SQLite 3.40.0
(Vercel; `uv python install 3.11.1`). Plus `node tests/calc_model_check.js` and `node tests/lab_review_check.js` when
pages changed. The logs, repairs and bundle have their own tests: tests/test_runlog.py, tests/test_repair.py,
tests/test_diagnose.py.

## 7. Release the fix

A branch, the full suite in the four environments on a clean checkout, then push to main (both sites deploy). Check
/api/health on both sites for the new commit, then the next run's outcome in the Data tab and its log.
