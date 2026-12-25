# Running RemitWatch on Vercel

**This site is being retired** (the owner's decision of 22 Dec 2026): the server does everything it did. How to turn it
off, and what to check first, is in [SERVER_RUNBOOK.md](SERVER_RUNBOOK.md), "Turning the Vercel site off".

Pushing to `main` deploys the site on Vercel. Vercel keeps no files between requests and has no long-running process, so
on Vercel the app runs in its serverless mode: the store lives in a private folder of the practice's own Dropbox and each
update is one time-boxed run. Nothing else has to be hosted.

**This site analyses only when someone presses for it** (the owner's decision of 2026-11-26). Nothing on a schedule, no
Dropbox notification, no upload and no page that opens starts an analysis here: a signed-in person presses "Run the
analysis now" on the Data tab. The practice's server analyses on its own every day, sends the faxes, reads TriZetto and
sends the mail, and it is where the billers work: what is recorded on this site (a status, a note, an upload) stays on
this site and is not on the server. Every page here says when this site last analysed and that it analyses only on a press.

The other way to run it (a small VM with a disk, `docker compose up`) is in [OPERATIONS.md](OPERATIONS.md). The dashboard,
the detection rules and the numbers are the same in both.

## What you need to set

All of these go in Vercel, project, Environment Variables, for Production. Vercel reads them only when it deploys, so
redeploy after every change.

| Name | Where the value comes from | Needed |
| --- | --- | --- |
| `REMITWATCH_PASSWORD` | Made up, 12 or more plain letters and digits. The dashboard password. The site stays locked until it is set and long enough. | Yes |
| `REMITWATCH_USER` | The dashboard's user name. Left out, the default that `/setup` names is used. | No |
| `CRON_SECRET` | Made up, 16 characters or more, no spaces. The run a press starts, the site's own follow-up runs and the fax line's daily call present it. | Yes |
| `DROPBOX_APP_KEY` | Dropbox Developer Console, the app's Settings tab | Yes |
| `DROPBOX_APP_SECRET` | Same tab | Yes |
| `DROPBOX_REFRESH_TOKEN` | The Connect Dropbox step on the site's `/setup` page | Yes |
| `DROPBOX_ROOT_PATH` | The data folder. Default `/Trizetto Data`. | No |
| `DROPBOX_PATH_ROOT_NS` | Only for a Dropbox team space. `/setup` shows the number when it is needed. | Sometimes |
| `REMITWATCH_OWNER_PASSWORD` | Made up by the owner, 12 or more plain letters and digits, different from the dashboard password. When it is set, what each clinician is doing (the Providers tab, and lines billed per clinician on Who and what) shows only after this password is typed into the Providers tab. Everyone keeps the same login and every other tab. Without it, everyone who can sign in sees those figures. | No |
| `REMITWATCH_SHOW_PHI` | `1` shows each patient's name and member number in the work queue, the search box, the claim detail and the CSV export, to everyone who can sign in. Left out or `0`, patients show as initials and the billers look each one up in EMA by the claim ID shown beside it. `0` hides names on the screens and in the export only: an appeal packet PDF carries the name and member number for anyone who can sign in. A long random `REMITWATCH_PASSWORD` and Vercel's business associate agreement are needed in both settings. | No |
| `REMITWATCH_STATE_PATH` | Where the site keeps its own files in Dropbox. Default `/RemitWatch-state`. | No |
| `REMITWATCH_MAX_SECONDS` | Time allowed for one run. Default 240, one minute under the function limit in `vercel.json`. | No |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM`, `SMTP_STARTTLS`, `REPORT_TO` | Outgoing mail, for alerts and the weekly summary (`SMTP_STARTTLS=0` only for a mail server that does not use it) | No |
| `ALERT_WEBHOOK_URL` | A chat webhook (Slack or Teams) that also gets the alerts, with no patient data | No |
| `APPEAL_EMAIL_DOMAINS` | The domains appeal packets may be emailed to, comma separated. Until it is set, packets can be downloaded but not emailed. | To email packets |
| `APPEAL_EMAIL_TO` | Where a packet is emailed when nobody names an address | No |
| `PRACTICE_NAME`, `PRACTICE_ADDRESS`, `PRACTICE_TIN`, `PRACTICE_NPI`, `PRACTICE_PHONE`, `PRACTICE_FAX`, `PRACTICE_EMAIL`, `PRACTICE_PTAN` | The practice's legal name, mailing address, tax ID, group NPI and billing contacts, as they should appear at the top of appeal letters. Until they are set the letters show bracketed words in their place. The route card in an item's panel fills the same details (and the Medicare PTAN) into the payer's forms. | For appeal letters and route cards |
| `ANTHROPIC_API_KEY` | Turns on the visit-note review for appeal packets, and the reading of the A/R report's billing notes (each new note read once into fixed facts; the rules decide). The practice's business associate agreement with Anthropic covers it. | No |
| `TRIZETTO_SFTP_USER`, `TRIZETTO_SFTP_PASSWORD` | Leave them out here. The TriZetto feed runs on the server (`docs/TRIZETTO_REQUEST.md`, `configure.sh`), with the login TriZetto issued for RemitWatch, never the Site ID's own. A Vercel site does not read TriZetto even with these set, unless `TRIZETTO_SFTP_SERVERLESS=1`. | No |
| `TRIZETTO_SFTP_SERVERLESS` | `1` lets this site read TriZetto. Only for a deployment with no server reading TriZetto with the same login: each site keeps its own hold on a refused password and its own expiry reminder, so two readers would each send TriZetto a refused password. | No |
| `TRIZETTO_SFTP_PASSWORD_SET`, `TRIZETTO_SFTP_PASSWORD_DAYS` | Only with `TRIZETTO_SFTP_SERVERLESS=1`: the day the password was set (YYYY-MM-DD) and how many days it lasts. Without them no reminder comes before the password expires. | With TriZetto here |
| `TRIZETTO_SFTP_HOST`, `TRIZETTO_SFTP_PORT`, `TRIZETTO_SFTP_DIRS`, `TRIZETTO_SFTP_HOSTKEY` | Only with `TRIZETTO_SFTP_SERVERLESS=1`, and only where TriZetto names another server (default sftp.gatewayedi.com), port or folder, or gives its key's fingerprints. | No |
| `REMITWATCH_BULK_APPEAL` | Leave it unset: faxing many appeals at once (Appeal everything appealable, Appeal by fax on ticked items) stays off until the owner turns it on, once the list measures at least 98% right and the letters have been checked. One appeal a person opens and checks still goes. `1` turns bulk faxing on. | No |
| `REMITWATCH_TZ` | The practice's time zone, an IANA name. Default `America/New_York`. A filing window stays open until midnight there: the lists, the counts, Appeal by fax and the letters' dates all go by that zone's day, never the host's (UTC). Set the same value on the server, if it has one. | No |
| `REMITWATCH_EMA_CLOSES`, `REMITWATCH_STALE_APPEAL_DAYS`, `REMITWATCH_FRESHEN_HOURS`, `REMITWATCH_NO_ANSWER_DAYS`, `REMITWATCH_EMA_STALE_DAYS` | `0` keeps EMA's posted payments as a hint instead of closing items; days after which appeals wait for newer remittances (14); hours after which opening the site starts a run (3); days after a claim was sent before it is listed as unanswered (30); days after which EMA's A/R or Production report counts as old, on the Data tab and in an alert (8, for reports pulled every Monday; more if the practice pulls them less often; set the same value on the server). | No |
| `REMITWATCH_REPORT_EVERY_DAYS`, `REMITWATCH_STALE_DAYS`, `REMITWATCH_ALERT_RECENT_DAYS`, `REMITWATCH_ALERT_BASELINE_DAYS`, `REMITWATCH_NOTE_MODEL`, `REMITWATCH_NOTE_SCRUB`, `REMITWATCH_NOTE_SEND_SCANS` | Tuning, as `.env.example` explains: the weekly summary, the stopped-feed alert, the alert windows, and the note review. | No |
| `REMITWATCH_AR_NOTE_MODEL`, `REMITWATCH_AR_NOTES_PER_RUN` | The A/R note reader: the model (default `claude-haiku-5-5`) and how many new billing notes one run reads at most (default 400; `0` turns the reading off). It reads only where `ANTHROPIC_API_KEY` is set. A run here has 300 seconds: a lower number keeps a first report's reading short, and the rest are read with the next A/R report. | No |
| `REMITWATCH_CHAT`, `REMITWATCH_CHAT_MODEL`, `REMITWATCH_CHAT_EFFORT` | Ask, the question box on every page: `0` turns it off; the model (default `claude-sonnet-5-5`); how hard it thinks (`low`, `medium` or `high`; default `medium`). It answers only where `ANTHROPIC_API_KEY` is set, from this site's own dashboard copy. | No |
| `REMITWATCH_DEFER_DETECT_FILES`, `REMITWATCH_BACKFILL_ZIP` | Tuning of the first load on Vercel (`remitwatch/cloud.py`). | No |
| `REMITWATCH_RETENTION_MONTHS` | The archive's horizon, in months of service: older settled claims leave the store this site holds in memory for an archive in the state folder (`archive/`); Find a claim still opens them. Default 36, never below 24. Set the same value on the server. | No |
| `REMITWATCH_MEMORY_BUDGET_MB` | The memory a run is measured against, in MB. Leave it out: past 80% of the default (2,188 MB, inside the 2 GB function) the memory regulation spreads the work and sheds optional steps, and the archive takes older claims sooner. | No |
| `REMITWATCH_AUDIT_WASTED_ITEMS` | How many new items on Work now that look settled the weekly self-audit allows before it raises its alert (default 10). Any new line with money and no item raises it whatever its dollars. | No |
| `SRFAX_ACCESS_ID`, `SRFAX_ACCESS_PWD`, `SRFAX_CALLER_ID`, `SRFAX_SENDER_EMAIL` | The fax line (SRFax): appeals faxed in one click, payers' answers read and matched, follow-ups every week (OPERATIONS.md, Faxing appeals). `SRFAX_CALLER_ID` is the line's own number; letters give it, so answers come back to it. Faxing also needs every `PRACTICE_` detail. With these set this site shows the Faxes page and opens faxes that came in; it sends only when `REMITWATCH_FAX_SENDER` names it. `SRFAX_URL` only if SRFax gives another address. | To see faxes |
| `REMITWATCH_SERVER_SITE` | The address of the practice's own server site, if it has one. This site's copy of the data holds only the claims that have items, so when Find a claim finds nothing it says so and names this site (or EMA) as the place to look up a paid claim with no item. | No |
| `REMITWATCH_FAX_SENDER` | Which site sends faxes: `server` (the default, also when it is left out), `serverless` (this site), or `none` (faxing paused). Exactly one site sends. Leave it out while the practice's server runs: the server sends. Set `serverless` only on a deployment with no server, and then only here. | To fax from here |
| `MODMED_CLIENT_ID`, `MODMED_PRIVATE_KEY` | Connect ModMed EMA, so the visit note behind an appeal is read from EMA instead of uploaded (OPERATIONS.md, Connecting ModMed EMA). Make the key with `python -m remitwatch.cli modmed-key`. | To read notes from EMA |
| `MODMED_CLIENT_SECRET`, `MODMED_API_KEY`, `MODMED_FHIR_BASE`, `MODMED_TOKEN_URL`, `MODMED_SCOPE`, `MODMED_AUDIENCE`, `MODMED_KEY_ID`, `MODMED_GROUP_ID` | Only where ModMed's registration names other values than the defaults. | No |
| `REMITWATCH_EMA_REPORTS` | Which of EMA's two reports this site reads: `ar`, the A/R report only (the default here); `all`, the A/R and the Production report (the server's default); or `off`, neither. Leave it out while the practice's server runs: the server reads Production. The default here stays `ar` until reading Production on Vercel has passed its release checks. Set `all` only on a deployment with no server: this site then reads Production from files of 60 MB or less, one file per run (zip or gzip the CSV, or upload it in the app, which compresses it). The store this site holds in memory then carries every claim line of Production's service years, with its payments and adjustments, so that each run reads the same lines: about 0.85 KB a line, some 175 MB for 200,000 lines (see Memory and Store size under Limits to know about). A report this site does not read is kept waiting and read once the setting allows. | To read Production here |
| `REMITWATCH_EMA_CLAIM_URL` | The "Open in EMA" link on an item and on the Data tab: an https address with `{claim}` once, where EMA's claim number goes, or `off` for no link. Left out, the address is learned from the claim links in EMA's reports; set it only when they carry none the site can use, with the same value on the server. Like every address of the practice's EMA, it stays out of the repository. | No |
| `REMITWATCH_EMA_PAYER_ALIASES` | EMA payer names to count with a payer group RemitWatch knows, as JSON: `{"the name in EMA": "the payer group"}`. Only for a payer EMA names in a way RemitWatch does not match to that payer's remittances; left out, RemitWatch's own payer rules decide. The same value on the server. The names are the practice's own: never in the repository. | No |
| `REMITWATCH_EMA_RETAIN_DAYS`, `REMITWATCH_EMA_REPORT_KEEP` | Only with `REMITWATCH_EMA_REPORTS=all` here. The first is how many days of service the posting ledger of the Production report keeps, counted back from its newest posting (730 here, never less than 366; 1100 on a server). Do not raise it here: this site's temporary space (512 MB) must hold the ledger and its summaries' work at once, and a Production file that would not fit is held with the reason. Lower it if that happens. The second is how many newer Production files must each cover all of an older one's dates, once they have replaced all its rows, before the copy of it kept from an upload is deleted from the state folder (2). | No |
| `REMITWATCH_UPLOAD_MAX_GB` | The most a file may weigh, in GB, as the Upload page sends it (2). Leave it out: this site reads a file only if it is 60 MB or less as sent, whatever this says. | No |

The rest of `.env.example` (alert windows, letterhead, appeal email limits) works the same on Vercel.

Not on Vercel: `REMITWATCH_ALLOW_OPEN` (it opens a site with no password: a developer's own machine only),
`REMITWATCH_SYNC_INTERVAL_MINUTES`, `REMITWATCH_WEBHOOK_DEBOUNCE_SECONDS`, `REMITWATCH_BACKUP_KEEP`, `REMITWATCH_BACKUP_DIR`,
`REMITWATCH_UPLOAD_DIR` (a server's scheduler, backups and uploads), `REMITWATCH_EMA_LEDGER` (where a server keeps EMA's
posting ledger; this site keeps it in the state folder), `REMITWATCH_DB`, `REMITWATCH_DATA_DIR`, `REMITWATCH_COMMIT` (set
by the server's image), `REMITWATCH_TRIGGER` (set by the server's scheduler), `REMITWATCH_TMP` (a scratch folder for
tests), `REMITWATCH_EMA_STRICT` (`1` is for tests: a check against EMA's reports that fails then stops the whole
analysis; unset, the failure is noted on the Data tab), `REMITWATCH_ARCHIVE_DIR` (a server's archive folder; this site's
archive is the state folder's `archive/`), `REMITWATCH_CYCLE_BUDGET_SECONDS` (the time a server's cycle is measured
against; here a run has `REMITWATCH_MAX_SECONDS`), `REMITWATCH_TODAY` (it stands in for the day in tests and simulations
only: never on a live site). `REMITWATCH_MODE` and `REMITWATCH_STATE_DIR` are only for trying the mode on a laptop
(below).
The `VERCEL*` names the app reads (`VERCEL`, `VERCEL_ENV`, `VERCEL_GIT_COMMIT_SHA`, `VERCEL_PROJECT_PRODUCTION_URL`,
`VERCEL_FUNCTION_MEMORY`, and `VERCEL_AUTOMATION_BYPASS_SECRET` where the production address is protected) come from
Vercel itself: never add them by hand.

## Setup, in order

1. **Dropbox app.** Signed in to dropbox.com as the account that holds the data folder, open
   https://www.dropbox.com/developers/console/apps and click Create app: Scoped access, Full Dropbox, any name. On the
   Permissions tab tick `files.metadata.read`, `files.content.read` and `files.content.write`, then Save changes. On the
   Settings tab copy the App key and the App secret.
2. **First four settings.** In Vercel add `REMITWATCH_PASSWORD`, `CRON_SECRET`, `DROPBOX_APP_KEY` and
   `DROPBOX_APP_SECRET`. Redeploy. Before a password is set, the site's `/setup` page shows one line saying so, and offers
   random values for the first two.
3. **Connect Dropbox.** Open `/setup`, log in (with the user name `/setup` gave in step 2, or `REMITWATCH_USER` if you
   set it), and use the Connect Dropbox box: it links to Dropbox's
   approval page, takes the code Dropbox shows, and returns the long-lived token once. Add it in Vercel as
   `DROPBOX_REFRESH_TOKEN`. Redeploy. The token only carries the permissions ticked when it was made: if you tick one
   later, connect again.
4. **First load.** When every required line on `/setup` has a tick, press Run the first load now. It reads the whole
   folder in several short runs that follow one another. On almost three years of remittances this was two runs and about two minutes
   of computing.
5. **No instant updates here.** This site reads Dropbox only when someone presses Run the analysis now (Data tab). The
   webhook address `/setup` shows is still answered (and checked against the app secret), but a notification starts
   nothing on this site; the practice's server reads new files on its own.

`/setup` checks every setting live and says what to fix. `/api/health` needs no login and shows the version, the commit
and what the runtime offers. The practice's server shows the commit it runs at the same address, so the two sites can
be compared (`docs/SERVER_RUNBOOK.md`, "Which commit runs").

## How it works

- `vercel.json` sends every address to one Python function (`api/index.py`), allows it 300 seconds, and schedules one
  call a day: `/api/cron/faxes` (15:43 UTC: the faxes going out, the payers' faxes in, the follow-ups due; it runs no
  analysis, it does nothing unless this site is the one that sends, `REMITWATCH_FAX_SENDER=serverless`, and never while
  another fax run is going). The daily analysis (`/api/cron/cycle` at 10:17 UTC) was removed on 2026-11-26: an analysis
  starts only from a press. No call in `vercel.json` only keeps the site healthy, so none other is kept.
  `public/` exists so that Vercel serves nothing else from the repository.
- **The press.** "Run the analysis now" (the Data tab, panel "Analysis on this site"; the first load on `/setup` is the
  same press) calls `POST /api/ops/run`, which starts the same chain the daily call started: `/api/cron/cycle` with
  `CRON_SECRET`, the analysis forced so the lists move with the day even when no file arrived. A second press while a run
  holds `lock.json`, or in the 90 seconds before the asked-for run has taken it (`press.json`), says a run is already
  going and starts nothing. When the site cannot start the run, the press says why: `CRON_SECRET` not set (503), its
  own call refused (a protected production address needs `VERCEL_AUTOMATION_BYPASS_SECRET`), the state folder out of
  reach, or a network error (502). The route is not there on the server, which keeps its own schedule.
- **The chain's last run.** After a run of the chain has analysed, one more run follows (`tidy`) when the work only a
  run that does not analyse does is due: the archive's pass (at most once a day; at once when the memory regulation asks
  for the tighter horizon), the provider tables and the Results figures the analysis had no time left for (a weekly email
  due then waits for this run), and the weekly self-audit, once per ISO week (Monday to Sunday): the first press of a week
  has its weekly email wait for it, so the email carries this week's money on the table, however early in the week the
  press comes; a later press that week sends no second email (`REMITWATCH_REPORT_EVERY_DAYS` set to another number than 7
  spaces the email that many days instead). It analyses nothing unless new files arrived meanwhile, and the chain ends there. The
  self-audit runs only here: someone has to press Run the analysis now at least once a week, or Results, Today, the
  Data tab and the email say "Not measured this week" beside the last figure.
- **What a run could not check.** The memory regulation still applies to a pressed run (it hands the analysis to a fresh
  run, sheds optional steps, archives older claims sooner). When a run ends with the analysis still to come, its status
  (`status.json`, `unchecked`) says why it was handed on (memory, time, a large batch, a Production file), how many
  open items and how many dollars were not checked against the files read since the last analysis, and the remittance
  claims read since then with the dollars of their charges the payers did not pay (no list shows them until the analysis
  runs); or, when nothing new was read, that the lists stand as that analysis left them. Every page shows it until a run
  has analysed. `status.json` also keeps `analysed`: when this site last analysed, by which run, and the open items it
  left on the lists.
- **A run that stops before it finishes.** A run that runs out of time or hits an error saves nothing (the store is
  saved only at a run's end). The Data tab's panel then says so, why, and how many open items and dollars stand as the
  last analysis left them; the header says it too. So does a run the platform stopped (out of memory, or its 300
  seconds), which writes no status at all: once its lock is seven minutes old the pages read it as stopped, and the
  next press takes the lock over and counts the run once in the memory regulation. A chain that stopped after its 30th
  run is said the same way. No run comes here without a press: press Run the analysis now to carry on. Press Run the analysis now to try again; if it stops again, make
  the file for Claude in the Logs and diagnostics panel. Measured on 2026-11-26 on a copy of the live image (722 MB in
  memory): the pressed analysis used about 128 CPU seconds and peaked near 1.9 GB, inside one run. With EMA's A/R and
  Production tables in the image (893 MB) it needed about 280 CPU seconds and 2.3 GB, more than one run has: keep
  `REMITWATCH_EMA_REPORTS` at its default here while the server reads Production.
- **A pressed analysis may no longer fit in one run.** Measured on 2026-12-22 on the same copy, two runs side by side on a
  test machine: the analysis step alone took 368 seconds with the release of that morning, and 202 seconds with the one
  after it, which reads once what this host's store has no index for. Both used 2.17 GB. A run here has 300 seconds and
  2 GB, and in November this site ran about 1.75 times slower than a test machine, so expect about 350 seconds here. No
  analysis has run on this site since 2026-11-24, so nobody has seen it stop yet. A run that stops saves nothing and the
  page says so: the lists stay as they were, and the server, which has neither limit, is not affected. Work from the
  server. Vercel's Pro plan has the room, 800 seconds and 4 GB: set `maxDuration` in `vercel.json` to 800,
  `REMITWATCH_MAX_SECONDS` to 740, `REMITWATCH_MEMORY_BUDGET_MB` to 4000, and the function's memory in the project's settings.
- Keep `"framework": null` in `vercel.json`. Under Vercel's FastAPI preset the function is given the rewritten path, so
  every request would arrive as `/api/index`.
- Vercel refuses to build when `CRON_SECRET` has a space or a line break at either end.
- One run (`remitwatch/cloud.py`): take a lock file, download the store (`store.sqlite.gz`), apply what people recorded
  since the last run, list what is new in the data folder, ingest it, detect, raise alerts, save the store, save a small
  copy for the dashboard built from it (`serving.sqlite.gz`), send mail, write the status, release the lock.
- After detection the same run rebuilds the provider tables (`remitwatch/activity.py`): about seven seconds on the full archive and
  no more memory, because it runs once detection has given its memory back. They are also rebuilt once, with no new file, after a
  release that changes how they are built.
- The store is saved first because it is the record. If a run dies between the two saves, the next run sees that the
  dashboard's copy is behind, or was made by a different build of the app (`serving.json`), and rebuilds it. Mail goes out after both saves, and what was sent is kept
  in its own small file (`notified.json`), so a failed save or an idle run cannot send the same alert or report twice.
- A run stops ingesting at half its time and saves. If there is more to do it starts a fresh run of itself and returns
  (the chain a press started goes on by itself: that is not a new analysis started on a schedule).
  That relies on Vercel finishing a request's work after the caller hangs up. It does: checked on the live site on
  2026-11-12 (six seconds of work completed after a caller that left at 1.2 seconds).
  Detection is left to a fresh run after a large batch, because a new process starts with clean memory.
- Runs follow one another only while they are getting somewhere, and at most 30 times in a row. A file that cannot be
  read (a damaged spreadsheet, a file over 60 MB, one Dropbox will not release) is noted on the Data tab, remembered and
  passed over until it changes. A download that merely timed out is tried twice more, a minute and a half apart, and
  then left to the next press.
- The dashboard never waits for a run. Each instance downloads the dashboard's copy, looks for a newer one every 45
  seconds, and lays the journal of recent status changes over it. A status change is one small file in `actions/`.
- Appeal packets are stored as two files each under `packets/`.
- A Dropbox webhook is verified by its signature, then answered. It starts no run on this site (the owner's decision 1);
  an upload finished in the app waits in `intake/` for the next press, which reads it first, and so does a held EMA
  report a person applies.
- A status change recorded for a finding the store does not hold yet is kept in the journal and tried again after
  each detection, for a week.
- `/api/health` runs a self-test once per process: an empty store held in memory, grown, saved, reopened, and the
  dashboard's copy built from it. It shows whether this host can run the mode at all.
- An instance that has just started and cannot reach the state folder answers "could not reach its storage" rather than
  showing an empty dashboard. One that already holds a copy keeps serving it and reports the error on the Data tab.

## Access

- One shared login (`REMITWATCH_USER`, or the default `/setup` names). Ten wrong passwords from one address lock that
  address out for ten minutes. Without `REMITWATCH_PASSWORD`, or with one shorter than 12 characters, the site serves no
  data and `/setup` says why.
- Optionally a second password for the owner (`REMITWATCH_OWNER_PASSWORD`), typed into the Providers tab. It is not a login: the page sends it with the provider
  calls and forgets it on Lock, on leaving or reloading the page and after half an hour without use.
- What the owner's password does and does not do: it keeps the provider figures off the dashboard for people who have only the dashboard login. It does not
  encrypt anything. The same tables are in the site's state folder in Dropbox (`serving.sqlite.gz`), next to the remittances they are built from, and the password
  itself is a Vercel setting. So: the owner types the value into Vercel personally and marks it Sensitive, and the state folder lives where staff cannot open it.
- Both brakes (ten wrong logins, ten wrong tries at the owner's password) count per address and per running copy of the site. Someone on the same office network
  can therefore close the tab to the owner for ten minutes at a time by guessing; the owner can still open it from another network, and nothing else is affected.
- Add the settings for the Production environment only. A preview build of another branch that was given them would
  hold the Dropbox token; the app refuses to run a cycle on a preview build either way, and a preview build never sends
  faxes.
- No page can be framed by another site, answers with data are marked not to be stored, and the run address accepts the
  login only from the site's own pages.

## Limits to know about

| Limit | Value | What it means here |
| --- | --- | --- |
| Memory | 2 GB on Vercel's standard function (the only size on the Hobby plan). 4 GB with Function CPU set to Performance (Pro plan). | A full re-analysis of the live store (420K service lines, November 2026) peaked at 1.37 GB; measured again on 2026-12-22 it needs about 2.1 GB, which may be more than a run has (above, "A pressed analysis may no longer fit in one run"). It grows with the archive, about 3 KB per line and 13K lines a month: the 2 GB limit is near 640K lines, around early 2028. `/setup` and the Data tab show the last run's peak. |
| Time | 300 seconds per run | The run budget is 240 seconds and the work is split across runs. A pressed analysis of the live store took 170 to 240 seconds of it in November 2026 (about 128 CPU seconds), so a press often hands the analysis to the chain's next run; measured again on 2026-12-22 the analysis alone takes about 200 seconds on a test machine, so about 350 here, more than one run has. A statement still running at 240 seconds is stopped and the run ends with an error on `/setup` and the Data tab, rather than being cut off by the platform. |
| Upload size | 4.5 MB per request | A visit note uploaded for an appeal packet can be 3 MB at most on Vercel (15 MB on a VM). |
| Scheduler | Once a day on the Hobby plan | Used only for the fax line's daily call. This site analyses only on a press (the owner's decision 1): neither a schedule nor a Dropbox notification starts an analysis here. |
| Store size | 1 GB uncompressed (SQLite's limit for a database held this way) | The store is about 0.5 GB today. |

A run that is killed (out of memory or time) leaves its lock behind. The next press takes it over after seven minutes,
and the header, the setup page and the Data tab say that a run stopped without finishing.

## Agreements

Remittance files, the store and appeal packets contain patient information. On Vercel the store passes through Vercel's
function memory and is kept in Dropbox. Vercel signs a business associate agreement only on its Pro plan (as a paid
add-on) and Enterprise, and its Hobby plan is not offered for commercial use. Dropbox signs one on its team plans. Check
both before real data goes through this deployment, and see [OPERATIONS.md](OPERATIONS.md) for the VM alternative. The
fax line (SRFax) and Claude (Anthropic: the note review, and the payers' faxes read) need their own agreements too;
README.md, "PHI", lists where patient data goes.

## Trying it without Vercel

```bash
REMITWATCH_MODE=serverless REMITWATCH_STATE_DIR=/tmp/rw-state REMITWATCH_PASSWORD=a-long-local-password CRON_SECRET=0123456789abcdef \
  uvicorn remitwatch.api:app
```

`REMITWATCH_STATE_DIR` keeps the state in a local folder instead of Dropbox. `scripts/cloud_bench.py` runs the cycle one
process per run against a folder standing in for Dropbox and reports the time and peak memory of each.
