# RemitWatch

RemitWatch reads the practice's own payer remittances (X12 835 files from TriZetto), claim files and ModMed EMA exports, links what was paid to what was billed, and shows exactly where money is being lost: downcoding, bundled-away visits, silent line denials inside "paid" claims, whole-claim denials that were never worked, allowed amounts below the payer's own rate or below Medicare, multiple-procedure reductions beyond policy, payment fees and takebacks. Every finding carries the evidence, a filing date with its source, and a ready-to-send letter.

It is a living site. While it runs it pulls new files from the `Trizetto Data` Dropbox folder on a schedule (and within a minute of an upload when the Dropbox webhook is set), re-runs detection, raises alerts when a payer changes behavior, and records every payment that arrives for a line that was first denied or cut.

Built for a dermatology practice. Everything is practice-agnostic except the payer rules in `remitwatch/codes.py`; the practice's own name, address, tax ID and NPI for the letters are settings (`PRACTICE_*`).

## What you get

| | |
|---|---|
| Today | The page it opens on: the work most likely to be paid first (below, under Flags and the likeliest wins), then a numbered plan for the day (what closes this week, follow-ups on what was sent, the biggest batch, items with no filing date that someone has to decide), batches of one kind of work for one payer, what changed in payer behaviour, and a first-visit guide. Every step and batch counts what Work now holds, and its button opens exactly those items: one already done, accepted, expired or waiting is in neither. A banner says when the data cannot be trusted yet (a stale feed, missing remittance weeks). The owner's open questions are one quiet line of their own ("Contract questions for the owner: N, $X"), never in Work now, the plan or its money |
| Denials, Bundling & modifiers, Downcoding, Contracts & underpayment | One tab per category, right after Today, each on the same short page: boxes that filter the list (closes in 7 days, window open, to decide, sent, window closed), one line per kind of work with what to do and the payer with the most of it, at most two fix-once notes (a cause that keeps coming back, a payer change, the January 2027 changes; on Contracts, the payers paying below Medicare), then the items 20 at a time. Contracts lists its claims first and, after them, the owner's work under "For the owner" (below, under Worklist). The red number on a tab is what closes there within 7 days. The charts, the table by reason, what each label means and, on Downcoding and Contracts, the clinician and rate tables are in one closed Details fold |
| Fees & takebacks | The takebacks to check against the payer's letter, whatever their age, each with the day to dispute it by (or, where that has passed and the payer still takes a claim for the service, the day to send one by) and a link to the claim it was taken from (every takeback is one click away), and payment fees by payer as the remittance names it: the last 12 full months and since the first fee. Each payer opens its own letter asking for direct deposit with no fee, with its totals; "Mark asked" moves the payer to Asked, where its letter can be printed again or the request put back. What the vendors took stays in every total |
| Find a claim | The box at the top takes any claim ID (any submission of the bill, or the start of the ID) or the payer's claim number however it is typed, whatever its status or filing window, and with names shown a patient's name or member number. It finds every claim on file: one a payer answered, one sent and never answered (from the claim files), one only EMA knows. It opens the whole bill: every submission and every remittance for it in the payer's order, each with when it was received, the service dates, whether it was an original or a correction, the clinician, the payer it was sent on to and the payer's phone, and every line, adjustment and remark in plain words; the items found on it (its own, a takeback that names it, a payer's routine lower rate it is part of), with the line each was found on; the money a payer took back naming it; and the EMA rows, also of a submission no payer has answered yet. "Export every line" saves all of it. Each item's drawer links to it, a takeback's to the claim it was taken from |
| Calculator (owner only) | What a clinician's year (or the practice's average Mohs surgeon, general dermatologist or APP) brings in at each payer's own rates. The schedule is set in the terms a clinician plans in (clinic days, Mohs cases, excisions, visits, patients biopsied, AK and benign patients) with the clinician's own code mix; a waterfall separates the collections now, Medicare's 2027 amounts and rules (a policy cut nobody chooses), the schedule and corrected contracts (whole contract, visit codes only, or a floor, at a target share of Medicare). It reads the last six complete months by default and keeps the practice's ancillary and product revenue (radiation, skin-substitute products, pathology, drugs) apart from the clinician's own production. Beside it: a Strategy lab (stackable strategies, each with collections, costs, visits, clinician minutes and a compliance tier, including where closures after clinic Mohs are done: clinic or the practice's ASC), Practice figures (minutes, costs, pay plans, ASC ownership and cost; owner password required), a printable Provider sheet (own production only), a Coding exposure panel, and an ASC final rule view: what Medicare's 2027 ASC final rule does to the facility fees for the cases the surgeons bill at the practice's ASC (each kind of payer at what it pays the practice against Medicare, which can be changed), with the same cases' surgeon fees, and Medicare's ASC rates built in (CMS's own files, worked out as ASCA's calculator works them: any code, any county, to the cent) |
| Worklist | Every item from the four claim tabs in one list, on the same page. Opening one says what happened, what to do, what you need and the date it must be done by; "Mark sent and open the next" walks the list (an item someone has to decide also offers "Let go and open the next"), the claim's details, the note-based appeal builder and the technical detail are folded below. Statuses: To do, Started, Sent, Paid (set by itself when a later remittance pays), Lost, Let go. The owner's work comes after every claim, whatever the order, under "For the owner": a contract question (a payer's routine lower rate, a fee schedule loaded late, a commercial or Medicare Advantage rate below Medicare, a clinician paid at a level of their own, a charge below what a payer allows, a routine multiple-procedure cut, denials EMA posts as contractual) or a payment vendor's fees. No biller can appeal those claim by claim: the owner settles each once with the payer or the vendor. The counts at the top are the billers' items; the owner's open questions (Work now and Waiting) are one count of their own beside them, and a click lists them alone |
| Bigger wins | Money fixed once and collected on every later claim: each insurer's prices against Medicare's fee (the Insurers page's own figures, added up by insurer), what changes on January 1, 2027, denial causes that keep coming back and who fixes them, fees set below what a payer allows, payment-vendor fees. Each panel leads with its next step; the explanation is behind "Why" |
| Data | A checklist of what makes the numbers untrustworthy and who fixes it, then the feed, the missing remittance weeks and the EMA weeks the charge exports miss |
| Data: money paid too much | What a payer or a patient paid beyond what was owed, apart from the billers' lists (Today and the Worklist hold none of it), in three lines that each open to their items: refunds to send back (Medicare, Medicaid, Medicare Advantage, TRICARE and other government plans, and patients' own money, with the due dates of Medicare's and Medicaid's), credits that are only a posting to fix in EMA, and one total of what insurers have to ask for, with nothing to send |
| Insurers (owner only) | What each insurer and each of its plans pays for every code, read from its own payments at full price, with physicians apart from PAs and NPs and the office apart from a facility, beside Medicare's published fee and the middle of the practice's other insurers. Where a price moved inside the year, the price shown is the one since, with the month and the price before. Each plan shows its percent of Medicare's fee, what the last 12 months' services would allow at another price (Medicare's fee or any percent of it, the middle of your other insurers, one plan's prices, or your contract's), the codes that make most of the money, the prices that moved since last year and its short payments still open. A plan opens down to one clinician at one office and to the payments behind a price, and a person can give it the name the practice uses for it. A meeting sheet prints in two halves: one to hand to the insurer, which never names another insurer or a clinician, and one for you only. A plan with fewer than 11 patients is added up with others and never named. Opens with the owner's password, on the server's site. The buttons over the list open its other pages, below |
| Insurers: your contracts | The fees an insurer agreed to, kept from its fee schedule (a CSV, an Excel file, a PDF that holds text, or rows pasted in) or as a percent of Medicare's fee, for one plan, for one price list or for every plan of one kind at an insurer. The page shows how the file was read before anything is saved, and a contract is a draft until a person presses "Use this contract". Each payment that a price can be read on is then held to the fee of its own day: as agreed, less or more, code by code, with the money it was short and the payments behind it. It is a check to take to the insurer: nothing on the Worklist changes by it |
| Insurers: price changes | The prices that moved in the last 12 months, each with its month, the price before and since, how many payments since, the change beside Medicare's own and what a year of the services comes to at the new price less the old one, the largest first. Cuts and rises stand apart, and so do changes by the same percent as Medicare's own fee, and drugs, skin substitutes and radiation. Under them the plans that began to pay in the last three months, each perhaps a plan you know under a new name |
| Insurers: clinicians not set up | The signs that a plan does not have one of your clinicians on its list for an office: services it paid nothing for with a reason about the clinician or the network, and patients who pay 40% or more with one clinician and not with the others. Each says whether it still happens, what the services were worth at the plan's own price, which payments show it and what to ask the plan. Only the plan can say whether it is so |
| Insurers: surgery center | What each insurer allows the practice's surgery center for each procedure, against Medicare's published surgery-center fee, and what EMA shows open there by year, insurer, age and claim status. All of it is from EMA's Production report: the center's own remittances go to another payee and are not in the feed, so the page says what it cannot tell |
| Insurers: average paid by payer and code | What each insurer allows per unit of each code and what the practice actually collects, by payer and plan type (PPO, HMO, Medicare Advantage, Medicaid and the rest), searchable by code, insurer and plan. Collected is the insurer's payment plus the patient's share; when it falls short of the allowed amount the page gives the reason the remittance names (Medicare's sequestration and quality adjustments, other named reductions) and counts in red what came up short with no reason given. Each row shows this year's median allowed and that as a share of what Medicare Part B allowed for the code. Every remittance line is counted once, in the table or in the reason it was left out, and the counts add up to the store's lines and paid dollars to the cent (rebuilt with the provider tables). It was the Rates tab: everyone signed in may read it, with no owner's password, on both sites |
| Providers | What each clinician is doing, read from the same remittances: clinic days, patients seen per clinic day and per week (by office state where the practice works in more than one), new patients, the size of each panel and how many of last year's patients came back (established patients apart from first-time ones), visit levels on visits with no procedure, biopsy rates within Medicare and within everyone else, how often a first biopsy led to a skin cancer treated here, what a visit is allowed, and how many patients treated for a skin cancer have not been seen for a year. A second panel covers recent weeks from the EMA charge exports and will not count a day until that clinician's bills for it can exist. Weeks in which a payer's remittances went missing are flagged. The tab can be kept for the owner behind a second password typed into it (`REMITWATCH_OWNER_PASSWORD`) |
| Who and what | Any finding family broken down by provider, payer, plan, billed code, billed-to-paid pair, modifier, place of service, location, diagnosis, month and more, one or two at a time, with the number of lines billed beside each count so a rate is always shown. Open is what can still be asked for, Expired beside it is past every date to ask for it, and what is done or accepted is in neither; a click on a figure lists its items |
| Alerts | Ramp, slow climb, restart after a quiet period, new behavior, one provider singled out, rate cuts and rises with the plans they were seen at, new plans, new reason codes, deadlines, stopped feed, and a big change in one run (on top of every page until acknowledged). By email and optional webhook, with no patient data |
| Progress | Statuses (open, in progress, appealed, paid, lost), dollars paid back by month on listed items (worked or not; Results counts what RemitWatch recovered), share paid back by payer, downcoded visits per 100 by payer over time |
| Results: the scoreboard since Jan 1, 2026 | Every week from the week holding Jan 1, 2026 (the week of Monday Dec 29, 2025, counted from Jan 1 on) to this week, newest first, and on into every later year with no reset and no week dropped: items worked, money back (with the part that came after RemitWatch flagged the item), lost to deadlines, at risk in the next 14 days, and given up without a decision. A "Since Jan 1, 2026" line gives each column's total. Every figure opens the items behind it and says on hover what it counts and where it comes from (docs/OPERATIONS.md, "The Results scoreboard"). A week freezes two weeks after it ends and keeps its figures, with today's reading beside them where something moved since; a week that ended before RemitWatch's first run is worked out from the files each time and says so. The weekly email and report give each total in one line. Items worked is the least that was done, never more: EMA's A/R keeps only the newest note of a line, so work between two pulls can be missed. The owner's decision of Nov 29, 2026. The owner's work is in none of these figures: one line under them gives the owner's open questions and what their windows took since Jan 1, 2026 |
| Results: every dollar on your remittances | A check that starts from the raw remittances, not from any list. It puts every charge, payment and adjustment in one named place, to the cent, and shows who has the money that still needs someone: the worklist, a person's decision, a reason the rows prove, or nobody. What nobody is working is listed by payer and reason, each row opening its services and each service its claim, with a week-by-week record, one line on Today and an alert when it grows. It runs by itself on the server after each analysis, by fixed rules (docs/OPERATIONS.md, "Every dollar on your remittances") |
| Results: money on the table | The weekly self-audit's own count of the money still to collect or to post on services from Jan 1, 2025, by kind (denials, short payments, claims never answered, a second payer never billed, an open balance in EMA, payments EMA never posted in whole or in part, takebacks, and beside them credits to refund or fix and payment fees withheld, never added in; the owner's line is counted on Today): what the lists hold, what no item works, what a person decided, and what cannot be judged until newer files come, each opening its lines, with the share of the dollars and of the lines on the lists (rounded down), what RemitWatch cannot check while a feed is behind, what the rules counted apart (lines with no usual payment on file with their charge, lines past RemitWatch's own windows, timely-filing denials with no proof of a timely send), whether safe mode held the lists, and 26 weeks of the share, one box per week. The audit runs once per ISO week (a server in the first cycle of the week; Vercel in the run after the week's first press, whose email waits for it), and a week with no audit says "not measured". One service with several kinds of money (a check EMA posted short and the payer's own short payment), or with two payers' money (a short payment and a second payer never billed), is one line of each, every dollar counted once; a line with no usual payment on file is named with its charge in every figure, never as "$0". Today has the figure in one line, the Data tab beside the audit's gaps, and the weekly email in a section of its own; the same words everywhere, from the server (`selfcheck.money_table`) |
| Appeal packets | Template letter for every signal with verified statute wording; or upload the visit note and get a reviewed packet (letter, documentation review with quotes, remittance evidence, the note) as one PDF to download or email. With ModMed EMA connected, the note is read from EMA itself: one button in the item, or a batch from the Worklist |
| Billing notes read | Each billing note on EMA's A/R report is read once by a lightweight AI (Claude Haiku) into fixed facts: what was done (a call, an appeal, records sent, a resubmission, a write-off, what the payer said), the date of the work, a wait the payer gave, and one plain sentence. The rules decide what it means for the item, as they did with the keywords: work holds an item until the payer answers it, a note that says paid sends a person to check EMA and never closes anything. The item's story says what each note was read as and by what; the Data tab says how many notes were read by keywords only, and why. Only where `ANTHROPIC_API_KEY` is set; the note's patient name, numbers and dates are taken out before it is sent |
| Appeals by fax | Tick items on any list and press Appeal by fax, or press Appeal everything appealable: for each item the note is read from EMA, Claude writes the paragraphs that justify the claim from it, and the letter, note and evidence are faxed to the payer behind a cover sheet; the item is marked Sent. What cannot go is held with the reason (among them a review that has doubts, or quotes the note does not have: those are never faxed by themselves). Only numbers a person saved are used, and a changed number waits for a person to confirm it. One site sends (the server, `REMITWATCH_FAX_SENDER`), each fax is written down before it goes, and fax runs never overlap, so nothing goes twice. Each server cycle (or a daily run on Vercel) reads what payers fax back (Claude reads each fax; it is tied to its item by itself only on a claim number, from a number known for that payer), sends again what a busy line did not take, and follows up by itself: a second request once the payer's time to answer has passed and then every week, the next level when a denial is upheld, the records when asked, a payment request when an approval is not paid. The Faxes page shows the payer numbers, what went out and what came in |
| Always current | Remittances read straight from TriZetto's SFTP on every run (no Dropbox copying), a run started when the site is opened on old data, items EMA shows paid closed by themselves (a corrected claim paid under a new number, a paper check), and no appeal, second request or payment request faxed while the remittances are more than two weeks behind |
| Money nobody is working | Items whose disputed money the biller wrote off in EMA while the payer can still be asked for it, and claims EMA shows sent and unpaid that no payer ever answered (or that were rejected before reaching it), each with the date it must be dealt with by: two steps on Today's plan and a filter and a kind of work on the Worklist |
| Hide a reason for a payer | One click takes a reason a payer never pays (a modifier 57 visit at some payers) off every list, now and after each analysis; "Show again" undoes it |
| A code not pursued from any payer | The owner's rule (Dec 1, 2026: code 77600 is never pursued). On the Write-off policy page the owner types the code and why, sees what it lets go, and types the count back (the owner's password where the site has one). Every open item wholly on the code, from any payer, goes to Let go with the owner's words, now and after each analysis; a claim that holds other codes too stays listed for them, without that code's money, and one let go that later holds another code's money is listed again; the owner's contract questions leave the code out of their codes and dollars; money owed back (a credit balance, a refund, a payment to post) stays listed. What it lets go is counted on its own line, "Not pursued by the owner's rule", never as given up or lost. "Pursue it again", or Show again in the Hidden list, undoes it |
| Skin substitute label | Every item that involves a skin substitute carries a quiet "Skin substitute" label beside its code (first on the Work row's second line, "Skin sub" beside the amount on a phone card, the item's panel, Find a claim, Results' item lists, the Write-off policy page's items, the Data tab's lists, an archived item, and a column of the Work export): its own code is a skin substitute product (HCPCS Q4100 to Q4999 or A2000 to A2999) or an application code (15271 to 15278, or a surgery center's C5271 to C5278), or, for a whole-claim item or a rate pattern, any code it stands for is. The words on hover follow the work: a refund owed or a payment to post is worked as usual, a bill with other services beside the skin substitute is still worth chasing, any other item is a special case to check before working it. The label is only a label: the item is ordinary work, in Work now while inside its windows, and the biller chooses whether to work it or let it go. The owner's decision of Nov 29, 2026 |
| Ask about the data | An Ask button at the bottom right of every screen opens a question box that follows you from screen to screen and knows which one you are on: ask in plain English ("How much is in Work now for radiation?", "Which payers have the most denied dollars this month?") and get a short answer, about the Worklist and Today, one item as its panel shows it, the Data tab and the Alerts page, a payer's rules and the Faxes page, each clinician's production and collections (for everyone signed in: Ask is not locked to the owner, though the Providers tab keeps its password), what payers pay (the averages by payer and code, the Contracts table, Bigger wins), what each insurer and plan pays for each code with the payments behind a price, your contracts and how the payments compare with them, the price changes, the clinicians a plan may not have set up and the surgery center's fees (the Insurers pages, for everyone signed in as well), the analysis pages' counts, Fees & takebacks, the Write-off policy page, the practice's collections and A/R, what RemitWatch's work has brought back with every item by its state and the spot checks (the Results tab), or the pages no other tool reads (the Progress tab, the Data tab's panels, the appeal-everything batch, Listed by mistake, the team's week, the Calculator), or ask for a report or a summary (Word, Excel, CSV or PDF) and download it from the answer: the server writes its tables from the same figures, an insurer's meeting sheet and one table of every plan's prices included. The answer comes from the dashboard's own counts and lists, so it matches the pages; Ask decides and changes nothing. Where no page has the figure, Ask writes its own read-only query over the store (production by clinician or office, collections over time, an insurer's payments, anything the data holds) and says the figure was worked out from the data. It reads what the person asking may see on the pages, patients' names only where the site shows them, and the question and answer are never logged. It runs where `ANTHROPIC_API_KEY` is set (the practice's business associate agreement with Anthropic covers it), with `claude-sonnet-5-5` at medium effort by default (`REMITWATCH_CHAT_MODEL`, `REMITWATCH_CHAT_EFFORT`); `REMITWATCH_CHAT=0` turns it off. The owner's decision of Dec 7, 2026 |
| Skin substitutes and radiation apart | Under Work now on Today, one line splits it by service: without skin substitutes and radiation, radiation, and skin substitutes, each a link to its own list, in whole dollars that add up to the figure shown, with the exact cents on hover. The owner's line shows its parts too. The Worklist has a Service filter (under Filters), carried on its counts, its export and Appeal everything appealable, and both exports have a Service column. An item's service comes from its codes: skin substitutes by the Skin substitute label's own rule, radiation for a CPT code that starts with 77 or HCPCS G6001 to G6017, 0394T or 0395T. It is a label only: the items stay on the lists and are worked like any other. An item saved before the label shows as "Not labeled yet" until the next analysis. The owner's goal of Dec 5, 2026 |
| Flags and the likeliest wins | Today and the Worklist open on "Most likely to win": money already received first (a payment EMA has not posted, a second payer that paid what was billed), then each item by its payer's record of paying that kind of work, weighed by how many past cases the record rests on (95 paid of 100 ranks above 2 of 2), then the dollars, then the day it is due. Each row says its chance in words ("Paid 9 times in 10", "Money received"), the basis on hover. An item a biller should not open first carries a red box in words: SKIN SUB (skin substitutes are often unpaid and some are under payer audit), 77600 RADIATION (UnitedHealthcare does not pay it) and RADIATION, and BILL THE PATIENT (the bill goes to the patient in EMA). Flagged items come after every other one, stay in Work now and every count, and each carries one button that takes it off the list as a person's decision, with Undo: Let go with the flag's reason, or Billed the patient. Today's "Hide flagged" hides them in one press and says how many and how much (kept in the browser and the link); the Worklist's Flags filter shows them, hides them or shows one kind, with each count, carried on its counts, its export (a Flags column) and Appeal everything appealable. "Most likely money first" (dollars times the rate) stays in the Order menu. The owner's orders of Dec 8, 2026 |
| Skin substitutes, not pursued (off unless the owner turns it on) | The owner's policy of Nov 28, 2026, off by default since Nov 29, 2026. Turned on by the owner (with the owner's password, on the Write-off policy page; the next analysis applies it), denials, short payments and rate patterns on skin substitute products, and on their application codes billed with a product on the same bill and day, leave Work now and Today's plan: they are a group of their own on the Work page with their count and dollars, and count as let go by the owner's policy, never as given up or lost. Credits, refunds, takebacks and items a person decided or worked, in RemitWatch or in EMA, stay where they are. Off, nothing is set aside and the Write-off policy page says so |
| Suggested templates | Bigger wins lists, by code, what Claude's reviews found missing from notes that could not be appealed, next to what the note for that kind of service must carry, and writes the EMA template fields to require so the next note carries them before it is signed |
| Upload from EMA | On the server, until ModMed's API is approved: EMA's three weekly exports, remittance files and visit notes dropped on one page go through the same loader and the same note matching as the automated feeds. Each upload says what it held, what was new, what was already there and what was left out and why; the same file twice changes nothing; a guide on the page says which reports to run, with which columns, for which dates and how often |
| Hands-off | One cycle does sync, ingest, detect, alerts and notify. It cannot overlap itself and needs no attention |

