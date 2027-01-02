# Operations: set up once, then it runs itself

## 1. Where to run it

The store, the Dropbox mirror and the appeal packets hold patient information. Run it on a host covered by a business associate agreement (BAA).

Recommended: one small virtual machine in AWS, Google Cloud or Azure. For AWS, `docs/AWS_SETUP.md` walks through it with a
template that builds the server (`deploy/aws/remitwatch.yaml`), a script that asks for the settings
(`deploy/aws/configure.sh`), and `python -m remitwatch.cli import-cloud`, which moves a Vercel site's data over once.
`docs/SERVER_RUNBOOK.md` is the short version for whoever runs the server: the settings, the commands, the move and its
proof (`compare-cloud`), and the backups. All three sign a BAA at no extra charge (accept it in the account before loading data). Size it at 2 vCPU and 4 GB of memory, because a detection run on the full archive peaks at about 2 GB, with a 20 GB encrypted disk. That is roughly $25 to $35 a month. Install Docker and run `docker compose up -d`; the compose file starts the dashboard, its scheduler and Caddy for HTTPS.

Alternatives that cost more and need less administration: Fly.io with its compliance package, or Render on its HIPAA plan. Check current pricing; in November 2026 they were about $99 and $499 a month.

Vercel also works, and a push to `main` deploys there: the app keeps its store in a private Dropbox folder because Vercel has no disk. Setup and limits are in `VERCEL_SETUP.md`. The Vercel site analyses only when a signed-in person presses "Run the analysis now" on its Data tab; nothing there runs on a schedule (the owner's decision of 2026-11-26). The server analyses by itself every day and sends the faxes and the mail. Each site keeps its own store: **the billers work on the server's site**, because a status, a note or an upload recorded on the Vercel site is not on the server. Two things to weigh: a run needs about 1.4 GB of the 2 GB a standard Vercel function has (the archive adds about 3 KB per service line, so this lasts to around early 2028), and Vercel signs a BAA only on its Pro plan (a paid add-on) or Enterprise.

Not suitable: GitHub Actions for the scheduled job (no BAA), or a workstation that sleeps.

Four other agreements to confirm:

- Dropbox: the remittances already sit there. Dropbox signs a BAA on its team plans only.
- Email: alert and summary emails carry payer names, counts and dollars, never patient data. Appeal packets do carry patient data, so send them through a mail service under a BAA and keep `APPEAL_EMAIL_DOMAINS` set to the practice domain.
- Anthropic: the visit-note review (section 6) and the reading of payers' faxes. A fax that comes in is sent to Claude whole, as the payer sent it, with the patient's name and numbers on it.
- SRFax: appeal packets go out through it with the patient's name, member number and visit note. Sign its BAA before the `SRFAX_` settings are added.

The site serves no data until `REMITWATCH_PASSWORD` is set, on a server as on Vercel: every page goes to `/setup`, which says what to do. `REMITWATCH_ALLOW_OPEN=1` opens it without a password, for a developer's own machine only.

## 2. Dropbox app credentials (15 minutes, once)

1. Go to https://www.dropbox.com/developers/apps and create an app: Scoped access, Full Dropbox (the `Trizetto Data` folder is a shared folder mounted in the owner's Dropbox).
2. Permissions tab: enable `files.metadata.read` and `files.content.read`. Submit.
3. Settings tab: copy the App key and App secret into `.env` (`DROPBOX_APP_KEY`, `DROPBOX_APP_SECRET`).
4. Run `python -m remitwatch.cli oauth`, open the printed link while logged in as the Dropbox account that can see `Trizetto Data`, approve, paste the code. The command prints `DROPBOX_REFRESH_TOKEN=...`; put it in `.env`. Refresh tokens do not expire unless revoked.
5. If the folder is in a Dropbox team space rather than a personal account, set `DROPBOX_PATH_ROOT_NS` to the team root namespace id. Leave it empty otherwise.

## 3. First load (once)

A server moved from Vercel has nothing to load: `import-cloud` brought the whole store over (`docs/SERVER_RUNBOOK.md`). On a new host, start the site:

```bash
sudo docker compose up -d
```

Its first cycle starts about 45 seconds later and, with an empty store, mirrors the whole folder (about 112 MB of remittances), ingests everything, runs detection and the alert checks. It takes a while the first time. To run it again by hand, in the app's own container so the deploy and the app see it: `sudo docker compose exec app python -m remitwatch.cli cycle --full` (skipped while another cycle runs: try again when that one ends). If `Trizetto.zip` holds history that is no longer in the folder, unzip it into the mirror (`/data/dropbox/Trizetto Data/Trizetto/`) before the site's first start.

## 4. Keeping it current

Nothing to do. While the dashboard runs it does one cycle every `REMITWATCH_SYNC_INTERVAL_MINUTES` (60 is a good value). A cycle is: list what changed in Dropbox, download it, ingest it, re-run detection if anything new arrived, run the alert checks, send new alerts, and send the summary report when one is due. Cycles are idempotent and cannot overlap. When Dropbox fails part-way through a listing, the files already downloaded are still read in the same cycle. A spreadsheet in the folder that is none of the five EMA reports RemitWatch reads (the three weekly exports, the A/R and Production) is not read, and nothing from it is stored: the cycle's log says "Not read".

For updates within a minute of an upload, add a webhook in the Dropbox app console (Settings, Webhooks): `https://YOUR-HOST/api/dropbox/webhook`. Dropbox verifies the address once and then calls it whenever a file changes. Calls are checked against the app secret.

The header of every page shows how far the remittances reach and whether sync is on. The Data tab shows the last cycle and has a "Sync and analyse now" button. If no new remittance arrives for `REMITWATCH_STALE_DAYS` days, an alert says so; that usually means the TriZetto download or the Dropbox upload stopped, not that the payers stopped paying.

How far the remittances reach is the day most payers' remittances are current through, not the newest payment of any one payer: one stray file (a small payer, an adjustment, a file dated in the future) does not make the whole feed look current. Weeks of files that are missing do not either: when no payer paid for more than a week in a row and newer remittances follow, the remittances reach only the last day before that gap, and every page keeps saying so until the missing weeks are read, or until more than five weeks of remittances have come in after the gap (it is then history: the weeks since are in, and the missing ones may never come). The stale-feed alert, the Data tab's feed check and the hold on faxes then name the dates, for example "No remittance from any payer between 2026-10-10 and 2026-11-15: put those weeks in the folder (the newest remittance is 2026-11-20)." Put every week in the folder, none skipped.

Opening the dashboard on the server also looks for new remittances when nothing has for `REMITWATCH_FRESHEN_HOURS` hours (3 by default): a run starts in the background (TriZetto, Dropbox, the analysis) and the page redraws itself when it has brought newer payments. Nobody has to press Sync. The Vercel site does none of this by itself: it analyses only when someone presses "Run the analysis now" on its Data tab, every page there says when it last analysed, and when a pressed run had to leave the analysis for a later run (the memory limit), the page says how many open items and dollars it could not check.

### TriZetto direct

Remittances can come straight from TriZetto instead of through the Dropbox folder: the server reads TriZetto's SFTP server on every run, with a login TriZetto issues for RemitWatch, so a claim the payer paid leaves the lists within hours, with nobody copying files. The Dropbox folder can stay as it is (a file read from both is stored once). Only the server reads TriZetto. A Vercel site does not, even with the login set there, unless `TRIZETTO_SFTP_SERVERLESS=1`, which is only for a deployment with no server reading TriZetto with the same login: each site keeps its own hold on a refused password and its own expiry reminder.

What to ask TriZetto, word for word, is in `docs/TRIZETTO_REQUEST.md`: an email the owner sends the practice's TriZetto
administrator, with one written request inside it for TriZetto (no phone call). In short: a second SFTP login of its own
that gets a copy of every 835 (or a separate login such as a child Site ID, on the same terms), how ModMed collects the
practice's remittances, what the feed needs to run unattended, and the missing remittances re-sent to that login only.
Nothing in it may change what ModMed gets: not the existing SFTP password, not the Remittance Advice Settings ("Auto
Generate Remittances"), and nobody downloads a remittance again or re-sends one in the portal, neither one it shows as
archived or already downloaded. Files that are new are downloaded the usual way until the new login brings them.

1. When TriZetto sends the login: `sudo bash /opt/remitwatch/deploy/aws/configure.sh`, TriZetto section:
   `TRIZETTO_SFTP_HOST` and `TRIZETTO_SFTP_PORT` (only if TriZetto names a server other than sftp.gatewayedi.com, or a
   port other than 22), `TRIZETTO_SFTP_USER`, `TRIZETTO_SFTP_PASSWORD`, how long the password lasts,
   `TRIZETTO_SFTP_DIRS` (the folder the 835 files are in) and `TRIZETTO_SFTP_HOSTKEY` (the fingerprints TriZetto gives:
   a server has one per key type, so paste them all, separated by commas; SHA256:... or the older MD5:... form, a
   key-type word in front is fine).
2. On `/setup`, press "Test the TriZetto connection" once: the server and its key, the sign-in, the files there and one
   remittance read.

It only reads: nothing on TriZetto's server is moved, renamed or deleted, and TriZetto's own text reports (.DAT) are not
opened (a download of one starts the next report). The server's key is kept the first time unless `TRIZETTO_SFTP_HOSTKEY`
is set; a different key afterwards stops the connection before the password is sent. A `TRIZETTO_SFTP_HOSTKEY` with no
fingerprint that can be read stops the feed before it connects. A server offers its favourite key type first: when that
is not the type listed or kept, its other key types are asked for before the key is called wrong. Every SFTP call has a
30-second limit, and a watchdog closes the connection at the run's deadline: the files read by then are kept, and the
next run reads the rest. The server has a fixed address (written in the runbook kept outside the repository), so an address TriZetto has to allow is no
obstacle.

The password. The feed signs in with the login TriZetto issued for RemitWatch. TriZetto's own SFTP login is usually the
Site ID, with one password for the account, and the practice's billing system (ModMed) may sign in with it: that login
is used only after ModMed has confirmed it is safe (`docs/TRIZETTO_REQUEST.md`, step 3). What protects the login:

- A refused password is not tried again for a day. TriZetto locks a login for an hour after repeated failed sign-ins, and
  a locked Site ID login would stop ModMed's claims and remittances too. After a refusal (TriZetto's own answer to the user
  name and password, however the server asks for it; a sign-in that timed out or a line that dropped before any answer is
  the network and holds nothing; a sign-in that worked but whose file service was refused ends a hold) nothing signs in
  with the same user name and password for 24 hours, then once more (TriZetto may have switched SFTP on since). Two
  sign-ins in a row that did not finish (a server may hang up instead of saying no) hold the feed for 6 hours, and Today
  says so. A typed-answer (keyboard-interactive) sign-in is given the password once; a notice that asks nothing is
  answered without it. A new password is tried at once.
- "Test the TriZetto connection" keeps to the hold too. While a hold is in place it does not sign in: it says "Not tried
  now" and until when, so pressing it again sends TriZetto nothing. It has no button to try anyway. A sign-in that passes
  in the test ends a hold, and a refusal there holds the scheduled runs too. The test always returns its steps.
- Today's data checks, and the test on `/setup`, say when a hold is in place. They say "refused the password" only when
  TriZetto refused the password itself (sent by the password method), "refused the sign-in" otherwise, and "would not take a password" when TriZetto's
  server asks for another way to sign in (then there is nothing to reset: TriZetto is asked to let the login use a
  password). The hold is kept on Vercel too (the test sets or ends it through the journal there). Only a salted, slow
  hash (scrypt) of the settings is kept, never the password.
- A reminder before it expires. TriZetto makes the SFTP password expire (every 60 days to a year, by vendors' accounts).
  configure.sh notes the day a new password is entered (`TRIZETTO_SFTP_PASSWORD_SET`) and asks how many days it lasts
  (`TRIZETTO_SFTP_PASSWORD_DAYS`). TriZetto's own words are understood: "90", "8 weeks", "6 months", "1 year",
  "quarterly" (90), "twice a year" (182); a number goes with the unit right after it, and a day count wins ("365 days
  (1 year)" is 365); 0 or "never" means no reminder. What cannot be read is asked for again, and a value already set that
  cannot be read is flagged on Today and `/setup` instead of being taken as "never". From 20 days before, Today's data
  checks say when it expires.
- A new password, when one is needed: the TriZetto administrator asks TriZetto in writing (the portal's Contact Us) to
  reset the RemitWatch login's password, or changes it only on a page that shows the RemitWatch login's username, never
  the Site ID's. Passwords go by phone or in person, never by email, to whoever runs the server, who enters it with
  configure.sh. If the feed uses the Site ID's own login, it is changed only together with ModMed, the same day.

### What EMA shows as paid

An item EMA shows paid is closed by the analysis: insurance payments in EMA's newest charge export, or on its ERA lines after the denial, on every code and date the item lists, each of at least half of what that code is expected to bring, where the claim has the code once on that date. A whole-claim item closes only when each of its codes is paid so: one code paid says nothing of the others, so fewer is a hint that names the codes EMA shows paid and the ones it does not. That covers a claim corrected and paid under a new number, a paper check, or a payment that never came as an 835. Its note says where the payment was seen; reopen it if that money is for something else. If a newer export no longer shows the payment, the item opens again. `REMITWATCH_EMA_CLOSES=0` turns it back into a hint.

The payer's note that a corrected claim was processed (Dec 11, 2026). A corrected claim is sometimes answered only with reason 129 and remark N770: the payer processed the adjustment request on the original claim. That note answers no service. When EMA posted the processing itself after the note, under a check or EOB number no 835 carries (a $0 answer, the payer's reduction taken off as contractual), that posting is the payer's answer on paper: the item is done, and what the payer allowed and did not pay is the patient's share (rule paper_answer). Its proof is the note, EMA's posting and the line reconciled to the cent. A reason 129 with no N770, a posting EMA made before the note, or a reduction posted before the note keeps the item as before. So does a posting that allowed nothing, or one with any reason besides the payer's routine reduction (CO-45, CO-253): EMA posts some denials as contractual, and such a posting is a denial to work, never the answer that settles the item. When the processing came on an 835 too, that 835 is read, never EMA's posting. A check number EMA keyed with dashes or without its leading zeros is still the number of the 835 it matches: such a posting repeats that 835 and is never an answer on paper.

The patient's money two claims of one visit share (Dec 11, 2026). EMA ties a patient's own payments, which carry no claim link, to a claim line only when one claim line has the patient's date and code. When two claims of the visit carry the code (the reading on one, the technical part on the other), the money is on neither line, and both look open. When the patient's payments for that date and code come to exactly what those claims leave open together, to the cent, with no charge or adjustment beside them, each line counts what it left open as the patient's payment, and the drawer shows the tie. One cent over or under, and nothing is tied.

### Written off in EMA, still workable

Each item carries what the biller gave up in EMA of the money it disputes (from the ERA & Payment Line Adjustments
export): rows written off, or moved on to the patient or the next payer, on the payer's own reasons for not paying.
EMA's routine posting of a contractual reduction (CO-45, CO-253, CO-59 and the like) is not giving anything up, unless
that reason is the item's own (CO-59 on a multiple-procedure reduction), and the patient's share (PR) is not the payer's:
neither counts. Reasons are read however EMA spaces them ("CO - 45"). A row is counted once though several exports repeat
it, a reversal cancels it (a reversal alone counts nothing; the direction is the one most of EMA's write-offs carry), the
amount is capped at the item's disputed amount, a whole-claim item counts only the codes and dates it lists, and where a
claim carries the same code twice on one date (EMA's rows are by claim, code and date) nothing is attributed. An item written off while its filing window is
still open is money given up that the payer can still be asked for: Today's plan counts those in Work now ("Work what EMA
wrote off") and opens just them, the Worklist opens them with a filter chip ("Written off in EMA, still workable"), each row says "written off in EMA", and
the item says how much and since when. Work it as any other item, and reverse the write-off in EMA when the payer pays.
A denied line EMA closed with contractual adjustments alone: an adjustment posted the day EMA posted a payer's answer
is that answer's (its own CO-45, or EMA's posting rule taking the rest off then), and one posted on a day EMA posted no
answer is a person's. When the rest of the line was taken off as contractual by itself, the item says it was taken off
on that day (never the day the remittance posted), even where the claim was answered again afterwards and the item
rests on that later answer, and its step names that amount to reverse when the payer is asked again. A later answer's
own CO-45, posted with it, is never read as a person's; one posted beside a payment that no 835 on file carries is.

A write-off EMA posted as late filing (CO-29) after the payer's denial reads as lost to late filing, and its step is to
send it again only with proof of timely filing. That holds when a payer's remittance said the claim was late. When no
remittance of the service says CO-29 and the payer's own filing limit for the service has not passed, nothing was filed
late: the write-off was the practice's own and early (the judge's reads of 11 Dec 2026: Medicare returned a visit as
unprocessable, and EMA wrote it off as late filing months before Medicare's year from the service ran out). The item is
then worked by its own denial (for Medicare's MA130, a new claim), and its step says to reverse the write-off when the
claim goes. A payer's limit its own rule does not confirm counts only to the shortest common limit. A remark N382 (the
patient's identifier was not valid) adds a step: put the patient's current Medicare or member ID on the claim.

A write-off a person posted in EMA after the payer's last answer, on a day no remittance was posted, that closed the
line, is that person's decision: the item leaves Work now as accepted and goes on the owner's report of staff
write-offs, still counted with what can be recovered. EMA often keeps the payer's reason on the posting of the remittance
with no money for it, and the money comes off later. The write-off is dated by the day its money was posted, not by that
first posting (the judge's reads of 11 Dec 2026: Medicare's bundling denial kept so, then written off by a person months
later, was left on Work now as a follow-up). Money posted with a later remittance is that remittance's posting, never a
person's decision, and the item stays listed. The check for EMA's bulk postings reads the same day: when one reason's money
was posted on ten or more patients' lines that day, it is EMA's posting, nobody's decision, and the items stay listed; when
most of those lines had their whole unpaid charge written off, it is a person's clean-up, read line by line as that
person's decision with the day's count as proof (the review of 11 Dec 2026: a bulk posting on the money day had been read
as each line's own write-off).

### A denial of a Qualified Medicare Beneficiary's service

A Medicare or Medicare Advantage denial whose claim's paid lines carry the remark N781 or N782 (the patient is a Medicaid
or Qualified Medicare Beneficiary: the patient's share is not billed) is worth only the payer's share (the judge's reads
of 11 Dec 2026). Overturned, the payer pays its allowed amount less the patient's coinsurance, and that share cannot
be billed to the patient. So the item is sized at the payer's rate for the service times the part of its allowed amount
the payer paid on those lines (its sequestration comes out too), in the list and in the item alike, and its basis says
why. A deductible or a copay those lines carried is left out of that part: the deductible was met there and the copay is
the visit's, each taken once, so neither comes off the denied line again. Its expected amount stays the payer's rate.
When another payer paid on those lines (a second payer may cover the patient's share), or the payer paid all it allowed
there less the deductible and the copay, the item keeps its whole rate.

### Claims the payer never answered

EMA's exports say which claims went out; the remittances say which ones a payer answered. A claim EMA shows sent to a
payer is listed once 30 days have passed since it was sent (`REMITWATCH_NO_ANSWER_DAYS`) and the remittances on file
reach that day, its own payer's too (a feed that stopped never makes newer claims look unanswered; when one payer's
remittances stop while the others' go on, the claims sent to it and due since its last remittance are listed only where EMA's
Production report runs to the day the answer was due and shows the claim with nothing posted (Dec 29, 2026). The others are not
listed, and once that remittance is more than ten days behind the feed the Data tab says so: "No remittance from Humana since
2026-09-25", with how many claims and how many dollars), when nothing answers it:

- no remittance in which a payer processed it as primary, and none from the payer EMA billed it to (another submission's
  answer, from this payer or another, is not this claim's: the item says when one came; a later submission of the bill
  that was answered supersedes it). A remittance that answers some of the claim's lines and leaves others out answers only
  those it names (below). A claim only another payer processed as secondary is still waiting for its primary's
  remittance: it stays listed, the item says what that payer paid as its share, and it is sized at what is left;
- no ERA line posted in EMA for it (the payer's answer reached EMA even if its 835 never reached the site);
- nothing paid by insurance in EMA, by the newest export, net of anything taken back: the Insurance Payments column, or a
  Payment row whose activity or payment method says insurance (ERA, EFT). A Payment row that only names the payer could be
  the insurer's or a copay: the claim stays listed, and the item says EMA shows that payment. A voided payment is a payment
  taken back, never a voided charge;
- EMA's status is not denied (a denial is the payer's answer), paid, void, cancelled or in collections, and the claim
  was sent (not on hold, ready or unbilled);
- it is the latest submission of its bill that went out, by its number (C017, C024, ...): an earlier one sent again is
  not chased twice, and one on hold or not sent yet does not hide the one that went out. A later submission EMA's exports
  give no date for yet counts as sent the day after the bill's previous submission, its answer, or the denial EMA
  recorded ("Sent again after ...");
- when in doubt, a claim stays listed. A visit (same patient, date and code) leaves it only for a payment that still
  stands on that visit's own line under another bill (on its remittance, takebacks applied; in EMA's ERA lines; or EMA's
  Insurance Payments on that line), or when the same visit is chased under a newer bill (chased once). A denial of the
  same bill's earlier submission, or of an older bill, never stops the claim sent again from being chased. A payment
  counts only for its own part of the service: one for the technical part (modifier TC) never answers a claim for the
  professional reading (26), or the other way round, and a claim for the whole service needs the whole service paid, or
  both parts;
- with EMA's A/R and Production reports, a payment or a payer's reason EMA posted on the claim after it was sent
  answers it, and so does a $0 row on a check that carries the payer's proof (an allowed amount, or the payer's reason
  posted that day). A $0 row with no reason, no allowed amount and no adjustment is no answer: a batch check can list a
  claim it does not pay. Such a claim stays listed, and its item says EMA shows that row.

An answer that says nothing (Jan 1, 2027). A remittance can list a claim at $0 with no reason, no remark, no allowed amount
and nothing on the patient. Some administrators of self-funded plans send one weeks before the real answer, and one claim
never got more. Such an answer answers nothing. The claim stays listed as never answered until a real answer comes. Its page
says which remittance lists it at $0, and the step is to call that company and ask how it decided.

An answer that names no claim of ours (Jan 1, 2027). A claim typed into an insurer's portal, or sent on paper, can come back
under 0, a word or the patient's name. RemitWatch gives that answer the number of the one bill in the claim files that the
patient's name and every day and code of the answer fit, and keeps what was printed. Where no bill fits, or more than one,
the answer stays as it came. An item made of it before leaves by the name `number_read_anew`.

What only EMA shows unpaid (Jan 1, 2027). For insurers whose remittances do not come here, EMA's postings are the only answer.
A service nobody paid whose $0 answer only EMA holds is an item of its own where EMA still holds its charge open: with the
reason EMA posted, or with the words that it posted none. It is no item where the patient owes it, where another line of the
claim carries the whole payment as one sum, or where EMA's amount is only its default.

A claim the payer answered in part (Dec 17, 2026). EMA's postings sometimes answer some of a claim's lines and leave
another with nothing at all: no payment, no $0 answer, no reason code, nothing on the patient's side. Before, any answer
on the claim took all of it off the never-answered lists, so the line left open was on no list. Now the claim stays
listed as never answered for the lines left open, under the same id, so the work people recorded on it stays. The item
says what the payer answered and when, and its next step is to read that answer (the EOB) first: if it paid or denied the
line, post it in EMA; if it left the line off, ask the payer to process it, or send a corrected claim. The line under "Why"
says what the payer answered too (Dec 22, 2026); it used to say that no payer answered. When the payer
answered more than once (a denial in March, a payment in May), the item names its newest answer and that answer's check
(Dec 21, 2026); a second payer's later payment is not the first payer's answer. A claim no list held waits 60 days after
the newest answer, as the check for a line left unpaid does, since EMA posts the rest of an answer within weeks. A line
is not listed when its balance is $0, when a reason code is posted on it, when a $0 row is posted on
it under the check that paid the visit, when it is a code payers fold into the visit (G2211, 99024), when EMA charged it
to the patient alone (insurance charges of $0: no claim to the payer names it; Dec 21, 2026), or when any line of
the claim is paid above its charge (the whole check was likely posted on one line; the credit check reads that claim).
A line is not listed either when the owner accepted, on the Write-off policy page, that this payer does not pay its code
(Dec 21, 2026): that page counts the line with its dollars, once, and an item someone worked stays. Until the owner
decides, the line is listed, as the payer's denials of the code are.
A payment below the line's charge, posted with no write-down and no patient share beside it, may be the whole check too,
and EMA cannot show it: the open line stays listed, and the item says that check may have paid it (Dec 21, 2026).
Such a claim reached the payer: its item never says to send it under another payer ID, and the Data tab's count of a
send week's claims with no answer (a week that stands out may be a lost batch) leaves it out (Dec 21, 2026).
When the check for a line left unpaid after the payer answered (EMA_DENIED) lists the same line, that item carries it.
The never-answered item then stays listed for the claim's other open lines alone, at their own amount, and says that the
first line has an item of its own; with no other line open, it waits under that item. A person's decision on that item
covers the line too: a line let go, marked lost or marked paid there does not come back as never answered, even after EMA
closes the claim (Dec 21, 2026). It comes back if the decision is taken back, or if the claim is sent again. An item that
waits under another says there is nothing to do on it, and names the item its money is on. A denial of one line answers
that line alone: a line of the same claim that nobody answered stays listed beside it.

A line the payer's remittance leaves out (Dec 22, 2026). The same gap happens on the remittances themselves. A claim goes
out with three services. The payer's remittance (835) pays or denies two of them and does not name the third. Before, that
answer counted for the whole claim, so the third line was on no list. Now the claim is listed as never answered for that
line alone, from its claim file (837), or from EMA's Production report where no claim file shows it. A claim has one item,
however many of its lines were left out. The item names the lines the payer answered, the day of that remittance, the last
four of its check, and the lines it left out. Its amount is for those lines only. When the payer answered more than once,
the item names the newest answer. The next step is to ask the payer whether it has the line on this claim, and to process
it. If the payer has no record of the line, send a corrected claim that lists the whole visit. Medicare takes no corrected
claim, so there it is a new claim for that line alone. The last day is dated as for any other claim no payer answered. A
line sent again after the first-filing limit keeps the day it first went out, so sending it again never ends it.

Such a line is listed 60 days after the payer's newest answer on the claim, since the rest may still come, and never before
the claim's own answer is due. Until then it is among the claims waiting for the payer's answer (the Data tab), which says
how many of them a remittance answered in part. A claim already on the list stays. When the payer's remittances stop before
that day, and EMA's Production report does not run to it either, the claim is counted among those the site cannot check yet.

A line has its answer, and is not listed, when:

- any remittance on file for the bill names it, whatever it paid: a later one, a denial, a line folded into the visit
  (CO-97), a line paid under another code (the code it was billed as is read), or one the payer dated another day. A line
  with no date of its own takes its one-day service period's, or its claim's one-day statement's;
- a remittance answers the whole claim and lists no line;
- the payer put the line's charge, to the cent, into another line or took it off the claim as a whole. Any other amount
  leaves the line listed, and the item says what to check first;
- a remittance answers the same service of the same patient on another bill;
- EMA shows a payment, a $0 answer or a reason on it, money on the patient's side, a balance of $0, or a charge to the
  patient alone;
- EMA's weekly exports show it paid by an insurer (and nobody took the payment back), left to the patient, or its charge
  voided, though the remittance itself never came here. If they show a denial, or a newer Production report still shows
  the line open, the line stays listed, and the item says to read that answer in EMA first. No other list has a denial
  whose remittance never came here.

A line is not listed either when nothing is owed on it or someone decided it already: a visit inside a surgery's global
period (99024), a charge under $1, a G2211 on a day whose visit was billed with modifier 25, a G2211 of a payer that paid
half or fewer of its G2211 that year (that payer's G2211 question covers it), a code the owner decided not to pursue, and a
line a person let go, marked lost or marked paid on its denial item. An item someone works keeps its lines. When the payer
then denies the line, the denial is the item to work: it takes the notes, and is Started if someone had started the call.

A code the payer never pays waits for the owner (5% or less of the services it answered, or the payer's published rule says
so). The line has no denial to appeal, only a call to make, so it is on no list until the owner presses Pursue for that code
on the Write-off policy page. The page shows such a code first, with how many lines were left out and their dollars. Accept
counts them with the lines set aside. A practice with no EMA report on file has no such page, so there the line is listed
like any other.

EMA's word for the claim is said first. When EMA calls it Rejected, not sent, Denied or Ready for Posting, the item says
what to read or send in EMA before anyone calls. The payer did answer this claim, so once the item is due it takes the place
of a "Fix and resubmit" item for the same claim. It keeps the same id and the work people recorded.

A claim that also went to a second payer is asked of the first payer, whose remittance left the line out. If someone already
works the item of the second payer's claim, that item keeps the line. When the practice billed the visit again under a newer
number, only the newer claim is chased. Its item names the older claim and what its remittance answered.

Some lines nobody can tell about from the files: a remittance names the code over a period of several days with no day, only
another payer answered the claim as its first payer, the payer's answer names nothing the practice billed, the bill was
answered before the claim files on hand begin, or nothing shows the visit beside a G2211. These are never listed. Each
analysis counts them with their dollars by reason (meta ema:wiring; docs/TROUBLESHOOTING.md names the counts), and the
weekly self-audit shows the ones EMA still leaves open as money no item holds.

Claims only EMA's Production report shows (Dec 17, 2026). A claim no 837 and no weekly export shows is listed from EMA's
Production report once its answer is due. When the newest Production report is more than 14 days old, that check still lists
the claims whose answer was due by the day the report ends (Dec 29, 2026: the report shows that none came by then), and none
due since: EMA may have posted those answers. It lists nothing for a payer that has posted nothing in EMA in the 30 days
before that report's date: the payer's postings may have stopped, and listing those claims would fill Work now with
claims that only need the feed fixed. Before, those claims were on no list and counted nowhere. Now each one due by today
is counted, with its dollars, among the claims the site cannot check yet (the Data tab: "the answer was due after EMA's newest
Production report", or "the payer has posted nothing in EMA in the 30 days before the newest Production report").
A plan that seldom posts at all is the exception (since 2 Jan 2027: its postings in the year before came more than 30 days
apart, or on fewer than three days): its silence says nothing, and its claim was on no list for good. Such a claim is listed
once it has waited 90 days.
A claim already listed stays listed. A visit billed on two of EMA's claims is counted once, and not at all when a claim on
the list already carries it (Dec 21, 2026).

A claim the patient paid on EMA's patient side (Dec 11, 2026). Sometimes EMA holds no claim for the visit at all: the
charge sits on the patient's side, with no claim link, and the patient pays it there. When every service of a claim no
payer answered is held that way, nothing is open there, and the patient paid at least what the payer would pay for it,
the claim is done, settled by the patient (rule patient_paid_no_claim): a payment from the payer now would go back to the
patient. Its proof is EMA's patient postings for each service, reconciled to the cent, and the drawer balances that money.
The patient is the one the claim's 837 names, by name and birth date; by name alone only when that name is one patient that
day and code. A patient who paid less than the payer would pay, money still open there, or a service EMA holds nowhere
keeps the claim listed. So does a Medicaid plan's member, and the owner's switch patient_paid_settles turns the rule off.
When the patient's payments and what was taken off their balance there come to more than the charge (a credit on the
patient's side), no payer owes the claim, but the patient may be owed the credit: the item is a check of the patient's
account, among the refunds on the Data tab, at $0 from the payer (rule patient_side_credit). Its step says to refund the credit or apply it to
another balance, then mark it Done; never to ask the payer. A person's Started keeps that step and the $0, with the
Started named on top. A person who marked it Sent first (the claim sent again) ends the check: a Started after that works
what they sent, at the payer's dollars. A Sent the person then set back to To do ends nothing: To do shows the credit
again, at $0, and a Started after that keeps it. The dashboard's copy keeps no patient keys, so it shows the state the
analysis saved.

A claim sent to a Medicaid plan after another payer answered (Dec 11, 2026). A Medicaid plan as the second or later
payer usually pays up to its own rate less what the payers before it paid, service by service, and its member cannot be
billed for the rest. A state's plan may instead pay the whole Medicare coinsurance of its dual-eligible members, so the
rule is used only where the plan's own answers as a later payer on file show it: at least three of them paid its rate
less the payment before it (often $0), and none paid more than that (by more than a dollar), or the whole share. An
answer is the plan's own when its remittance gives the payer id the claim was sent under or the exact name it was sent
to, or when the practice's 837 sent that bill to the plan as a later payer, and it names no other state's plan (below).
An answer under the plan's id or name that names no state, where others under them name a state, may be the plan's or
another state's plan's: it stops the rule when it paid more than that or the whole share, and is not counted otherwise.
Another plan's answers never count, even when RemitWatch files both plans in one payer group (another state's program,
or another plan in "Medicaid (other)"). Then the rule's figure for such a claim nobody answered is, for each service,
the plan's own rate less what was paid before it (from the bill's remittances, else EMA's insurance payments on the
visit), never below $0 and never more than the share left. The plan's rate is read only on the plan's own remittances,
never on its payer group's. A group can hold several plans and their rates differ: "Medicaid (other)" holds other
states' programs and companies' plans, and a company's Medicaid group holds its Kentucky and its Indiana plans. The
plan's remittances are known by the payer id the claim was sent under or the exact name it was sent to, as its answers
are. Where the name the claim was sent to gives the plan's state (Anthem Kentucky Medicaid), a remittance that names
another state's plan, in its plan or its payer's name, is never this plan's, even under the same payer id. A remittance
that names no state is the plan's only where none under its id or name names any state: one state's plan may name its
state while the other state's plan, under the same id, names none. Where the name gives no state, and the plan's
remittances name two states, or name one while others name none, nothing tells which are its own: no rate is read and
the claim keeps its amount from before this rule. A plan pays one rate for a code. Where the plan's remittances of a
year pay a code a second amount, more than a dollar from the most common one, on five lines or more, they may be two
plans' (one payer id can carry two states' plans whose remittances name neither state): no rate is read on that year's
remittances for any code, nor on another year's in their place, and the claim keeps its amount from before this rule.
Each claim kept so for this is counted with its share's dollars (meta ema:wiring, open_claim_medicaid_two_rates), so how
often it happens can be measured: a fee change during the year, or a lower rate for some clinicians, can stop the rule
for a whole year. A second amount on fewer lines does not stop the rate. Its answers are judged by that rate too, else
by the answer's own allowed amount. An answer with neither (one of a year whose lines show two rates, say) stops the
rule when it paid the whole share, and is not read otherwise. The hint names the plan.

In this release the rule's figure is shown and never lowers the amount (the decision of 14 Dec 2026). The plan's own
remittances and answers cannot always be told apart from another plan's under the same payer id, and a claim listed
below what is owed, or taken off the list, hides money that no page shows. So where the figure is below the share, $0 or
a part of it, the claim stays listed at its amount from before this rule: the share, or the claim at its payer group's
rates where that is lower, never more than its charge. The list and the drawer show the same amount. Its hint and its
next step say what the plan's own rate shows for each service, on how many of the plan's own remittance lines each rate
was read, and how many of its answers as a later payer paid so. They say that a person checks the plan's answer before
anyone is billed: look the answer up on the plan's portal or call. If the plan paid its rate less the payment ($0, or
the part), let the rest of the share go with that reason, or adjust it off in EMA: the member cannot be billed. If it
paid more, or has no record of the claim, work the claim as listed. A claim rejected before it reached the plan, or
never sent, has no answer of the plan's to check: it gets no such words and is fixed and sent first. The hint says that
none of the plan's answers paid more only where every answer of the plan's on file was read against its rate; otherwise
it says how many were not read, and why. An answer whose service has no answer of the payer before it on file (what that
payer paid is in EMA only, say) cannot be read against the rate. Where the figure is $0, the Data tab's "Running on its
own" panel counts these claims with their shares' dollars, as claims kept on the list for a check, and Ask reads the same
count. It counts the ones still on Work now, as the lists show them: a claim a person let go or marked Sent leaves the
count at once, and one expired or decided is not counted. Detection also keeps how many such claims it found (meta ema:wiring,
open_claim_medicaid_nothing_owed). A claim that a payment already on file covers (another
payer's, or the plan's own on an earlier submission of the bill) is not listed, and none of the rule's counts takes it
in. Where the figure covers the whole share, the item is the share, the same on the list and in the drawer, never the
claim at the group's rates: its lines and their basis are the plan's own figures, and its hint shows each service's
figures. A plan whose answers do not show the rule (open_claim_medicaid_rule_unproven), a service the plan has no rate
of its own for, or a payment before it that no source shows, keeps the claim at its amount from before this rule. The
serverless site reads no Production report, so a payment that only EMA's postings show is one of these there: it lists the
claim at the same amount, without the check.

A claim the payer answered in EMA (Dec 11, 2026). EMA's status Ready for Posting on a claim nobody answered, dated after
the send, says the payer answered and EMA holds its remittance. The item waits for EMA's usual time to post it, then asks
for the posting. Its amount is not confirmed: it is the claim at the payer's rate until EMA's posting shows what the payer
paid or denied, and the item says so. Work it only if the posting shows a denial or a short payment. When the payer's
claims never get an ERA (its 835s do not reach RemitWatch), the item says that too and asks for the payer's ERA enrollment
with TriZetto. EMA's posting of the payer's answer takes the item off the lists by itself.

These are "Chase the payer" items (Today's plan: "Chase claims the payer never answered"): look the claim up on the
payer's portal or call; not on file, send it again within the first-filing limit (see the filing window on the item);
rejected, correct and resend; denied or paid, get the remittance or EOB and work it here. A claim EMA calls rejected is
listed at once, under "Fix and resubmit". A claim still in EMA's print batch ("Batched for Printing") with no submission
date was never sent: it is listed under "Fix and resubmit" too ("In EMA's print batch, never sent"), once 30 days have
passed since the bill was made, dated by the first-filing limit: print and mail it, or send it electronically. Where a
payer's claims usually sit in that batch longer, it waits that long first ("When nothing came back", below). A claim
with no remittance and no send of its own on file is dated from the day EMA's report read its status: a payment before
that day answered an earlier send, never this claim. A claim to the second payer (EMA's A/R shows it on the Secondary
coverage, or another payer answered the claim first) is settled only by the second payer's own payment: the first
payer's payment, on its remittance or only in EMA, never shows it paid, whatever its date. The second payer's payment
settles it once it reaches half of the share the first payer left (half of what EMA's A/R shows on the claim, when the
first payer's answer is only in EMA). Its payment after the first payer's answer counts even when EMA still showed the
claim waiting and never posted the payment: the claim reached that payer, and sending it again would be a duplicate.
EMA's reports show a claim's status only while they show the claim. A claim EMA's newest report called Rejected, or left
unsent, is listed under "Fix and resubmit" while that status is at most 14 days old. Once it is older and no report since
shows the claim, it is listed as never answered the next day (Dec 17, 2026), with no wait for the payer's usual answer
time: as far as EMA shows it never reached the payer. It is listed even when its payer has posted nothing in EMA for a
month (Dec 21, 2026). Its hint and its next step say what EMA last called it and when:
read why in EMA, look it up on the payer's portal (a claim sent again since may be on file there), and if it is not on
file, fix it and send it as a new claim. A claim that pass does not take, because its payer had answered an earlier send or
because it goes to the second payer, stays where it was (Dec 28, 2026): "EMA last called this claim Rejected on ..., and no
report since shows it sent again or answered". The services a remittance has answered since then leave it. Where the claim
files show it sent again after EMA's word, it waits for that answer, and once the answer is late it is listed as never
answered from the new send; a $0 answer EMA posted before its word is no answer to that send. It leaves the list when every
service is answered, or when a newer A/R report on that year's visits no longer holds it. It is dated by the first-filing limit, never by the appeal window past it, and a
payment or reason EMA posts on it takes it off the list by itself. Both items carry the claim's id, so the work people
recorded on the first stays on the second. A claim whose EMA status says closed or written off though no payer answered is
listed all the same, marked written off in EMA (no more than its charge, and not when the patient paid it; it is also
under "Work what EMA wrote off"); none of the statuses in the practice's exports so far says that. A claim known only
from the Claim & Claim Status report is listed too. With names shown, each shows the patient and the member ID from
EMA's rows (the claim's policy number; the name from a remittance for another claim of the same EMA patient, when there
is one); with names off, initials, as for every other item. Each is
sized by the payer's usual rate for its codes and units (a second and later surgical procedure at the payer's usual
share), and one charge listed by two export layouts counts once. A payer with no remittance of its own on file is sized
as the kind of payer its name says, where Medicare's fee prices that kind: VA community care (no remittance of the VA's
has ever arrived) and TRICARE at Medicare's rate, which they pay by regulation, and Medicare, its Advantage plans and a
supplement the same way. A denial only EMA shows is sized by the same rule (the judge's reads of 11 Dec 2026: a VA
referral denial was sized at the typical amount of commercial plans, about two thirds of what the VA pays). Where
Medicare's own remittances price no such code, the other plans' typical amount is used, as before. Such a denial is
listed from $1, however small (the owner's decision of 22 Dec 2026), and asks for what it took in EMA, never for the
whole service where the payer paid a part of it. What EMA still holds open is part of it only while EMA waits for the
payer with nothing paid: once the payer answered, the open part is the patient's share (a $2.00 cut beside an open $90.00
deductible asks for $2.00). Money posted in the same answer is the part the payer paid; only money posted after the last day
the payer posted the refusal that still stands can settle it, and the patient's payment of its own share never does. (Refused
whole on April 1, then on April 21 paid $70.00 with $40.00 refused again: the item asks for the $40.00, dated April 1, the
earlier day.) A cut of less than 3 percent beside
the payment is no denial: it is a fee or a price, counted and not listed. An item names one payer and has the day of its
largest refusal: lines two payers refused are an item for each, and a smaller refusal posted earlier is named beside the
date with the end of its own window. The newest export decides a claim's status: a spreadsheet's own creation time, or for
a CSV the newest date among its rows.

A limit is called the payer's own only where a source gives it. Many plans' limits are not on file, and the usual one for that kind of
payer is used. The step then ends "(That limit is not confirmed for ...: check it with them.)". The same holds for a last day past
RemitWatch's safe date: "... may still take it until ..., a day no source confirms".

Claims are read as far back as an item can still be open (the longest first-filing limit and appeal window); one sent
before the remittances on file begin is not judged. The date on each is the payer's limit for a first filing, counted from the date of service. Medicare's 1 year is the
regulation's (42 CFR 424.44), and CHAMPVA's 1 year is too (38 CFR 17.276). VA community care claims take the VA
network's 180 days: those with EMA's payer IDs VACCN and TWVACCN, whatever name EMA gives the payer, and those with no
payer ID of their own whose EMA payer name stands for the VA (at least 20 of that name's rows carry a payer ID, and 90
percent of those are the VA's). Other payers' limits are the common ones and say so (the participation agreement's own
limit applies). A payer the rules do not know is dated by the longest
common limit (1 year), so a guess never makes its item expire, and the item names 90 days as the date to send it by
where possible. A claim sent on time keeps its item after that date: the payer still owes a claim it has, and most take
proof of timely filing (EMA's submission date, or the clearinghouse's acceptance report) for one they have no record of,
so it stays for the payer's appeal window past that limit (marked not confirmed). While the limit is ahead, the item is dated
by the limit: a payer with no record of the claim has to get it by then, and its row, its page, the export and Ask all name
that one day. Once the limit has passed, it is dated by the later day, which is only for disputing a timely-filing denial:
send it only with proof it was first sent on time. No payer answered such a claim, so none of a payer's own windows has started. Where the
payer's first-filing limit is shorter than a year (WellCare's and Indiana Medicaid's 180 days, a commercial plan's 90), the
item therefore stays in Work now past the date it shows, until a year from the visit and then the payer's window to dispute,
180 days at most. Its row says "late", its reason names that day, and it expires the day after. A payer's own later day is
never shortened. A first payer whose name no rule knows, or whose name reads as a Medicare supplement carrier's, is priced as
a commercial plan, but its limit is still not known: it is dated by the year, with the 90 days named, and its route card
puts the proof of timely filing beside the status request once those 90 days are near. When the same patient's earlier
claim to the same plan went under this claim's payer ID with no answer, then went again under another of the plan's payer
IDs and the plan paid it, the next step says to send this claim under that payer ID, names the earlier claim, and says to
change the payer on the patient's insurance in EMA (one patient as the one-visit rule tells one: the 837's patient name
and member ID). The payer ID named is the one of the send the plan paid (the send whose claim ID its payment answers,
else the newest send before the payment), never simply the
first send after the unanswered one, which may have gone unanswered too. A claim the plan answered under the first
payer ID, one it paid once sent again under that ID, or one another plan paid, names no payer ID. A claim EMA gives no date for (no submission date, no bill date) is dated by the limit itself: the date of
service proves nothing about when it went out. Medicare's year from the date of service is firm, and a rejected claim never reached the payer. When a payer's remittances stop before
a claim's answer was due, or none from it is on file at all, the item says so: check its portal (and its ERA enrollment)
before sending the claim again. The notes recorded on one go to exactly two places: each item its claim's first remittance
brings, or the same bill's claim sent again to the same payer (its chase, or the items its first remittance brings). The
payer is judged by its name's family (Anthem, Humana, Medicaid, ...), which does not change between runs; within a group
that holds many payers (Medicare supplement carriers, the administrators of self-funded plans) only the payer's own name
counts, so Medicare's work never goes to a Medigap carrier's claim, and so it does for a payer the rules do not know (two
such payers can share a first word). VA community care is known by its payer ID whatever name EMA gives it, so its work
follows it to the VA's own remittance. Each starts To
do (Started if someone was working the claim), never Sent, Paid or Let go: the payer's answer is a new matter. The earlier
item stays (stale, out of every total) and, if its own claim id is listed again, comes back with its own status and notes.
One a person marked Paid stays counted as a recovery and hands nothing on. Another payer's claim on the bill or a
reprocessing months later never takes them, and any item a person wrote on is kept when it is no longer found.

A refusal you are working that the payer refuses again (Dec 25, 2026). You mark an appeal Sent. The payer answers it with
another refusal on a new remittance. Your item comes back to Work now with the new answer on it, your notes and its history,
and it says what to do next. The new remittance's own item waits under yours, so the money is on the list once. It is the
same when the payer takes its first answer back and prints a new refusal, when it refuses the whole claim again, and when it
refused the whole claim and now answers it line by line: each service it refuses again waits under your item. Two
lesions that were each refused stay two items: one new item waits under each one you work. If you let your item go after the
new answer came, the new item waits as well. If you had let it go before, the new answer is a new matter and is listed. If
you only wrote a note on the older item, the new answer is the one to work, and the item with your note waits under it.

EMA's claim statuses, as the Claim & Claim Status exports write them, are matched by words. A status that names a
rejection is listed under "Fix and resubmit". One that names a denial, a payment, a void, collections, a cancellation or
"resolved" (EMA's "Resolved/Paid" and "Resolved/Other", "Inactive/Voided") counts as answered or settled and is not
chased. One that names a hold, "ready" (EMA's "Ready for Posting"), unbilled, not sent, not submitted, a draft or a queue
counts as not sent yet; "Batched for Printing" with no submission date is the print batch above. Any other status (EMA's
"Payment Pending" or "Invalid", for example) counts as sent, and the claim is chased once nothing answers it. EMA's
"Claims State" column is a US state, never part of the status. The words are in `remitwatch/detect.py`
(`EMA_REJECTED`, `EMA_DENIED`, `EMA_SETTLED`, `EMA_GAVE_UP`, `EMA_NOT_SENT`, `EMA_PRINT_BATCH`), and
`tests/test_workable.py` pins how each of the practice's words is read.

These claims cannot be hidden for a payer (below): a claim nobody answered is not a reason a payer won't pay. Each is let
go one at a time, with a note. The site holds to it: Let go and Lost on a list leave them out and say so, and the item's
own Let go and Lost ask for the note. A request without a note, or one that lets them go in bulk, is refused and nothing
changes.

### When nothing came back: a newer EMA report first (Dec 29, 2026)

Some items are on the list only because no answer came: a share sent on to a second payer, a claim sent again, a claim no
payer answered, a follow-up day that passed. "No answer came" is a fact only when a report that would show the answer runs
past the day it was due. EMA's own reports decide this, because many answers never reach the remittance files: of the
second payers' payments EMA had posted, more than a third came with no remittance.

- **EMA's reports run past that day and show nothing:** the item is in Work now, however old the reports are today. A first claim
  is read the same way as the others: also one to a payer that sends no remittance, or whose remittances have stopped. Before
  Dec 29, 2026 such a claim stood under Can't be checked once the Production report was 14 days old, or on no list at all.
- **EMA's reports end before that day:** the item moves to Can't be checked, with its amount. It says which day the answer
  was due, and which day EMA's reports end on. Nobody has to work it. The next analysis after newer Production and A/R
  reports are loaded closes it or puts it back on the list. If it cannot wait, look the claim up in EMA.
- **Two weeks before its last day** it is in Work now whatever the reports show. Its step then starts with a look in EMA.
- **A refusal, a short payment or a takeback is an answer.** It stays in Work now however old the reports are. So does
  everything a person marked.

While an EMA report is out of date, the banner at the top of each page counts these items and their dollars. Loading EMA's
A/R and Production reports every week keeps that number near zero.

**A charge with no claim in EMA (Dec 31, 2026).** Sometimes the claim files show that a claim went out, no answer came, and EMA's
newer A/R lists the same charge as open for insurance with no claim created. Often somebody changed the patient's insurance in EMA
and stopped there. That money waits for a claim, not for an answer, so the item is in Work now however old the reports are.
Its row and its page say it, and what to do depends on the insurer EMA has on the charge now:

- **Another insurer:** check which plan covered the patient that day, then create the claim for that insurer. The item is priced
  and dated by that insurer, with its own limit for a first claim where RemitWatch has it. Where that day has passed, the
  page says so: send it with proof that it first went out on time, or, at Medicare, let it go. If the first insurer was right, put the
  charge back under it in EMA.
- **The same insurer:** look the first claim up on its portal. If it is not there, create the claim again in EMA and send it.

RemitWatch says this only where the A/R is newer than the claim, lists every service of it, and no claim file has sent any of
them since.

**A claim sent again to Medicare never waits past the last day.** Original Medicare takes no corrected claim, and a claim
sent again holds no window open: the appeal still runs from the refusal. So a refusal with a claim sent again beside it comes
back to Work now two weeks before its own last day, and the step says what can still go and by when: the appeal, the
reopening, or a new claim where Medicare returned the first one. Before Dec 29, 2026 it stayed under Waiting for the usual
wait, which could end after the appeal's last day. Once that day has passed nothing more can go, and the item waits for the
answer as before. Another payer's corrected claim is itself the request that had to go in time, so it keeps its whole wait.

**EMA's print batch.** Some payers' claims normally sit in "Batched for Printing" for weeks before the practice prints
them. RemitWatch measures this from EMA's own Production report, payer by payer, in every analysis: the time after which
only 1 claim in 20 is still in the batch, 70 days at most. A claim younger than that is Waiting, with the day it will be
late. One that is older on the day of EMA's newest report is in Work now. A payer with no such habit has no wait: its
claims are listed after 30 days, as before.

On the server an analysis also starts by itself on the day such a wait ends, with no new file. The rule is in
`remitwatch/silence.py`, and `tests/test_nothing_came_back.py` shows each case.

**What no weekly report shows (Dec 30, 2026).** The A/R lists open balances only. A Production export by Posted Date lists
only claims with something new posted. So an appeal sent on a claim EMA has written off is on neither until the payer
answers: only an export of Production by Service Date shows it, because every posting of the claim carries its newest claim
action. Pull that export on the first Monday of each month, one file for each year. When the newest one that covers a visit
is more than five weeks old, the banner at the top of each page says so: how many items to work it concerns, their dollars,
and which years to pull. Until then a biller may be sent to work that is already done. An older year has few new postings,
so its file counts as pulled when the files that arrived with it were (`silence.out_of_sight`,
`tests/test_work_only_a_service_date_export_shows.py`).

### After a claim is worked: when it comes back (Dec 29, 2026)

What a biller does in EMA (a claim action, a claim sent again, a call) shows on the next Production or A/R report. From that
day on:

- **An appeal, records, a corrected claim or a reprocessing request** takes the item off Work now. It waits for the payer's
  usual answer time, but comes back two weeks before the last day anything new can go: if the payer never got it, there is
  still time to send it again.
- **Work done close to that last day** gets a week before it comes back. With less than a week left it waits for the payer's
  usual answer time. Before, such an item came back the day after the report showed it, as if nobody had touched it.
- **An item back before its answer is late** says so. Its step is one look: "Check that (the payer) has the appeal". If it
  does, use Log what happened > In process, and the item waits for the answer. If it does not, send it again by the day the
  step names.
- **A call or a portal check** holds no window open. The item comes back two weeks before its last day, or at once inside
  them. The step names what still has to go and by when. A call made after the last day waits its usual time. It never
  closes an appeal that went in time.
- **A call that found a claim nobody answered** is different: the payer has the claim. After the claim action Claim In
  Process, or Log what happened > In process, it waits the payer's usual time, also where its filing limit passes meanwhile.
- **The day of a claim action** on the A/R is the first A/R that showed it. Work of today on a claim that has stood on the
  A/R for months is dated today, not months ago.
- **A claim sent again in EMA** keeps its number there. The claim file shows the day it went. Until that file is loaded,
  EMA's reports show it only by the claim status: back from Denied, Rejected, Resolved or Invalid to Payment Pending, or
  into a batch. The item waits from the first report with that change. Two changes of status do not count: one EMA may have
  made because it posted a payment the insurer took back, and one an answer between the two reports explains. Many refused
  claims stay Payment Pending in EMA the whole time: sent again, they show nothing until the claim file is loaded, so use
  Log what happened when such a claim goes out on paper.
- **A claim that never reached its payer and now goes out** (rejected, Invalid, left in the print batch, or closed in EMA
  without an answer) leaves the list with the first report that shows it out, and waits for its payer's usual answer time.
  Before, the next analysis listed it at once as a claim nobody had answered since its first day. The claim file and the
  weekly Claim & Claim Status export give the day it went; the A/R and Production only the first day they showed it.
- **A new claim number for the visit** on the A/R is the same item, under the new number. Where the new claim went to
  another insurer, the item takes that insurer's name and time limits, and that insurer is the one waited for.
- **One look before the filing limit.** Such a claim comes back two weeks before its limit, but never sooner than a week
  after it was seen going out: see that the payer has it while a new claim can still go. If it does, use Log what happened
  > In process, and it waits for its answer.
- **A second insurer's claim** is read from its own line on the A/R (coverage Secondary). Production's claim status is the
  first insurer's, so it says nothing of the second one, whichever report is newer.
- **A new claim to another insurer**, where the first one said the claim is another plan's or returned it without a
  decision, waits for that insurer's answer, and that insurer is the one to ask. Medicare Kentucky, Medicare Indiana and
  Railroad Medicare are three payers here: a claim one of them would not take, sent to the next, waits for the next one.
- **Work the first report on file already showed** has no day of its own: it may be months old. It gets no extra week.

`tests/test_a_wait_never_outlasts_the_appeal.py`, `tests/test_706_worked_rules.py`, `tests/test_a_claim_sent_again_in_ema.py`,
`tests/test_a_rejected_claim_sent_again_in_ema.py` and `tests/test_work_on_the_ar_is_dated_by_the_ar_that_showed_it.py` show
each case.

### The lists say what the item's page says (Dec 29, 2026)

The export's "What to do" column, Ask and the item's "What to do" box now give the first line of the item's own page, in
every state: Work now, Waiting, Done, Let go and Can't be checked. The analysis writes that line down for each open item as
its last step (`findings.page_step`). A line that names a day is used until that day, then the page's words are worked out
again. Before, the lists had words of their own: 198 second payers' shares read "Send the claim to the second payer" where
the page said that payer already had the claim.

What a line and a page say, by case:

- **When not to work it.** Where the page leaves that to its steps, the line ends with it: "If the note shows none of it
  (only the surgery's own work): let it go."
- **A note nobody here has read.** The line begins with reading it: "Have a coder read the visit note of (day) first. It
  shows ...: appeal. It shows none: let it go with that reason." RemitWatch never says what a note shows.
- **The insurer's own name.** Some groups hold many insurers (Medicare supplements, plan administrators, other Medicaid
  plans). The list, the export, the page and Ask name the insurer itself, never the group.
- **Before the patient is billed.** Where the diagnoses may be in the wrong order, or another plan may have covered that day,
  that comes first, and the main button is no longer "Billed the patient". An insurer's answer that only asks for a paper
  (the other insurer's EOB, records) is no bill to the patient: the step is to send the paper.
- **A claim the insurer answered again.** The line names the request that is left, never only "work that answer". Where the
  insurer's time for a second appeal has passed, it says so.
- **A claim still under review.** Where the same remittance or a later one gives the real answer, that answer is the one worked.
- **A refusal the insurer only ran again.** An answer it gave in between still stands: the service left to the patient as
  second payer stays the patient's.
- **An older and a newer refusal of the same whole claim** are one row, also where the newer one can't be checked yet.
- **A visit refused more than once for a missing modifier that was on it** is disputed with the note, not corrected again. A
  second refusal of a line that went out without 59, beside the same line paid with 59, asks for 59. A visit that can still
  go as a corrected claim says which modifier the day's surgeries call for.
- **The other insurer's EOB.** The step says whose, where any file on hand names it. Where none does, finding that plan is
  the first step.
- **A growth removed before its report came back.** The visit note decides; the page no longer says the earlier surgery did
  not treat it.
- **A follow-up whose last day has passed.** The last step is to let it go, or to prove that the first send was on time.
- **An answer that may be in EMA already.** An item near its last day is listed though EMA's reports end before its answer was
  due. Its line starts with the look in EMA, in every list.
- **An authorization the insurer turned down.** Where the insurer put that on the patient (PR-39, say), the authorization is
  looked up first. The patient is billed only if there is none.
- **A line EMA shows priced and not paid.** That is no refusal. What is left is the patient's copay or deductible, or a service
  the plan leaves to the patient, so the step is to read the EOB. Beside a refused line it is left out of the amount.
- **An answer EMA posted without its check number.** Where EMA holds all of the answer's reductions on one day, to the cent, they
  are the insurer's answer, not a write-off a person made.
- **An older answer of the insurer.** Where EMA holds a newer one, the page no longer asks to post the older one first.
- **A posting in EMA with no amount, no check number and no reason,** later than the charge of a claim nobody answered, is
  the first thing to open.
- **"Worked since"** is said only of the practice's own work. An insurer's own write-down is no work, and a newer answer that
  only EMA shows is looked up first.
- **Money in EMA on a refused line.** The first sentence says whose it is: the first insurer's payment, a part this insurer
  paid, the payment of another line with the same code that day, or a payment taken back since.
- **The sums.** The first sentence gives what the insurer allowed, its usual price and the difference, and names what the
  insurer may take back once the line is paid in full. A line priced below the usual price is "Paid short", also where the
  insurer gives a reason such as CO-147.
- **The reason codes.** Only a code on the remittance is called the insurer's answer. A code that only EMA posted is named as
  what EMA wrote the line off under.
- **Another line of the visit that waits for its answer** is named as waiting, not as work to do together.
- **A modifier the remittance leaves out.** Some insurers send back a claim's line without all of its modifiers. The newest
  claim file sent before that answer says what the line carried, so the page never asks for a modifier that was already on it.
- **A modifier the insurer refused already** (79, then 58, say) is not called the fix by itself: the page gives the day of that
  refusal and asks for the note with it.
- **A claim that goes to another plan** (the insurer said it is not the patient's plan, or that the patient was not covered
  that day) is dated by the right plan's own last day, in the list and on the page. The appeal of the insurer that refused
  it is no day of this claim. Where RemitWatch does not know the plan's rule, it goes by the limits plans commonly set: 90
  days from the visit, then "send it now" by 180 days, then by a year. The page says that this limit is not confirmed.
- Where the right plan is known, the claim stays on the list until that plan's last day. Before, it closed when the appeal
  of the insurer that refused it ended. While nobody knows the plan, that insurer's window still ends the search.
- Where the practice has moved the charge to another plan in EMA and no claim went out, the page says so: "EMA has moved the
  charge to (the plan) since, with no claim to it on file."
- A remittance can name the right plan by its Medicare contract number (a letter and four digits). The page gives that
  number, and the insurance company behind it where it is known.
- **"Nobody worked it"** counts from the insurer's last answer. A claim answered before and sent again says "since the last
  answer".

Second payers:

- A payment made as if no other plan had paid, then taken back, is not asked back: only the share the first payer left is.
- A copy of a claim that another claim already paid, a share already paid on another line of the claim, and a share that is
  already on the patient's account in EMA are done, with the posting as proof.
- A plan that left the year's deductible to the patient on another bill leaves it here too, whichever group (PR, OA or CO) it
  reports that under: the patient is billed.
- A plan that pays only after Medicare (a supplement) is never named as the plan to send a claim to that Medicare refused as
  another plan's. The step is to find the plan that covered the day.
- A share that went to another insurer than EMA lists names the one that has the claim, and says that EMA lists another.
- Where the second payer was billed another code than Medicare paid, the step asks it to process the share, not to compare
  the codes.
- A Medicaid member's service on the member's own account comes off it.
- A claim to the second payer that nobody answered leaves the list where EMA has closed the visit since it was sent. A write-off
  a person posted is that person's decision, on the owner's list of staff write-offs. A contractual posting that leaves nothing
  open is the second payer's answer, and the item is done.
- Lines "waiting for the same answer" are only the ones the second payer still owes. A line that is to bill to the patient is
  named as that.
- **A second payer that answered too early (Dec 30, 2026).** Medicare refuses a service and sends the claim on, and the second
  payer answers $0: there was nothing to pay. Weeks later Medicare pays the service and leaves a share. That $0 is no answer to
  the share, so the item says "answered before this payment came", and the step is to send the second payer the new remittance.
  The rule for the practice: after every Medicare appeal that is won, send the second insurer the new remittance.
- **A second payer that was asked first (Dec 30, 2026).** Medicare refuses a claim because another plan pays first, and that plan
  answers weeks later and leaves a share. Medicare has not seen that answer. The share is listed, the item says "refused the claim
  before that answer came", and the step is to send Medicare the claim again as second payer. Original Medicare takes no corrected
  claim, so it goes as a new electronic claim.
- A claim that went to another insurer counts as work on a refusal only while that insurer's answer is still to come. Where that
  insurer had answered before the refusal, the page asks the refusing payer which plan it holds as the one that pays first.
- What a second payer had paid of a smaller share answers that part only. The item is worth what is left.
- What the first insurer left to the patient stays theirs when the second one refuses the claim. Once they have paid it, the item
  is done. That money is never paid back to them.
- **Two plans with one insurer** (two family members' plans, say) are two payers. What one plan answers, pays or takes back is
  never the other's, and the page says "the first plan" and "the second plan".
- **A question filed under the patient's name.** Some insurers file "another plan pays first", "we asked the patient" or "a
  paper is missing" under the patient's group. Nothing has been decided, so it is the practice's work: the page says whom to
  ask, and never to bill the patient first. A refusal for a work injury or another accident says to ask the patient about it.
- An older refusal, a newer one of the same service and the reversal between them are one item: the newest answer's. That holds on
  one remittance too: an insurer that puts a visit on the patient, takes that back and refuses it the same day has refused it.

A write-off on the patient's side of EMA (a hardship write-off, say) that takes all that was left of the charge closes the item,
also where the insurer's usual price is higher than the amount written off. EMA posts some remittances up to five days before the
payment date they carry: such a posting counts as the insurer's answer, so a write-off after it still closes the item.

Which insurer a claim nobody answered went to is read from the payer's name on the claim as well as its payer ID: one ID can
stand for several plans of one company, with different times to send a claim again.

What a refused line is worth (its amount on the lists):

- A refused procedure counts at the place it would have had that day: the day's dearest at the full price less what the
  insurer would then take off the one it paid, any other at the insurer's share for a later procedure.
- A line the insurer paid and took back is worth what it paid then, never more.
- A visit billed at a higher level than the insurer paid is worth the difference between the two prices.

**Medicare's payment that went to the patient (reason 100).** When a claim is sent again, a payment the patient made can go
out on it, and Medicare then pays that part to the patient. The item's amount is what Medicare sent the patient for this service,
less what EMA shows from another insurer. The page says what the patient has paid on it, and the practice manager decides how to ask
for the rest. When a Medicare claim is sent again, leave off it what the patient paid for the visit's other services.

### What testing on the past added (rules 2.29, Jan 1, 2027)

The site was run again as of earlier days, and what insurers paid later was compared with its list of each day. Every row the new
rules brought was then read by hand. What had been missed or told wrong became these rules:

- **A supplement that does not pay the deductible.** Most supplement plans sold today do not pay Medicare's yearly deductible. Where a
  supplement refuses a share as no benefit of its plan (96, 204 or 275, or A1 with N130) and the share is all deductible, it is the
  patient's: EMA bills it and the item is done. A coinsurance refused so is asked about at the supplement, with Medicare's
  remittance. The visit's note answers neither.
- **A second lesion Medicare calls a copy.** Medicare pays most of these later with no new claim, some after six months. So the row
  stays for the year in which Medicare reopens a claim for a clerical error, and the first lesion's payment or deductible never
  closes it. The step is to read the note, and then to ask for a reopening that tells the two sites apart. An insurer that answers one
  lesion in several lines, each marked "paid before" (B13), has answered one lesion.
- **A patient whose name the insurer spells another way.** EMA's charge is tied to a claim by the name on the remittance or by the
  name the practice sent. Before, a share EMA showed as paid could stand on the list.
- **"Nothing is left", said too early.** A second insurer's $0 answer (OA-23) speaks for what the first insurer had left on that day.
  A share the first insurer leaves later is open, also where the second insurer then takes the new claim for a copy (18, B13 or 129).
  The step is to send it the new remittance.
- **A claim put right on one remittance.** An insurer that corrects an answer takes the old one back and prints the new one beside it.
  Each reversal is paired with the answer it undoes, by its amounts and its reasons, never with the new one.
- **A Medicaid plan that says "send it to the other insurer"** (22, 24 or 109) although that insurer has answered gets the claim again
  with that answer. The member is not billed.
- **The practice's own code missing on a Medicaid claim** (N255) says nothing about the clinician: it is put right on the claim. Only
  N198, N767, 208 and 185, and N288 or N570 without N255, say that the clinician is not set up with the plan.
- **Another plan behind the same company's name.** A Medicare Advantage member of another state's Blue Cross plan can come through the
  local plan as an ordinary claim. The plan's name, EMA, or the federal 2 percent cut says so, and the row takes that plan's price and
  deadline. Where nothing says so, but the claim's other services (two or more) were all allowed Medicare's fee to the cent, the
  payment is right.
- **A visit cut to half beside a procedure.** An insurer that does this often is one question for the owner (EM25_REDUCTION_POLICY). It
  holds every such visit, those cut to half of last year's price too, and a half never counts as the insurer's usual price.
- **A small cut on every payment.** A share of up to 5 percent that a plan takes off nearly everything it pays is its price, and no
  part it refused. What the federal 2 percent cut held back counts as paid.
- **A refusal only EMA shows** is never dated before the visit, nor before the claim went out.
- **A service Medicare calls not necessary** is billed to the patient only after the advance notice they signed has been found.
- **A claim written off as filed too late** that the insurer had answered in time shows the step that answer asks for.
- **A time limit nobody has confirmed** ends nothing. Past it the row keeps the step its answer asks for, with "do it now".
- **A bill to a patient** is never more than the insurer that pays first left, also where only EMA shows its payment.
- **Two lesions on one claim.** What one insurer pays and what the next one adds are parts of the same lesion's money, so they never
  count as two lesions paid. Medicare's payment for one lesion after a reopening does not close the row of the other. A lesion put on
  the patient is a row of its own, for its whole amount, also where the other lesion was paid.
- **A payment taken back under another name.** EMA files some Medicare Advantage payments under the insurer's plain name. A payment
  and its takeback count together as one insurer's, so a share paid and taken back is open again.
- **Whose answer it is.** Where only EMA shows what the first insurer paid, a second insurer's remittance never stands in for the first
  insurer's answer.
- **An item that leaves says why.** A share the second insurer or the patient had already paid, a plan's usual small cut and a service
  another insurer paid in full leave by name ("Why did this change?"). If a restart cuts a run off, the next run gives the
  reasons the first one never saved. The check for items that vanish runs in every analysis. Where it cannot run, it says so and
  counts as an error.

### What only EMA shows, and claims sent again (rules 2.30, Jan 1, 2027)

- **A deductible only EMA shows.** Some insurers' answers reach EMA and never RemitWatch. Where such an answer priced a service, paid
  nothing and left it to the patient, and a second insurer on file never answered, the service is a row: bill the second insurer. Its
  claim needs the first insurer's EOB, which comes from EMA's posting or the payer's portal. A Medicaid plan that comes second is asked
  for what its own price leaves, and never for a clinician it does not take.
- **A payment taken back and made again.** Where only EMA shows an insurer's new payment, made after it took an older one back, the
  share is what the new payment left. A second insurer's answer from before that day says nothing about it. What the second insurer
  still holds of the older share comes off. Where the second insurer refused the whole claim after that day, its refusal is the one
  row.
- **What an insurer keeps of its own payment is nobody's share.** Medicare and its Advantage plans pay 2 percent less than their
  price (CO-253), and Medicare's quality program adds or takes a little (CO-144, CO-237). The price less the payment holds that
  too, so it comes off before the second insurer's share is counted.
- **Money kept for another service.** An insurer can take back part of an old payment and keep the rest for another service on the
  same claim. Its answer to that other service says so: "previously paid" (B13), for just that amount. The rest then counts as
  payment of the other service only. It doesn't matter whether the insurer answers the service in one line or in several.
- **Claims sent again, on rows with no claim number.** Some rows hang on a visit in EMA that no remittance ties to a claim. RemitWatch
  now finds the practice's own claim for that visit by patient, day and services, so the row sees the modifiers and the authorization
  that went out, and a claim sent again since.
- **Which insurer a claim went to.** A claim sent to the first insurer again is not one sent to the second. The second insurer's
  refusal stays on the list, and the first insurer's answer to the new claim is not work on it. If the first insurer takes its payment
  back and pays again, that is its own part: the share the second one refused is still open.
- **A claim taken back twice.** An insurer can take the same claim back two times. The second time undoes what it had paid again in
  between, never its payment of another claim for a like amount.
- **Letters.** A letter is offered only where RemitWatch can write one. Where the insurer's remittance is not on file, the page says to
  send the request on the insurer's portal or its dispute form, with the claim number, the day and the code.
- **One plan, two names.** EMA and the remittances can name one plan differently, as they do with Wellcare's Medicare plan. Both names are
  one insurer now. Its own answer is never taken for the second insurer's, and a deductible it left is the second insurer's to answer.
- **Many plans, one name.** Since June 2026 Humana prints one name, HUMANA CARE PLAN, on every remittance, for its Medicare Advantage plans
  and for its supplement to Medicare alike. The kind of plan is now read from the claim itself, where the insurer names it in a code. So what
  the supplement answers after Medicare counts as its answer again, as it did under the old name.
- **How long a claim waits for its answer.** RemitWatch learns each insurer's time from its own answers. A time over 90 days is not the insurer's:
  it comes from a few claims somebody had to chase, or that went to another insurer first. Such a claim is now called late after the usual
  45 days, long before its last day to be sent again. A plan that pays by paper check, with no remittance, is waited for as long
  as its checks take, 90 days after the visit at the most. A page says "answers 95% of claims within ... days" only where that time was measured.
- **A rejected claim stays listed** when its insurer's time is read longer later. Only its answer, or a new claim, takes it off.
- **Running the analysis twice** on the same files changes no row: one made and folded in a run gets its final state in that run.

### What worked before, and refusals given up too early (rules 2.32, Jan 2, 2027)

RemitWatch was run as if it were the end of 20 past months, and every claim an insurer paid later was looked up on that day's lists. What
was missing became rules.

- **What worked before.** A refusal's page says what came of refusals like it: the same insurer, the same reason and the same kind of
  service. It reads, for example: "sent again with 79 added, 21 of 22 paid, sent up to 153 days after the service". The count comes from the
  practice's own claim files and remittances, so it grows by itself. It tells six cases apart: a modifier added or taken off, other diagnoses
  or another order of them, another place of service, an authorization number added, nothing changed, and no new claim sent. The same reason
  can stand for several rules of an insurer, and the remark beside it tells them apart (97 with M144, 97 with N19). So the count is by reason
  and remark first, and by the reason alone where fewer than three claims had that remark. Fewer than three claims say
  nothing, and a modifier is named only where this claim lacks it. The files do not show appeals, so a refusal paid with no new claim may
  have been appealed. Where nothing like it was ever sent again, the page gives how often the insurer paid such a refusal later, as before.
- **A visit taken for a routine exam.** An insurer can refuse a visit as a routine exam (reason 49) because of the first diagnosis on its
  claim, for example counseling. Where the claim names a skin problem further down, the row asks for the visit to go again with the
  problem first. Medicare takes no corrected claims, so there it is a new claim, within a year of the visit. The row stays although the second
  insurer put the visit on the practice under its contract, or EMA's posting rule wrote it off (reverse that write-off when the claim goes
  out). A payment, the patient's own payment or a person's write-off takes it off. If the note says the visit was routine, let it go. The office can prevent this refusal: put the
  problem first before the claim goes out.
- **What the claim lacked can be added at Medicare for a year.** An appeal has to go within 120 days. But Medicare corrects a clerical error, such
  as a missing modifier, until a year after its answer (42 CFR 405.980). Where the row's own step is such a correction, the row stays on the list
  until that day, with its step, and its Due column names that day. At other insurers the same holds by their own limit for a
  corrected claim. Once the appeal's day is over, every list calls such a row "Fix and resubmit", and the app does not fax an appeal for it.
- **A refusal Medicare pays once the claim goes again.** Where every other window of a Medicare refusal has closed, and the practice's record
  shows that Medicare pays such a claim when it is sent again, the row stays until a year after the visit. Its step is the new claim. If that
  comes back as a duplicate (18), let it go. Once Medicare has paid the service, to the practice or to the patient, no new claim is asked for.
- **What the first insurer left unpaid, hidden behind the second one's refusal.** Some insurers' answers reach EMA and never RemitWatch. Where such a
  first insurer paid nothing for a service and gave no reason, and only the second insurer's refusal is on a remittance, the
  refusal was taken for the answer to the service. Now the service is a row against the first insurer: get its EOB for the
  reason first. Where the second insurer has paid the service, there is no such row, also while EMA has not posted that payment yet.
  A deductible the first insurer left to the patient is asked of the second one, once.
- **An answer the insurer took back.** An insurer answered a claim and paid nothing, for example because of the deductible, then took that
  answer back and put nothing in its place. The office sent the claim again, to the same insurer or to another one. The old answer counted
  as the new claim's answer, so nobody would have chased it. Now the claim sent again waits for its own answer, and is a row when none
  comes in time. Money an insurer took back keeps its own row, as before.
- **A second insurer that went by the first one's refusal.** Medicare refused a visit, later paid it and left a share. The second insurer's
  $0 came after that payment, but it names no payment by Medicare for the visit, though it names one for the claim's other services.
  So it had read the refusal. The share is a row now: send the second insurer the new remittance. Before, only an answer that said "nothing
  was left" was read this way.
- **The weekly check** counts a service past its insurer's window as on the list, as long as the row that holds it can still be worked another
  way. It was counted past its window before.

### Takebacks and payments never posted: what the insurer's own remittance says (Dec 29, 2026)

All 78 open items on the Payments tab were read against their remittances and EMA's postings. What was wrong became rules.

Money an insurer took back:

- **The insurer's own reason.** Where its remittance says why, the page says it. The patient was not eligible that day: check
  the coverage and send the claim to the plan that covered the day. Bill the patient only where no plan did, and dispute the
  takeback where the insurer did cover them. Refused as a duplicate of the very payment it took back: ask the insurer to pay
  the service again.
- **A second insurer's share.** Ask why it took its part back before anybody bills the patient. The red "Bill the patient" box
  stays off until then. Where no EMA report covers the visit, the item waits under Can't be checked.
- **Which service it was.** An entry for a whole claim names no service. Where its amount is exactly one payment with the cut
  the insurer had kept of it, or exactly what a later answer lowered one service by, that service is the one.
- **A service the practice's corrected claim left out.** Nothing is owed for it. The item is done, with the corrected claim and
  EMA's reversal as proof. Where EMA shows the service billed again, the page says so.
- **Already in EMA.** A takeback EMA holds is never asked to be posted. What EMA holds under the number of the remittance that
  withheld decides it, every posting there added up, before any posting that only has the same amount.
- **Posted, then taken off again.** Somebody took a takeback's posting off, so EMA shows the visit as paid although the insurer
  kept the money. The visit is work, and the page asks for that posting to be put back. (Until December 29, 2026 the visit was
  closed as part of a correction: one visit, about $890.) Money posted again under a number of its own is a payment.
- **Paid and withheld on one remittance.** No money moved. Where EMA has neither half, nothing is asked to be posted.
- **An insurer that gives no day of service.** Many second insurers leave it out. What they paid counts beside what they took
  back, so the page asks only for what EMA still shows too much of. (Before, four credits asked for about $280 in takebacks EMA
  had already taken out.)
- **Whose takeback it is.** A remittance names a claim by its whole number. A claim numbered "0" no longer draws the takebacks of
  other claims to itself.

Payments EMA never posted:

- **The deposit.** The page gives the amount the bank received. Where the insurer kept part of the payment for another claim, it
  names that claim and that amount. Where it kept all of it, the page says that no deposit came.
- **More than the check.** A plan that pays part of a fixed benefit to the patient reports more than its check. Only what the
  check brought is money to post.
- **Gone back before.** An insurer sometimes reverses less than it had paid and pays the claim again. The difference had already
  gone back to it. Where EMA holds what the newest answer pays, nothing is left to post.
- **A claim EMA closed.** The page says how much of the write-off to take back, or to see what closed the claim first.
- **Taken out twice.** A person took a payment out of EMA, and the insurer's own takeback was posted as well. The page names the
  entry to reverse. Nothing new is posted.
- **No claim in EMA.** Find the visit first.
- **While EMA's Production report is old** (more than 14 days), payments listed before are judged again as of the day that report
  ends. Nothing new is listed until a newer report is loaded.

### Hiding a reason for a payer

When a payer is known never to pay something (a visit with modifier 57 at some payers), open one such item and click "Hide ... for (payer)", or pick the reason and the payer on a list and click "Hide ... for (payer)". Its open items go to Let go with the note typed, and so do new ones after each analysis. An item someone has started, sent or reopened stays as they left it. "Hidden" beside the list's count lists the rules, each with the number of items the rule itself let go (what "Show again" brings back; items a person let go by hand are not counted). "Show again" brings back what a rule hid. A rule removed this way is kept, with the day it was removed, so applying the journal again later changes nothing. Claims the payer never answered, and claims rejected before reaching it, are never hidden this way (`actions.NEVER_HIDDEN`).

### Listed by mistake: turning a pattern into a rule

When a biller opens an item that was already worked or paid, they press "Already worked or paid?" on its row or in its
panel and pick what happened. (The row has the button where the list has room for it whole; beside the docked panel and
on a phone it is in the item's panel.) It leaves everyone's list at once as their decision, and "Put it back on the
list" in the item's panel undoes it while the report stands; neither the report nor the put-back then counts as anyone's
work. A payment the payer makes later closes a waiting report as
Paid, and that Paid stands. A spot check answered "already worked" or "already paid" does the same. Today, Progress and
the weekly email never count a report as sent or paid.

The owner reads the reports on the Results tab, in the panel "Listed by mistake":

1. The totals by reason and week by week say how often the list is wrong, and why. Every number opens the items behind it.
2. "By pattern: what to turn into a rule next" groups the reports by the reason RemitWatch listed them, the payer group,
   the code, the group of the payer's reason (CO, PR, OA) and what the person said. The rows with the most reports and
   dollars come first. "The rule that listed them" names the detection rule and its version.
3. "N similar items still listed" opens the Worklist with exactly the items of that pattern still on Work now. Each of
   them carries the hint "Check EMA first" until someone looks.

To turn a pattern into a rule: open two or three of its reports and their items, and find in EMA or on the remittance
what showed the work or the payment (a note on the A/R, a posting, a second payer's answer, a corrected claim sent). Write
down that fact and where it is found, and hand it to whoever changes the rules, with the finding ids from the lists. A
rule is changed in the code with a test (CLAUDE.md, "Working on a problem"); the people's reports are never turned into a
rule by themselves. When the new rule is out, the pattern's similar items leave Work now at the next analysis, and new
reports of that pattern stop. A report is never counted as money recovered, written off, lost or given up.

### A code not pursued from any payer (the owner's rule)

The owner's decision of Dec 1, 2026: code 77600 is never pursued, from any payer. The owner makes such a rule on the
Write-off policy page, in "Codes not pursued from any payer": type the code (or several, with commas) and why, press "See
what it lets go", read the count and the dollars, type the count back and press "Stop pursuing code ...". Where the site
has an owner's password it is asked for (the same one that opens the Providers tab); without one, anyone signed in can
make it. A rule for every payer always names its codes: never a reason, a modifier or a code family alone. Each site
keeps its own store, so the owner makes it on the server's site, where the billers work (and on the Vercel site too if
it is used).

What it does:
- Every open item wholly on the code, from any payer, goes to Let go with the owner's words in its history, now and after
  every analysis: denials, short payments, a second payer never billed, a claim no payer answered or that never left EMA,
  and a contract question about the code. An item someone has started, sent or reopened stays as they left it, and so
  does one already done (paid, or settled by the patient or a second payer) or held by another owner's policy.
- A claim that holds the code among other codes stays listed for the others: the next analysis leaves the code's lines out
  of its amount (whole-claim denials, claims no payer answered, EMA's never sent, rejected and denied claims, a repricing
  request, and the reasons EMA posts as contractual), and the item's panel says what was left out and its dollars. A claim
  whose other lines are nothing to chase (billed at $0 or under $1, a post-op visit, G2211) is wholly the code's: the next
  analysis lists the code's lines alone and lets it go. A G2211 denied beside the code is not listed on its own either: a
  G2211 is listed to correct only beside an office visit the payer answered that day, so one beside the code alone stays
  off every list. A reason EMA posts as contractual is different: it lists G2211 and every other code's write-offs, so it
  is let go only when no other code holds a written-off dollar under it. A G2211, a 99024 or a small charge written off
  beside the code keeps the reason listed for them, without the code's dollars.
- The rule lets go only what is wholly on its codes, at every analysis. An item it let go that later holds money on another
  code too (a reason EMA posts as contractual gains another code's write-off in the same year, a claim gains a line) is
  listed again at the next analysis, To do, and its history says why. An item someone decided after the rule stays as they
  left it.
- The owner's contract questions leave the code out too: a contract question about the code itself goes to Let go, a
  clinician's rate gap and a payer's multiple-procedure terms lose its claims and dollars (the panel says what was left
  out), and the comparison with Medicare on Bigger wins and Contracts leaves its lines and dollars out.
- Money owed back is never the rule's: a credit balance, a refund, an 835 payment EMA never posted stay listed.
- What it lets go is an owner-approved policy: counted on its own line, "Not pursued by the owner's rule: N items, $X", on
  Today, Results and in the weekly summary, never as given up without a decision, lost to a deadline or at risk. The dollars
  left out of claims kept for their other codes are said on the same line.

The Hidden list (beside the Worklist's count) shows it as "Every payer: code 77600 (not pursued, the owner's rule)" with
the items it let go. "Show again" there, or "Pursue it again" on the Write-off policy page, takes the rule back (the owner's
password again): what it let go comes back to the lists at once, and the next analysis gives the claims their lines back.
On Vercel the rule goes through the journal like any change and the next analysis (Run the analysis now) applies it.

### Work already on file that keeps an item off Work now (the sweep of Dec 2, 2026)

A sweep of every listed item found items already worked or settled that the rules missed. What the analysis reads now:

- EMA's claim action says a corrected claim was sent, but no 837 of the bill went to that payer after its answer (or the
  payer answered the newest one), and every window has closed: the item is lost to the deadline, with the 837s as proof.
  This needs the 837 files on file to run from before the answer to the last window, and the bill's own claim to that
  payer among them (a bill sent on paper or through a portal shows nothing). "After its answer" means after the claim the
  payer answered: a claim sent after the day the payer received that one is another claim, even when it went before the
  answer's payment date (the ERA comes a day or three before it). With no received date on the 835, a claim sent from
  three days before the payment date on counts. Such a claim with no answer of its own is a follow-up, never lost. A new
  answer, a new send of the claim or a person's To do since the action first showed brings it back. Appeals, records and
  reprocessing requests are never decided this way: one filed in time waits for its answer.
- A decision not to appeal in EMA's billing note is the person's decision (see the note reader, below).
- A denial whose answer says another payer pays first (CO-109, the coordination-of-benefits 22, the coverage dates),
  followed by a new claim of the visit to another payer as the primary payer that EMA's A/R shows Payment Pending, waits
  on that payer for its usual answer time, then comes back as a follow-up with it. The answer that says so may be the same
  payer's later one (the judge's reads of 11 Dec 2026): one Medicare contractor returned the claim as unprocessable, the
  practice sent it as a new claim to the contractor whose jurisdiction it was, and that one answered that another payer
  pays first (PR-22, processed as secondary). Traditional Medicare counts as one payer across its contractors, and the
  words name the answer that said another payer pays first.
- EMA's A/R shows the share on the second payer's own claim (the Secondary coverage, Payment Pending, a balance): the
  second payer was billed. The item waits for that payer's usual answer time from the first A/R that showed the claim, then
  comes back as "ask the second payer about its claim", never "bill it". A newer A/R that shows the claim rejected or
  invalid brings it back at once to correct and send again; so does a claim the A/R no longer lists with nothing paid. A
  line the A/R shows back on another coverage is "never billed" again. Once every window has closed (the second payer's
  own limit for the claim included), such a follow-up, a rejected claim or a new answer nobody sent is lost to the
  deadline, as any follow-up is, on the later of the two days.
- EMA voided the claim: its charge was taken back, so there is no claim to bill, and the second payer's share of it is not
  listed. EMA's charge postings show that, never its status alone. The share is counted with its dollars (meta ema:wiring,
  snb_ema_voided). When EMA entered the claim again and moved the first payer's payment to it (the same patient, date and
  code, or the code the payer paid), the share is listed on the new claim, once. Its step says to bill the new claim, and
  Open in EMA opens that one. Its drawer shows the new claim's postings and balance; the claim EMA voided is one row apart,
  named so and never counted. What the patient paid for that date and code comes off the share on the new claim, also when
  EMA posted the payment with no claim number, before the void or after it. The second payer's answer on the new claim
  settles it. An item a person billed stays theirs.
- An 837 to the second payer dated up to three days before the first payer's answer (an ERA is posted before the payment
  date it carries), or whose claim names the first payer's answer in its coordination of benefits, is the second payer's
  bill. If the first payer answered again after it and the patient's share changed by more than $1, the item says to send
  the second payer the new answer.
- What detection reads as a second payer never billed (release 2). The service is the code billed: where the payer paid
  the line as another code, the share is read on EMA's line of the code billed, or on EMA's line of the code paid where
  EMA holds none of the code billed or voided it and charged the code paid. Another payer's line of the code paid
  answers it too, unless the payer answered another service of the bill and day billed with that code. The item's title
  names its own code. A patient's payment posted on the claim never hides the line: the share less what the patient
  paid is still the second payer's. Another patient's payment never answers the line: only the patient's own other EMA
  claims count, matched by name and date of birth together, never by name alone. A payment by the first payer's own
  company under another payer id or name is the first payer's money, never the second payer's answer. Where the claim
  map holds the bill only as a conflict, EMA's line is the one on which EMA posted the first payer's own payment (its
  check, date, code and amount), or, for a crossover that names no carrier, the patient's one line of the date and code;
  the item says how its line was found. Every share the rule leaves out is counted under its reason with its dollars
  (meta ema:wiring): no EMA line and no carrier named, no second payer on file, another payer paid in EMA, the second
  payer answered (in EMA or on an 835), self-pay, the second payer is the first payer, Medicaid, the patient paid it, a
  spending account paid it, G2211 or 99024, a crossover inside its 45 days, a date the Production report does not
  reach, past the limit.
- What the first payer paid of the share itself comes off it. A payment EMA posted on the service on or after the day of
  the answer that left the share, by a check no 835 on file carries (a paper check, for example), is that payer's own
  money: the item is worth what is left, names the payment, and says to send the second payer both EOBs. With $1 or less
  left there is no item, and the share is counted (meta ema:wiring, snb_answered_since). An item a person billed is done
  then, never dropped: it says who paid, and that one of the two payments may be owed back if the second payer pays too. It
  counts nothing as recovered. "EMA wrote the share off" is said only when an adjustment closed the line, never when a
  payment did.
- A bill the first payer put wholly on the patient, with a second payer on file that never answered (the owner's decision
  of 22 Dec 2026). The first payer allowed the service, paid nothing, and left all of it to the patient: the deductible
  most often, or a copay or coinsurance as large as the price. A second payer may cover that share, so it is an item of
  the same kind as one left beside a payment. Where the first payer sent the claim on itself, the item says so and asks
  for the second payer's answer; else it says to bill the second payer. Its title gives the whole amount and says it is on
  the patient. The step also says what to do if the second payer leaves it to the patient too: move it to the patient in
  EMA and send one statement. How likely the second payer is to pay decides how high the item stands, by the first of
  these that rests on ten answers or more: what this second payer did with this patient's last such bill (one that covered
  the deductible once nearly always covers it again, and one that left it to the patient nearly always does so again), its
  own record with such bills, then every second payer's. The item says which. No item is made where the first payer paid or denied the
  service since, took its answer back, denied part of the line beside the share (that denial's item works it), names an
  earlier payer's answer, or is not the payer EMA bills first. Each is counted with its dollars (meta ema:wiring:
  snb_answered_since, snb_denied_beside, snb_first_payer_differs), with the reasons listed above. "Paid since" counts what
  the first payer paid for the same patient, date and code on another claim of the practice too, after it had put this one
  on the patient: the visit was billed again there. A share that answer left is that claim's own item, never a second one
  here. An answer of the same day or before, or one for another site (a modifier such as 59 or RT says so), is another
  service's and takes nothing off.
- One item asks the second payer for every line of the code the first payer left a share on (two lesions, on one claim or
  on two claims of the visit that EMA billed both): their shares are added up, a share beside a payment and a line wholly on
  the patient alike. Each line is read by itself: "paid since" is a later answer to that line, never its neighbour's
  payment on the same remittance. A claim answered again takes the place of its own lines. The same answer given again
  changes nothing: the wait and the filing limit count from the first one, an item a person let go stays let go, and what
  the second payer answered in EMA since the first one is its answer. The weekly check counts the same dollars by a reading
  of its own.
- What is still left out of the bills put wholly on the patient, each counted with its dollars where a count is named
  (meta ema:wiring). A share beside a denial of the same service is left to that denial, also where the denial has no open
  item: it is then on no list, only counted (snb_denied_beside), and the weekly check shows it as a gap. The same goes for
  a resend the first payer denied later (snb_answered_since), but never for a bill a person has sent to the second payer:
  it stays theirs until that payer answers. A second payer that says another payer pays first (CO-22,
  with service lines, answered as if it were the first payer) is read as done, and the weekly check shows the share as a
  gap: that insurer's file has to be corrected and the claim sent again. A first payer's $0 answer that only EMA holds (a
  paper remittance) makes no item and no count. One whose payer EMA files under another company's name is counted
  (snb_first_payer_differs), and so is one on a claim EMA voided and entered again (snb_ema_voided).
- Medicaid as the second payer. A share left beside the first payer's payment is worth what that payment left of Medicaid's own
  price, and each plan's own answers on file say what that is (`remitwatch/medicaid_second.py`; Jan 1, 2027; until then every
  such share was only counted). Where the price is known, from what the plan pays as the only insurer or from a share it paid in
  part, the item asks for what is left of it, and with a dollar or less left there is no item (snb_medicaid_pays_nothing). Where it
  is not known, a plan that paid something on fewer than a quarter of eight or more such shares is not asked (snb_medicaid_second);
  any other is, for the share, and the item says that less may come. The same holds for what is left of a bill the first payer put
  wholly on the patient and then paid a part of itself.
- A clinician a Medicaid plan does not take. Most refusals of a second share had one cause that no biller can cure on a claim: the
  clinician is not enrolled. Where the plan's newest answers on a clinician's claims (up to eight of the last year) are nearly all
  refusals over enrollment, or its state's own program answers so and the plan never paid that clinician, the share is counted
  (snb_medicaid_not_enrolled) and not listed: it waits for the owner's enrollment question. The clinician is the one our claim names,
  for a Medicaid remittance gives the practice's number or none. The every-dollar pass names these shares "The Medicaid plan takes no
  claim of this clinician until they are enrolled with it", with their dollars. The same holds where Medicare sent the claim
  on to that plan itself and its remittance says that the patient is a Qualified Medicare Beneficiary, whatever second insurer
  EMA lists: nobody but Medicaid can owe that share. For any other patient the insurer EMA lists is asked.
- A bill the first payer put wholly on the
  patient is listed like any other (the owner's decision of 23 Dec 2026), at what Medicaid usually allows for the service, never
  more than the share left. Where none of Medicaid's own remittances price the code, the item asks for the share and says that
  less may come. A price of $1 or less makes no item (snb_medicaid_pays_nothing). When Medicaid refuses such a bill for a
  reason that can be corrected (information missing, for one), its refusal is the item, at Medicaid's own price, whatever claim
  status it carries. A Medicaid member is never billed: when Medicaid pays, that is payment in full, and when its refusal
  stands or its limit passes, the rest is written off.
- A claim a Medicaid plan refused whole after another insurer had answered (Dec 31, 2026). Medicaid weighs the first insurer's
  money service by service: it pays its own price of each one less what that insurer paid of it, whatever the claim's other
  services brought. So a visit the first insurer left on the deductible is still Medicaid's to pay, though that insurer paid the
  procedure beside it in full. The refusal's row asks for that much of each service (never more than was left of it), and the claim
  is done only when every service brought at least Medicaid's price. Only a deductible, a coinsurance or a copay is such a share:
  what the first insurer does not cover (PR-49, PR-204, PR-96) is no share. Where Medicaid's price of a code rests on a few
  payments, or none, the row says "about", and that price never closes the claim. This holds where only EMA shows the first
  insurer's answer too (`states._left_by_first`): there a service counts when EMA posted that insurer's reduction of it and less than
  half of Medicaid's price came.
- What the second payer owes once it answered a bill a person sent it. The first payer's $0 on a bill it put wholly on the
  patient is a known payment of $0, so the second payer owes its own allowed amount less the share it sets for the patient,
  never more than was billed to it. When it paid that, the item is done as Paid. When it paid nothing and put the share on
  the patient too (its own deductible, coinsurance or copay, on its remittance or by the reason EMA posted under its name),
  it owes nothing: the item says so, and its step is to move the amount to the patient in EMA and send one statement. A
  denial (any other reason) is worked as before, and the item no longer says the second payer "owes" what it denied.
- A second payer that answered the whole claim, with no service lines on its remittance (it did not find the member, the
  coverage ended, or it asks for the first payer's remittance). It answered every service of that bill on the days its
  answer covers, so nothing says "never billed". A refusal is one item, "Claim denied by the second payer, no service
  lines", worth what is left of the shares the first payer left, never $0.00; on a bill a person sent it, that person's
  own item says to work the answer instead. An answer that paid, or that put the bill on the patient too, ends the bill and
  is counted. A refusal given before the first payer answered, one the payer took back, and one from a plan that is not the
  second payer on file answer nothing: the bill to send stays the one item. The weekly check reads such an answer by a rule
  of its own (a second payer's denial, held by the item of that refusal).
- A second payer never billed, where the first payer's remittance is not on file (release 2). Some payers pay by a check
  no 835 carries, so EMA's postings are all there is. The item is made from EMA's own line: the first payer's payment is
  posted, a second payer is on file, nothing from it is posted, and more than $1 is open. It is worth EMA's balance, never
  more than what the first payer's allowed amount leaves where EMA has one. Where EMA holds no allowed amount and no
  write-down from the first payer, its balance is the most the share can be ($760.00 of a $1,000.00 charge paid $240.00):
  the item says so, and to check the EOB first. Nothing says whether the first payer sent the
  claim on, so the item is made 45 days after the payment was posted, and its step says to get the first payer's EOB
  first: check the share it left, and ask the second payer for its payment if the EOB says the claim was forwarded. What
  the rule above leaves out is left out here too, under the same counts. Where the check EMA posted is on a remittance on
  file that holds no line of the service, the share is counted (snb_check_on_835), not listed. A service whose
  remittance is on file under a bill the claim map cannot pair with EMA's claim is left to the rule above, so one share
  is never two items. When the first payer's 835 arrives later, the item on that remittance takes the old one over, with
  a person's status and notes. When the second payer answers on a remittance, the item leaves under that reason
  (snb_second_answered_835), and if that answer denies the share, the denial is listed in its place. An item a person
  billed stays, and works that answer. Where the claim files show that the claim did go to the second payer and it never
  answered, the claim nobody answered is the item to work, and this one waits under it: one share, counted once. When a
  person lets that claim go or marks it paid, that decision covers this one too. The bill a person already works keeps its
  place, and the claim waits under that one.
- The first payer's small refusal and the second payer's share are two sums (release 3). $2.00 refused beside a $60.00 share is
  a $2.00 denial for the first payer and a $60.00 bill for the second. The bill to the second payer never waits under the
  first payer's denial, and gives up only the dollars the denial really carries (a remainder that is itself what was refused).
- A second payer with nothing on file is not "never billed" before the practice's usual time to bill it has passed (Dec
  11, 2026). EMA sends the second claim when it posts the first payer's payment, most often within days. For 30 days after
  the first payer's payment the item waits. The wait counts from the first payer's first answer that left the share: a
  later reprocessing of the claim does not start it again. It ends two weeks before the second payer's filing limit at the
  latest, so a share left late in that window is on Work now at once, never held past it. Its step says to post that
  payment in EMA if it is not posted yet, and to check on the day the wait ends that the second payer was billed. After
  that day, with nothing on file, it is "bill the second payer" on Work now, as before. A claim the first payer sent on
  itself (a crossover) keeps its own wait of 45 days. Work on file, EMA's claim to the second payer and a person's decision
  come first. When EMA posted the payment and wrote the share off the same day, there is no wait: posting the payment
  closed the share instead of sending the second claim, so nothing will bill the second payer. The item is on Work now at
  once: reverse the write-off, then bill the second payer. There is no wait either when EMA shows the claim to the second
  payer rejected (Dec 24, 2026): it was billed, so the step is to fix it and send it again.
- A second payer that paid $0 on every earlier bill of the patient (Dec 11, 2026). Its answers can come under another
  payer's name: the bill's 837 to it as the second payer ties them to it. When at least three of the patient's earlier
  bills, the first and the last a year or more apart, were answered by it with $0 and the share put on the patient, the
  share is the patient's. A bill counts only where the first payer left the same kind of share as this visit's
  (coinsurance or copay, else the deductible): a Medigap plan pays $0 on a deductible and does pay coinsurance, and any
  second payer pays $0 where nothing was left. Its answer must put that whole share on the patient (to a dollar): a $0
  answer that wrote the share off as contractual (the patient may not be billed for it) or asked for the first payer's
  payment (the claim is to be sent again) keeps the follow-up with the payer, as before. Its last answer to each service
  of the bill is what counts: an answer it later reversed or answered again counts for nothing, a reversal with no answer
  after it leaves none, and a bill it answered in two claims counts both. While its claim for this visit waits, the step
  says to expect a $0 answer, and when it posts, or at the follow-up if nothing comes, to move the share to the patient
  and send one statement, never to call it. At the follow-up the item is a bill to the patient (EMA's
  reports are read first: a balance EMA already holds on the patient's account is done). Every list, count, row, export
  and Ask then call it a check first and say "Bill the patient", as its panel does, never "Bill the second payer". A payment on any bill it
  answered, fewer than three such bills, or less than a year between the first and the last (one deductible year's $0
  answers say nothing of the next) keep the follow-up with the payer, as before. So does a Medigap carrier, which pays the
  coinsurance Medicare leaves, and a payer group of many insurers (the Medigap carriers, the self-funded plans'
  administrators), whose answers on the earlier bills may be another insurer's.
- A whole-claim denial whose code the practice replaced on a corrected claim that the payer paid is done, recoded, when
  every unpaid service on it was replaced that way.
- An item back in Work now after its work is listed under the work due now, never under its first problem's kind (the
  owner, Dec 11, 2026: the practice manager kept meeting items already worked). A follow-up whose wait passed, a payer's
  answer to the work, or a payer that said it paid or forwarded the claim and sent nothing, is "Follow up with the payer";
  a billing note RemitWatch cannot read, EMA showing the line settled or the patient paying what the payer put on the
  practice is "Check first". So is an item the trace put back on Work now (something happened on its claim since it was
  listed, and its wait passed or a payer answered since). Its next step says what happened, never the appeal of its first
  denial: "Check it before working it" while no payer has answered since; once one has, "Worked since ...", the payer's
  new answer and what that answer asks for next. Its steps start with reading in EMA what was done on the claim. A
  person who finds nothing settled it presses Started, and the item's own step follows at once, before the next analysis,
  with its buttons: the appeal packet and Mark sent, or, for a second payer's bill, the bill and Mark billed (never an
  appeal of the first payer, which paid). Every
  list, count, Today's plan, the export and Ask use that kind. The export's "What to
  do" column and Ask give what happened and what is due now, in the state's own words, as the item's panel does, never
  the first step of its first problem ("Send the claim to the second payer" for one billed weeks ago). The item's row says
  "Follow up now" or "Check first" where its date goes, with what happened on hover and the day to file by beside it: the
  same day every other row and count goes by (the target date while it is open, then the payer's own limit).
  Neither says someone worked the item: under some of these rules nobody at the practice did anything (a payer forwarded
  the claim, EMA shows the line settled). None of these is ever appealed in bulk. "Chase the payer" stays every
  claim no payer ever answered, worked once or not: one sent again and still unanswered, or forwarded to a carrier that
  never paid, is counted in Today's "Chase claims the payer never answered", and its row says "Follow up now".
  The analysis gives an item that kind. Between two analyses, an item waiting on the payer whose follow-up day has come
  is on Work now's list, and its row says "Follow up" with that day, but it keeps its first problem's kind on the lists
  and counts until the next analysis moves it back to Work now. The same holds for a person's "Already worked, waiting
  on the payer" on its follow-up day. On the server the analysis runs when new files come in or a person changes an
  item; on the serverless site, when someone presses "Run the analysis now" (the Data tab).
- An item whose evidence says more than its problem's usual step (Dec 22, 2026). The Worklist export's "What to do"
  column, Ask and the item's "What to do" box say the next step the item's panel says. Before, they gave the usual step
  for the problem, which could be the wrong work: to send a whole claim again when the payer had already paid part of it.
  This holds for:
  - a claim the payer answered in part: ask for the line it left out, or read its answer first;
  - a claim EMA last called Rejected or not sent: check the payer's portal, then fix the claim and send it;
  - a claim sent under a payer ID that never answers: the ID to send it under;
  - a denial the payer has paid in part since, or may have paid on another claim: check that payment first, and ask only
    for the rest;
  - a second payer's share when the first payer's remittance is not on file: get that payer's EOB first;
  - a payment whose remittance carries no trace number: find the deposit by its date and amount.
  When a claim has to be sent again, the step gives the day it must reach the payer by. That day can come before the
  export's "File by". For a claim answered in part, and for one EMA last called Rejected or not sent, the export's "What
  happened" and Ask say so. They used to say "Sent, and the payer never answered".
- EMA often posts a remittance days or weeks after its 835. Work done in between (a claim sent again, a call, an appeal)
  is not answered by that posting: a check that matches a remittance of the bill dated on or before the work (by its
  number, exactly or loosely), and a reason EMA posted with it that day, are that earlier answer, posted late (the review
  of 11 Dec 2026: a claim sent again read "the payer answered: work its answer" on the day EMA posted the denial it
  followed). A claim sent again in the few days between a remittance's arrival and the payment date it carries followed
  that remittance too. The work waits for its own answer, then comes back as a follow-up. A check no remittance on file
  carries, and a remittance that answers the work, still answer it. This holds only for work with a day of its own (a
  claim file, the day the payer received a claim, a person's mark, a date the note states). A claim action, a follow-up
  date or a billing note with no date is dated by the EMA report that first showed it, and may be older than a remittance
  dated before that report, which may be the payer's answer to it: EMA's posting of that remittance after the report
  still answers such work (the review of 13 Dec 2026: a corrected claim the payer had denied waited, then read "no answer
  from the payer").
- A follow-up date set in EMA that has passed is a follow-up, except on a Medicare claim returned as unprocessable (MA130),
  which only a new claim through the clearinghouse fixes (the judge's reads of 11 Dec 2026). When the 837 files on file
  run from before Medicare's answer past the follow-up date, carry the claim Medicare answered, and show no claim of the
  bill sent after it, nothing is at the payer to follow up: the item stays "Fix and resubmit", and its step is the new
  claim with what the remark asks for (the referring provider's NPI, say), by Medicare's year from the service. Another
  payer's corrected claim can go through its portal, which leaves no 837, so its follow-up date stands. The serverless
  site's drawer shows the state the analysis stored: its copy keeps only the items' own bills of the 837s.
- A claim sent again after an authorization or referral denial, unanswered by its follow-up day, is no follow-up when the
  837s show it went as an original again with the same lines as the claim the payer answered and no authorization number
  (the judge's reads of 11 Dec 2026: a Medicaid plan's missing referral, the claim sent again unchanged, then a call due
  months on). A call cannot fix a referral the claim never carried. The item is the denial's own work: find the
  authorization or referral, or get one after the fact, then send a corrected claim with its number. Its step says not to
  call, and to check the payer's portal first for a referral put on file before the claim went again. A corrected claim, a
  changed line, or an authorization or referral number on the claim sent again keeps the follow-up. For a referral denial
  the claim sent again must have been read since the 837 reader keeps the referral number (REF*9F, its version 7): read
  before that, its referral number is not known until its file is read again, and the follow-up stands meanwhile (the
  review of 11 Dec 2026). The serverless site's drawer shows the state the analysis stored: its copy keeps neither number.
  An 837 line stored with units that are no number (a file read wrong) never stops the states: its units are compared
  as the text stored, so a claim whose lines differ that way is never read as sent again unchanged.
- A denial only EMA shows (no remittance on file) whose reason names a missing authorization or referral (197, 198, 15,
  39, 62, 243, 288) is worked by finding the authorization or referral, or getting one after the fact. Its step never
  starts with getting the EOB: EMA's posting already gives the reason, and an appeal of the record does not fix a missing
  referral (the judge's reads of 11 Dec 2026). It is listed as "Get the authorization", and no bulk appeal takes it. For
  VA community care the step names the VA's referral portal (HealthShare Referral Manager) and the VA medical center's
  community care office, lists every line the VA denied, and says not to bill the veteran. A denial only EMA shows for
  any other reason still starts with the payer's EOB.
- An EMA claim action that asks the payer to reprocess or adjust the claim ("Adjustment Request"), with no date of its
  own, is no follow-up once every window has closed when the payer's reprocessing is the item's own answer (its remittance
  says the payer received the claim again after an earlier answer of the service) and the action's own follow-up date in
  EMA passed while a window was still open, with nothing since (the judge's reads of 11 Dec 2026: a request answered by
  Medicare's reprocessing, followed up a year later). The request was answered and nothing was appealed in time: the item
  is lost to the deadline. Where another payer paid its share of the service as second payer and the first payer took its
  own payment back, the step says that payment may be owed back, for the owner's refund decision. A follow-up date after
  every window closed, an answer that was no reprocessing, an appeal, records or a corrected claim keep the follow-up.
- A denial whose own answer is the payer's answer to the practice's corrected claim (or the claim sent again), repeating
  its first denial with the same reason and paying nothing, is work done with the denial upheld (the judge's reads of 11
  Dec 2026: a visit with modifier 24 inside a procedure's global period, denied again after a corrected claim, read "nobody
  has worked it" and offered to fix and resubmit). It is a person's decision, "Check first": its step says not to send it
  again, and for a global-period reason to read the visit note, then dispute the denial where the visit treated a separate
  problem, or let it go. A new answer with another reason, no claim sent in between, and a claim sent after the answer
  keep their rules. The claim sent in between counts as the work only when it changed the item's own line (its code,
  modifiers or units) from the claim the payer first answered, or when it is a corrected claim (frequency 7) that changed
  no line the 837s show, so that its fix is in what they do not compare, such as the diagnoses. A corrected claim that
  changed only another line of the claim, a claim sent again unchanged, and a claim whose first send is not on file to
  compare leave the denial's own work due (the review of 11 Dec 2026).
- A visit denied as bundled that falls in the global period of the patient's procedure a payer paid (10 or 90 days, no
  procedure that day), whose claim the practice sent again with modifier 24 as its only change and the payer denied again
  the same way (its remittance, or EMA's posting of its answer), is post-op care, part of the surgery's payment: done,
  included in the global period, with the procedure, the claim sent again and the answer as its proof (the judge's reads
  of 11 Dec 2026: a visit eight days after a flap repair, listed as "work its answer"). Its step says nothing is owed: keep
  the write-off as contractual and do not bill the patient; if the visit note shows a problem unrelated to the surgery,
  dispute the denial with the note. Another change on the claim sent again, a procedure outside its global period, and a
  procedure the same day keep the answer to work. Only an answer to the claim sent again counts: a remittance of a claim
  the payer received on or after the day it went, or EMA's posting of a check no remittance on file carries. EMA's posting
  of the first denial, made after the claim went again, repeats that first remittance and answers nothing (the review of
  11 Dec 2026). That holds whatever number EMA keyed the check under. The check match pairs the remittance with a number
  keyed with dashes, in another case, with leading zeros, or as only the last 10 characters of a long trace, and a number
  a spreadsheet turned into scientific notation is most likely a remittance's too. The serverless site's drawer shows the
  state the analysis stored: its copy keeps no member id to find the patient's surgery.
- A visit refused as part of a surgery (the hand read of the billers' list, 24 Dec 2026) is read against the diagnoses billed
  on the visit and on the surgery: what EMA's weekly export holds, which reaches a few months back, else what the practice's
  own claim was sent with (its 837; read since 30 Dec 2026: 167 visits of the list had said that no diagnosis was on file, and
  every claim file carries them). One diagnosis of another problem keeps the visit in Work now at its price: the step names that
  diagnosis and the one modifier to add, 57 when the surgery was decided on at that visit, 25 for another problem on the day of
  a procedure, 24 inside an earlier surgery's period.
- Where the claim names only what the surgery treated, that alone closes nothing (30 Dec 2026). A visit and a procedure need no
  different diagnoses, and insurers later paid about four in ten of the visits refused this way since 2024. It stays in Work
  now at its price, and the step says what the claim names and what the note has to show: that the surgery was decided at this
  visit (57), a problem or spot it did not treat (24), or more than the decision to do the small procedure (25). It says when to
  let it go too. An earlier biopsy by the same clinician is named beside it: the note then has to show that the surgery was
  not already decided there.
- Only the claim's own words make such a visit the surgery's, with nothing owed: an aftercare code inside the surgery's
  follow-up period (or, under Medicare's rules, a complication of the surgery), 57 without 25 beside small procedures alone for the
  same problem (the decision to do one is in its payment), and a strapping put on the surgery's wound, unless the line names the
  other side of the body or another problem. Each closed item says how to put it back when the note shows a separate
  problem, and the weekly self-audit counts these apart.
- Aftercare says that a visit looked after a wound, not whose (Dec 31, 2026). Where another procedure of the last 30 days left a
  wound for another problem and no follow-up period covers it (a biopsy, or a repair whose ten days had ended), the visit stays in
  Work now, and its step names that wound as what the note may show. A biopsy of the very growth the surgery then removed, a frozen
  spot, an injection, a nail or a strap leaves no such wound.
- No page asks for a modifier the payer has already had. The visit is read with every modifier it went out with: on the refused
  answer, on any other answer to it, on a claim sent again since, and one the remittance left out. Where the one it needs was sent,
  the step disputes the refusal with the note and says that the visit already went out with it.
- Where the claim names several other problems, the step says "A, B or C" and asks for one of them, and the letter holds them in
  brackets: keep only what the note shows. The app never faxes a letter with a bracket left in it.
- Past the payer's last day to dispute, only a corrected claim is left, at a payer that takes one longer. It helps where it says
  something new: a modifier the visit lacks, or the diagnosis of a problem the note shows where the claim names only what the
  surgery treated. The step says which of the two. A claim that named another problem and lacked nothing has nothing to correct,
  so its last day is the dispute's, and past it the item is closed as expired.
- With no diagnosis on file the visit stays in Work now and its step says to read the note first.
- A refused procedure is counted at what the payer would pay for it in its place of that day: the first procedure at its full
  price, a later one at the payer's share for later procedures. The price is the payer's own of the service's year: its usual
  one, or a few payments (two or more) that agree. Only where that year shows none is it another year's price or Medicare's
  fee, taken at the share the claim's other lines were allowed, when at least two other codes show one steady share. The
  item's basis says which.
- EMA's posting of a payer's answer that is on file is that answer, never work on the item: the payment and, posted the
  same day, the answer's own contractual reduction and sequestration (CO-45, CO-253, the same amounts the 835 carries).
  EMA holds a code billed on two lines (two lesions) as one line of two units, so its posting of the paid lesion's
  remittance lands on the denied lesion's line too: the denied lesion stays on Work now, never held as worked or brought
  back as a follow-up. EMA keeps one total of each reason for a line, so when two answers each carried a CO-45 (the
  denial priced by the payer, and the paid lesion), EMA's CO-45 runs from the day it posted the first to the day it posted
  the second: that total is still the answers' own, and no work. A contractual adjustment on another day, or of more than
  the answers carry, is still work on file. A paper check EMA keyed under a number no remittance carries is that
  answer's posting too when the check match pairs it with the answer's remittance (release 2).

### Payments EMA posted short (the judge read of Dec 11, 2026)

A payment EMA posted short (its check holds less than the 835 paid) names the claims EMA lacks, largest first, each with
its own step, so nobody reconciles a whole check to find one claim. When the claims named come to more than the item,
the step says where EMA holds the rest: more than the 835 paid on another claim of the same check (move it to the claims
named), or under another check of the payer near this one. Only what is left is to post: each claim's own step then says
what it lacks, never to post all of it (a claim a person reversed too: its step points to the one that says what to move
and what is left). Where the payment carries the payer's bonus beside its claims, the item says what the 835 paid in all
and its two parts: the claims' money and the bonus, which EMA does not post to a claim. What is short is the claims'
money less what EMA holds, less what explains the rest, which the item says with its dollars so the figures add up to
the cent: what the claims explain (taken back by the payer since, posted under another number, paid twice, the payment's
own fee, and the like) and what EMA holds under another check of the payer. Two cases are a check first ("Check first"),
never "Post the payment":

- A person reversed it. EMA posted the payment in full under its own check, and a person later took part of it back under
  that same check, while no 835 of the payer took that money back and the claim is still open. It may have been a refund
  to the payer, or a mistake, and only EMA's history says which. The item names the claim, the day EMA posted it and the
  day it was reversed. If no refund went to the payer, post it again; if the payer was refunded, ask it to reprocess the
  claim (a second payer, with the first payer's newest answer). With nothing left open on the claim it is money paid too
  much instead, and it waits for the payer to take it back, as before.
- EMA voided the charge. The claim's id is in no EMA report, so no EMA claim is on file for it, and EMA's only charges for
  that patient's services of the day are voided: there is nothing in EMA to post to. Decide whether the service was the
  practice's to bill. If it was, reinstate the charge and post every payment of it (the item names what the other payers
  paid on the claim too); if it was not, refund them and ask the payer to void its claim. A charge still standing keeps
  it "Post the payment", naming the claim. The same holds for a payment EMA never posted at all: its drawer, its hint and
  its step all say to decide first, never to post it.

A person's Started on either check keeps the check, its words and its amount, with the Started named on top: the check
is under way, and its answer may be a refund instead of a posting. A person's Sent ends the check: a Started after it
works what the person sent. A Sent the person then set back to To do ends nothing: To do shows the check again, and a
Started after that keeps it. Only a Sent after the To do (or a fax sent through the app after it) ends the check again.

### Which payments the "Post the payment" check judges (Dec 17, 2026)

Detection judges an 835 payment for "Post the payment" only where EMA's Production report can show whether EMA posted it:

- Every payment inside the span Production covers. That is the last 365 days, or from Production's first posting when
  the report reaches back further, never before Jan 1, 2025 (the same population the weekly self-audit measures). A
  payment paid before Production's first posting is not judged: EMA may have posted it before the report starts.
- A check number carried by more than one payer's 835. Two payers can use the same paper number. EMA's check of a
  number counts only for the 835s of its own payer, so another payer's 835 under the same number is judged as its own
  payment ("not posted in EMA" when EMA holds nothing of that payer under it). A check EMA files under a payer name
  that no 835 of the number has (a plan's administrator EMA names by the plan, say) belongs to the one payer whose own
  check is missing there. EMA can also file a payer's money, all of it or one claim of it, under the name of the other
  payer of the number (the plan the administrator runs). So what EMA posted under the number on the claims only one
  payer's 835s paid counts as that payer's, whatever name it is under: up to what those 835s paid there, and never as
  the other payer's. A claim both payers' 835s paid keeps its postings with the payer whose check holds them.
  That name counts for those claims only. On the payer's other claims, a posting in the other payer's name is the
  other payer's own money, so a share EMA lacks there stays listed.
- One payer's check split over several remittances under one number. They are one check: each is judged by what EMA
  holds of its own claims under the number, and together they are never listed for more than the whole check lacks.
  What one remittance lacks beyond that sits on the check's other claims: its step says to move it, not post it again.
  What EMA's claims show missing is listed first. A claim with no EMA claim to read shows nothing, so it is listed only
  for what is then left. A remittance that moved no money never makes the others look short: it has its own item, to ask
  the payer for the payment.
  Two of them can pay one claim, each for lines of its own: EMA's postings of that claim are then read line by line.
  One of them can take money back. EMA's posting of that takeback counts for that remittance alone. So a takeback, posted
  or not, never hides a payment on the other remittance that EMA lacks. One can take a claim's older payment back while
  the other pays the claim again. When EMA has posted neither, only the difference is listed, and the step names the
  takeback to post with the payment. The check itself can pay a claim, take it back and pay it again. One posting in
  EMA then counts for one of the two payments only, the older one first.
  EMA can also hold more under the number than the whole check paid. The extra is read on the claims that hold it. It
  explains another payment EMA seems to lack only when it sits on that payment's claims or on its patient.
  The payer can also send one remittance twice under its own number: again a few days later, or with one claim added and
  another left out. A claim on both, dated within 7 days and paid the same (the same lines, each for the same amount), is
  one payment. It counts once, on the version with the most claims (then the most money, then the newest), and it is
  counted apart on the other (trace_copy_n, trace_copy_cents in meta ema:unposted). The other version is judged on its
  other claims, and its step names what it leaves out, so nothing is posted twice. With no other claim it is never
  judged, and an item already listed on it leaves: the kept version's item takes the person's Started and their note.
  Where EMA posted the claim once for each version, the second posting never covers another payment. A claim the payer
  took back or paid again on a third remittance in between is two payments, not one. So is a claim the payer answered
  under two claim numbers of its own.
  The item's title says "one of 2 remittances under this number", and its step says what the whole check paid and what
  EMA holds under it.
- A number a payer uses for separate payments, such as the placeholder 000000. When the first and the last remittance
  under it are more than 7 days apart, the title says "a number this payer used on 3 remittances" instead. The step
  gives their first and last dates, and says to find the deposit by its date and amount. The number may also have been
  used on an older remittance, one too old to be judged. What EMA posted under the number on that one's own claims is
  its own, so it never makes the newer payment read as posted. The step says that EMA holds that money for the older
  payment. On a claim both remittances paid, EMA's money counts for the newer one first.
- An 835 with no trace number, or with one made of punctuation alone. Such a file is malformed, but its money is real.
  No EMA check can be matched to it, so it is judged by its claims alone. It is listed only for what the claims EMA
  has a claim for lack. Its title says "no trace number", and its step says to find the deposit by its date and amount
  and post it under the deposit's own number. What it paid on claims with no EMA claim on file is never listed: the
  check's saved summary counts it with its dollars (no_trace_n, no_trace_cents in meta ema:unposted), and the step
  names it. One that moved no money is counted the same way, never listed as a payment that never arrived. The payer
  can send the same remittance again with no trace, on its date or a few days later, or send a version of it with a
  claim added. So a claim that another 835 of the payer, dated within 7 days, paid the same (the same lines, each for
  the same amount) is one payment, counted apart (no_trace_copy_n, no_trace_copy_cents). An 835 with no trace is
  judged on its other claims only, and its step names what was left out and the 835 that carries it, so nothing is
  posted twice. With no other claim it is a copy, and it is never judged. An item listed on a copy leaves once the
  other 835 arrives, even one a person is working: the other 835's item carries the money, and it takes the person's
  Started and their note. Two cases are not copies. A claim the payer took back in between was paid again. A claim
  paid another amount, or on other lines, stays on both 835s, because nothing shows which one the payer meant.
- A large check EMA posted short by a little. A difference of up to $1, or 0.5% of the check, is rounding. On a
  $10,000 check that is up to $50, which can be one claim EMA never posted. So a check short by more than $1 inside that
  margin is now read claim by claim. It is listed as posted short only when its claims lack more than $1, and never for
  more than the check lacks. A few cents short on many claims (none short by more than $1) stays rounding, and so does
  the payment vendor's fee. A check split over two remittances is read the same way: when EMA posted all of it but one
  small remittance of more than $1, that remittance stays listed. A claim the payer paid twice, with EMA holding the
  other payment, is an "Overpaid" item to wait on, as on any other check. What the payer has recouped of either of the two
  since is no longer owed: only the rest is listed, or nothing.
- A claim the payer paid, took back and paid again. A payer often corrects a claim this way, on one remittance: it
  takes back its first payment and pays the claim again, corrected. The lines it paid the same both times used to read
  as paid twice. So when EMA had not posted the correction, the money it added was an "Overpaid" item to wait on. That
  claim was never paid twice: what the correction left on it, and EMA lacks, is now listed to post. When the takeback
  came on a remittance of its own, what EMA still holds of the first payment counts for the new one. Only two payments
  that both stand are a claim paid twice. A takeback EMA has not posted explains money once. When its remittance also
  pays other claims EMA lacks, the takeback comes off those first, since one remittance is one deposit. The new payment
  is then listed for as much, and its step names the takeback to post with it. Together the items add up to what EMA
  lacks.
- A claim two payments paid, with one of them posted under a number no 835 carries (the deposit's own number, say).
  That posting used to count for both payments, so the one EMA never posted was on no list. What EMA posted on a line
  only one of the two paid is now that payment's, up to what it paid there. A line both paid cannot be told apart, so
  a posting on it still counts for both.
- A payment some of whose claims are for services before Production's service dates. The report cannot show EMA's
  postings of those claims, so the payment used to be skipped whole. It is now judged on the claims the report covers.
  It is listed only for what those claims lack, and it is never read as short because of the others. What the report
  does not show posted on the others is counted apart with its dollars (outside_box_n, outside_box_cents in meta
  ema:unposted), and the step names that money so the biller checks it while posting. A claim can have a service on each
  side of the report's first date. What EMA shows posted of it is not taken off a second time, so it never hides what
  another claim of the payment lacks. A payment whose every claim is before the report's dates is still not judged.
- A check posted short by a small amount. It is listed from $1.01, like a check EMA never posted (the owner's decision of
  22 Dec 2026: no small amount is left out). A check short by $1 or less is rounding. Until then a check short by less
  than $25 was counted on the Data tab and never listed.

Once listed, a payment's item leaves the list only for a reason the store shows. The self-check compares the item with
its own claims only, so an 835 about another claim never lets it go. An item a person is working (in progress or
appealed) leaves when nothing is left to post on its own claims: EMA posts the money (under the check, under a number
two remittances share, under whatever payer name EMA filed it, under the deposit's own number for an 835 with no trace,
or on the claims the item names), or its claims explain the rest (the payer took a claim back, say). A payer's bonus
beside the claims is not waited for, since EMA posts no bonus to a claim. It also leaves when its remittance is
replaced (for an 835 with no trace, when it turns out to be a copy of another, above), or when a person decides. While
money is still missing it stays on the list, even when that money is no longer listed: money read as posted under
another check of the payer, or an 835 with no trace whose claims RemitWatch no longer finds in EMA. Then the person
closes it.

While EMA's newest Production report is more than 14 days old, no payment is judged anew. The payments already listed stay,
each with the day of the report it was judged on, and the first step is to look in EMA whether it was posted since. Today's
rules still decide each of them on every run: a payment an insurer made twice moves to "Overpayments insurers have
to ask for" (below) even before the next report, and one whose remittance was replaced leaves.

### Money paid too much (Dec 24, 2026)

The billers' pages show money owed to the practice. What a payer or a patient paid beyond what was owed is not on Today, on
the Worklist or in any count of money to get. It is on the Data tab, in the panel "Money paid too much", in three lines. Each
line gives its number of items and its dollars, and opens to exactly those items. A line with nothing in it is not drawn.

- **Refunds to send back.** Money of Medicare, Medicaid, a Medicare Advantage plan, TRICARE, the VA or a federal employees'
  plan, and a patient's own money, for whoever handles refunds. The line says how many are past their day, when the next one
  is due and how many have no due date on file; the list starts with the earliest day. Medicare's and Medicaid's money is due
  back within 60 days of the day the overpayment was identified (42 U.S.C. 1320a-7k(d); for Medicare also 42 CFR 401.305).
  RemitWatch counts them from the first report that showed the overpayment, and a later report of the same overpayment does
  not move the day. Every other item says "no due date on file": RemitWatch holds no date for it. A payer whose remittances
  and name do not say which kind of plan paid is on this list too, with that question first.
- **Credits to fix in EMA.** EMA shows a credit only because of a posting: a takeback it never posted, or a payment or an
  adjustment posted wrong. Nobody is owed this money. Each item says what to post.
- **Overpayments insurers have to ask for.** One total of what commercial plans, Medicare supplements and other insurers paid
  too much. There is nothing to send: an insurer that wants its money back asks for it, or takes it out of a later payment.
  When one does, open the claim from this list and check that it takes the right amount, once. If a contract asks the
  practice to report an overpayment it knows of, follow the contract. The total opens to its claims, the largest first, each
  with the insurer and its part. These items are done (rule insurer_has_to_ask): they carry no day and no step.

**Whose money it is.** The payers' own remittances for the claim say who paid too much and by how much. The plan is read from
the payer's name, then from the filing indicator and the plan its remittances for the claim name. One credit can hold money
of several kinds, and then it is told apart: a takeback the payer made and EMA never posted comes off that payer's part
first; where Medicaid or TRICARE paid first beside an insurer that is no supplement, the program's money comes first, since
it pays after a member's other insurance. The item stays on the refunds list for the part that goes back, and names in one
sentence what an insurer paid beside it. That part is in the insurers' total, and no dollar is in it twice: a payment made
twice that the claim's credit also holds is counted once.

**Never more than was really paid too much (Dec 25, 2026).** EMA's credit can also hold what EMA itself posted wrong: a
write-off posted twice, a share written off that the patient owes, a payment posted twice, a payment of another claim. That
money came from nobody. So a refund asks for no more than what the insurers and the patient paid beyond what the claim was
owed, and the first payer's newest answer says what that was: what it pays, and the share it leaves. The item names the rest
of EMA's credit as EMA's own posting and says what to correct; a payment whose own remittance pays another claim is named
with its day and its check's last digits, to move there. Where nobody was paid too much, the item is a credit to fix in EMA,
not a refund. Where a payment's remittance is not on file, the payment EMA shows counts as received, so a doubt never makes a
refund smaller; and where one payment of the patient's may belong to several claims, a person checks it first.

**Whose money it is, when a second insurer paid too.** The second insurer's own answer says what it owed and what it left the
patient. Where that fits the share the first payer left, anything more it paid is its own, a payment it made twice for example:
it has to ask for it, and the patient is not paid back what they rightly paid. The credit is named after the payer whose
remittances show the money, never after the first payer because it holds more. Where the second insurer allows more than the
first, or pays as if it were first, the two answers disagree on what the patient owes. The first payer's price then decides,
the refund stays on the list for a person, and its first step is to ask the second insurer which is right.

**A patient's own money.** What the patient paid beyond their newest share, less what another insurer paid of that share,
is the patient's, and no payer is named for it. A share a payer took back when it answered the claim again no longer counts,
and neither does another insurer's payment that it took back, posted in EMA or not: that money paid nothing of the share.

**A patient who paid for a service the payer refused.** Where the payer's refusal puts the service on the practice (group CO)
and the patient paid for it, the item leaves the Worklist for the refunds list, at what the patient paid, with no due date
(rule patient_paid_co). Its step: look for the patient's signed agreement to pay for this service (an ABN for Medicare, a
waiver for another plan). If there is one, close the item; if not, the patient is owed this back. Two cases are no refund, and
RemitWatch closes them itself (done, rule moved_to_patient):

- The payment is this visit's own copay or deductible. The payer left that share to the patient on another line of the same
  answer, the patient paid no more than it, and the only lines refused have no price of their own: an add-on code refused as
  part of the visit (CO-97 on G2211, for example) or a tracking code billed at a cent (99024). What the patient paid beyond
  the share was for the refused line, and only that is on the list.
- The price was left to the patient. The payer answered again and put the service on them, or EMA's posting of the refusal wrote
  the line down by contract to exactly what they paid. EMA's posting alone does not settle a refusal for medical necessity (50),
  a missing authorization or referral, or late filing (29): the service stays the practice's, so the question stays.

A patient who paid only their share, beside a refused service nobody paid, leaves that refusal on the Worklist. So does a claim
refused whole whose visit is in credit: the credit item holds the visit's money, and the other services stay the payer's to pay.

**A person's status comes first.** A refund someone sent, closed or let go stays as they left it. An insurer's overpayment
someone started stays on the refunds list, in front of them, and says that there is nothing to send, until they set it back
to To do. A refund closed as paid adds nothing to the money recovered.

**The rest of the claim.** A denial or a short payment on a service that was paid too much is not money to get, so it leaves
the billers' lists with it. A service of the same claim that nobody paid stays on the Worklist, worth its own price. Results
never counts money paid too much as at risk, lost or recovered (an item closed for it reads "Paid too much (nothing left to
get back)"), the weekly summary's open work leaves it out, and the archive keeps the claim while the insurer may still ask.
Ask answers with the same three lines.

### Skin substitutes (the label, and the owner's policy)

Every item that involves a skin substitute carries a quiet "Skin substitute" label beside its code: first on the Work row's
second line (a phone card shows "Skin sub" beside the amount and keeps its two lines), in the item's panel, on the items Find
a claim lists, on Results' item lists, on the Write-off policy page's items, on the Data tab's lists, on an archived item,
and in the Work export (a "Skin substitute" column: product, application or blank). "Product" means the item's own code is a
skin substitute product (HCPCS Q4100 to Q4999 or A2000 to A2999; never Q40xx casting supplies or C9xxx codes).
"Application" means its own code is an application code (15271 to 15278, or a surgery center's C5271 to C5278), with or
without a product on the bill. An item with no line of its own (a whole-claim item, a routine-rate review, a repricing
request) carries it when any code it stands for is one. The label is only a label: a skin substitute item is ordinary work,
in Work now while inside its windows, counted and ranked like any other. Its words on hover (read aloud by a screen reader)
follow the work. A recovery item says it is a special case: check it before working it, and let it go (with a reason) if it
is not worth chasing; the biller chooses. A refund owed or a payment to post says to work it as usual: money the practice
owes back or must post is never let go. A whole-claim item or a repricing request that also stands for other services (a
visit beside the product) says those are still worth chasing, so check the skin substitute part before working it.

Since Nov 29, 2026 the owner's policy below is off unless the owner turns it on (the owner's decision: "Skin subs should be
able to be worked if they are within the claim window, but they should have a label attached"). Off, nothing is set aside:
no group on the Work page, no line on Today, no figure in Results or the weekly report. The Write-off policy page says it is
off and what turning it on does. Turned on, it works as below.

The owner's policy of Nov 28, 2026, when turned on: skin substitutes are not pursued ("We aren't going to get those back").
The rules apply it at every analysis. An item is set aside when its money is a skin substitute product's (HCPCS Q4100 to Q4999 or A2000 to A2999; never
Q40xx casting supplies or C9xxx codes), or an application code's (15271 to 15278) on a bill that carries a product on the
same day, and its work is getting money back: a denial, a short payment, a rate pattern on products only. These stay where
they are: a credit (a patient's credit on a claim no payer answered too: refund it or apply it), a refund, a takeback, a payment to post, a denial the patient already paid (the refunds
list), an item someone started, sent, let go or faxed, an item someone worked or decided in EMA (an appeal or a
corrected claim sent, a call, a billing note, a follow-up date, a decision not to appeal), and an item already done or
expired (one lost to its deadline before stays lost).

Set-aside items leave Work now and Today's plan. The Work page shows them as their own group, "Skin substitutes, not
pursued", with the count and dollars; a click lists them. Each item's panel says why and where the switch is, and Find a
claim and the item's own link still open it. Today shows the total in one line, and Results and the weekly email count it as
let go by the owner's policy, by payer and reason, with what is still inside a window, never as given up without a decision
or lost to deadlines. A skin substitute write-off EMA made on a day the policy was in force counts under the policy too, on
any item, and stays so if the policy is turned off later; one made before the owner turned it on, or while it was off, stays
in its week as given up, so past weeks never change. Every change an analysis makes to an item is in its "Why did this change?".

The switch is the owner's alone: on the Write-off policy page, "Turn it on" (later "Turn it off" or "Turn it on again") asks
for the owner's password (`REMITWATCH_OWNER_PASSWORD`; with none set, nobody can switch it and the page says so), and keeps who and when
with each change. The next analysis applies it (on Vercel, press "Run the analysis now" on the Data tab): turned off, the
items go back to their ordinary rules. An item whose last window closed while the policy held it stays let go by the
policy, even after it is turned off: the owner let it go, so it never counts as lost to a deadline. To work one item
anyway while the policy is on, press Started on it: a person's decision always wins, and Today's plan counts it at once,
as Work now does.

### Skin substitutes and radiation apart (the service split)

The owner counts skin substitutes and radiation as money that will not come back, for the owner's own analysis only (the
owner's goal of Dec 5, 2026). The lists keep showing and working them; the dashboard shows them as parts of their own:

- Today: under Work now, one line splits it by service, for example "Without skin substitutes and radiation $12,400
  (130) · Radiation $2,150 (21) · Skin substitutes $900 (2)" (invented figures). Each part is a link to its own list. The dollars are
  whole dollars that add up to the Work now figure shown; hover over a part for its exact cents. When one service is all
  of Work now, the line names it (Radiation, Skin substitutes or Not labeled yet), and it is not shown when Work now has
  no skin substitutes and no radiation at all. The owner's line ("Contract questions for the owner") shows its parts the
  same way.
- The Worklist: Filters has a Service select (any service, without skin substitutes and radiation, radiation, skin
  substitutes), with a chip that clears it. The list, its count line, the counts at the top, the export and Appeal
  everything appealable all follow it.
- Both exports have a Service column: Skin substitute, Radiation, Other, or Not labeled yet.

An item's service comes from its codes, by rules: skin substitutes exactly as the Skin substitute label decides them (the
two never disagree), radiation for a CPT code that starts with 77 or HCPCS G6001 to G6017, 0394T or 0395T (a modifier or
an HC: prefix does not change it), and everything else is without skin substitutes and radiation. A whole-claim item or a
rate pattern is radiation when any code it stands for is. The service is a label only: it changes no state, amount, order
or decision. An item saved before the label shows as "Not labeled yet", a part of its own, until the next analysis (on
Vercel, press "Run the analysis now" on the Data tab; a server analyses again at its next cycle, since the rules changed).

A row past its own deadline and the payer's own limit but still open under a later window (a Medicare reopening, a corrected
claim, a dispute) shows that window's last day in the Due column ("Reopen by Dec 18", marked late). Every count dates it by the last
day any of its windows stays open: "Closes in 7 days", "Due soonest", at risk in the next 14 days, and never among the
closed windows before that day passes. With two later windows, the row shows the last day the counts use and names the
nearer window beside it ("Act by Mar 20, late, in 60 days; correct by Dec 18 first"). A person's Started keeps those words;
a decision not to appeal that a person still has to confirm says "Decide by" that day. The item's panel and the Write-off
policy page name the same days as the row. The payer's limit they show is the last day of the item's own request (the
appeal, or the corrected claim), never another request's later limit; once that day has passed they show the later window
that is still open, and never say the filing window closed before the last one has. The line under "Why" and Ask's answer
say the same: which request can no longer go, what can still go and until when. That holds after a person pressed Started,
and where a billing note has to be read first.

Where the first step on an item's page has to be done before the row's own last day, the Due column says both: "Appeal by
Apr 4", and under it "first step by Jan 14" (a visit Medicare reopens until January, whose appeal stays open until April). The
row turns red a week before the first step's day. Lists and counts still go by the last day, when the money can no longer be
asked for.

The counts on the Write-off policy page go by the same days (Dec 22, 2026). "Still appealable" is what the item's own request
can still ask for. What only a later window still holds is counted beside it, "1 item ($88) past its own deadline, with a
later window still open", and in the question the page asks before a pattern is accepted, since that money can still be
recovered. The Data tab and Ask say it too. Before, an appeal whose window had closed was counted as still appealable until
the corrected-claim limit, and a Medicare reopening still open was in no count.

**Expired items a longer window may still cover.** Some payers have two windows, and the remittance does not say which one
applies. The rules go by the shorter one, so an item past it is filed as Expired. Where the payer's own rule names a longer
window that is still open, the item stays in Expired and says so, with the day: "Past the 180 days Aetna gives most plans.
If this plan is fully insured, Aetna gives 2 years: until Mar 3, 2027. Check the plan first." These are the rules:

- Aetna, commercial plans: 2 years from the remittance where the plan is fully insured (Kentucky's participating providers,
  and Indiana). The back of the member's card tells: a self-funded plan says it is administered by Aetna. For a payment
  Aetna took back, the 2 years run from the remittance that took it back.
- Humana Medicaid: 24 months for a dispute about the contracted rate, in the Kentucky plan. Not for a denial. The patient's
  address in EMA tells the plan, or the member's card.
- WellCare of Kentucky, Medicaid: 24 months for some reasons (late filing, bundling, an unlisted or a non-covered code),
  where RemitWatch has no reason for the denial. The portal tells, or a call.
- Anthem Medicaid, where the remittance names no state: the Kentucky plan's window, longer than Indiana's, to appeal and to
  send a claim the first time. The patient's address tells here too.
- Indiana Medicaid: 180 days from the service for a corrected claim, where the payer paid nothing on the claim.

To find them, open a list's "Expired": the line under the list says how many of the expired items these are and their
dollars, and a click there lists them. The filing date choice "Expired, a longer window may be open" lists the same items.
The exports have a column for it, "Longer window", and Ask counts and names them from the same reading. Check one item at
a time. If the longer window covers it, press Started: the item goes back to Work now, dated by that window. Or, where the
panel offers the letter (a denial to appeal, a short payment), fax it: the page asks once, and the letter says which window
it goes under. The others have no letter here: a question about a rate, a denial only EMA shows, another payer's claim, one
refused as late or as a duplicate, a missing authorization, a payment taken back. Work those as their own next step says,
and name the window in what you send. If it does not cover the item, let it go. A batch of faxes never takes these items. An
item somebody already worked, let go or closed is not marked, nor is a denial with no remittance date to count from. One
Started while its page said nothing of a longer window keeps its own days, and its fax asks about the plan first.

### The flags and the likeliest wins (the owner's orders of Dec 8, 2026)

A biller with ten minutes a day should spend them on the work most likely to be paid, and never open an item that will not
pay. Today and the Worklist therefore open on **Most likely to win**, and the items not worth opening first carry a red box
in words.

**The order.** Most likely to win ranks Work now in this order:
1. Money already received: a payment the payer sent that EMA has not posted, or a second payer that paid what a person
   billed it. The work left is a posting or a mark, so the win is certain ("Money received").
2. Every item with a recovery rate on record: the share of the dollars its payer later paid on the same kind of denial,
   weighed by how many past cases the rate rests on. The list ranks by the low end of the rate's likely range (the 90%
   Wilson interval), so 2 paid of 2 never outranks 95 of 100: a likely win is a high rate on many claims. The run stores
   the cases beside the rate (findings.recovery_n); an item saved before that ranks as if from 10 cases until the next
   analysis.
3. Every item with no rate on record (a short payment, a claim the payer never answered, a second payer never billed)
   ranks as an even chance on little evidence: the low end of the range for 5 paid of 10, about 27%. So it comes after
   work with a strong record and before work that is seldom paid: an item paid 0 times in 30 never ranks above one whose
   chance is not known. Items with nothing to win (money owed back, a posting) come last.

Equal chances go by dollars, then by the day the work must be done by. Flagged items come after every other item, in the
same order among themselves, and the owner's work after all of them. Each row says its chance in words a biller reads at a
glance ("Money received", "Nearly always paid", "Paid 9 times in 10", "Not paid so far", "Chance not known"), with its
basis on hover (the payer's count, the cases and the low end of the range).

This supersedes, for the default order only, the wording of the owner's rule 4 ("Work is ranked by money: dollars times
the payer's historical recovery rate for the pattern, with the basis shown, then the deadline"): the owner's order of Dec
8, 2026 ranks the default lists by the chance of a win. The rule 4 ranking stays in the Order menu as "Most likely money
first", with Biggest amount, Due soonest and the payer orders. Every count, total, tile, Results figure, the self-audit and
the weekly email are as before: the order moves rows, never money.

**Today.** The plan leads with the likeliest wins: the first 10 items of Work now in that order (5 on a phone), each with
its chance, what it is, the payer and the amount, and "Closes in N days" in red when its filing window closes within 7
days. Start opens them in the Worklist with the first item open (j and k walk the list). The flagged items follow under a
heading that says how many and how much, each kind a link to its own list. The plan's steps and the batches open their
lists with the flagged items after every other one, the list's own order otherwise unchanged (a chip says "Flagged items
last").

**The flags.** Each is a short label in capitals with one plain sentence, the same on every page, in Ask and in the export:
- SKIN SUB: a skin substitute (its service, as the Skin substitute label decides it). Payers often leave these unpaid and
  some of the practice's claims are under payer audit.
- 77600 RADIATION: radiation code 77600. On a UnitedHealthcare plan the sentence says UnitedHealthcare does not pay it.
- RADIATION: any other radiation item.
- BILL THE PATIENT: the run put the item in Work now to bill the patient (the bill-the-patient rules: a patient-group
  denial, a share the payer put on the patient, a patient balance EMA still holds on the insurance side). Never a Medicaid
  member's missing referral (the work there is with the plan), and only while the item is in Work now: once a person presses
  Billed the patient it waits on the patient's payment, unflagged.

Money the practice owes back or must post (a credit, a refund, a payment to post) is never flagged, whatever its codes. A
flag changes no state, amount, count or closure: a flagged item stays in Work now and in every figure ("It doesn't mean they
leave forever", the owner). An item saved before the flags shows them from its service and its rule until the next
analysis stores them (on Vercel, press "Run the analysis now"; a server analyses again at its next cycle, since the rules
changed).

**One press.** Every flagged row carries one button, beside its red box on Today, on the line under the row on the Worklist
and at the top of the item's panel: **Let go**, with the flag's reason as its note ("Not pursued: UHC does not pay 77600",
"Not pursued: skin substitute, often unpaid or under payer audit"), or **Billed the patient** (the item waits for the
patient's payment in EMA). It is a person's decision like any status set in the panel: it carries who pressed it and when,
shows in the item's history, is never overwritten by a run, and can be undone from the toast or put back from the panel's
status menu. Results counts a let go as let go by a person, never as given up without a decision. On Vercel it goes through
the journal of people's actions, as every status does. There is no bulk version.

**Hide flagged** (Today): one press takes the flagged items off Today and out of the lists the plan opens, and the button
says what it hides ("Hide flagged (8 items, $4,849)", then "Show flagged (8 items, $4,849 hidden)"; invented figures). The
browser keeps the choice, and so does the link: `?flagged=hide` hides them and `?flagged=show` shows them, whatever the
browser kept. The figures above the plan still count them.

**The Worklist's Flags filter** (beside Order; under Filters on a phone and beside the docked panel): Flags shown (the
default), Hide flagged, Only flagged, or one kind alone, each with its count and dollars under the list's other filters.
The list, its count line, the counts at the top, Select all and the bulk buttons, the export (which has a Flags column) and
Appeal everything appealable all follow it, and a chip says what it leaves out ("Flagged hidden: 8 items, $4,849") with a
cross that clears it. Ask takes the same filter and the same order, and says each item's flags and chance.

### What the A/R's billing notes say (the note reader)

EMA's A/R report carries each line's latest billing note, as staff typed it. The words RemitWatch looks for (a call, an
appeal, a resubmission, records sent, "allow 30 days") find something in only about one noted line in five, so a call or
an appeal written another way was missed and the item looked untouched. The owner's decision of Dec 2, 2026: a
lightweight AI (Claude Haiku) reads each note once. It returns fixed facts only: what was done (a call, an appeal,
records sent, a resubmission or corrected claim, a write-off, the patient billed, the payer says paid, denied or still
processing, waiting on the payer, nothing, or other), the date of the work if the note gives one, a wait the payer gave,
whether it says paid or denied again, and one plain sentence of what it says.

The rules still decide, as before: a note read as a call or an appeal holds its item like any work, until the payer
answers after that work or the wait runs out, and a new denial brings the item back at once. A note that says the payer
paid never closes an item: the item stays on Work now and its step says "A note says it was paid; EMA does not show the
payment yet: check EMA". A note read as a write-off is a person's decision to read, not a write-off: only a write-off EMA
posted is one. A note that records a person's choice not to appeal and nothing else ("decided not to appeal", "will not
appeal", "no appeal, adjust"), written from the payer's answer on, with nothing since, is that person's decision: the
item leaves Work now as accepted. The Write-off policy page counts it every week with the staff's decisions, by payer and
reason, with what is still inside a window; it is never also counted as given up without a decision, and the Results tab
closes it as a person's decision in EMA, not the owner's policy. The keywords decide this, never the AI. Words that only
state a fact about the payer ("no appeal rights", "not appealable"), work not done yet ("not yet appealed", "for now"), or
work written beside them ("no appeal rights, resubmit corrected claim") keep the item on Work now for a person to read;
its row then says "Decide by" its last day, never "Appeal by". Its What to do, in the item, the export and Ask alike, says
to confirm the decision and Let go with that reason, or else what can still go and by when: appeal by that day (or send
the corrected claim, where that is what fixes the denial). Once the payer's window to appeal has closed and only its
corrected-claim limit is open, it says to send a corrected claim by that limit and when the window to appeal closed, never
to appeal, and its kind of work is "Fix and resubmit"; the item then lists what the corrected claim changes. The other
way round, past a corrected-claim limit, it says to dispute the payer's answer by the end of that window.
Where the AI reads the notes, it can keep such a note on Work now (when it reads more in it), never take one off on its
own reading. A note read before Dec 3, 2026 is read by a person first, until the next A/R reads it again. Reopen in its
panel puts it back as To do; a payer's answer, a send of the claim or a newer note brings it back by itself. An item's
story, in its panel, says what the note was read as: "Note of Nov 10, 2026 read as: Called the payer; the appeal is
under review. (read by the AI)", or "(read by keywords only)".

A note that records only a resubmission and was already on the first A/R that showed it (its own date unknown) holds
nothing when the 837s show it is the claim the payer already answered: the 837s on file run from before the payer's
answer to that A/R, carry the claim the payer answered, and hold no claim of the bill sent after it (the judge's reads of
11 Dec 2026: such a note waited a month on a Medicaid plan's missing referral that nobody had fixed). The denial's own
work is then due, and its step first asks to check the claim's history in EMA: a claim sent through the payer's portal
after the answer leaves no 837. A claim the 837s show after the answer, a feed that ends before that A/R, and a note that
records a call or an appeal too keep holding the item as before. The serverless site's drawer asks the same first: each
analysis keeps how far the 837 feed runs (meta `states:span_837`), and the dashboard's copy, which holds only the items'
own bills of the 837s, reads it from there (the review of 11 Dec 2026).

Where and when: each site reads its own notes when it reads an A/R report, and only where `ANTHROPIC_API_KEY` is set (the
practice's business associate agreement with Anthropic covers it). The patient's name, record number and claim numbers,
anything shaped like an id and every date are taken out of the note before it is sent; the note's text is never kept,
only what it was read as. A note read once is never sent again. One run reads at most `REMITWATCH_AR_NOTES_PER_RUN` new
notes (400); the rest are read when the next A/R report brings them. `REMITWATCH_AR_NOTE_MODEL` names the model
(`claude-haiku-5-5`). The cost is small: about $0.07 for the 607 notes on file today, then a fraction of a cent a week for
the new ones.

The Data tab says how many of the newest A/R's notes the AI read and how many the keywords alone, and why: no key on that
site, the reading turned off there (`REMITWATCH_AR_NOTES_PER_RUN=0`), notes waiting for the next A/R report, or notes the AI could not read (each is sent again with the next A/R
report). The reading of one A/R report stops early, the rest left for the next report, when the API fails a whole round
of eight notes (it is down, or refuses the key) or when its time runs out (90 seconds on Vercel, 15 minutes on the
server; on Vercel also when the run's time for reading files is up, so that the run can still save what it read), so a slow or failing API never holds up a run. Each note is sent once and waits a minute at most; one the API does not answer is sent again with the next A/R report. People keep working in the app while the notes are read: the store is not held for the reading. Until a note is read by the AI, the keywords' reading stands for it, exactly as before.

### Ask: questions about the data

An Ask button sits at the bottom right of every screen, the Upload page too. Type a question in plain English ("How
much is in Work now for radiation?", "Which payers have the most denied dollars?", "What are the five largest items due
this week?", "Why is this item on my list, and how do I send it?", "What does Humana pay us for 99214?", "Did Aetna pay
what our contract says?", "Which plans cut their prices this year?", "Which clinicians may not be set up with a plan?", "How
are each clinician's collections this year?", "How much did we collect last month, patients included?", "What has RemitWatch
brought back this month, and who worked it?") and press Enter. The answer takes a few seconds and comes from the
dashboard's own figures, so its figures match the pages. Each page has its own lookups:

- Today and the Worklist: Work now, waiting, the plan, the batches and the red counts, and every state, filing date and
  EMA filter the Worklist offers (Done, Accepted, Expired, Window closed, To decide, Written off in EMA...).
- One item, as its panel shows it: what happened, the next step and who does it, its history, its faxes, how to send it
  to its payer, and what EMA's reports show. With a reason or remark code alone, what the code means.
- The Data tab and the banners: how old each feed is, what the site cannot check while one is behind, the last run, the
  self-checks, the weekly self-audit and the data checklist. The Alerts page: what changed in how payers pay.
- A payer's rules and the Faxes page: how a payer takes each kind of request, its confirmed fax numbers, why it does not
  pay a code, what the note reviews found missing, and the faxes sent and received.
- The Providers tab: each clinician's production and collections, the trend, the newest weeks and the denial rates.
- What payers pay: Average paid by payer and code, the Contracts table, and Bigger wins (rates below Medicare, fees below
  what a payer allows). The analysis pages' counts: Who & what, the Overview, Findings by payer and clinician, the trends
  and the denial causes.
- The Insurers page (on the server's site): what each insurer and plan pays, as a percent of Medicare's fee, code by code,
  who pays what for one code, which codes are paid worst, which plans changed their prices, what each clinician is paid for
  a code at each office, and the payments behind a price. What a better price would bring is told in its parts: the
  insurer's and the patients'. Ask gives these to everyone signed in, though the page keeps the owner's password. Each
  price comes with the number of payments it rests on, and Ask says so where they are few or do not agree. A price that moved
  inside the year says since which month it is the price, and what it was before. A plan goes by the name you gave it, and you
  can ask for it by either name. A name that is an insurer's own always means that insurer. "The Insurers tab" says how the
  prices are read.
- Your contracts, a page of Insurers: which are on file, which end soon and which plans have none; what a contract pays for a
  code; and how the payments compare with it, by plan and by code: how many were as agreed, how many were under it and how much
  they are short, of which days. Ask says on how many payments that rests, and that the fee is to be checked before you ask the
  insurer for the rest. Of a plan with no contract on file it says that nobody can tell whether it paid what it agreed to, and
  gives what the insurer allowed, which is its own payment and the patient's part together. It never calls such a plan
  underpaid. "Your contracts" says how to add one.
- Price changes, a page of Insurers: which plans moved a price in the last 12 months, in which month, from what to what, beside
  what Medicare's own fee did, and what that costs or brings you in a year; and which plans are new. Asked about one plan, Ask
  gives that plan's own dollars, and names the other plans on its price list whose price moved the same way. The remittances do
  not show why a price moved, so Ask does not say it either.
- Clinicians not set up, a page of Insurers: the clinicians a plan may not have set up, what the plan said, how much was
  refused for it, whether it still happens, and what to ask on the call. They are signs: only the plan can say who is on its list.
- Surgery center, a page of Insurers: how what each insurer allows the center compares with Medicare's fee for a surgery
  center, by insurer and by code, how much more or less the year's services would bring at that fee, and how much EMA shows open on the
  center's bills. The center's own remittances do not come to
  RemitWatch, so Ask cannot say why a bill is open.
- Fees & takebacks and the payments behind them, and the Write-off policy page with the money written off with no
  decision.
- The Results tab: what RemitWatch's work brought back, the lift, cost and return, hours saved, denials month by month
  and the scoreboard week by week, every item by its state right now, the spot checks' agreement rate, and its
  Collections panel (the practice's collections by the month EMA posted them, patients included, and the A/R by age).
- The pages no other lookup reads: the Progress tab; the Data tab's What is loaded, Analysis runs, EMA panels and the
  remittance weeks that look missing; the Faxes page's "Appeal everything appealable" batch; Listed by mistake and the
  team's week on the Results tab; the visit notes appeals wait for (a server's Upload page); and the Calculator (a
  clinician's or a role's schedule at each payer's rates, the ASC rule year, Medicare's ASC rates for any codes).

Each answer is the page's own: a routine-rate review under a date filter counts by its claims in range, an item's Due is
the Worklist's (a later window it is still open under, a waiting item's follow-up day), a short list says how many items
the whole list holds, a payer can be named in any case or by part of its name, and shares of Medicare are whole percents
as the pages draw them. With no months named, the Providers figures are the tab's own default: the last 12 complete
months. While a feed is behind, every Worklist and analysis figure comes with what the site cannot check, in dollars, as
every page's banner says it. Asked how much is left to work, Ask says beside it what has expired under the same filters:
nobody closed those items, and nothing of them can be recovered, except where a longer window of the payer's may still
cover one. Ask says how many those are and their dollars, as the Worklist does.

A clinician's collections are what insurers paid on their services, by month of service, from the remittances (patient
payments are not in them); the practice's collections on the Results tab include what patients paid. Ask answers
everything for everyone signed in, with no owner's password (the owner's decision of 7 Dec 2026: Ask is not locked to the
owner): the clinicians' figures, which clinicians' notes fell short, and the counts a page keeps for the owner where they
are one clinician's volume (the Contracts table's line counts, Who & what's lines billed by clinician). The Providers tab
and those pages still open them with the owner's password. Before the first analysis, Ask says nothing is analysed yet,
as the pages do. When the data cannot answer a question, Ask says
so and names the page to look on. It knows the screen you are on, so "this screen" and "this item" work with an item
open. Ask for a report, a summary or any other document ("Make a Word document of the ten largest items due this week",
"an Excel sheet of Work now by payer", "a report on what our commercial plans pay against Medicare", a CSV or a PDF) and
a download link appears under the answer. It is a Word document unless you name another format: what matters most first,
then the tables. Say how long it may be ("on one page") and Ask makes a PDF, whose pages it can count. The server itself
writes the tables of items, of insurers' prices and of queries, from the same
figures, the contracts, the price changes, the clinicians not set up and the surgery center among them, and the file is kept
nowhere. A table cut at its limit says so in the file. An Excel workbook keeps the words
around its tables on a last sheet, Notes; a CSV holds the tables alone. "Every price every plan pays, in Excel" is one table to
sort and filter, a row for each price, and under it the payments that tell no price, by plan and reason. "The meeting sheet for Aetna" makes
the paper to hand to that insurer, with the page's own rows: read it before you send it. A list of items is headed with
its name, what it was narrowed to and what it comes to; lists are never added up together, since an item can be in more than one. It gives each
item's day to act by, as the Worklist's export does, and its last day. Once our target has passed, both name the day
something can still go: the payer's own limit, then a later window (a corrected claim after the window to appeal closed).
The panel follows you from screen to screen: the conversation and whether the panel is
open last until the browser tab is closed ("New" starts over). It decides and changes nothing: it marks no item, sends
nothing and closes nothing.

Where no page has the figure, Ask writes its own read-only query over the store, as Claude does when it works on a copy
of the data (the owner's decision of 7 Dec 2026: "any data you have access to, Ask should have access to"): production
by clinician, office or code, collections over time, a payer's behaviour, what an insurer paid on any of its payments (the
insurer map's own tables are open to it, with your contracts and their fees), anything the data holds. It says such a figure
was worked out from the data, since only the page figures are tested. A query can only read: SQLite itself refuses
anything but a SELECT of the analysis tables (never the site's settings, file names, uploads or documents), stops it
after 20 seconds and returns at most 200 rows (a document's query writes up to 2,000 into the file). A query stops sooner
when the question has less time left, and one value it builds is held to 5 MB. A file holds at most 2,000 table rows in
all as a PDF, 5,000 as a Word document and 20,000 as a workbook or CSV.

What it reads is what the person asking may see on the pages: patients' names and ids only where the site shows names
(REMITWATCH_SHOW_PHI; elsewhere they cannot be read, a sent claim's authorization and referral numbers, its plan's group, the
notes people typed on an item (wherever the store keeps one again), the note beside a contract, and an item's evidence included, which can copy a Medicare
takeback's reference, and a typed name or id is masked before the model sees it:
a patient's name the store holds however it is typed (in any case, with or without its accents, with its own letters such as Đ, Ł or Ø, with a phone's apostrophe, part
of a double surname, a name made only of everyday words, held as its pairs of words, or a word of everyday English
beside a name the store holds, which goes with the name), anything shaped like a claim or member id (typed in groups
too), a long number (a comma beside it too), a birth date said any common way and any full date ten years old or more,
while codes, dollars, months, recent dates and the clinicians' and staff's names stay. A question longer than 2,000
characters is cut at a word's end, never inside a name); the clinicians' figures are open to everyone signed in. The
names are the whole store's, the bills the archive took included (it keeps their names). A server learns them from its
store, again whenever the store has changed, a write that reuses the store's log included; a Vercel site from a table
each run writes into the dashboard's copy, holding the whole store's names as keyed hashes (the copy holds only the
items' claims). When the names cannot be read, or a read fails while they are learned, and none were learned before,
the question is refused in words until the store answers, never sent unmasked. A Vercel site whose copy was made before
that table (the first days after this update) refuses questions until someone presses Run the analysis now on the Data
tab, which makes the copy again. So Ask never sees a patient's details the pages do not show the person asking. Some columns no page shows are
never read, whatever the site shows: a remittance's free-form references, a payment's bank accounts, the practice's tax
id (on a payment, in a provider-level adjustment's provider identifier, and for a rendering provider named by it) and
receiver numbers, and the names of the files read, a contract's file among them. The question and the answer are not logged anywhere: a question's
log lines keep only how many lookups it took, how long, its token counts (input, output, cached), which give the cost,
and what a lookup met (a page's refusal, a failure, by its kind). A server writes them to its event log beside the store
(events-YYYY-MM-DD.jsonl); on Vercel they go to the function log. The conversation lives in that browser tab only.

Where and how: each site answers from its own data, only where `ANTHROPIC_API_KEY` is set (the practice's business
associate agreement with Anthropic covers it), behind the site's sign-in. `REMITWATCH_CHAT=0` turns it off and hides the
button. `REMITWATCH_CHAT_MODEL` names the model (`claude-sonnet-5-5`, the owner's choice: about 1 to 5 cents a
question, 5 to 10 cents with a document) and `REMITWATCH_CHAT_EFFORT` how hard it thinks (`medium` by default; `low` is
quicker, `high` slower). `claude-sonnet-5-6` (the same price) and `claude-opus-5-6` (about twice the price, for the hardest
questions) can be named there too. Neither has been tried on a live site: name one, ask a few questions, and take it out
again if Ask says it could not answer. `claude-opus-5-6` works only for an Anthropic account that keeps requests for 30
days, so first check that the practice's agreement with Anthropic allows that. A question the model declines is answered
by Anthropic's fallback model in the same call. A question takes at most eleven calls to the model (ten that may look things up, then one that may not and answers with
what it has) and three files, inside its own time: 4 minutes on Vercel, whose function is stopped at 5, and 7 on a
server; ask a narrower one for the rest. An answer longer than one answer can be says it was cut off, and how to ask for a long file.
A lookup that fails, or an input it cannot take, is told to the model in words and never fails the whole question; an
input a tool does not take at all (a year or a month given to a count) is told the same way, never dropped, so the whole
list's figure is never given as the one asked for. While a feed is behind, every page tool's answer carries the blind
spot, as every page's banner does.

### No appeal on old data

When the remittances reach a day more than `REMITWATCH_STALE_APPEAL_DAYS` days ago (14), Appeal by fax holds every item: it may have been paid since. Get the remittances current (TriZetto direct, or the Dropbox upload) and send again; "Still unpaid in EMA: fax it anyway" in the item, or "Fax them anyway" after a batch, sends them when someone has checked in EMA that they are still unpaid. The follow-ups that say a claim is unpaid (second requests and payment requests) are not sent by the daily run until the remittances are current; the Faxes page lists them, and "Still unpaid in EMA: send it" sends one once someone has checked. Requests to the next level and records the payer asked for still go.

### The Results scoreboard (since Jan 1, 2026)

Results' "Week by week" shows every week from the week holding January 1, 2026 to this week, newest first, in a box that
scrolls. The first row is the week of Monday December 29, 2025 and counts only January 1 to 4. The weeks go on into 2027
and every later year with no reset and no week dropped (the owner's decision of November 29, 2026). Above the weeks, the
"Since Jan 1, 2026" line adds each column up. Every figure opens the items behind it, and the words on hover say what it
counts. The tiles at the top of Results (Lost to deadlines, Given up without a decision) are these same totals since
Jan 1, 2026, opening the same lists: one definition of each figure on every page, in the weekly email and in the weekly
report. What each column counts, and where it comes from:

- **Worked** (items). An item counts once in each week someone worked it or decided on it, however many times. The days
  come from: a status a person set in RemitWatch, a call or other work a person logged on the item, a fax that went out
  through RemitWatch, EMA's claim actions and statuses that show work (dated by the first Production report that showed
  them), the A/R report's billing notes (by the date the note states, else the first A/R that showed it), follow-up dates
  set in EMA (on the day an A/R first showed the date set or changed, never once for every pull that still shows the same
  date), decisions recorded in a note, and a bill sent again (the payer's received date on a later remittance, EMA's
  claim-status export, the 837 files). Each analysis keeps on the item the days it read, so a later A/R that holds only the
  newest note never erases an earlier day. Work already on the first EMA report has no date of its own and is not counted.
  It is an undercount: EMA's A/R keeps only the newest note of a line, so work done between two pulls can be missed. Read
  it as the least that was done, never more. A change a person undid is no work: the toast's Undo (for Mark billed, both
  of its lines) and "Put it back on the list" for a report leave neither the change nor the Undo counted. A put-back
  never takes away a day of real work: a day the item already had before the report (a biller's EMA note that day, for
  example) stays, and so does a day a note read after the report gives while the A/R still shows that note.
- **Money back** (dollars). Money paid on denied or short-paid lines: what came after RemitWatch flagged the item ("after
  flag" in each week and "of it after RemitWatch flagged it" on the Since
  line), and the payment that closed an item that the money after the flag does not hold: one paid before RemitWatch
  flagged the item, or paid before the flag and posted in EMA after it (the item's recovered amount and date). A payment
  the money after the flag counted within 45 days of the closure's date, on the same item or on another item of the same
  line, is that same payment (EMA's posting day and the 835's own date can fall on two sides of the flag): a payment
  counts in one week only, and never twice. A person's Paid dated after the flag is counted by the money after the flag's
  own rule. Money back is what came back, worked or not. **Recovered** (the tile at the top of Results and in Week by week,
  Today's Recovered, the return on cost and the weekly email) is only the part paid after someone worked the item in
  RemitWatch: a fax, an appeal or claim marked Sent, a call or portal check logged, a bill to the patient or a second
  payer, inside the payer's usual answer time. Marking a payment posted in EMA is bookkeeping, never such work. Money that
  came back after the flag with no work in RemitWatch inside the payer's answer time is never counted as RemitWatch's (the
  owner's decision of November 29, 2026: "RemitWatch hasn't saved us any money because nothing has been worked on the
  platform yet"). A reversal takes back the payment it names. When a payer takes money back and pays it again (a
  reprocessing), the new payment first pays back what was taken, counted in the weaker of the two payments' groups: money
  paid before anyone worked the item, or paid again after the payer's answer time, never becomes Recovered. Work done after
  RemitWatch read the payer's remittance (an 835 often arrives days before the payment date it carries) never counts for
  that payment. Recovered never counts money paid before RemitWatch flagged an item. Each analysis works the Results
  figures out on both hosts, before the weekly email reads them; a serverless run with no time left for them leaves them
  to the chain's last run, and its weekly email waits for that run. An email whose figures were worked out on an earlier
  day says that day.
- **Lost to deadlines** (dollars, items). Items whose last window to appeal or correct closed with money still owed and
  no person's decision made before it closed, in the week that last window closed (the latest of the item's own date,
  the payer's own limit and the last window it stays open under), each line once: denied and short-paid lines and
  refunds, the same kinds of item RemitWatch's record of losses keeps, less the owner's work (a payment vendor's fees and
  the contract questions are on the owner's line below). The first decision a person made counts: an item a person let
  go, sent or marked done before its window closed is never lost, and a decision made after the window closed (a let go,
  a hide rule, a Done, a late send) never takes the loss back out of its week. A Started is no decision.
  An item never counts for more than the most it was ever short: what EMA wrote off on it (on any day, before Jan 1 too)
  counts as given up and what came back on it counts as money back, never as lost as well, and a remainder left after a
  part payment is lost at what was left. An item an owner-approved policy accepts and the skin substitute policy's money
  are never lost.
  A loss gets its day once, from the run that first saw the item closed: its last window's day when that had passed,
  else the day of that run, or the day RemitWatch first flagged it if it was already closed then. The rules can close an
  item before its own last day: the claim was rebilled to another payer, which answered, and that payer's window to
  dispute the answer closed. That day never changes, and it is never in a week still to come. A frozen week never
  changes either. A loss its week did not count when it froze counts instead on the day of the run that first counted
  it after, and keeps that day: the item was paid then and the payer took the payment back later, it was sent in time
  and marked Started later, or a person let it go or marked it Lost after its window closed with no analysis in
  between. Today's "Window closed in the last 30 days" and the Work list's missed deadlines use the same day. An item
  that comes back to Work now (a later analysis found a window still open) is no longer lost: it counts at risk
  instead, never both. If a frozen week counted its loss, that week keeps it, and the item is left out of the losses
  until it closes again.
- **At risk** (dollars). Work now items a biller works whose last day falls in the next 14 days. It is a reading at a
  moment, so each past week shows what was at risk when it was measured, and a week nobody measured shows a dash.
- **Given up without a decision** (dollars, items). What EMA wrote off at posting in that week on items no person decided
  and no owner-approved policy covers (service from 2025 on). The self-check's own reading (every write-off standing now,
  whenever EMA made it) is shown beside the tiles as a cross-check, never as a second figure of the same name.

The owner's work (a contract question or a payment vendor's fees: `detect.OWNER_WORK_SIGNALS`, see "The owner's work"
below) is in none of these columns: no biller can appeal it claim by claim. One line under the tiles gives it once:
"Contract questions for the owner: N, $X", the owner's open questions now (Work now and Waiting), with what their
windows took since Jan 1, 2026; each figure opens its list. A week frozen before this rule kept the owner's losses in its
Lost: it says it was frozen under earlier rules, with today's reading beside it.

A week freezes two weeks after it ends: its figures and the items behind them never change again, so a trend never moves
after the fact. Where something dated in a frozen week came or changed later (a write-off EMA posted late, a billing note
a later A/R showed with an earlier date), the week shows today's reading beside the frozen figure, opening its own list.
A week that ended before RemitWatch's first run was never measured while it went: it says "worked out from the files" and
is worked out again each time it is read. Newer weeks say "still moving" until they freeze. Every week from the first run
on is frozen by the first analysis after it settles, a quiet week too; one that should have frozen while no analysis ran
(the serverless site runs only on a press) says "freezes at the next run". The Since line is today's reading of every
week, so a dollar is never counted twice in it. The Items worked list shows each item's dollars short beside it.

The weekly email and the weekly report give each total in one line ("Since Jan 1, 2026, items worked: ...", money back,
lost to deadlines, given up without a decision), and the owner's line once, in a section of its own ("For the owner").
Both hosts show the same figures from the same rules: the serverless site reads them from the dashboard's copy. The part
that came after RemitWatch flagged an item needs the Results figures an analysis works out; a copy without them counts
every closing payment as money back and says the part is worked out by the first run.

### Every dollar on your remittances

A check that runs by itself on the server after each analysis, and once a day without one. It does not start from any
list. It reads every remittance, every claim sent and every line of EMA's reports, and puts each cent in one named place.
Results' panel "Every dollar on your remittances" shows it, Today says it in one line, and an alert says when it grew.

- **Does every account close.** Four accounts have to come out to the cent: each check against its claims, every charge
  counted once, each service's charge against the places it went, and the payments. When one does not, the panel says so
  with the amount, and an alert is raised. That is a fault of the software or of a file, for the maintainer.
- **Who has the money that needs someone.** Money refused, cut, taken back, paid short, never answered, never posted, or
  left to a second insurer: on the worklist, decided or done, explained, too late, or cannot be checked. "Explained"
  means the rows on file prove why nobody has to work it (the panel's last list names each reason). Among them, since Jan 1,
  2027: a second share a Medicaid plan refuses because the clinician is not enrolled, a G2211 at a payer with too few
  answers that year to judge, a service under a dollar, one the payer answered on another claim or under another code, a later
  procedure of the day at half, and the federal employees' plan paying Medicare's fee for a retired member, as the law has it.
  An answer counts as due
  by the day the remittances on file reach: while no new files arrive, nobody can see whether it came, so it stays "not due
  yet" and this figure does not grow by itself.
- **Nobody is working it.** No item holds it, nothing on file explains it, and no known last day has passed. This is the
  list to read. Each row is one payer and one reason, and says what to do. Press "See the services" for the claims and the
  last day of each, or "Download the list for a biller" for all of them as a spreadsheet (the claims are named only where
  the site shows names). Work each one in EMA the usual way: it leaves the row by itself once EMA or a remittance shows it.
  RemitWatch cannot put a service on the worklist from here; if the same reason fills a row, tell the maintainer: a rule is
  missing.
- **Nothing judged it.** A row that says so holds claims no rule has looked at. There should be none. Work them, and tell
  the maintainer.
- **Paid already.** The part of it a payer paid and nobody posted in EMA is said apart. It needs no appeal, only posting.
- **What it is worth.** Each service counts at what its payer usually allows for the code. One with no usual price on file
  is said with its charge, never as $0.
- **The surgery center's own claims** are counted in a row of their own and not in the headline. Its remittances can come
  another way, so a missing answer there says less.
- **Week by week.** The last check of each week is kept for two years. A week counted by other rules than the week before
  says so: a release that counts more finds money that was there before.
- **How complete, how right.** The share of the money that needs someone which the lists or a decision hold, by kind, and
  the share of Work now with no sign of being settled, by the rules of the weekly self-audit. Neither is a person's check;
  Results' spot checks are.
- **When it does not finish.** The analysis is not touched. The panel keeps the last figures with their day and says that
  the last run did not finish. The next analysis or the next day tries again.

It differs from "Money on the table" below, which starts from the audit's own rules of what can be recovered. Where this
check finds money the audit does not, the audit leaves something out, and the other way around.

**Remittances that never came.** The same step looks for five signs. Three are in a payer's own record: a day of the week
it always paid on that brings nothing any more while its other days go on; a stretch of a week or more with nothing at all
from a payer that has a remittance on most business days; and a week of claims it left unanswered far above its usual
share. Two are in everyone's: a business day on which most of the payers that nearly always have a remittance on that day of
the week have none (that day's files never came, whoever pays), and Saturdays and Sundays that nearly always had one from
somebody and stopped for all payers at once (the files are most likely downloaded for Monday to Friday only: a download has
to cover the whole week; where most business days of that time have none either, no files were downloaded then at all, and
the check says so). The newest days are judged only by payers whose later remittances are in, and a payer that pays no more
is not missed. Each is said with its own dates in the Data tab's checks and as an alert, and the status line at
the top of every page says that some never came. A payer's gap is said with the claims behind it: how many EMA shows an
answer to, how many are on the worklist, and how many nothing shows an answer to. The dollars are those of the last group
alone: a refusal or a short payment there would not be seen. A payer that only moved its paying day, or paused and then
answered every claim, is not flagged, nor is a bank holiday. The alert ends once the files are in, or once a payer's gap is
over and every claim's answer is known.
To do: the check lists what to ask for, one line a payer, and "Copy the request" copies the whole list. Files that are new
in TriZetto are downloaded the usual way. Where TriZetto shows one as archived or already downloaded, nobody downloads it
again: that can send it to ModMed a second time, and its payments could be posted twice. Send TriZetto the copied request
instead: it asks for copies that do not go to ModMed (a payer's own site often has its files too). Put the files in the
Dropbox folder. The list asks for the days most payers have none on and the weekends nobody has first, then for each payer's own
dates, then for the weeks of claims none of them can explain. Weeks those files can explain are left out of it; "What shows
it" names them all. Once the files are in, the list is worked out again and names only what is still missing. Claims sent to
a payer that never sends remittances here are not on it: they are under Payments with no remittance.

**Claim files that never came.** The same step looks at the claim files (837s). An insurer's answer says the day it received
the claim. A day on which far more of the answered claims than usual are in no claim file on file is a day whose claim files
are missing, all of them or some. The Data tab's checks name those days of the last year with the claims that show it, and
"Copy the request" copies the days to ask for. Where the claims can have been sent on the business day before (they were
received on a weekend, or that day has no claim file at all), that day is asked for as well. It matters because a claim in a
missing file that no insurer ever answers can only be noticed in EMA's reports. To do: get the claim files of those days
from TriZetto, or ask it for copies where it shows none to download, and put them in the Dropbox folder. A few claims are always in no file (sent on paper, or entered on a
payer's site) and are not flagged, nor is a practice that puts in no claim files. Where, for three weeks or more, day after
day has such claims although its own files are here, the check says that once, from the first day on: one of each day's
files is not downloaded any more, or those claims are sent another way (on an insurer's own site), and then nothing is
missing. See whether TriZetto shows more files for those days than the Dropbox folder holds.

No setting. Rules only: no model reads anything here.

### Money on the table (the weekly self-audit, by kind)

Once a week the self-audit walks every line of a service from January 1, 2025 that its own rules (never the detection
code) find with money still to recover inside a window, and counts each as held by the lists (an item in Work now or
Waiting holds it), decided by a person (let go, accepted by the owner's policy, or marked paid by a person), with no
item (a gap), or not judged yet: nothing on file can show whether its answer came (a figure of its own, in no share). Results' panel "Money on the table" shows it by kind of money (`selfcheck.CATEGORY_ROWS`, one table the
two 95s share): denials (a denial in its window and EMA's automatic write-offs still appealable), short payments (under
the payer's own consistent rate), claims never answered, a second payer never billed, an open balance in EMA nobody
answered, payments EMA never posted (whole checks, and the part of a check EMA posted short), money EMA posted under
the right check to other lines (a posting to move, beside the figure), takebacks, credits to refund or fix, payment fees
withheld and the owner's line. A kind the rows do not name lands in Other, shown and never
dropped.

- **What the figure adds up.** Money on the table is the money to collect and the money to post (paid by the payer,
  never posted in EMA), each a part of its own: what the lists hold plus what no item works. What a person decided is
  shown beside it and never in the share. What cannot be judged until newer files come is shown beside it too ("Cannot
  check"), with its lines, and is neither on the lists nor missed. Credits (money owed back) and payment fees (money withheld) are named beside
  it and never added (the owner's default). The share on the lists is in
  dollars with the share of the lines beside it, rounded down (99.6% never shows as 100%). Dollars are whole on the page
  and in the email, the exact cents on hover.
- **One service, several kinds of money.** Every dollar is counted once and none is dropped. Two rules that find the same
  kind of one payer's money on one service find the same dollars: the service is one line, of the first rule in the
  audit's order. Money of the same kind from several checks is one line whose dollars are their sum: two checks EMA never
  posted, or a check never posted and one EMA posted short, with both reasons kept. Money of different kinds on one
  service is two lines, each in its own row: a check EMA posted short ($110 to post) and the payer's short payment
  against its own rate ($10 to collect). So is the money of two payers: a short payment (the first payer owes more) and
  the coinsurance or CO-209 money a second payer on file was never billed for, or that the second payer denied. A second
  payer's denial is a line of its own in the denials row ("a second payer's denial inside its window"), beside the first
  payer's short payment, takeback or write-off on the service, never in place of it. EMA's own write-off of that denial is
  the same money: it is that one line, in the second payer's turn, at the amount the write-off rule gives it, so one
  denial is never counted twice. A rule that reads what is owed from EMA's
  postings also reads the payments EMA never posted (or that are too recent to check), so those dollars are never said
  twice: EMA's automatic write-off of a service the payer then paid is no money to collect, never past its window and
  never lost to timely filing; with no usual payment on file it is counted apart once, as part paid. Each line is listed,
  decided or a gap by the items on its own service that are about its own money. A next payer's line (a second payer never
  billed, or its denial of the share, whether or not EMA wrote that denial off, and whether its remittance is on file or
  EMA alone shows it) is held only by an item that works that payer. The first payer's item on the service asks nobody for
  that share, so neither the item nor a person's decision on it holds the line. The other way round, an item that bills the
  second payer for its share, or a credit to give back, never holds what the first payer still owes on the service. A short
  payment is not held by another company's item either, such as the second payer's own denial: only the payer that paid
  short can pay the rest.
- **The dollars of a line** are the audit's own: a denial's, an automatic write-off's or a claim never answered's usual
  payment for the code less what came in (up to EMA's own amount, said beside it: the owner's choice 2, so these figures
  dropped when 3c shipped), a short payment below the payer's rate, a second payer's share as the first payer's 835 names
  it (the patient's share and the CO-209 money, never more than EMA's balance; EMA's balance where no 835 answered the
  service, never cut by a first payer's line EMA wrote off by its posting rule, which that balance never held), an open
  balance's, a payment EMA never posted, what a payer took back and never paid again. A line with no
  usual payment on file (fewer than three paid one-unit lines of the code from the payer group) is never sized by a guess:
  it is counted in the lines with its charge, never in the dollars ("U lines have no usual payment on file to size them
  ($C charged)"), and a denial of such a code that was part paid is counted apart, never judged.
- **Denials.** The payer's newest answer pays nothing with a denial reason, on the line or written at the claim's
  level for a line with none of its own (a claim denied as a whole, status 4, too). CO-42 (charges above the payer's
  fee schedule) and B6 (a cut for the type of clinician) cut a price beside what the payer allowed: paid, or put on
  the patient or a next payer. Alone on a first payer's line that paid nothing and put nothing on either, they refused
  the whole line, and it counts as a denial, as detection lists it. Each unit the answer denied counts at the usual
  payment (two lesions of one code on one date are two units), and money the same answer paid on another line of the
  code pays that line, never the denied one. A line denied as a copy (CO-18 or B13) counts the way detection's
  duplicate rule counts it: it is a unit of its own while the payer's answers allow (paid, or put on the patient's
  deductible, coinsurance or copay) fewer lines than the service had. The service had the copies and the lines of the
  code the same claim paid beside them (a second lesion on one claim), or what the claim file (837) billed, on two
  lines or more (a second lesion sent on a claim of its own; never a drug or a skin substitute). The payment of the
  lesion the payer paid pays that lesion, never the copy. So is a line refused for any reason on a claim of its own
  whose modifiers say it is another lesion, the other side or the other part (59, RT and LT, 26 and TC) than the one
  the payer allowed on another of its claims, unless EMA billed no more than that one: then it is one line, sent again
  under another modifier. An office visit, or any code the payer pays at most once a
  day, is never a second lesion: a second line of it is a charge posted twice, and its copy is no money. A procedure
  the payer had paid with the multiple-procedure cut (reason 59), before it took that payment back and denied it, is
  worth what it had paid, not what it pays for a first procedure. What came back and what a later answer
  put on the patient (a claim sent again and allowed: part paid, the rest on the deductible) settle it together at 80%
  of the usual amount; short of that, it is worth what both leave of the usual amount, as the patient's share is never
  the payer's money. A price the payer put on the patient on the denied line itself (priced without the clinician's
  contract, reason 147, the price on the deductible) comes off its worth the same way, when it is half of that worth or more
  (a copay beside a denial is no price); with no usual payment on file the
  line is counted apart, unless an item lists it. Where the denying payer paid part of it since, another payer's share of the patient's part (sent
  as secondary, or after the first payer's answer with reason 22 or 23, as a supplement sends it) counts toward
  settling it only when that share reaches half of the usual amount on its own, as the item reads it: otherwise the
  line is worth what the denying payer's payment and the patient's share leave. EMA's automatic write-off is read the
  same way: its reasons as a denial's (a line with only routine reasons is no denial, and CO-42 or B6 alone refused the whole line only where nothing was paid and nothing put
  on the patient or a next payer, by the 835s or by EMA's own postings), what the payer put on the patient's share (the
  835's, or what EMA's allowed amount leaves beyond the insurance money, as far as EMA left that money on the patient's
  side: paid by the patient, adjusted there or still owed) settles it with what came in, and a line whose charge EMA
  reversed (a claim voided) is no money. A visit the payer priced and denied (bundled into a procedure paid the same
  day, say) with nothing put on the patient left the patient nothing once EMA wrote it off: its allowed amount is the
  money denied, and the line counts, as detection lists it. A line whose charge EMA posted before its Production
  report begins has no charge row, so what the charge left on the patient's side cannot be read. There, EMA's allowed
  amount beyond the insurance money is the patient's only where EMA posted a patient's share (the deductible, say)
  under the payer that denied the line; otherwise none of it is. A share the first payer put on the patient never
  settles a second payer's denial of it. Detection's check of EMA's automatic write-offs (C5) leaves out such a line,
  as its charge reads $0, so with no 835 on file a denial the audit counts there is a gap with no item. An automatic
  write-off is dated and sized by the payer
  that denied it (the payer EMA posted the denial's reasons under on the day of the first denial; of two, the one
  whose reasons hold more money), never by EMA's primary payer when that is another payer group: its window, its usual
  payment and its own rules. Its window runs from the payer's 835 when the check EMA posted on the day of the first
  denial, under the payer that denied, is matched exactly to an 835 that answered the service (the newer of two), as
  detection dates its item; another payer's 835 posted that day never dates it, and EMA's posting dates the line
  otherwise. EMA files all of a company's plans under one name. So the length of the window is that of the plan the
  payer's own remittance names, when one is on file: a Medicare Advantage plan gives 120 days where the company's other
  plans give a year or more. When Medicaid, the
  claim's second payer on file, denied the share the first payer left, the line counts only up to Medicaid's own rate,
  since Medicaid owes nothing beyond it: at Medicaid's usual payment less what came in, and not at all when the first
  payer paid that much. That share is never read as the patient's there, since a Medicaid member is never billed for it.
  With no Medicaid rate on file for the code, what Medicaid owes is not known: the line is counted apart in the denials
  row with its charge, and the row says to check Medicaid's fee schedule. Detection's check of EMA's automatic
  write-offs (C5) leaves out every Medicaid second payer's denial, whatever Medicaid's rate, so a line the audit counts
  at Medicaid's rate is a gap with no item, a question for the owner: whether detection should list such lines. A
  write-off on a claim EMA shows voided while its charge stays on the line, with no item listing it, is counted apart in
  the denials row (its count, its usual payment, the charge of a line with none), with words to check the claim in EMA;
  it is never a gap and never dropped. When EMA's A/R names another claim id than the 835 whose check EMA posted on a
  written-off line, the items of the same service (same date, code and patient) under that 835's bill hold the line, as
  they hold the 835's own line; another patient's line on the same check never does. That 835's answer is then the day
  of the line's denial, which a person's decision on an item the rules no longer raise must reach. The write-off and
  that 835's own denial under its bill are one service's money, counted once. The two are read apart: the write-off
  with both bills' items and the denial EMA wrote off, the 835's line with its own bill's items and its newest denial.
  So the one line is a gap when either reading finds nothing that holds it, never held by one reading the other
  contradicts. Week to week it is the same line under either bill, never a new gap for changing bills. One case is a
  known fault of this version: when a person's decision holds EMA's write-off of a denial and the line's own bill was
  denied again later with nobody deciding it, the audit keeps the write-off on that service, so the newer denial is not
  counted as a gap. It is left for a later release. When EMA posted
  one 835 claim on two of its own lines, each of EMA's lines stays its own line, and so does the 835's. A second
  payer's denial of the share the first payer left it (CO-16, information missing, for one) is a denial too, worth
  that share less what any later payer paid, dated by the second payer's window. A payer is read as the second one
  when another company's answer had already allowed the service, whatever status its own answer gives: a supplement or
  a state plan can deny the whole claim, or answer as if it were first. A company's own Medicaid plan is another payer
  in that turn, and the payer EMA names first on the claim is never the second. A first payer that put the whole
  service on the deductible leaves all of it. The share is read line by line, so two lesions leave two shares, and a
  line the second payer answered covers its own. A share the second payer answered on another claim of its own (paid,
  put on the patient, or nothing owed past the first payment) is counted apart. So is the share of a plan that says it
  did not cover the patient that day, when no other plan answered and EMA names no other second payer to ask (it may
  spell the same company another way): that one is the patient's (never for Medicaid, whose members are never billed).
  When the first payer answers its claim again, the second payer's earlier answer still covers as much of the share as
  there was that day: only what the new answer added is to collect. A plan that says the bill is another plan's
  (reasons 24, 109, B11), or that it does not know the patient (31: the member number is often wrong), leaves a bill
  to send: its share still counts. What a Medicare Advantage plan left is the patient's when Original Medicare refuses
  it, whatever its reason, because the plan stands in Medicare's place. A share refused as filed late counts only when
  a timely send to that payer is on file, as a first payer's denial does. Nothing is left to collect on a service EMA
  shows paid past its charge. Two next payers that each denied one share make one line, by the denial an item in Work
  now or Waiting works, else the newest that can still be appealed. It is past its window only once every payer's
  window has closed. Detection's whole-claim denial item (no code on it) holds only the services its evidence lists
  (the whole bill only when it lists none), and a takeback only when its denial came on or after the day of the
  payment the takeback took back; a code the owner never pursues that such an item left out is held by the owner's
  decision, never counted on the item's list. A next payer's whole-claim denial is worth the share the first payer
  left on the services it paid, which the item names, so it holds that share too. A
  person's decision on an item the rules no longer raise holds only lines of the work it was about
  (a denial, a takeback, the payer's rate, a claim's chase, the next payer, a payment to post), never beside a current
  item of that work: a denial, or EMA's write-off of one, only when that denial came on or before the decision (or, with
  no day of the decision on file, on or before the answer its item was raised on), and a takeback only when the decision
  came on or after it; a denial marked Paid never holds the takeback of that payment unless the denial came after the
  payment. A post-op visit (99024) has no
  fee, and a G2211 is never paid beside a visit the payer answered billed with modifier 25 that day (MLN Matters
  MM13473): neither is counted, as a denial or as EMA's automatic write-off. A G2211 its payer denies under its G2211
  policy, or EMA wrote off, is held by the owner's G2211 question for that payer and year, on the owner's line while
  it is open. In a group of many payers (the self-funded plans' administrators, the Medicare supplement carriers) each
  payer has its own question, named as its 835s name it, so a G2211 EMA wrote off is held by the question of the payer
  the service's newest 835 of that group names (EMA's payer list can spell an administrator another way). With no 835
  of the service on file, EMA's name is all there is, and a name no question carries never holds the line. A G2211
  denial is money on the table only where detection lists it as a claim to correct: denied for missing or wrong
  information, at a payer that paid G2211 on more than half of at least 10 answers that year, beside an office visit
  the payer answered for the patient that day, with no modifier 25 on that visit. On a claim the payer denied as a
  whole, the reason the claim gives counts when the G2211 line has none of its own, as detection's item for the claim
  reads it. So is a G2211 whose whole charge the payer wrote off as CO-45 with no reason, at a payer that paid it that
  often, beside a visit with no modifier 25 (Jan 1, 2027). Any other G2211 denial, or EMA's write-off of one (detection
  never lists a G2211 only EMA shows), is the payer's G2211 policy. When no question,
  item or decision holds it, it is counted apart in the denials row with its usual payment (its charge when none
  sizes it), never a gap.
- **A denied service settled elsewhere, dated or withdrawn.** The audit reads what became of a denied service the way
  detection and the item's own dates read it, so it never counts money that is followed somewhere else.
  - Paid on another bill of the same patient. The claim was made again under a new bill, or sent to the right payer, and
    a payer paid the service there after the denial: that money counts as what came in. For a copy's denial (CO-18 or
    B13), a payment made there before the denial counts too: it is one visit billed twice. This is read only for a code
    paid once per patient and date: at least 20 such days paid on file, and at most 1.5% of them on two lines or more. A
    token payment there leaves the rest of the usual amount counted.
  - Billed again on the same bill after the denial. A first payer paid another code of the same kind on the same date (an
    office visit's level, a lesion's size or method), or answered the same code on another date, paid or not. The money
    is the new line's: its payment, or its own denial. Nothing is left on the denied line. The denied line stays counted
    when the claim billed both codes that day, when it had the code on two dates, or when a payer answered the denied
    service again since.
  - Put on the patient. A reason a payer wrote on the whole claim never denies a line the same answer put on the
    patient's deductible, coinsurance or copay: the payer allowed that line, and the patient owes it.
  - Paid by the patient. What the patient paid of a denied service, by EMA's postings, counts the way a share a later
    answer put on them does, and pays that share: the larger of the two, never both. It is never read for a Medicaid
    member, nor for a reason that forbids billing the patient. With no usual payment on file, a denial the patient paid
    part of is counted apart as part paid.
  - Several units on one line. A denied line of three units is worth the usual payment for each of the three, up to its
    charge.
  - Answered on another claim of the payer. The payer allowed the service on one of its claims (paid it, or put it on the
    patient) and denied it on another, on that day or later; its own claim numbers tell the two apart. While the first
    answer stands, the denial is of a copy, whatever reason it gives. It is counted apart in the denials row, unless an
    item lists it. Only a line of the same part, site and side is a copy, and only for as many units as the payer
    allowed. Lines the claim file billed beyond those (a second lesion) still count, and so does a line the payer had
    denied beside the one it allowed, when it was sent again. A denial under the same claim number, or one changed only
    in its last characters, is that claim processed again: it is the payer's word, and it counts, whatever the payer said
    of a copy since.
  - Billed in parts. A denied reading or technical part of a service (modifier 26 or TC) is counted apart the same way
    when the whole service was answered on another bill of the patient, for at least as many units. So is a denied whole
    service when both its parts were answered on other bills. The surgery center's own bill is the technical part. A
    reading marked as another specimen's (modifier 59) is answered only by a line marked so too. Each denied bill is read
    on its own: a slide paid whole, then billed again as its two parts on two bills, answers both.
  - Another payer's claim. The payer said the claim was not its to pay (passed to the right payer, not its member, not
    covered that day), and another payer has allowed the service since. That payer's price is the price, so the first
    one owes nothing. Counted apart the same way.
  - Taken back. A denial its payer reversed is no denial while another answer of that payer stands for the same line. When
    none stands, the service is unpaid and the denial counts: where the payer took back a claim of two lesions and
    answered it again with only the one it had paid, the other is still denied. But when the payer had paid nothing and
    put all of the service on the patient before it took every answer back, that share is the patient's, counted apart
    (never for Medicaid). An answer sent again with its amounts below zero is taken back, whatever status it carries.
  - Paid since at a cut price. Money the payer paid since settles the denial at half of the usual payment, and Medicare's
    2% sequestration counts as paid there. A payment cut as a later procedure of the day (reason 59) is the payer's price
    now: what it leaves under the usual payment is counted apart. Whether the cut was right is a short payment's question.
  - The payer's own note. A line that says the payer processed the practice's request to correct a claim (reason 129 with
    remark N770) is no answer of its own while another answer of that payer stands: that answer is read instead.
  - Billed at a dollar or less. A denied or written off line whose charge is a token is nothing to recover, and a denied
    one is no unit of a real service of its code that day. A claim never answered owes nothing on a line under a dollar.
  - Worth less than a dollar. A line to collect that no item holds and that is worth less than $1 is rounding, which no list
    shows. It is counted apart in its row with its cents, never a gap.
  - Withdrawn by the practice. The practice voided the claim (a claim file with frequency 8, and nothing sent since), or
    EMA voided the charge or moved it to another claim: there is nothing to recover on it. It is counted apart in its row
    while its window is open, with its usual payment (its charge when none sizes it), never a gap. A charge a person
    removed in EMA is held by that person's decision. A takeback of a voided claim's payment is counted apart the same
    way. Each takeback is read against its own payer's payment: the one under the takeback's own claim id, else that
    payer's newest one on or before it.
  - Its window. A payer that counts from its original or first decision (UnitedHealthcare, Aetna, Humana, Cigna) opens
    no new window when it denies a claim sent again for the same reason, or answers the same claim again. The line is
    dated from the first of those answers, as its item is (section 8). After the payer's own reversal, only its answers
    from that day on count. Any other payer's window runs from its newest answer.
  - One denial, one reading. A denial closed by money on another bill, by a service billed again or by a withdrawal, or
    counted apart, is closed for every rule that reads the same money: EMA's own write-off of it, and the takeback it
    answered, make no line and are not counted apart a second time. Another payer's denial of the service is never closed
    with it.
- **Claims never answered.** A line on a claim EMA billed to insurance, with a balance open and no answer in EMA or in
  the 835s, is worth the payer's usual payment less what came in, up to EMA's own amount. Whatever EMA's status says,
  only a voided claim is left out: a claim EMA calls Resolved/Paid or Resolved/Other, with no answer on file and its
  balance open, is money never answered all the same, as detection lists it. Where EMA voided a claim and entered it
  again under the same bill, the claim that stands is counted: its payer, its amounts and its first charge are read,
  never the voided claim's. The audit dates a line never answered, and waits for its answer, the way detection does
  ("Claims the payer never answered", above):
  - Its last day. Medicare's year runs from the date of service and is firm. A claim first sent after the payer's
    first-filing limit ends with that limit; with no send on file, the first charge EMA posted decides. A claim that
    never reached the payer ends with the limit too. Any other claim runs the payer's appeal window past the limit, and one
    with a send on file runs at least a year from the visit and then that window, 180 days at most, as its item does. The
    plan's limit is read as well as the payer's. A line past that day is counted past its window, unless an open item that lists it
    can still be worked another way until a later day (a reopening at Medicare, a corrected claim).
  - Whether it reached the payer. It did, unless every one of its EMA claims was rejected before the payer or never sent,
    by each claim's newest status (the A/R's, Production's or the weekly exports'). A status no newer than the bill's
    newest send is about the send before it: the claim went out again since.
  - The day its answer is due. A claim that went out is due 30 days after its newest send, or by the payer's own usual
    time to answer when that is later. A claim only EMA knows waits the same way from its first charge. Where the payer
    answered some lines of the claim and left this one out, the rest may still come: the line waits until 60 days after
    that answer, as its item does. That wait never moves its last day. Until it is due, a line no item lists is counted
    apart as not yet due, with its dollars. A claim rejected before the payer awaits no answer, so it never waits.
  - Whether the files on file reach that day. The payer is the one the claim was sent to, as the claim file names it; EMA's
    own name for it counts where no send is on file. A payer that pays by paper check, with no remittance, gets the time its
    checks take to be posted. When the line is due but neither its payer's own remittances nor EMA's report reach the due
    day, nothing can show whether the answer came: the line is no gap, and is counted apart, with its dollars, as one that
    cannot be judged until newer files come. So is a line whose own item says it can't be checked. Detection waits by the
    same clock, so the check and the lists never give two answers.
  - A copy. The same service of the same patient, at the same charge, can sit on another of EMA's claims that its own
    payer paid, that EMA shows settled or that an 835 answered. The open line is then a balance to take off in EMA,
    counted apart and never a gap. Each answered line takes one copy, so a second service that day stays a gap. A claim
    the practice withdrew is no answered service: the claim sent in its place is still money never answered.
  - A G2211 beside a visit its payer answered billed with modifier 25 that day is no money, as in the denials.
  - An item for a claim no payer answered, one rejected before the payer or one never sent holds the lines it lists, on
    the EMA claim it names as well as on its own bill. An item that lists no line holds its whole claim. A line of the
    same claim that the item does not list is a line no item holds: one that no file can tell about, say, or a code the
    payer never pays that waits for the owner. A decision to let the item go is no decision on that line. Once the owner
    accepts that the payer does not pay the code, that decision holds a line of it the payer left out of its answer.
- **A remittance line with no date of its own.** It is read on the one day its service period names, else on its claim's
  one-day statement, as detection reads it. So its answer answers EMA's line of that day, its denial is a denial of that
  day, and its payment is money to post on that day. A period of several days names no one day: such a line keeps no
  date.
- **Short payments.** A paid one-unit line of 2025 or later, with no modifier, below the payer's own consistent rate
  for the code that year (one amount on at least 60% of at least 8 lines) by $1 and 3% or more, at an amount the
  payer does not pay regularly (a tenth of its lines: another schedule) and that is not a known cut (a PA or NP's 85%,
  a multiple-procedure 50%, 75% or 25% of a procedure first on its claim, whose day's larger procedure can be on another
  claim). A rate shows a line is short only where at least 20 of the payer's clean first procedures for that code, year
  and setting back it, and 60% of them are at that rate. Lines with no modifier count, and so do lines with a modifier
  that does not price the service apart (25 beside a procedure, 59, XS or RT). This is detection's evidence rule. A line
  short of any other rate goes in the row's note, never on the table. A claim's second and later procedures are held to
  the share of their rate that the payer pays such procedures, as detection learns it from the payer's own remittances
  for that year (else the payer's other years, else half): one paid within seven points of that share is the payer's
  cut, and one short of it is counted at what it is short of the share, never at the full rate. Short payments read each
  line in its setting, as detection does: the place of service its remittance names, else the one its latest 837 names,
  else its EMA location's, where that location's claims show one setting. A facility line is held to the payer's
  facility rate for its year. Where that year has fewer than five facility lines, it is held to the payer's facility
  rate for the year before, and never to a later year's. With neither rate, it goes in the row's note with what it falls
  below the office rate, never as a gap. A line nothing places (no place of service on its remittance, its 837 or its
  EMA location) was priced at the facility, and is held to that amount, when the payer allowed it its own facility
  amount. That amount is the one five or more of the payer's facility lines show, whatever their share, with a tie going
  to the higher amount. It is taken from the line's year, else the year before, else the year after. The amount allowed
  is read as detection reads it: where the remittance's
  allowed amount only repeats the payment beside a patient share, it is the charge less the payer's own adjustments
  (CO, OA, PI), for the payer's rate and for the line. The rate is capped at the line's charge (a payer allows the
  lesser of the two). Each line is read in its own plan, as detection reads it: in the payer's base for the line of
  business its contract class names (a Medicare Advantage plan filed as commercial is held to the payer's Medicare
  Advantage rate), and against its own plan's rate where the plan pays one: its employer group, its product type or
  its named product, else the product in its office's state (the state its 837 names), the first with three lines or
  more of the code that year, two in three of them at one amount. A line is held to the lower of that rate and its
  payer's: a plan that pays less is the owner's contract question, never a short line, and a plan that pays more never
  makes one. A service the payer split into pieces that share its line control number on one remittance (MA15) is
  judged by its pieces together. A shortfall the same payer made up since (paid again, a supplemental payment, or a
  later answer that allowed 99% of the rate) is no money, nor is one EMA shows paid in full by insurance and the
  patient with no balance. Where others paid a part of it, only what is still missing is money: the claim's lines of the
  code are counted together, with every payer's payments and what the last of them left to the patient. A service its payer answered more than once with no reversal is judged once, by all those
  answers together, on the day of the newest: $74 allowed and then $10 more is $84. A line that only adds to an earlier
  payment is never held to the usual rate on its own. A payment 3 to 5 percent, or $1 to $2, short is money only where the
  usual rate is certain to be its price. Where its own plan shows another price (half or more of the plan's other lines of
  the code are not at that rate, or its other codes run a few percent from theirs), or the payer paid the rate only before
  the visit's day or only after it, it goes in the row's note, never on the table. A line of Medicare, or of a plan that
  follows its fee schedule, allowed the published Medicare fee of its own year and state is paid right. A payment the payer reversed since (claim status 22) is never judged short: its new answer
  is, as detection reads it. Reprocessed onto the patient's deductible, nothing is short; paid again below the rate,
  the new payment's shortfall is counted. A payment with a part cut as bundled with another service (reasons 97, B10, 234
  and 236) is judged by what the payer itself allowed before the cut, whatever its modifiers and units, never by more than
  its usual amount nor its share of a later procedure, and that share is taken once. A price before the cut that is itself
  short of the usual amount is on the same line, with the cut. What the payer allows the code most of the time, its cut
  payments counted, is its price and no cut. All of them are counted in the row's note, with what was cut and how much of
  it left the payment below the usual amount; the ones whose payer shows no price for the code are counted apart there. A routine-rate review, a clinician's rate gap and a repricing request stand for many claims
  and name none on their own row: each holds the short payment of every line its evidence lists (by the line, or by
  the claim row beside it when a remittance delivered again gave the line a new key), on the owner's line while it is
  open. It never holds a takeback or a denial of the same service: its rate is all it asks for.
- **Takebacks.** A service a payer paid and then took back (a reversal, or a line paid below zero), never paid again:
  what was taken, up to what the payments left short of what the service is worth; nothing when the payments left reach
  half of it (paid again, or a duplicate payment returned). It is worth the usual amount of the payer that has paid it
  as primary since the takeback, when that is below the largest payment (paid again at the payer's own rate after an
  overpayment, or the right primary paid after a coordination of benefits), else the largest payment, and never more
  than one payment, however many times it was taken back. A usual amount is one unit's, and a payment is worth every
  unit it paid: a repayment for fewer units than the payment taken back leaves the other units short. A repayment its
  payer took back again is no repayment, and its amount never sets the price. Nor does an answer processed after another
  payer's (CARC 22 or 23): that is a second payer's share. Another payer's share as second payer of the service itself
  (sent as secondary, or after the first payer's answer with reason 22 or 23, as a supplement sends it), before the
  takeback or after it, is the patient's coinsurance paid, not the taken money come back: it counts only when it
  reaches half of the worth on its own, as detection reads it. Paid under another key (below), it is a payment
  again. What a repayment leaves short of a higher usual amount is a short payment's to count, and a service both
  rules find is counted once, as a takeback. A service paid again under
  another key is paid again too: by the one code that replaced it on the claim when the taking payer recoded it, or by
  the same code and date on another bill of the patient since its first payment (billed again). One service a payer
  filed under two codes (the billed code in SVC06 on some answers and not on others) is one takeback, and its
  reprocessing written without SVC06 pays it again; two services of one day are never merged. EMA's postings from a
  payer after the takeback, on a check no 835 on file carries (a paper check), count as paid again, the proof the
  takeback's own item closes on; a posting of an 835's check never counts twice. A check is an 835's as the check match
  reads its number: one EMA keyed with dashes or without its leading zeros is still that 835's, and goes by that 835's
  date. The item closes as paid again when those payments, less what was taken from the line since, reach 95% of what
  was taken: a recoupment on an 835 dated after the takeback counts whatever day EMA posted it, the takeback's own
  recoupment posted late never does, and any other negative posting counts once posted after the first repayment (or
  after the takeback, when the takeback's own 835 posting is on file). The audit settles a line paid again off the 835
  feed at the same bar: only when all that came back reaches 95% of what the service is worth. Below it the line stays
  counted. A takeback of a payment no 835 on file carries takes that payment as if it were on file: it is counted, never
  dropped. In every part of the rule a payer is told from another by its payer id, else its name, never by the filing
  indicator: a reversal that names no filing indicator, or another one, is still its payer's. Two ids under two names
  are two payers, unless the reversal names the payment's own claim number within one payer company: then it takes that
  payment, and the payer of that payment answers the service as the taking payer. A remittance with no filing indicator
  or no payer name never stops the audit. What the taking payer's new answer put on the patient (a deductible, a
  coinsurance or a copay) is the patient's to pay, and so is what another payer put there when it answered as the first
  payer after a first payer's payment that was taken back (the right payer was billed, and its answer is the work): a
  line it brings to half of its worth is counted apart in the row's note, never on the table. So is a takeback of G2211
  or of a post-op visit (99024): RemitWatch does not chase these codes' takebacks. What the payer's own entries on a later check gave back comes off
  what was taken; so does a balance the payer only carried forward and no check took, once the time to dispute is over.
  A second payer's share taken back
  stays counted when the first payer put the service on the patient: that is what the share pays. A second payer's share
  taken back after the first payer's standing answer denied the service, with nothing on the patient, was owed nothing:
  the money is the first payer's denial, counted in the denials row. That holds too for a share a reversal of its
  payer's company took by claim number. A takeback its payer answered again since with a $0 denial that stands is the
  denial's money, counted in the denials row, when the denial rule sizes it by a usual amount (CO-42 or B6 alone counts
  as the denial rule reads it). One answered again onto the patient (PR-204 or PR-96) is the patient's, counted apart.
  One answered again at another price is settled at it, counted apart too: a second payer that worked its share out
  again (it paid another amount, or nothing because of what the first payer paid), or a payment cut as a later procedure
  of the day (reason 59, or 97 on the part it counts in the dearer procedure). An answer that only refuses a copy (reason 18)
  says nothing new. What the patient paid the practice for the service, beyond what the payer had left to them, settles it
  as well, since a payment now would go back to them: counted apart while the payer could still be asked, else not at all.
  Dated from the newest takeback, by the window of the whole payment it took (that payment's payer, its filing indicator
  as filed and its plan), and named by that payment's payer group: a Medicare Advantage payment reversed with no filing
  indicator is worked inside the plan's window. Dated by the takeback's own payer only when it took no payment on file.
  Of two takebacks on the newest day, the one whose line key comes last names and dates the line. It is held by the
  items of its own key and of the keys it was paid again, billed again or filed under. Recoupments taken from whole
  payments (the 835's PLB WO, FB, J1) are counted in the payments' account below, not judged claim by claim, and the row
  says so.
- **A second payer never billed, and an open balance.** The first payer paid more than 30 days ago and left a share,
  a second payer is on file (not the patient, not the first payer itself; Medicaid only for a bill the first payer put
  wholly on the patient, further below), and no other payer answered.
  An answer the first payer gave as the second payer is no other payer's answer while its payment as the first stands: it
  often answers so first (CO-22), then pays once it is told that it pays first.
  Where the first payer sent the claim on to the next payer itself, it waits 45 days and is an open balance to chase.
  Where no remittance of the first payer is on file to say so, it waits 45 days too, unless an item lists it already.
  The line is worth the share the first payer's remittance left (the deductible, coinsurance and copay, less what the
  patient's spending account and the patient paid), never more than EMA's balance, and is dated as detection dates its
  item. Where no remittance of the first payer is on file, the line is worth EMA's balance, never more than what the first
  payer's allowed amount leaves once its payment and the patient's come off, as the item is. More than that is a
  write-down EMA never posted. A balance of $1 or less is no line. The second payer's payment of the whole claim's share in one posting on another line of the claim settles the
  line, as the item closes: that line's credit covers what this line shows open, and the claim has nothing open. A
  credit the second payer did not make (the first payer's duplicate payment, the patient's overpayment) settles nothing.
  The payment must also be large enough for both lines: the share the first payer left on the line it was posted on (less
  what the patient paid and EMA wrote off there), and what this line shows open. A payment of that other line's own
  share, beside the first payer's duplicate payment, settles nothing either: the item stays in Work now and is counted.
  Another payer's payment on the patient's other EMA claim for the same date and code (a second claim EMA keeps apart),
  posted on or after the first payer's payment, answers the line, as detection reads it. The patient is the same name
  and date of birth together: a payment to another patient of the same name answers nothing. Only an item that asks
  someone to bill or chase the next payer holds the line: the second payer item, the item that expects the carrier's
  payment, or an item of the second payer on file itself (its denial, its claim). A first payer's item on the same
  service (a downcode, its denial) does not, and a person's decision on such an item is no decision about the next
  payer's money. The list of lines past their window names a line's item by the same rule.
  The second payer's claim item (a claim to it never sent, rejected, or never answered) names one code
  and holds every line of the claim it lists, but only while it is open or a person decided it: once the rules close
  it, it holds nothing but its own code's line, so a wrong closure never hides the claim's other lines. A G2211 has no
  second payer item of its own (detection leaves G2211 out). Until the owner decides how G2211 is worked, the second
  payer item on an E/M of the same bill and date holds the G2211's share while that item is in Work now or Waiting:
  billing the E/M bills the claim. Once the E/M's item is closed, or a person let the E/M's share go, the G2211's share
  is a gap again. A share EMA wrote off (its balance $1 or less, no 209) is counted too, as detection lists it ("EMA
  wrote the share off"): worth the share the first payer's remittance left, less what the patient paid, with the reason
  "EMA wrote off the share the next payer owes". So a written-off share whose item closes or goes away is still seen.
  It stays counted when the next payer's money comes later on another line of the claim: the write-off is still to reverse.
  A claim EMA voided owes no share, whatever its remittance left: its charge was taken back, so nothing is billed on it.
  EMA's charge postings show that, never its status alone. Where EMA entered the claim again and moved the first payer's
  payment to it (the same patient, date and code, or the code the payer paid), the new claim's share is counted, once,
  by the voided claim's remittance, and the item on that remittance holds it. The payers are read from the new claim, so
  a second payer the practice added, changed or took off when it entered the claim again is read as it is now.
  Another payer's answer after the first payer's payment answers the line, at any status, as detection reads it. So does an
  answer it gave as the second payer, whatever its day. A $0 answer that denies the share, while EMA holds more than $1
  open on the line, is in the denials row: a line of its own ("a second payer's denial inside its window"), or counted
  apart there when no payer owes it. EMA's status does not change that: a claim reads Resolved/Paid once its first payer
  paid. Any other $0 answer (a denial of a share EMA holds nothing open for, or the share put on that payer's own
  deductible) is not counted, but its dollars are named in the row's note, so a wrong answer is never silent. The dollars
  are the share the first payer left: an answer it gave twice leaves its share once, and what the next payer puts on its
  own deductible is that same share, never a second one.
  The note says how much of it an item of the payer that answered works or a person decided: its denial of the service, or
  of the whole claim when that item lists the service or names it as paid. An item that says nothing of the service works
  nothing here. Of the rest, the note says how much is past that payer's appeal window, counted from the day it answered.
  The others are to check.
  Where the first payer paid nothing and put the whole service on the patient (the deductible, or a copay or coinsurance as
  large as the price), the second payer may still cover it (the owner's decision of 22 Dec 2026; rules version 6). Such a
  share is counted as any other: in this row where nothing was sent to the second payer (after 30 days), in the open
  balance row where the first payer sent the claim on itself (after 45 days), and worth what is left of it after the
  patient's payments. A copy of the claim refused as a duplicate changes nothing there, and neither does a later $0 notice
  with no denial. A first payer that paid the service since leaves nothing of the old answer, and one that denied it since
  is the denials row's line instead. What the first payer paid of a share itself since, by a check only EMA shows or on
  another EMA claim of the patient for the same date and code, comes off it in this row as on the lists. The row's note
  says how much of it is such shares, as the second payer leaves many of
  them to the patient too. Before the patient is billed, check in EMA that the second payer was. Medicaid as the second
  payer counts for these shares too (Dec 23, 2026), at most at its own usual price; its member is never billed for them.
  While the last analysis's second payer rule failed, or EMA's reports or a remittance arrived after the last
  analysis, a next payer's line no item holds is not checked: its dollars are named in the row's note and above the
  table as money RemitWatch could not check, never counted as a gap and never as none. A line an item holds is counted
  as before, and so is a next payer's denial, which another rule lists. The next good analysis counts them.
- **Credits to refund or fix.** An EMA claim of 2025 or later service whose lines hold more than $1 more than they were
  owed, on the claim and on one line at least (a credit another line of the claim absorbs is a posting to fix, not money
  owed back); the surgery center's claims aside. Owed back, never money on the table (recoverable $0). Medicare's and
  Medicaid's are due back 60 days after the report that shows them (42 U.S.C. 1320a-7k(d); for Medicare also 42 CFR
  401.305); another payer's line carries no date. A credit item on the claim in Work now or Waiting lists it. One that is
  all an insurer's own to ask for ("Money paid too much" above) is held by that decision: no gap, and never read as an item
  the rules found settled.
- **Payment fees and the payments' account.** Every dollar of the 835s' payment adjustments (PLB) of 2025 or later is in
  one named bucket: fees (AH, or CS, 72 or J1 whose reference names a fee), recouped (WO, FB, J1 above $0), returned (WO
  or FB below $0), interest (L6), claim adjustments (CS, 72, C5), and every other reason by its code with its dollars, said on
  the takebacks and fees rows so no dollar is silent (text a file holds where a code belongs is counted as a reason that
  could not be read, never shown). The entries of one claim are one net, as detection's ledger nets them: a recoupment
  and the payer's own adjustment naming the same claim cancel, and nothing is said taken back. A claim's entries are those that
  name it, by our claim id or by the payer's own claim number, and those that name none and gave its money back ("Money
  Medicare gives back by an entry of its own"). The fees make one line per payer and month: withheld, never money
  on the table (recoverable $0: what to do about future payments is the owner's decision, choice 6); the owner's payment
  fee item for that payer and month (on the owner's line) lists it.
- **Money to post, bill by bill.** A check EMA never posted (matched to none of its checks) and a check EMA posted only in
  part are judged together, bill by bill, once, so a dollar EMA holds is credited once whatever check it came on (a check
  EMA posted that RemitWatch could not match, money EMA posted on another line of the bill). A bill's 835 money is every
  remittance from Production's first posting, and every check EMA posted whatever day the payer paid it (a check paid
  days before Production's first posting and posted on it is checked like any other): a payment inside three weeks of
  EMA's newest posting counts when it takes money back or when EMA posted its check (a second payer's recent payment
  never hides the primary's shortfall), less what a payer took back from a whole payment naming one of the bill's claims
  (the 835's PLB, which EMA applies to the claim's line) beyond what that claim's own reversals took back (a takeback
  naming the corrected claim counts whole). A takeback whose reference holds no claim id names the claim whose payer's
  own claim number it holds (also with the two digits Medicare writes before it), when that number is on one claim only. On a bill EMA has no lines for, a takeback takes
  from the money to post after what the checks EMA posted paid the bill. A remittance a recoupment netted to $0 still
  paid its claims: its money is checked like a check's. That holds only when the payer kept the money by a recovery (a
  PLB of a recovery reason, such as WO, 72 or FB), or when its adjustments took it below $0. A remittance that moved no
  money (a "NON" payment or a $0 deposit) with only other adjustments on it is the administrator's report: what it says
  its claims were paid came, if at all, on another 835. Its money is no bill's 835 money and no part of a check. So is
  one an EMA check was matched to, beside a funded remittance of the same number and payer group paid within a month
  of it: it is that check's copy, and EMA posted the funded one.
  Money a payer paid at the claim's level is a service of the bill with no code: all of a claim
  answered with no service line (such a claim is never counted as never answered), and the part above the lines
  (interest, for one) on a check EMA never posted. EMA's money is its insurance money on the bill's lines, less what a
  payer that sent no remittance for the bill posted (a second payer that paid on paper), and less what EMA holds on a
  service as one of that service's own payments keyed twice when no other payment of the bill has that amount (a posting
  to correct, never a payment of another service's). Detection's item for a payment EMA never posted (one per payment,
  no code on it) holds the lines of the money that payment paid. Only an item that asks someone to post the money lists
  such a line or is named by its gap: that payment's item, or an item of its kind on the service. An item of another
  kind on the service (a short payment's in Work now, a denial RemitWatch set aside) neither lists it nor is named by
  its gap. A person's or the owner's decision on the service still holds it; a decision on an item the rules no longer
  raise holds it only when that item asked for the posting. What is missing, up to what the
  checks paid, is placed service by service: a service one payer paid the same amount twice while EMA holds one is
  counted apart (a possible refund, on a check EMA never posted too; a payment of another amount is a supplement, to
  post); then what the checks EMA never posted paid each service ("check never posted"), then what EMA left short on each
  service ("posted short"), each up to the service's own shortfall (the 835's net on it less what EMA holds on it), so the
  line is on the service EMA left short and the item on that service holds it; a remainder no service explains (a
  takeback EMA posted on a code no remittance names, for one) is spread over the services the checks paid, largest first.
  Every cent is placed. A bill EMA has no lines for: a check EMA never posted is to post, one EMA posted is counted apart,
  not checked line by line. A payer's bonus paid on a remittance as a claim of its own (every line of it procedure code
  BONUS, paid as charged) is not money to post: EMA does not post a bonus to a claim, so its absence in EMA says nothing.
  Detection never lists a check of such claims alone ("Post the payment"), and judges a check that also pays real claims
  on those claims alone: what they paid, the bonus left out, against what EMA holds under the check. Unless EMA holds the
  bonus too, on the check's own claims: one claim of the check (or its claims together) holds more than it paid by the
  bonus; or the lines the check paid on its claims (their code and date) hold more than it paid there by the bonus (EMA
  posts a bonus on a claim's line); or EMA holds more under the check than the claims paid and its claims together hold
  more than they paid by the bonus and at most what the check's other claims lack (a claim's money posted on the wrong
  claim, which that claim then lacks). Then the check is judged whole, the bonus in its sum, and the item names the
  claim that holds the bonus: that money is no claim's, so the step says to move it only if it is in fact a claim's.
  Money EMA holds under the check on another claim is never the bonus, nor is money on its own claims beyond that: it is
  another payment's money filed under this number (that payment is offset by it, as by any check of the payer) or a
  claim's money posted on the wrong claim. So a bonus never makes a check whose claims EMA posted in full read short,
  and a bonus the payer takes back on the same remittance never hides a claim's money. A bonus EMA posted on a line the
  check paid more than $0 stays in the check's sum, so it does not hide what another claim lacks. A line the check lists
  at $0 is not its own: the payer may list a line another payment paid (denied as a duplicate), and that payment's money
  EMA filed there under this check is that payment's. A payment whose money EMA filed on a claim of the bonus's check is
  offset by that check, as by any check of the payer. So is a payment whose money EMA filed under the number of a check
  of bonus claims alone: when EMA holds more there than the bonus, all of it is another payment's money (the check pays
  no claim of its own), and the bonus is counted apart. The check alone cannot always tell the bonus from other money on
  its claims: when EMA put the bonus on a line the check did not pay, when another payment paid a line of the same code
  and date on that claim, or when the check's own claims lack money too, what is listed can be off by up to the bonus,
  and an item can name the other payment's claim instead of the claim that lacks the money. A check whose claims EMA
  holds once the bonus is left out leaves Work now on purpose. The audit judges each check whole the same way, and
  counts the bonus on a check EMA never posted apart, on the payments row with its dollars ("confirm the check was
  deposited"), never as a line.
- **Each check judged whole.** Then each check is judged whole, as detection's own check of unposted payments (C4) judges
  a payment: what the 835's claims under the check's number paid against EMA's insurance postings under that number. A
  check is one payer's: a number two payers used is two checks, and EMA's money under it goes to the 835 the ledger
  matched it to, else to its own payer's check. When EMA's check names a payer neither 835 has, or the ledger matched it
  to the other payer's 835 by date alone, whose check EMA posted cannot be told, and the number is one check. An 835 paid
  before Production's first posting that no EMA check names is left out of its check (it is counted as one RemitWatch
  cannot check), unless it was paid the same day as the check's other 835 (one check sent in two parts), or EMA posted
  money of the check more than 3 days before the check's other 835s were paid: that posting is an older payment's, so
  the 835s paid in the 45 days before it stay in the check. A line's money is money to post only as far as the checks
  that paid it are short, after what their claims explain (C4's own claim-by-claim reading, where the bill has an EMA
  claim on file: taken back since, the payer's newer word, a recoupment of another claim, money posted under another
  number, a payment made twice, the payment's own fee, or a
  takeback EMA posted twice that the payer's own credit gave back). That last one: the payer reversed a claim and paid
  it again for less, and on that same remittance a PLB credit naming that claim alone gave the difference back, so no
  money moved (the refund the practice had already sent, applied; or the takeback deferred and recovered on a later
  remittance). EMA posted the claim's takeback and not the credit, beside the refund or the recovery, so the claim shows
  less paid than the payer's word with no cash missing: a posting to tidy in EMA, never money to post. It counts only
  when EMA took back more than the payer's own takebacks on the claim and the credit's other side is on file (EMA's
  refund of that amount, posted after the payer's first answer on the claim and before the credit; or the payer's later
  recovery naming the claim). A payer's reversal is never taken from a payment it did not undo: when no answer of the
  payer on file paid what the reversal takes back, and EMA holds a posting of that amount on the reversal's own lines,
  from the payer's place on the claim, under a number no 835 carries (a second unit paid on paper, then reversed), the
  reversal and that posting (and EMA's posting of the reversal, where it holds one) are another payment's story, set
  aside on both sides; the item says so in its evidence, and its step says so apart ("Separately"). The same holds when
  the payment it undid is another 835 of the payer on file that EMA posted under such a number: that 835's answer is set
  aside with its reversal, and the step names that 835 (a reversal of the item's own payment is the payer's word on it,
  as before). Where EMA never
  posted the reversal, the step says EMA still holds the money the 835 took back and to post the reversal, so that
  posting the item's own money again never leaves EMA holding both. EMA's posting of the reversal may sit under the
  reversal's own number, under no 835's number, or under another check of the payer (the payment's own, filed there by
  mistake) from the day the reversal came to 30 days after it; a person's back-out later than that is never read as
  it. A check
  EMA posted in full (within $1, or over it) to other lines or claims holds no money to post: its lines are counted on
  their own row, "Posted by EMA to other lines of the same check", with their lines and dollars: a posting to move in
  EMA, not money to recover, said beside the money on the table and never in it. A check posted short overall is money
  to post up to its shortfall, the rest on that row; one EMA holds nothing under stays money to post, unless EMA holds
  every one of its claims for its amount under another number or none, from a week before to 120 days after the payment
  (the same test as the list's): that payment is posted, and is counted with what the claims explain. The shortfall is
  read claim by claim: where EMA has a claim for the line's bill, the line is given no more than EMA lacks of the check
  on that very bill. A check that is short for another claim says nothing of a claim EMA posted it on, and what it is
  short by for a claim the Production report cannot show (its service before or after the report's days) is that claim's
  alone, counted as one RemitWatch cannot check. C4's 0.5% share
  is not used here, for a payer's bonus either: on a large check it lets a whole visit pass, which EMA may have posted
  nowhere, so such a check is judged as one posted short. What the claims explain is counted apart on the payments row,
  with its dollars. A check whose payments' bills have no EMA claim on file (no claim-by-claim reading) is money to post
  only up to what it is short by, less what the payer added to the payment's own lines and kept back on the same
  remittance (a recovery that the payment's own adjustments match, as C4 reads it): EMA's posting of the deposit is the
  whole payment. What such a check is short by beyond what its linked payments lack, when no more than its payments'
  own fees and $1, is those fees: money the vendor kept, that never arrived.
  Detection reads a payment whose own number EMA carries
  only as $0 rows (it posted none of the money there) like one EMA never posted under its number: when the payer EMA
  names on that $0 row posted the payment's claims under another number, for their amounts, from a week before to 120
  days after the payment, the payment is posted, never "posted short". Another payer's money there never counts. When
  only some of its claims are posted elsewhere, the claim-by-claim reading counts that payer's postings under another
  number on each claim, wherever EMA files the payer on the claim (a supplement's 835 can say it paid first while EMA
  files it second), and the item names only the claims EMA lacks. Any payment's own payer, as EMA names it under the
  payment's number, is read the same way.
  Detection's list also sets a payer's check EMA over-posted against a payment of the same payer within 60 days (the
  same day included) that EMA never posted or posted short, but only when the two touch: a bill both pay, or the money
  EMA holds under the over-posted check beyond what that check paid sits on the other payment's claims or on its patient
  (the payment posted under the wrong number, or on the patient's other visit). An over-posting on another patient's
  claim never makes a payment's item smaller: that payment is listed for all EMA lacks, and the over-posting is counted
  on its own. Nor does a reversal of another payment that EMA did not post under the reversal's own number (it reads as
  EMA holding more than that remittance paid): when it undid a payment no 835 carries (set aside above), what EMA did
  not post of it there is never set against an earlier payment of the payer it did not undo. Only that: what else EMA
  holds under that remittance's number (the earlier payment's own money, filed there by mistake, whether or not EMA
  posted the reversal there) can still be set against that payment. A payment the payer made again after it, which EMA
  never posted, can still be set against it: EMA's posting of the payment it reversed stands for the new one. The audit
  sets no check against another.
- **The four denial codes it left out.** 246 (a code reported for information) stays out. 209 (the patient cannot be
  billed; it may go to a next payer) is counted as a second payer never billed when a second payer that is not Medicaid
  is on file and nobody else answered, even when EMA wrote the balance off. 24 (capitation) is a denial like any other,
  held when the owner accepts its pattern on the Write-off policy page (the owner's choice 4: which payers, if any, pay
  this practice by capitation). 29 (timely filing) is judged by proof: the bill's first 837 to the same payer group, sent
  inside that payer's first-filing limit, in a store whose 837s reach back to the service, keeps the line (its reason
  names the send's day); otherwise it is counted apart as filed late, lost and never on the table (the owner's choice 5).
  The same for an automatic write-off whose only reason is timely filing. A pattern the owner's write-off policy accepts
  holds any denial or automatic write-off of it. A write-off pattern the owner accepted names the line's first modifier
  as the 835 billed it (the newest denial's, a denial before a payment), so a pattern for modifier 59 holds a line
  billed with 59, and the pattern with no modifier holds only a line billed with none or with no 835 answer. A code the
  owner accepted on the Write-off policy page as a payer's own rule for a period holds that payer's denials, a second
  payer's denial and EMA's automatic write-offs of the code on dates in that period, only when the evidence the page
  showed with it named every one of the payer's denial reasons on the line. The money for a next payer (CO-209), the
  reporting code (CO-246), routine reductions and EMA's own adjustment kinds are never read as denial reasons there, on
  EMA's lines as on the remittances. The evidence shown for the code at every date counts only when the owner's decision
  on it is the one that applies, and a reason the evidence never named, a date outside the period or another payer
  group's code still counts.
- **Past its window.** A line whose window closed by RemitWatch's own window rules (codes.py, the same detection uses) is
  counted, never dropped: by row and in all ("Past its window by RemitWatch's window rules: $X on N lines ($R closed in
  the last 90 days)"), never on the table. The Data tab lists the ones of the last 90 days: a window that is too short
  drops money from detection and the audit together, and this is where it shows. tests/test_window_table.py holds
  codes.py against the researched table of payers' windows (plans/tools/a17/payer_windows.json): a shorter window fails
  the build unless it is listed with its reason; sorting out the listed ones is a person's work.
- **The owner's line.** A line the lists hold only through the owner's own items (a contract question) is counted in the
  lists' figure and named apart ("Of what the lists hold, $X is on the owner's line", a line with no usual payment named
  with its charge). The owner's line has no money rule of the audit's: its list is counted on Today.
- **What RemitWatch cannot check.** Each kind shows the dollars its feeds cannot show (`selfcheck.blindness`, read when
  the audit runs): the claims with no answer since the newest remittance when the kind rests on the 835s, plus the
  largest stale EMA report's when it rests on Production. The total is blindness's own figure, once. The figure leaves
  them out; the words give the day of the reading. Payments EMA never posted also counts, apart, the 835 payments it cannot check against EMA's postings: too
  recent (inside three weeks of EMA's newest posting) or outside the span the Production report covers, with their
  dollars. A claim of a check EMA never posted whose postings the Production report cannot show is counted there too,
  with that payment, never a line: its dates of service are in no part of the report run at least 21 days after the
  payment, and the payment's day is in no part read by posting date. The lines the check found and cannot judge yet (an
  answer due after the newest files end, or an item that can't be checked) are counted in the same column with their own
  words, open as a list, and are in neither the money on the table nor the share.
  A recent payment RemitWatch could not match is never guessed into EMA's money: what is short for sure is on
  the table, and the recent payment is named apart until EMA's postings reach three weeks past it. A rule the audit
  could not run, or EMA's lines missing, is said with what it leaves out ("Left out of these figures, never counted as
  none: ..."), and a rule that could not run is said on Today's line too.
- **Safe mode.** When safe mode held the lists as the audit ran, the panel says so: the lists were the ones kept from
  before the last run.
- **Week by week.** One entry per ISO week, 26 weeks, the newest audit of each week (a run by hand that week replaces the
  week's figure; every audit stays in the history). A week the audit did not run is a hole that says "not measured",
  never filled. Each week keeps the version of the audit's rules that counted it. Newer rules count lines the older ones
  never counted, so the figure can step with no change in the practice's money. The first week counted by other rules than
  the weeks before it has a thick left edge, and a sentence under the boxes names that week. Ask gives the rules of each
  week and says the same. New gaps are counted against the newest audit of an earlier week, so a run by hand in the same
  week keeps the week's new gaps and their alert (AUDIT_GAPS, keyed by the week). A rerun that finds a line no mail named
  mails the week's alert again, a second press the same day included; on the Vercel site the record of what was mailed
  keeps each alert's mail figure, so it never marks as mailed an alert that now names more.
- **When it runs.** Once per ISO week (Monday to Sunday): the audit is due when no audit of the week exists, and a run by
  hand counts for its week. A server audits by itself in the first cycle of each week, before that cycle's weekly email,
  so the email carries the week's figure. On Vercel the audit runs in the run that follows a press of Run the analysis
  now (the chain's tidy run), so someone has to press at least once a week: the first press of a week has its weekly
  email wait for that run, so it carries this week's figure. The weekly email follows the same week on both hosts
  (`report.report_due`): it goes out in the first run of each week that may send it, however early in the week, and not
  again that week (`REMITWATCH_REPORT_EVERY_DAYS` set to another number than 7 spaces it that many days instead). A run
  reads the practice's day once, when it starts: its audit check, its email and the chain's tidy run read the same week,
  so a run that crosses Sunday midnight sends the week it checked. The pages (the Data tab too), the email and the
  schedule read the same week, so "Not measured this week" (with the last figure and its date) means no audit of this
  week exists: a week nobody pressed, or a week the self-regulation shed the audit under memory pressure. The weeks cross
  a year's end as the calendar does (2026 has a week 53; Jan 1, 2027 is in it). Before the first audit the Data tab says
  this host's schedule.
- **A new line found mid-week.** A run by hand or on demand that finds a line the week's alert did not name makes the
  week's AUDIT_GAPS (or WASTED_WORK) new again, so it is mailed again, even when someone acknowledged it; a rerun that
  finds nothing new leaves it as mailed.
- **Each figure opens its lines.** On the lists and decided by a person open the items that hold them; no item opens the
  lines with the month of service, the code, the payer group, the dollars and how RemitWatch holds the line (no item, or
  the item RemitWatch closed or expired by itself, which opens); a line no usual payment sizes says so with its charge,
  never "$0", and so does every figure that holds one (Today's line, the panel's words, cells and hovers, the week's box,
  the email's lines by kind, the Data tab): "1 line with no usual payment on file ($200 charged)". The bill shows only
  with names on, in the CSV too (a credit's EMA claim number likewise; a month's payment fees has none). The Data tab's
  lists name a payer's reason by its code and a timely send in words, never a line's own dates. The Data tab's lists
  take the same kinds (`/api/ops/selfcheck/audit/{gap,wasted,listed,held,unseen,past_window}?row=`): `unseen` is what
  nothing on file can judge yet, of the newest audit only.
- **The first audit with new rules.** Every new gap of any kind raises the alert AUDIT_GAPS (the owner's decision 9),
  naming each kind with its dollars. The first audit made by newer money rules than the audit it counts against names
  those rules in its alert: much of what it finds was there before and is counted for the first time (the owner's
  choice 8: the alert stays). The strip of weeks marks that week too (Week by week, above).
- **Where it shows.** Results' panel; Today's one line under Work now (it opens the panel); the Data tab beside the
  audit's gaps and in Data health; the weekly email's section "Money on the table". Every one says the same words
  (`selfcheck.money_table`), with the audit's date.
- **Two figures of write-offs.** Denials here include what EMA wrote off by itself on the payer's first answer that
  can still be appealed, by the self-audit's own rule, at the usual payment. The scoreboard's Given up without a
  decision counts every write-off nobody decided, inside a window or not (`selfcheck.given_up`). They are two
  different figures; the panel says so under its table.
- **The matrix.** From this build the self-audit's "listed" cell counts listed lines in line dollars only, with the Work
  now items beside it in their own dollars; a "before" frozen earlier (the Results baseline, no `units`) mixed the two
  and is not comparable.

No setting: it reads what the weekly self-audit already builds, with no ledger. Its rules read each table once (the
compact store keeps few indexes); the short-payment rule reads its lines in streamed passes (the rates, the lines
short of them, and the rates of those lines' own plans, a pass made only when a line is short), so the serverless tidy
run never holds them all at once.

### The owner's work (contract questions and payment fees)

Some items are questions only the owner (and the partner who negotiates the contracts) can settle, once, with the payer
or the vendor: a payer's routine lower rate on many claims (SECOND_RATE), a fee schedule loaded late (OLD_FEE_SCHEDULE),
a commercial or Medicare Advantage rate below Medicare, a routine multiple-procedure cut, a charge below what the payer
allows, a clinician paid at a level of their own, denials EMA posts as contractual, a payment vendor's fees
(FEE_SKIM), and whether the practice bought a drug it billed at a token charge (DRUG_TOKEN_CHARGE, below). On the practice's data such a payer paid its contracted fee on 97 to 99% of lines: no biller can appeal these
claims one by one. One list in the code says which items they are (`detect.OWNER_WORK_SIGNALS`), and every page reads it:

- Every list a biller works (the Worklist, the category pages, the Work export) puts them after every claim, whatever
  the order, under "For the owner". The Worklist and Contracts list them all, whatever their category. Each row carries
  the mark, and its kind of work reads "For the owner".
- The counts at the top of a list (Work now, Closes in 7 days, Waiting, the kinds of work, the red numbers on the tabs)
  are the billers' items. The owner's open questions (Work now and Waiting) are one count of their own beside them, and a
  click lists them alone. "By payer, most money first" ranks the payers by the billers' money.
- The questions about prices under Medicare's fee stand together (Dec 24, 2026): one row for each price list of an insurer, with
  its codes and its dollars, because each is one talk with the insurer and not one for each code. Press the row for its codes, and
  "See its prices" for the plan's page on Insurers. Every item, count and total is as before, and a search or a filter still finds
  each one.
- Every figure of money a biller can recover or of money at risk leaves them out: Today's strip and plan, the weekly
  email, the deadline alert, the Overview's appealable and due money, Progress, and Results' Work now, Waiting, at risk
  and lost to deadlines. Each says them once, on a line of their own: "Contract questions for the owner: N, $X". On Today
  that line also says how many of them have a claim that closes within 7 days, with those claims' dollars. A
  closed state (done, accepted, expired) keeps every item, so each item is in one figure. Recovered is unchanged.
- Both sites tell the owner's losses from the billers' the same way, an item no longer listed too: each run keeps, with
  its figures, the kind of every item whose loss it counted (the dashboard's copy holds no record of past items), so such
  a loss stays on the owner's line on the serverless pages as on the server, and in the weekly email.

**A drug billed at a token charge (Dec 25, 2026).** A cent a unit, or a dollar for the line, is how a drug the practice did not buy goes on a claim: the maker gave it free, or the patient's pharmacy supplied it. The payer pays the few cents and nothing is refused, so no list shows such a line. Where the practice did buy the drug, that line lost its whole price. When the same code also went out at its price on other doses, and an insurer paid it, the owner is asked whether the practice bought it (`remitwatch/token_drug.py`).

- There are two questions for a drug and payer (Dec 31, 2026), because the practice's own billing tells two kinds of patient apart. One is about patients who had the drug at its price within a year before or after the dose: a slip is likely there, and its dollars count on the owner's line. The other is about patients who did not, as far as the files show. That points to a drug the practice did not buy, so it counts no dollars. It says what those claims would bring if the practice did buy it, and numbers the patients, because one answer settles each of them. Where a patient of either question had the drug at its price on another day, the panel says on how many days, and the last of them. A patient who changed insurers is still the same patient where the claim files give the name and birth date.

- What the question says: how many doses went out at the token charge, what a dose is paid at its price (the insurer's part and the second payer's), and the claims that can still be corrected, the first to close first, each with its last day. What a dose is paid is the middle one of the paid doses of the same size, given in the same quarter of the year, at that payer, or at other payers where it paid none. The panel names the claim it comes from, to check by hand. The quarter matters: Medicare sets a drug's price anew each quarter, and the practice's own price follows. "Price to bill" in the panel is the practice's own charge for that quarter, claim by claim. Where no paid dose of that quarter is on file it is the nearest one's, and the panel says to check it first. The size of a dose is its units. Some insurers leave them out of a remittance, and then the claim file says them. The claims are in the panel and in the export.
- If the practice did not buy the drug, press Let go and say who supplied it. On the question about patients who did not have the drug at its price within a year, that holds for every later dose of such patients at that payer. On the other it holds for the doses it listed, and a later one is asked about again: that the pharmacy supplied one dose says nothing of the next slip. Another payer has questions of its own.
- If it did, put the price on each claim in EMA and send it as the question says: for Medicare ask for a reopening within a year of its first answer, or send a new claim where Medicare returned it; for other payers send a corrected claim. No press is needed. A claim that went out again at the price stays in the question, which says when the answer is due. Once every claim is out, the question is under Waiting. If no answer is on file by that day, it comes back and says to ask the payer where the claim is. A claim paid at its price leaves the question, and the question leaves with its last claim.
- If the payer refuses the claim at the price, the refusal is a biller's item, worth what a dose is paid. The cents paid on the first claim never close it. Where the payer calls it a duplicate, the question keeps the claim and says so: send no second one, and correct the first claim.
- If you mark a question Paid, Sent or Lost, that holds for the claims it listed, and says that the practice bought them, so their dollars count. Later doses at the token charge get a question of their own.
- It leaves out a drug that is always billed at the token charge, a question none of whose claims can still be corrected on the day it would start (the run counts those doses, `drug_token_past`), a dose only a second payer's answer is on file for (`drug_token_second_only`), and a dose whose units nothing on file says, at a charge that could be a token or a small dose's price (`drug_token_unread`). A dose the practice corrected down to the token charge is not asked about either. The question says how many there are.
- Each claim it lists has a last day of its own, and the next one dates the question (Dec 28, 2026): its row, its panel, "File by" in the export and Ask all name that day. "Closes in 7 days", "Due soonest" and the alert on deadlines count a claim by its own day, with that claim's dollars. Today says it on the owner's line, for example "1 with $12,000 closes within 7 days", and a press opens it. A claim that went out again at the price is left out until its answer is due: nothing is left to do by its day.
- Its dollars are what those claims would bring if the practice bought the drug, and only for patients who had it at its price within a year. They stand on the owner's line alone, in no total of the billers' money, whether to get back, closing soon or lost. Once every claim is past its last day the question reads Expired, with no dollars.

### The Providers tab

The same cycle rebuilds the provider tables after detection (`remitwatch/activity.py`; `python -m remitwatch.cli activity` rebuilds them alone). Five things decide how far the tab can be trusted:

- **Remittances lag the visit.** Half of all visits are paid within about three weeks and nine in ten within about five. The tab works out that curve from the store and treats a month of service as complete only when 97 percent of its visits should have been paid; the default window ends there.
- **A payer's remittances can go missing for a week or more.** The build looks for weeks in which a payer that pays every week sent next to nothing and then started again (and was not just as quiet in the same week a year earlier). It then measures the hole: for the months of service those weeks would have paid, the payer's claims are compared with its usual share of everyone else's, and a month more than a fifth short counts the difference as missing. A week the payer made up afterwards leaves no hole and is not listed. The weeks are on the Data tab ("Remittance weeks that look missing") and the months they touch are marked short on the Providers tab. Files that are new in TriZetto are downloaded the usual way. For one it shows as archived or already downloaded, ask TriZetto in writing for a copy that does not go to ModMed (`docs/TRIZETTO_REQUEST.md`, point 4), and never download it again: until the files arrive every count on the site is missing those visits, downcoding included.
- **An EMA charge export only holds the visits that had become a bill when it was pulled.** Bills are written days after the visit, and how many days differs by clinician, so a week exported on its last day undercounts everyone and undercounts the slowest billers most. The tab reads the pull time from the workbook itself (the time EMA created the file), counts a day only when an export covering it was pulled late enough for that clinician's bills to exist, and lists the other days as waiting. To keep the recent-weeks panel current, export the full Encounter and Charge Lines layout (the one with Bill Creation Date, Bill ID and Patient ID) by date of service for the last six weeks each week. Overlapping exports are merged, and a later export moves a day's pull date forward. An export by transaction date, or one that holds only a sliver of a day another export holds in full, adds its charges but cannot vouch for the day; a day only such an export holds is left out until a proper export covers it.
- **Visits an insurer has decided, on the remittance side.** A self-pay or cosmetic visit never reaches a payer, and no remittance for VA community care has ever arrived in the folder. The EMA panel includes both. About 3 percent of visits name no clinician because the payer reported only the group; they are not spread evenly across clinicians.
- **One service is counted once, however many payers report it.** A second payer often sends its own line numbers or its own charge for the same billed line. The build folds every report into one service, keeps each payer's decisions apart (a payer is its payer id, whatever name it writes under), and takes as allowed the newest standing decision of the first payer to decide; a reversal cancels only the decision it matches. Each build records its checks with its other totals: visit codes per patient visit (close to 1), whether insurers paid more than was allowed across a family of services in any quarter, and what share of allowed sits on single services paid well above their allowed amount (under one percent on the archive).

How the measures are built, so they are not read for more than they say:

- A clinic day is a day with at least five patients seen. A half day counts as one, so compare patients a week as well as per day, and open a clinician's row for the weekday table.
- "Per clinic day, by state" uses the state of the Medicare contractor that paid that day's Medicare claims, which follows the office where the visit took place.
- A post-operative check, a light-box session or an injection given by staff on its own is not a patient seen by the clinician. Those are counted in their own column.
- "Kept from the year before" is shown three ways: everyone, established patients only, and patients who came back to the same clinician. First-time patients return far less often than established ones whoever sees them, so the first figure mostly reflects how many new patients a clinician had.
- Visit level is compared on established visits with no procedure the same day.
- "Skin cancer treated here per 100 first biopsies" counts only a first biopsy (none in the four months before, no skin cancer treated in the year before) and is a floor: treatment elsewhere never shows. It does not say whether a biopsy was well chosen. The pathology results do.
- Two columns follow each patient forward in time and so use fixed periods, printed under their tables, whatever months are chosen.

What the files cannot show: whether a light day was an empty schedule or patients who did not come (that needs the EMA appointment export, which nothing reads yet), what each clinician costs, and pay terms.

**Who can see it.** The tab compares named clinicians. By default everyone with the dashboard login sees it. To keep it for the owner, set `REMITWATCH_OWNER_PASSWORD` (12 or more plain letters and digits, different from the dashboard password). After that:

- The Providers tab and the Insurers tab show a box asking for the owner's password. Nothing it guards is sent to the browser until the right one is typed, in either of them. One page of Insurers is not behind it: "Average paid by payer and code" stands under the box, open to everyone signed in.
- The password is kept in that page's memory only. Pressing Lock (on the tab, or "Lock" in the page header from any tab; it closes the Providers, Insurers and Calculator tabs), leaving the page, reloading or closing it, or half an hour without use closes it again. Press Lock before leaving a shared computer, and answer "never" if the browser offers to save the password.
- Everyone keeps the same login, so nobody is signed out or switched, and every other tab works as before.
- On Who and what and on Contracts, the number of lines billed (and the rate worked out from it) is left out wherever it would show how busy one clinician is: by provider, and in any other row that is three quarters or more one clinician's lines, such as a provider type or a code only one clinician bills. They show once the Providers tab has been opened on that page.
- Still visible to everyone, because it is the billers' work: findings and dollars at stake by provider; the dates of service on those findings, which show on which days a clinician worked; and the alert that says a payer is singling out one provider, which names how many of that provider's level 4 and 5 visits to that payer were downcoded.
- Ten wrong tries at the owner's password from one address close the provider figures to that address for ten minutes. The rest of the site is not affected. The count is per address, so someone in the same office can close the tab to the owner for a while by guessing; the owner can open it from another network.
- What it is not: encryption. It keeps the figures off the dashboard for people who have only the dashboard login. Anyone who can open the site's state folder in Dropbox, the remittance files themselves, or the host's settings is outside it. Keep the state folder where staff cannot open it, and have the owner enter the password in the host's settings personally.
- A weak owner password is not ignored: the figures stay closed to everyone until it is fixed, and `/setup` says why.

### The Insurers tab

What every insurer pays you, plan by plan and code by code, from its own remittances. It opens with the owner's password, like
Providers: it holds your prices with each insurer and what each clinician is paid. It is on the server's site only. The buttons over
the list open its other pages, and each has a part of its own below:

- **Your contracts**: the prices an insurer agreed to, and every payment checked against them.
- **Price changes and new plans**: the prices that moved in the last 12 months, and the plans that began to pay in the last three.
- **Clinicians not set up**: the signs that a plan has one of your clinicians wrong on its list.
- **Surgery center**: what each insurer allows the center, and what EMA shows open there. The button is there only where EMA's books
  hold a bill of the center.
- **Average paid by payer and code**: the figures of the old Rates tab. Everyone signed in can open it, on both sites.

**What to do with it.** The first box names the insurer to start with: its commercial plans together, or its Medicare Advantage
ones, since that is what a contract covers. It says what they are worth and which plan holds the largest part. Open that plan, read
its codes from the top (they are sorted by the money a better price would bring), and press Meeting sheet before you talk to the
insurer. None of this can be appealed: these are the insurer's usual prices, so the way to more is the contract. The short payments
that can be appealed are listed beside each plan and are the same items as on the Worklist.

What the figures mean:

- **A price** is what the insurer allows for one unit of a code: its own part plus the patient's. It is read on payments at full
  price only (the insurer pays first, the first procedure of the day, no modifier that changes the price), with physicians apart
  from PAs and NPs and the office apart from a facility. It is compared when at least 5 payments back it and at least 60% of them
  are the same amount: a payer pays one fee for a code, to the cent, so a few that agree tell it (Medicare's own fees read exactly
  right this way). Under 20 the page says on how many payments it rests, and so does Ask. The sheet for an insurer prints only a price on
  20 payments. Where the insurer changed the price inside the year, the price now is the one since then, and the row says so: "since
  Jul 2026; $95.00 before" (an invented figure).
- **A plan** is what the remittances can tell apart: the insurer, the line of business (commercial, Medicare Advantage, Medicaid),
  the type (PPO, HMO) and the plan's own name where it sends one. Some insurers write the number of the payment where others name the
  plan. Such a number is no plan: those payments stand together, under the insurer and its type of plan. Plans with fewer than 11
  patients are added up as "Small plans", so that no row can point at one person.
- **Of Medicare's fee** compares the services of the last 12 full months at the plan's prices now with the same services at
  Medicare's published fee for the state each was seen in. Drugs, skin substitutes and radiation are in tables of their
  own and never in that percent. It needs at least half of the plan's services money to have a price.
- **A year at this comparison** is what those same services would allow at the other price, less what they allow at the plan's prices
  now (one paid at last year's price counts at this year's). Codes where the plan pays more are taken off, and no code is counted past your own charge for it. It is a measure of last year's
  services, not a promise about next year's. With fewer than 12 months on file it is the money of those months, and says so.
- **Of your other insurers** is the middle of what your other insurers of the same kind pay for the code, where at least three have
  a price for it.
- **Since last year** compares a price only with one read the same way.
- **Who is paid what, and where** opens when you press a price. It has a row for each clinician and a column for each office, with what most
  of those payments were allowed. What is under the plan's price is marked, with the item where one is open. A payment is held to the price
  of its own days: where the plan's price moved and a clinician has no payment since, to the one before. Second procedures of the day, paid
  at about half, are left out. Where a clinician has no others, the amount stands there and is not marked.

**The meeting sheet** has two halves, each with a print button of its own. "To hand over" holds your prices with that insurer beside
Medicare's fee, this year's and next year's: no other insurer, no clinician, no price under 20 payments or 11 patients. It can also
be downloaded as a CSV file, or made by Ask as a Word or PDF file. "For you only" names the codes worth the most, what 100, 110 and 120 percent of Medicare's fee would
bring, and the codes where the plan already pays more. Nothing else on the page prints, since the rest can point at a clinician or
at a few patients.

**What the remittances cannot tell.** The name of a network, unless the plan's own name says it. Whether a clinician is in it: they only
show signs of it ("Clinicians not set up", below). What your contract says: these are the prices the insurer paid. Add the contract, and
each payment is checked against the prices it agreed to ("Your contracts", below).

**Where it agrees with the other pages.** "Raise the rates" on Bigger wins, "Every insurer against Medicare" on Contracts and Ask
read the same figures, added up by insurer. "Average paid by payer and code" averages every payment under a payer's name, so it can
differ from a plan's price. The Providers tab counts by the day of the visit and this page by the month of the payment, so their totals
differ.

**When it is made.** By every analysis, on the server, right after the lists are saved. It can never hold up or spoil an analysis:
if it cannot be made, the last good figures stay and the page says of which day they are, and why (docs/TROUBLESHOOTING.md). Where
only the price changes, the clinicians' signs or the surgery center's figures cannot be made, that page says so and the rest is right.

### Your contracts, on the Insurers tab

A remittance shows what an insurer paid. It does not show what the insurer agreed to pay. Once the prices of a contract are on file,
RemitWatch checks each payment against them, and the pages say how many were as agreed and how much the others were short. This takes the
owner's password and is on the server's site only.

**What you need.** The contract's fee schedule: the list of billing codes with the fee for each. If you do not have it, ask the insurer
for it as a spreadsheet, or look in its provider portal. Some contracts have no list and say "110% of Medicare" instead. That works too,
without a file.

**What the file has to look like.** A CSV, an Excel file (.xlsx), or a PDF whose text you can mark and copy. It has one row for each
code, a column with the code and a column with the fee. This example is invented:

| Code | Modifier | Description | Office fee | Facility fee |
|---|---|---|---|---|
| 99213 | | Office visit | 100.00 | 75.00 |
| 88305 | 26 | Pathology, the reading | 40.00 | 40.00 |
| 88305 | TC | Pathology, the technical part | 30.00 | |

- The modifier column is needed only where a fee is for the reading alone (26) or the technical part alone (TC). A row with another
  modifier is left out.
- One code in a row. A row for several codes, such as 99202-99205, is left out.
- Only the rows of your own contract. Where a column says whom a fee is for, the rows for a PA or NP, another specialty, one state or one plan
  are left out, and so are fees whose last day is before the others'. The percent for PAs and NPs is typed on the page.
- One fee column is enough where the fee is the same everywhere.
- Other columns can stay: a description, your charges, Medicare's fee, units. They are not used. But where one more column holds amounts and
  its heading does not say what they are, or two could be the fee, the page takes no fee and asks you which column it is. The rates of last
  year beside this year's are such a case.
- Amounts are whole dollars, or have a point before the cents: 72.50, not 72,50. A drug's fee under a dollar can have parts of a cent, as
  0.144: they are kept, though the pages show whole cents.
- Each fee is for one unit of the code. A row that says that its fee is for several units is left out.
- A file can hold several tables, one below the other or side by side, each with headings of its own. Where a title over the fees names one
  place alone ("Non-Facility Fee Schedule"), or other plans than another title does, the page asks before it takes them.
- At most 10 MB and 50,000 rows. Give only the pages or the sheet with the fees when it is larger.
- A PDF of scanned pages, an old Excel file (.xls) and a file with a password cannot be read. The page says which it is and what to do.
- Leave out anything about a patient. The file itself is not kept: only its codes, its fees and its name are.

**To add one:**

1. Open Insurers and press "Your contracts", then "Add a contract". On a plan's own page, "Add its contract" does the same and has the
   plan filled in.
2. **Whom it is for.** Pick the insurer. Its commercial plans and its Medicare Advantage plans are two choices. Then say which of
   its plans: every one, those of one price list, or one plan. The plans of a price list are paid the same prices. Leave it at every plan
   unless the contract names one.
3. **Its dates.** Type the first day its prices count, and the last day if it has one. Only payments for services on those days are
   checked.
4. **Its prices.** Choose one of three:
   - "A file of fees": press "Choose a file".
   - "Fees pasted as text": one fee a line, the code first, as in `99213, 100.00` or `88305, 26, 40.00`. A table copied from a page or a
     spreadsheet works too. Type a fee over a thousand without its comma, as in `17311, 1050.00`.
   - "A percent of Medicare's fee": type 110 for 110%. Choose "The year of each service" when the contract follows Medicare's fees as they
     change each January, or one year when it names one. Press "Add codes with a percent of their own" for codes that have another
     percent, such as `11102-11107, 88305`. When your contract goes by a year that is not in the list, add its fees as a file instead.
5. **PAs and NPs.** Type the percent of these fees that a PA or NP is paid. 85 stands there, as Medicare pays them. Type 100 where your
   contract pays them the full fee.
6. Press "Read it". Nothing is saved yet. The page shows which column it took for what, the first fees, and every row it left out with
   the reason. Hold a few fees against the paper. Where a column was taken for the wrong thing, choose the right one beside it, and the
   file is read again. (A percent of Medicare's fee has nothing to read: go on to step 8.)
7. Read the line that says how many of the codes these plans paid have a fee here. Fewer than half can mean that this is not the whole
   list, or that it is another insurer's.
8. Press "Save as a draft". A draft changes nothing on any page. Its own page opens and shows how it fits what was paid.
9. Read "How it fits what was paid". When most payments were as agreed, you have the right list. When most were another amount, the fees
   may be another plan's, or the dates may be wrong. Look at both before you go on.
10. Press "Use this contract", then "Yes, use it". From then on the pages compare with it.

**Where you see it.** The contract's own page lists its codes, the most money short first: its fee, what was usually allowed, how many
payments were under it and by how much. Press a plan's name there to see who was paid what, and to open the claims. A plan's page has
a line about its contract and a column with its fee: the one in force today, or the last one and until when. Where the payments on file
were held to an older fee, that one stands beside it ("the fee then was $90.00"). Drugs have a table of their own there. Where your
contract has a fee for one, its payments are checked too: they are in the percent and in what was short. On the list of insurers, choose
"Your contract" in "Compare with".

**What a check says.** Only payments at full price are checked: the insurer paying first, the first procedure of the day, no modifier that
changes the price. A payment is as agreed when it is within 1% of the fee, or of your own charge where you charge less than the fee,
because no insurer pays more than you charge. A payment for several units is held to that many fees, rounded to the cent once: 4 units at
$0.144 are $0.58. The map keeps what was allowed for one unit in whole cents, so for a drug under a dollar given in many units the
difference can be off by up to half a cent a unit. A PA or NP is held to their percent of the fee. Where the remittance does not say who gave the service, a payment is
short only when it is under the PA and NP fee too. It looks back 24 months at most.

**What it does not say:**

- "Short" means under the fee on file. Look at the paper first: the insurer may have sent new fees since, or the contract may have a
  rule that a list of fees does not show.
- A second procedure of the day is usually paid at about half. So a payment for a procedure done beside another one of that day is counted
  beside the check ("3 more payments were for a procedure done beside another one that day"), never as short, when it is 47% to 53% of what
  the plan pays for the code, of the contract's fee, or of your own charge where that is lower than the fee. There is one exception. Where
  the plan pays that amount for the procedure alone too, it is the plan's whole price, and those payments are short. A procedure the insurer
  refused is no other one of that day, nor is the surgery center's own bill for the room. Two of one procedure on one line are paid that way
  too, one in full and the other at about half. They are counted there as well.
- A contract says nothing of a code it has no fee for. "Codes it has no fee for" lists them, and says of each whether another contract in
  use has a fee. Only of the codes that none has is a fee missing.
- What was paid over a fee is shown apart. It is never taken off what was short.
- The check makes no item on the Worklist and changes none. The Worklist goes by what the insurer usually pays, so a payment can be under
  the contract and on no list.

**What to do with short payments.** Check the fee on the paper, and that the visit was inside the contract's dates. Open one or two of the
claims. Many payments of one code that are short by the same amount are one question for the insurer, not many appeals: ask it to put
the contract's fee on its file and to work those claims again, and give it the code, the fee, the dates and the number of claims. Do it
soon: the time to dispute a payment runs from its remittance (section 8).

**When a contract ends or its prices change.** Do not remove the old one. Open it, press "It ends on..." and save its last day. Then add the
new one with its first day. Each payment is then checked against the contract of its own day. "Remove" is for one added by mistake: no
page compares with it after that. To correct a fee, add the whole list again as a new contract, remove the wrong one, and then press "Use
this contract" on the new one. Where the page says that a contract was put in use, or given another last day, "since you opened it", a
colleague did that meanwhile and your press did nothing: look at the contract again.

**When two contracts cover the same plans.** The one for one plan counts first, then the one for a price list, then the one for every
plan of the insurer. A code that the first has no fee for goes to the next. The other contract says how many payments it has a fee for are
checked against the first, and names it: those payments are in the first one's figures. Two for the very same plans cannot both be in use
on one day: the page names the one that is, and asks you to give it a last day first.

### Price changes and new plans, on the Insurers tab

A price is what the insurer allowed for one unit of a code. Press "Price changes and new plans" over the list. The page lists each price
that moved in the last 12 months: before and after, the change beside what Medicare's own fee did, since which month of service, on how many
payments since, and what a year of those services comes to at the new price less the old one. The plans of one price list that moved
together are one row. The page has five parts:

- **Paid less than before**, the largest change in dollars first.
- **Paid more than before.**
- **Moved as Medicare's fee did**: by about the same percent as Medicare's fee from one year to the next. The new price is what
  Medicare's change makes of the old one, to a cent or a quarter of Medicare's own change. Nothing to do.
- **Drugs, skin substitutes and radiation**, apart: drugs and skin substitutes are priced by the product.
- **New plans** (below).

**What counts as a change.** At least 5 payments at full price on each side of a day, at least 60% of each side at one amount, the two
amounts more than 1% apart, and no more than one payment in 10 on the wrong side. Under 20 payments since, the row asks "few: a change, or a
mistake?": look at the payments first. The remittances show that the amount changed. They do not show why, so the page never says that the
insurer changed your contract.

**What is no change:**

- Two prices paid side by side all year, for two products or two clinicians.
- Two prices where one is half of the other (45 to 55%), or about half (40 to 60%) on payments that are mostly for a procedure done beside
  another one that day. A second procedure of the day is paid so, and that says nothing of the price.
  Such payments are left out. Only where 3 or 4 payments on a side are at one full price do second procedures paid half of it make up the 5.
- A new price that only clinicians who were never paid the one before get: a new clinician can have a price of their own. Where those who were
  paid the price before have 3 payments since or more, and at least 60% of theirs are at the new price, it is a change, however many payments
  the new clinicians have. For a drug, a test or radiation, whose price is as a rule the same whoever bills it, a new clinician's payments do
  say that the price changed.
- A new price that others are paid while those who were paid the one before still get another: they have 3 payments since or more, and at least
  60% of theirs are not at the new price, whatever the service. The plan pays two clinicians two prices. Last year's price is then not shown
  beside the new one. Press the price to see who is paid what.
- The first payments a plan ever made for a code, where its price list's price had moved before them: nothing says that it was ever paid the
  old price. A plan with few payments since goes by its price list, unless most of those few are still at the old price.

**When a price went down:**

1. Open the code at that plan, press its price, and then a figure. Look at the payments before and after the month.
2. Look for a notice of new prices from the insurer, in the mail and in its portal.
3. Without a notice, ask the insurer which fee schedule it pays you by, and since when. If that is wrong, ask it to correct it and to work
   the claims since that day again. Where the row says "the worklist asks for the difference", the short payments are items on the
   Worklist: work those there.
4. With a notice, the lower price is a question for the contract. The page says what a year of it costs you.

**When a price went up.** Nothing is wrong. Check that your own charge for the code is still above the new amount, so that it does not hold
the payment down: no insurer pays more than you charge.

**The alerts.** "Rate cut", "Rate rise" and "New plan" on the Alerts tab (section 5) tell you without opening this page. An alert about a
price reads all of a payer's payments together, by the day it paid: 12 or more in the last 60 days against 30 or more in the 180 days
before, at least half of each at one amount, and $250 a year or more for all its codes. An amount that was already common before is not
told as a new price. This page reads plan by plan, by the day of the visit. So either can show a change that
the other does not, and the two can name different months. "Seen at the plans" in an alert means that this page shows the same new price at
those plans, first paid for a visit at most 120 days before the alert's first payment. "Plans of this payer" means that no plan shows it
here: look at the payments before you ask.

**New plans.** A plan is new when its first payment came in the last three months, the file goes back 12 months or more, and it has 11
patients or more. It may be a plan you know under a new name: where most of its patients were with another plan of the same insurer before,
the page names that plan. Look at a patient's insurance card to see whose plan it is, and give it a name of your own (below). Then see
whether it pays your clinicians, and whether its prices are those of the contract you have with that insurer.

### Clinicians not set up with a plan, on the Insurers tab

A plan that has a clinician wrong on its list refuses their claims until someone calls. The page finds two signs of it in the
remittances. In the first, the plan paid nothing for a service and gave a reason that is about the clinician or about its network. In the
second, patients pay 40% or more of the allowed amount on most of a clinician's services with a plan, and with your other clinicians they do
not: the plan may count that clinician as outside its network.

Each sign says what the plan said and what to ask on the call:

| What the plan said, with its codes | What to do |
|---|---|
| The clinician was not approved to be paid that day, or is not eligible (B7, 185, N570) | Ask whether the clinician is on its list for this office, and since which day. If the day is wrong, ask it to correct the day and to work the claims again. |
| It does not have the clinician under your practice (N198) | Ask since which day it has them there. If it does not, ask what it needs to add them, and to work the claims again. |
| It could not match the provider number, or the clinician's name or number is missing or wrong on the claim (208, N290, N289, N291, N521) | Ask which NPI it has for the clinician and which for your practice. Compare both with your claims. Have the wrong one corrected, and ask it to work the claims again. |
| The clinician's specialty code (taxonomy) is missing or wrong on the claim (N288) | Ask which specialty codes it has for the clinician and for your practice. Compare both with your claims, correct the wrong one, and send the claims again. |
| The price agreed with the clinician has ended, or is not on its file (147) | Ask whether your contract's prices are on file for this clinician, and from which day. If not, ask it to add them and to work the claims again. |
| It does not pay this type of clinician or this specialty for the service (170, 172, 8, N95) | Ask under which type and specialty it has them. If that is wrong, have it corrected. If it is right, the plan does not pay them for this service. |
| The service was not given by a clinician of its network, or by the patient's primary care clinician (242) | Ask whether the clinician is in its network at this office, and since which day. |
| Its contract does not pay this service (256) | Ask which contract it has them under, and whether these services are in it. |
| The clinician has to be enrolled with the state's Medicaid program first (N767) | Ask the program whether they are enrolled, and since which day. If not, enroll them from the earliest day it allows, then send the claims again. |
| Nothing was refused, but patients pay a larger part than with your other clinicians | Ask how it has the clinician on its list for this office. |

Where the plan says beside one of these that your practice's own specialty code (N255) or its NPI (N257) is missing or wrong, the sign tells that
too: it can be the whole trouble, and you can put it right yourself. Said alone it is no sign of a clinician.

The signs stand in four groups:

- **Still happening.** Nothing since says that all of it was put right. Call.
- **Other services are paid, these are still refused.** The plan has paid the clinician in full since, but it refused these services 3
  times or more and has not paid all of them since. Ask about these services.
- **Long ago, and nothing paid since to tell.** Ask when you have the plan on the phone for something else.
- **Looks settled.** Nothing to do, unless services are still unpaid. Then ask the plan to correct the first day it has for the clinician,
  and to work those claims again.

Before you call, press the last button of the sign ("See the 4 services"). Each service says where it stands: an item to work now, one that
waits for an answer, put right later, paid by another insurer since, or on no list. What another insurer has paid since is not counted as
unpaid any more. So nobody works a claim twice. The page changes nothing on the Worklist: work the
claims from there, and write the call on the item.

Only the plan can say whether a clinician is on its list, and since when. The page counts what it left out, and why: a refusal about a
referral, the place or the lab's certificate is not about the clinician, and a plan with fewer than 11 patients is not named. Nor is it about
one clinician where a plan refuses a service for its contract or the type of clinician (256, 170, 172, 8, N95), says so to two or more of
yours, and has paid it to none of them. That is the plan's own rule for everybody: a question for the contract. A plan that has never paid
any of you for anything is different: it may have the whole practice wrong, so its refusals stay on the page.

### The surgery center, on the Insurers tab

**What it rests on.** EMA's Production report, and nothing else. The insurers pay the center's own bills to another payee, so its
remittances do not come to RemitWatch. The figures are as new as the newest Production report. When it is more than 14 days old, the page
says so: upload a new one (the Upload page says how to pull it).

**What it shows.** What each insurer allowed the center for one unit of each code, beside Medicare's published fee for a surgery center,
and how that fee changes next year. A dollar figure with a plus or a minus sign is a difference: how much more, or less, the year's services
would have been allowed at Medicare's fee. It is not what they would come to in all. Then what EMA shows open on the center's bills: by year,
by insurer, by age and by EMA's own claim status. A balance on a void claim, or on another bill of a service that is counted once, is not in
those figures: the page says beside them how much it is.

A code that was paid only beside a larger procedure of the same day has no percent: an insurer can cut the smaller one, so its full price is
not known.

**What to do with it.** The first box names, of the insurers named on the page that you can negotiate with, the one furthest under
Medicare's fee. Its percent and its dollars are of the same services: every one that can be compared, those it pays over the fee too. That is
for the next contract talk: none of it can be appealed. Work what is open in EMA, not here: it makes no item on the Worklist. Part of it can be paid
already, because patients paid for the same code and day and EMA's report does not say for which bill. The page says how much.

**What it cannot say.** Why a bill was denied, or why a balance is still open: the reasons are on the center's remittances. What the
center's contracts say. Anything about a service nobody has paid. A bill that EMA does not mark as the center's, and that stands beside no
surgeon's bill, is not on the page. To have the reasons too, the center's 835 files have to come to RemitWatch: into the Dropbox folder it
reads, or from a TriZetto login of the center's own. Ask whoever set up your remittance files.

### Your own name for a plan

Many plans have no name on a remittance, only a number or a code. The pages then show a short label with a # in it. When you know whose
plan it is, give it a name:

1. Open the plan on the Insurers tab and press "Give it your own name".
2. Type the name, up to 60 letters, digits and ordinary signs, without a #. Press Save.

To find out whose plan it is, open one of its codes, press a price and open one of the claims. The patient's insurance card names the
plan. Do not use a patient's name.

Your name then stands first on these pages and in Ask, with the kind of plan beside it. It stays through every analysis. It is never on the
sheet for an insurer. To take it away, press "Change your name for it", empty the box and save. A row that adds up several small plans
cannot have a name. When somebody else named the plan while you were typing, nothing is saved: the page shows that name and keeps yours in
the box. Press Save again if yours is to stand in its place.

### Average paid by payer and code

These are the figures of the old Rates tab: what each payer allows for one unit of each code and what you collect, the patients' part
included. It is a page of Insurers now, and the old address still opens it. Everyone signed in can read it, without the owner's password, on
both sites. It stands under the password's box when Insurers is locked.

It averages every payment under a payer's name, in one row for each kind of plan (PPO, HMO, Medicare Advantage and the rest). Use it for
"what do we get for this code from this payer". Use a plan's own page for what one plan pays, and before you talk to an insurer.

### The Calculator tab (owner only)

Opens with the owner's password, like Providers. Pick the Mohs surgeon, general dermatologist or APP average, or one clinician. "Plan 2027" is the default: the waterfall shows the collections now at the current year's rates, what Medicare's 2027 amounts and rules take from the same schedule, what your schedule changes, and what corrected contracts add. Move the levers under "The schedule"; the clinical outcomes (stages, closures, visit levels, lesions per patient) are under "How cases go" and are not targets. Under Contracts, choose how a contract is corrected and tick payers to see them renegotiated. "What a target takes" turns a yearly figure into what a clinic day has to bring in and how much more of each volume lever closes the gap.

The other views: Strategy lab (tick strategies; each line shows its collections, costs, visits and minutes; "Work the open appeals" counts only what can still be asked for, never an item done, accepted or expired; staging closures and bringing biopsies back are what-ifs marked as audit exposure, shown apart and never in a plan's headline), Practice figures (enter minutes, costs and pay plans and press Save; anything left empty is shown as not entered), Provider sheet (one clinician, not a role average; a pay target; printable). Pay and the Provider sheet count only the clinician's own production: radiation, drugs and pathology from their referrals never count toward a pay target, and the sheet's recipes are patient volume only (visits, new patients, clinic days, weeks, Mohs cases).

The ASC card (Strategy lab) starts from where each surgeon closes today. Enter the practice's share of the ASC's facility fee (100% if the practice owns all of it) and, when known, the ASC's cost per case; until then the card shows the owned and not-owned views side by side and the plan counts the lower one. Mohs is never moved to the ASC. 'Kentucky closures to the Newburgh ASC' is off (0%) until a share is set; it is a 'check first' option: the setting must follow each patient's needs, and the practice should confirm the ASC safe-harbor tests with counsel before scaling it. The Coding exposure panel on the Calculator view shows each clinician's Medicare rate of visits billed with modifier 57 or 25 beside Mohs and biopsies; a high modifier-57 rate is a reason for an internal coding review.

The ASC final rule view is about the practice as a whole (the clinician picked above does not change it). It takes every case the surgeons billed at the ASC in the window (a closure after a Mohs the same day, or an excision with its repair, on a claim with the ASC's place of service), a year at that pace, and prices the ASC's facility fee at Medicare's October 2026 rates and at the CY 2027 final rule, wage-adjusted for Warrick County. Medicare is priced exactly, with Medicare's own payment after the 2% sequestration and the patients' coinsurance shown apart. The ASC's own remittances are not in the feed, so each other kind of payer is taken at a share of Medicare's ASC rate that starts at what that kind pays the surgeons against Medicare for the same procedures: type the ASC contract's real share where you know it, and untick "Follows Medicare's yearly rates" for a contract with fixed prices (Medicaid and other payers start unticked). Enter the practice's share of the ASC to see the practice's part. The same cases' surgeon fees for Medicare and Medicare Advantage are shown beside them (the 2027 physician fee schedule). A Medicare Advantage plan unticked on the Calculator ("moves with Medicare in 2027") keeps its 2026 surgeon fees. On a copy of the figures built before the provider tables kept the ASC's cases, the view says so and prices nothing until the next rebuild (Sync and analyse now). Below is the ASC rate calculator: pick a state and county, type codes, the start of a code or a range. The rates are CMS's own, as CMS posted them on November 10, 2026, worked out as ASCA's calculator works them out. Skin substitute supplies (indicator S2) are not wage-adjusted, as CMS pays them. Settings on this view last for the visit; the lab's ASC card is where they are saved.

Each year, when CMS posts the final rule's ASC addenda (usually November), or posts them again with corrections, refresh the tables from CMS's own files: the rule year's Addenda AA, BB, DD1 and FF, the latest quarter's AA and BB for the year before (from CMS's ASC payment rates addenda page), and the rule year's ASC wage index county-to-CBSA crosswalk. Run `python scripts/build_ascfs.py --cms <rule year>=AA.csv,BB.csv --cms <year before>=AA.csv,BB.csv --counties <crosswalk.csv> --dd1 <DD1.csv> --ff <FF.csv> --released <the day CMS posted them, YYYY-MM-DD>`. The script compares what it wrote with CMS's files, code by code and county by county, and changes nothing if one differs. ASCA's workbook can be given with `--asca` as well; it is checked the same way (its version 77 was behind CMS's November 10, 2026 update by 68 codes and 5 counties). It rewrites `remitwatch/ascfs.py` and `remitwatch/cms/`. Run the tests, commit, push. The physician fee schedule for the same year comes from `scripts/build_mpfs.py`.

Practice figures and scenarios are stored only when an owner password is set (`REMITWATCH_OWNER_PASSWORD`); without one, those two routes refuse. A save carries the version it read: if another window saved in between, the page reads the figures again, applies its own change on top and says so, so neither window's work is lost. If the figures cannot be read, Save stays off until they are read again.

## 5. Alerts

After each cycle the last four weeks of payments are compared with the six months before them, per payer:

| alert | meaning |
|---|---|
| Ramping up | a payer is downcoding, bundling, denying or underpaying at twice its own recent rate or more, and the jump is too large to be chance |
| Climbing | the slow version: the last three months against the year before, for a rise too gradual to double in four weeks |
| Started again | a payer that was quiet for the whole six months is doing it again |
| New behavior | a payer and signal combination never seen before |
| One provider singled out | a payer downcodes one provider's level 4 and 5 visits far more often than everyone else's |
| Rate cut | a payer's usual allowed amount for one or more codes went down by more than 2%, in the last 60 days of payments against the 180 days before them. On the server it names up to three of the plans. "Price changes and new plans" (section 4) says what to do |
| Rate rise | the same, the other way. For information: check that your own charge is still above the new amount |
| New plan | a plan with 11 patients or more paid you for the first time in the last three months. For information, on the server's site only. "Price changes and new plans" (section 4) says what to do |
| New reason code | a payer started using an adjustment reason it never used |
| Deadlines | open appealable money reaching its filing deadline within 30 days |
| Feed stopped | no new remittances |
| Remittances missing | a payer goes on paying, and the remittances of some of its days or weeks never came. Section 4, "Every dollar on your remittances", says what to do |
| Every dollar | the money nobody is working grew by $500 and 5 percent or more since the week before, or an account of the check does not close to the cent. The button opens the panel on Results |

When a release changes what the rules list, nothing changed at the payer. Since Dec 22, 2026 payments 3 to 5 percent or $1 to $2 short, and cuts called "bundled" inside a paid line, are listed too. The first two alerts count them only once every payment they compare arrived after those rules began; until then they count the short payments both versions list. Items closed as paid that new rules open again are not counted as payments taken back. In the first week under new rules, the alert on money written off with no decision says that part of its rise can be money counted for the first time.

New alerts go to `REPORT_TO` by email and to `ALERT_WEBHOOK_URL` if set (Slack and Teams incoming webhooks both accept the format). An alert stays active until the pattern stops, then clears itself. If the pattern returns, it is raised and sent again. Acknowledge an alert in the Alerts tab to mark it as seen.

What is marked "info" is on the Alerts tab and in the weekly email, and no email goes out for it alone: a rate rise, a new plan, and a rate cut in January at a payer that goes by Medicare's fees. A rate cut, a rate rise and a new plan are each told once. When such an alert ends and the same change comes back, it stands as you left it. Only another change makes it new.

**Big change in one run.** When one analysis run adds or removes far more open items or dollars than a run normally does, whatever the reason (one wrong file is enough), a red banner sits at the top of every page, on both sites, and every alert email leads with it. It says how many open items and dollars there were before and after, by category, and how many files of each kind were read since the run before; it gives the alarm levels too (they were set from the practice's own history, above the largest change a normal day or week of remittances makes). What to do: before working new items, open the Data tab and check the files read since the time the banner gives. If one is wrong, tell the practice owner and do not work the new items yet. The banner stays for seven days after the run, even when the next runs are quiet, unless someone presses "I checked the files: acknowledge". After a release that changed the rules it is amber, not red: a release re-checks every claim once. When no file was read between the two runs, the new rules made the whole change: the banner says that there is nothing to check, folds its numbers under "What changed", and "Close this note" takes it off every page. It only warns: nothing is held or changed. Status changes people make themselves between two runs are not counted as the run's.

## 6. Appeal packets from the visit note

### Connecting ModMed EMA

With EMA connected, the visit note behind an appeal is read straight from EMA instead of being found and uploaded by hand: "Get the note from EMA and build the packet" in an item's drawer, and "Build packets from EMA (next 10)" on the Worklist when "Appeal with the visit note" is chosen (it works through the open items still inside their windows, soonest first, about a minute each). It reads only: nothing is written to EMA. It uses ModMed's ONC-certified FHIR API, which ModMed offers at no charge.

1. Make the app's key on any computer with the code: `python -m remitwatch.cli modmed-key`. Put the private key it prints in the host's settings as `MODMED_PRIVATE_KEY` (all of it, BEGIN and END lines included; line breaks may be written as `\n`) and redeploy.
2. Register the app with ModMed at portal.api.modmed.com as a Bulk FHIR (backend) application. Give ModMed the public key printed with the private one, or, where the form asks for a JWKS URL, `https://<the site>/.well-known/jwks.json`. Note the client ID ModMed gives the app.
3. In EMA: Admin, Manage Bulk FHIR, add that client ID. This is the practice's consent.
4. Set `MODMED_CLIENT_ID` and redeploy. On `/setup`, press "Test the ModMed connection": every step (key, discovery, sign-in, server, search) says what works.

How a note is found. The patient first: EMA's own patient ID on the claim's EMA rows, then the medical record number the payer echoed, and only when those find nobody, the patients with the claim's name. A note goes into an appeal by itself only when exactly one patient is identified by two of the claim's identifiers that agree: EMA's patient ID or the record number, together with the full name (family name and first name). A name alone, or a name and a date, never sends a note: two patients can share a name and a visit day. Such a match waits in the item for a person to confirm it. The member ID is not used to identify a patient: a payer can give one ID to a whole family, and the 835 has no birth date, so it cannot tell a parent from a child of the same name. Then the note: that patient's signed, current notes for the date of service (tied to a visit that day, or dated that day). More than one: the rendering clinician's (by NPI), then a progress note before other kinds, else a person picks. Drafts and notes entered in error are never used. Where ModMed lets the app export but not search, the same lookups run over a Bulk FHIR export (set `MODMED_GROUP_ID` if ModMed gives a group to export from).

When a person has to choose, the item lists the notes to pick from, grouped as Patient 1 and Patient 2 when more than one patient fits the claim. With names shown each group gives the patient's name, birth date and EMA IDs, and which of the claim's identifiers agree with that patient. With names off and two patients fitting, there is nothing to pick: the item says to attach the note by hand. A later note that names no visit, a document that is not a visit note, or a file that does not read is marked "check first: may not be this visit's note". A packet says what identified the patient ("patient identified by EMA patient ID and name", or "the note chosen by a person").

If ModMed's registration differs: `MODMED_CLIENT_SECRET` and `MODMED_API_KEY` for a client-secret app; `MODMED_FHIR_BASE`, `MODMED_TOKEN_URL`, `MODMED_SCOPE`, `MODMED_AUDIENCE` and `MODMED_KEY_ID` where ModMed names other values. On the server, `sudo docker compose exec app python -m remitwatch.cli prepare-appeals --limit 25` does what the Worklist button does: the EMA queue when ModMed is connected, otherwise the notes uploaded by hand.


Open a finding and use "Build the appeal from the visit note". Attach the note (PDF, Word or text) or paste it. The result is one PDF: the letter, the documentation review with word-for-word quotes, the remittance evidence and the note. It can be downloaded or emailed to an address in `APPEAL_EMAIL_DOMAINS`.

The review is done by Claude through the Anthropic API when `ANTHROPIC_API_KEY` is set. The practice's business associate agreement with Anthropic is signed (November 2026) and covers it.

1. `REMITWATCH_NOTE_SCRUB=1` (the default) removes names, member and claim numbers known from the remittance, dates, phone numbers and similar patterns from the note text before it is sent, so less leaves the site than it needs to.
2. Scanned PDFs have no text layer to clean. Set `REMITWATCH_NOTE_SEND_SCANS=1` to have them reviewed as they are.

Without a key the packet is still built, with the template letter and the note attached.

The review is written to be honest. When the note does not support the level billed it says so, recommends against the appeal, and none of its arguments go into the letter. This live call was not exercised during the build because no API key was available; the request shape follows the SDK documentation and is covered by a test with a stand-in client. Check the first few packets by hand.

### Until ModMed's API is approved: EMA by hand (the Upload page, on the server)

While ModMed's approval of the Bulk FHIR app and the synapSYS application is pending, the practice brings EMA's side in by
hand. On the server, open **Upload from EMA** at the top of the dashboard (`https://<the site>/upload`; the same login).
The page has its own guide; in short:

1. **Every Monday, five reports from EMA.** The page lists each with its filters, its columns and the day it last came:
   - **A/R report:** no filter at all, insurance and patient balances, all 22 columns.
   - **Production (collections) report:** by Posted Date, the last five weeks, all 39 columns. On the first Monday of each
     month also by Service Date, this year and last year, one file for each year: only that export shows work done on a claim
     with nothing new posted ("When nothing came back", above).
   - **Encounter & Charge Lines** in the full layout (Service Date, Patient ID, Bill ID, Bill Creation Date, Claim ID, Bill
     Item Identifier, CPT/Product, Modifiers, Units, Charges, Insurance Payments, Activity Type, Primary Provider, Payer,
     Location), the last five weeks by posting date, else the last six weeks by date of service.
   - **ERA & Payment Line Adjustments** (Claim ID, CPT, Service Date, Reason Code, RARC Code, Adjustment Status and Subtype,
     Adjustments, Payments, Transaction Date), the same weeks.
   - **Claim & Claim Status** with the Patient ID column added, the same weeks.

   Drop the files on the page (several at once, or a .zip), or save them to the Dropbox folder. Excel and CSV both work;
   Production is best as CSV.
2. **Visit notes, as items need them:** the page lists the open items that rest on the visit note ("Visit notes appeals are
   waiting for"). For each, open the patient's visit in EMA on that date of service and save the signed note as a PDF;
   drop the PDFs on the page together. Each is matched to its visit by the patient's name and the date of service it
   states (a scanned page has no text: use the row's Attach note button). A note that also states the EMA Patient ID (or
   the record number) goes into the appeal by itself; one that matches only by name and date waits for a person (confirm
   it in the item, or use Attach note). Then the appeal goes as it would with a note from EMA's API: "Use the note
   uploaded from EMA" in the item, "Build packets from the uploaded notes" on the Worklist, or Appeal everything
   appealable.
3. **When remittances stop coming:** tell the owner. Files that are new in TriZetto are downloaded the usual way. For one it
   shows as archived or already downloaded, the TriZetto administrator asks TriZetto in writing (the portal's Contact Us)
   for a copy that goes to the practice or to the RemitWatch login, not to ModMed (`docs/TRIZETTO_REQUEST.md`, point 4).
   Nobody downloads such a file again: that can send it to ModMed a second time. ERA files the practice already has can be dropped on the page.

What happens: each export and remittance file is kept in the upload folder beside the store (`/data/uploads`) and read by
the next cycle (it starts within about a minute of an upload) with the same loader as a file from Dropbox; the worklist
follows when that cycle's analysis finishes. Each upload says what was in the file, what was new, what RemitWatch had
already, and what it left out and why (the report's title lines, a totals line, a row repeated exactly, columns it does
not use, columns it needs that are missing). Uploading the same file again changes nothing. A spreadsheet that is none of
the five reports is refused with the reason, and not kept. One upload can be up to 240 MB, each of the three weekly exports
up to 60 MB (export a shorter date range for a larger one), a visit note up to 15 MB. A note is kept
the same way and becomes one more place the appeal's note lookup searches, ahead of EMA's API, with the same matching
rules (How a note is found, above). Taking a note back (the wrong file, or the wrong visit): a packet already built from
it stays with its item for the record, but it is not faxed from then on; the next appeal builds it again from the note in
its place. An export or a remittance file never leaves the server. A visit note leaves it only inside the appeal packet
built from it (faxed to the payer, or emailed where the practice allows it) and for the note review. Uploads are a
server's: on the Vercel site the page says so, and the exports keep going to the Dropbox folder.

### Faxing appeals

With a fax line connected, an appeal goes to the payer in one click and is chased until the claim is paid or decided.

**One click.** On any list (the Worklist, a claim page), tick the items, or the box at the top of the list for all of them, and press **Appeal by fax**. Or press **Appeal everything appealable** at the top of the Worklist (or the Faxes page): every open item an appeal letter settles (the visit note, the coding rules, or the payer's own rate), inside its filing window and not faxed yet. A Left out line names every such item it does not send, with why (paid, waiting, settled in EMA, likely paid, a follow-up due, check first and the rest), each opening its panel. For each item the site:

1. reads the visit note from EMA where the appeal rests on it (a medical necessity or level denial, a bundled visit, a bundled procedure);
2. has Claude review the note and write the paragraphs that justify the claim, quoting the note;
3. writes the letter (the practice's details, the patient, the member and claim numbers, the reason codes, the rule or the rate), puts a cover sheet with no patient named on it in front, and the note and the remittance evidence behind;
4. faxes it to the payer's appeal number and marks the item Sent.

An item that cannot go is held, with why:

- no fax number saved for the payer yet (type it in the box that appears; the held items go as soon as it is saved);
- the payer group holds many insurers, each with its own fax line (the Medicare supplement carriers, the administrators of
  self-funded plans, and Medicare, Medicaid or a payer the site does not name otherwise): build the packet in the item and fax
  it to that insurer by hand;
- the visit note needs a person to pick it or attach it: more than one note that day, only the name agrees with the claim, two patients fit, or the only document is a later note (How a note is found, above); or no signed note yet;
- Claude's review says the note does not support it (it is then counted in Suggested templates on Bigger wins), or says to correct the claim and send it again instead;
- Claude's review has doubts: it says to appeal only with caution, or finds the note supports the code billed only in part or not at all, or supports a lower code. Such a letter would tell the payer the practice concedes it, so it is never faxed by itself: open the packet, and send it by hand only if a person decides it should go;
- Claude's paragraphs quote words the note does not have, or the quotes could not be checked: open the packet and check it against the note;
- the remittance does not say the payer changed the code (the higher level is inferred from the charge, or from EMA's charge): check in EMA that the higher code went out, then press "It went out as billed: fax it";
- the remittances are more than two weeks behind (No appeal on old data, above): "Still unpaid in EMA: fax it anyway";
- the letter still has blanks, the practice's details are missing, or this site is not the one that sends faxes.

Items fixed in EMA and sent again as a claim, and items a person has to decide, are never faxed. Nor is an item the lists
call "Follow up" or "Check first" ever faxed in bulk, even from a list drawn before the newest analysis: its panel says
what to do first. A person's own fax from an item's panel goes by the appeal the item is about, whatever the lists call it
now: an appeal whose every fax failed is offered "Send the appeal again" once its follow-up came due too. An item whose
panel says to check it first offers no fax there, even on a site whose newest analysis ran before that rule. Once a person presses "Checked: still unpaid, fax it", the fax goes: the send reads the item's state only for a later window's kind (an item open only under a later corrected-claim limit or window to dispute), never for its check first.

**Setting up the line (once).** The service is SRFax (srfax.com): HIPAA plans, a business associate agreement for healthcare accounts, sending and receiving by an API. Sign up for a plan with a fax number, sign its business associate agreement, then set in the host's settings and redeploy:

| Setting | What |
|---|---|
| `SRFAX_ACCESS_ID` | the SRFax account number |
| `SRFAX_ACCESS_PWD` | the SRFax account password |
| `SRFAX_CALLER_ID` | the fax number SRFax gives the account. Letters give it as the practice's fax, so payers fax their answers to it and the site reads them |
| `SRFAX_SENDER_EMAIL` | the address SRFax sends its own delivery notices to |

Also set every `PRACTICE_` detail (name, address, tax ID, group NPI, phone, email): no letter is faxed with a bracketed blank in it. On `/setup`, press "Test the fax line".

**One site sends.** `REMITWATCH_FAX_SENDER` names the site that faxes: `server` (the default, also when it is not set) or `serverless` (the Vercel site); `none` pauses faxing. The SRFax settings may be on both sites: only the one named sends, and the other shows the Faxes page and opens the faxes that came in. `/setup` says which site sends, and marks a value that names no site as a fault. With the practice's server running, leave the setting out on both sites: the server sends. A Vercel preview build of another branch never sends, whatever its settings say.

**Payer fax numbers.** Each payer's appeal fax number is typed once, on the Faxes page or in the box that appears when an item is held for it, from the payer's provider manual, its appeal form or one of its letters. A second-level number can be saved too (Medicare's second level is a different contractor, so for Medicare it must be: without one, Medicare's second-level follow-ups wait; other payers' go to the appeal number). The site faxes only to numbers a person saved: a fax with a patient's record sent to a wrong number is a breach. So:

- Adding or changing a number takes the owner's password, where one is set (`REMITWATCH_OWNER_PASSWORD`). The page reads the number back before it is saved.
- Who saved each number and when is kept, with the number it replaced (the history shows on the Faxes page).
- A number that replaced another is used by retries and follow-ups only once someone confirms it (Confirm, on the Faxes page). A first appeal pressed by a person uses it at once.
- An item whose last fax at a level went to another number waits for a person, who sends it in one click ("Send it to ..." under For a person).
- A group that holds many insurers keeps no number. One company's line must not get another company's appeals, so the
  Faxes page says to fax those by hand, and their letters back are matched by a person.
- A payer that files nothing faxed at a level is never faxed at that level, whoever presses the button (`fax.NO_FAX`).
  CGS, Kentucky's Medicare contractor, files no faxed redetermination: a faxed one is not filed and the 120-day window
  keeps running (CGS's reopening and redetermination job aid, revised December 16, 2025). So a first-level appeal for
  Medicare KY, its follow-ups and its retries are held, saying to file it on myCGS or by mail, and the Faxes page says "File
  them on myCGS or by mail." in place of its appeal number. The rule is matched without regard to case, on the payer group
  and on the payer's own name on the remittance. If CGS upholds the appeal, the reconsideration goes to the Medicare review
  contractor C2C, which takes faxes: RemitWatch sends it by itself only for an appeal it faxed, so for one filed on myCGS
  a person sends that too.

**What happens next, by itself.** On the server every cycle (hourly) does this after the analysis; on the Vercel site, when it is the one that sends, a daily call at 15:43 UTC does. No cron is needed. `sudo docker compose exec app python -m remitwatch.cli fax-cycle` does the same by hand. Fax runs never overlap: one that finds another going skips it (`fax-cycle` then exits 1).

- It checks each fax still going out. A fax the payer's line did not take (busy, no answer) is sent again, three tries in all, to the number saved for it now; after that the Faxes page asks a person to check the number. A send cut off midway (a deploy, a crash) is checked against SRFax's list of sent faxes before anything is sent again; when SRFax cannot say, the Faxes page shows it as not settled and a person says whether it went out. An appeal found to have gone out that way marks its item Sent, so its follow-ups start, unless a person changed the item meanwhile.
- It reads each fax that came in with Claude (what it is, the decision, claim and member numbers, the patient, dates, procedure codes, any deadline). A fax is tied to an item by itself only when it names the claim, and only when it came from a number known for that payer. It names the claim by the practice's claim ID, the payer's claim number, the member ID with the date of service, or the bill (the claim ID's first nine characters) with the patient's family name. A payer can give one member ID to a whole family, so the member ID ties nothing when the fax gives another patient's name, when it fits more than one patient's items, or when the fax names another claim. A known number is one saved for the payer, or one a person tied a fax from before. A letter that names procedure codes answers those lines; one that names none answers every item of the claim. Anything else is listed on the Faxes page as "Needs a person to match", with the items it may answer: open the item it answers and use "Tie a fax that came in to this item", which can also say what the fax decides. A fax Claude could not read is read again, three tries in all. A line goes into the item's history.
- It sends the follow-ups that are due. No decision after the payer's time to answer (60 days for Medicare and Medicare Advantage, 30 for commercial plans) gets a second request, then another every week. A denial upheld goes to the payer's next level, with its decision attached, to the second-level number. A request for records gets the packet again, and the payer's time to decide starts again from it. An approval not paid within 30 days gets a payment request, then weekly. Twelve unanswered requests at one level, twelve payment requests, a second level upheld, or a follow-up the payer's line never took (three tries) go to a person (a call, a complaint to the Department of Insurance, an independent review, the number checked). While the remittances are more than two weeks behind, the run does not send second requests or payment requests: the Faxes page lists them for a person, who checks EMA or the payer's portal and, if the claim is still unpaid, presses "Still unpaid in EMA: send it". Every follow-up waits while the practice's details have a blank. A payment closes the item and ends the follow-ups.

The Faxes page shows all of it: the follow-ups due (with a button to send them now), the payer numbers, what came in and what went out, each with its PDF. On the server, `sudo docker compose exec app python -m remitwatch.cli send-appeals` does what Appeal everything appealable does.

**Suggested templates.** Each note Claude's review found short is kept, by code: what the note lacked and what to document next time. Bigger wins lists them, with what the note for that kind of service must carry; "Write the EMA template" has Claude turn them into the fields an EMA template should make required, the prompt each field gives the clinician, and the line the clinician signs. Only the code, the payers and the gaps go to Claude for that, nothing about a patient. Which clinicians' notes fell short is shown only where the Providers tab would show it.

## Who is working (the name on each change)

Each person picks a name once per computer (the card at the foot of the sidebar; a first name is enough). The name is
kept with what they do, in the item's history, and shows as "by <name>" on Work, in the item's panel, in its history and
in the team lines on Results. It is a label, not a sign-in: nothing checks it, anyone signed in can type any name (a
colleague's too), and it gives no right. The owner's actions still need the owner's password, whatever name is chosen.
Scripts may send the name in the `X-RemitWatch-Person` header (URI-encoded). Names are never written to a log, a run
manifest or a diagnostic bundle (the scrubber in remitwatch/runlog.py masks them, one-word names too).

## 7. Daily and weekly routine

Every day (whoever works the claims):
1. Open the site. It opens on Today. If a yellow "Before you start" line is at the top, the numbers are behind (usually no new remittance files): tell the billing lead, then carry on.
2. Start with Most likely to win at the top of Today: press Start and work the items in order (the likeliest wins first; a red "Closes in N days" marks one whose window closes within a week). A row with a red box (SKIN SUB, 77600 RADIATION, RADIATION, BILL THE PATIENT) is seldom worth the time: press its Let go or Billed the patient once it is dealt with, or Hide flagged to keep them out of the way. Then work the plan from the top. Step 1 is always what closes within seven days. Press its button: the Worklist opens with exactly those items, soonest first, flagged items last.
3. Open an item. The box at the top says what happened, what to do, what you need and the date. Do it in EMA or the payer's portal, then press "Mark sent and open the next". Use "Started" for something you began and will finish later, "Let go" for something not worth pursuing, and "Lost" when the payer upholds its decision. A claim the payer never answered, or one rejected before it reached the payer, is let go or marked lost one at a time, with a note saying why. Paid is set by itself when a later remittance pays.
   Every reason an insurer files under the patient's group (PR) is read from one table (remitwatch/on_patient.py; 1 Jan 2027). Some are the patient's own part of a price (deductible, coinsurance, copay, a limit of the plan's price): they are no refusal. Some are a fault of the claim (a code, a modifier, missing information, sent too late, a duplicate): the patient owes nothing for them, so the item is worked with the insurer, as it would be under the practice's group (CO). Every other one is a refusal and is listed, a reason the table does not name too, under its number. An insurer that answered after another one that pays first (a supplement after Medicare, say) makes no item of its own here: the first one's answer is the one to work, and what Medicare put on the practice never becomes the patient's by the supplement's word.
   Where EMA holds another company's plan as the patient's second insurer and no answer of it is on file, a refusal of these first asks for that plan's answer: "Send the claim to X, with Y's remittance", or, once a claim file shows it was sent, wait for the usual time of its answer and then ask it. The patient is billed only once it has answered. Medicare supplements are left out: they pay nothing where Medicare has not.
   A service the payer put on the patient (no referral on file, a routine service or one the plan excludes) says "Bill the patient $X": the amount the payer put on the patient, never more than the charge less what any payer paid, never more than what the next payer (a supplement, a Medicaid plan) left on the patient when it answered after, less what EMA shows the patient already paid. When one payer refused the service and another payer allowed it, all of it on the patient's deductible, coinsurance or copay, the bill is what that other payer left: the step names that payer, the amount and which of the three it is. No payer's deadline closes it. When EMA has no line for the service and no Production report covers its date of service, it says "Can't check" with the amount instead: check the patient's account in EMA before billing. When EMA shows the patient paid it, or the line closed with the patient's payment and what was taken off the patient's balance, it is done by itself. It is on the list only while EMA still holds the money on the insurance side (the owner's order of 8 Dec 2026). Before it is listed, RemitWatch reads what EMA's reports hold, and each of these takes it off the list by itself, with EMA's rows as proof: an insurance payment after the denial that left nothing open, with nothing written off beside it; EMA's newest A/R holding the balance on the patient's own account (the patient was billed in EMA, and EMA's statements collect it; when another payer paid part since, what is left is enough); EMA's line closed, shown so by a Production report from after the payer's answer, and its newest A/R holding nothing for the service; the patient's share written off in EMA. EMA's A/R names no claim on a patient's row, so RemitWatch ties the row to the line by the patient EMA names, the date and the code, and only when they point to one patient: two patients with the same name seen the same day for the same code stay listed. A write-off a person posted is that person's decision and goes on the owner's report of staff write-offs. One EMA's posting rule made the day it posted a remittance is nobody's decision: it is counted every week with the money given up without a decision, and to collect it someone reverses the write-off in EMA and bills the patient (the next analysis lists it again if the money is back on the insurance side). Where EMA's A/R holds the money on a payer's claim, the next step says so, with the claim's status: move it to the patient's responsibility, then bill. Where EMA's reports cannot tell (no A/R of a date after the payer's answer), the item is listed as before. Bill the patient in EMA, then press "Billed the patient": the item waits for the patient's payment and closes by itself when EMA shows it; if nothing is paid 60 days later it comes back to send another statement. Or press "Done" to close it yourself (it counts as done by you, nothing recovered). For a missing referral, a retroactive referral and a corrected claim are offered too. A Medicaid plan's member is never billed for a missing referral, whether the plan says none is on file (PR-288) or that its network or primary care office gave none (PR-243): the item asks for the retroactive referral and the corrected claim (its hint, "Who should pay ... What to fix", says so too and never offers a bill), and is worth what the plan pays for the service once the referral is on the claim (its own rate, where one is on file), not the charge it put on the member (the judge's reads of 11 Dec 2026). A Medicaid plan's own rate is read from its own lines only: five clean lines or more make a rate when more than half of them are at one amount, and fewer that agree (at least two at one amount, more than half of them) count as its own too, and where the year's own few lines do not agree, or there are none, the nearest other year's that agree. When five or more of the year's own lines agree on no amount (a fee change in the middle of the year, say), the item is worth their middle, as the plan's other denials are: never the charge, which is far above anything the plan paid. One to four of the year's own lines that do not agree size nothing: the plan's usual rate of the year before or after sizes the item, else another year's agreeing amounts, else the middle of five or more lines of the year before or after, and with none of these it keeps the charge (the review of 14 Dec 2026). Ask, asked about the item, says which of the plan's lines its amount is read from. This holds only for what a Medicaid plan put on the patient (these items). Every other item, a Medicaid plan's other denials among them, is sized by the middle of the year's own lines before another year's amounts. One of them is a line the plan paid or priced with its answer that the clinician's contracted rate is not on file (CO-147). It is read from the plan's own lines only, and keeps that order. When three or more of the year's own lines do not agree, its size is not known: their middle comes first, and lines that do not agree size nothing for a Medicaid plan. When the year has only one or two such lines, or none, the nearest other year's agreeing amounts size it, else the middle of five or more lines of the year before or after. The plan often paid such a line, at a rate without the contract, so the item is the gap between that figure and what the plan allowed: another year's amounts can call a paid line short there (the review of 14 Dec 2026). Another plan's amounts and Medicare's fee schedule never size these items or that line. A CO-147 line the plan denied in full is a credentialing denial: it is sized by the middle of the year's own lines, like the plan's other denials.
   A payer's answer that the patient had no coverage on the date of service (PR-26 not started, PR-27 ended, PR-200 lapsed) is not Work now (the owner's decision of 7 Dec 2026): nothing can be recovered from a payer, and EMA bills the patient as any patient balance. The item is "Done" by itself, with the payer's answer as its proof; it counts as settled in the self-audit and as moved to the patient on the Results tab. The one exception: when EMA holds another plan, of another company, as the claim's primary payer, or as its second payer with no answer on file, the item stays listed to send the claim to that plan. The same holds for a payer that says the patient is not its member (PR-31) or that another plan has to get the claim first (PR-109).
   A claim the practice cancelled itself (a void, frequency 8 in the claim file) is finished only where EMA charges the service no more, or another claim for the same patient, day, code and part took its place (remitwatch/cancelled.py; 1 Jan 2027). Where EMA still charges it and nothing was billed in its place, its refusal, or the payment the payer took back, stays on Work now: "Bill 88305 again as a new claim by <day>: you cancelled this claim on <day>, and nothing was billed in its place." It is dated by the payer's own limit for a new claim, for a cancelled claim can be neither corrected nor appealed. If it was cancelled on purpose, press Let it go. An EMA report less than two weeks newer than the cancellation, or claim files that do not name the patient, cannot show this, and the claim then counts as finished, as before.
   A payment a payer keeps back from a later check by an entry of its own (a provider-level WO that names the claim), with no reversal beside it, pays nothing any more. So where a service was paid whole, then billed again in its two parts (26 and TC) and both parts refused because the whole had been paid, the parts are owed again once that payment goes back: "Send 88305-26 again as a new claim by <day>" while the payer still takes one, else "Ask the payer to work it again".
   When a payer that denied a service as primary later pays it as secondary, what it paid counts as recovered. If it paid less than it owes in that role (its allowed amount, less what the other payers paid and the patient's share), the item stays listed for the rest, to ask that payer for.
   A payment after a denial closes it only when it settles it: what the payer that denied the service paid on its later answers has to reach half of what the service brings, or 80 percent of it with what those answers put on the patient's share. (The weekly self-audit asks for the same half, of the payer's usual payment. Where the payer priced the line on its denial below its usual payment, the item closes at half of that price, and the audit still counts what is left up to the usual one.) Short of that (a token $3.50 of a usual $90, or $40 of it), the denial stays in Work now for the rest, with the payment as its evidence and a hint that starts "Partly paid": check that answer first. No batch takes such an item. Where the paying line's own short payment is listed (an underpayment or a downcoding measured on it), or the paying line goes to a review of many claims (the payer's routine lower amount, one plan's, a clinician's own level, the payer's previous year's schedule), that item carries the rest and the denial closes on the payment, so the money is on one item. A review a person worked carries it the same way: the denial never comes back beside it, and money a person gave up (Lost, Let go) is never listed again. Another payer's payment as the payer that pays first (another payer group, the company's Medicaid or Medicare Advantage plan among them, or another name in a group of many payers) is that payer's answer at its own rate and closes the denial at any amount. Another payer's share as second payer (claim status 2, 3, 20 or 21, or reason 22 or 23 on its answer) never counts toward settling the denial while it is under half of the amount. With no usual rate for the code, any later payment closes the denial. The per-run check that no item to work was already paid after its denial and the weekly list precision count only money beyond the payment the item is already sized net of, and so do the item states for a visit's level denial.
   A second or third payer (claim status 2, 3, 20 or 21) that paid nothing, put nothing on the patient's share and gave a reason of its own (CO-16 on the coinsurance, for one) has denied the share: the item is listed at the patient's share the first payer's newest standing answer leaves, less what second payers paid of it by then, never at the payer's rate for the service, nor above the price the second payer put on its own line, and it is dated by the second payer's own window from its answer. Where the first payer put the whole service on the patient's deductible, that is the share. Where the second payer denied several lines of one code on one day (two lesions), each item is worth its own line's share, and together they are the service's: two lesions on the deductible, $120.00 each, are two items of $120.00. Where it paid one of the lines (or put it on the patient, or owed nothing on it) and denied the other, the denied one is listed at its own share: what came in on the line beside it is that line's. A later payment, or a later answer that puts a share on the patient, settles the one line whose share it is closest to, or both when it is closest to the two together. The other item stays. A first payer that takes its answer back after the denial and answers again leaves the denial standing: the item stays, at the share the new answer leaves, and says to send the newest EOB. When the first payer only paid something more and named no share there, the item stays at the older share and says to check first what is left of it. The service is read as a second payer never billed is: under the code billed, the code the first payer paid, or both, so one share is one item. With EMA's line of the service on file (the line EMA posted the first payer's payment on, where the claim map holds a conflict), what the patient paid and what another payer posted there come off, and EMA's balance caps it. Only money of the payers asked for the share closes it, once it reaches half of the share: the second payer's own payment, or another payer's after it. When the second payer pays part of the share and denies the rest again, the item closes for the part that came, however small, and the rest is an item of its own on that answer (paid $10.00 of $30.00 and denied $20.00 again: $20.00 on Work now). If it denies that rest once more, it is still one item. A part payment that denies nothing again (the rest is the payer's own price, or the patient's) is its whole answer, and closes the item. EMA's figures are read as they stood at the denial, so a payment EMA posted after it from a remittance closes the item as Paid, with that payment as its proof. So does the second payer's own check that only EMA shows, once it pays half of the share. Under half, such a check comes off the item ($10.00 of $30.00 leaves $20.00 on Work now, with the hint "Partly paid per EMA"). Another plan's check that only EMA shows comes off the same way, and from half of the share on, the item leaves the lists under that reason (second_share_paid_in_ema). When EMA posts the denial and takes the denied amount off its balance, the second payer still owes the share: the item stays and says "EMA wrote it off the day it posted", as a first payer's denial does. When a person takes it off later under the second payer's name, the item says so, and it is that person's decision (taken off as contractual, it waits for a look first). What the first payer pays (its answer sent again, more money, a payment under another bill of the patient, a check only EMA shows, its part of the insurance money in EMA's weekly charge export) is its own part of the service and never closes the item. Nothing is listed for a Medicaid second payer beside a payment of the first payer's (it pays the share only up to its own rate, and its member is never billed; a bill the first payer put wholly on the patient is Medicaid's to pay, so its refusal of one is listed at its own price), an answer that only applies the first payer's adjudication (OA-23), puts the share on the patient or pays it, a first payer that left $1 or less or denied the service (its denial is the service's item), a share second payers paid half of or more, a share the patient paid, one EMA closed under another payer's name or none, or a service whose second payer a person billed from its "second payer never billed" item (that item works the answer). Where no remittance on file answered the service as first payer and EMA alone shows the first payer's payment (a paper check), the share is EMA's balance after that payment, at most what the first payer's allowed amount leaves and at most what this answer denied, and the item says to get the first payer's EOB first. Where EMA holds no allowed amount and no write-down from the first payer, and this answer names no smaller amount, the item says that its amount is the most it can be and to check first.
   A next payer's refusal is read the same way when its claim status does not say that it answered second (since 23 Dec 2026). Three kinds were on no list before: a whole claim it refused (claim status 4), though another payer had paid every service on it or had put it on the patient while it paid the rest; a service it refused as a duplicate (CO-18, or CO-151 with M86) on an answer given as if it came first, though it was another payer that had paid; and a refused G2211, whatever the claim status. Each service is an item of its own, worth its share, and the claim gets no second item for the same money. A service that the first payer refused too stays that payer's item. A payer that had paid the service itself refused only a copy of its own answer: no item. An item of the whole claim that a person already works stays as it is. A refusal that comes after their work on it is an item of its own, so that it is seen. Medicaid's refusals are left out, as above.
   A line the payer answered under another code than the one billed and paid nothing on, with no restatement (B13) of its own, is its own denial when another line of its claim carries a B13: a B13 on another service restates that service, never this one. With a charge of $20 or more and nothing on the patient's share, it is listed at the payer's rate for the code it answered, with the billed code kept on the item (CO-16 on a visit beside a restated biopsy is a denial for missing information). A visit the payer paid on an earlier answer of the bill closes as paid before, that payment its proof. These stay with the payer's restatement, which is not appealable piece by piece: the B13 line itself, a piece under $20, a line paid something or put on the patient's share, a duplicate's reason (B13 or 18) on the line or its claim, and a piece of the visit's own restatement (a B13 on another line of the same date under its billed or its answered code).
   A payment the payer took back answers nothing. A whole-charge CO-45 after a payment the payer took back in full is listed as the payer's denial, with the takeback named on it, and worked inside the takeback's window; a CO-45 dated before the takeback is a piece of the payer's restatement of the payment and is answered elsewhere, as before. A $0 answer after the takeback that says only that another payer adjudicated the service (OA-23, on the line or its claim), with no other payer's answer on file, nothing on the patient's share and no item of its own, is not the payer answering again: the takeback stays listed, the reversal its proof. A standing payment, the patient's share, a second payer's payment or another payer's answer on file is an answer, as before, and so is a payment the ledger never held (claim status 20).
   An add-on denied because its main procedure was not paid (CO-B15 or CO-107, for example 17003 beside 17000) is worked with its own main procedure only, as CPT pairs them (`ADD_ON_PRIMARIES` in `remitwatch/codes.py`), on the add-on's bill and date. Another paid line of the visit is never its main procedure: another procedure on the claim, or a pathology reading on another bill, does not make the payer pay the add-on. If the main procedure was paid (a payment still standing), ask the payer to reprocess the add-on now. If it was denied, work that denial first, together with the add-on, as one request: a request for the add-on alone is denied again, and if the main procedure's denial stands, both are let go. If the main procedure's denial is off the list or already being worked, if neither is on the claim, or if the add-on has no main procedure on record, the item says what to check first. A main procedure the payer answered on the claim with nothing paid and no denial reason (only the contract's write-down of its charge) is on the claim: the step says to ask the payer why it paid nothing for it, and to let the add-on go too if that stands, never to send a corrected claim adding it.
   The care of a surgery's wound refused inside that surgery's follow-up period (a hematoma or an infection drained, 10140 and 10180; a wound closed again, 12020, 12021 and 13160) is work, whatever the payer's reason (since 2 Jan 2027). Until then the app closed it as part of the surgery's fee, though the practice had sent every one of six such refusals again with a modifier, and every one was paid. The page names the surgery and its day, and the two notes decide: 78 if the patient went back to the operating or procedure room for the complication, 58 if it was planned at that surgery or went further than it, 79 if it had nothing to do with it, and if none fits, let it go.
   A refusal that says the clinician could not be paid for the service that day (CO-B7) is read beside what the payer paid the same clinician. Where it paid them for three other services or more within a month of that day, and no remark names an enrollment, the page does not send credentialing after a record that is in order: it says how many services those were and asks the payer why it refused this one, and to work it again (for Medicare Part B, a reopening, or a redetermination where that day comes first). Medicare paid 87 of 96 such refusals later, 12 of them by itself within a month. Without that proof the page asks credentialing first, as before.
   A procedure denied as inside another surgery's global period (CO-97 with M144, pre- and post-operative care in the surgery's payment, or N525), billed without modifier 79 while another line of the same claim and day was billed with 79 and paid, lacks only the 79: the paid line shows the visit's procedures were unrelated to the earlier surgery. A line billed with 58 or 78 is never read so: it says itself how it relates to that surgery, and it stays an appeal argued as billed, by the appeal's own date (for Medicare, the redetermination's), as below. The line lacking only the 79 is listed as a modifier to fix ("Fix and resubmit"), never as a bundled procedure to appeal. For Medicare Part B the step asks for a reopening (a clerical error, within a year of the remittance) to add 79, naming the paid line, and if the reopening is refused, a redetermination with the operative note by its own date. Its steps also say where the 20 percent coinsurance goes once Medicare pays: to the supplement Medicare crossed the claim over to (check that it arrives), to the secondary payer EMA names, or else to the patient's secondary payer if there is one, or the patient. A patient Medicare's remittance marks as a Qualified Medicare Beneficiary (remark N781, N782 or N783 on the claim's lines) is never billed it: the step says to bill it to the patient's Medicaid. For other payers it is a corrected claim adding 79, let go if the note shows the line was part of the earlier surgery's own care; past the plan's corrected-claim limit, inside its window to dispute, the dispute asks for the line with 79 added, never as billed. No bulk appeal takes it. A global-period denial with no such paid line stays an appeal. Where the remark is N525, or M144 with an earlier surgery on file whose global period covers the date, its argument is modifier 79, never that the codes are separately reportable. Its packet's letter argues the same, with the operative note: the line was unrelated to the earlier surgery (named where it is on file), so it takes 79, in place of a 59 or X modifier the claim carried, or as billed where the line already carries 79. A line already billed with 79 is never told to add it: its step asks for the operative note showing it was unrelated, and says a corrected claim (a reopening for Medicare) can only point the unrelated problem's own diagnosis to it, or put 58 in place of 79. A procedure inside the earlier surgery's global period that was not unrelated to it can still be paid outside that surgery's payment: one staged or planned at that surgery, or more extensive than it (a wider re-excision for margins), takes 58, and a return to the operating or procedure room for a complication of that surgery takes 78, where the payer pays that. Every step and "What to do" of a global-period denial names them beside 79; only that surgery's own care is let go. For Medicare Part B a line already billed with 79 is worked by a redetermination: its item box and the export say "File a redetermination with the operative note", and, where the note shows the line was staged or planned at that surgery, a reopening to put 58 in place of 79; a plan's line keeps its appeal. A procedure inside another surgery's global period, or bundled into a same-day procedure, is listed as "Appeal on the coding rules", which says what it needs: the operative or procedure note for the date of service, from EMA, which its letter attaches (the letter cites the coding rule). It never says "Nothing extra". A line already billed with 58 or 78 says itself how it relates to that surgery, so it is argued as billed, with the operative note: its letter, its step, the note review and "What to do" ask the payer to reprocess it as billed, and never say it was unrelated or that 79 was left off the claim. 79 takes its place only where the note shows the line was unrelated. A 78 the payer does not pay, or a complication treated without a return to the operating or procedure room, is let go. Past the window to appeal, its corrected claim can change only that modifier or the diagnosis pointed to it: as billed, a corrected claim changes nothing. For a line billed with none of 79, 58 and 78, the letter asks for 79: where the note shows 58 or 78, change the letter or send a corrected claim. The letter never says no NCCI edit bundles the codes, nor a separate lesion, site or session. The note review is asked the same question, and the item's and the export's "What to do" say it too. M144 with no such surgery on file is read as a procedure bundled into a surgery of the same day (payers use M144 for that too): its argument is a separate lesion or site, and the step says 79 is right instead if an earlier surgery not on file covers the date. The payer's earlier payment of the same code on a day whose surgery's global period covers this date (that surgery's own payment) is never cited as the payer paying the code.
   A cast or strapping code (CPT 29000 to 29799, such as a compression wrap) denied CO-96 with N180 (not the criteria of the category it was billed under) on a claim whose same-day surgery the payer paid is the payer's coding rule for a strap applied with a surgery, not a benefit the plan excludes. It is listed as a procedure bundled into that surgery ("Appeal on the coding rules"), never as a benefits check: dispute it with the operative note showing a separate service, send a corrected claim with XS (or 59) only where the note shows a distinct site, let it go if it was part of the surgery's own care, and never bill the patient (the denial is the practice's, group CO). The visit's other open items are named beside it, to work together. A strap with no paid surgery that day, a CO-96 with another remark or none, and any other code keep the benefits check.
   A Medicare denial where another payer paid the coinsurance on the service (a supplement, often with claim status 1 and reason 23: a prior payer settled the rest) is worth Medicare's 80 percent of the usual amount, while no payment of Medicare's own stands on the service. Medicare's own payment counts under any of its payer ids: then the denial keeps the full usual amount, and what Medicare paid is measured against it. Where only the supplement's share came after the denial, the item says "Check first": Medicare probably paid on a remittance that is not on file, so look that payment up before appealing. A payment from the other payer of half of Medicare's 80 percent or more (from $36 on a visit whose usual amount is $90) is not read as the coinsurance: that much is not the patient's 20 percent, and the remittances cannot tell how much of it Medicare still owes, so the denial keeps the full usual amount. While that payment is under half of the full amount ($45 there), it does not close the denial: the item stays in Work now at the full amount, "Check first", so look up Medicare's payment before appealing. So the item's size steps from Medicare's 80 percent to the full amount where the other payer's payment reaches half of that 80 percent. At half of the full amount or more, the other payer's payment closes the denial, with all it brought recorded as recovered. Where Medicare paid part since, the supplement's share of the coinsurance never counts toward settling the denial, whatever claim status it came with: the item stays "Partly paid" for what Medicare's payment leaves.
   A code its payer almost never pays (5% or less of the lines it answered since 2025), or one whose payer's published rule was researched, opens with "Why (payer) does not pay (code)": what the remittances show (lines answered and paid by year, the payer's reasons and remarks, modifiers, place of service, the codes billed with it, how often it paid the claim's other services), what EMA's books show (one row per billed service, so a claim denied again and again counts once there: when EMA shows most of them paid, the payer pays once the claim is right), the payer's rule with its sources, and what the note or the claim must show. Several codes of one claim under the same rule get that rule once. These items stay on Work now: nothing is accepted by default. When the rule says "Not payable under the payer's published rule", no note changes it: check what the rule still allows (an approved authorization, a radiation service outside the surface radiation codes), and if nothing, the owner accepts the pattern on the write-off policy page (Accept takes every such item off Work now at the next run; they stay counted there, and Pursue brings them back) or a person lets the item go with the reason. A rule that changed on a date is two patterns there, one per period. The appeal packet's "Before you send it" list repeats the rule and what to show (it is never sent to the payer), and the note review is told the rule. The rules live in `remitwatch/data/payer_code_rules.json` (public facts about payers only, each source read twice); to add or correct one, change that file, and the next analysis uses it.
4. When step 1 is done, clear a batch: one kind of work for one payer (for example "Ask for the usual rate, Humana Medicare Advantage"), so one portal and one kind of letter cover the pile. An item's row names the same kind of work as its list and count: a denial only EMA shows (no remittance on file) is sorted as a whole claim's denial is, by what it needs (a corrected claim, or the kind of work its reason names). About a fifth of the items are worth less than $20 each and together a few percent of the money; the Worklist's amount filter hides them. An item whose amount reads "not known" has no usual rate to compare with and can be large, so it is never hidden.
   A denial's amount is what the payer would pay if it changed its answer, the same in the list and in the item. Where the payer's own answer put a price on the line (the charge less its contractual reduction, CO-45, and any multiple-procedure cut, CO-59, and the rest denied), that price is the most it is worth, whatever the payer usually pays for the code: a biopsy the payer priced at $95.40 and denied for authorization is worth $95.40. That holds for a payment the payer took back too: a service paid $560.00, taken back, then priced at $300.00 and denied is worth $300.00. The item's proof names the charge and each cut with its amount, so a person can check the price to the cent. Not where the payer priced the line without the contract (the clinician's contracted rate not on file, CO-147, or out of network, CO-242): once that is fixed, the payer pays the line at the contract rate, so it is worth the payer's usual rate, as any other denial is. Any other denial is worth the payer's usual rate for the code and the units billed. The payer's own lines of the year of the service come first. With five or more of them, the amount more than half of them share is its usual rate. Where no amount is on more than half (a fee change in the middle of the year, say), the denial is worth the middle of those lines (of an even number of lines, the lower of the two middle amounts): never the highest of them, and never another year's rate, which the payer allowed on none of them. With fewer than five, the payer's usual rate of the year before sizes the denial, else of the year after. Where it has none, the year's own few lines do: a few that agree, else the middle of three or more. After those comes Medicare's fee, for a plan that follows it, then the payer's own lines of another year, the nearest first (its amounts that agree, or the middle of five or more lines of the year before or after), and only then other payers' amounts. A PA's or NP's denial is worth what the payer pays a PA or NP: where the payer's other lines agree on no amount, the middle of its PA and NP lines for the code, else its usual share of the other lines' middle. A physician's denial takes a PA's or NP's amount only where the payer paid nobody else for the code, or where it paid a physician the same amount too (a payer that pays its PAs and NPs in full), and what it paid a PA or NP is never cut to that share again. A paid line needs more to be called short: it is listed as paid below the payer's usual rate only where a clear majority of its own year's lines (three of five, say) are at one amount. A line the payer answered under another code, or at a lower level than was billed, is sized the same two ways: allowed nothing, it is worth what a plain denial of the billed code is worth; allowed something, it is judged as a paid line. Those are the lines of the same plan: an employer plan or product the payer pays on a schedule of its own never sizes another plan's denial. Where the payer's usual rate rests on too few lines (fewer than 20), what it allowed the same patient for the same service (the same code and modifiers, the same plan and clinician, the same setting) on another visit within 60 days that year is the plan's price for that member then, and sizes the denial: a visit denied as bundled, allowed $58.35 on the patient's visit a week later, is worth $58.35. A visit in another setting is never that price (an office visit is not sized by a visit billed from a hospital department, which is paid less), and where the payer pays PAs and NPs by the office's state, neither is a visit at an office in the other state. A procedure denied beside one worth more that the payer paid the same day is the day's second procedure: worth the payer's share for a later procedure (Medicare's is half). That holds when Medicare split the claim in two (remark MA15) and paid the other procedure on the other part, as with a lesion billed twice, one line denied as the other's duplicate: reopened, the denied lesion is paid at half.
5. Follow-ups appear on Today as their own step once something sent more than 30 days ago is still unpaid, counted from the day it was sent to today. While the remittances are behind they still appear, with a line saying so: check EMA or the payer's portal before asking the payer again.
6. To look up one claim, type its claim ID (as EMA shows it; the start of it is enough) or the payer's claim number in "Find a claim" at the top. It opens every remittance the payers sent for that bill, oldest first, line by line with every adjustment and remark in words, whatever its status, plus the EMA rows; "Export every line" saves it as a spreadsheet. A claim no payer has answered opens too: whom it was sent to and when, what EMA shows, and its items. From an item, "See the whole claim" does the same. A denial EMA shows that no remittance on file explains carries no claim ID in EMA's own report; its row, its panel, its letter and the downloads show the one the claim file gives, where exactly one claim we sent has that patient, day, codes and charges.
7. The category tabs (Denials, Bundling & modifiers, Downcoding, Contracts & underpayment) show the same work by category. The red number on a tab is what closes there within 7 days. On each page the boxes at the top filter the list (closes in 7 days, window open, to decide, sent, window closed); a line under "What to do" lists one kind of work, and clicking it lists those items and the reasons behind them. "Start with what closes first" opens the first item. A click on the red number opens just those items. Fees & takebacks opens on the takebacks of the last 90 days, to check against the payer's letter; "Payment fees" lists each payer that took fees, and opening one gives its letter asking for direct deposit with no fee. Send it, then press "Mark asked".

Every week (practice administrator or owner, about 20 minutes): the Data tab's checklist (stale feed, missing remittance weeks, EMA exports that miss visits, filing windows not confirmed), then Bigger wins: payer rates against Medicare for the next contract talk, denial causes that keep coming back (each says who fixes it), fees set below what a payer allows, and payment fees.

The steps below describe the same work in more detail. The earlier Appeals queue is now the Worklist (its old address opens it), and the analysis pages are under More.

1. Alerts (under More, and the Alerts button at the top): read what changed. Acknowledge what you have seen.
2. Worklist: everything appealable or correctable, most likely to win first (the Order menu has the others, soonest deadline first among them), 20 at a time with "Show 20 more". Each row says who it is about. With `REMITWATCH_SHOW_PHI=1` that is the patient's name and member number, the search box finds a patient by name or member number, and clicking a name lists everything in the queue for that patient (the same name and member number; a patient with two insurers appears once for each, and the name search finds both). With it off (the default) the row shows initials, and the claim ID beside them is the Claim ID to search for in EMA. Every row shows its patient (the owner's decision of 7 Dec 2026: "we should be showing ALL of them"). A row with no remittance of its own takes the name from the first source that has one: a remittance of the same claim ID, then the 837 the practice sent for it (with the member ID it was billed under), then a remittance of another claim of the same EMA patient, then EMA's A/R report (by claim ID or EMA's claim link), and last, on the server, the 837 of the patient EMA's Production report keys the same way (name and birth date), for a line EMA's postings know only by its claim link. Payers spell one patient several ways: the newest spelling is shown when every spelling has the same surname (read with or without its apostrophe or space: O'TESTER and OTESTER) and the same first given name; a middle name only one record gives, an initial for the name it starts (E and ECHO), or a suffix only one record gives, changes nothing. Anything else may be two people and shows no name rather than guess: a parent and a child under one surname, a first name written two ways (ERIC and ERICA, BILL and WILLIAM), two different second given names (two sisters ALPHA BRAVO and ALPHA CHARLIE, middle initials E and F), a second surname added, two suffixes (JR and SR). A name found through EMA's Production report comes from another claim's 837, so the row shows the member ID EMA holds for its own claim, never that 837's. A row about no one claim says what it is about instead of a name: "Many claims" for a payer's pattern (the owner's contract questions, a routine rate), "Payment of <day>" for one payment (a vendor's fee, a remittance EMA has not posted, a takeback). "Name not on file" (names on) is a claim nothing RemitWatch has read names yet (no remittance, no 837, no A/R report): look the claim up in EMA by its number or date of service. Each site reads again, once, every 837 it still has a copy of (the server: its Dropbox mirror and the uploads; Vercel: Dropbox), to fill in the names of the 837s read before 7 Dec 2026. An 837 a site has no copy of (one pulled from TriZetto's folder, or on Vercel a first load's zip) keeps no name: on the server its claim takes the name of another 837 of the same patient (matched by name and birth date in coded form), else the other sources'. The A/R report's names come with its next export. Export CSV gives the same list for a spreadsheet, with the patient columns only when names are on.
3. Correctable errors (modifier 25 missing, 57 used on a 0 or 10 day global, missing modifier remarks): submit corrected claims from EMA, then mark the finding "appealed" so the later payment is credited to the fix. A visit billed with no modifier inside the same clinician's earlier surgery's global period, with no procedure that day, is a post-op visit: its step, its packet and its "What to do" say 24, only where the note shows a problem unrelated to that surgery, never 25 (Medicare Part B by a reopening); a post-op visit of that surgery is in its payment and is let go.
   A visit billed with 57 beside a 90-day surgery and denied as bundled is an appeal at the visit's rate, whatever came before it. Where the same clinician biopsied the patient on an earlier day in the 60 days before, or did Mohs surgery or another 90-day surgery after such a biopsy (the same series), the title and the step name that day: the note has to show that this visit decided the surgery, not the earlier one. If it shows only the planned surgery, Let go with the reason "pre-op visit inside the global period"; if it shows a separate problem, 25 fits, not 57. Until 30 Dec 2026 such a visit was closed at $0 as the surgery's pre-op care. A biopsy decides nothing by itself (the pathology report comes after it), and insurers later paid about half of these visits.
4. Appeals: open the finding, build the packet from the visit note, send it through the payer portal or fax, mark "appealed".
5. When a payer upholds its decision, mark "lost" with a short note. When a payment arrives the finding is closed as Paid automatically: on the same claim, on a corrected claim under a new bill number, or from another payer, for the same patient, date, code and units. The Status menu at the top shows what was resolved, and the finding says how. When the match is close but not certain (a different member number, a code that is often paid twice in a day such as a Mohs stage, fewer units, a payment made before the denial, the service processed to the patient's deductible, or a payment EMA shows but no remittance does), the finding stays open with a yellow note under its title, for example "Possibly paid on claim ...". Check that claim; if it paid this service, mark the finding Paid. When EMA posted that claim's check to the denied service itself, and the remittance on that check pays the same patient, date of service and code after the denial, exactly the amount EMA posted, the finding shows as Done on its own, with that remittance line and EMA's posting as its proof. If the payer allowed less there than its usual rate, the finding stays on Work now for what is left, with that payment as its evidence: ask the payer to pay that claim at its rate. A corrected claim sent under the patient's own member number is closed as Paid on the other claim instead (above), with what it paid recorded as recovered, whatever the payer's rate: when it paid less than that rate, set the finding back to To do and ask the payer for the rest. If the site closed something it should not have, set it back: once you change a finding the site closed, it stays as you set it. A payment the site finds on a finding you marked lost or dismissed shows as a yellow note and does not change your status. A payment the payer took back no longer counts. A payment only counts once its remittance is in the Dropbox folder (or the EMA exports are): when the newest remittance there is more than ten days old, every findings table says so, because anything paid since then still shows as open. For what is still unpaid today, the A/R report in EMA is the record; this site's value is the money A/R does not show (underpayments, downcodes, bundling, and denials that were written off).
6. Progress tab: dollars paid back by month on listed items (worked or not: Results counts what RemitWatch recovered), the
   share paid back by payer, and the downcoding rate per payer over time.

Underpayments (the list on the Contracts & underpayment tab) come in two kinds. A line paid below the payer's own usual rate for that code is its own finding: appeal it like any other. When the payer answered one service more than once, took nothing back, and the service is still short, there is one finding for it: it is on the newest answer, whose window is the open one, for what all the payer's answers together leave of the usual rate. The earlier answer's finding closes and names the newer one. A finding a person started, sent, or wrote a note on stays, and the newer one waits under it. When the newer payment is on a line that names no price (a supplement line), the first finding stays for what is left, and its time to dispute runs from that newer payment. An answer the payer made after another payer's (reason 22 or 23 on it, as a supplement paying its share with claim status 1 sends), where another payer answered the same service, is a second payer's share and is never called short, as an answer sent as secondary is not. A payer's own answer with reason 23 and no other payer's answer of the service on file is rated as any. So is one where the other payer's only answer paid nothing and said another payer pays first (reason 22), when that $0 answer's denial closes on this payment: the payment came after it and is half of what the denial is worth or more, or the denial has no amount to measure it by. Where that denial stays listed instead (the payment is under half of it, or came before it), the payment is a second payer's share and is not rated: the denial alone is listed, with its 'Check first' step where the payment came after it, so one service is never on two items that contradict each other. When the payer paid the same lower amount for the code on five or more lines and the remittances point to a reason (85 percent on PA or NP visits, half for a second procedure that day, mostly the Indiana office, one plan, or a rate change from a date), those lines are one SECOND_RATE finding with the claims listed and the reason. Check it against the contract, then ask the payer once about all of them. Each claim keeps its own filing deadline. A claim already past its due date when it is found is not added, as no one-off finding of it would be made. Nor is a visit whose rest others have paid since (another insurer, the patient, or the payer itself): it is closed on a finding of its own, with that payment as its proof, and the SECOND_RATE finding asks for the others only. The same goes for a clinician's rate review and a repricing request nobody has started. When fewer than five visits are left, each is a finding of its own. A review you started keeps its place: it asks for what is left, names the visits that were paid, and says so when there is nothing more to ask. The run counts these visits with their dollars (`review_visits_paid_up`). Visits left out because their price is not certain (below) still count toward the five: the payer uses the amount routinely, so the others are one question, not an appeal each. The finding's note says how many lines it leaves out, and why. The row shows the range of dates, and the finding says how many claims are still inside their windows and when the next one closes; start with the patterns where that date is close. Mark it in progress when you ask, and recovered or lost when the payer answers. When the payer pays more on every claim of a review you marked Started or Sent, the review closes as paid by itself, with what the payer added recorded as recovered and the newest of those payments (its claim and trace) as its proof; what is still short on a claim is listed on that payment's own item. When the payer instead takes back the payment of every claim of the review and pays no more on any of them than it first did, nothing was recovered and the review is not closed as paid: it stays as you marked it (Started, Sent, Lost or Let go), with a note saying so, and each takeback is worked on the claim's own item.

A short payment asks only for what nobody has paid. RemitWatch adds up everybody's money on the service: what this payer paid, what the next insurers paid, the copay the last of them left to the patient, and in EMA what insurance and the patient paid once the line is closed. A second plan with the same payer, as a couple can have, counts as a next insurer. When all of it comes to the usual amount, or within 3 percent or $1 of it, the finding closes and says who paid. When a part is still missing, the finding asks for that part and its words say who paid the rest. Two lines of one code on a claim (two specimens, say) are counted together, because no remittance says which of the two another insurer's payment is for: together they are held to twice the usual amount, and what is missing is asked for once. A procedure the payer cuts when it is one of several that day has a price of its own on each line, so there only the other insurers' and the patient's money is counted together.

Nothing under a dollar is on a list. Every item is held to $1 by what it asks for today, whatever kind it is: a drug charged $1.50 and refused whole is worth the payer's usual 90 cents, so it is no item. The run counts what it left out for this, with the cents (`under_a_dollar` and `under_a_dollar_cents` in meta ema:wiring), and one an earlier run listed leaves the list by that name. An item a person worked stays, whatever it asks for, and so does one whose amount nobody knows. A denied line of part of a dose is shown at the payer's price for one, and so is a count past 20 of anything but a drug or a skin substitute, so such a line stays too where everything it billed comes to $1.

Before a short payment is listed, RemitWatch checks whether the amount is simply that plan's own price. One insurer sells many plans, and some of them pay less: the federal employees' plan, an HMO, a high-performance network, an employer whose claims an administrator pays. It reads the other claims of the same plan for the same code. When three or more of them agree on the amount, the payment was right and nothing is listed. So it is when the plan has moved to a new price and all its newest payments sit at it, when the clinician is a PA or NP and the plan pays them 85 percent of a physician's price, and when the visit was billed from the surgery center or a hospital and the amount is the price for that place. When the plan has never paid the code before and its other codes do not follow the insurer's usual prices either, nobody knows its price: the payment is counted and not listed. The run counts all of these with their dollars (`short_at_plan_price`, `short_at_new_price`, `short_at_class_price`, `short_at_facility_price` and `short_no_plan_price` in the run's counts). When a plan with a lower price of its own paid less than that price, the item asks for the difference up to the plan's own price. On a line of several units it counts the units at that price too: "17003: allowed 1 of the 13 units billed at its plan's own $4.00 a unit (Cigna)". The page, the letter and the payer's form then name the plan's own price, never the insurer's usual one.

A procedure an insurer seldom pays in full has no usual price of its own: nearly every graft or large repair comes beside a Mohs surgery and is paid at half. Each Medicare Advantage plan prices all its codes as one share of Medicare's fee, though, so RemitWatch learns that share from the plan's other payments (Jan 1, 2027). It needs at least 10 payments for one service that hold the share to the cent, over at least 5 codes, and at least 60 percent of the plan's payments of that year, type of clinician and place. A procedure paid exactly half of that price is then judged like any other: right beside a dearer procedure of the same day, and short where it was the day's dearest, or its only one. The page and the letter say how the price was found: "this price is read from Medicare's fee: in 2026 it allowed 90% of that fee ...". Where the plan's own payments show a price for the code, that price counts and this one is not used.

A cut the insurer gives its own reason for is asked for by that reason (Jan 1, 2027). CO-210, a penalty because the authorization came late, is one: the item says so, its step is to send the authorization and the day it was asked for, and its letter does not argue about the fee schedule.

Three kinds of short payment say what went wrong. One was paid a round share of the charge, 35 percent say, which is what an insurer pays when its system finds no fee for a code. The item names the plan's fee and the last day the plan paid it. The other was paid the price for a hospital or surgery center although the claim is for the office. Check the place of service on the claim as sent: 11 is the office. The third was paid for 9.99 units where the claim billed more, 12 treated spots say: 9.99 is the most some claim systems hold on one line. It is not a limit of the plan. If the insurer has paid more units than that on one line before, the item says so: tell the insurer, because it shows the insurer can pay them. The item asks for the units left out.

A payment 3 to 5 percent under the payer's usual amount, or $1 to $2 under it, is listed only where that amount is certain to be its price. The claim's own plan (its group number or its contract class) can say otherwise: another bill of the plan was allowed the same lower amount, half or more of its bills of the code were not allowed the usual amount, or its other codes are a few percent lower too. Then the plan simply pays a little less, and the payment is not listed. The usual amount must also be the price of the visit's own day: the payer paid it for visits on both sides of that day, or on it, in the same year. A payer that raised or cut its price by a few percent paid the visits before or after the change right. Such a visit is judged again on each run, so it is listed once later payments show the price. The run counts what it leaves out these two ways, with its dollars (`small_short_plan_price` and `small_short_other_day` in the run's counts), and the weekly check names it in its note. A plan that pays 5 percent and $2 less on two codes or more has a price list of its own: its lines are held to its own amounts. Where it shows no price of its own for a code, what falls short of the payer's other plans is counted (`plan_price_unknown`) and not listed.

Medicare, its Advantage plans, supplements, TRICARE and the VA's community care pay by Medicare's fee schedule. Its fees change every January, and each office is paid its own state's fee. A line of these payers that was allowed the published Medicare fee of its own year and state is paid right, whatever the payer's other lines were allowed (the app holds the fees of 2025 to 2027 for Kentucky and Indiana). The same goes for the known cuts of that fee: 85 percent for a PA or NP, the payer's share for a second procedure, and Medicare's same-day 80 percent. So the first visits of a new year are not held to last year's fees. The run counts them with what they fall below the payer's usual amount by (`paid_medicare_fee`).

A line billed for several units (17003 for twelve lesions, say) is held to the payer's usual price for one unit times the units billed, never to more than the charge. When the payer allowed fewer units, the item says how many: "17003: allowed 10 of the 12 units billed at Anthem / BCBS's usual $5.00 a unit". Read the note first. It should show the units billed; if it shows only the ten, let the item go. The item also says the most units of the code the payer has paid on one line on file. When you billed more than that, ask whether the plan has a limit on units a day, and ask for it in writing. A line the payer put wholly on the patient's deductible, coinsurance or copay is read for this one thing as well (since 25 Dec 2026): when its amount is a count of fewer units than you billed, the item asks the payer to allow the rest. Any other gap on such a line is not listed, because the plan may simply pay that price, and only its fee schedule can say. On a line of several units the gap is counted with its dollars (`on_patient_price_only`). Some lines of several units are counted and not listed, because nothing shows they are short: a surgical code, whose second unit is cut by the multiple-procedure rule (`several_units_surgical`); a code the payer has never paid for more than one unit a day (`several_units_never_paid`; when the one unit it did pay is short, that unit is still an item); an amount a unit the payer uses again and again (`several_units_routine`); more than 20 units, or more than 13 of 17003, because 15 lesions or more are billed as 17004 (`several_units_past_count`); and the price the payer gives a PA or NP, or the claim's own plan or product (`several_units_np_rate`, `several_units_own_price`). The run's counts give the dollars of each.

Some insurers' remittances never name the clinician. A physician's visit paid at their lower price for PAs and NPs then looks like any other of their payments. RemitWatch reads who gave the service from the claim the practice sent. When it names a physician and the payer allowed the lower price, the visit is an item: "99213 allowed $68.00, the lower price for PAs and NPs, vs $80.00 for a physician". Check in EMA that a physician gave the service, then ask the payer to reprocess it: the claim as sent names one. If the payer has that clinician on file as a PA or NP, have that corrected first, or it pays the next claims the same way. When five or more of a code's visits by physicians are paid the lower price, the payer does it as a rule. That is one question about the contract, not a list of appeals, so the run counts them with their dollars (`physician_at_np_price_routine`).

A paid line with a part cut as "bundled" (reasons CO-97, CO-B10, CO-234 and CO-236) is an item of its own kind, "Paid in part, the rest cut as bundled with another service" (the owner's decision of 22 Dec 2026). On a remittance it reads like a normal write-down, and the line is paid, so nobody looks; it is money taken off the service. Most of the time the cut is exactly what the payer allowed another service of that patient that day, often on another bill: a visit that went out without modifier 25, or a pathology reading without 59 or XS. The item names that service, its claim and the modifier that was missing. The work is a decision: read the note. If the two were separate services, add the modifier (Medicare: a reopening on its portal or by phone, within a year of the remittance; other payers: a corrected claim) or, where the claims already carried it, dispute the cut with the note. If one was a part of the other, the cut is right: let the item go with the reason "part of the procedure". Where the pair is a visit billed with 57 and a surgery with a 90-day global period, the question is another one: was the surgery decided at that visit? If it was, the cut is owed; if the surgery was already planned before, let it go. Where the payer took several amounts off one line, the step names the service each amount is the price of, or gives the amounts to look for. Once the payer's limit for a corrected claim has passed, the step says so, and a missing modifier goes into the dispute instead. When the same amount was taken out of two services of the day, the item says so: the payer allowed it once, so it can come off once at most. Each bill of the day is read as the payer had it when it made the cut. Where the other service was answered again since with the modifier it lacked, the item stays, with the same year (Medicare) or corrected-claim limit, and asks for the claim of the cut line itself to be reopened or sent again. Where the payer has taken back what it paid for the other service since, nothing is left to bundle: the item asks for the cut with no note to read. A cut first found after the payer's window to dispute it is listed while a later request can still go in (Medicare reopens a claim for a year). One item asks for all that is missing on the line: where the payer's price before the cut was itself below its usual amount, by enough to be listed on its own, the item says both parts, and only the cut depends on the note. A cut under $1 or 3 percent is not asked for, and the line is then read like any other payment. A cut that leaves the line at the payer's usual amount, or at the half it pays a second procedure, is counted and not listed. So is a cut on a code the payer allows at that same amount most of the time, whatever it calls the rest, and a cut by a payer whose own payments do not show what it pays for the code: no other payer's amount sizes it. A visit with modifier 25 cut to half beside a minor procedure belongs to the owner's one question about that payer's halved visits, whichever reason the half is under. The Results tab says how many payments since January 2025 had such a cut, how much was cut in all, and how much of it left the payment below the payer's usual amount.

A line paid short once on a claim whose other line is in such a finding is not appealed on its own when something shows the payer priced it on that lower schedule too: it is paid the same share of its own rate as the finding's code, its code is paid the same amount on the finding's other claims, or the claim, like the finding's claims, is missing the sequestration (CO-253) the payer takes on its standard claims. The finding says which. A line whose code the payer paid in full on the finding's other claims, at an amount and share of its own, stays an appeal of its own. Such a line becomes a finding of its own code for the owner, beside the claim's finding, with its own dollars and window. Its title and its step name the claim's finding, and the claim's finding names it, so the owner asks the payer once about every line of those claims. A finding at 85 percent of the rate (a PA's or NP's rate) or at half (a second procedure that day) is about its own lines, not the claim's schedule, so a line beside it stays an appeal of its own. A line a biller already worked keeps its item.

A PA or NP is held to what the payer pays the clinician now, read across every code. When the clinician's paid lines with a plan, from a date to the newest, are all at one share of the plan's rate (five lines or more), a line at that share is not appealed on its own. On a Medicare Advantage plan, 85 percent is what Medicare pays a PA or NP: once those lines were paid on two remittances or more, for two days or more, it is the plan's pricing of the clinician now, even where the plan paid the clinician in full before, so nothing is listed. A commercial plan's rate for a PA or NP is its contract's, so its 85 percent is still short, as before. Any other share below the rate is a level of the clinician's own: the line goes on the clinician's review for that payer (a contract or credentialing question for the owner, with its dollars), not on a biller's list. Where the payer pays other PAs or NPs the same share, the review says so: it is probably a second PA or NP rate of the payer's, and the owner checks once which rate the contract gives the clinician. A line paid 85 percent here and there among full payments is still short, and so are the visits of one remittance paid 85 percent after full payments, until a later remittance shows the plan kept paying so. So is a line of a payer that pays PAs and NPs by the office's state, where that state's rate decides.

Contract findings (Anthem commercial visits at 59 to 72 percent of Medicare, Medicare Advantage below Medicare) and payment fees go to the practice administrator, not the billers.

## 8. Filing windows

Each finding shows its filing date and where the window comes from. Read in the payer's own current manual (checked November 2026): Anthem commercial in Kentucky and Indiana (two years from the remittance for the reconsideration, then 90 days for the appeal), Anthem Kentucky Medicaid (90 days), Anthem Medicare Advantage (120 days from the remittance, then 30 days from the reconsideration letter), Humana (18 months from receiving the original determination, counted from the remittance date), UnitedHealthcare (12 months from the original remittance for reconsideration and appeal together) and Medicare Part B (120 days for a redetermination). Humana Medicaid uses 120 days, marked not confirmed: Humana's Kentucky plan takes an appeal of a denial or reduction within 120 days (KRS 205.534) and a contracted-rate dispute within 24 months, its Indiana plan allows 60 days, and the remittance does not say which plan the member is in. Not yet re-read: Aetna 180 days then 60, Cigna 180 days, the Federal Employee Program, and the payer-type defaults.

A claim fixed and sent again runs on a different clock from an appeal. Where the payer publishes it, the finding's date is that clock: Medicare Part B takes no corrected claims, so a clerical error (a wrong or missing modifier or code) is fixed by a reopening within one year of the remittance, information or records the claim lacked go in a redetermination within 120 days (a reopening takes no documents), and a claim returned as unprocessable (remark MA130, on the line or the claim) needs a new claim within one calendar year of the date of service; the instructions on the item say which; Humana Medicare Advantage takes a corrected claim within one year (its tip sheet counts from the original determination, its manual's filing limit from the date of service, so the earlier date is shown); Anthem Medicare Advantage within 365 days of the date of service; Humana's Kentucky Medicaid plan within 365 days of the date of service (marked not confirmed, because the remittance does not say whether the member is in the Kentucky or the Indiana plan, and Indiana's limits are shorter). For other payers the participation agreement sets the corrected-claim limit, usually counted from the date of service and often 90 days, so the finding keeps the appeal date, says so, and counts on the Data tab as resting on a window not yet confirmed. UHC Integrated Services (Wausau) is treated like UMR: UnitedHealthcare's 12 months, not confirmed for the plan itself. A participation agreement can set different periods for anything here, so treat the dates as estimates. To change a window, edit `APPEAL_RULES` or `CORRECTED_RULES` in `remitwatch/codes.py`.

Neither a reopening nor a corrected claim holds the window to appeal the same answer, and a refusal to reopen a Medicare claim cannot be appealed. So where that window ends first, the finding's date is the day it ends: for Medicare Part B 125 days after the remittance, not the reopening's year. The step says both days and not to wait. The correction's own last day stays the payer's limit, and once the window to appeal has passed, the finding is dated by it. A claim returned as unprocessable, and a payer that takes no appeal of a claim denial, have no such window: their date is the correction's own.

A claim Medicare will not decide on. Medicare can return a claim without a decision (remark MA130), or refuse it because it came on paper (remark M117: Medicare takes claims electronically only). Neither has an appeal, whatever other reason stands beside the remark. The step is a new electronic claim, and its last day is one year from the service. Before you send it, look whether the visit was paid already: a paper copy of a paid claim is often refused this way.

A claim number the insurer misread. An insurer that reads a claim off paper can take a zero for the letter O. EMA's claim numbers never hold the letters O and I after the first two, so RemitWatch puts such a number right at the start of each analysis, and the answer joins its own claim. The item's page says how the insurer has the number, because its portal finds the claim under that one. "Find a claim" takes either.

A denial to appeal that a corrected claim can also fix (an authorization number, the clinician's enrollment, an add-on's main procedure, a modifier, the diagnosis pointed to a visit), at a payer whose corrected-claim limit runs past its window to appeal (for example 90 days from the remittance to appeal, and a corrected claim within 365 days of the date of service). Until the window to appeal closes, the item is appealed as usual. Once our target has passed, its Due column, the export's "File by" and Ask name the payer's own last day for the appeal as the last chance, as the item's panel and the Write-off policy page do, never the corrected-claim limit, which stays the day every count dates the item by. The day after it, "Fax it to the payer" sends no appeal, even before the next analysis. After that, only a corrected claim can go, so the item is not appealed: it stays on Work now until the corrected-claim limit, its kind of work is "Fix and resubmit" in every list, count and export, its Due column says "Correct by" that day (the export's "File by" is the same day, and its "What to do" the corrected claim), and its next step says not to appeal and what the corrected claim changes. "Fax it to the payer" holds it: no appeal is faxed for it. For a visit inside a surgery's global period (billed with modifier 24), that is the diagnosis of an unrelated problem pointed to the visit; a wound check or suture removal is let go. For a procedure the payer put inside another surgery's global period (CO-97 with N525, or with M144 after an earlier surgery on file), it is modifier 79, never 59 or XS, as the appeal argued; for a procedure bundled into a service of the same day, it is XS (or 59) where the note shows a separate lesion or site. The item's last day is the same as before.

The other way round: a denial to fix with a corrected claim (a missing modifier, a code, missing information) at a payer whose window to dispute its answer runs past its corrected-claim limit (for example a corrected claim within 90 days of the date of service, and a dispute within 12 months of the remittance; Humana Medicare Advantage takes a corrected claim within one year of the date of service and a claim dispute within 18 months of its answer). Until the corrected-claim limit passes, the item is a corrected claim as usual. After that, the payer takes no corrected claim, so the item is never sent as one: it stays on Work now until the dispute window closes, its kind of work is "Appeal with the visit note" in every list, count and export, its Due column says "Dispute by" that day (the export's "File by" is the same day), and its next step says not to send a corrected claim. A person's Started keeps the dispute, dated by the dispute window, after the next analysis too: its step, its packet, its kind of work in every list and count, the export's What to do, its File by and the fax from its panel stay the dispute's (the review of 14 Dec 2026). The same holds the other way round, for an appeal's denial a person started past its window to appeal (a corrected claim), and under the other rules that keep a denial's own work (a person's reopen, a follow-up date with nothing sent since the answer, a claim sent again unchanged, and traditional Medicare's own denial that another payer answered: its kind of work, packet, What to do and fax follow its later window too). For an item a biller files, the export's File by is the day the row's Due column shows: our target while it is open, then the payer's own limit, then a later window still open, whatever rule keeps the item on Work now (for an item let go under the owner's skin substitute policy, the last day still open); once every window has closed, the last of them. Two rows differ, by design: an item waiting on the payer with a follow-up date shows that date in its Due column, while its File by stays the day to file by; and a routine-rate review (the owner's work) is dated in the export by the first of its claims still open, which its row shows only when the Worklist is filtered by a deadline (without one, the row shows the review's own date). Where that corrected-claim limit is an estimate, not confirmed for the payer (for example a guide's example of an agreement's limit, marked "not confirmed" in the filing window), the step and the export say so: if the participation agreement allows a corrected claim later, send one instead. Where the limit on file only stands in for the participation agreement's own, which is not on file (UnitedHealthcare's and the Federal Employee Program's, marked `agreement` in `CORRECTED_RULES`: the date shown is a common 90 days), the step says that too, and asks first to check the agreement: if its limit has not passed, send the corrected claim with the fix; if it has, the dispute (the review of 11 Dec 2026). Its packet is the dispute, and "Fax it to the payer" sends it as it sends an appeal. The dispute asks the payer to reprocess the claim as billed where the note supports it; where the note shows the claim went out wrong, it asks for the change a corrected claim would have made, and if the payer takes no change that late, the item is let go. A visit with modifier 57 beside a 90-day procedure is disputed as billed where the note records the decision to operate at that visit, or with modifier 25 in place of 57 where it shows a separate problem instead. Where the item's own facts show how the line went out wrong, the dispute asks for that change, never for the line as billed (which is what the payer denied): modifier 79 added to a line denied inside another surgery's global period while a paid line of the same claim carries 79; modifier 25 in place of 57 on a visit whose same-day procedures all have a 0- or 10-day global period; modifier 25 added to a visit billed with no modifier beside a same-day procedure, or 24 for a post-op visit with no procedure that day, only where the note shows a problem unrelated to the surgery; or what a missing-information remark says the claim lacked: the diagnosis of the condition treated, listed first (remark M76 or MA65, among others; the step, the letter and the export read one table of these remarks), the billing provider's taxonomy, or the referring or ordering provider's name and NPI. Its packet and the export say the same, and the packet never says the claim was billed correctly. A remark that asks only for records is disputed as billed, with the records. The item's last day is the same as before. Traditional Medicare (a claim returned as unprocessable, MA130, has no appeal rights) keeps its own routes, and a payer that takes no appeal of a claim denial (Kentucky Medicaid) has no dispute window: its corrected or new claim's limit is the last day, as before. A payment Kentucky Medicaid took back has both (the owner's decision of 22 Dec 2026): 30 days to dispute the takeback, and the 12 months from the date of service in which a corrected or new claim can be paid (6 months from Medicare's answer where Medicare paid first and that is later). The item says to do both while the dispute is open; after that it stays on Work now until the claim's own limit, says what the takeback names has to be fixed and sent as a corrected or new claim by that day, and says not to dispute the takeback any more. The self-audit counts the money as recoverable until the same day. An item analysed before detection kept which route its last day belongs to is read the same way from the payer's rules.

A payment the payer took back (the owner's decision of 22 Dec 2026). Its window runs from the day the money was taken. Kentucky Medicaid (fee-for-service) gives 30 days to dispute it, and still takes a corrected or new claim within 12 months of the date of service. So such an item stays on the list until the later of the two days, and names each while it is open: the dispute by its day, and past it only the claim, by its own. A service paid and taken back twice is one item, on the newest payment, which names the earlier one; so is a payment that was short before it was taken back, unless somebody already works the short payment. Once somebody sent the claim again or disputed the takeback, on or after that day, the item waits for the payer and comes back as a follow-up. A payment taken back no longer proves a visit was paid, and no longer sets the price of a denied service.

A payment the payer took back in part (the owner's decision of 23 Dec 2026). Some recoupments take only a part of a payment, on a later check. They name the claim, not the service. So RemitWatch puts each one on the payments of the claim that add up to it: one service's, two or more of them, or a whole payment of the claim the payer made twice. Where none add up to it, it goes on what the claim was paid twice, then on the claim's largest payment. Where the payer paid the claim twice, its first payment is used up before its second. A service paid twice is not asked for while the first payment still holds as much as that check took. The rest of the payment still stands, so nothing else shows that the service is now paid less than the payer usually pays. Where what is left is under the payer's usual amount for the service, the takeback is an item like a whole one, with the same days to act by. It asks for the usual amount less what is left, never more than was taken. What was already missing before the takeback is the short payment's own item: they are two sums. The payer's other payments of the service count first, on another bill of the patient too, because most recoupments recover a double payment or make room for a new one. An answer that only lists an earlier payment again counts for the new money its claim paid. Where another service of the claim was paid above its usual amount, or is still paid twice, that much of the takeback is not asked for. The step says to find out why first: match the takeback to the payer's letter, and dispute it only if the cut is wrong. The item closes when the payer pays the difference, corrects the claim, or gives the money back on a later check. Every other dollar taken in part is on no list. The Data tab counts it by reason: what is left is what the payer usually allows, no usual amount on file, a second payer's share, a voided charge, another item of the service on the list that carries it (a denial, or the item of the patient's other bill for it), or a code RemitWatch does not pursue. A withholding (WO) of $500 or more that took only a part keeps its own item, as before. That item stands for what that withholding took, and nothing else: what another check took of the claim is on the services' own items. It leaves the list once the payer gives the money back, or once the items of the claim's services carry it (a later check took the rest of the service, for one).

A share a second insurer paid and took back (rules of 2 Jan 2027). A second insurer pays what the first one left to the patient, and sometimes takes that money back. Nobody has paid the share then, so it is an item among the takebacks. RemitWatch finds it in three ways. The insurer takes the money from a later payment: by an entry that names the claim and no service, often one sum over several services of the visit. It answers the claim again and keeps the whole payment back on that very check, because its books show the claim as paid before: the remittance says "paid", and the money never came. Or it reads a second lesion as a copy of the first and takes one of the two shares back. RemitWatch compares what the insurer's newest answer says it pays with what it still holds, service by service. An entry that prints the insurer's own claim number is taken from that claim. Where an insurer prints one claim on two checks and each check keeps back what the other one pays, nothing is missing and nothing is listed. The step says what to ask: which check paid the claim first, or that the second lesion is a service of its own. If the insurer owes nothing, the share goes on the patient's next statement.

What closes such an item. The insurer pays again, or the patient pays, or a person writes the share off in EMA. What EMA shows the patient has paid of the share comes off their bill. Where they paid it all, the row says to send no bill and only to post the takeback. EMA often closes the line by itself when it posts the takeback (reason OA-23 on the day of the posting), and its balance then reads $0 although nobody paid. That alone closes nothing while the insurer can still be asked. Once its time to dispute is over, EMA's own write-off closes the item, and the Results tab counts it under "Given up without a decision".

Money Medicare gives back by an entry of its own (rules of 25 Dec 2026). When Medicare takes a payment back and later approves the claim again, the approval comes on a remittance of $0, with the new payment held back beside it (code J1). The money comes on another check, by an entry of its own: a recovery (WO) below zero that names the claim's newest number, or a return (72) of exactly what was withheld and a small allowance (C5) for the rest, and these two name no claim. RemitWatch matches each such entry to one withholding of the same insurer, to the cent, dated after the money was withheld, and never uses one twice. The takeback then closes with the entry's day, trace and amount. Where an entry can be for two claims, neither closes and both items say so. A claim with no approval on file yet can be the one for 30 days after the entry, and so can money withheld under a number no claim on file has. After that the claim approved again has it. A 72 whose own remittance takes the same amount only says that a refund the practice sent has arrived, so it gives nothing back. A part that came back leaves the rest open, and money withheld again is open again. A refusal closed by such an approval says on which check the money came, or that the insurer had never taken its first payment back. Only new money counts as recovered. An approval that brings no money is no payment. The item waits 30 days from the approval, then it is in Work now as a call: ask on which day and check the money was sent. Nothing is left to appeal, so it has no last day. A balance Medicare only carried forward, and no check on file ever took, is not lost: once the time to dispute is over the item says nothing was taken. A later check that takes it opens the item again. A reference can hold the patient's own Medicare number, so an item and the pages keep only the words of it that name a claim.

A modifier denial the payer itself pays as billed. Some plans deny a line for a missing or wrong modifier (CO-16 with N822, for example a visit billed with modifier 57 on a surgery day) and later pay most such lines as billed: on the original claim, the modifier unchanged, with no corrected claim. Detection reads each payer's own record for the denial: its other lines of the same code (every level of an office visit counts) with the same modifiers, denied with the same reason and remark, then paid as billed by a later answer, against those it paid only once corrected (a replacement claim, or other modifiers). Where it paid at least three as billed, and more than it paid once corrected, the new denial is not a billing error to correct. Its step asks the payer to reprocess the line as billed, with the visit note, names how many it paid that way and the newest one, says one request can list every denial like it still open, and says not to send a corrected claim changing the modifier. Its kind of work is "Appeal with the visit note", its date is the payer's window to dispute, and its packet is a dispute that names the payer's record. If that window closes while a later corrected-claim limit is still open, a corrected claim goes only where the note shows the modifier was wrong; otherwise the item is let go. A payer that paid the earlier ones only once corrected, fewer than three, another payer's record, Medicare Part B (its clerical fixes have their own routes) and a payer that takes no appeal of a claim denial keep the corrected claim, as before. A visit billed with 57 on a day whose procedures all have a 0- or 10-day global period never takes the payer's record of its major surgery days: 57 (the decision for a major surgery) does not apply to that day, so its step is the corrected claim changing 57 to 25, naming the day's procedures. Its packet's correction instructions and the export's "What to do" say the same: 25 in place of 57, never a modifier added beside it. Medicare Part B makes that change by a reopening, and its step says so. The Worklist export's "What to do" reads the same evidence as the step for a modifier denial and a visit billed with no modifier, so it says what the item box says: the line as billed, the 79 a paid line of the same claim carries, 25 in place of 57, or 24 for a post-op visit.

A line refused because a modifier is missing (remarks N822, N823, N519, M78 and N793). The step says what the payer says is missing, by its codes, and names the modifier where the claim's own facts or the code show which one it is. No remark drops out because another one stands beside it: a wrong diagnosis, a missing modifier, a drug's name and a clinician's number are all in the one step, and the list, its export, the packet, the card on how to send it and Ask say the same. A drug (a J or Q code) that went out with neither JZ nor JW gets both cases. Nothing of a single-dose vial was thrown away: add JZ. Something was: bill that part on a line of its own with JW. Medicare has asked for JZ on these drugs since July 1, 2023. A vial used for several patients takes neither. Another plan may ask for something else, so for every payer but Original Medicare the step says to check before the claim goes again. Since January 1, 2026 Medicare pays most skin substitutes as supplies and takes neither modifier on them, so for those the step names neither. Where Medicare returned the claim without a decision (MA130), the step is a new claim within one calendar year of the service, never an appeal or a corrected claim. A payer that gives another reason (not authorized, given too often) and names a missing modifier beside it keeps that reason's step, with a line on the modifier.

A modifier of a surgery's follow-up period on a service that no such period covers. 58, 78 and 79 speak of a procedure done inside the follow-up period of an earlier surgery. Pathology and laboratory codes, x-ray and radiation codes, drugs and supplies, the giving of a drug (96372 to 96375) and studies of the blood vessels (939xx) are never in one. Where a payer says that the modifier does not go with the code (reason 4), that a modifier is missing or wrong, or that the code is not valid (remark M20), and the line carries 58, 78 or 79 on such a service, the step says to take that modifier off and to leave the others as they are, then to send the claim the way that payer takes one. It never says that an unrelated service keeps 79. Medicare had returned every such line, one of them four times, and paid each service the first time it went without (the read of Dec 29, 2026). Procedures that do have a follow-up period (excisions, repairs, destructions, Mohs surgery) keep the advice on 58 and 79 described above.

How a date is counted. A window the payer states in months or years is counted in calendar months to the same day of the month (Humana's 18 months from May 24, 2025 end on November 24, 2026; two years from March 5, 2026 end on March 5, 2028), or on the month's last day when it has no such day (18 months from August 31 end on the last day of February). A window stated in days is counted in days. Medicare Part B's 120 days for a redetermination run from receipt of the remittance, which the regulation presumes is 5 days after its date (42 CFR 405.942(a)(1)), so the date shown is 125 days after the remittance. A window is open through the whole of its last day where the practice is: the site's "today" is the date in `REMITWATCH_TZ` (Eastern unless set), so an item due today stays listed, and Appeal by fax works, until midnight there.

A window that runs from the payer's original determination (Humana, UnitedHealthcare and the plans it runs, Aetna, Cigna, CHAMPVA) is counted from the first time the payer answered the service with nothing paid. That is its first denial with the same reason, or its first answer of the same claim whatever the reason: the same payer claim number, or the same claim received on the same day. A reprocessing of a claim the payer already answered does not start the window again, even when it gives a new reason (the judge's reads of 11 Dec 2026). A claim the payer received again, such as a corrected claim it answered as a claim of its own, has its own window.

A claim sent again and denied again. When the payer denies the claim sent again as a whole claim, the item that already lists the first denial carries the new answer and stays in Work now while the window that answer opens is open. A payer that counts from its original or initial decision (UnitedHealthcare's original remittance, Aetna's initial claim decision) keeps the first window. An answer the same payer id gives as another of its products (its Medicare Advantage plan, for example) is counted by that product's own window, as the weekly self-audit counts it. Another payer's answer never opens the first payer's window. While the new answer's window is open, an item to appeal is still worked as an appeal, never only as a corrected claim, whose own limit can close first. Once that window has closed too, the item's words name the day it closed, never the first answer's day.

A charge a person took off after the claim was sent again. When EMA shows the charge taken off (no charge, no units and no money left on its line), the item is done, and the write-off goes on the owner's report of staff write-offs once. Where the payer's answer to the claim sent again has an item of its own, the first item says the charge moved ("its money is followed on that bill") and the item of the claim sent again says a person removed the charge. Where RemitWatch makes no item of that answer, the first item carries it and says a person removed the charge. That happens when a payment of the service still stands, when the line was denied outright, when the payer that allowed the line denied the claim sent again as a duplicate (the reason it gave most often on that claim, over every line and date of it), and when a payer denied the claim sent again with no service lines and a payment settles that denial: a duplicate's denial while a payment of the bill stands (of any of its dates), another payer's payment of that claim, or a payment of the bill made after the denial. That holds whether the first item lists a line or a whole claim, and whichever payer, or payer id of the same payer, gave that denial. A payment still stands as RemitWatch's ledger reads it: a payer that reversed it under another of its payer ids, by the same name, took it back; a reversal of an amount no payment on file has took nothing back. A claim sent again and denied with no service lines reads EMA's lines of the services its own claim file sent, so a biopsy paid on the first claim does not keep it listed. Such a claim has no amount of its own, so it counts on the report with no dollars.

A line Medicare denied that another payer answered afterwards (the owner's decision of 29 Nov 2026). When traditional Medicare (a Medicare contractor or Railroad Medicare) denied a line for a reason that names no other payer, and another payer answered the claim after it (Medicare's own crossover to Medicaid or a supplement, or a claim sent to that payer), the item stays in Work now while Medicare's own last window is open, even after the other payer's window to dispute its answer has closed. Its next step is the one Medicare's answer takes for its reason: an appeal (a redetermination), a decision first (a benefits check, for example), or a reopening of a clerical error, and the reopening once only it is left; while the other payer's window to dispute its answer is open too, the other payer's answer is named beside it. A short payment Medicare made is kept open the same way, and the words say Medicare's payment still stands, never a denial. Once Medicare's window has closed, the other payer's answer is worked while its own window is open, and the item closes on the later of the two dates. A Medicare denial whose reason names another payer (CO-22, 24, 26, 27, 31, 32, 33, 109, 177, 200, B9, B11, or the remark N418, a misrouted claim) and every first payer that is not Medicare itself, Medicare Advantage included, close when the other payer's window closes. An answer that came on Medicare's crossover says that Medicare itself sent the claim on: nobody rebilled it, and the crossover is never counted as a day someone worked the item. Three things keep the old rule for such a line, so it is never reopened for Medicare's appeal: a decision not to appeal on file (EMA's billing note), Medicare's own reversal of the line, and the archive's likely payment (checked first). A billing note on the line that no reader could classify, written from Medicare's answer on, may record the reopening or the appeal already sent: the item says to read that note first, names Medicare's window as the work after it, and is never sent in a bulk appeal (the judge's reads of 11 Dec 2026). A note written after the answer, with a date of its own, holds the item a month first, as such a note does on any item, but never past two weeks before Medicare's last window closes: a note written later than that is read now, on Work now (the review of 11 Dec 2026). Where the other payer takes no appeal of a claim denial (Kentucky Medicaid), its window is named as the time to send it a corrected claim, never a dispute. While the other payer's window keeps the item open after Medicare's has closed, that later day is the item's last day in every figure (at risk, lost, the weekly self-audit).

A credit the patient settled (the owner's decision of 4 Dec 2026). When every payer's answer to a service paid nothing and said the claim is not that payer's (another payer covers it, not its member, outside its coverage dates: CO-109, 22 and the like) or the service is not covered (96, 204, 49), and EMA shows the patient paid for that service with no insurance money and nothing left, the credit balance on that line is done: the patient settled it, as a denial the patient paid in full is, and no refund is due. Its proof is the payers' answers and EMA's postings (rule credit_settled_by_patient). A denial of the same service waits under the credit at $0 and is counted there once, but only when every reason it gives is one of those. A denial with any other reason on any of its lines is listed on its own, for example a 16 to correct and send again, whether the 835 or only EMA shows it. So is a denial with a line that has no reason on file. A credit stays listed when any answer gives another reason (45, 16, 252, A1 and the rest put the money on the practice, so the patient may be owed a refund), when a payer paid something, for a Medicaid plan's member, and when the owner's switch patient_paid_settles is off. An answer that names another payer to bill (by its name, its payer id or both) does not keep the credit listed while that payer has not answered the claim: a refund takes money from the practice (the owner's decision of 4 Dec 2026). A hold for that case is built and switched off (`NAMED_PAYER_HOLDS` in `remitwatch/states.py`). Switched on, it lists the service as it was before this rule until the named payer answers. The named payer has answered when an answer to any submission of the claim came from it (its name or its payer id), or from the same kind of plan of its own company. A company's other plan is another payer: its commercial plan's answer is no answer of its Medicare Advantage or Medicaid plan. A payer that only shares its first word has not answered either. An answer that names a Medicaid plan to bill keeps the credit listed, switch or not: the patient is that plan's member. A Medicaid plan is known by the word Medicaid or by a Medicaid brand that names no other kind of plan (Aetna Better Health, UnitedHealthcare Community Plan, Humana Healthy Horizons, a state's own program name: `MEDICAID_BRANDS` in `remitwatch/codes.py`); a company's name alone, or a name that says Medicare or Advantage, is not one.

A credit only a second charge makes (Dec 11, 2026). EMA sometimes posts a service's charge a second time on the patient's side, without the claim's link, and then takes it off the patient's balance, or the patient pays it and the payment is taken back. A claim line's balance takes that patient money off but never adds the second charge, so EMA shows a credit that does not exist. When the claim's own line is settled by itself (its charge equals what insurance paid plus the payer's reductions, to the cent, or it holds no charge at all) and the patient's postings without the link bring the second charge to $0, the credit is done: there is no credit (rule credit_settled_off_claim). Its proof is the claim's line and the patient's postings, reconciled to the cent. A patient who paid cash on the second charge, when the payer put nothing on them, may be owed a refund: that credit stays listed. So does a credit where the claim's own line is still open, or where the patient's postings leave part of the second charge open.

A payment below the payer's own rate found too late. A payment short of the rate the payer pays on its other claims, a routine-rate review, a clinician's rate gap and a repricing request are listed only while our target date for them is ahead. One found later (often because the payer's rate became clear only from its later payments) is not listed: the Data tab counts it, by kind and payer group, with its dollars, and says how much of it is still inside the payer's own last day to ask. Whether such an item is listed while the payer's own window is open is the owner's question; until it is answered they are counted there and not listed. When none of it can still be raised, the line says so and asks nothing of anyone.

## 9. Updating

The AWS server updates itself: a merge to main is deployed within about 5 minutes (`docs/SERVER_RUNBOOK.md`, "Automatic deploys"). On another host: `git pull`, then `REMITWATCH_COMMIT=$(git rev-parse HEAD) docker compose build` (with the commit, `/api/health` says what runs; a plain `docker compose build` shows `"commit": null`), then `docker compose up -d`, each with `sudo` where Docker is root's. The store is migrated on start. Detection keeps every status, note and appeal date across runs, including when a new rule changes how a line is classified.

A release that reads more of each 837 claim file (the patient, the payer's place on the claim, the other payer and what it
answered; since the insurer map, the plan's group, the office and the rendering clinician's taxonomy; since version 7, the
referral number; since version 8, the diagnoses) reads every 837 file
read before it again, once, on each host: the server from the copy it read, or from a file of the same name and the same
bytes under its Dropbox mirror (`REMITWATCH_DATA_DIR`) or its kept uploads, or from a zip it holds there (a member of the
file's name and bytes); Vercel from the Dropbox folder, by the name each file was read under, and a file that came only in
the first load's archive (`REMITWATCH_BACKFILL_ZIP`) from that archive, fetched to the scratch folder, over as many runs
of the chain as it takes. Only bytes that are the file's own are read. The cycle's summary says what it did
(`reread_837`: files read, claims updated, files left for the next run, files not found, and on Vercel downloads to try
again). A file that cannot be found keeps its claims as they were read: the rules that need the patient or the payer's
place work for those claims as they did before, a visit's office state comes from the Medicare carrier of the
clinician's day or the claim's EMA location as before, and the summary counts the file on every cycle.

## 10. Troubleshooting

- `Dropbox files/list_folder failed 409 ... not_found`: `DROPBOX_ROOT_PATH` is wrong for this account, or the folder is in a team space (set `DROPBOX_PATH_ROOT_NS`).
- `cursor reset`: the cycle falls back to a full listing on its own.
- "another cycle is running" for a long time: a cycle holds a lock and refreshes it while it works. A stop of the app ends its cycle and frees the lock, and a start frees the locks of runs that ended with the last container. A lock with no sign of life for three hours is taken over by the next cycle.
- Unbalanced transactions in `stats`: a few payers send remittances that do not balance; the lines are still loaded and flagged.
- A payer name that lands in "Self-funded plan TPAs" or under its raw name: add a rule to `PAYER_RULES` in `remitwatch/codes.py` and run a cycle with `--force-detect`.
- Commands (on the server, each after `sudo docker compose exec app`): `python -m remitwatch.cli cycle [--full] [--skip-sync] [--force-detect] [--report] [--no-email]`, `alerts [--notify]`, `detect`, `activity`, `stats`, `backup`, `fax-cycle`, `send-appeals`, `prepare-appeals`, `modmed-check`, `serve`. `README.md` lists them all. `import-cloud` and `compare-cloud` run with the app stopped, as `docs/SERVER_RUNBOOK.md` shows.

### Recovering the store

A run never starts from an empty store where a store was. When the store is missing, or is not the one the last run saved, the run stops before it reads, changes or saves anything, says why on the Data tab (Feed, Last cycle), and mails the report address (`REPORT_TO`) once a day. The dashboard keeps showing what it showed before, and what people record waits until the store is back.

On Vercel the store is `store.sqlite.gz` in the state folder (`/RemitWatch-state` in the practice's Dropbox, or `REMITWATCH_STATE_PATH`). Each run that saves it records its size and sha256 in `status.json` in the same folder, and the next run loads only that image. The record is written twice: as `pending` just before the upload is committed, and as the image saved once Dropbox answers. When Dropbox took the upload but its answer was lost, the next run finds the pending image, loads it and records it as the last save.

- "The store image is missing from the state folder": it was moved, renamed or deleted. Put it back where it was, under the same name, or restore it with Dropbox's version history (on dropbox.com: the file's Version history, or Deleted files when it was deleted). The next run goes on by itself.
- "The store image in the state folder is not the one the last run saved": an older copy was put back, or the file was replaced or cut short. Restore the newest version from Dropbox's version history. If an older copy was put back on purpose (everything recorded since that copy is lost), accept it on any computer with the code and the site's Dropbox settings (`DROPBOX_APP_KEY`, `DROPBOX_APP_SECRET`, `DROPBOX_REFRESH_TOKEN`, and `REMITWATCH_STATE_PATH` if the site sets it): `python -m remitwatch.cli accept-store --state-folder`. It checks that the image opens as a store and records it; the next run loads it.
- A first load (a new site) happens only when no earlier run saved a store there: no `cursor.json`, and no `status.json` that records a saved store. A `status.json` left by first runs that had nothing to read is not a store.

On the server the store is `/data/remitwatch.sqlite` (`REMITWATCH_DB`). The file `remitwatch.sqlite.marker` beside it, written when the store was first made, says that a store was made there.

- "The store file is missing": the file was moved or deleted, or the data volume is not the one the app had. Put the file back, restore the newest copy from `/data/backups` as `docs/SERVER_RUNBOOK.md` (Backups) shows, or attach the volume again. The next cycle goes on by itself.
- "The store file holds no remittance, but the store here did": something made a new file in its place. Restore a copy as above.
- To start again from an empty store on purpose (every file the feeds still hold is read again; people's statuses and notes are not in it), or to keep a copy with no remittances that was restored on purpose: `sudo docker compose exec app python -m remitwatch.cli accept-store`.
- The marker sits on the same volume as the store, so a whole new, empty volume (the compose project renamed, the volume deleted) looks like a first start. The daily snapshot of the server's disk (`docs/SERVER_RUNBOOK.md`, Backups) is the way back from that.