## What it found (the archive through October 9, 2026)

See `docs/DATA_FINDINGS.md` (regenerated by `scripts/leak_report.py`). About $2.40M of detectable leakage is still open across 2024 to 2026. Visit downcoding is real and small: 229 of 93,878 office visits, about $7.7K, nearly all from two Anthem product lines, with one provider carrying 44 percent of it. The large items are contract rates below Medicare ($897K at Medicare parity, mostly Anthem commercial visits at 59 to 72 percent of Medicare), denials never worked ($633K), fees and takebacks ($531K), bundled-away visits and procedures ($162K) and underpayment against the payer's own rate ($128K). A further $1.16M across 5,574 lines was denied or bundled at first and paid on a later remittance; those are closed as Paid automatically. About $225K is open and still inside its filing window (November 2026, after the fixes from the sixth review).

## Signals

| category | signal | meaning | action |
|---|---|---|---|
| downcoding | DOWNCODE_SVC06 | payer reported the billed code (SVC06) and paid a lower level | appeal |
| downcoding | DOWNCODE_VS_BILLED | the claim file or EMA shows a higher level was billed than the remittance admits | appeal |
| downcoding | DOWNCODE_CHARGE | charge equals the practice's fee for a higher level than the paid code | appeal |
| downcoding | DOWNCODE_LEVEL_REDUCED | reason code 186 or 150 on a paid visit: payment cut for the level, billed code left in place | appeal |
| downcoding | DOWNCODE_RATE | allowed equals the payer's usual rate for a lower level | appeal |
| downcoding | DOWNCODE_LINE_SWAP | billed visit denied and a lower-level line paid in its place | appeal |
| downcoding | DOWNCODE_LEVEL_DENIED | visit paid $0 with reason code 150/186 or a level remark | appeal |
| downcoding | CODE_CHANGED | payer changed a procedure code (SVC06 or remark N22) | review |
| bundling | EM_BUNDLED_MOD25 / MOD24 / MOD57_MAJOR | E/M paid $0 as included in a procedure | appeal |
| bundling | EM_BUNDLED_NO_MODIFIER / MOD57_MINOR | E/M bundled because the modifier was missing or wrong | correct and resubmit |
| bundling | ADDON_BUNDLED, PROCEDURE_BUNDLED | add-on or procedure bundled into another service | appeal |
| denial | DENIED_MISSING_MODIFIER, DENIED_CODING, DENIED_MISSING_INFO | correctable errors (CO-16/4 with RARC) | correct and resubmit |
| denial | DENIED_AUTH, DENIED_MEDICAL_NECESSITY, DENIED_LEVEL_OF_SERVICE, DENIED_FREQUENCY | payer judgment calls | appeal with records |
| denial | DENIED_TIMELY_FILING, DENIED_PROVIDER, DENIED_NONCOVERED, DENIED_DUPLICATE_UNPAID, DENIED_OTHER | process failures | review |
| denial | CLAIM_DENIED_UNPAID | whole claim denied and still unpaid, one finding per bill (lines paid elsewhere on the bill are left out) | appeal or resubmit |
| denial | DENIED_ENROLLMENT | a denial for the clinician's enrollment or credentialing (CO-208, N570, CO-185 with N767, CO-147 with M16): the owner's question, under the id the item had | enroll, then resubmit |
| underpayment | UNDERPAID_VS_OWN_RATE | allowed below the payer's own usual rate for the code and provider type (the claim's plan's own rate where an employer plan or product pays a schedule of its own), no reason reported; also a line of several units the payer put wholly on the patient's deductible, coinsurance or copay and allowed for fewer units than billed (then the next step and the letter ask the payer to reprocess at its rate with the member's cost share recalculated; never a capitated visit or a second payer's answer; any other gap on a line on the patient waits for the plans' fee schedules, which say whether it is the plan's own price); also the highest-valued procedure of a day cut as a second one when the day's procedures were billed on separate claims, by the net owed, and a day on which the payer cut every procedure as a second one, by the least of their missing halves; also a line of several units allowed fewer units, or less a unit, than the payer's usual price, where it has paid several units of the code in full before; and a physician's line allowed the lower price for PAs and NPs, where the remittance names no clinician and the claim as sent names a physician | appeal |
| underpayment | BUNDLED_IN_PART | a paid line with a part of it cut as "bundled" with another service of that day (CO-97, B10, 234, 236), below the payer's usual amount; the item names that service when the payer allowed it exactly the cut, and the modifier the pair went out without (the owner's decision of 22 Dec 2026). A price before the cut that was itself short is asked for on the same item | read the note, then a corrected claim, a reopening or a dispute |
| underpayment | SECOND_RATE | the payer allowed the same lower amount for a code on five or more lines and the remittances support a reason (PA or NP rate, an office in another state, one plan, multiple-procedure rule, a rate change): one finding per payer, code, year and amount, with its claims, each with its own filing deadline | one question to the payer |
| underpayment | MPPR_EXCESS | multiple-procedure reduction beyond policy or on an add-on | appeal |
| underpayment | OLD_FEE_SCHEDULE | services dated after the payer's new rates took effect, paid at its previous year's amounts (a fee schedule loaded late and never reprocessed): one finding per payer and year, with its claims, each with its own filing deadline | one repricing request |
| fees | FEE_SKIM | Zelis transaction fees, origination fees withheld (PLB CS/AH) | opt out (the owner's) |
| fees | TAKEBACK | overpayment recovery withheld (PLB WO): a payment taken back, or a part of one where what is left is under what the payer usually allows | review |
| contract | CONTRACT_RATE_GAP | commercial rate far below Medicare on a high-volume code | renegotiate |
| contract | PROVIDER_RATE_GAP | one clinician paid at a level of their own below the payer's rate, with no rule that explains it (one per payer and clinician) | review |
| contract | MA_BELOW_MEDICARE | Medicare Advantage rate below Medicare | review contract |
| contract | CHARGE_BELOW_RATE | the practice's charge for a code is below what the payer allows, so the payer paid the charge | raise the fee |
| contract | MPPR_POLICY | payer routinely allows later same-day procedures below 50 percent | review contract |
| contract | EM25_REDUCTION_POLICY | payer routinely allows a visit with modifier 25 beside a minor procedure at half its own rate (one per payer and year) | review contract |
| contract | HMO_ZERO_ALLOWED | nothing allowed and the whole charge written down on an HMO product: capitation or another arrangement | review contract |
| info | G2211_DENIED, MIPS_ADJUSTMENT, SEQUESTRATION | context | none |
| info | DRUG_TOKEN_CHARGE | a drug billed at a cent a unit or a dollar for the line on some doses, and at its price, and paid, on others: a question per drug and payer, with the claims that can still be corrected and each one's own price: one for patients who had the drug at its price within a year (its dollars count), one for those who did not (no dollars) | the owner says whether the practice bought it |

The owner's work is one list (`detect.OWNER_WORK_SIGNALS`): every contract row above, the two rate patterns (SECOND_RATE,
OLD_FEE_SCHEDULE), FEE_SKIM and DRUG_TOKEN_CHARGE. Every list a biller works puts it after the billers' items under "For the owner", and every
figure of money a biller can recover or of money at risk (Work now, Today's plan, the weekly email, the deadline alert,
Results' at risk and lost to deadlines) leaves it out and says it once, on a line of its own: "Contract questions for the
owner: N, $X".

G2211 (the add-on for a visit that is part of ongoing care) is the owner's question where a payer denies it: one
G2211_DENIED item per payer and year, once it has 25 answers and half or more paid nothing, and no line of it on a list of
its own. A payer is its payer group, except in a group that holds many payers (the self-funded plans' administrators, the
Medicare supplement carriers): there each payer is counted on its own, and its question carries its name. At a payer that
paid G2211 on more than half of at least 10 answers in the year (the same count, so a payer never has both, unless a
person worked the line), a G2211 denied for missing or invalid information (CO-16 and its kin, a diagnosis pointer among
them) is listed like any other line's denial, to correct and send again at the payer's usual G2211 rate. A payer with no
usual rate yet (its G2211 answers all went to the patient's deductible) is priced at the middle of what it allowed for
G2211, never above the charge, and the item says so; when those answers name no allowed amount, the item is priced as
any other denied line is, and may have no amount yet. It is not listed when the visit carries modifier 25 on any answer the payer gave for that
patient and day (the same answer, another answer to the same claim, another claim that day), since Medicare does not pay
G2211 with such a visit, or when no answer shows an office visit that day (G2211 is an add-on to the visit). One the rule
stops listing (the payer's count moved, a visit with 25 came in) leaves by a named rule in its decision log, unless a
person worked it: then it stays as they left it.

## Quick start (local)

```bash
pip install -r requirements-dev.txt
```

```bash
python -m pytest -q
```

```bash
python -m remitwatch.cli --db data/remitwatch.sqlite cycle --skip-sync --local "data/dropbox/Trizetto Data" --no-email
```

```bash
REMITWATCH_PASSWORD=a-long-local-password python -m remitwatch.cli --db data/remitwatch.sqlite serve
```

The third command ingests every remittance, claim file and EMA export under the folder, runs detection and the alert checks. The fourth serves the dashboard on http://127.0.0.1:8000. Without a password the dashboard serves no data, as on the live sites, unless `REMITWATCH_ALLOW_OPEN=1` says this is your own machine (never set it on a server or on Vercel). A password shorter than 12 characters works on your machine and on a server, with a warning in the log; Vercel refuses it.

## Running it for real

```bash
python -m remitwatch.cli oauth
```

```bash
docker compose up -d
```

The first command prints the Dropbox refresh token for `.env` (once). The second starts the dashboard, its scheduler and HTTPS. Hosting, the webhook, alerts, the note review and the agreements that have to be in place are in `docs/OPERATIONS.md`.

### On AWS

`docs/AWS_SETUP.md`: one template builds the server (encrypted disk, HTTPS only, daily backups, nightly system updates),
one script takes the settings and moves the Vercel site's data over. AWS's business associate agreement is free. A merge
to main deploys itself within about 5 minutes (`deploy/auto-deploy.sh`, run from a copy the installer keeps on the
server; `docs/SERVER_RUNBOOK.md`), and `/api/health` on either site names the commit it runs. Whoever can push to main
controls the server, so protect main (`docs/SERVER_RUNBOOK.md`, "Who controls the server").

### On Vercel

A push to `main` deploys the site on Vercel. Vercel keeps no files and no running process, so there the store lives in a private folder of the practice's Dropbox and each update is one time-boxed run (`remitwatch/cloud.py`). Add the settings in Vercel, open `/setup` on the site, and follow its checklist: it checks every setting live, gets the Dropbox token, and starts the first load. While the practice's server runs, the server alone faxes and reads TriZetto: the Vercel site does neither unless told to (`REMITWATCH_FAX_SENDER`, `TRIZETTO_SFTP_SERVERLESS`). The settings, the limits (memory above all) and how it works are in `docs/VERCEL_SETUP.md`.

The Vercel site analyses only when a signed-in person presses "Run the analysis now" on the Data tab; the server analyses on its own schedule (the owner's decision of 2026-11-26). Each site keeps its own store, so the billers work on the server's site: what is recorded on the Vercel site is not on the server. Every page on Vercel says when that site last analysed.

## Layout

```
remitwatch/
  x12_835.py      835 parser (all loops, balancing, content fingerprint for duplicate detection)
  x12_837.py      837P reader (what was submitted)
  ema_exports.py  ModMed EMA export loaders, Excel or CSV (charge lines, ERA lines, claim status)
  ema_reports.py  EMA's A/R and Production (collections) reports: recognition by their exact columns, streaming readers, keyed hashes for matching (the A/R's patient names kept beside them, to be shown), A/R snapshots, the report catalog, held files
  note_reader.py  the A/R's billing notes, each read once by Claude Haiku into fixed facts (what was done, its date, a wait, paid or denied); the rules decide, the keywords stand in without a key
  ema_ledger.py   the posting ledger of the Production report (a SQLite file of its own, apart from the store) and the summaries the store keeps from it
  uploads.py      files brought in by hand on the Upload page: exports and remittances queued for the cycle and visit notes matched to their visits (a server), and reports and large files sent in pieces, checked and handed to the intake folder (both hosts)
  intake.py       the upload hand-off: a finished upload waits in an intake folder (beside the store; on Vercel, in the state folder) until the next cycle reads it
  store.py        SQLite store, idempotent ingestion
  link.py         835 line to EMA charge line and biller handling
  claim_numbers.py  every claim ID on file, for Find a claim, and the claim ID of a visit EMA's reports name without one
  fees.py         fee-schedule inference from charges; code level families
  codes.py        reason and remark texts, global periods, payer rules, filing windows, statute wording
  insurer_key.py  the insurer product key: the company, line of business, product type, named product and employer group a remittance line belongs to, and the rate base its fees are read in (fixed rules, the same on both hosts; a coded plan or a group number only as a label)
  detect.py       detection engine: baselines, findings, denominators, status carry-over, claims no payer answered; the rest a payer denied again when it paid part of a denied service, listed as an item of its own
  archive_rules.py what the 835 archive alone says about the run's items before they are saved (a line paid before, another payer paid first, a units split, repeat denials folded), each with its proof rows
  ema_checks.py   what EMA's reports add to the items: payments posted under checks no 835 carries, write-offs, claims that never left EMA or no payer answered, 835 payments EMA never posted, denials only EMA saw, credits
  states.py       the one place an item's state is decided: work now, waiting, done, accepted, expired, can't check (a person's status always wins)
  settled.py      the rules states.py calls for work already done, decided or settled: a write-off staff posted in EMA, a charge taken off a
                  claim, a share the payer's processing or the patient settled, the second payer's bill, the payer's re-decision on request;
                  and the owner's switches for staff write-offs and a patient's full payment
  second_payer.py what the files can and cannot show of a share a second payer owes: how that payer's payments reach the files (some send
                  no remittance: not due, then looked up in EMA first, never "never paid"), its answers already on file, the
                  insurer the first payer sent the claim to, a claim EMA rejected or that never left, a refusal called a duplicate
                  that is none, and what a refusal by a second payer is worth
  hindsight.py    the trace: what happened on each open item's claim since the evidence it rests on, by source, shown on the item; activity holds an item only until the payer answers it, and never closer than two weeks to its deadline; the record of items listed but already handled, for people to fix the rules
  once.py         each dollar listed once: a takeback that is part of a correction (every processing of the day netted), a second
                  payer's share taken back correctly, the -59 twin, a visit paid on another claim, a wound's complication inside a
                  global period, one item for one piece of work (the other waits under it, named, worth $0), the items of one EMA
                  line never claiming more than it can still be owed, and a credit balance sized from the payers' 835s (a credit
                  only EMA's postings made is a posting to fix: nobody is owed; so is a credit with no 835 to size it that an
                  adjustment EMA posted for a payer's reason 23, 18 or B13 holds whole, since those reasons report earlier
                  processing or a copy of a claim, never money off it), and a refund never asked for above what the insurers and the
                  patient really paid beyond what the claim was owed
  refunds.py      money paid beyond what was owed: whose it is (a government program's or a patient's goes back, an insurer has to
                  ask for its own), its day where the law sets one, and the three lists of the Data tab
  returned.py     money an insurer gave back by an entry of its own (a WO under the claim's newest number, a 72, a C5): whose it is,
                  what of its reference may be kept, and a claim approved again whose payment never came
  stakes.py       what is really at stake on an item and whose question it is: nothing at stake (a line charged $0, the post-op
                  visit 99024, or under a floor the owner sets; none by default), a timely-filing denial sent late, a part of a service already paid
                  whole, a post-op visit, can't check without the notes, the authorization or the EOB, EMA's Ready for Posting,
                  code changes read right, and the owner's own questions (G2211, enrollment, a payer's half rate for a visit with 25)
  plan_price.py   is a payment that looks short the plan's own price? its other payments of the code, a PA's or NP's 85 percent, a new
                  price, a surgery center's price, a limit on units; what a refused line is worth at a plan that pays a share of the
                  charge or two prices; and what went wrong where a short payment's amount shows it
  fee_share.py    the price of a procedure a Medicare plan seldom pays in full (a graft, a large repair): the share of Medicare's fee the
                  plan pays to the cent on everything else, so that the day's dearest one paid at half is seen
  part_cut.py     a paid line with a part cut as "bundled" with another service: what the cut is worth, which service it was bundled with, the
                  modifier that was missing, and every word a biller reads about it
  answer_steps.py the step a payer's own answer asks for, in plain words (a coverage policy, the wrong payer, a claim Medicare returned, a document, a modifier, a payment taken back), with its own last day; story.py, appeals.py, the states' reasons and the stored titles read it
  answer_letters.py the letter that goes with that step: one for every session of a course, the record a remark asks for, a payment taken back, from the facts the item's page reads;
  surgery_days.py the surgeries around a visit or a procedure refused as part of a surgery's payment (the same day on this bill or another, or an earlier one whose follow-up period the day falls in), which modifiers they call for (24, 25, 57, 79, 58) and which the claim did not carry
  ema_only.py     a refusal only EMA holds (no remittance on file): the reason and remarks EMA and the weekly exports have for it, and the step a remittance's refusal for that reason takes
  patient_days.py  what else was done for a patient around a service a payer refused: every procedure on every bill on file, answered
                  or only sent
  refused_day.py  what a refused procedure is worth beside the patient's others of that day: whole as the day's dearest, at the payer's
                  share for a later procedure otherwise
  twin_lines.py   a line refused as a copy of another line of its own claim: the second or third lesion, and the modifier that says so
  followup.py     a visit or a procedure refused for another surgery of the patient: which surgery, and the modifier that answers it (57,
                  25, 24, 58, 78 or 79)
  surgery_package.py  a refused visit, or a strap, beside a surgery: the claim names another problem, so the step names it; or only what
                  the surgery treated, so the step says what the note has to show. Nothing is owed only where the claim's own words
                  say so (aftercare with no other recent wound, 57 for a small procedure, the dressing of its wound)
  new_patient.py  a new-patient visit of a patient seen within three years, and what the payer's lower price for it means
  unanswered.py   a claim no payer answered, never sent, or refused before the payer: where it stands, whom it was sent to by the
                  newest claim file, its first-filing limit and the exact next step
  on_patient.py   what an insurer files under the patient's group (PR): the patient's own part of a price, a fault of the claim (nobody's to bill
                  the patient for), or a refusal, which is always listed, each with who should pay and what to do
  medicaid_second.py  what a Medicaid plan that comes second still owes of the share another insurer's payment left, by its own answers:
                  its price less the first payment; nothing on a clinician it does not take, which is the owner's enrollment question
  cancelled.py    a claim the practice cancelled (a void): finished only where EMA charges the service no more, or another claim for
                  it took its place; else it stays listed: bill the service again, or let it go
  what_worked.py  what came of sending a refused claim again, counted from the practice's own claims and remittances by insurer, reason and kind
                  of service: the line "What worked before" on a refusal's page, and a Medicare refusal not given up while a new claim is paid
  usual_limit.py  a payer's time limit nobody has confirmed closes nothing by itself: past it the item stays open for a year, says what is
                  known and names no day to act by
  silence.py      an item listed only because nothing came back is work once EMA's reports run to the day its answer was due; until then
                  it cannot be checked, its dollars showing, and it comes back by itself; and how long each payer's claims usually sit
                  in EMA's print batch
  story.py        each item's story (every event on its line, from the 835s and EMA, with a balance that reconciles to the cent or shows the gap), its verdict and its exact next step; never from EMA's claim status alone
  rarely_paid.py  codes a payer almost never pays: why this payer does not pay this code (the run's evidence from the store, and the payer's published rule researched by hand in data/payer_code_rules.json, public facts only) and what the note or the claim must show
  routes.py       how each item's request reaches its payer, easiest accepted way first (payer_routes.json: the researched table of each payer's portal, fax, mail and phone routes per request type, with sources, checked 2026-11-28): the drawer's route card, its fields filled from the store and the PRACTICE_ settings, never invented
  insights.py     what Today and Bigger wins say: kinds of work, the plan, the data checks (the TriZetto feed's among them)
  flags.py        the flags in one table (SKIN SUB, 77600 RADIATION, RADIATION, BILL THE PATIENT: label, sentence, the one press that
                  takes a flagged item off the list) and the default order, Most likely to win (certain wins, then each rate weighed
                  by its cases); a label and an order only, every list, page and Ask reads them from here
  mistakes.py     "Already worked or paid?": a person's report that an item was listed by mistake (item_reports), its state rule, its undo, the Results tab's Listed by mistake with its patterns and similar items, the hint on items like it, the weekly line and the bundle's counts
  every_dollar.py every dollar on the remittances in one named place, from the raw rows: four accounts that close to the cent, who holds the money that needs someone, and what nobody is working
  every_dollar_report.py what that check found, kept run after run and week by week, and its words on Results, Today and the alerts
  claim_verdicts.py what the last analysis decided on every claim no payer answered, one row a decision, for that check to read
  missing_remits.py remittances that never came: a payer's days and stretches without any, the weeks of claims nobody answered, the days most payers' files are missing, and weekends nobody downloaded; and the days whose claim files are missing
  results.py      the Results tab's figures, by fixed rules and each with the exact items behind it: money recovered through RemitWatch (paid after someone worked the item in RemitWatch; money that came back with no work there is shown apart and never counted as RemitWatch's), lift against similar unworked items, ROI, work done, spot checks, and the scoreboard's weeks since Jan 1, 2026 (items worked, money back, lost to deadlines, given up)
  practice_collections.py the Results tab's Collections panel: the practice's money by the month EMA posted it and by payer (EMA's Production report), EMA's A/R by age, by who owes it and insurance's by payer group, each report's as-of date, every dollar reconciled to the posting ledger
  ratebook.py     the Insurers page's averages by payer and code: allowed and collected per unit by code, payer and plan, the gap's reason, every line reconciled
  insurer_map.py  what every insurer and plan pays for each code: the tables behind the Insurers page, made after an analysis on the server, and the limits and words all its parts share
  insurer_map_read.py the insurer map's readers: every figure of the Insurers page, its meeting sheet and Ask
  insurer_moves.py a part of the map: where a price moved inside a year, the prices that moved in the last 12 months, and the plans that began to pay
  insurer_signs.py a part of the map: the signs that a clinician is not set up with a plan
  insurer_center.py a part of the map: the surgery center's own fees, from EMA's books
  insurer_names.py the practice's own names for plans: a person's word, kept apart from the map and through every analysis
  contracts.py    the practice's contracts with insurers: the prices agreed, read from a file or given as a percent of Medicare's fee, and whether each payment was what was agreed
  api_contracts.py the endpoints of the contracts on the Insurers page
  contract_questions.py the owner's contract questions on the Worklist and Contracts, put together: one row for each price list, opening to its codes
  token_drug.py   a drug billed at a token charge on some doses, and at its price, and paid, on others: a question for the owner per drug and payer
  activity.py     what each clinician did: who rendered each visit, patients per clinic day, panels, levels, allowed per patient
  calculator.py   the collections calculator's figures, and the ASC final rule view's (asc_rule)
  pfs.py          global periods and multiple-procedure indicators from CMS's physician fee schedule file (generated)
  mpfs.py, ascfs.py  Medicare physician fee schedule and ASC payment tables for the dermatology codes (generated)
  ascrates.py     Medicare's ASC rates (CMS's addenda, worked as ASCA's calculator works them): every code, every county, both years (tables in cms/, generated by scripts/build_ascfs.py from CMS's own files)
  alerts.py       what changed since the last look
  appeals.py      letters and correction instructions
  notes.py        visit-note review and appeal packet (PDF, email)
  modmed.py       ModMed EMA through its certified FHIR API: the visit note for a claim (signed sign-in, search or Bulk FHIR export; the patient by two identifiers)
  fax.py          the fax line (SRFax): one sending site, cover sheets, follow-ups, payers' faxes read and tied to their items
  lessons.py      suggested templates: what the note reviews found missing, by code, and the EMA template Claude writes from it
  trizetto.py     remittances read straight from TriZetto's SFTP server (read only; a refused password is held for a day)
  pipeline.py     the cycle, its lock and the scheduler (a host with a disk)
  cloud.py        the same cycle for a serverless host: store in memory, saved to a state folder, time-boxed runs
  state.py        the state folder (Dropbox, or a local directory for tests)
  archive.py      retention and the cold archive: old, settled bills leave the store for compressed files the daily run never reads (so its memory stays flat), and come back whole when new data names them
  runlog.py       run manifests, the event log, the decision log of automatic changes to items, the one scrubber every log line and error message goes through, and where the logs live and for how long
  repair.py       self-repair by fixed rules when an operational step fails (a network call tried again, a file that cannot be read held, a derived table rebuilt once, a lock left by a dead run removed); it never edits its own code
  selfcheck.py    the checks after every run (safe mode keeps the last good worklist when one fails), the self-regulation of memory and time, the weekly self-audit, the track record, money given up without a decision, what the app cannot see in dollars
  diagnose.py     the diagnostic bundle: a run's logs, errors, checks and repairs in one zip with no patient data, for whoever finds the cause
  actions.py      status changes and acknowledgements, applied to the store or written to the journal
  runtime.py      which of the two modes is in effect, and what the host offers
  dropbox_sync.py Dropbox client (refresh token, cursor deltas, downloads, uploads)
  report.py       summary report and email
  api.py          FastAPI endpoints
  api_ema.py      the EMA pages' routes: Today's EMA figures, the Data tab's EMA panels, the owner's write-off policy page, the reconcile summary and its CSVs
  api_results.py  the Results tab's routes: its figures, the exact items behind each, the owner's minutes and costs, the daily spot checks
  api_insurers.py the Insurers page's routes and those of the map's parts, behind the owner's password
  api_uploads.py  the Upload page's large files, sent in pieces that carry on after a break (both hosts), and its checklist of the five EMA exports
  api_ops.py      the Data tab's panels of what runs by itself (Running on its own, Logs and diagnostics, Store size and memory), the diagnostic bundle, an item's "Why did this change?", reopening an archived claim
  api_chat.py     Ask: a signed-in person's question about the data, answered by a model that runs the dashboard's own counts and lists (nothing logged, nothing changed), and the documents it makes, whose tables the server writes
  ask_query.py    Ask's open door: read-only SQL over the store under SQLite's authorizer, reading what the person asking may see on the pages
  name_mask.py    the patients' names Ask masks in a typed question where the site hides names, learned from the whole store (the names of the bills the archive took too) and kept as keyed hashes in the dashboard's copy; a serverless site whose copy has none waits for the next run
  ask_status.py   Ask's tools for Today, the Data tab with the banners every page shows, and the Alerts page
  ask_items.py    Ask's tools for one item as its panel shows it (its next step, history, faxes and way to the payer; what a reason code means), a payer's rules and the Faxes page, and the Providers tab
  ask_rates.py    Ask's tools for what payers pay (the averages by payer and code, the Contracts table, Bigger wins) and the analysis pages' counts (Who & what, the Overview, Findings by payer and clinician, trends, denial causes)
  ask_money.py    Ask's tools for the Fees & takebacks tab and the payments behind it, and the Write-off policy page with the money given up without a decision
  ask_collections.py Ask's tool for the Results tab's Collections panel: the practice's collections and its A/R by age
  ask_insurers.py Ask's tool for the Insurers page: what each plan pays, on how many payments, and whether that is under Medicare's fee, who pays the least for a code, the insurer to start with, what changed since the year before, what each clinician is paid at each office and the payments behind a price; the contracts on file, the prices that moved and the new plans, the clinicians a plan may not have set up and the surgery center's fees; and the same views as a document's tables, the meeting sheet's half for the insurer included
  ask_pages.py    Ask's tool for the pages no other tool reads: the Progress tab, the Data tab's What is loaded, EMA panels and missing remittance weeks, the Faxes page's appeal-everything batch, Listed by mistake, the team's week, the visit notes appeals wait for, and the Calculator with Medicare's ASC rates
  static/         dashboard (index.html, today.js, desk.js, features.js, claim.js, faxes.js, providers.js, chat.js for Ask, insurers.js for the Insurers page with insurer_moves.js, insurer_signs.js, insurer_center.js, contracts.js and rates.js (the averages) for its other pages, results.js for the Results tab, every.js for its panel of every dollar, data.js for the Data tab, ops.js for its panels of what runs by itself, policy.js for the owner's write-off policy page, calc*.js, lab*.js, asc*.js), the setup checklist (setup.html), the Upload page (upload.html, upload.js), the shell all three share (shell.js: the places, the health pill, the theme, Search and go to) and the big-change banner all three show (swing.js); one stylesheet (rw.css), the Inter font (fonts/), the icon sprite (icons.svg) and the brand mark (brand/), all described in docs/DESIGN.md; no build step
  cli.py          cycle | weekly | sync | ingest-835 | ingest-ema | link | detect | activity | alerts | ema-reports | stats | serve | oauth | modmed-key | modmed-check | prepare-appeals | send-appeals | fax-cycle | import-cloud | compare-cloud | accept-store | backup | diagnose | self-audit | archive | archive-restore
api/index.py      Vercel entry point
vercel.json       one function behind every address, one daily schedule (the fax line at 15:43 UTC); no analysis runs there on a schedule
public/           robots.txt only: Vercel serves nothing else from the repository
Dockerfile, docker-compose.yml  the server's image (it keeps the commit it was built from) and its two services (the app, Caddy)
scripts/          build_mpfs.py and build_ascfs.py (CMS tables), leak_report.py (docs/DATA_FINDINGS.md), cloud_bench.py
docs/             operations, the server runbook, AWS and Vercel setup, the TriZetto request, findings, missing data, research summary and raw research notes
deploy/           container entrypoint, Caddyfile, cron example (only for a host that does not keep the dashboard running), the AWS template and settings script, auto-deploy (script, installer, systemd timer)
tests/            synthetic-fixture tests (no patient data); stand-ins: fakes.py (Dropbox), fake_sftp.py (TriZetto), fake_fax.py (SRFax), fake_modmed.py (ModMed's sign-in and FHIR API)
```

## Already worked or paid?

Every item on a list has the button "Already worked or paid?" in its panel, and on its row in Work wherever the list
has room for it whole beside the item's code (on a desk with no panel open). Beside the docked panel, on a narrow laptop
and on a phone the row keeps its words and the Skin substitute tag whole, and a phone's card keeps its two lines: open
the item and press the button in its panel. One click on a choice says why it should not be there: already worked with
nothing more to do; already worked and waiting on the payer (with a follow-up day, 30 days unless you pick another);
already paid (by this payer, another payer or the patient); paid right, nothing is owed; the patient's to pay (billed
to the patient); not owed for another reason; or something else (say what in the note). A note is optional for the
others. The item leaves everyone's list at once, as your decision, under your name: Paid with $0.00 recovered, or Sent
for "waiting on the payer". No later run overwrites it. A waiting item comes back to Work now on its follow-up day unless
the payer has answered since; a payment from the payer after it closes it as Paid, as for any item a person marked Sent,
and from then on the payer's Paid stands ("Put it back on the list" is no longer offered for it). "Put it back on the
list" in the item's panel undoes a report while it stands, and both stay in the item's history; neither then counts as
anyone's work.

A report is never money recovered, written off, lost or given up, and never work sent or paid: the Results tab counts it
apart under "Listed by mistake", by reason, week by week and by pattern, with the items like it still on Work now. Today's
"Sent or paid this week", the Progress page and the weekly email's items by status leave it out of what was sent and paid
(Progress and the email show it on a line of its own). An item like one a person reported (the same reason, payer group,
code and group of the payer's reason) carries a hint under its row and in its panel: "A person said a similar item was
already worked or paid on (day) (what they said). Check EMA first." The hint changes no state, rank or amount. A spot
check answered "already worked" or "already paid" reports its item the same way, and an answer that reported nothing (the
item was on no list by then) still counts and still gives the hint, on both sites. The note stays in the store with the
item's history: never in a log, a run manifest, the weekly email or a diagnostic bundle.

## Who is working

Each person picks a name once per computer (the card at the foot of the sidebar; a first name is enough). The name is
kept with what they do, in the item's history, and shows as "by <name>" on Work, in the item's panel, in its history and
in the team lines on Results. It is a label, not a sign-in: nothing checks it, anyone signed in can type any name (a
colleague's too), and it gives no right. The owner's actions still need the owner's password, whatever name is chosen.
Scripts may send the name in the `X-RemitWatch-Person` header (URI-encoded). Names are never written to a log, a run
manifest or a diagnostic bundle (the scrubber in remitwatch/runlog.py masks them, one-word names too).

## PHI

The store, the Dropbox mirror, the uploads, the backups and the appeal packets contain patient names, member numbers and dates of service. `data/` is git-ignored. Every site serves no data until `REMITWATCH_PASSWORD` is set; run it behind HTTPS with the shared login and keep the host under a BAA. With `REMITWATCH_SHOW_PHI` off (the default) the screens show initials and placeholders, the CSV export has no patient column, and each finding carries the claim ID to look the patient up in EMA. With `REMITWATCH_SHOW_PHI=1` the work queue, the search box, the claim detail and the CSV export show the patient's name and member number to everyone who can sign in. Off is a setting for the screens, not a barrier: the packet PDF carries the name and member number for every login, because the payer needs them, and dates of service and claim numbers are served either way. So the long random password and the BAA are needed in both settings.

Where patient data goes, and under which agreement:

- Anthropic (the practice's BAA, signed November 2026): the visit-note review sends the note's text, with the identifiers known from the remittance and common identifier patterns removed (`REMITWATCH_NOTE_SCRUB=1`, the default); a scanned note has no text to clean and is sent only with `REMITWATCH_NOTE_SEND_SCANS=1`. Every fax a payer sends back goes to Claude whole, as a PDF, to be read: it carries the patient's name, member and claim numbers and dates. Each billing note on EMA's A/R report is sent once to be read into fixed facts, with the line's own patient name, record number and claim numbers, anything shaped like an id and every date taken out first (the dates go as tokens the answer names); the note's text is never kept. "Write the EMA template" sends only codes, payers and what notes lacked.
- SRFax (its own BAA, signed before the `SRFAX_` settings are added): each appeal packet faxed carries the letter with the patient's name and member number, the visit note and the remittance evidence; the cover sheet names no patient. Payers' faxes come back through it. Only numbers a person saved are used.
- ModMed EMA: visit notes are read from its FHIR API (read only); a note stays in memory or in the appeal packet built from it.
- Email: an appeal packet goes only to an address in `APPEAL_EMAIL_DOMAINS`, through the practice's mail service (under its BAA). Alert and summary emails, the chat webhook (`ALERT_WEBHOOK_URL`) and the deploy's failure messages never contain patient data.
- Dropbox (a BAA on its team plans): the remittances and EMA exports, and on Vercel the whole store, the packets, the journal and the files uploaded there, in the state folder.
- On the server, files uploaded by hand stay in `/data/uploads` and `/data/incoming` (owner-only) and the daily copies of the store in `/data/backups` (owner-only), all on the encrypted disk and in its daily snapshots. An export or remittance file never leaves the server; a visit note leaves it only inside its appeal packet and for the review.
