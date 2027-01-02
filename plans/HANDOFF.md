# Handoff: where the work stands and what comes next

Keep this file current. Whoever works on RemitWatch next (any Claude session, on either account) reads the owner's rules
in `CLAUDE.md` (at the repository's root, on main), then this file: section 00 and the newest block ("Now") first.
Everything below the "Released" blocks is history, kept for background. `wip/plans:plans/README.md` holds the original
plan, briefs and research.

Last updated: 2 Jan 2027, 13:45 UTC (the "Now" block: rules 2.32 are live, tested on 25 past days; 2.33 is being written; the staff's files are awaited).

## 00. Two sessions take turns (read this first, every time you resume)

Since 15 Dec one session at a time works on `claude/epic-davinci-imb6tj` (the Now block), which holds everything
`claude/serene-rubin-kr4sui` held: fetch it, and push to it once the checks of the progress file's step 2a pass
(`plans/progress/money-gaps.md`). It runs on the personal cloud environment `Billing-Optimizer`, which the owner picks
when starting the session (its step 1 says why a running session cannot move there). The two branch names below are
history.

The owner alternates two Claude sessions as their usage limits run out. Either can stop at any moment, so:

- **One integration commit, two names** (history, until 9 Dec). `claude/ecstatic-fermi-orfcgo` and
  `claude/epic-davinci-imb6tj` always point at the same integration commit. (On 29 Nov `claude/epic-davinci-imb6tj` is
  behind, at 7b2aeb0: the session that owns it fast-forwards it when it resumes.) On resume: `git fetch origin`, then
  fast-forward your branch to whichever of the two is newer (they never diverge; if they ever do, merge, never
  force-push). After every merge, push the result to both names.
- **Every unit works on its own `wip/<unit>` branch** (its own worktree), commits at each milestone, saves its work at
  least every hour and pushes it once the checks of the progress file's step 2a pass (on money-gaps: `wip/save.sh`,
  those checks, then the push), and keeps its exact state in `plans/progress/<unit>.md` on that branch: what is done,
  what is half done (file and function), the next command to run, and the numbers measured so far. A unit that
  stopped mid-way is resumed by checking out its branch and reading that file.
- **"Start here" below is the truth about who is doing what.** Update it when a unit starts, stops or merges.
- **Private data is never in git.** Rebuild it with `plans/tools/world/README.md`, "Downloading" (the store image is
  `/RemitWatch-state/store.sqlite.gz` in Dropbox, the four EMA reports are in Dropbox too): about 30 minutes. Every 837,
  for the measure, takes about an hour more (`plans/tools/world3/README.md`).

### Now (2 Jan 2027, 13:45 UTC, session on `claude/epic-davinci-imb6tj`): rules 2.32 live

**Start here.** Rules 2.32 are on main (525988f6, live since 13:25 UTC on 2 Jan; /api/health says which commit the server runs). **The billers have not started, and must not until newer reports are read** (the
staff's files: nothing had come by 13:25 UTC on 2 Jan). The freeze of 31 Dec stays lifted: the files on hand are the training and test set ("How the past days are used", below). The next version is being written ("What comes next").

**How 2.32 came about.** RemitWatch was run as if it were the end of 20 past months (Sept 30, 2024 to Oct 31, 2026), and every service an insurer paid later was looked up on that day's lists. What was missing was read bill by bill,
counted by kind, and became rules where the kind can happen again.

**What 2.32 changed**: `docs/OPERATIONS.md`, "What worked before, and refusals given up too early", says it for staff, and the note beside `DETECT_RULES` in `remitwatch/detect.py` for a reader of the code:
1. **The record of what worked** (`remitwatch/what_worked.py`): for every insurer, reason (with its remark first) and kind of service, what came of sending the claim again with a modifier added or taken off, other diagnoses or another
   order of them, another place of service, an authorization number, nothing changed, and with no new claim. `keep(det)` puts it into each item's evidence; `words` is the line on its page; `due` keeps a Medicare refusal open until a year
   after the visit where such a new claim was paid most times.
2. **A visit Medicare Kentucky took for a routine exam** (reason 49): every visit whose first diagnosis was counseling was refused (72 of 73), and a new claim with the skin problem first was accepted 14 of 14 times. The item stays under rule
   `bill_patient_denial`; `answer_steps.exam_again` says whether the claim names a problem, and ModMed's own write-off or the next insurer's contract no longer finishes it. A person's write-off, a payment and the patient's own payment do.
3. **What a line lacked can be added at Medicare for a year** (`states.windows`, `states.medicare_reopening`, `answer_steps.clerical`): 34 items given up after the 125 days to appeal came back.
4. **A first insurer's silent $0 hidden behind the second one's refusal** (`ema_checks.ema_denials`, `_later_payer_answers`, `_its_second_insurers`).
5. **An answer an insurer took back with nothing in its place** is no answer to a claim sent again (`Detector._837_resends`). None open today.
6. **A second insurer's $0 that names no payment of the first one's for one service alone** had read the first one's refusal (`Detector._names_no_payment`, `selfcheck._names_no_payment`, audit version 17): two shares of one
   supplement, $36.95.
7. **The kind of work of a late row that takes Medicare's reopening** is "Fix and resubmit", never an appeal (`insights.LATE_FIX_KINDS`; today.js, appeals.py and the fax send read the same).
8. **The weekly check** dates a line by the item that holds it while that item is open (`_Facts.dated`).

**Where the list stands** (the same data: remittances to Dec 9, ModMed to Nov 20): the billers' list is 2,477 rows, $224,896 (2.31: 2,425 rows, $221,222). 52 rows came on, $3,674, and none left: 27 refused visits that lacked modifier 25
($1,845), 19 visits taken for routine exams ($1,346) and six single ones ($483). The owner's list (525 rows) and the other lists (228) did not move. Each new row was read whole against its raw rows before the release; two of the first
52 were false ($279) and led to a mend (point 4: the second insurer's payment that ModMed had not posted yet).

**The proof.** A second run on its own result moved nothing. All 3,230 open pages were drawn and compared with the live version's: five steps changed, all five read and right. The 972 letters are the same. The weekly check
finds 97.6% of the services with recoverable money on a list and 97.3% of the list right. February 28, 2026: 287 of 301 services (95.3%) and 98.6% of the money on a list beforehand; April 30, 2026: 568 of 581 (97.8%) and 99.4%: both
as before. GitHub's twenty parts passed (run 53299187739) on the local commit ef7829c5, whose tree is main's.

**How the past days are used.** `plans/tools/pastdays/README.md` says how a past day is built and scored. Scored so far, both halves together (services on a list beforehand of those insurers paid later; the money):
| Day | Services | Money | | Day | Services | Money |
|---|---|---|---|---|---|---|
| Sep 30, 2024 | 626 of 798 (78%) | 89% | | Sep 30, 2025 | 441 of 480 (92%) | 99% |
| Oct 31, 2024 | 635 of 804 (79%) | 91% | | Oct 31, 2025 | 176 of 192 (92%) * | 98% |
| Nov 30, 2024 | 524 of 664 (79%) | 91% | | Nov 30, 2025 | 389 of 407 (96%) | 98% |
| Dec 31, 2024 | 526 of 634 (83%) | 96% | | Dec 31, 2025 | 221 of 233 (95%) * | 98% |
| Jan 31, 2025 | 590 of 722 (82%) | 93% | | Jan 31, 2026 | 418 of 449 (93%) | 98% |
| Feb 28, 2025 | 578 of 746 (78%) | 93% | | Feb 28, 2026 | 287 of 301 (95%) | 99% |
| Mar 31, 2025 | 503 of 652 (77%) | 91% | | Apr 30, 2026 | 568 of 581 (98%) | 99% |
| Apr 30, 2025 | 480 of 617 (78%) | 90% | | May 31, 2026 | 443 of 459 (97%) | 99% |
| May 31, 2025 | 459 of 587 (78%) | 91% | | Jun 30, 2026 | 239 of 251 (95%) * | 100% |
| Jun 30, 2025 | 402 of 530 (76%) | 87% | | Jul 31, 2026 | 195 of 201 (97%) * | 100% |
| Jul 31, 2025 | 404 of 531 (76%) | 91% | | Aug 31, 2026 | 341 of 362 (94%) | 98% |
| Aug 31, 2025 | 414 of 487 (85%) | 97% | | Sep 30, 2026 | 96 of 107 (90%) * | 98% |
| | | | | Oct 31, 2026 | 208 of 223 (93%) | 98% |
(* one half of the claims only, scored with 2.29.) The days of 2024 and early 2025 score lower for three reasons that are no gap of the rules: ModMed's report holds no visit before 2025, so nothing says who the second insurer was; one drug
(J7345) that Medicare Kentucky priced too low for 20 months and corrected by itself; and payments by checks that never reached the files. Every miss of eight dates of 2025 (292 services, $16,034) was sorted so, and all but six
small ones of the other kinds were read. **These days are used up as proof. What a past day can never show is money nobody ever corrected**: for that only arithmetic helps (what an insurer left unexplained), which is what comes next.

**What comes next: rules 2.33.**
1. **The patients' shares ModMed wrote off by itself.** A share the second insurer puts on the patient, a yearly deductible a supplement leaves without a word, and a share with no second insurer on file are sometimes closed by ModMed's
   posting rule, with no person's decision and no bill. On visits of the past year about 43 services, $2,455, stand on no list; patients pay about nine of ten such shares when ModMed does bill them (292 of 325 at one supplement).
   Design: one question for the owner per year of posting, with every service listed (the model: `token_drug.py`), which shrinks as shares are billed, paid or written off by a person. Left out: members with Medicaid or a Qualified
   Medicare Beneficiary's remark, a second plan's own price, Medicare's price as second payer, the payment vendor's fee (OA-274 on one line of a check), the federal cut, a person's posting, the owner's codes, money under $1.
2. **A second insurer that pays less than the first one left, and says nothing about it.** Payers that settle Medicare's whole share do so on 98 to 100% of bills (12,772 bills of Medicare Supplement carriers, 98.0%). Two carriers once paid an
   exact 84% and 75.6% of every share for a while ($539 on 165 services in August 2025, $1,102 on 128 services until July 2025); ModMed wrote the rest off. Four $0 answers of Humana's supplement of July and August 2025
   ($99) put the share into the contract column by mistake, and it corrected four others. Design: one row per payer and year that lists its services (the model: `OLD_FEE_SCHEDULE`, one request for many claims). Read bill by bill, never line
   by line, and count ModMed's payments too: a check can have paid that never reached the remittance files. Exceptions: a visit's copay of $20 (supplement plan N), half of the share (plans K and L), answers of the difference alone, a
   commercial plan's own price. Nobody has confirmed how long Kentucky lets a practice ask (24 months by KRS 304.17A-708 as quoted on search pages; whether it holds for supplements is open).
3. Then the small kinds in "Measured, and left".

**Measured, and left** (services or refusals over three years; nothing large is open today):
- **Medicaid's refusals of a share beside another payment**: Indiana's CO-16 was paid later 24 of 27 times, CO-22 5 of 5. None open today. `Detector._second_share_denied` leaves Medicaid out; let in only reasons that can be put right.
- **A second plan of the same insurer**: three shares were never sent, $110; the owner knows of two.
- **"No coverage on the day"** (the owner's decision of 7 Dec: the patient's). Anthem's PR-200 sent again was paid 35 of 45 times, left alone 12 of 44. Nine such items of the past year, $1,785. Ask the owner whether the first step should
  be to check eligibility and send it once more.
- **Medicare Kentucky pays a visit with modifier 24 and takes it back about a week later** (CO-B15): 29 visits; 4 of the 5 sent again were paid, and 15 that nobody touched stay unpaid. Expired today $373, though a new claim could go until a
  year after the visit.
- **J7345 at the old price**: Medicare Kentucky never corrected its tubes of Oct 2023 to July 2024 (about 60 tubes, about $2,700). Only a reopening for good cause could bring it back: one letter, the owner's question. Some Medicare Advantage
  plans copied the old price; Humana's time to dispute its own of August 2025 may end in February 2027. Add up every tube's standing payments first.
- **What an insurer always refuses** (stop it before the claim goes out): Medicare Kentucky's visits with counseling first; Humana Medicare Advantage J7345 with modifier JZ (26 of 26 refused, 0 of 6 without it) and visits with 57 (168 of 183); Medicare
  Indiana 88305 with no modifier (22 of 22); Medicare Advantage plans that want an authorization for G6001. One page for the owner.
- **One reason, several rules: the remark tells them apart.** Visits refused 97 at Anthem: with M144 other diagnoses were paid 12 of 13 and the same claim 1 of 7; with N19 modifier 25 was paid 7 of 8. Procedures refused 97 at Humana Medicare Advantage: 79
  was paid 18 of 18 alone, 0 of 2 beside M15. `what_worked` reads the remark first for that reason.
- **The closing rules on past days**: of 4,011 services closed by a later answer 0.8% were paid again later; `surgery_package` 3 of 20, and it stays; of the owner's hidden codes 77600 and 96904 insurers later paid 83 of 392 refusals, $35,522 (the owner's decision stands).
- **Small kinds of misses**: a second lesion refused as a copy on a claim Medicare had split while our claim file is missing; its share refused as a copy on a replacement claim; a second insurer that paid, took it back with "nothing left" and paid
  again; a coinsurance a second insurer puts on the patient (PR-204: 31 of 70 paid later, mostly within 41 days).

**What the site's own checks do not know** (left on purpose): the check of every dollar does not know that a second insurer read the first one's old answer, and it calls a rest that a second insurer left without a word the patient's share; the
weekly check's list of unanswered claims does not know an answer that was taken back (no open case: 60 services read).

**Questions the owner has not been asked yet**: the patients' shares (with 2.33), the eligibility step, the J7345 letter, the page of what insurers always refuse, and how their older decisions are kept since 2.29 (a limit nobody confirmed orders and
warns but closes nothing within a year; a claim cancelled with nothing in its place comes back; a second insurer's takeback is settled by a payment or a person, never by ModMed's own closing). Asked and open: TriZetto's login for RemitWatch, and
the sheet of the 80 rows closing January 5 to 15.

**Lessons of 2.32.** Read new rows before giving the owner their number: 2 of 52 were false. Let GitHub run the whole suite before believing a change: two candidates failed in old tests that no neighbour run had shown, once over the words of one
sentence. A full disk loses a run without a word (an empty out.txt): look at `df -m /` before every whole run, and let test runs delete their folders (`-o tmp_path_retention_policy=none`). ModMed's balance of 0 is no proof that
a share is settled: its posting rule takes a second insurer's CO-45, OA-23 or PR-96 off by itself.

**The code of the work** is saved with its history as a bundle on this branch (plans/progress/money-gaps/, c63f681b, and the candidate itself in ci/ref.bundle, 27d233ee). The workflow's push trigger is off again: to test the
next candidate, put `on: push` back for `plans/progress/money-gaps/ci/ref.txt` and push a new ref. A failed part cannot be run again (GitHub refuses it here): push a new candidate.

### Before (2 Jan 2027, 09:26 UTC): rules 2.31

**What 2.31 changed**: `docs/OPERATIONS.md`, "A share a second insurer paid and took back", says it for staff, and the note beside `DETECT_RULES` in `remitwatch/detect.py` for a reader of the code:
1. **A share a second insurer paid and took back**, which nobody has paid since. Its check names the claim and one sum, no service: `Detector._share_short` compares what it took, service by service, with what its
   newest answer says it pays (`_emit_share_taken_in_part`). A check that prints a claim as paid and keeps the same money back: `_kept_beside`, only where no other payment of the claim is on file. A second lesion's share
   taken back while the first one's stays: `_another_units_share`. An entry with the insurer's own claim number is taken from that claim of the visit (`_place_takes`, `number_of`).
2. **ModMed closing a line by itself settles no such share** while the insurer can still be asked (`states._share_back_in_ema`, `patient_side_in_ema(back=)`): a payment does, or a person's write-off. What the patient has
   paid of it comes off their bill (`states.share_to_bill`).
3. **A line printed with a period of one day is of that day, in every module** (`store.own_days`, run at the start of detection and before the map of ModMed's visits is made, MAP_RULE 5): 10,269 answers of supplements in
   three years, $338,296, that an item's state, its page and the map did not see.
4. **The weekly check reads these shares by itself** (audit version 16, `selfcheck._cov_shares_taken`), visit by visit, without detection's ledger. A second plan that answers its refused claim again under the first
   insurer's claim status has answered the share (`_Answers.second`).
5. **The check of every dollar** has a part for them (`share_taken`, version 6), adds up a claim's payments (`_adding_up`), and knows a supplement by both of its printed names (`_one_company`).
6. **The site notices an insurer's new name** (`selfcheck.check_payer_names`): over three years of files it would have named Humana's alone.
7. **The care of a surgery's wound is work** (10140, 10180, 12020, 12021, 13160 refused inside the 10 or 90 days): the closing rule K15 (`once.inside_global`) is gone. It came from one read in December. The practice had sent all
   six older refusals again with 78, 79 or 58, and all six were paid ($1,520). One was open and hidden (13160, $598).
8. **CO-B7 from a payer that pays the clinician for the rest** (`stakes.paid_near`, page kind `this_service`): three other services or more paid to the same clinician within 31 days, and no remark that names an enrollment.
   Medicare Kentucky paid 87 of 96 such refusals later, 12 by itself. The page asks it why, and names the surgery before a wound's care (`patient_days.surgery_before`).
9. **Two waits that had no end.** `ema_checks.unanswered_claims` left a claim "unseen" while its payer had posted nothing for 30 days; a plan that seldom posts never does, so its claim is listed once it has waited 90 days
   (`_posts_every_month`). And a payer that pays by paper check was waited for as long as its slowest checks took, 133 days for one: 90 at most now (`stakes.no835_lags`).
10. **The check of every dollar reads ModMed's own postings of a second insurer's answer** (`_second_in_ema`): 31 false alarms fewer, none new. And a payment came on its remittance's day, however late ModMed posted it
   (`states.paid_after`).

**Where the list stands** (the same data: remittances to Dec 9, ModMed to Nov 20): the billers' list is 2,425 rows, $221,222 (2.30: 2,422 rows, $220,559): the wound closed again ($598), a pathology reading whose plan pays by
paper check ($65) and a visit nobody answered in 150 days (no usual price). Ten rows, $343, came onto the other lists: $141.98, $26.16 and $24.50 of Humana's
supplement and its Medicare Advantage plan, and seven shares a supplement's own check kept back ($150.65). Each was read whole against its raw rows. The weekly check's own reading and the list name the same shares.

**The proof for 2.31**: a second run on its own result moved nothing on any list. February 28, 2026, a day nobody had looked at: 286 of 301 services (95.0%) and 98.4% of the money. GitHub's twenty parts passed (run 53274132723). The other days' scores stand in the block above.

**Left on no list after that:**
1. **A share a Medicaid plan refused beside another insurer's payment: read whole on 2 Jan, no rule needed.** Most such refusals (CO-24, OA-18) come after the member's managed plan had already paid. The check of every
   dollar names six inside a deadline, all Kentucky, $101: its own price leaves nothing, or it does not know the clinician.
2. **A second insurer that puts a coinsurance on the patient.** Measured, not built: after Medicare, reason PR-204 on a coinsurance alone was paid later 31 of 70 times, mostly by the insurer itself within 41 days; PR-27,
   PR-96, PR-275 and any deductible practically never. None open in time today. If built: a row only after about 45 days, page kind `answer_steps.share_not_covered`.
3. **What a second plan of the same insurer owes**: two shares never sent, $90 in all; the owner has been told both.
4. **Patients with Medicare and Medicaid whose share nobody sent to Medicaid**: mostly the enrollment question (the owner's list). A small rule is left: the remittance says the patient has Medicaid, ModMed has no second
   insurer, Indiana's plan takes the clinician (about 12 services a year).
5. Where ModMed holds one visit twice, a second insurer's whole refusal after a payment only ModMed shows gets no row of its own (an invented case; the weekly check names it).
6. **The check of every dollar does not know a deductible that only ModMed shows** (point 1 of 2.30): with the item taken away it names one of today's two, and takes the other for answered. The weekly check names both.
7. **Four small kinds of misses from the proof below** (about $66): a second lesion refused as a copy on a claim Medicare had split, where our own claim file of that day is missing (only such a case in a year; count the
   lines of the parts instead); a supplement that answers $0 with the whole charge under CO-45; a second lesion's share refused as a copy on a replacement claim; and a second insurer that paid, took its payment back
   with "nothing left" and paid again (twelve in three years, none open today).
8. **Refusals for "no coverage on the day"** are the patient's by the owner's decision of 7 Dec. Inside a year nine are open ($1,785). Over three years Anthem's commercial plan itself paid 39 of 150 such refusals (PR-200) later, mostly within a month and mostly once the claim went out
   with another member number; after PR-27 another insurer paid 108 of 177. A question for the owner: should the first step be to check eligibility again?
9. **A payment ModMed never posted makes no new row while the Production report on file is older than 14 days** (`ema_checks.unposted_remits`: an absence proves nothing then). Asked as of Dec 1 the rule lists 33 more; 31 of
   them explain themselves, and two are work ($37.41 and $281.39). They come on by themselves with the next report.
10. **A deductible a supplement does not cover beside the coinsurance it paid** makes no row while ModMed still holds it with the insurer (one, $58.43): whether it already sits with the patient is only in the full A/R.
Numbers 1 and 3 are named by the site's own check of every dollar. Two small lines stay named there on purpose: a surgery halved because a dearer one of the day was paid on a check whose remittance never came, and the $12 add-on of a visit whose payment was taken back.

**Claim files (837) still missing**: the app names them itself (Data tab): January 23, March 19, October 1 and 2, November 9, 18 and 25, 2026. The message written for the staff on 31 Dec names the October
days and the first two November days only, and it is not known whether it went out; the owner was told of the other three on 2 Jan.

**Lessons of this release.** Three readings that share one ledger share its blind spots: a check that reads the raw rows by itself found them at once, and named seven false ones first, so read every bill a new check
names before believing it. A new check has to run on the whole data, not only on tests: this one crashed there while every test passed. Break every condition on purpose: about thirty of 120 had no test, and two of them
were wrong. The neighbours' tests caught two faults in the new check that its own tests had not. Before calling a second insurer's share unpaid, read its rows that name no service, and what ModMed's posting of that very
check says: 31 shares looked unpaid and were all paid. A small copy of the store made for one bill (`mini.py`) had no A/R rows, so rules that ask for that report's day never fired in it: an item read "work" there and
"done" in the whole store; it keeps one row of each report now. The container was restarted once in the middle of the night: every background job dies, so look with `uptime` first.

### Before (2 Jan 2027, 04:05 UTC): rules 2.30

**What 2.30 changed**: `docs/OPERATIONS.md`, "What only EMA shows, and claims sent again", says it for staff, and the note beside `DETECT_RULES` in `remitwatch/detect.py` for a reader of the code:
1. **A first insurer's answer that only ModMed holds and that left everything to the patient** (a deductible), with a second insurer on file that never answered, is a row: `Detector._ema_first_paid(whole=True)`,
   `run_secondary_ema_alone`; a Medicaid plan that comes second is asked through `medicaid_second` (`_snb_ema_medicaid`).
2. **A payment taken back and made again on a check whose remittance never came**: what the new payment left is the share (`ema_checks.PAID_ANEW_SQL`, `_snb_paid_anew`, `_snb_heard`), a second insurer's refusal
   of it is listed (`_second_share_facts`, "alone"), one of the whole claim too (`_refused_after_first`), and what that insurer kept of its old payment for another service of the claim is no payment of this one
   (`_kept_for_another_line`).
3. **What a payer holds back of its own payment** (CO-253, CO-144, CO-237) is nobody's share (`ema_checks.own_cut`).
4. **Rows that hang on ModMed's visit alone** now read the practice's own claim files (`states._with_our_number`, `claim_numbers.by_link`): modifiers, authorizations, claims sent again.
5. **A claim sent to the first insurer again is none sent to the second** (`states._files_to_it`, `_left_the_share`).
6. **An item made and folded in one run** gets its final state in that run (`Detector._restate_closed`): a second run on its own result moves no row.
7. **One plan under two names** (EMA's name for Wellcare's Medicare plan and the remittances') is one payer: `ema_checks._family` translates by `codes.GROUP_TWINS`.
8. **A learned answer time over 90 days is not the payer's** (`ema_checks.LONGEST_WAIT`): 45 days are waited for instead. Two states' Medicaid programs read 276 and 210 days, one of which takes no claim after 180.
   The stored figure is kept beside it (`not_its_own`), and a page names a payer's own time only where it was measured (`story._usual_time`). A claim listed as rejected stays listed when its payer's time grows
   (`Detector._due_as_listed`).
9. **What the first insurer pays again is its own part**: a second insurer's refusal of the share was closed as "the work was answered with a payment" when Medicare took its payment back and paid the same again
   (`settled.paid_on_work`, `states._evidence`, `states._put_right`). No real row stood so.
10. **A claim taken back twice**: a second reversal of one claim number undoes what stood in between, never the payment of another claim number (`states._pair_reversals`).
11. **A letter only where one can be written** (`appeals.has_letter`): rows that hang on ModMed's posting alone have no remittance to quote, so their page names the payer's portal instead.
12. **One name for all of Humana's plans.** Since June 2026 every Humana remittance says HUMANA CARE PLAN. The name rules read that as its Medicare Advantage plan, its Medicare supplement's answers too (483 of
   them), so what ModMed held under the supplement was no longer the same payer's. Beside filing indicator 12 or 15 the name now means what HUMANA meant (`codes.named_group`; `insurer_key.product_of` asks it too).
   A reader that has the name alone (`normalize_payer`) still says Medicare Advantage, as most of those claims are.
13. **A payment an insurer took back for the most part is no answer that stands** (`Detector._share_said`): what it kept can belong to another service of the claim.
The weekly check (audit version 15) reads 1 to 3 by its own code (`selfcheck._paid_anew`, `_first_alone`, `_asked_behind`, `_left_by_ema`). It no longer calls refused what a second insurer's own answer put on the
patient, and it no longer overlooks that insurer's refusal where the first one had refused before it paid and no usual price is on file (`_cov_denials`).

**Where the list stands** (the same data: remittances to Dec 9, ModMed to Nov 20): 2,422 rows, $220,559 (2.29: 2,403 rows, $219,243). 20 rows came on ($1,965; 15 of them are radiation sessions UnitedHealthcare refused, see below) and one left ($650, filed too late). Every row that came on or went off was read by hand.

**A second run on its own result moves nothing**: 19,000 items, sixteen columns each, and 16,075 claim verdicts came out the same.

**The proof for 2.30**: April 30, 2026, a day nobody had looked at before it was scored: insurers later paid 581 services the files of that day could show as open; 568 (97.8%) had been on a list by then, and $77,920 of $78,360 (99.4%). 2.29 and 2.30 score the same there. All thirteen misses were read since: seven nobody could have known, one is the yardstick's own flaw, one is a rule of the owner's, four are real and small (about $66: point 7 below). Seven past days are used up now (their halves have been read): the next proof needs new days (February 28, 2026 and August 31, 2025 are untouched).

**Radiation refused for lack of authorization (G6001, UnitedHealthcare Medicare Advantage)**: 15 of the new rows, $1,606. None of 260 such refusals since July 2024 was paid later, so they stand at the bottom of the
list by their recovery rate. Nearly every claim carried the course's number. It is a question for the contract, or for the next course's request.

**Lessons of this release.** When two names become one, every figure looked up by name can change: reading Wellcare's two names as one plan gave it a learned answer time of 160 days, a listed claim left without a reason, and only the run's own
self-check ("vanished") saw it. Compare `claim_verdicts` and the run's counts as well as the list. Read every new item against its raw rows before a release, the ones on no list too: two kinds of wrong items (money listed twice, and the federal cut read as a share) passed every test and every
self-check, and were found only that way. Draw every letter again when rows come on: fifteen pages offered a letter the app refuses. Compare the state of every item, closed ones too, before and after a change in
`states.py` or `settled.py`: one closed row of $8.78 that moved led to a wrong pairing of reversals. Break each condition on purpose: three conditions no test saw hid real flaws. Run the whole suite, not only the files next to the change: sixteen cases of six older files failed that no neighbour run had shown. The insurer map's question 5 (which plan type a
remittance means) is settled by `codes.payer_group_kind` since 2.29. An insurer can change the name it prints overnight: look at names by payer id and month (`renamed.py` among the private tools). And a mend needs its
neighbours run as much as the change it mends: the first mend of the weekly check's reading of old refusals was too wide, and only the whole suite said so.

### Before (1 Jan 2027, 19:30 UTC): rules 2.29, the past as the test set

**The freeze of 31 Dec is lifted.** The owner, 31 Dec, 23:15 UTC: "it's not about 'stopping changing the rules' you have a massive training and test set, basically. But insurers operate on rules [...] I feel
like just by checking everything by hand, you should have been able to build a piece of software that checks for every potential pitfall and finds everything our billers need to work." So the files on hand are
the test: the site is run as of past days, and what insurers paid afterwards says what should have been on its lists. `plans/tools/pastdays/README.md` says how, and what has been read. Every miss that was real became a rule with a test. The written test on the staff's new files (`plans/tools/fairtest/README.md`) stays as an extra check.

**What the past days say.** Of what insurers paid for later and the files could show on the day, the share that was on a list, on the half of the claims nobody read:
| Day | 2.28 | 2.29 |
|---|---|---|
| 31 Oct 2025 | 161 of 192 services (83.9%), 93.8% of the money | 176 (91.7%), 97.8% |
| 31 Dec 2025 | 217 of 233 (93.1%), 92.8% | 221 (94.8%), 98.3% |
| 30 Jun 2026 | 237 of 251 (94.4%), 99.4% | 239 (95.2%), 99.5% |
| 31 Jul 2026 | 192 of 201 (95.5%), 99.3% | 195 (97.0%), 99.5% |
| 30 Sep 2026 | 96 of 107 (89.7%), 97.1% | 96 (89.7%), 97.8% |
| **All five** | **903 of 984 (91.8%), 96.1%** | **927 of 984 (94.2%), 98.7%** |

**What 2.29 changed**: `docs/OPERATIONS.md`, "What testing on the past added", says it for staff, and the note beside `DETECT_RULES` in `remitwatch/detect.py` for a reader of the code. The ones that moved the most
rows: a second insurer's part is no longer dropped on a time limit nobody confirmed (`usual_limit`); a second insurer's old "nothing left" answers only what was left that day (`second_payer`, `settled`); every
refusal put on the patient has an item (`on_patient`); a cancelled claim is finished only when something took its place (`cancelled`); a Medicaid plan that comes second is asked by its own record
(`medicaid_second`); a procedure a Medicare Advantage plan seldom pays in full is priced by its own share of Medicare's fee (`fee_share`); a second lesion is never closed by the first one's money (`twin_lines`,
`settled._every_lesion_answered`).

**Where the list stands** (the data on file: remittances to Dec 9, ModMed to Nov 20): 2,403 rows, $219,243. The live list of 2.28 held 2,125 rows, $207,874. Every row that came on or went off was read by hand, and so was every
changed amount.

**The site's own check of every dollar** (`every_dollar`) now leaves 99 services inside a deadline that it cannot explain by a rule ($6,932 at the charge, about $2,500 where the insurer's price is known; 1,192 services before this work).

**Left for 2.30 (on no list today; the amounts are what is open on the files of Dec 9).** The misses of all five days were read after their figures were told. Nothing large or general was
left in them. What is:
1. **A first insurer's answer that only ModMed holds and that left everything to the patient** (a deductible), with a second insurer on file that never answered: `Detector._ema_first_paid` asks for a payment above $1,
   so `run_secondary_ema_alone` never sees it, and that function skips every Medicaid second insurer instead of asking `medicaid_second`. Three services today, $289.88. Tell a price apart from ModMed's default
   (allowed = the whole charge, no reason): allowed below the charge or a CO-45 write-down, no refusal reason, a balance above $1.
2. **A second insurer that puts a coinsurance on the patient** (PR-204 above all: 36 of 83 such refusals were paid later, PR-16 24 of 31; a deductible alone, 275 or 96, never in 800): `detect._second_share_denied`
   returns None wherever the line puts anything on the patient. None open in time today.
3. **A second insurer known only from another service of the same bill**, where ModMed has no line of the visit (`snb_no_ema_line`). None under a year old today.
4. **What a second plan of the SAME insurer owes**: two shares never sent, $90 in all today; about eight functions have to change.
5. **A share a Medicaid plan refused beside another insurer's payment**: about 19 services, $272 (`_second_share_denied` returns None for Medicaid, and every reader would have to follow).
Numbers 4 and 5 are named today by the site's own check of every dollar. On the owner's enrollment question, how much Medicaid would owe on shares if the clinicians were enrolled is only counted in the run's wiring
(`snb_medicaid_not_enrolled`).

**The code of the work** is saved with its history as a bundle (plans/progress/money-gaps/, pushed as b39ff242 for the local commit cb937e38). The release is that tree on main as one signed commit. GitHub's twenty parts
passed on it (run 53183964136). The workflow's push trigger is off again: to test the next candidate, put `on: push` back for `plans/progress/money-gaps/ci/ref.txt` and push a new ref.

**Next:** the staff's files (a reminder looks on Monday, January 4, at noon Eastern); then 2.30 (the five above), proven on days nobody has read (`plans/tools/pastdays/README.md`); `mut_all` (every condition of
the new functions broken one at a time) was run for about half of them.

**Lessons of these two days.** A module-level name given twice in one test file silently changes the older tests: run the whole file after adding to it, never only the new ones. A check that reads "skip" is a finding: in
2.28 the check for rows that disappear lost its own snapshot in every run and said nothing. After a rule that regroups claims, look at what stays behind in the old group: its usual price moves. The live rules
crashed on one past day's data (one odd claim, `answer_steps.py`), so a past day is also a test that the analysis ends at all.

### Before (31 Dec 2026, 15:55 UTC): rules 2.28 live, and the freeze that has been lifted since

**Start here.** Rules 2.28 are on main (9159674a; /api/health says which commit the server runs). The block below ("rules 2.27") still says where the billers' list stands and what comes next, in that order:
2.28 changed no row of it. **The billers have not started, and must not until newer reports are read.**

**The rules were frozen at 2.28 for some hours (lifted the same evening, see above).** The owner, 31 Dec: "the principle is the site should be self sufficient. If it changes every time you run on it, doesn't that kind of defeat the purpose?" The rules had
changed nine times since Monday on the same files. So no rule changes until the staff's new files have gone through 2.28 as it is: they are the first files these rules have never seen, and that run is
the test. Check its answers by hand against the raw remittances (every new or changed row, and a random sample of at least 59 refused or short-paid services that are on no list), fix nothing meanwhile, and
give the owner two figures: the share of the list that is right and the share of the recoverable money it found. The goal is 95 and 95. Small mistakes already known stay in and count against it. A mistake
that would waste the billers' time or lose money is told to the owner, never changed quietly. If the test fails, fix, and test again on other new files, never on the same ones.

**The test is written down** in `plans/tools/fairtest/README.md`, before any of those files came: what counts as right, what counts as found, the seed, and the script that picks from the raw rows what is
read by hand. Do not change it once the files are here.

**A practice run on the files on hand (31 Dec). It does not count, because the rules were tuned on those files.** 1,776 services could still bring money by the raw rows alone. The site shows 896 of them
($55,087). Of the 415 it does not show ($21,564 at most, G2211 apart), the 20 dearest and 60 random ones were read, and every one of the kinds B, C, F and H. About 91% of the services and 95% of the dollars
were found. Nearly every miss is the first mistake below. All of these are left in on purpose, and they count against the site:
1. **It gives up too early on the part a second insurer owes.** `detect.run_secondary_not_billed` drops a share 30 days after the second insurer's filing limit (`snb_past_limit`), and where that limit is only
   assumed it is 90 days counted from the visit (the owner's decision C22). 233 shares on 129 claims, $8,164: on 81 of them ($5,277) the second insurer already had the claim and never answered, and 48
   ($2,887) were never sent. About $2,250 of it is from the last year. The insurers do not hold to that limit: Anthem and Humana paid 39 of the 57 second claims sent 91 to 180 days after the visit and
   refused 7 as late. Some of these balances may sit with the patient by now: only a full A/R report shows it. The change to propose to the owner after the test: count from the first insurer's answer, and
   treat a claim the second insurer already had as one to follow up, never as one filed too late.
2. **Once staff cancel a claim, the site stops watching it.** A takeback on a service the practice voided is taken as the answer to the void (`_voided_services`), and a part billed again is closed as
   answered by the whole service (`global_answered`) or as voided. Nine pathology claims of July and August ($1,048.89) were paid whole, cancelled and billed again in two parts. Humana refused the parts while
   the first claim was on file, took the first payment back in September at payment level, and by 10 December nobody had billed them again. Humana paid all 27 such parts it answered since October. The rule to
   write: a takeback on a cancelled claim is settled only when another claim for the same person, day and service was paid or is waiting.
3. Two of the owner's rows compare Anthem's commercial price with Medicare Advantage claims, which its remittances give the same plan type: d969d58f ($395.04) and c7a14d43 ($220.70).
4. The claim files of 2 October, 9 November and 18 November are missing (most of 1 October too): 77 claims of those days ($37,578 charged) have no answer on file, and about 44 of their services the site
   does not name anywhere. It should say that the day's file is missing.
5. Look once at 3e168b9c and 9f9967a7 before staff see them: the insurer paid the parts and never took the first payment back.

**Rules 2.28: what they changed.** Only the owner's question on a drug billed at a token charge, a cent a unit or a dollar for the line (`remitwatch/token_drug.py`).
- **A dose is measured by the paid doses of its own quarter.** It was the middle of every paid dose since 2024, so the price named to bill was about a tenth too high, and it had already gone into an email to
  the staff before it was corrected. Medicare sets a drug's price anew each quarter, and the practice's own price follows.
- **Two questions instead of one.** Patients who had the drug at its price within a year of the dose: a slip is likely, and the dollars count. Patients who did not: probably a drug the practice never
  bought, so no dollars count until somebody says that it did. On the data on file one dose of fifteen is of the first kind.
- **An amount nobody knows says so** (`story.next_step`): 32 open items, 23 of them the owner's, showed $0.00 in their panel and in Ask. A zero the step works out stays a zero.
- The lessons. Before staff are told what to put on a claim, look up the practice's own price for that quarter. Money that hangs on "if the practice bought it" is no money. Before "always" or "never" is said
  of a patient, join their claims by member number and by the keyed person, and read both code columns: one insurer names a drug by its package number in `procedure_code` and keeps the J-code in
  `original_procedure_code`.
- To compare two rehearsals, run both for the same day: a week's or a year's end moves items by itself.

### Before (31 Dec 2026, 11:30 UTC): rules 2.27, and where the billers' list stands

Rules 2.27 went to main as 4d17688f, with a small print fix as b2cd0529. **The billers have not started, and must not until newer reports are read**: on the private copy EMA's
Production and A/R end on 20 November and the remittances on 9 December. The owner said on 28 December: if the billers' time is wasted once more, the project is over, and every claim on the list has to
be checked by hand. All 2,125 rows ($207,874.05) that these rules list on those files have been read on their own pages, and every pairing of a page's wording with a letter's or a card's (226 kinds of letter). It is one reader's word: no
biller has checked it.

**The next steps, in this order.** (1) When the staff's files arrive in Dropbox (the block "rules 2.24 are live" says which), check first whether Production came by service date (only that shows work already
done on older claims) and compare the two reports' days. Load them into a private copy, run, read every new or changed row with its letter and its card, and name a first small batch. (2) Leave out of that
batch what only the visit note decides, claims nobody answered with no trace in EMA, and charges with no claim until a newer A/R is read. (3) What is known and left: the same insurer's second plan that
never answered (63 services), Kentucky Medicaid's price of an add-on code, read a little low where only its answers as second payer show it, and a staff write-off beside another payer's money, sized at the
whole claim.

**Rules 2.27: what they changed.** "Every row read" had meant the rows' pages only. The letters the app writes from them had not been read, and about 365 of 935 did not say what their page says.
- **A letter is written from its page's facts** (`answer_letters`, through the one door `api._with_payer_rules`): the course of treatment with every session, the payment taken back, the papers asked for, the
  proof of filing, the units, the place, the drug nobody named. The words for a surgery's visits stay in `surgery_days`, the signals' own in `appeals`.
- **What goes to a plan holds nothing of ours**: the page "Remittance evidence" went out with our own price workings and EMA's status on about half the letters (`appeals.own_payments`, `usual_words`).
- **Its long lines wrap on paper** (`notes.render_pdf`, the second small release of the same morning): about 570 letters had a line that ran off the page. Look at a printed letter after any
  change to one; no test had measured the paper.
- **The clinician is the one of the claim as sent** (`activity.clinician_sent`) where the remittance names nobody or the practice. Kentucky Medicaid's always give the practice's number: it has paid only two of
  the practice's clinicians and refuses the others over enrollment, so the 23 rows on the owner's list need six clinicians enrolled, not one fix for all (the block below had that wrong).
- **A day's dearest surgery cut like a later one** (58 letters): the letter argues the day's order, as the page does (`answer_letters.day_order`, from `states.short_check`).
- **A payment on another day is an argument only where the days are alike** (`story._a_day_like_it`): six pages, read and marked right before, said "with nothing different" where the days differed.
- **The card that says where to send it follows the page's own step** (`answer_steps.asks_for`, `routes._as_the_page`): 325 cards changed.
- The lesson: when something is called "read", name every part a biller sees or sends (list line, page, letter, evidence page, card), read what leaves the house first,
  and look at the raw rows of both days before you believe a page that compares two.

### Before that (31 Dec 2026, 06:15 UTC, session on `claude/epic-davinci-imb6tj`): rules 2.26 live, the staff's files awaited

**Start here.** Rules 2.26 are on main (71d245ff; /api/health says which commit the server runs). **The billers have not started, and must not until newer reports are read**: on the private copy EMA's
Production and A/R end on 20 November and the remittances on 9 December. The owner said on 28 December: if the billers' time is wasted once more, the project is over, and every claim on the list has to
be checked by hand. All 2,125 rows ($207,874.05) that these rules list on those files have been read on their own pages. It is one reader's word: no biller has checked it.

**The next steps, in this order.** (1) When the staff's files arrive in Dropbox (the block "rules 2.24 are live" says which), check first whether Production came by service date (only that shows work already
done on older claims) and compare the two reports' days. Load them into a private copy, run, read every new or changed row, and name a first small batch. (2) Leave out of that batch what only the visit
note decides, claims nobody answered with no trace in EMA, and charges with no claim until a newer A/R is read. (3) What is known and left: the same insurer's second plan that never answered (63 services),
Kentucky Medicaid's price of an add-on code, read a little low where only its answers as second payer show it, and a staff write-off beside another payer's money, sized at the whole claim.

**Rules 2.26: what they changed.**
- **A visit refused as part of a surgery is closed only on its own claim's word** (`surgery_package`): aftercare, 57 for a small procedure, a dressing. Before, about 90 such visits were closed because the
  claim named only what the surgery treated, or because a biopsy came first. The archive says otherwise: insurers later paid 277 of 709 visits they had refused this way since 2024, and nobody had ever
  asked about 133 of the 151 that were closed. The lesson for the next rule that closes money: measure first what the payers did with the same pattern. The diagnoses come from the claim files
  (`x12_837.sent_diagnoses`, read version 8: the server reads its claim files again once), and no page asks for a modifier the insurer has had (`went_out`).
- **A charge that EMA's newer A/R holds with no claim created** waits for a claim, not for an answer (`unanswered.moved`): the row names the insurer EMA has on it now, with that one's price and last day.
- **Medicaid weighs the first insurer's money service by service** (`archive_rules._medicaid_owes`, `states._left_by_first`): a deductible is still owed beside a procedure that was paid in full. Since
  October 2025 Kentucky Medicaid has refused nearly everything one clinician bills, over enrollment: 23 rows on the owner's list, one fix for all of them.
- **The weekly self-check waits as the lists do** and counts apart what no file can judge yet (`unseen`, audit version 13). It reads 97.7% of the services and 98.1% of the dollars on the lists (76%
  before). What it still names (69 services, $3,018) was read by hand, and none of it is work for a biller; two
  small shapes are left as they are (a patient who paid an unanswered service at the usual price, and a refusal EMA posted under another reason than the remittance's).
- **How it was checked.** The suite passed in the four environments on GitHub (20 parts), with the 22 browser files and the 15 page checks. The live store's copy, upgraded and with its claim files read again,
  came out item for item like a fresh run. A rehearsed week of work left the list as it should. Every condition of the new rules was broken on purpose and seen by a test, and every changed row was read.

### Before that (30 Dec 2026, 21:45 UTC, session on `claude/epic-davinci-imb6tj`): rules 2.25 live, the staff's files awaited

**Start here.** Rules 2.25 are on main (8a6c3e49; /api/health says which commit the server runs). **The billers have not started, and must not until newer reports are read**: on the private copy EMA's
Production and A/R end on 20 November and the remittances on 9 December. The owner said on 28 December: if the billers' time is wasted once more, the project is over, and every claim on the list has to
be checked by hand. All 2,052 rows ($200,059) that the rules of 2.25 list on those files have been read on their own pages, and 60 of them, drawn at random, once more against the raw remittances
and postings: none of the 60 was wrong. It is still one reader's word, on files that end in November and December: no biller has checked it.

**The next steps, in this order.** (1) When the staff's files arrive in Dropbox (the block below says which, and what to check first), load them into a private copy, run, read every new or changed row,
and name a first small batch. (2) The same insurer's second plan that never answered (63 services, about $1,700, mostly settled or not due yet) is still only counted: list it where a claim file proves
the other member id. (3) Shares that nobody bills the patient for although the second insurer owes nothing (a possible list of its own). (4) What the weekly check still misreads: the notes in the
private folder name six kinds.

**Rules 2.25: what they changed.**
- **An insurer that has decided nothing** (another plan pays first, 22; the patient has to answer, 227; a paper is missing) files the dollars under CO or under PR. Both give the same item now:
  `states.only_asks`, `Detector._asks_under_patient`; tests/test_the_group_an_answer_is_filed_under.py runs every situation under both. The recovered total rose once by about $59,000: refusals of
  that kind that were paid later count like any other, and six shares of skin substitutes are most of it.
- **A second insurer's answer is only to the share the first one had left by then** (`Detector._snb_old_answer`, `second_payer.new_answer_needed`): 33 shares left later, after a won appeal for
  instance, were on no list. A refusal that only wanted the first insurer's answer is no answer to its share either (`Detector._wants_the_first`, `_refusals_overtaken`).
- **Two plans of one insurer are two payers**, told apart by the visit (`codes.second_plans`, `Detector._two_plans_facts`). tests/test_two_plans_whatever_happens.py tells random stories twice, once with
  two insurers and once with two plans of one, and wants the same work.
- **What a payment settles is read as it stands today** (`states.still_paid`), and an answer turned round on its own day by one shared reading (`codes.answered_again_that_day`).
- **A claim number an insurer misread** (the letter O for a zero) is put right at the start of each analysis (`store.own_numbers`). **A claim Medicare returned** (MA130, M117) is dated by the new
  claim that mends it (`codes.NEW_CLAIM_ONLY`).
- Before the release: a full run on the practice's files, the same run with every such refusal turned from PR to CO, the simulation of a biller's work on each row, a dress rehearsal with the next
  reports, every open page built and compared, GitHub's four environments. The rehearsal found one fault: a bill to a second insurer marked in EMA after the claim files had ended was held against those
  files (`second_payer.not_sent`).

### Before that (30 Dec 2026, 03:15 UTC): rules 2.24 live

**Start here.** Rules 2.24 are on main (26708871, 30 Dec 03:06 UTC; /api/health says which commit the server runs). **The billers have not started, and must not until newer reports are read**: on the
private copy EMA's Production and A/R end on 20 November and the remittances on 9 December. The owner said on 28 December: if the billers' time is wasted once more, the project is over, and every
claim on the list has to be checked by hand. All 1,995 rows that the rules of 2.24 list on those files have been read on their own pages (the private record holds each verdict).

**The files the owner's staff were asked for** go into the Dropbox folder of the TriZetto files: the A/R with no filter, Production, Encounter & Charge Lines, Claim & Claim Status, ERA & Payment Line
Adjustments, the 835s and 837s since 10 December. **Production has to come by SERVICE date, January 1, 2025 through today, one file for each year** (corrected with the owner on 29 December). An export by
posted date holds only claims with a new posting: work on a claim whose insurer has not answered shows nowhere in it, and the A/R leaves out what EMA has closed (796 of 1,989 listed items). When the
files arrive: check Production's scope (`ema_report_files.scope`, 'service'), load everything into a private copy, run, compare the list before and after, read every new or changed row, and only then
name a first small batch. Leave out of it: claims EMA shows no trace of, rows whose billing note nobody has read, rows whose step or amount is in doubt.

**Rules 2.24: what happens after a claim is worked.** Before the release every listed claim was worked on paper in two ways, and both belong to every candidate from now on (a comparison of the list as it
stands does not show what happens the day after): a simulation that puts each action on each item and decides it again, and a dress rehearsal that writes the next Production and A/R with the billers'
work in them and runs the whole analysis on them. Of 838 rehearsed appeals, corrections, records, reprocessings and calls all but one left the list (that one is the practice manager's by design); of 147
claims that were only sent again inside EMA 111 left, and 33 of the rest said "Payment Pending" already, which only a claim file (837) can tell from a new send.
- **Near the last day** (`states.margin_cap`, `_filed`, `_asked_before`): what had to go by the last day and is on record as sent waits at least a week, or the payer's usual time; a call holds no window.
- **A claim sent again inside EMA** (`ema_reports.sent_again`, `states._sent_again_in_ema`, `detect._sent_again_waits`, `ema_checks.went_out`): EMA keeps the claim's number, so the trace is the status
  going back to Payment Pending between two reports. A rejected claim, a new number, another payer, a second payer and a filing limit that fell between two reports each have their own tests.
- **The A/R's action is dated by the A/R that first showed it** (`ema_ar_items.action_on`); an old store works it out once from the reports it holds.
- **Production by service date** (`silence.out_of_sight`): every page says, in dollars, when none came for five weeks. The Upload page asks for it once a month.

**In work: rules 2.25** (branch-local so far). An insurer that has decided nothing (another plan pays first, 22; the patient has to answer, 227; a paper is missing, 16, 226, 252 or A1 with a remark that
names it) files the dollars under CO or under PR. Under PR it was read as the patient's own share, and 53 such refusals were on no list. `detect._asks_under_patient` and `states.only_asks` make them the
same item under either group; tests/test_the_group_an_answer_is_filed_under.py runs every situation under both and wants the same work. It also raises the "recovered" total once by about $55,000:
refusals of that kind that were paid later count like any other, and six shares of skin substitutes are most of it.

**Known and left:** the lists of the blocks below still stand. About 42 items of the last year ($3,480) are closed on a time limit nobody has confirmed. The self-audit dates a claim EMA called rejected
until after its limit by its first charge. A claim action set a second time with the same words is not seen on Production.

**Checks of 2.24:** the whole suite in the four environments on GitHub's runners (run 52661760126), no failure; the 22 browser test files here; 315 conditions of the release put out of action on purpose;
the simulation (12 actions) and the dress rehearsal on the release tree; the privacy scans on the exact tree; the files it adds listed (six, all tests).

### Earlier, on 29 Dec (22:10 UTC, same session): rules 2.23

**Start here.** Rules 2.23 are live (main c5ae9bbf, 29 Dec 21:43 UTC; the server answers with that commit). The owner said on 28 December: if the billers' time is wasted once more, the project is over,
and every claim on the list has to be checked by hand. So every open row was read again on the page it opens, with its remittances, EMA's postings and the claim files, and what was wrong became rules.
**The billers have not started, and must not until newer reports are read:** on the private copy EMA's Production and A/R end on 20 November and the remittances on 9 December. The owner has the
email that asks for the files (A/R with no filter, Production, Encounter & Charge Lines, Claim & Claim Status, ERA & Payment Line Adjustments, new 835s and 837s from TriZetto); they go into the
Dropbox folder of the TriZetto files. When they arrive: load them into a private copy, run, compare the list before and after, read every new or changed row, and only then name a first small batch.

- **Silence past the end of the files is no work** (`silence.py`). An item listed only because nothing came back is work where EMA's own reports run to the day its answer was due. Where they do not, it
  waits under "Can't be checked" (`cant_check_files_end`) and comes back by itself with newer reports, or two weeks before its last day. On the private copy this took 534 items ($32,682) off the list.
- **A claim that goes to another plan** (`answer_steps.py`: `first_now`, `send_by`, `plan_limit`; `states.py`) is dated by that plan's own last day, stays open until it, and once a claim went there that
  plan is the one waited for and asked.
- **One answer everywhere.** The run keeps the first line of each open item's page (`findings.page_step`); the list, its export and Ask say it word for word.
- **Money taken back and payments never posted** (`refunds.py`, `ema_checks.py`, `detect.py`: the ledger of takebacks): the service it was taken from, the insurer's own reason, only what the check brought.
- **Known and left:** the "known and left" lists of the blocks below still stand. About 42 items of the last year ($3,480) are closed on a time limit nobody has confirmed, and their pages say so only
  in part. 53 services (about $9,870 billed) an insurer refused under the patient's name have no item yet: that is the next piece of work (`detect._asks_under_patient`, branch-local so far).

**In the checks: rules 2.24, what happens after a claim is worked.** A simulation of the day after the billers worked the whole list (new reports in which each claim was appealed, corrected, called about,
sent to another plan...) showed two faults: work done close to the last day came back the next day, and a new claim to another Medicare contractor was not seen as one. `states.margin_cap`, `_filed`,
`_asked_before`, `settled._not_the_denier`, `story._wait_step` and `_call_step`; tests in `test_a_wait_never_outlasts_the_appeal.py` and `test_706_worked_rules.py`. Run that simulation on every candidate:
a comparison of the list as it stands does not show what happens the day after.

**Checks of 2.23:** the whole suite in the four environments on GitHub's runners (run 52612092716), no failure; the 22 browser test files and the 15 page checks (node) here; every condition of the
release put out of action on purpose; the privacy scans on the exact release tree. Before a release, list the files it adds: a backup copy of a module had slipped in and was taken out in time.

### Earlier, on 28 Dec (22:50 UTC, same session): rules 2.22

**Start here.** One small change on top of rules 2.21: the owner's question on a drug billed at a token charge counts dose by dose. The question was dated by its last claim alone, so on 28 December a
dose with three days left was on no list of the week and in no alert; it was found by hand, after the staff's emails were written. DETECT_RULES is 2.22, so the first analysis after the release
reads every claim again (about 10 minutes). /api/health says which commit the server runs. Nothing is half done: what waits on the practice is in the staff's emails of 28 December.

- **Each dose by its own last day** (`token_drug.py`: `_question`; `detect.py`: `DATED_SIGNALS`, `pattern_windows`; `api.py`). The question's evidence holds each claim's last day and money
  (`deadlines`, the rows a routine-rate review keeps) and the rule behind each day (`limits`). "Closes in 7 days", "Due soonest", the counts, the alert on deadlines and Ask count a claim by its
  own day, with that claim's dollars, on the owner's line and in no figure of the billers. A question an older release saved keeps its one day until the next analysis.
- **The next claim to close dates the question** (`token_drug.next_day`): its row, its panel, "File by" in the export and Ask. The payer's later limit the item holds is its last claim's, so it is
  never printed beside that day (`states.row_legal`).
- **Today says it** on the owner's line: how many questions have a claim that closes within 7 days, for how much, and a link to them.
- **What does not count:** a claim whose day has passed (nobody said that the practice bought the drug, so nothing was lost), and a claim that went out again at the price while its answer is not
  due yet. A dose refused at its price, or never answered, names its last day in the step.
- **Known and left:** five small rate questions of the owner (about $320 together) say "the first closes on" a day that had passed when the analysis wrote it; only the tense is wrong.
- **On the private copy** (28 December, rules 2.21 against 2.22): the same 18,164 items and the same amounts; only the evidence of the two drug questions changed (and one hidden item's trail was written
  again). "Closes in 7 days" on the owner's line held 2 for $251 and holds 3 for $13,248; the billers' part, 36 for $3,348, is the same. The alert on deadlines named 4 for $105 on the owner's part
  and names 5 for $13,103. Today took 2.8 seconds to answer, against 2.6.

**Checks:** the whole suite in the four environments on GitHub's runners (run 52396429004), no failure; the 22 browser test files and the ten page checks (node) here; 31 rules broken on purpose, one
at a time, each seen by a test (four of them only after a test of their own was written); the list, the row, the panel and Today read in a browser on the private copy; the privacy scans on the release tree.

### Earlier, on 28 Dec (21:00 UTC, same session): rules 2.21

**Start here.** The second part of the update of 28 December: money Medicare gives back, drugs billed at a token charge, and claims that stay on the list when EMA's reports are old. The four
reviewers' 39 findings on it are answered, each with a test (`tests/test_rv_*.py`). DETECT_RULES is 2.21 and every_dollar.VERSION 3, so the first analysis after the release reads every claim
again (about 10 minutes). Live since 28 Dec, 21:25 UTC (main aad2fd71); /api/health says which
commit the server runs. Nothing is half done: what waits on the practice is in the staff's emails of 28 December, and what is known and left is named below.

- **Money Medicare gave back by an entry of its own** (`returned.py`; `detect.py`: `_build_ledger`, `_settle_returns`, `_held_money`). Medicare takes a payment back, approves the claim again on a
  remittance of $0 that holds the new payment back (J1), and sends the money by an entry on another check: a recovery below zero under the claim's new number, or "72" and "C5", which name no
  claim. RemitWatch read none of it, so items asked for money that had come back. Each entry is matched to one withholding, to the cent, and only where nothing else is possible. An approval
  whose money has not come waits 30 days and is then a call (`approved_no_payment_yet`, `approved_not_paid`), never a dispute. Each service of the claim is followed by its own approval, the money
  counts once, on the refused claim where there is one (a second insurer's share, paid on a check of its own, beside it), and the closed refusal says on which check it came.
- **A refused claim sent back and answered line by line** (`once.py`: `_newer_answer_once`; `detect.py`: `run_claim_rules`). About 150 of the 1,918 claims refused as a whole since 2025 were answered
  that way, a service refused again. While a biller works the claim's item, the service's new item waits under it, so the money is on the list once.
- **A drug billed at a token charge** (`token_drug.py`). A cent a unit is right for a drug the practice did not buy, and nothing is refused, so no list showed it. Where the same drug also
  went out at its price and was paid, the owner is asked once per drug and payer, with every claim that can still be corrected and its last day.
- **EMA's last word stands while its reports are old** (`detect.py`: `last_word`, `_as_sent`; `ema_checks.py`; `unanswered.py`). The checks of EMA's reports skipped claims whose report had grown
  old, and the items left without a reason. Such a claim keeps its item and says the word and its day. A claim sent again since is dated by that send.
- **One plan, one name** (`unanswered.sent_to`). A second claim to UnitedHealthcare's Medicaid plan was read as Indiana Medicaid's own, with its filing limit.
- **The every-dollar check** counts a service the insurer refused under the refusal, not under another insurer's payment.
- **Smaller.** One claim shows once where EMA holds two bills of it; the self-check writes one history line per item it keeps; eleven payments with no
  clear usual price leave with that reason (`no_clear_usual_price`).

**Known and left, each rare or absent on the practice's data:** money returned by a "72" with no approval on file, then withheld a second time, shows in the every-dollar check and on no item; the
practice's own refund beside a withholding whose reversal is not on file still counts as a standing payment; about 250 finished items name a check of $0.00 without saying why it was $0.00 (most
were netted against another claim); each of the 69 payments Medicare held back is accounted for (it came, it was never missing, or it is one of the four calls below). The every-dollar check also shows 32 services of Humana Medicare Advantage as taken back with no item: 17 of them are claims the practice voided in EMA
after the takeback, so nothing is owed; the rest are parts of a payment, counted apart (`taken_in_part_*`).

**On the private copy** (the data of 24 Dec, analysed as of 28 Dec with the live code and with this one): 18,149 items before, 18,164 after. New (19): 15 refusals of Medicare Kentucky that its approval settled,
closed from the start; the two drug questions; two second insurers to bill again ($96.44). Gone (4): one claim to a second insurer that is settled, two expired takebacks on which nothing is
owed, one payment with no clear usual price. Changed (35): 21 takebacks of Medicare Kentucky closed because the money came back, and two refusals finished with the right check named; four approvals it never paid are a call now ($422.70); two claims to
UnitedHealthcare's Medicaid plan carry its name; the rest are amounts and one claim listed twice. Of the 219 items named in the staff's emails one changed, the insurer's name on a claim of
$12.35. Recovered on finished items: $986,291.95 before, $981,002.78 after, because 18 refusals of Medicare Indiana had brought nothing new (it had never taken its first payment back). A second
analysis of the same data changed nothing on the list. The weekly self-check: 998 gaps before, 996 after, none new. Every one of the 60 bills to a patient for a share another payer left is
at most what was allowed less what was paid.

**Checks:** the whole suite on GitHub's runners in the four environments, every part with 0 failures that are not allowed; the browser tests and the node checks here; each condition of
the change broken on purpose and seen by a test; the private runs above, with no failed step; the privacy scans of the release tree.

### Earlier, on 28 Dec (15:35 UTC, same session): rules 2.20

What the claims in the staff's emails of 28 December taught, checked claim by claim. Four reviewers tried to prove it wrong on 25 December, and the update was split
in two on 28 December so that the part with few findings could go live first. DETECT_RULES is 2.20, so the first analysis after the release reads every claim again (about 10
minutes). /api/health says which commit the server runs.

- **Units left out of a line on the patient** (`plan_price.py`, `detect.py`: ON_PATIENT_UNITS). The owner said yes to a check of the lines an insurer put wholly on the patient's
  deductible against the usual price, after a read by hand of the 17 claims it would add. Three were right, and all three because the insurer counted fewer units than were billed. The
  rest were a question about the contract or needed the plan's fee schedule. So only units are listed; every other gap is counted with its dollars (`on_patient_price_only`).
- **What an item says of the price.** Where the plan has a price of its own, the item, its letter and the form name that price and count the units at it. A percentage of the usual amount
  (85 percent for PAs and NPs) is never read as a count.
- **Every remark on a refused line keeps its meaning** (`codes.py`, `answer_steps.py`). The biggest claim on the list was refused for a missing JZ, and the step named another remark's
  reason only. All of them are in the one step now, with the modifier named: the same on the page, the row, the export, the packet and the card. A drug whose claim bills the part thrown away
  on its own line (JW) loses its JZ. A claim Medicare returned undecided (MA130) is a new claim, never a corrected one.
- **The surgery center's claims are read against the center's own answers** (`ema_checks.py`, `detect.py`: `_of_center`). The clinician's payment for the same code and day answered the center's
  claim, so 95 claims with $86,655 open were on no list and in no count. They are counted now as claims RemitWatch cannot judge. Some of the center's
  claims go out under a number without its mark: EMA's line on the center's claim answers them all the same where its charge is the one billed (`_ema_by_patient`). **When the center's remittance files are loaded,** the state rule
  `cant_check_facility` (`states.py`) must first look at whether the center's own remittances are on file.
- **What the last payer left is what the patient is billed** (`settled.py`): the share after a supplement or a Medicaid plan answered, the right one of two lesions, and never a bill to a
  Medicaid member. A later answer can only lower that bill: a supplement that refuses the whole charge puts nothing more on anyone. "I billed the patient" waits for the patient, and for no
  insurer.
- **Smaller.** "Has paid none of the earlier items like this" is said only where the insurer was asked again and refused every one. A closed item at its plan's own price stays closed on the
  runs after. An insurer whose remittance is not on file is asked for a copy, never to send it again.

**Known and left, each seen in a reviewer's test and rare or absent on the practice's data:** a remittance that writes several units as one (893 of 28,425 answers since 2024; 111 of them
under 90 percent of the usual amount, most at the PA and NP price, $3,543 in all); units left out at a price that moved within the year, or at a plan with a price list of its own and
few claims (the one line on the practice's data that this would be, $42.22, is at its company's ordinary price).

The second part became rules 2.21 (above). The reviewers' tests are in `plans/progress/money-gaps/review_tests_2026-12-25/` on the work branch.

**On the private copy** (the data of 24 Dec, analysed as of 28 Dec with the live code and with this one): 18,146 items before, 18,149 after. New: the three
claims above, $235.98. Gone: none. Changed: five, of which three were closed and stay so, and two are the center's own (never sent, now read as never answered). None of the 219 items named
in the staff's emails changed. 88 claims of the center ($82,690) went from "paid on another claim" to "can't check yet", and 7 more ($3,965) are counted for the first time. The weekly
self-check finds no new gap. Every one of the 60 bills to a patient for a share another payer left is at most what was allowed less what was paid.

**Checks:** the whole suite on GitHub's runners in the four environments, every part with 0 failures that are not allowed; the browser tests and the node checks here; each part
of the change broken on purpose and seen by a test; the private run above, with no failed step; the privacy scans of the release tree.

### Earlier, on 25 Dec (16:50 UTC, same session): Find a claim finds every claim on file

The practice's staff got five emails with claim and check numbers to work from, for Monday 28 December, and they work them in RemitWatch. This update makes the site do
what those emails count on. No rule of the analysis changes (DETECT_RULES stays 2.19). /api/health says which commit the server runs.

- **What was wrong.** "Find a claim" read the remittances and the weekly exports. A claim no insurer ever answered was "not found" (about 10,000 sent claims, and about 100 of the claims staff
  were asked to work that week), and an item EMA's postings made carries EMA's visit number and no claim number, so its row had none to copy and its panel no claim to open.
- **`remitwatch/claim_numbers.py`** (new, read only): every table that holds a claim number, and the number of a visit EMA ties to none. EMA's own reports come first; else the claim file
  does, where one claim we sent holds the visit's patient, day, codes and charges and bills nothing the visit lacks. Two claims that fit give no number, nor does a claim another visit fits as
  well, or one EMA ties to another visit. Tried on 30,000 visits whose claim is known: 29,397 right, 598 with no answer, 5 wrong (billed again on a claim that is in no claim file). Of the
  402 items that had only a visit number, 385 have a claim number now. What is shown never changes the store: the analysis does not use it (a deeper idea for later: let it).
- **The pages.** The box, the claim page (to whom and when it was sent, EMA's own lines), the lists, the exports and the card for the payer (the claim, and with names shown the patient and
  the member number, which a payer asks for first) all use it. The surgery center's own numbers (F and the usual shape) are one bill there. A claim the archive took stays the archive's,
  though EMA's reports still name it, and the center's submissions, which the archive files one by one, open and come back together (`api_ops._filed_as`). With names hidden nothing is
  found by a name or member number, as before, and such a text never reads the claims.
- **Old remittance files.** Downloading a file TriZetto shows as archived or already downloaded can send it to ModMed a second time, and the payment could be posted twice. The Data tab
  said to download them again, and the messages its two buttons copy asked TriZetto to send them "again". Every page, alert and document says the same now (`missing_remits.OLD_FILES`):
  files that are new there the usual way, any other in writing, to us only. A test reads every sentence a person can see and refuses one that asks for a remittance a second time.
- **One reviewer tried to refute it before the release** and proved nine errors (one claim given to two visits, the center's archived claims not opening, the second button, the member number
  missing on some cards, and rarer ones). Each is fixed with a test that failed first.
- **An archived claim's page** lists money an insurer took back on a later check too (`archive.claim_db` now keeps the check with the entry); nothing is in the archive on the real data yet.

Checked on the private copy of 24 Dec, analysed as of 28 Dec: every item of the emails' lists that has a claim number opens from the box (229 of 229), and so do 300 unanswered claims picked
at random and every claim only EMA's reports hold. A whole number answers in about 0.2 seconds, as before.

**Being built next** (each on a branch of its own, for the release after this one, which raises DETECT_RULES to 2.20): lines wholly on the patient's deductible allowed for fewer units
than were billed (`s-units`; the owner said yes, and the hand read of 17 claims showed that only this part is right); Medicare's money taken back and returned by an entry of its own
(`s-returns`: 20 items ask for money that came back); a drug Medicare refused for a missing JZ or JW modifier (`s-drugs`: the step names it), and one question to the owner for each drug billed at a cent a
unit that is also paid at a real price.

### Earlier on 25 Dec (06:45 UTC, same session): which remittances never came, day by day

A very small update on top of the one below: the Data tab's sentences about remittances that never came, and the alert (`missing_remits.py`, version 3). Somebody sends those
sentences to TriZetto, so they have to be true to the day, and for six payers they were not. /api/health says which commit the server runs.

- **What was wrong.** A payer's one short gap (no Thursday remittance for three weeks) was joined to weeks of unanswered claims months later: "no remittance on a Thursday" from February to
  September of the next year, with one on most Thursdays between. Now each gap has its own dates (`gaps`), is named only with the unanswered weeks it can have caused, and every such week is
  named ("and 6 more" named none of them).
- **Weekends nobody downloads** (`weekends`). Until 13 September 98% of the Saturdays and Sundays had a remittance from somebody, twelve payers in all. Since the weekly folders in Dropbox
  began (each named for a Monday to a Friday) one weekend day of 24 has any. Only the one payer with enough weekend claims to stand out was named, and the cause was not. The rule looks at
  every payer together, and never goes by one company that stops paying on weekends. The page asks for all of them and says first that Saturdays and Sundays have to be downloaded too.
- **Two more signs.** `stretches`: a week or more with nothing at all from a payer that has a remittance on most business days. `empty_days`: a business day on which at least half of the payers
  that nearly always have one on that day of the week have none; that day's files never came, whoever pays, and one alert names those of the last year. Both are judged against chance, and never on a
  bank holiday or on a day the feed has not reached. On the copy of 24 Dec: seven days, all in the last 14 months (on three of them there is not one remittance on file), and one payer's
  18 business days in a row. No day it names brought a remittance.
- **Whose claims** (`_sends`, `ANSWERS_PART`). The payer a claim file names is the group whose remittances answer at least a quarter of the claims sent to that id, else the group of its own
  name. It was whichever group had answered any: a program that sends no remittances here had two claims in thousands answered by Medicare, so 611 of its claims were counted as
  claims Medicare had left unanswered.
- **What to ask for** (`asks`, `today.js` `checkAsksHtml`). The check on the Data tab was one long paragraph that named four of eleven payers. It is a list now, a line a payer, with a
  button that copies it as one request; what shows it is folded below. The days most payers have none on come first, then each payer's own dates, then the weeks of claims neither
  can explain (`ask_weeks`). Ask (the chat) gets the same list with its dates.
- **Claim files are missing too** (`claim_files`). A remittance says the day the payer received each claim. On most days one answered claim in a hundred is in no claim file; on seven
  days of the last year between 28% and 93% are (866 claims, 700 of them since October), and for three of those days there is no claim file at all. The check beside the other one
  names the days and copies the request. EMA's weekly exports, where they reach, say the same days claim by claim. Until now only a whole week without a claim file was noticed (`send_weeks`).
- **What an independent reader found before the release**, each answered with a test: late claims received on a day the practice was closed made that day a missing one; the
  newest day was called missing from payers whose newest file nobody had fetched yet; claims billed again and answered under the new bill counted as unanswered; a day most payers
  have none on was taken to explain the silent week of a payer that never pays on that day; "every weekend" is said only where none came, and "business days went on" only where they
  did; claims that go another way for good are one line, not a longer list of days each week. The seven days found here stay the same seven.
- **The check on every dollar counted a few services twice** (`every_dollar._misread`, version 2). A payer's answer can say a line was billed under a code nobody billed: 24316 for Q4316,
  or a drug's package code. Such an answer was a service of its own, so a product paid in full by both insurers was also "money nobody is working", because of a duplicate refusal a month
  later. It is read now as the code that was billed, where the claim file, EMA or another answer has that code. On the copy this takes one service of the money nobody is working away, the
  largest of those with no usual price, and changes no other open amount.
- **The same check grew by itself while no files arrived.** It counted the days a second insurer or a claim's payer has to answer up to today, while the remittances here stop earlier: every
  day without new files made more answers "due" that nobody here could see, and the alert "money nobody is working grew" would have come for nothing. It counts to the day the remittances on
  file reach now (`_Pass.reach`), as the rule for a claim never answered does. On the copy: 1,343 services, $36,102, instead of 1,412, $38,262, sixteen days after the last file.
  Two counts still go by the calendar, known and small. The 45 days of a share the first payer sent on to a second one (`run_secondary_not_billed`): an analysis runs only when something
  changed, so the list does not grow by itself. And the weekly self-audit's same wait (`selfcheck._cov_secondary`): with no new files its share of money on the list slips by a point or two
  in ten days, and the next analysis puts it right.
- The step for a drug's missing authorization had no test for its last day (the day a right is lost, below); it has one.

The worklist does not change: no rule of the analysis is touched. The figures are worked out again in every cycle, so the page is right after the first one, and the alert follows with the second.

**Checks:** the whole suite on GitHub's runners in the four environments (20 parts); this module's own tests on both store kinds, with about a hundred and sixty of its conditions broken on
purpose and each noticed; the eight node checks; the page and its copy button in a browser, on a computer's and a phone's width; the copy of the store; every privacy scan on the release tree.

### Earlier on 25 Dec (05:20 UTC, same session): a page's last day is the day a right is lost

A small update on top of the one below. The 628 pages the last two releases changed were compared once more with the read of every claim. Most of what was
found is one mistake of the release before it: a page that asks for a correction first (Medicare's reopening, a plan's corrected claim) was dated by the correction's own last
day, up to a year away, although the right to appeal behind it ended in days or weeks (72 pages, $7,085). /api/health says which commit the server runs.

**What changed:**
- **The day** (`answer_steps.correction`, `detect._dated`). Neither a reopening nor a corrected claim holds the window to appeal the same answer, and Medicare's refusal to reopen
  cannot be appealed. So the step, the day beside it and the list's Due column are the appeal's day while it is ahead and ends first; the request's own last day is still named.
  Once the appeal's day has passed, the item is due by the correction's own last day again. A claim Medicare returned as unprocessable (MA130) and a payer that takes no appeal keep
  the day they had. A refusal only EMA holds is dated by the payer's dispute window whatever fixes it.
- **A visit beside a surgery** (`surgery_days._decided_only`): where the note shows only that the surgery was decided at the visit, the page asks first for the modifiers the claim
  did not carry (57, and 24 inside an earlier surgery's period), and disputes only what went out on the claim. It argued a 57 that was never sent.
- **Paid, then taken back** (`answer_steps._kept_out`, `paid_first`): a payment a later check kept back is one the payer made. The page says so, and its own payment is part of the argument.
- **A share the first payer sent on with an older answer** (`second_payer.sent_before`): the second insurer has the claim, with the old figures. The page called it "never billed"; now it asks
  for the new remittance to be sent, and to look first for what the second insurer paid on the old one.
- **A refusal a person is working that the payer refuses again** (`archive_rules.fold_repeat_denials` names it in 'holds', `archive_rules.evaluate` for one the payer took back first,
  `once._newer_answer_once` applies it, K15 in `once.listed_once` for a whole claim): the person's item came back to Work now with the new answer, and the new remittance made an item of
  its own for the same money, so every appeal turned down would have been listed twice. The new item now waits under the person's, unit for unit. With only a note on the older item
  ('noted') the newest answer stays and the older one waits. It had not happened yet on the copy: nobody has marked an item Sent there.
- **The day of an answer to the practice's own request**: the page names the day of the step it gives where that comes before the payer's window ends (`story._answered_own`), and a payer's
  shorter second level of appeal (Aetna's 60 days) is the list's day too (`detect._second_level_day`).
- Smaller: a second insurer is asked for the coinsurance only, where the deductible is the patient's; a refund's question names the insurer whose money goes back; an unanswered claim
  past its filing limit says until when proof of an on-time claim is taken; a refused visit level beside a procedure counts only the visit's own work.

Measured on the private copy of 24 Dec with this code: the billers' list is the same before and after, item for item and to the cent (2,744 items, $232,377.88). The stored last day moved on 26 listed items, all to an earlier day: 23 where the right to appeal ends before the corrected claim's or the reopening's year, and three where the payer's second level is shorter than its first. Of the pages whose own day was later than an appeal day the same page names (72 before, $7,085), one is left ($16.50, both days more than a year ahead). "Checks" says how the list behaves once billers have worked it.

Detection's rules are 2.19, so the first analysis after the release reads every claim again (about 10 minutes).

**Checks:** the whole suite (35,099 tests) in the four environments on GitHub's machines, on the code of this release (after it came only this file and one test's date). One test failed,
in all four, by the calendar: its report of Nov 24 holds for 30 days, and they ended at midnight (tests/test_press_during_run.py; the day now follows today, and the file passes in all
four). Nothing else failed; on 3.11 with SQLite 3.40.0 the tests that make a store image stop, because that build has no `Connection.serialize`. Two runs before it each found one
mistake, fixed since: the words of a refund's question, and the older of two refusals kept on the list where a person had only written a note. The new rules were broken on purpose in
about 70 ways: every one is noticed by a test, and those that were not at first have their tests now. A whole analysis on the private copy that holds the live release's own results,
AI off: no failed step, nothing held, the same list. A second copy, on which a made-up biller marked 891 items Sent, 464 Started and 246 Let go and wrote a note on 233, got the newest
files after that: no service is on its list more often than on the copy nobody worked. The words of every listed item's page were compared with the release before (2,452 pages, 336 differ):
only the changes above. The docs tests and the privacy scans on the release tree: clean.

**Known and left:** the list of the block below, and from this comparison: a second insurer's $0 that EMA posted without a check number is not seen (the store keeps the postings that have one; two
rows, $107); a claim that waits for the patient's own answer about other insurance (N702) does not say so (two rows, $64); a day with two first Mohs stages, the second refused for its modifier,
needs 59 or XS (one row).

**The owner's part:** as in the block below.

### Earlier on 25 Dec (03:10 UTC, same session): every dollar accounted for, and overpayments off the billers' list

**Start here.** The owner, 24 Dec: "Where's the check to account for every dollar? Shouldn't the software be self sustaining?" And billers are to see only the money the
practice is owed, not what payers paid too much. This release is both, on top of the evening's first one (the worklist after a read of every claim, below), with the rest
of what that read asked for. /api/health says which commit the server runs. The next session reads this block and the one below it.

**The check that accounts for every dollar** (`every_dollar.py`, `every_dollar_report.py`, `claim_verdicts.py`, `missing_remits.py`; Results tab, "Every dollar on your
remittances"). After each analysis the server goes over every service on every remittance, and every claim that was sent, by rules alone. Each charge ends in named places
that add up to the cent; each dollar that still needs somebody is on the list, decided, explained by the rows on file, past its last day, or shown as "nobody is working
it" with the payer, the reason, what to do and a list a biller can download. `missing_remits.py` names the payers and weeks whose remittances look to be missing, and says of their
claims how many EMA answers, how many are on the worklist, and the dollars of those nothing shows an answer to.
On the copy of 24 Dec: 296,187 services on 34,766 checks. 21 checks do not add up by themselves ($740.19), and the page says so. Nobody is working 1,106 services worth $36,196.08 at the payers' usual prices, and 250 more with no usual price on file ($26,609.63 charged); $7,162.43 of it is paid already and only has to be posted in EMA. 2,875 claims have no remittance because the files of some days or weeks never came: EMA answers 2,806 of them, 50 are on the worklist, and nothing shows an answer to 19 ($4,190.70).

**Overpayments** (`refunds.py`). They left the billers' list and every figure of money to get. A commercial plan's or a supplement's own overpayment is that insurer's to ask
for: it is done, with nothing to send, and counts in one total on the Data tab ("Money paid too much"). Medicare's and Medicaid's goes back within 60 days
(42 U.S.C. 1320a-7k(d)), and Medicare Advantage's, TRICARE's, the VA's and the patients' own money has no day by that law: these are a short list of their own, for whoever
sends refunds. A credit that is only a posting to fix in EMA is a third list. **A refund never asks for more than was really paid too much** (`once.really_overpaid`):
EMA's credit also holds what EMA posted wrong (a write-off posted twice, a payment of another claim), and that was asked back as an insurer's or a patient's money. The
first payer's newest answer says what the claim was owed; what the insurers and the patient paid beyond it is the most that goes back, and the rest is a posting to fix, with
its step. The second insurer's own answer says what it owed and what it left the patient (`once._shares`): what it paid beyond that is its own to ask for, and no patient is
paid back what they rightly paid. Where the two answers disagree on the patient's part (a second plan that allows more than the first, or pays as if it were first), the first
plan's price decides, the refund stays for a person, and the page says to ask the second insurer first. On the same copy: 96 refunds to send back ($6,619), 64 credits to fix in EMA ($18,506), and 161 overpayments the insurers have to ask for ($12,134).

**The worklist, the rest of the read:**
- One last day on a page: the step, the day beside it and the sentence above it name the same one (`story._one_day`, `_verdict_window`). A corrected claim's usual 90 days and the
  dispute's own later day may both be named, each as what it is.
- Six more kinds of row leave the list, each with its proof (`settled.py`, `second_payer.py`, `once.py`), and a claim resent and rejected again before the payer is worked.
- An unanswered claim says where it was sent and to whom.
- The "big change in one run" note after a release says there is nothing to check when no file was read, and folds its lines away. The top bar stays on one line.
- EMA's Production report judges payments nobody posted only while it is at most 14 days old. What it listed before stays on record and is judged by today's rules
  (`detect._carry_unposted`), and so is every item the self-check keeps (`detect._restate_kept`): before, those kept the words an older release had given them.
On the same copy, against the hand read: none of the first 20 rows is wrong; 5 of the first 200 are ($144.30); 45 of the whole list's 2,507 money rows are ($2,666.07; 252 rows, $9,639, before the read). No row that belongs on the list was lost.

Detection's rules are 2.18 and the weekly check's 10, so the first analysis after the release reads every claim again (about 11 minutes, and the check of every dollar about one more).

**Checks:** the whole suite (34,883 tests) in the four environments on GitHub's machines, on the code of this release (after it came only this
file and tests: nine more for the refund rule, run in all four environments here). 3.13, 3.12 and the pinned libraries gave the same: 34,832 passed, 50 skipped, one
expected failure, none failed. On 3.11 with SQLite 3.40.0 the tests that make a store image cannot run, because that build has no `Connection.serialize`: 434 stop at that call,
each one's own failure read, and no other test fails. The refund rule was broken on purpose in 36 ways: the 14 no test noticed at first have their tests now. The six
page checks (node), the page widths in a browser, and the panel and the note on the private copy: nothing wrong. A whole analysis on the private copy, AI off: no failed step, nothing
held, and the billers' list is the same rows in the same order as before the refund rule. Every credit it changed was worked out by hand from its remittances. The docs
tests and the privacy scans on the release tree: clean.

**Known and left, in the order they matter** (next to the lists below):
1. Of the claims read by hand, 45 rows ($2,666) that should not be listed still are, some of them a matter of judgement: the second insurer's remittance that carries the first one's result (OA-23), a strap over the day's surgical
   wound with no diagnosis on file, a visit before a planned surgery where only EMA holds the refusal, and single cases.
2. A course of radiation refused day by day, or several unanswered claims at one plan, is still one row a day: one request or one call could carry them all.
3. A refusal only EMA holds counts its last day from the claim's send, not from the day EMA posted the refusal.
4. A supplement known by name whose remittance does not say what kind of plan it is stays on the refunds list as a plan "not known" (four, about $68): refunds.plan_of. On a
   posting to fix, the step does not yet name EMA's charge when it is less than the claim billed.
5. `detect.ON_PATIENT_RATE` (off): it would hold a line put wholly on the patient's deductible to the plan's price. It needs the owner's yes.
6. A later answer of the same insurer as SECOND payer that puts the share on the patient should answer its interim OA-133; a CS adjustment above zero that names the claim is
   not read as a takeback.

**The owner's part:** as below (missing remittances, fresh EMA reports, six late-filing write-offs, fee schedules, the surgery center's own remittances, the Vercel project's deletion).

### Earlier on 24 Dec (23:00 UTC, same session): the worklist after a read of every claim on it

**Start here.** The owner, 24 Dec: "I want you to work every claim. All 2300." "Each by hand." And: "Are you encoding all the new patterns to look for, so this
doesn't happen again when you're not here to check? The software should be able to find all of these." So every claim on the billers' list was read against its
raw rows, every mistake found became a fixed rule with a test, and the list was built again by the rules alone (no AI) and compared with the read, claim by claim.
This release is that. Two changes follow it the same evening, on top of it: the check that accounts for every dollar of every remittance, and the overpayments
that leave the billers' list. /api/health says which commit the server runs. The next session reads this block, then `plans/progress/money-gaps.md` on the work branch.

**What the read found** (2,643 rows, 2,132 claims, $222,240, on a copy of 24 Dec with the remittances to 11 Dec and EMA's reports of 22 Nov):

| | Rows | Dollars |
|---|---|---|
| Right as listed | 1,566 | $130,300 |
| The next step wrong or too vague | 639 | $61,919 |
| The amount wrong | 109 | $14,215 |
| Should not be on the list | 252 | $9,639 |
| Cannot be settled from the files | 77 | $6,166 |

**After the rules** (the same copy, analysed again with AI off, compared row by row): 56 rows ($3,734) that should not be listed are left of the 252, none of them
new. Of the first 200 rows, 5 (one of them already worked; it stays because a person has to read its note first); of the first 20, none. No row that was right left the list.
Ten of the 56 leave with the overpayments change; eight are matters of judgment and stay on purpose. The money rows in Work now went from 2,671 ($225,385) to 2,518 ($222,361):
203 left ($6,279), 50 came ($5,034, mostly claims sent on time that can still go again with proof of that send), 120 changed their amount.

**Where the new rules are** (all in `remitwatch/`, all in detect.RULE_FILES):
- `surgery_package.py`: a visit or a strap that is a surgery's own care, by the diagnoses billed: follow-up care, and the visit before a surgery already planned.
- `answer_steps.py`: which kind of refusal it is and what its own answer asks for. `surgery_days.py`: which modifiers a refused visit's day calls for, and which surgery
  each answers (25 beside 57 where the day has a Mohs with a flap or graft). `followup.py`, `twin_lines.py`, `new_patient.py`, `patient_days.py`: the same for a follow-up
  period, two equal lines and a new-patient visit. `answer_steps.led_elsewhere` is the one place that says whose words lead.
- `second_payer.py`: which insurer has the share, how it was sent on, what to ask it. `unanswered.py`: where a claim nobody answered stands. `ema_only.py`: a refusal only EMA holds.
- `plan_price.py`, `refused_day.py`: a payment held to the price of the line itself (the plan's own list, its price for PAs and NPs, the surgery center, its limit of units).
- `once.py`: one piece of work listed once. `settled.py`, `stakes.py`: work a person did in EMA, and money that is no longer owed.
Detection's rules are 2.17 and the weekly check's 9: the first analysis after the release reads every claim again (about 11 minutes on a machine like the server's; about 7 before).

**Checks:** the whole suite (34,018 tests) in the four environments on GitHub's machines, on the code of this release (this file is all
that changed after). 3.13, 3.12 and the pinned libraries gave the same: 33,967 passed, 50 skipped, one expected failure, none failed. On 3.11 with
SQLite 3.40.0 the tests that make a store image cannot run, because that build has no `Connection.serialize`: 434 stop at that call, each one's own
failure read, and no other test fails. The outside run before it found eight older tests that still held the former steps, and two small faults behind
them; all are answered. The new rules were broken on purpose, one by one. Five of the last fifteen breaks were seen by no test (all in two small rules:
what a second insurer paid of the patient's share, and the first answer after a forwarded claim); their tests come with the next change. The six page
checks (node) found nothing wrong. A whole analysis on the private copy, AI off, started from the store the live code had left: no failed step, nothing
held, and the comparison with the read above. The docs tests and the privacy scans on the release tree: clean.

**Known and left, in the order they matter** (next to the older list under "Earlier on 24 Dec"):
1. Claims still listed that another answer settles: the second insurer's remittance that carries the first one's result (OA-23); EMA's $0 posting of a claim whose patient
   paid nearly all of it; a refusal whose earlier answer, since taken back, put the price on a patient who paid it; a whole claim refused as a duplicate of one the payer has answered.
2. A strap over the day's surgical wound with no diagnosis on file; a follow-up visit whose only diagnosis is an uncertain growth; the visit before a planned surgery where only EMA holds the refusal.
3. A refusal only EMA holds counts its last day from the claim's send, not from the day EMA posted the refusal.
4. The step of a refused add-on names its main code's modifier only where a remittance shows that code; a visit sent again with the right modifier and refused as a duplicate still asks for a corrected claim.
5. `detect.ON_PATIENT_RATE` (off): it would hold a line put wholly on the patient's deductible to the plan's price. It adds about 18 items ($584) on the private copy and moves six contract questions; it needs the owner's yes.
6. A list of clinicians a plan pays less than its others (25 cases, about $3,262, nearly all of 2024 and 2025); 22 open short payments of PAs and NPs ($292) that sit at 85 percent of the plan's usual price.
7. The words `BULK_PAUSED` (api.py) and the same sentence in the runbooks and .env.example still say that sending many appeals waits for "the next update".

**The owner's part:** remittances that never reached Dropbox (Humana's Saturday and Sunday payments since 13 Sep, two weeks of Anthem's), fresh A/R and Production reports from EMA
(the newest there are of 22 Nov), whether six late-filing write-offs of the staff ($488) should leave the list, the contracts' fee schedules, the surgery center's own remittances, and the
Vercel project's deletion (its parts can leave the code after that).

### Earlier on 24 Dec (09:00 UTC, same session): the rest of the insurer map

**Start here.** The owner, 23 Dec: "I'd just like the entire to do list to be done, including the insurer map. I want it done right." The lists' half (the
next block) is live since 23:50 UTC on 23 Dec, as `f138ef93`. This is the map's half, one commit on top. /api/health says whether the server runs it. The next session reads this
block, then `plans/progress/money-gaps.md` on the work branch (its newest "Resume here").

**What the Insurers page has now that it did not** (the map is version 3; the first analysis after the release makes it):
1. *Your contracts* (`contracts.py`, `api_contracts.py`, `static/contracts.js`; tables `contract_schedules`, `contract_fees`). The owner uploads a fee schedule
   (Excel, CSV, a PDF that holds text, or pasted text) or types a percent of Medicare's fee, says which plan, price list or line of business it is for and from
   which day, sees what was read and what was not, and puts it to use. The reader never guesses: a fee for another kind of clinician, state, plan, year, part or
   number of units is left out with its reason, and where a column could be something else (RVUs, a percent, a drug's units) the page asks.
   Each payment at full price is then held to the lower of the agreed fee and the charge, within 1 percent. A payment beside another procedure of the day at
   about half (`contracts.second`, `detect.HALF_BAND`) is a second procedure: counted apart, never called short. It is a comparison of its own on the list and
   on each plan ("your contract"). It makes no item: nothing on the Worklist rests on a contract yet.
2. *Price changes* (`insurer_moves.py`; tables `imap_moves`, `imap_new_plans`). A price that an insurer changed inside a year is the price since the change
   (five payments on each side, 60 percent of each at one amount, more than 1 percent apart, at most one in ten on the wrong side). The map read the whole year
   before and could call the older price the price now. Half a price, a price that only clinicians new to it get, one that others are paid while those who
   were paid the price before still get another, and a list's price a plan was never paid are no change. The page lists the changes of the last 12 months and the plans that began to pay in the last three. The Alerts tab tells of a price that went
   down or up, of a year's $250 or more, and of a new plan, each once.
3. *Clinicians not set up* (`insurer_signs.py`; tables `imap_signs`, `imap_sign_lines`, `imap_signs_left`). One card for each plan and clinician refused for a
   credential or network reason, or paid at an out-of-network share where the plan's other clinicians are not. Still happening, settled, once or twice.
   Everything the plan said of the clinician and of the practice is told, a wrong specialty code (taxonomy) among it. What was left out and why is counted on
   the page: a service that a plan pays to nobody here, while it pays the practice for others, is its own rule and no sign.
4. *Surgery center* (`insurer_center.py`). The center's fees from EMA's Production report beside Medicare's surgery center fees (`ascfs.py`), and what
   EMA shows open there. The center's own remittances do not come to RemitWatch, so it says nothing of what was refused.
5. *One place for prices.* The averages by payer and code are a page of Insurers (`static/rates.js`), open to everyone signed in; #rates still opens it.
   The Payers & rates page is called "Findings by payer and clinician". The owner's contract questions are one row for each price list on the
   Worklist and on Contracts (`desk.js`, `cqRow`), opening to their codes.
6. *Ask* has a tool for each of these, and reads the new tables except what design 5.1 bars.
7. *What one plan is.* Some insurers write the number of the payment where others write the plan (`insurer_key.payment_numbers`: five or more such
   numbers, nine in ten of them seen on one payment day alone). That is no plan: UMWA was 78 plans and is one, with its total unchanged.
8. *The independent check* (`plans/tools/insurer_map`) works out all of the above but the new plans a second time, with none of the map's code.

**What changed on the lists** (detection's rules are 2.16):
- No item comes, goes or changes its amount: the same items, states and dollars as before on the private copy.
- EMA's allowed amount of a service (`ema_lines.allowed`) is one insurer's newest answer, net of its reversal. It was the sum of the rows EMA posted the
  answer in, three to five times too high on most lines. The ledger's summaries are made again once after the release (`ema_ledger.KEEP_RULE` 6). It is why detection's
  rules have a new number (2.16) and the weekly check's too (version 8).
- *What comes next, as a change of its own: how credits are shown.* New rules for the Worklist's credit items were written with this release. Two readers
  proved mistakes in them, so they were taken out again whole (branch `c-credits`, kept in the work branch's save with the readers' findings). The change after
  this one does them again. An item that only asks to post a takeback or a payment in EMA is no overpayment and stays as it is.

**What it measured** (the private world of 11 Dec; what was live, then this release):
- The lists: the same 17,537 items as what is live, none new and none gone, each state with the same count and dollars (Work now 3,145 items). No failed step,
  nothing held, every self-check passed. 129 items now say in words what a remark code of the payer asks for, where they showed the bare code (five codes: N95,
  N257, N290, N767, MA120).
- EMA's allowed amounts, on 204,359 lines: 174,713 lower, 29,630 as before, 16 higher. Together about $25.9 million where it said $96.9 million: an answer is posted in
  several rows, each with the whole allowed amount, and they had been added up. 24 lines still show more allowed than was charged.
- The map: 155 plans on 38 price lists, 8,116 rows of codes, made in 45 seconds. The total allowed by insurer is what it was. UMWA's 78 plans are one.
  The independent check agrees on every row, on 1,489 list prices and on all 591 price changes; its 5 differences are the known ones (four of Medicare's own
  prices beside its published fee, and that a copy has no record of its run).
- The last look before the release, at the largest price change the page told, straight from the payments, proved it wrong: one clinician's own price, where the
  others are paid as before. The rule is mended in the map and in the check, in both cases it can happen in; on the private copy that one row changed.
- Trial contracts (typed percents, none of them the practice's own): 11,042 payments of one insurer held to 100 percent of Medicare's fee (85 for PAs and NPs) in
  under a tenth of a second, 1,948 as agreed, 9,039 under, 55 over, 111 second procedures counted apart. A second calculation of 474 made-up contracts agreed on all of its 2,174 figures.
- Clinicians not set up: 16 signs still happening, $52,573 still unpaid; 11 settled. Left out and counted on the page: 1,250 services.
- The surgery center: 653 lines counted for 2026 and 699 for 2025; 141 more of 2026 the first insurer paid nothing on; $189,933 open in EMA on 568 lines.

**The checks:** the whole suite (31,105 tests) in the four environments on GitHub's machines, on the code of this release (this file
is all that changed after). 3.13, 3.12 and the pinned libraries
gave the same: 31,054 passed, 50 skipped, one expected failure, none failed. On 3.11 with SQLite 3.40.0 the tests that make a store image cannot run,
because that build has no `Connection.serialize`: 428 fail at that call, each one's own failure read, and the rest are skipped. Readers who had not built it went through every part. What they
proved is mended, each with a test, except the new rules for credits: those were taken out whole, and come next. The rules of the fee schedule
reader (50) and the last mends (39) were broken on purpose, each seen by a test. A whole analysis on the private copy, started from the store the
code before it had left: no failed step, nothing held, every self-check passed. The map worked out again by the independent check, which knows the
rule for a price that moved now: every one of 265,564 lines behind the rows, 8,116 rows, 1,489 list prices and 591 price changes agree but for the
few rows of Medicare's own named under "The map" below. The check itself had to learn first (an insurer's older payer name, a refused or second
insurer's answer beside a procedure, half of a new price), and it proved one mark of the map wrong: a procedure said to be beside another because
of an answer the insurer had replaced since. The new pages were opened on that copy at 1280 and 390 pixels: no error, nothing wider than the
screen. The docs tests and the privacy scans on the release tree: clean.

**Known, and left:**
- *Refused shares.* A payer that answers "as if first" with OA-23, pays one of two lesions and refuses the other as a duplicate: no item for the
  second. A refusal of claim status 1 with CO-16 is listed only where EMA's reports are on file. Two next payers that both refuse give two items.
  One plan that pays under two names of different payer groups reads as two payers. A whole refused claim whose first payer only EMA knows is
  listed as the claim's own item, without an amount.
- *Several units and rates.* A line put wholly on the patient is not held to the price (`detect.ON_PATIENT_RATE`, a switch held off: nobody can be
  asked to pay more there). When a payer's usual amount moves so that a listed line is no longer short, no rule names why the item leaves and
  the self-check keeps it. Four helpers still read second payers' amounts (`_type_clinicians`, `_sibling_size`, `_own_product_share`,
  `_plan_amounts`). `_second_payers_answer` calls a payer's own reworked answer with reason 23 a second payer's share when a real second payer
  answered later. `_own_product_amount` mixes the lines of PAs and physicians whose remittance names nobody. A refusal of a physician's visit by
  an insurer that names no clinician is still sized at the lower price. A payment short of the price for one unit that its payer takes back
  because another insurer comes first, and that the other insurer then pays, stays in Work now for its whole price (`archive_rules`, "Replaced
  by a new answer"; it was so before). A line whose claim names a PA or NP and whose remittance leaves the units out can ask for about 15
  percent too much. Lines of part of a unit, and units put on the patient (PR-204), are neither listed nor counted. Only 17003 holds a most
  that one claim can bill (`codes.CODE_MAX_UNITS`).
- *The weekly check.* It reads short payments of one unit only. It calls a payment missed that was taken back and paid again at half, the price of
  a second procedure: its rule is wrong there, not the list. A supplement's shares after Medicare's corrected answer are on no list (few lines).
- *The map.* A line whose claim as sent names nobody we know, paid 15 percent under the price, stands on its own row. Medicare's own payments differ
  from its published fee by up to half a percent on a few rows (later corrections of cents, and the higher factor of some clinicians).
- *Takebacks.* A remittance that takes part of a payment back names the claim, not the service: it is put on the payment or the answer that adds up
  to it, a payment made again first (`Detector._place_takes`). Where none adds up, the part is put on the claim's largest payment (an overpaid
  service of the claim explains it first), and the item's step says so. A service paid in two parts, one of them taken back whole,
  can keep the short payment's item on the payment that is gone. Money given back in part makes the item smaller and counts as recovered when
  the item closes. Results counts no takeback among the money recovered (`results.RETURN_CATEGORIES`), and the weekly check judges no takeback
  a remittance names under its provider adjustments (PLB). Safe mode puts the items back, not the ledger's two tables. A take of a second
  insurer's payment is counted on the Data tab, not listed. An item whose takebacks EMA posted, every one, and whose money a person then posted
  again stays done and names the gap: the remittances say the insurer has the money, the books say it was paid (two services of one claim on the
  private copy, $889). Whether such a gap should go to the owner's list is a question for the owner. EMA's postings are weighed for all services
  of a takeback together, so one posted twice could hide another posted never. A payment short of the usual price, then a second payment, then
  one takeback of both can ask for the first shortfall twice. An item a person worked on a payment the takeback is no longer counted on stays
  beside the right services' items until the person closes it. `once.person_net` reads slowly where thousands of lines share one code and day.
- *Medicaid second.* A whole claim Medicaid refuses without naming a service stays an item without an amount. A plan's name that does not say
  Medicaid ("WellCare of Kentucky", "Molina Healthcare of Kentucky") reads as a commercial plan; this practice's EMA names all of its Medicaid
  plans so. The list and the weekly check work out Medicaid's usual price each in its own way, and can differ by a little.
- *Longer windows.* All marks today are Aetna's: its two years for a fully insured plan, commercial plans only (Aetna Medicare Advantage is left
  out on purpose; the owner can decide). Not marked: an expired item with an A/R note RemitWatch could not read, or whose follow-up day in EMA
  passed; one another product of the payer answered again; one already in the archive. An item found first after the shorter window closed is
  never made for a rate question (`detect.RATE_SIGNALS`). Results counts a marked item as lost at the shorter window, and Today's quiet line and
  the Write-off policy page say only "expired". On the Fees and takebacks tab a marked takeback shows its day only under All takebacks. Several
  lines of one claim that are each short by less than a dollar are let go one by one.
- *The figures.* On a phone the tables of Who & what and Findings by payer and clinician scroll sideways inside their own box. The Worklist's
  filter "Window still open" and "Still appealable" on the figure pages go by our own target date, Progress's "Window open" by the last day the
  money can be asked for. An item sent to the insurer whose last day has passed counts as a closed window. Today's follow-ups do not leave
  out what the skin substitute policy holds (the policy is off). A duplicate refusal paid on a later remittance leaves the list with no
  recovery recorded. A run that was killed on another machine is called dead after 3 hours and 10 minutes. The list under a figure shows "open" as the status
  of an item the Worklist calls Done or Accepted. The type and payer boxes of the list under a figure on Findings by payer and clinician offer what the
  page's own year and status hold. The EMA page's upper bound (`api_ema._upper_bound`) still counts items of any state. The panel counts
  its place in a list with the owner's items, the line above the list without them.
- *Payments not in EMA.* Of three equal payments of one line, one reversed by the payer itself and one more recouped, the reversed one is asked to be
  posted even where the books already hold what the payer left (`ema_checks._final_word_gap` does not count a recoupment; it was so before). A
  payment whose recoupment the ledger puts on the claim's earlier payment, while EMA posted the later payment and that recoupment, leaves the
  earlier one's money on no list. A code the payer replaced by another whose own payment was recouped since, all of it posted, can stand on two
  items for the one service (the first price and the new one).
- *Contracts.* A contract changes no item: detection does not judge a payment by one, and whether it should is the owner's question. A payment held to a
  contract is one at full price for a code it has a fee for, by the plan, the day of service, the place and the clinician's type; what no fee fits is
  counted and named. A second procedure of the day at about half its price is counted apart, never called short. A PDF is read where it holds text; a
  picture of a page and a locked file are refused, and the page says so. No real fee schedule has been read yet: compare a few codes by hand with the first of
  each kind before "Use this contract". A drug under a dollar given in many units can be off by up to half a cent a unit, because the map keeps the allowed
  amount of one unit in whole cents.
- *Price changes.* A change shows after five payments on each side. Three or four since are told as few, and no change. A drug's price is
  apart: it moves every quarter. Two plans of one price list are one row, so the page's dollars are the list's. An alert reads all of a payer's payments
  together, so patients who moved from one of its plans to another can look like a rate cut (the page tells it plan by plan). A clinician
  whom a plan pays less than the others for the same service has no list of its own yet: it shows where a price is opened (who is paid what). One such case was
  found by hand and is with the owner; a list of them, by money, is the next thing worth building on the map. A price that went down and came
  back still stands under "Paid less than before". Where some of a year's services have a third price, the dollars of a year can be 5 percent off. Where a
  price moved in one month for physicians and in another for PAs and NPs, one month is named.
- *Clinicians not set up.* A refusal after another insurer paid is counted as left out: a second insurer's refusals for the same reason are
  not shown beside the sign (its card stands on the first insurer's alone). A referral or authorization the network did not give (243) is no sign. Where a
  price list moved twice in one year, a clinician's larger patient share is read against the newest price alone (`insurer_signs`).
- *The surgery center.* EMA's Production report names a payment's insurer and not its plan, so its page goes by insurer, not by plan. Its own refusals
  are on no list: its remittances do not come to RemitWatch.
- *EMA's allowed amount.* On a line of several units an answer that brings no money is not another unit's own amount. On about a dozen of 200,000
  lines of the private copy it was (a second lesion all on the deductible), and the amount reads as one unit's. A drug paid in two parts on one line can
  still read at double (`ema_ledger.allowed_standing`, `ema_checks.FIRST_ALLOWED_SQL`; by reading the code only, none was seen; the surgery center's own
  reader has it right).
- *Credits.* As before this release: money a payer withheld on the very remittance that paid it (a PLB J1 or FB) and EMA never took off is not taken off a credit
  (`states.unposted_takebacks` reads WO and 72). One such credit on the private copy ($36) asks for a refund to Medicare and is the patient's own money: do not
  send it to Medicare. The credits change, which comes next, does these again.
- *A claim just Started.* An expired claim a person starts under the payer's longer window is in Work now at once; Progress keeps it under "Window
  closed", and the filing date filter calls it closed, until the next analysis.

**What waits on the owner:**
- The contracts' fee schedules, to upload (Insurers, "Your contracts"), and then their word on whether detection should judge payments by them.
- The surgery center's own remittances (they do not come through TriZetto today).
- Their word when the Vercel site can be switched off (docs/VERCEL_SETUP.md has the steps); its parts can then leave the code.
- The three things for a person named with the release before: Medicare's 20 payments ($1,003, one call), Humana's $889, and the questions kept by id in
  plans/progress/money-gaps.md.

### Earlier, 23 Dec (23:50 UTC, same session): the rest of the owner's list

**Start here.** The owner, 23 Dec: "Fix it all. Finish your to do list." The first half (the next block) is live since 17:15 UTC, as
`f2461d21`. This is the second half, one commit on top. It changes the lists: detection's rules are 2.15 and the weekly check's are version 7.
/api/health says whether the server runs it. The next session reads this block, then `plans/progress/money-gaps.md` on the work branch (its
newest "Resume here").

**What the lists hold now that they did not:**
1. *Bills left wholly to the patient's deductible with Medicaid as the second insurer.* The owner's yes of 23 Dec. Listed at most at what
   Medicaid itself usually pays for the service, where that is on file, and no word tells anyone to bill the patient. When Medicaid refuses
   such a bill for a reason that can be corrected, the refusal is the item, at the same price.
2. *A payment for several units short of the insurer's price for them.* One item a line, held to the insurer's own price for one unit times the
   units, and only where that insurer has paid several units of the code in full before. What it often pays that way (a price for PAs and NPs,
   a unit limit, a product's own price) is counted and not listed, and so are units past what the code itself holds (17003 holds 13).
3. *A payment taken back in part that leaves the service short.* One item on the payment, for what is still missing, first insurers only.
4. *A second insurer's refusal of the share the first one left,* where its remittance does not say that it answered second: a whole claim refused,
   a "duplicate", a G2211. One refusal is one item: where the refused claim has an item of its own, that one holds the share.
5. *A physician's visit paid at the price for PAs and NPs by an insurer that names no clinician,* told by the claim as sent. None on the private
   copy today; the rule waits for the first.

**What changed on what was listed:**
- An expired item that a longer filing window may still cover says so, with its last day and how to find out, on its row, in its drawer, in a
  filter, in the export and to Ask. It stays Expired: only a person can know which plan it is. `codes.LONGER_WINDOWS` holds the windows.
- Nothing under a dollar is asked for. An item a person worked stays.
- A price is never read from a second insurer's answer: it paid a share, not a price.
- An item worth nothing whose answer is in is done. (Two stood on Work now, for $0.00.)
- An expired item says on every page that nothing can be recovered, where the export and Ask still said to appeal. A second insurer's CO-22 after
  the first one paid says to send the claim as second with the first one's remittance, not to look for the plan that pays first.
- A claim that reached the payer too late names no day to act by on its row, in its panel, to Ask and in the export (desk.js `lostWhy`,
  `api_chat.due_words`, `api.file_by_day`), the filing-date filter counts it as closed, and the Write-off policy page no longer counts it as
  still appealable (`api_ema._expired_sql`; 19 items, $5,751 on the private copy). Its row counted down to an appeal nobody can win.
- A takeback is settled by EMA's books (`once.correction_net`, kind `ema`) only where no takeback the remittances show of those payments is missing
  there (`once._not_taken_back`). The books are compared as sums, remittance by remittance, never by counting the takebacks EMA shows: a payment
  and its takeback posted as one amount, or both left out, are right too. Medicare paid claims again and withheld the same money on that very remittance (a PLB J1, a $0 check). EMA had
  posted the payment and not the withholding, and 20 items ($1,003 on the private copy) said "EMA posted the takebacks" and were done. They
  are Expired now: the money was taken seven months before, and Medicare's window to dispute it has closed.
- A duplicate refusal leaves the list once the payment it repeats stands again.
- Money given back after a takeback counts as recovered once, in however many payments it came.
- A refused drug or skin substitute is worth every dose billed. It was worth one.
- An insurer that paid as if it were first and took that back before the first insurer answered is still to be asked for its share.
- Who & what and Payers & rates show what can still be asked for (Open) apart from what is past every date (Expired) and what is done or accepted
  though nobody closed it. Each figure opens the list of its own items. Ask uses the same words, and the Overview's boxes and Progress leave
  the same items out.
- Today's plan, its batches, "Work what EMA wrote off", the claims never answered, Due in 30 days and the Calculator's open appeals count what
  Work now holds, or what can still be asked for, and each button opens exactly the items its line counted (`insights._in_live`). They held
  items already done, accepted or expired: of the biggest batch's 247 items, 73 needed work. Progress's two cards open the lists of
  their own numbers too (the states `window_open` and `window_closed`, `api.STATE_FILTERS`), and every item to do is in one of them: one past
  our own date and inside the insurer's limit was in neither (111 claims, $15,486 on the private copy).
- A payment made twice of which the insurer has recouped one is no refund to send (`ema_checks._claims_unposted`). One recoupment explains one
  payment. What EMA still lacks of the other is read from the line's balance (`ema_checks._held_since`): what the insurer left there against what
  EMA holds, whatever day or number the takeback was posted under. Two independent readers went through this rule and the one above on 23 Dec;
  what they proved is mended and held by a table of cases for each.
- The insurer map (version 2): five mistakes that a second calculation of it found are mended. A second insurer's payment sent as if it were the first one's, or an
  entry that takes another payment back, no longer takes a visit out of the year's money. A drug's doses count where the insurer writes its
  modifier into the code's own field. A price that only the payments to known clinicians agree on rests on their patients alone. A visit listed
  again on a claim stored long ago counts once. A second insurer's answer makes no price here either.
- The Insurers page works on a phone, and the keyboard goes to the page after the password.
- A run that was killed is counted once, whoever found it, and a run that failed leaves nothing half done for the next one.

**What it measured** (the private world of 11 Dec; what was live, then this release):
- Lines with money still recoverable that have an item or a person's decision (coverage by lines): 94.26%, then 95.03% (2,415 of 2,562,
  then 2,410 of 2,536). That is past the owner's first 95, on this practice's data and by the weekly check's own rules. In dollars, where a
  line has a size, 96.4%, then 96.5%. Still missed: 147 lines, $5,012, then 126, $4,825. (26 lines are no longer counted as recoverable:
  nothing under a dollar is asked for.)
- Work now with no sign of being settled (precision): 98.06%, then 98.08% (45 items with a sign, both times).
- Work now: 2,665 items, then 2,690. New there: 24 payments for several units ($1,412), 11 bills for Medicaid as the second insurer ($680), 24
  refusals of a second insurer, one payment taken back in part ($200) and three others. 38 left: 36 were worth under a dollar each or
  nothing, one waits for the insurer, and one was a refund nobody should send. Of what the judges had read as right, everything stays but
  two items of $0.90 each.
- The first run of this code on a copy of the store the code before it had left: no failed step, nothing held, every self-check passed, and
  the open list moved less than the levels of the "Big change after a release" box. 331 more items in all, most of them expired or done.
  Detection takes about as long as before, with the same memory (1.68 GB at its peak).
- The last mends came after this measure. On a copy of the live store they changed one item: a payment of $29 that EMA's books already hold is no
  longer asked to be posted.

**The checks:** the whole suite (28,732 tests) in the four environments on the code of this release. 3.13, 3.12 and the pinned libraries gave the
same: 28,689 passed, 42 skipped, one expected failure, none failed. On 3.11 with SQLite 3.40.0 the 443 tests that make a store image cannot run,
because that build has no `Connection.serialize`; each one's own failure was read. Two independent readers went through the last fixes: what they
proved is mended, each with a table of cases, and what they found and this release leaves is named below. The parts of those last two rules were
broken on purpose, 28 in all: the tests missed 8 at first, and each of those has a test now. 990 small worlds of one service paid up to three
times, reversed, recouped or withheld, with many ways of posting that in EMA, were run through this code and through the code before it: nothing
that was right before is wrong now, and 59 are right that were wrong. A whole analysis on the private copy, started from the store the code
before it had left: no failed step, nothing held, every self-check passed. The map worked out again by the independent check: no new difference.
Every page was opened on that copy, and each of Progress's five cards opened the list of its own number. The docs tests and the privacy scans on
the release tree: clean.

**Known, and left:**
- *Refused shares.* A payer that answers "as if first" with OA-23, pays one of two lesions and refuses the other as a duplicate: no item for the
  second. A refusal of claim status 1 with CO-16 is listed only where EMA's reports are on file. Two next payers that both refuse give two items.
  One plan that pays under two names of different payer groups reads as two payers. A whole refused claim whose first payer only EMA knows is
  listed as the claim's own item, without an amount.
- *Several units and rates.* A line put wholly on the patient is not held to the price (`detect.ON_PATIENT_RATE`, a switch held off: nobody can be
  asked to pay more there). When a payer's usual amount moves so that a listed line is no longer short, no rule names why the item leaves and
  the self-check keeps it. Four helpers still read second payers' amounts (`_type_clinicians`, `_sibling_size`, `_own_product_share`,
  `_plan_amounts`). `_second_payers_answer` calls a payer's own reworked answer with reason 23 a second payer's share when a real second payer
  answered later. `_own_product_amount` mixes the lines of PAs and physicians whose remittance names nobody. A refusal of a physician's visit by
  an insurer that names no clinician is still sized at the lower price. A payment short of the price for one unit that its payer takes back
  because another insurer comes first, and that the other insurer then pays, stays in Work now for its whole price (`archive_rules`, "Replaced
  by a new answer"; it was so before). A line whose claim names a PA or NP and whose remittance leaves the units out can ask for about 15
  percent too much. Lines of part of a unit, and units put on the patient (PR-204), are neither listed nor counted. Only 17003 holds a most
  that one claim can bill (`codes.CODE_MAX_UNITS`).
- *The weekly check.* It reads short payments of one unit only. It calls a payment missed that was taken back and paid again at half, the price of
  a second procedure: its rule is wrong there, not the list. A supplement's shares after Medicare's corrected answer are on no list (few lines).
- *The map.* A line whose claim as sent names nobody we know, paid 15 percent under the price, stands on its own row. Medicare's own payments differ
  from its published fee by up to half a percent on a few rows (later corrections of cents, and the higher factor of some clinicians).
- *Takebacks.* A remittance that takes part of a payment back names the claim, not the service: it is put on the payment or the answer that adds up
  to it, a payment made again first (`Detector._place_takes`). Where none adds up, the part is put on the claim's largest payment (an overpaid
  service of the claim explains it first), and the item's step says so. A service paid in two parts, one of them taken back whole,
  can keep the short payment's item on the payment that is gone. Money given back in part makes the item smaller and counts as recovered when
  the item closes. Results counts no takeback among the money recovered (`results.RETURN_CATEGORIES`), and the weekly check judges no takeback
  a remittance names under its provider adjustments (PLB). Safe mode puts the items back, not the ledger's two tables. A take of a second
  insurer's payment is counted on the Data tab, not listed. An item whose takebacks EMA posted, every one, and whose money a person then posted
  again stays done and names the gap: the remittances say the insurer has the money, the books say it was paid (two services of one claim on the
  private copy, $889). Whether such a gap should go to the owner's list is a question for the owner. EMA's postings are weighed for all services
  of a takeback together, so one posted twice could hide another posted never. A payment short of the usual price, then a second payment, then
  one takeback of both can ask for the first shortfall twice. An item a person worked on a payment the takeback is no longer counted on stays
  beside the right services' items until the person closes it. `once.person_net` reads slowly where thousands of lines share one code and day.
- *Medicaid second.* A whole claim Medicaid refuses without naming a service stays an item without an amount. A plan's name that does not say
  Medicaid ("WellCare of Kentucky", "Molina Healthcare of Kentucky") reads as a commercial plan; this practice's EMA names all of its Medicaid
  plans so. The list and the weekly check work out Medicaid's usual price each in its own way, and can differ by a little.
- *Longer windows.* All marks today are Aetna's: its two years for a fully insured plan, commercial plans only (Aetna Medicare Advantage is left
  out on purpose; the owner can decide). Not marked: an expired item with an A/R note RemitWatch could not read, or whose follow-up day in EMA
  passed; one another product of the payer answered again; one already in the archive. An item found first after the shorter window closed is
  never made for a rate question (`detect.RATE_SIGNALS`). Results counts a marked item as lost at the shorter window, and Today's quiet line and
  the Write-off policy page say only "expired". On the Fees and takebacks tab a marked takeback shows its day only under All takebacks. Several
  lines of one claim that are each short by less than a dollar are let go one by one.
- *The figures.* On a phone the tables of Who & what and Payers & rates scroll sideways inside their own box. The Worklist's
  filter "Window still open" and "Still appealable" on the figure pages go by our own target date, Progress's "Window open" by the last day the
  money can be asked for. An item sent to the insurer whose last day has passed counts as a closed window. Today's follow-ups do not leave
  out what the skin substitute policy holds (the policy is off). A duplicate refusal paid on a later remittance leaves the list with no
  recovery recorded. A run that was killed on another machine is called dead after 3 hours and 10 minutes. The list under a figure shows "open" as the status
  of an item the Worklist calls Done or Accepted. The type and payer boxes of the list under a figure on Payers & rates offer what the
  page's own year and status hold. The EMA page's upper bound (`api_ema._upper_bound`) still counts items of any state. The panel counts
  its place in a list with the owner's items, the line above the list without them.
- *Payments not in EMA.* Of three equal payments of one line, one reversed by the payer itself and one more recouped, the reversed one is asked to be
  posted even where the books already hold what the payer left (`ema_checks._final_word_gap` does not count a recoupment; it was so before). A
  payment whose recoupment the ledger puts on the claim's earlier payment, while EMA posted the later payment and that recoupment, leaves the
  earlier one's money on no list. A code the payer replaced by another whose own payment was recouped since, all of it posted, can stand on two
  items for the one service (the first price and the new one).
- *Credits.* Money a payer withheld on the very remittance that paid it (a PLB J1 or FB) and EMA never took off is not taken off a credit either:
  `states.unposted_takebacks` reads WO and 72. Such a credit asks for a refund nobody is owed. One on the private copy ($36, Medicare): do not
  send that refund. It was so before this release; the next one mends it.
- *A claim just Started.* An expired claim a person starts under the payer's longer window is in Work now at once; Progress keeps it under "Window
  closed", and the filing date filter calls it closed, until the next analysis.

**Next:**
- The rest of the insurer map, which the owner asked for on 23 Dec ("I'd just like the entire to do list to be done, including the insurer
  map"): a place for the practice's contracts (a fee list, or a percent of Medicare's fee) with what is paid beside what was agreed; the owner's
  own names for coded plans; alerts of a plan's price cut, price rise and first payments; the signs that a clinician is not set up with a plan;
  the surgery center's own fees against Medicare's (from EMA's books: no remittance this app reads carries them); the older rate pages folded in.
- With it: the credit named under "Known, and left", and `ema_lines.allowed`, which adds the allowed amount once for each posting of a line.
- When the owner says the Vercel site is off: take its parts out of the code, the tests and the documents.

### Earlier on 23 Dec (17:15 UTC, same session): Ask answers better, and nobody's saving costs an analysis a step

**Start here.** The insurer map (the next block) is live since 05:40 UTC, as `4e372682`. This is the small release after it, one commit on
top. It changes no list, no amount and no state, and not the map's tables. /api/health says whether the server runs it. The next session reads
this block, then `plans/progress/money-gaps.md` on the work branch (its newest "Resume here").

**1. No step of an analysis is skipped because people save while it runs.** An analysis writes to small tables of its own in about a hundred
places, and Python opened a transaction before each of them. From then on the run saw the store as it was at that moment, and the first thing
a person saved made its next write fail ("database is locked"): the steps for denials in EMA, for payments never posted and for payments rarely
made were left out of that run. `store.Connection` ends such a transaction at once, in one place for all of them. The test saves something
after every single statement of an analysis (`tests/test_own_tables_hold_no_view.py`).

**2. Ask.** There is no API key in the session's container, so Ask was tried with a Sonnet-level model over an invented practice, with the real
tools and instructions, and a second reader worked every figure out again from the rows. Most of what was wrong came from what a tool told the
model, so that is where it is answered, each with a test:

| Trial | Questions | Right | Right, but could be clearer | Incomplete | Misleading | Wrong |
|---|---|---|---|---|---|---|
| First, on the map's release | 24 | 8 | 5 | 5 | 3 | 3 |
| Second, with the first one's answers in | 20 | 6 | 9 | 2 | 2 | 1 |
| Third, shorter, half of it questions that went wrong before | 12 | 3 | 2 | 3 | 4 | 0 |

What it does now that it did not:
- A plan is found by the name the practice uses ("Aetna Maple"), and an insurer's name gives each of its plans' figures and what they come to.
- Every price says what it rests on: how many payments, of which year, how many at that price, and whether they are the plan's own or those of
  every plan on its price list. An allowed amount is told as what the insurer allows, with the patient's part in it, never as what it paid.
- A percent stands under what it is of. Where a price is compared with the practice's own charge, the percent of Medicare's fee is given too.
- "What changed" says of an insurer with no payments last year whether its prices moved inside this year.
- A workbook of every price has a second table: what is not in it, and why. A list in a file is headed with its name, its filters and its sum.
- What expired is said beside what is left to work. Refusals come with the months they are of.
- A copy of a remittance is never counted in silence by a query of its own (the pages always left copies out).
- A file made again in the same answer takes the first one's place.

**The checks:** the whole suite (26,725 tests) in the four environments on the code of this release. On 3.12 with SQLite 3.45 and on 3.13 with a
recent SQLite: 26,684 passed, 40 skipped and one that is expected to fail. On 3.13 with the pinned libraries one more failed, a walk through the pages
in a browser (tests/test_hotfix2_pages.py): it reads a notice that stays on the page for nine seconds, and on the crowded machine it read it too
late. It failed again while the machine was crowded, and all four of its variants passed once its browser had its share of the processor. On 3.11 with
SQLite 3.40.0 the 433 tests that make a store image cannot run, because that build has no `Connection.serialize`; each one's own failure was read. (One
file of that run, tests/test_list_second_payer.py, lost its temporary folder to the clean-up of another test process beside it. It ran again: 58
passed.) Only two test files changed after those runs, and both ran again in all four environments (446 passed in each). 121 faults were put into the
code on purpose, one at a time: the tests missed 17 of them at first, and each of those has a test now. A whole analysis on the private copy gave the
same 17,206 items, amounts, states and events as the map release's code, with no failed step. The docs tests and the privacy scans on the release
tree: clean.

**Known, and left:** what the next block lists, but for its two first points under "Next", which are this release. On the pages Who & what and
Payers & rates, "Open" still counts what expired (nobody closed it); only Ask tells the two apart, until the next release.

**Next, the last release of the list (the owner, 23 Dec: "Fix it all. Finish your to do list"),** built on the branches `b-rates`, `b-second`,
`b-windows`, `b-pages`, `b-refused` and `b-map` and merged on `rel-b`; `plans/progress/money-gaps.md` says how far it is. It changes the lists, so it needs its own
measure on the private copy:
- bills left wholly to the patient's deductible with Medicaid as the second insurer are listed (the owner's yes of 23 Dec);
- a payment for several units that is short of the price, a payment taken back in part, and a physician's visit paid at the lower price for
  PAs and NPs by an insurer that names no clinician;
- expired items that a longer filing window may still cover are marked;
- expired money stands apart from open money on Who & what and Payers & rates;
- a second insurer's refusal of its share whose remittance does not say that it answered second (`b-refused`), and five small mistakes of the
  insurer map that a second calculation of it found (`b-map`);
- the small ones of the next block's list.

**Waiting on the owner:** the insurers' contract fee schedules, and the word that the Vercel site is off (its parts of the code go then).

### Earlier on 23 Dec (05:40 UTC, same session): the insurer map's own pages, and a wider Ask

**Start here.** Release 3 (the next block) is live since 22 Dec, 22:55 UTC, as `c44a32c5`. This release adds the Insurers page and lets Ask
answer any question about insurers. It goes to main as one commit on `c44a32c5` once every check passed; /api/health says whether the server
runs it. The billers' lists stay as they are: detection's rules did not change, and a run of this code on the private copy gave the same
items, amounts and states as release 3. The next session reads this block, then `plans/progress/money-gaps.md` on the work branch (its
newest "Resume here").

**What it shows** (Insurers in the menu; the owner's password, as on Providers; the server only):
- *Every insurer and its plans:* what each allowed in the last 12 full months, its share of the practice's money, what it pays as a percent
  of Medicare's published fee and of the middle of the other insurers, the change since last year, what a year would bring at Medicare's
  fee (or another percent of it, the other insurers' middle, or one plan's prices), and the short payments still open. On top stands the
  insurer to start with. Medicare and Medicaid, whose prices nobody negotiates, are under "Show".
- *One plan:* each code by place and type of clinician, with its price now and a year ago. Under a code: what each clinician was paid at
  each office, and the lines behind each figure, down to the claim.
- *One code at every insurer:* type a code in Find.
- *The meeting sheet:* two halves, printed one at a time. The first can be handed to the insurer: its own prices and Medicare's fee, no
  other insurer, no clinician, and no price that rests on fewer than 11 patients. The second is for the practice only. The first half also
  comes as a CSV.
- Bigger wins, Contracts and Today now give the map's percents, so one insurer never has two.

**Ask** (the owner, 22 Dec: "ask questions of any insurer contract/payment questions to make it easy for people to understand it", "a chatbot
with full data access (the same access you have right now) that can quickly generate reports or summaries", "like a Sonnet 5.5 or 5.6 level
intelligence"). For everyone signed in, without the owner's password:
- Its insurer tool answers with the page's own figures: every insurer and plan, one plan's prices, one code everywhere, what changed, what
  each clinician is paid at each office, and the payments behind a price. It gives every price the page shows, and says beside it how many
  payments it rests on, how many of them were at that price, and "fewer than 11 patients" where that is so.
- Its free queries read the map's eight tables too, each described to the model.
- A report (Word, PDF, Excel, CSV) can hold an insurers block: the server writes every row of the view itself, so no figure is typed by the
  model, and the half of the meeting sheet for the insurer can be made the same way.
- It opens with a few questions to press; on the Insurers page they are about insurers.
- The model is Claude Sonnet 5.5, as before. `REMITWATCH_CHAT_MODEL=claude-sonnet-5-6` changes it: the code is ready for it, but nobody has
  tried it live (there is no API key in the session's container). It cannot say what a contract promises: no fee schedule is on file.

**Older faults, live until this release:**
- Ask's free queries could read what they are meant to refuse, where REMITWATCH_SHOW_PHI hides patients' names: those names, by a join
  written with USING or NATURAL; the notes billers typed, by their copies in the words of an item's state, an Undo, a report, the decision
  log and a spot check; and a plan's group number and name. All of it is refused now, and a hidden table also where no column of it is named.
- A change a person saved in the last third of an analysis was undone without a word (the status back to what it was, the note gone), or it
  made the analysis fail. The save now looks at what people write once more, right before it writes (ARCHITECTURE.md, "Detection":
  `Detector._changed_meanwhile`; tests/test_press_during_run.py). On the private copy no change was lost this way, but it holds only two
  changes made by people. If a biller says "I marked that already", look at the item's history: the line of their change is there.
- An analysis that was stopped or killed while it saved could leave an item that was getting a new id without its history and faxes, and the
  next one could close again what a person had put back to work. They move with the save now, not before it.
- People who opened the site in the same second held each other up: each request worked Today's figures out for itself, all at the same time.
  On the private copy four at once waited 17 to 40 seconds and a dozen over 100, where one alone waits 1.2. One is worked out at a time now,
  and everyone who asked before it began takes its answer (`api._Together`): two and a half seconds for a dozen. The Insurers page's answers
  take turns too.
- The Calculator's surgery-center view failed in a new practice's first weeks.

**How the map is made:** ARCHITECTURE.md, "The insurer map". In short: after an analysis is saved, `insurer_map.refresh` builds eight tables
from the finished run in 12 to 17 seconds, with detection's own reading of a price, and checks its lines and dollars against the store before
it saves. Whatever goes wrong there leaves the last good map and never touches the lists.

**Where it differs from its design** (`plans/progress/insurer-map-pages.md` on the work branch), on purpose:
1. A price on 5 to 19 payments counts in the percents and totals where 60 percent of them agree. It is marked on the page, and never on the
   half of the sheet handed to an insurer. Without them half the plans had no percent.
2. What a year at another price would bring is held to the practice's own average charge: an insurer pays no more than is billed.
3. The box on top names an insurer's commercial (or Medicare Advantage) plans together, as Bigger wins does, not one plan.
4. Where the remittance names no clinician, the practice's own claim does. One insurer names none on any line; it can be compared now.
5. A price list with such lines behind it is read again with those clinicians.
6. A payer group of many small companies has no price list: each company's price is its own, and none is held to another's.
7. Ask gives prices on few payments or few patients too, with those words beside them; the design kept them from it.

**The review:** six readers tried to refute the map and two more tried to refute what they found. Everything they proved is answered, each
with a test that failed before it. The worst: an answer that listed an earlier payment again counted twice, a second insurer's payment read
as a price, and a physician's price read from visits that named nobody. Then the map was worked out a second time by a script that shares no
code with it (`scripts/check_insurer_map.py` on the branch `im-7`; it goes to `plans/tools/insurer_map/`): every class of difference between
the two was judged, and one was a mistake of the map's, now fixed. Last, three fresh readers tried to break the newest changes by running
them: the home screen's turns held; Ask's guard and the save did not, and what they found is closed, each with a test.

**The checks:** the whole suite (26,640 tests) in the four environments on the code of this release. On 3.13 with the pinned libraries and on
3.12 with SQLite 3.45: 26,599 passed, 40 skipped and one that is expected to fail. On 3.13 with a recent SQLite the same but for one test, run on
23 Dec: the day in the name of the API's own beta header (2026-07-01) was the day of an invented payment too, and the test took the header for a
leak. It now leaves the header out, and its file was run again in all four environments (77 passed in each). On 3.11 with SQLite 3.40.0 the 433
tests that make a store image cannot run, because that build has no `Connection.serialize`; each one's own failure was read. The two node checks,
the Insurers page's own check (217 values) and its layout in Chromium (16), and the privacy scans on the release tree: clean. A whole analysis on
the private copy gave the same items, amounts, states and events as release 3's code, with no failed step, and the map's own checks of its lines
and dollars against the store missed nothing.

**Known, and left:**
- An insurer whose remittances never name the clinician: detection still reads its physicians' and its PAs' and NPs' payments as one price, so
  a physician's visit paid at the lower price is not listed. Only the map reads the claims as sent. Doing it in detection too changes the
  lists, so it needs its own measure.
- Some plans have no percent: too few of their payments agree on one price, or too few were paid at full price. Each says so in words.
- A price an insurer changes inside a year shows as "Price now" once the new amount is the usual one of the year (one price of 442 on the
  private copy).
- Free questions to Ask can read the raw contract classes, for anyone signed in, as before.
- A person's change at the wrong moment before the save can still make an analysis stop, or skip one of its steps, with "database is locked"
  (`ema_errors` in the run's manifest names the step). Nothing is lost: their change asks for another analysis, which does it again. The cure
  is the next release (below).
- On a phone the tables of the sheet, the clinicians and the lines scroll sideways. Only Chromium was tried.
- The page makes no claim about the law and none about a clinician's network status. The prices are what was paid, not what a contract says.

**Next, in this order:**
- A small release of its own, on the branch `nx-locks` (made from this release's tree; saved on the work branch under
  `plans/progress/money-gaps/wip/r2/`). Two things. No step of an analysis is skipped because people save while it runs (`store.Connection`,
  one place for all of them). And what two trials of Ask showed: a Sonnet-level model answered 24 questions about an invented practice with this
  release's tools, 8 right, 13 unclear, incomplete or misleading, 3 wrong, and most of it came from what a tool told it. With the first trial's
  answers in the tools it was asked 20 more: 15 right (9 of them could be clearer), 4 incomplete or misleading, 1 wrong. The second trial's
  answers are being written there; then come the four environments, the comparison on the private copy and the scans.
- The owner's answer on the 11 bills left wholly to the patient's deductible with Medicaid as the second insurer (asked on 22 Dec; Claude
  recommended listing them). They were counted, not listed (`snb_medicaid_second_whole`; listed since the Now block's release, and the counter is gone).
- The practice's contract fee schedules, when the owner has them: until then the page shows what is paid, not what was agreed.
- Payments of several units short of the usual amount, and payments a payer took back in part: both counted, on no list (the next block).
- Detection for an insurer that never names the clinician (above).
- When the owner says the Vercel site is off: take its parts out of the code, the tests and the documents.
- What the block below lists as known and left still stands.

### Earlier on 22 Dec (23:00 UTC, same session): release 3 is live, the owner's eight answers

**Start here.** The owner answered every question of the block below on 22 Dec, and release 3 builds the answers. It goes to main as one
commit once every check passed (the owner's rule: "Release when all checks pass"); /api/health says whether the server runs it. The next
session reads this block, then `plans/progress/money-gaps.md` on the work branch (its newest "Resume here").

**The owner's answers, in their words, and what the software does now:**
1. Kentucky Medicaid takebacks stay on the list 12 months: "yes". The item says both windows: dispute it within 30 days, or send a
   corrected or new claim within 12 months of the service. Past the first, only the second.
2. List payments 3 to 5 percent short: "Yes but make sure 100% they haven't been paid elsewhere like patient portion secondary insurance
   etc". Listed from 3 percent and $1. Everybody's money on the service counts (the payer's later answers, the next insurers, the patient,
   the claim's other lines of the code): the item closes where it reaches what the service is worth, else it asks only for the rest.
3. "Bundled" cuts on lines paid in part: "Yes and explain the cuts clearly for a biller to read it and not think it was just "fine"".
   A new item (BUNDLED_IN_PART, remitwatch/part_cut.py): what was cut, for which service of that day, why it looks like an ordinary
   write-down, when it is right, and which modifier the claim lacked. A person reads the visit note before anything is sent.
4. A Medicaid missing-referral denial whose plan has few payments that disagree: "Whatever you think is best". Sized at their middle.
5. Small amounts: "I think we should include it all in case we get to a future where AI can send the appeals, then chasing even $1 is
   worth it". One floor of $1 everywhere. A denial asks for what was refused there, never for the whole visit.
6. A copy refused as a duplicate (CO-18) opens no new window: "Yes". It was so already; tests hold it now.
7. A bill the first payer put wholly on the patient (a deductible) with a second payer on file that never answered: "Yes". Listed, ranked
   by what that second payer did with this patient's last such bill, else by its own record.
8. The Vercel site: "We're retiring the Vercel site". docs/SERVER_RUNBOOK.md, "Turning the Vercel site off", has the steps. Its owner turns
   it off, nobody else. Nothing is left on it to move: its journal is empty and the last work recorded there is of 13 Nov, before the move.
   Until it is off, main still deploys it, so its code and tests stay. When it is off, they can go: `vercel.json`, `api/`, cloud.py's cycle
   and the compact image, and the Python 3.11 test environment.

**What it measured** (the private world of 11 Dec; what was live, then release 3):
- Lines with money still recoverable that have an item or a person's decision (coverage by lines): 92.99%, then 94.26% (2,322 of 2,497,
  then 2,415 of 2,562). In dollars, where a line has a size, 95.6%, then 96.4%. Still missed: 175 lines, $5,867, then 147, $5,012.
- Work now with no sign of being settled (precision): 97.58%, then 98.06% (54 items with a sign, then 45).
- Work now: 2,570 items, then 2,665. New there: 74 bills for a second payer, 7 short payments, 6 payments EMA never posted, 5 small
  denials, 4 bundled cuts ($602) and one question for the owner. Six left: four are now listed once, under the claim sent since; one
  denial and one payment were no money. Everything the judges had read as right stays.
- The first run of this code on a store the code before it had left held nothing, every self-check passed and the alerts stayed the same.
  Detection takes about as long as before, with the same memory (1.66 GB at its peak).
- An earlier note said 24 of the lines missed waited on question 2. They did not: 20 were mistakes of the weekly check itself (fixed), 3
  were payments 3 to 4.4 percent short ($66) and one a bundled cut ($130).

**The review:** four readers who tried to refute the answers found 48 problems, and one more read the fixes together and found nine. All that
can meet a real claim were fixed, each with a test. The worst was older than this release: when a payer refused a claim whole, naming no
service, and paid it later, the item closed on a bare date, the self-check found no proof (`closure_proof`) and held the whole list from
that run on. A closing now names its payment. If the server's list had stopped changing before this release, look for that check in its
runs first; the release's first run lets it go. Known and left, each named here so that nobody finds it as a surprise:
- *Refused parts.* A part refused beside a same-day payment of half the usual rate or more, with no 835 on file, is neither listed nor
  counted. A line paid in part under half the usual rate still asks for the whole rate. EMA keeps one row a reason code, so two payers
  that refuse one line under the same code read as one refusal.
- *A share beside a denial or a bundled cut of the same service* is left to that denial, also where the denial has no open item: no item
  for the share, counted (snb_denied_beside), and the weekly check shows it as missed.
- *Second payers.* A CO-22 answer with service lines ("another payer pays first") reads as done, and the weekly check shows it. No item
  where the first payer answered on paper only, where EMA holds the claim under another company's name, or where the claim was entered
  again (the last two are counted). Medicaid as the second payer of a bill left wholly to the patient is counted, never listed: a
  question for the owner (snb_medicaid_second_whole: 11 lines, $688, on the private copy; the owner's yes came on 23 Dec: the Now block).
- *A share the first payer pays itself, on an 835, after a biller billed it:* the item leaves the lists by a named route and does not
  close as done. A share let go, then refused with its whole claim, comes back as a new item.
- *Procedures of one day.* A second procedure 3 to 5 percent under its half is not listed (HALF_BAND; the same before this release). A first
  answer left wholly on the deductible, then a second answer that pays with a part cut, reads as two procedures: no item, and the weekly
  check shows it. The weekly check ranks the day by the amounts after a cut, so it can size a cut on the day's first procedure too low;
  the list has the right amount.
- *Several units on one line* are not compared with the usual amount. On the private copy about 219 payments since January 2025 look short
  that way ($5,921, not yet sorted from plans that simply pay less): the next small step.
- *Two copies of one item, or none,* in a few old and rare shapes: a new claim refused PR-243 after a takeback (no item, shown by the
  weekly check); a lump withheld after a reversal that carried nothing forward (two items for the first 35 days); a second lesion $10
  under its half beside a first one paid in full (closed).

**The checks:** the whole suite (25,824 tests) passed in the four environments, and the two node checks. The private words, the store's ids,
real amounts, long numbers and secrets were looked for in every added line: none. Two runs in a row on a private copy of the store gave
the same lists and counts.

**GitHub's test run no longer starts by itself.** tests.yml runs only when a person starts it (Actions, "tests", Run workflow), with a time
limit. The suite runs in the session's own container before each release (CLAUDE.md, "Tests"). The server's deploy waits for no check of
GitHub's: what is on main is what runs, so nothing goes to main before every check passed.

**Next, in this order:**
- The insurer map's own pages (the owner, 22 Dec: "We have to move on to the insurer map soon"). They are designed: on the work branch,
  `plans/progress/insurer-map-pages.md` (what each page shows, the tables, the units to build and their tests), and their building has begun
  there. The map's first part, the rates by product and plan, has been live since 8 Dec (plans/progress/insurer-map.md). The fee schedules
  of the practice's payer contracts come from the owner later; until then the pages show what each plan really pays.
- Payments a payer took back in part (a repricing, by an entry at the end of a remittance): counted on the Data tab, on no list. On the
  private copy 54 payments, $3,242; 16 of them are now below the payer's usual amount, by $1,340. The owner's fifth answer covers them.
- The lines the weekly check still counts as missed (147 on the private copy, $5,012 where they have a size): scattered, most for a reason
  of their own. The largest group is 15 G6001 lines of one Medicare Advantage plan that wanted a prior authorization (it paid that code
  almost never, so the check puts no dollars on them).
- Payments of several units on one line, never compared with the usual amount (the known limits above).
- When the owner says the Vercel site is off: take its parts out of the code, the tests and the documents.
- The list "Left, and known" of the block below still stands, but for what the answers above changed.

### Earlier on 22 Dec (09:20 UTC, same session): release 2 is live; what is left waits on the owner's answers

**Start here.** Release 2 (the money no list named) passed every check of the owner's rule ("Release when all checks
pass") and is live: main `a7c4d820`, 22 Dec, 08:49 UTC; Vercel built it, and the server's /api/health showed it at 08:51.
A small release follows it: the same lists, worked out faster (the Vercel site, below). The next
session reads, in order: this block, then `plans/progress/money-gaps.md` on the work branch ("Resume here, 22 Dec").
Nothing is half done: what is left is the list below, and most of it waits on an answer of the owner's.

**The owner's words of 15 to 22 Dec:** "Start release 2 now", "Redo it all" (after a container change lost two days of
work on 17 Dec: "That work loss is unacceptable", hence the save every 15 minutes), "Be more efficient with your usage",
"I want you to finish all of your work now".

**What release 2 holds.** The older list of release 1's plan, group by group, each reviewed and merged, then a review of
the whole and one last fix round:
- Takebacks: what a payer took back and never paid again, read by who took it, the units, the same day, and EMA's own
  postings.
- Payments EMA never posted: read check by check and claim by claim, with a check split over several 835s, copies and
  versions of an 835 with no trace number, and what another check's posting explains.
- The second payer: a share it was never asked for, denied, answered with $0 or took back; a share only the patient owes
  is counted apart and says so.
- Denials and claims never answered: another lesion on a claim of its own, a claim voided and entered again, the weekly
  exports read as evidence of what was sent, a claim EMA calls paid while money is still open on one of its lines.
- What release 1's review left: the export, Ask and the What to do box say the step the drawer says; dates; Medicaid's
  missing referral sized by the plan's own lines where three or four of them agree.
- The weekly self-audit reads all of this by rules of its own (AUDIT_VERSION "5"; its first run on a live site shows the
  new words, and it runs the next Monday, or at once with "Run the self-audit now" on the Data tab).

**What it measured** (the private world of 11 Dec, plans/tools/world3/measure.sh; main, then release 2):
- Lines with money still recoverable that have an item or a person's decision: 64.7%, then 93.0% (2,322 of 2,497; by
  dollars, where a line has a size, 61.4% then 95.6%). For 95% by lines about 51 more must be named or settled.
- Work now with no sign of being settled (precision): 97.66%, then 97.58%. Work now 2,489 items, then 2,570 (none left the
  list, 81 joined).
- The judge's verdicts of 11 Dec: every one of the 107 items read as right is still listed; 23 with a right item and a wrong step
  are listed (their steps were changed since, not read again); of 11 wrong amounts 10 are now right; 5 read as wrong are still
  listed ($60.25 in all); 2 unsure; 14 were not on that day's Work now.
- The whole suite on the release tree: every test passes in the four environments: the newest Python here (3.13.18, SQLite 3.53), and on
  GitHub the pinned libraries, Python 3.12 with SQLite 3.45 and Python 3.11 with SQLite 3.40 (where only the tests that
  serialize a store image fail, as CLAUDE.md allows). Both node checks pass.
- The scans of the release diff: no private word, name, id, address, real figure or secret beyond what main holds, and
  the docs test passes with the private word list.

**How a release goes to main:** one new signed commit on main (git commit-tree, parent main), never the branch's history. Its tree is
the release tree's without `plans/progress/list-quality/`, `plans/progress/money-gaps/` and the work branch's own test
workflow (`.github/workflows/release-checks.yml`, which runs the whole suite in three environments on GitHub for the
commit named in `plans/progress/money-gaps/ci/ref.txt`). Then both sites' /api/health must show the new commit.

**Left, and known** (none is new with this release unless said; the counts are of the private copy, 22 Dec):

Takebacks
- One of two lines a payer paid for the same code and day, taken back (two lesions, or the lab's two parts), reads as settled by
  the other line's payment: in the audit always, in detection when the two were on two claims. 46 services, all but one closed in
  EMA, that one answered since. The fix belongs in `selfcheck._cov_takebacks` and `detect._taken_back_items`: worth and money back
  line by line, as the denial rule reads units.
- A takeback of several lines is sized at one payment. A second payer's share taken back with no new denial beside it, or answered
  in part by yet another second payer since, is on no list. A share the first payer took back with no new answer yet is no second
  payer's item, and the audit counts it beside the takeback.
- After a takeback, a $0 answer with no reason, or the whole charge as CO-45, is on no list; nor is a whole claim denied again.

Denials
- Detection closes a second lesion refused on another claim as a copy of the first ("answers another copy of the claim"). The audit
  names it now; three such lines, all past their window. A second lesion whose first line was paid after the denial, or whose
  answers carry no claim numbers of the payer's, still reads as settled in both.
- A copy refused as a duplicate (CO-18) whose original was answered on paper reads as a gap in the audit (one line).
- One visit paid as another visit of the same day; a whole service denied and billed again in both its parts, each denied on
  another bill; Kentucky Medicaid lines (B7, 96) with another payer's posting in EMA alone; two lines denied together and one
  paid since at half or more of both.
- N770 (a remark that asks for nothing) is read as a denial.

The second payer
- Its denial where the first payer's payment is in EMA alone (a paper check) is on the lists since this release ("get the first
  payer's EOB first"), but the weekly audit has no line for it: the lists hold more there than the audit counts.
- Money still on no list (invented cases, release 1 too): the first payer denies, the second denies as second payer, then the first
  pays and leaves a share (only the counter `snb_second_answered_835` holds it); the second payer's first answer pays part of the
  share and denies the rest; one line of two units denied, then one unit paid (the other unit); a share taken back with a denial of
  another answer beside it; a second payer's denial that only EMA shows while the first payer's 835 is on file.
- An item that should close and stays: an answer that owes nothing more (OA-23 alone) after a denial; one of two lesions denied and
  then paid under half at the payer's own price.
- An item that closes too early: lesion 1 denied, then lesion 2 paid or put on the patient on a claim of its own.
- Its $0 answer dated before the first payer paid settles the share that payer leaves later: no item. A share whose EMA line the
  practice's posting rule wrote off. Both plans of one payer group: nothing is listed. A first payer's paper check of half the
  share or more reads as another payer's money in the audit.
- A second payer's claim stuck in EMA is listed beside SECONDARY_NOT_BILLED for the same share.
- After a claim is voided and never entered again, `settled.staff_figure` still reads the voided claim (L2 of its review).

Payments EMA never posted
- A check posted in part that also paid a claim Production cannot show yet reads as a gap with no item (none of the six open ones
  is of that kind).

Amounts, days and words (all the same in release 1)
- With one to four physicians' lines among five or more, the year's rate is read with the PA's and NP's lines; and a PA's denial
  takes last year's physicians' rate whole when last year shows no PA rule.
- Past the window to appeal, a CO-197 still says "Find the authorization and appeal with it" in the export, Ask and the box
  (insights.SIGNAL_LABELS). For a claim denied twice at UHC or Humana the drawer's date is the first denial's.
- The Due soonest order and the 7 and 30 day filters read the later corrected-claim limit of a denial past its appeal.
- Drawer against export: a second payer's item on a claim the payer says it forwarded, and a payment posted short.
- The self-audit reads a claim answered in part, that EMA has since called Rejected, as never having reached the payer.
- One physician's line and one PA's or NP's line of a code this year, both cut in half as second procedures, size a denial at half the
  rate even where last year's lines show the full one (so do two physicians' halves); the middle of a disagreeing record counts such
  halves too. An employer plan's denial takes the network's usual amount over the plan's own single line.
- `CREDIT_BALANCE` says to refund the patient even where the patient paid nothing (detect.py: the patient's part is never held to
  what the patient paid).

What the last reviews of 22 Dec left (every one as in release 1, or in a shape no real line has; full text in `wip/results/` on the
work branch: sk_audit, sk_pages, sk_unposted, sk_second, last_readers, r3_fix_a and r3_fix_b)
- The weekly audit: a line the remittance answered under another code, or inside another line, is counted as never answered beside
  the listed line; it names both the takeback and the second payer's denial of one share; a denial for filing late (CO-29) is work on
  the list and "filed late: lost" in the audit; two lesions refused on one claim with one of them paid since count as settled; a
  lesion refused and never answered again is settled in silence by another lesion's later payment; a second payer named only on a
  voided claim, and a second payer's 835 denial where the first payer paid on paper, are in no figure of the audit.
- Payments EMA never posted: the items of a check split over several 835s can add up to more than its deposit lacks; one EMA
  posting stands for two 835s' payments of one line; an unposted takeback explains the payment it took back and also nets the other
  payment of its own remittance; a takeback of a posted claim comes off another unposted claim of the same 835; two real equal
  payments of one claim under one number within 7 days, with no claim number of the payer's, count once.
- Payments EMA never posted, amounts: an older payment with a takeback beside a later $0 correction can list its money twice; an 835
  that pays and takes back one amount, posted under a mistyped number, can list money not owed; one claim's unposted takeback can take
  off another claim's missing payment ($25 listed of $100, where release 1 lists nothing); a $0 remittance that pays one claim with
  another's money, or an older paper payment taken back and paid again on an 835 with only the takeback posted, lists nothing; one
  posting under a made-up number stands for two payments of a claim. `_undone_here` grows with the square of the claims one check
  number reverses and pays again (1,600 claims: 1.25 s).
- Second payers, line by line, two lesions of one code and day: where the rest of one lesion's share is exactly the other's whole
  share, the other's answer still closes it ($20 of $30 and $20); both part paid on claims of their own, only the last rest is listed;
  both denied and one denied again alone, only that one's share is; shares of $40 and $20 denied on a claim of one line are split by
  charge ($30). 9 of the 1,000 or so invented histories are further from what is owed than before this release's last fixes. No real
  line has any of these shapes (none of 863). The list and the audit differ on a first payer's small paper check after the denial, on
  a deductible the first payer took back with no new answer, and on two denied lesions paid by one line of two units.
- Pages: past the window, under the rules for a patient-paid copay and a corrected claim denied again at a Medicare Advantage plan,
  the drawer shows the passed day where the row and the export show the later one; a second payer's share Medicare forwarded and a
  payment posted short have different steps in the drawer and the export; the export names the insurer's group where the drawer names
  EMA's carrier; a waiting item a person starts changes in the drawer only after the next analysis; a pattern whose only money is in
  a later window sorts as $0.

**The owner's questions** (1 to 7 were answered on 22 Dec: the block above; 8 still stands):
1. **Kentucky Medicaid takes a payment back: which clock counts?** The list gives 30 days from the takeback (the time to
   dispute it). The weekly audit keeps counting the money for 12 months (the time to send a corrected claim). Keep the item on
   the list for the 12 months, or stop the audit at 30 days? (TB11)
2. **Payments a little short.** The lists start at 5% under the insurer's usual rate (and $2). The audit counts from 3%.
   List the ones 3 to 5 percent short too? (SP9)
3. **A cut called "bundled" on a line the insurer paid in part.** No list shows these. List them? (SP12, AW4)
4. **A Medicaid denial for a missing referral, where the plan's own one to four payments for the code disagree.** Worth the
   full charge (today), the middle of those payments, or "size not known"? With five or more it is the middle already. (amounts-1)
5. **Small amounts.** Left out today: a denial under $5 that only EMA's write-off shows, and up to $25 left of a check EMA
   posted in part. You said recouping even $1 is worth it: drop these floors? (AW8, NP4)
6. **A claim sent again and refused as a duplicate (CO-18).** Today the first denial's day sets the last day to appeal.
   Does the duplicate's day open a new window? (denials' review)
7. **A bill the first insurer put wholly on the patient's deductible, with a second insurer nobody asked.** They are counted
   apart, on no list. Where they were asked, second insurers paid about 40% of such Medicare shares. List them? (OB1's note)
8. **The smaller ones**, each written out under its id in `plans/progress/money-gaps/`: DN10 (a capitation denial with a
   copay), DN12 (a claim forwarded to a carrier that never answered), SP10 (a rate item past our target day, inside the payer's
   own), AW3 (capitation on lines no 835 covers), NA8 (a whole claim hidden for one product line), NA4 (a claim nobody can
   check yet: held, or a gap?), NP9 (a Production report older than 14 days), SB4 and SB8 (the second payer's share).

**The Vercel site** is being retired (the block above). Its analysis was last run on 24 Nov, and a run of release 2 no longer finished
within its 300 seconds; nothing more is built for it.

**Private files** (never in git): the private download (the judge's verdicts, the word lists, main's measure) is needed again
in a new container; the measures can be made again with measure.sh. Results, with no private value, are in
`plans/progress/money-gaps/wip/results/` on the work branch.

### Earlier on 14 Dec (22:05 UTC, session on `claude/serene-rubin-kr4sui`): release 1 is checked and goes to main; release 2 is next

**Start here.** Release 1 (the billers' list) passed every check of the owner's rule ("Release when all checks pass")
and goes to main as one commit (below); whether both sites run it is in the progress file's newest notes. Release 2 is what is
left. The next session reads, in order: this block, then `plans/progress/money-gaps.md` ("Resume here, 14 Dec", for
release 2; the notes of 13 and 14 Dec above "Resume here, 11 Dec" hold every step with its numbers). It runs on the
personal environment `Billing-Optimizer`. The seven-day usage window was at 81% at 22:00 UTC and resets on 20 Dec at
11:00 UTC; on 14 Dec heavy agent work used about 2.4 points of it an hour.

**The owner's words of 13 and 14 Dec:** "Can you pick up where the last Claude left off?", "I really need this
application finished", "Do whatever will get this done ASAP", "Yeah continue with Extra and ultracode" (ultracode:
workflows are approved for every substantive step), "You can run a few agents to move things faster", "When you get
close to the next usage limit prep your handoff". The owner uploaded the private download of 11 Dec again on 13 Dec.

**What release 1 holds:** the merge branch's groups (holdings, the takeback state, the Work rows fix, write-offs, short
payments), the five list fixes (unposted, states, story, patient, amounts) and the row fix, step 5's fixes, all merged
with a review of every resolution (merge/money-gaps), then a release review of the whole of it in six areas plus a
critic (`plans/progress/money-gaps/wip/results/release1_review.json` and `release1_review_amounts.json`) and its fix
round (`release1_fix_round.json`, `release1_states_n3.json`): every finding the release adds, high or medium, is fixed
and its fix reviewed. One fix was left out (amounts-3, below).

**What it measured** (the private world of 11 Dec, plans/tools/world3/measure.sh; main, then release 1):
- Work now 2,513 items, then 2,489; their shortfall $276,688, then $247,065.
- The weekly self-audit: lines with money still recoverable that have an item or a person's decision, 50.7%, then
  64.7%; the money it sees missed, $103,713, then $71,125; Work now with no sign of being settled (precision), 97.62%,
  then 97.66%; possible waste $19,291, then $5,537; charges of gaps with no size, $110,537, then $50,475.
- The judge's 162 verdicts of 11 Dec: every item the judge read as right is still listed (107); of 16 the judge read as
  wrong, 11 are gone and 5 still listed ($76.76 in all); of 11 with the wrong amount, 10 are right now; of 26 with the
  wrong step, 23 are kept and 3 left the list on purpose (two wait for a window, one for EMA to post the first
  payment, as the judge's own step says).
- The whole suite on the release tree: 14,384 passed, 40 skipped, 1 xfailed, 0 failed with Python 3.13 (SQLite 3.53),
  the same with the pinned libraries and with Python 3.12 (SQLite 3.45); with Python 3.11 (SQLite 3.40) 13,110 passed
  and all 432 failures and errors are the tests that serialize a store image (that local build has no
  Connection.serialize; Vercel's has). The node checks: 79 of 79 and 143 of 143. The scans of the release diff: no
  private word, no name of the store's, of its ids only the plain words unknown and champva; none of the 12 real
  figures main held beyond what main has.

**How it goes to main:** one new commit on main (git commit-tree, parent main), never the branch's history. Its tree is
the branch head's without `plans/progress/list-quality/` and `plans/progress/money-gaps/`: those two folders hold the
saved patches, and the patches still carry some of the judge read's real figures from early test commits (their later
commits told them in invented figures). Main never held those folders and no code or test reads them; they stay on
this branch only. Then both sites' /api/health must show the new commit.

**Left for release 2** (the progress file's "Resume here, 14 Dec" has each with its file):
- From release 1's review, on main too: story_export-1 and -2; amounts-1 (it needs the owner's choice: a Medicaid
  missing referral whose own lines disagree, shown as "size not known" or at the year's middle, instead of the full
  charge); amounts-3 with its review's N1 and N2 (the unfinished answer is in
  `plans/progress/money-gaps/wip/scratch/amounts3_wip/`).
- Lows: G1 (a To do and a Sent in the same second), the bonus check's room, story_export-3 and -4, patient-2 and -3,
  audit-2, critic-4 and -5, amounts-4 to -6.
- The older list: takebacks, detection, denials, round 2 (never answered, never posted) and round 3 (the second payer),
  the critic's five, and the second session's branch `claude/serene-rubin-r2`.
- The owner's questions (the progress file's "The owner's questions", plus amounts-1's choice), not asked yet.

**Private files** (never in git): the private download of 11 Dec (the judge's verdicts, the word lists, main's measure)
is needed again in a new container; the measures of 14 Dec (`m_*` beside it) can be made again with measure.sh. The
scratch folder's results are copied, with no private value, into `plans/progress/money-gaps/wip/results/release1_*`.

### Earlier on 11 Dec (16:30 UTC, session on `claude/serene-rubin-kr4sui`): paused at a stopping point on the owner's word; two releases planned, nothing released

**Start here.** No session and no agent is running: on the owner's word at 14:20 ("Pause your work and prep handoff",
"get to a good stopping point first, finish whatever you're doing") every agent in flight finished its step, the
workflows were stopped there, and every worktree was saved. The next session reads, in order: this block,
`plans/progress/list-quality.md` ("Two releases" and "Where each list fix stands"), and `plans/progress/money-gaps.md`
("Resume here, 11 Dec": what is done and the next steps; the older "Resume here" below it keeps the details of the
private files, the measure, the four environments, the scans and the release). It runs on the personal environment
`Billing-Optimizer` (the older block's step 1 says why).

**The owner's words of 11 Dec** (each in the session's own messages):
- "You can do all of it, don't need [a clinician's] projection. AWS is [the server's host]": finish the whole checklist,
  the release included, once every check passes (the decision of 10 Dec stands: if a check cannot run, stop before main
  and say which). The server's host is in the private word list only; never write it in the repository.
- "I need you to finish EVERYTHING that's left."
- On the practice manager's findings: "every time I bring this back to [the practice manager], it seems like there is something grossly
  wrong... Even losing 5% on a claim is an underpayment, but you have to make sure that wasn't paid by the patient...
  building software that has the necessary checks in place to ensure that it doesn't need you anymore." Then: "Why
  can't you work through the claims you have all the data. The problem isn't recency." The judge read of 162 Work now
  items followed (plans/progress/list-quality.md), and its fixes.
- The idea of checking claims in the owner's EMA through a browser was dropped by the owner ("Scratch that").
- At 12:30 the owner asked how much was left ("This is getting egregious"; "I mean done with everything. The whole
  checklist"): about 15 hours of machine time at the session's estimate, in two releases (below). The owner did not
  object to two releases.
- Not answered yet: the owner's questions of the money-gaps work
  (15 ids in `plans/progress/money-gaps.md`, "The owner's questions", put to the owner as 13 questions in plain words),
  and 45 to 135 minutes a week of the practice's people for spot checks (not built).

**What the live server showed** (read on 11 Dec with the owner's sign-in, read only, GET only): patients' names are
shown; EMA's A/R and Production reports last arrived on 20 Nov, so the server could not see anything done in EMA since;
the note reader had never read a note (no A/R report since it shipped); nobody records work in the app (0 items Started
or Sent). The owner's answer: "The problem isn't recency": the judge read then found that every wrong item it read was
a rule reading the rows wrongly, not stale data. Fresh EMA exports still matter: see `plans/progress/list-quality.md`. The server's critical self-check failed in its
run of 11 Dec 02:57: 42 open items ($9,085) left the list with no reason recorded. The cause read on 11 Dec: the
rules that conclude something from what EMA lacks pause once the Production report is more than 14 days old (it was
from 20 Nov), and the self-check kept those items with a note, so nothing was lost; fresh EMA exports settle them. It
does not gate release 1; if it fails again after fresh exports, read the diagnostic bundle (docs/TROUBLESHOOTING.md).

**The two releases** (`plans/progress/list-quality.md`, "Two releases"):
- Release 1, the billers' list first: the merge branch's groups (holdings, the takeback state, the Work rows fix,
  write-offs, short payments), the five list fixes and the row fix's answer once each passes its gate (a commit still
  flagged after two review rounds stays out), the earlier review's four confirmed findings fixed (step 5), then the
  measure with the judge's verdicts, the four environments, the scans, the push to main, both sites' /api/health.
- Release 2, the rest: takebacks, detection, denials, round 2 (never answered, never posted: audit and detection) and
  round 3 (the second payer), each once accepted, the critic's five findings, then the same checks and the push.
- A group or commit with an open high or medium finding is left out of a release, never shipped with it.

**Privacy: what was where, and what was done** (on the owner's word of 11 Dec: "I'll take your recommendation for the
history"):
1. A real payer plan's name (flagged by a review as a possible alias of the practice's) and 2. a few of the judge
   read's real amounts, code combinations and day offsets (copied by builders from their private task files into early
   test commits of the list fixes, which the hourly saves pushed as patch files) were in the work branch's commits from
   the checkpoint of 04:30 on. No name, date of service, claim, member or check number was among them, and none of it
   reached main. At about 19:00 UTC the work branch's history was rewritten from that checkpoint (git filter-branch,
   each new commit signed): the plan name is replaced by "[a payer plan's name]" in every version of the two files that
   held it, and the saved list patches were taken out of the old checkpoints (the current, clean ones are in the newest
   commit). A scan of every file version and message of the branch since main finds neither. Every commit from that
   checkpoint on has a new hash: plans/progress/money-gaps/wip/rewrite_map.txt maps each old hash to its new one, and
   the documents' references were updated (the results in wip/results/ keep the old ones). GitHub can keep the old
   commits reachable by their hashes for a while; GitHub's support removes cached commits on request. The plan name is
   in the private alias list the checks before every push read, and the list branches were folded
   (plans/progress/list-quality/fold_map.md), so neither comes back.
3. On main already: a guard test (tests/test_guard_b_ema_side.py, from the review of 9 Dec) told one real item's
   amount and code; the branch's 6fa8d2d (folded into list/unposted) tells it in invented figures, and main's history
   keeps it. And one real item's priced amount and its plan's group rate (the amounts review's F8) are in main's
   remitwatch/detect.py comments, tests/test_expected_amounts.py and plans/progress/guard-DE.md since an earlier
   review: still to be told in invented figures (the progress file's R2, step 0). main's history is left as it is
   (rewriting it would disturb both sites' deploys).
Release 1 goes to main as one new commit whose tree is the release head's, never as the branch's history (the progress
file's R2, step 5).

**Where everything is.**
- `plans/progress/money-gaps/wip/`: every build worktree saved as patches (`save.sh`; `apply.sh` makes them again),
  `README.md` (the checkpoints, the counts, what each folder holds), `results/` (each workflow run's full result: the
  builders' reports and every review's verdicts; the judge read's amounts replaced by [amount] in the list-fix runs),
  `scratch/` (the reviewers' failing tests, probes, sketches and drafted fixes, invented data only, that the next steps
  start from, every round's to the pause, with two worktrees' work in hand as `worktree_*`; `scratch/workflows/`: every
  workflow script of 10 and 11 Dec).
- `plans/progress/list-quality/`: the list fixes saved as patches (`save_list.sh`; it also saves the two step-5
  worktrees s5-sp and s5-dw), and `fold_map.md` (the fold of 11 Dec: each branch's old commits and their new ones).
- The merge branch merge/money-gaps is local; its head a23f74d is 6e86766's second parent (the progress file's R0).
- `plans/tools/privwords/check_push.sh`: the checks before every push, in one script (README there).
- Private, not in git, in this container only: `$RW_PRIV` (/root/rw-priv: the private world and its measure of main,
  the judge read's packs and verdicts `judge/gold.json`, the private word lists, the list-fix runs' unredacted results in
  `results/`) and the session's scratchpad (the judge read's task files). A new container rebuilds the world and the
  word lists (step 2a, about 30 minutes, the 837s an hour more; words_payers.py for the payer names). The judge's
  verdicts, packs and task files cannot be rebuilt without a new judge read (the owner's yes): at the pause the owner
  took them, with the word lists, the unredacted results and main's measure outputs, as a download
  (remitwatch_private_2026-12-11.tar.gz, about 2.4 MB, its README says how to restore it into $RW_PRIV). A new session
  asks the owner to upload it. Without it, release 1's measure against the judge's verdicts cannot run, and the owner
  decides before main (the progress file's R2, 5).

**Where each stream stood when it stopped** (details in `plans/progress/money-gaps.md`, "Resume here, 11 Dec", and each
review's findings in full in `plans/progress/money-gaps/wip/results/`):
- In the work branch's history now: holdings, the takeback state, the Work rows fix (f6f2d07), and write-offs with
  short payments (the merge branch, merged at 6e86766 after two reviews; one medium open, the progress file's R2 step 0).
- Release 1's list fixes: unposted and states through their answer to the second review (not reviewed yet: the gate);
  story and patient through their second review (two mediums open each), amounts through its answer to the first review
  (its report cut off at the stop; its commits kept); the row fix's answer reviewed, one medium open.
  Step 5 (the earlier review's four confirmed findings and the low one): all fixed and reviewed, three accepted, two
  asked for one more change. Everything is in the saved patches of the final checkpoint (wip/README.md).
- Release 2: takebacks (its sixth fix, not reviewed), detection and denials (one open finding each after their fourth
  reviews), round 2's audit groups (four open findings after their re-reviews), round 3 (part A answered its review,
  detection reviewed with two open findings, part B not started), round 2's detection groups (not started), the
  critic's five findings (not verified).

**Next work, in order:** `plans/progress/money-gaps.md`, "Resume here, 11 Dec": R0 set up, R2 release 1 (the list fixes'
last rounds and gate, folding each list branch into clean commits, step 5's review, the merge, the measure, the four
environments, the scans, the push), R3 release 2. Ask the owner the questions above with release 1.

### Earlier on 10 Dec (16:00 UTC, session on `claude/serene-rubin-kr4sui`): money on the table, paused; the build agents' work kept as patches

**Start here.** No session and no agent is running. The next session follows the progress file's "Resume here"
(`plans/progress/money-gaps.md`) and restarts the build agents only on the owner's word (its step 0). It must run on the
personal environment `Billing-Optimizer`, which the owner picks when starting it: a running session cannot move there
(step 1 says why, and what to ask the owner).

**Where it stands.** main is unchanged: 92ec068, which both sites run (the 9 Dec block). Nothing of this work is
released. The branch `claude/serene-rubin-kr4sui` holds the 18 code commits of the block below (606fce7e to 6088df3a;
the code head is 0a348cbd, with notes-only commits after it) and, as patches, the build agents' work since: 52 commits
and five unfinished items in thirteen worktrees, none reviewed or merged yet.

**The owner's decisions of 10 Dec.**
- Finish the checklist, and release only when every check passes: the measure on the real data, the private-word scan,
  the four environments and the independent review. If one cannot run, stop before main and say which.
- At 12:40 UTC the owner asked not to restart the build agents yet. They were not restarted. A new session restarts
  them only when the owner's own message in it says to; if it does not name them, ask first (the progress file's step 0
  has the question).
- Dropbox is read through the Dropbox connector, never with a token. The environment allows
  `*.dl.dropboxusercontent.com` (the connector's download links) and the server's host (its /api/health): never write
  that host in the repository.

**What happened on 10 Dec.** Thirteen builders worked in worktrees made at 0a348cbd (round 1: the review's findings
and the audit's rules and detection; round 2: never answered and never posted; round 3: the second payer), up to ten
agents at a time, which repeated the mistake of 2 Dec below ("Do not repeat them", item 1). The account's five-hour
usage limit stopped them all twice (about 06:00 and 08:05 UTC), each time in the middle of a task: run one workflow
script (two agents) at a time and save the worktrees every hour. The review read its last two areas (short payments;
denials and write-offs): two high and two medium findings, not verified yet. The real data was fetched (the store
image, EMA's reports and every one of the store's 837 files) and main and the code head 0a348cbd were measured: the
audit's coverage rose from 50.73% to 64.23% of the lines with money still recoverable, the money on no list fell from
$103,712.54 to $71,886.27, and the list's precision stayed at 97.62%; detection gives the same items but one takeback
($41.77). Part of that drop may be the money the unverified findings say is hidden: the merged head's measure tells.

**Where everything is.**
- `plans/progress/money-gaps.md`: the state, the measure, the catalog of every way a line lands on no list (each item's
  status), the owner's questions, and "Resume here", steps 0 to 9 (with 2a), from the owner's word to the release.
- `plans/progress/money-gaps/wip/`: the build agents' work, one folder per worktree with work (ten; its README says
  what each holds, where the groups collide and the order to merge); `apply.sh` makes the thirteen worktrees again from
  it, `save.sh` saves them into it, `conflicts.sh` lists the branches that change the same lines.
- `plans/progress/money-gaps/workflows/`: `round1a.js`, `round1b.js`, `round2.js`, `round3.js` restart the builds,
  each group followed by a skeptic's review; `verify_unread.js` verifies the last two areas' findings. Edit the
  settings at their top first (each names them).
- `plans/progress/money-gaps/review/`: the independent review's findings in all four areas.
- `plans/tools/world/README.md` ("Downloading": the store image and the reports, about 30 minutes, needed before the
  first push, for the private-word scan) and `plans/tools/world3/README.md` (every 837 and `measure.sh`, about an hour
  more); `plans/tools/privwords/`: the private-word scan. The private files of 10 Dec were in the session's own scratch
  folder and are not kept: build them again.

**Next work, in order:**
1. The progress file's "Resume here": make the worktrees again and the private files (no agent); then, on the owner's
   word, finish the builds one script at a time, verify the last findings, merge in the README's order, fix, review the
   merged branch as a whole, measure on the real data, the four environments, the private-word scan, and the release,
   which pushing to main makes live on both sites.
2. Then the 9 Dec block's items 2 to 4. Its "Waiting on the owner" list stands; ask the progress file's questions with
   the release.

### Earlier on 10 Dec (02:00 UTC, session on `claude/serene-rubin-kr4sui`): money on the table, paused; a review found problems to fix first

**Where it stands.** main is unchanged: 92ec068, which both sites run (the block below). The work on that block's
"Next work" item 1 is on the branch `claude/serene-rubin-kr4sui`: 18 code commits on 92ec068 (with notes-only commits
between them), none released. The owner paused it again on 10 Dec at about 02:00 UTC. Its exact state is in
`plans/progress/money-gaps.md`: each commit, how it was checked, the catalog of every way a line lands on no list in
eight kinds (each with its status), the owner's questions it found, and the steps to resume. The readers' results,
their test scenarios, draft probes, the workflow scripts, the build agents' unmerged work (`wip/`) and the review's
findings (`review/`) are in `plans/progress/money-gaps/`.

**What the commits do** (the weekly self-audit's money on the table; tests on invented data on the file store, the
compact store and its image, each part broken on purpose and seen to fail):
- The audit now finds the items that already hold a line: a whole claim's denial (a takeback before it, EMA's
  write-off of it), an EMA-only item (every line it lists), a person's decision on an item the rules no longer raise,
  the owner's rate questions and repricing requests, the owner's never-pursued codes (77600) and the owner's G2211
  question; and a claim id ending in C and digits outside EMA's shape keeps its own bill.
- It stops counting money detection rightly leaves: a takeback paid again off the 835s or moved to the patient's
  share, paid again at the paying payer's own rate, or taken twice (one payment at most); a G2211 beside a visit with
  modifier 25, and the post-op visit 99024; a copy (CO-18, OA-18, B13) of a service the payer already allowed; a
  denial a later answer settled between payment and the patient's share; a short payment read from an allowed amount
  that only repeats the payment, short only up to a charge below the rate, split into pieces, made up since, or paid at
  its own plan's rate or in its own line of business (a Medicare Advantage plan filed as commercial); and EMA's
  automatic write-off with only routine reasons, allowed onto the patient's share, or of a charge EMA reversed.
- One state rule: a takeback is closed as paid again only on what came back after it (states.py).
- AUDIT_VERSION is 4: the allowed amount read beside the patient's share can raise a payer's rate, so the first audit
  names that rule.

**What the independent review found** (fresh readers given the diff and the rules; two of four areas read so far;
`plans/progress/money-gaps/review/README.md`). Five commits hide money in some cases: a whole-claim denial item holds
every line of its bill (606fce7e); a person's decision on a stale item holds later lines of other kinds (f30b6717,
fc0b29cf); a repaid takeback is sized by the payer group's one-unit usual amount, a takeback of a payment not on file
drops out, and a supplement's crossover answer reads as the primary paying again (a95a0068, 6518764e). One state rule
keeps a repaid takeback in Work now when EMA posts the 835's recoupment late (ce156973). And a missing filing indicator
can stop the whole weekly audit (a95a0068). None is fixed yet: the branch must not be released before they are.

**Not on the branch yet:** the build agents' 13 commits (denials DN9 with TB12, DN10, DN4; write-offs AW6a with DN8,
AW6c, AW9b, AW8; short payments SP3; takebacks TB9, TB14) and two unfinished items (DN5, SP8), kept as patches in
`plans/progress/money-gaps/wip/`, none reviewed. Its README says how to apply them (denials last: five neighbouring
edits in selfcheck.py where both sides are kept).

**Not done yet:** the review's fixes and its two unread areas; the four test environments on the final head (the audit
test files pass on 3.11 with SQLite 3.40 at d785ca3b, with no failure main does not have); the private measure (no
commit is measured on the world copies yet; the downloads work since 10 Dec: now plans/tools/world/README.md,
"Downloading", says how); the
release.

**Next work, in order:**
1. Resume money-gaps from the progress file's "Resume here": the review's fixes first, then the build agents' work in
   `wip/`, the rest marked "next" (detection's DN2 with AW7b, then never answered and never posted), the private
   measure, the four environments, the release.
2. Then the block below's items 2 to 4. Its "Waiting on the owner" list stands; the progress file adds questions (TB11,
   DN10, DN12, SP9, SP10, SP12, AW3, AW4, AW8's $5 floor, NA4, NA8, NP4's floors, NP9, SB4, SB8) to ask with them.

### Earlier on 9 Dec (02:00 UTC, session on `claude/epic-davinci-imb6tj`): handoff. Three releases are live; how to take over

**Where it stands.** main is the commit this block is in, and both sites run it (the server's /api/health; the serverless
deployment by GitHub's commit status). `claude/epic-davinci-imb6tj` is main. The releases of 8 Dec, each measured in its
own block below:
1. e98b798, the billers' worklist (afternoon block): bill the patient only while EMA still holds the money on the
   insurance side; the red flags SKIN SUB, 77600 RADIATION, RADIATION and BILL THE PATIENT with one press off the list and
   "Hide flagged"; "Most likely to win" as the default order; paid on another claim; Ask's page modules (Ask reaches every
   page).
2. 5e4322c, money on the table (evening block): the weekly self-audit's table on the Results tab, each check judged whole.
3. aef08fb, the insurer map's phase 1 (night block): units 1 to 5, fix rounds 3 to 6 and #694; x12_837.READ_VERSION 6;
   cloud.SERVING_BUILD 21.

**Waiting on the owner** (asked on 9 Dec, 01:30 UTC):
- One "Run the analysis now" press on the serverless site's Data tab. Its dashboard copy predates the three releases;
  until the press, its flags come from each item's family and rule, its order rates as if from 10 cases, and Ask answers
  that it waits for the next analysis. The run reads every 837 again once (READ_VERSION 6) and may chain several runs.
  Never press it yourself (the owner's rule); this environment cannot reach that site anyway.
- The insurer map's questions (the evening block's item 5, and the night block's decision 6 wording): fee exhibits (Q3),
  windows by plan (Q5), network gaps (Q7), naming (Q11), stored details (Q13), small plans, an unknown office state,
  the reviews the map no longer makes, and the narrower decision 6.
- From the afternoon block: confirm the one gold item now Done as billed to the patient ($916.48), and whether coverage
  lapses join the bill-the-patient category.

**Next work, in order** (the owner's six targets of 8 Dec: names, Ask, ranking and flags are done; money on the table
stands at 51% of lines against 95%; the insurer map's pages wait on the answers above):
1. Money on the table, toward the first 95: a rule (or an audit fix) for each kind on no list, largest first: a payer's
   takeback inside its window (114 lines, $44,360); a denial inside its window (303, $22,009); paid short of the payer's
   own rate (157, $12,018: measure it again on aef08fb first, the map changed the rates); written off by EMA's posting
   rule and still appealable (669, $8,757); never answered inside the filing limit (319, $7,506); never posted (75,
   $6,263); a second payer never billed (45, $1,729); an open balance (35, $793); and 578 lines with no usual payment
   ($110,537 charged). Before building on a kind, check its gap against the money, as plans/tools/probes/
   unposted_by_check.py did: the audit counted $74,853 as never posted that EMA had posted to other lines of the right
   check (fixed in 956a2ed). Each rule: a failing test on invented data on both hosts, the fix, a break check, the
   private measure (probes/audit_probe.py: the first 95 and the second 95), the four environments, the release.
2. The insurer map's units 6 to 9 and phase 2 (its own pages) once the owner answers: plans/progress/insurer-map.md.
3. The afternoon block's to-do list: the 197 denials EMA shows paid after the denial (probes/paid_elsewhere_stages.py:
   the strict rule finds 61 with a check-numbered posting on their own line, 8 with a same-day, same-code line on another
   bill, none that pass; a judge read of a sample needs the owner's yes); the older paths the paid-on-another-claim review
   named; a measured chance for the kinds no denial history speaks for (they rank at flags.PRIOR_LOW); small leftovers.
4. The scoreboard and pattern alerts (the 5 Dec blocks' plan).

**The environment** (the personal cloud environment `Billing-Optimizer`):
- Network: limited, with package registries (PyPI, npm; uv's Python downloads work) and MCP servers allowed. Allowed
  hosts (10 Dec): cdnjs.cloudflare.com, api.dropboxapi.com, content.dropboxapi.com, `*.dl.dropboxusercontent.com`
  (Dropbox's download links, each on a host of its own) and the server's own host, so its /api/health answers. The
  owner added the last two on 10 Dec. The server's address is in the private package's sites.txt and in the
  environment's settings: never write it in the repository. On 10 Dec the server answered ok, mode server, commit
  92ec068 (main's head), and GitHub's commit status showed Vercel's deployment of 92ec068 complete. No network
  secrets: the files come through the Dropbox connector's single-use links (plans/tools/world/README.md,
  "Downloading"). The
  serverless site's host is not allowed: its deployment is read from GitHub's commit status.
- Setup: `plans/tools/rw_setup.sh` installs python3's libraries and builds three venvs under /root/rw-envs: `pinned`
  (newest Python with requirements-dev.txt), `py312` (the system's Python 3.12.3, SQLite 3.45.1), `py311` (uv's Python
  3.11.1, SQLite 3.40.0), in about two minutes. It is the environment's setup script since 9 Dec (the owner approved
  it): it runs on every fresh container, before Claude starts. Tested from scratch in the session that saved it, not yet
  in a fresh session: if /root/rw-envs is missing, run it once from the folder above the checkout
  (`cd .. && bash Billing-Optimizer/plans/tools/rw_setup.sh`). Node 22 and Playwright's Chromium come with the image.
- The four environments: `RW_RUNS=<dir> PY_NEWEST=/root/rw-envs/pinned/bin/python PY312=/root/rw-envs/py312/bin/python
  PY311=/root/rw-envs/py311/bin/python bash plans/tools/four_envs.sh <tree> <tag>`, about 70 minutes on four cores.
  The container restarted twice in one night mid-run: run one environment at a time instead (`RW_RUNS=<dir> bash
  plans/tools/shard.sh <tree> <python> <tag>_<env> 3`), so a restart loses one. On 3.11 only the missing
  Connection.serialize may fail: compare its failure list with main's and read the first `E ` line of any new one.
  tests/test_panel.py's keyboard test is timing-sensitive on 3.11 under load: run it alone before judging it.
- Private data (never in git): the owner's private package `remitwatch-private-2026-12-05` (gold.json, private_words.txt,
  sites.txt, PRIVATE-NOTES.md, the billers' review of 5 Dec): ask the owner for it. The world copies: build them with
  plans/tools/world/README.md (about 30 minutes from the store image and EMA's reports in Dropbox), then
  plans/tools/world3/README.md (world3.sqlite: the world read again with main's 837 reader; the EMA ledger is the
  world's own, `$RW_PRIV/world/audit/world_ema_ledger.sqlite`).
- Measuring a tree (since 10 Dec): `RW_PRIV=$RW_PRIV [RW_PRIVATE=<package>] [KEEP_COPY=1] bash
  plans/tools/world3/measure.sh <tree> $RW_PRIV/world/world3.sqlite $RW_PRIV/world/audit/world_ema_ledger.sqlite <an OUT
  of its own in $RW_PRIV> <ORIGINAL>`: main first, with `-` as ORIGINAL and KEEP_COPY=1; then a branch with main's kept
  `<main's OUT>/world.sqlite` as ORIGINAL. It runs the self-audit's probes itself (plans/tools/world3/README.md). Delete
  each copy after.
- Releasing: the four environments and the node checks on the exact commit; the private-word docs test
  (`REMITWATCH_PRIVATE_WORDS=<package>/private_words.txt python3 -m pytest -q tests/test_docs.py`; without the
  owner's package, the list plans/tools/privwords/README.md builds, `$RW_PRIV/words/core_small_ok.txt`, and its word
  scan); a scan of the
  diff's added lines for em dashes, site addresses and id-shaped numbers (invented test ids only); the push to main;
  then `timeout 1900 python3 plans/tools/poll_health.py <package>/sites.txt <full sha>`. An automated reviewer checks
  pushes in this environment: push only after the privacy scans (a push tried before them was refused on 9 Dec).

**Branches.** Everything built is on main. The clone's local-only branches from 1 to 3 Dec (wip/rv-*, handoff/*, fix*,
wip/guard-*, wip/insurer-map*) hold only "WIP at the handoff of 3 Dec" snapshots of unchecked scratch work; their real
work reached main (checked with `git cherry` on 9 Dec). They exist only in that clone and in the owner's 3 Dec bundle.

### Earlier on 8 Dec (night UTC, session on `claude/epic-davinci-imb6tj`): the insurer map's first phase is released

**Start here.**
1. This release is `wip/imap-r4` on main: the evening's money release (the block below) plus the insurer map's phase 1
   (units 1 to 5: every insurer classified into its products, plans and networks by `remitwatch/insurer_key.py`;
   detection reads each line in its plan's rate base, so a short payment is measured against the plan's own rate for
   the clinician at that office; each item names its plan, findings.plan_name), its fix rounds 3 to 6, and #694 (an
   EMA-only denial priced as its 837 bills it; VACCN and TWVACCN claims are the VA's). plans/progress/insurer-map.md has
   the design's decisions, each round and what is left.
2. x12_837.READ_VERSION is 6: each site reads every 837 again once (the server at its next cycle; the serverless site
   over its next presses). cloud.SERVING_BUILD is 21: the serverless copy is rebuilt by its next press. Never press "Run
   the analysis now" without the owner's yes.
3. **Measured on the 24 Nov private copy** (two server cycles of the map against the released code's items, m_money):
   no item changes state. Work now 2,520 items ($270,905.61) becomes 2,522 ($270,910.63). 308 items change amount (the
   right plan's rate): 76 of the owner's Medicare Advantage items (MA_BELOW_MEDICARE) +$7,984 and 6 new ones ($6,716),
   the rest mostly done or expired items, a few dollars each. 13 items are new (2 short payments, $202). The billers'
   gold of 5 Dec: one amount it judged off is now right; nothing else moves.
4. **Next:**
   1. Units 6 to 9 and phase 2 (the map's own pages: each insurer's products, plans and networks with what each pays per
      code, per clinician and office, and where the practice is paid less than its other plans), once the owner answers
      the questions in the evening block below. One more answer is needed: round 6 narrows the wording of the map's
      decision 6 ("a type holding two such products leaves them to the named-product pass"): a large product now leaves
      its type only when its rates differ from the rest of the type, so a product is never held to another product's
      rate. The owner's yes is asked for.
   2. Money on the table: a rule for each kind on no list, largest first (the evening block, item 4.1). The map changes
      the rates short payments are measured against, so measure that kind again on this release first.

### Earlier on 8 Dec (evening UTC, session on `claude/epic-davinci-imb6tj`): money on the table is released; the insurer map is next

**Start here.**
1. This release is `wip/money-int` on main: the afternoon's worklist release (the block below) plus 3a (dollars by
   category in the weekly self-audit, on the Results tab), 3c (money rules for credits, takebacks, fees and the four known
   holes), the two fix rounds of 8 Dec, the verification's 26 claims (2dbaf67, 6b19dbb) and each check judged whole
   (956a2ed). selfcheck.AUDIT_VERSION is 3:
   the first audit after the release names its new rules in its alert. cloud.SERVING_BUILD is 20.
2. Never press "Run the analysis now" on the live site, and never start a judge read, without the owner's yes. The
   serverless site still needs its one press (the afternoon's block): this release's copy is rebuilt by the same press.
3. **Measured on the 24 Nov private copy** (two server cycles of the release, then selfcheck.self_audit; items and Work
   now are identical to the afternoon's release, item for item: only the audit and its page are new):
   - Money on the table: $219,352 on 2,752 lines, and 739 lines with no usual payment on file ($134,862 charged).
     On a list: 1,774 lines, $115,917. Held for a recorded reason (a person's decision, the owner's policy, a wait):
     540 lines, $96,363. On no list: 1,717 lines, $103,435, and 578 of the unsized lines.
   - On no list, by kind: a payer's takeback inside its window 114 lines $44,360; a denial inside its window 303 lines
     $22,009; paid short of the payer's own rate 157 lines $12,018; written off by EMA's posting rule and still appealable
     669 lines $8,757; never answered inside the filing limit 319 lines $7,506; an 835 payment EMA never posted 75 lines
     $6,263; a second payer never billed 45 lines $1,729; an open balance 35 lines $793.
   - Beside the table, never in it: money EMA posted under the right check to other lines, 625 lines $63,544 (a posting
     to move in EMA, not money to recover: 956a2ed judges each check whole, as ema_checks C4 does; before it the audit
     called $91,224 "never posted" line by line, $74,853 of it on checks EMA posted in full); what C4's explanations
     account for (fees, takebacks, a payment made twice) 309 lines $26,331.
   - The first 95 (lines with money that have an item): 51% (1,774 of 3,491). The second 95 holds: 97.6% of Work now
     shows no sign of being settled (52 of 2,194 items, $19,305).
4. **Next, in order:**
   1. A rule for each kind on no list, largest first (takebacks inside their window, denials inside their window, short
      payments), each checked against the money first (as the never-posted figure was) and measured on the private
      copy: the first 95 is the target.
   2. The insurer map: `wip/imap-r4` (`$SP/imap4`): fix round 5 (2117cd9), the merge of main e98b798 (6da3251:
      x12_837.READ_VERSION 6), #694 (a47e0c1: an EMA-only denial priced as its 837 bills it; VACCN and TWVACCN claims
      are the VA's). The rates lens of check 4 (seven scratch tests) is being fixed. Then the merge of this release
      (SERVING_BUILD 21), the four environments and the private measure.
   3. The afternoon block's to-do list (paid on another claim, older paths; a measured chance for the kinds no denial
      history speaks for; small leftovers).
5. **For the owner** (the insurer map's choices; the code's choice until answered):
   - Q3: the fee exhibits of the practice's payer contracts, so the map compares what is paid with what was agreed.
   - Q5: should filing windows, routes and filters follow the plan the remittance names (a Medicare Advantage plan filed as
     a PPO)? Some windows would get shorter. Until then only rates follow the plan.
   - Q7: network gaps: a clinician paid out of network by a plan the practice is in. Until then the map shows the rate
     each clinician is paid and says nothing about the network.
   - Q11: what to call an employer plan paid through two administrators. Until then "<company> <line of business>, group
     #xxxxxx".
   - Q13: may the store keep employer group names and each office's state and ZIP? Until then they are kept, and never
     appear in the dashboard's copy, logs or pages.
   - Small HMO or EPO plans (fewer than 10 lines): hold their reviews until their own fees show? Until then off
     (TOO_NEW_HELD): listed as before.
   - A surgery center's denial whose office state is unknown: Kentucky's share, the lower of the two states' shares, or
     not sized? Until then Kentucky's share.
   - The reviews the map no longer makes (decision 8): accept them in code (selfcheck.RELEASE_ACCEPTANCES) or check each?
     Until then the self-check keeps them listed with its note.

### Earlier on 8 Dec (afternoon UTC, session on `claude/epic-davinci-imb6tj`): the billers' worklist release (bill the patient, red flags, most likely to win, paid on another claim) and Ask's page modules

**Start here.**
1. `git log --oneline origin/main | head`. This release is on main: the merge of `wip/release-1208` (main 9b788da plus
   `wip/paid-elsewhere`, `wip/bill-patient` and `wip/ask-int`, then a754925, 79311e8 and the brief's speed, 280e245 and
   the commit after it). Each site's /api/health shows the commit it runs. Tests: the full suite passes on Python 3.13,
   the pinned libraries and 3.12 (10,454 each) and both node checks; on 3.11 only the store-image tests fail, as allowed,
   and the item panel's keyboard test (tests/test_panel.py) is timing-sensitive there under a loaded machine: the brief
   came back 165 ms slower than main's on 3.11 until 280e245 counted the flags in one pass (now within about 30 ms).
2. Never press "Run the analysis now" on the live site, and never start a judge read, without the owner's yes. **The
   serverless site needs one press after this release** (ask the owner): its dashboard copy was built by SERVING_BUILD 18
   and this release's is 19. Until that run, its lists read each item's flags from its family and rule (flags.has_sql)
   and rank a rate as if from 10 cases, and Ask answers every question with words saying it waits for the next analysis
   (the copy has no names table to mask typed names with). The server rebuilds by itself at its next cycle: flags.py is in
   the rules hash, so detection runs again and stores every item's flags and case counts.
3. What is in it:
   - **Bill the patient only while EMA still holds the money on the insurance side** (28f22b2). A bill-the-patient item
     leaves Work now when EMA's own reports show the patient side handled: `patient_billed_in_ema` (the balance is on
     the patient's account in EMA's A/R), `share_written_off_in_ema` (EMA's posting rule wrote the share off: Done, and
     counted as given up without a decision), `patient_settled_in_ema`, `insurance_paid_after_denial`. The owner's
     report of 8 Dec ("the first claim [the biller] opens is this one where the patient was billed") is this rule's test.
   - **Red flags, one press, most likely to win** (a19d454, a754925; remitwatch/flags.py is the one definition).
     SKIN SUB, 77600 RADIATION (UnitedHealthcare's own sentence on its items), RADIATION and BILL THE PATIENT are red
     boxes on Today, the Worklist and the item's panel. Every flagged row has one press that takes it off the list as a
     person's decision (Let go with the flag's reason, or Billed the patient), with Undo. "Hide flagged" says how many
     items and dollars it hides. Flagged items come after every unflagged one. Today and the Worklist open on "Most
     likely to win": money already received first, then the payer's recovery rate for the pattern ranked by the low end
     of its 90% Wilson range (the run stores the cases, findings.recovery_n), so 2 paid of 2 never outranks 95 of 100. An
     item no denial history speaks for (a short payment, a claim never answered, a second payer never billed) ranks as an
     even chance on little evidence (the low end for 5 of 10, about 27%: a754925), never below a denial paid 0 times in
     30. Nothing to win comes last. "Most likely money first" (rule 4's order) stays in the Order menu; every count,
     total and figure is unchanged (docs/OPERATIONS.md, "Most likely to win").
   - **Paid on another claim** (321a790, 91d912e): a denial its corrected claim paid, on a check EMA posted to the denied
     service's own line, is Done when the 835 line paid exactly what EMA's postings under that check net to on the
     service, it is the only such line, EMA took nothing back since, the payer is the same company in the same role
     (CARC 22 or 23 means second payer whatever the status says), the item has a rate on file, and EMA does not hold the
     same service again for the patient on another claim. A person's Reopen of it holds. Short of the rate: listed for
     the rest.
   - **Ask's page modules** (`wip/ask-int`: 3d82d2d, 8c8660e, c24f5ba, 79685de; 79311e8 calls a route by name): today,
     health, alerts; item, payer rules, providers, provider; rates, breakdown; payments, policy; collections; and a
     `pages` tool for twelve more pages (the Calculator, the Data tab, Appeal everything appealable, Progress, Results'
     mistakes, spot checks and people, the uploads needed). Names typed into a question are masked however they are
     typed, on both hosts, archived patients included (a new `archive_names` table); a stale feed is said beside every
     worklist figure; an input a tool does not take is said, never dropped. Ask takes the Flags filter and the new order,
     and says each item's flags and chance.
4. **Measured on the 24 Nov private copy** (two server cycles of the release, plans/tools/world3/measure.sh, against
   the names release, m_rel2):
   - Work now 2,563 items ($275,225.67) becomes 2,520 ($270,905.61). All 43 moves are bill-the-patient items EMA already
     handled: 30 shares EMA's posting rule wrote off ($2,333.26, now counted as given up), 6 bills already on the
     patient's account ($1,711.15), 7 settled ($275.65). No other item changes state.
   - The billers' gold of 5 Dec: one item the review marked as work (a $916.48 whole-claim denial the payer put on the
     patient) is now Done as billed to the patient in EMA. For the owner or the biller to confirm. Nothing else moves.
   - Paid on another claim closes nothing on the copy. Of 1,877 Work now denials, 61 have an EMA insurance posting
     under a check number on their own line, 8 a line of the same date and code on another bill on that check, 7 pass
     the same-service guard, and those 7 are another patient by the keys (6) or reversed (1). The 197 counted on the
     morning of 8 Dec came from a looser test (any later insurance posting whose check is in our 835s, any payer, any
     line). What those 197 are is to-do 3 below.
   - The default Worklist's first 60 (Most likely to win): 32 payments EMA never posted ($17,580.91, "Money received"),
     then 28 denials with a strong record (10 "Nearly always paid", 13 "Paid 9 times in 10", 5 "8 or 7 in 10"), no
     flagged item. Three of them ($54.02, rules open and follow_up_due) are denials whose EMA line shows a later
     insurance payment and nothing open: to-do 3. The old default's first 60 held 43 "Chance not known" items and two
     flagged ones (a $13,848.48 skin substitute in 21st place, and a radiation item).
   - Flags over all 16,372 items: RADIATION 2,836, 77600 RADIATION 779, SKIN SUB 170, BILL THE PATIENT 19.
5. Left, in this order (the owner's six targets of 8 Dec: every claim has a patient name; Ask answers any question
   Claude can; work ranked by the chance of a win; flags with one press; no money left on the table; the insurer map
   to the spec the owner forwarded on 8 Dec):
   1. Money on the table round 3: `wip/money-int` (`$SP/moneyint`, 0b08e9d), 21 defects left from its check; every gap
      it cannot count is named on the page.
   2. The insurer map: `wip/imap-r4` (`$SP/imap4`, 94dc2f8) with its check 4 scratch tests (hosts, identity), fix
      round 5, then the merge (x12_837.READ_VERSION 6), #694, units 6 to 9 and phase 2 unit 10 to the spec of 8 Dec:
      each insurer's every product, plan and network, what each pays for each procedure, down to one clinician at one
      office. Owner questions Q3, Q5, Q7 and Q13, and RELEASE_ACCEPTANCES, wait on the owner.
   3. The 197 denials EMA shows paid after the denial (and the 3 on the first screen): what they are. A judge read of a
      sample needs the owner's yes.
   4. Paid on another claim, older paths with the same gaps (found by its review; none is this rule's): detect.resolve_elsewhere
      closes a short corrected claim under the patient's own member number as Paid with no rate check; a short item held
      by work keeps the denial's deadline instead of the corrected claim's window; `paid_later_835` has the same EMA
      takeback and Reopen gaps; detect's own-bill path closes on a token payment or one made after another payer; the
      dashboard copy shows a reopened item of this rule in its own Work now words. Scratch tests: `$SP/paidel_review_scratch`.
   5. A measured chance for the kinds no denial history speaks for (short payments, claims never answered, second payers
      never billed) from the practice's own track record, so "Chance not known" becomes a rate with its basis.
   6. Small leftovers: the first-visit guide's "Show me the first item" still opens the soonest item; the owner's list and
      Results' similar-items link keep their old order; Ask's Providers and Provider tools say a stale feed but have no
      test of their own; Ask masks a Title Case word next to a patient's name (a payer's name typed that way goes with it).
   7. For the owner: should coverage lapses (PR-26, PR-27, PR-200) join the bill-the-patient category? They stay Done.

**The owner's orders of 8 Dec 2026** (verbatim; the release above carries them):
- "Bill the patient should stay in work but have a separate category that can be filtered out and have a separate flag
  that indicates this very obviously."
- "We also need to flag IN THE HOMEPAGE the ones I told you likely wouldn't get paid, like skin subs and radiation from
  UHC, for example. Like some red box saying 'SKIN SUB' and '77600 RADIATION' so she knows to ignore or filter out. She has
  like 10 minutes a day to go through this stuff. SHE CANNOT WASTE TIME ON USELESS ITEMS. We know UHC doesn't pay 77600,
  and we know some skin sub claims are under audit. It doesn't mean they leave forever, but it should be obvious that this
  is what it is, so a biller doesn't waste time clicking into it."
- "And the default 'organization' on the homepage should be likely wins. Guaranteed wins. It should be ranked in order of
  likelihood to win."
- "Work is ranked by win probability and answers to 'is there anything left to do for the biller' / Flags exist for items
  that are very unlikely to be won, but there is still potentially 'something to do' - every flagged item should have a
  button that basically removes from the worklist with one click, obvious on that worklist / There's no money left on the
  table"

### Earlier on 8 Dec (morning UTC, session on `claude/epic-davinci-imb6tj`): the Work now mends, the owner's three decisions of 7 Dec and every patient's name are released together

**Start here.**
1. `git log --oneline origin/main | head`. This release is on main: the C-1, C-2 and #706 mends, build 1 (built and held
   off), and the owner's three decisions of 7 Dec below. Each site's /api/health shows the commit it runs.
2. Never press "Run the analysis now" on the live site, and never start a judge read, without the owner's yes.
3. Not in this release, each on a local branch (on no remote: the owner holds them in a git bundle,
   `remitwatch-unfinished-2026-12-08.bundle`, restored as 5 Dec's "Start here" says), each with its independent review
   done and its fix round running when this block was written:
   - Money on the table 3a and 3c: `wip/money-int` (`$SP/moneyint`) = this release plus 3a (fabb99f) and 3c (879a10f).
     The review found six defects (a service paid on two checks keeps only one check's dollars; the money EMA left
     unposted put on the wrong service; a line with no usual payment said as $0; "Not measured this week" while the
     weekly audit is on schedule, since the audit ran every 7 days and the table counts ISO weeks; a short payment on a
     check EMA posted short dropped; the serverless planted-name test never ran the audit). Run wf_100c9cf9-28f fixes
     them (the decisions: same-kind lines on one service summed, different kinds kept apart; unposted money placed
     service by service; unsized lines named with their charge; the audit's cadence is the ISO week) and verifies
     through three lenses. Then the private measure (the current release's audit on the 24 Nov copy, for the baseline:
     coverage 44%, 1,457 of 3,849 lines listed, 1,853 missed, $185,160.23; possible waste 78 items, $21,291.23 of
     2,233 Work now) and the four environments.
   - Ask's page modules: `wip/ask-int` (`$SP/askint`) = this release plus the five modules (today, health, alerts;
     item, payer_rules, providers, provider; rates, breakdown; payments, policy; collections), registered and open to
     everyone (3d82d2d: the review's findings a to h mended, 504 tests in each of the four environments). Run
     wf_c3654cf4-675 mends what the integrator left (a storage refusal said as an unknown filter, the collections
     tool's 15 payers against the panel's 25, the doc's eight model calls against MAX_ROUNDS 10, dead code) and
     reviews privacy, page parity and robustness.
   - The insurer map: check 3 of fix round 3 (43dea2f) found round 3's three cases fixed but three new highs (D1: a
     class with no schedule of its own read at the rate of the schedule that took its label, its network lines
     included: false reviews; D2: one review across two schedules of one label; ownership moving between runs, which
     lists a plan's review twice), and older highs (a review listed twice on upgrade at an exact half, a group named by
     a few remittances, a time split, a corrected base, two named products in one type; a split plan's denial sized at
     the network's rate and its review lost). Run wf_92cbf309-bbf makes fix round 4 on `wip/imap-r4` (`$SP/imap4`,
     from 43dea2f; the decisions: an alias only for lines too few to judge; a vanished review whose lines this run
     lists passes to its heir through finding_heirs, a person's work with it; no label shared across rate bases; a
     group named only by 10 REF*1L lines; a split plan's two schedules back each other) and checks it three ways.
     Then the merge of this release (x12_837.READ_VERSION becomes 6: this release's 5 is the names, the map's 5 its
     group, office and taxonomy columns), #694, the private measure and the four environments. Accepting the
     release's reviews the map no longer makes (selfcheck.RELEASE_ACCEPTANCES) is the owner's call: to-do 19.
4. What waits on a person is the list at the end of this block. The plan after this release: finish money on the table
   (what needs no person), then the insurer map (task #135), then the scoreboard.

**The owner's decisions of 7 Dec 2026.**
- A payer's no-coverage answer cannot be worked (PR-26 coverage not started, PR-27 ended, PR-200 lapsed): nothing is
  recovered from a payer, and EMA bills the patient as any patient balance. Rule `patient_no_coverage` (states.py) makes
  the item Done, sized at what the payer put on the patient, with the payer's answer as its proof row. The exception: a
  claim for which EMA holds another company's plan as the primary payer still goes to that plan (`rebill_covering_payer`).
  PR-288, PR-49 and PR-204 stay "bill the patient" (decision 2 of 26 Nov) until the owner says otherwise.
- Ask is not locked to the owner ("Ask shouldn't be locked to Owners"): the clinicians' figures answer anyone signed in,
  whatever password is sent. The Providers tab itself keeps the owner's password. Patients' names in Ask still follow
  REMITWATCH_SHOW_PHI.
- Patient names are shown, never scrambled ("We should not be scrambling any names, we should be showing ALL of them. It
  makes it incredibly difficult for our billers to trace through EMA"). The 837 reader keeps the patient's name
  (READ_VERSION 5: each site reads every 837 again once to fill it in) and EMA's A/R reader keeps the patient name beside
  its key (it arrives with the next A/R export each site reads: an export read before is not read again, and the
  snapshot's content id leaves the name out so it stays the same). A row with no remittance of its own takes the first
  name a source gives (api._loose_people): a remittance of the same claim ID, its 837 (with the member ID it was billed
  under), a remittance of another claim of the same EMA patient, EMA's A/R by claim ID or EMA's claim link, and last, on
  the server, the 837 whose patient EMA's Production ledger keys the same way (name and birth date: ema_lines.person =
  claims_837.person_key), for a line the ledger alone knows by its claim link (the name only: the member ID shown is
  the one EMA holds for the row's own claim). Payers spell one patient several ways: the newest spelling is shown when
  every two spellings have the same surname (letters only: O'TESTER is OTESTER) and the same first given name, with a
  middle name or suffix only one record gives set aside and an initial agreeing with the name it starts (api._same_person);
  anything else (a parent and a child, ERIC and ERICA, two sisters ALPHA BRAVO and ALPHA CHARLIE, middle initials E and
  F, a second surname, JR and SR) names nobody. A row
  about no one claim says "Many claims" (a payer's pattern) or "Payment of <day>" (a vendor's fee, a remittance EMA has
  not posted). Birth dates, record numbers and notes stay out of the store; the log scrubber
  learns the new names; the dashboard copy carries the 837's name and member ID; Ask reads them only with names on.

**Measured on the private copy** (the 24 Nov data, two server cycles, each change against its own baseline):
- The C-1, C-2 and #706 mends together (against the split's baseline): one item moves (the #706 DENIED_NONCOVERED item,
  from Work now to waiting on the new claim EMA holds), 520 items' evidence changes, nothing else.
- The coverage-lapse rule (against that): 40 items move to Done by `patient_no_coverage`, 28 from "can't be checked" and
  12 from Work now ($5,981.32 off its shortfall). The judged sample's wrongly listed items fall from 80 to 75; one item the
  judges had as rightly listed (a coverage-date denial, judged under decision 2) leaves Work now by the owner's new
  decision. The measure also showed a done item falling from the patient's share to the claim's modelled rate; fixed
  (sized at the share), with a test.
- The release tree (against the coverage measure): no item changes state and Work now is unchanged; 26 done
  whole-claim denials now carry the patient's share (together $6,873.98 more; the owner's example reads $2,374.77, the
  whole charge the payer put on the patient).
- Build 1 stays switched off (`detect.ON_PATIENT_RATE = False`) until the judges read its items: switched on, 25 items
  differ (18 items, about $584, and six moves on the owner's line).
- Names on the 24 Nov copy (the release's reader run over the copy's 5,383 source 837s on a scratch table: every one of
  the 158,573 claims sent got its name, in about two minutes): of the billers' Work now rows, 598 showed no name before
  and 8 do with this release (5 claims EMA says never went out, which the next A/R export names; one rejected before the
  payer and one never answered, which nothing names; one remittance EMA has not posted whose remittances name two people
  with nothing in common). 24 payment rows say which payment they are about. The owner's example of 7 Dec (a claim no
  payer answered, whose name TriZetto shows) is named by its 837, the same name TriZetto shows. Measured again on the
  release commit with the app's own lookup (api._with_patient, names on, every 837 read again on a copy): the billers'
  Work now rows are 2,462 named ($254,354.51), 24 that say what they are about and 8 with no name ($5,664.20); the
  stricter same-person rules of the two reviews name nobody fewer (the second-given-name rule unnames no row; the whole
  check unnames one, whose remittances name two people with nothing in common).
- The coverage-lapse items are saved at the patient's share: the save applied a state's size only to Work now and
  Waiting, so a done item read the claim's modelled rate ($1,015.14 for the owner's $2,349.09 example). Fixed with
  states.SIZED_DONE_RULES and a full-run test.

**The independent review of the names change** (a fresh reader, code only; every finding probed on invented data, then
fixed with a test that fails without its fix, and checked again by the same reader):
- Ask's query, live since 51b4408, read EMA's policy number (the member ID), the record and authorization numbers and a
  takeback's reference with names off; they now follow REMITWATCH_SHOW_PHI (ask_query.PHI_COLUMNS). A remittance's
  free-form references (which can hold a Social Security number) and a payment's bank accounts and tax id are never
  read (ask_query.NEVER_COLUMNS).
- A shared word made one person of a family (TESTFAM, CHILDA and TESTFAM, PARENTB); the re-check then found a prefix
  rule merging ERIC and ERICA, and nested surnames merging a mother and a daughter: now the same surname and first given
  name, every two spellings (api._same_person, _one_person).
- The re-check also found typed notes (spot_checks.note, hide_rules.note), EMA's batch name and plan group numbers
  readable with names off (now gated), the practice's tax id under transactions.payee_id and the files' names (now never
  read), and the same-patient 837 name missing from the search (now found). Its second re-check found the practice's tax
  id and receiver numbers in the interchange's receiver columns (isa_receiver, gs_receiver, receiver_id: now never
  read) and two sisters with one first name and different second names named as one (now nobody: second given names
  both records give must agree). It refuses some real variants (nicknames, ANN and ANNE as first names, a married
  surname, MUELLER and MÜLLER, typos): those rows say "Name not on file" rather than guess.
- The ledger route showed another claim's member ID; the panel printed an empty Claim row for a claim named from another
  source; the ledger lookups read the whole line table (indexes ix_el_claim, ix_el_person; no lookup for what an earlier
  source named); the person index cost the serverless image memory (not built there).
- An 837 a site has no copy of is never read again (TriZetto folder pulls; on Vercel the first load's zip members, which
  the re-read leaves out): on the server its claim takes the name of another 837 of the same patient (keyed name and
  birth date). Fetching those files again is not built: a to-do below.

**After the release.** The server reads its 837s again from its mirror in its next cycles; Vercel reads them again from
Dropbox in batches (`cloud.REREAD_837_BATCH`) within each run's time, so its rows fill in over the next presses of "Run the
analysis now". Until a row's 837 is read again it says "Name not on file", with the reason on hover.

**Tests.** On 79d7558, the whole suite in the four environments (plans/tools/four_envs.sh, three shards each): Python
3.13 with SQLite 3.53, the pinned libraries and Python 3.12 with SQLite 3.45 each passed 9,596 tests (3 skipped, 1
expected failure); Python 3.11.1 with SQLite 3.40.0 passed 9,050, and every one of its 385 failures and errors is that
build's missing Connection.serialize or deserialize (allowed; checked one by one). The node checks: 79 and 143 checks,
none false. The docs test with the private word list, and the scans of the diff for private words, the sites' addresses,
em dashes and claim ids: clean.

**What waits on a person** (the owner's rule of 7 Dec: where the work needs a person's input, take the default and list
it here). Who, what, and what happens until then.

The billers and the practice manager:
1. A biller clears the 109 items the judges flagged (the owner named a biller on 7 Dec). The list is
   billers_review_2026-12-05.csv in the owner's private package (never in git). On the server's site, open each with
   `#item=<finding id>` and do what its "what_to_do" column says. About an hour. Until then those items stay as listed.
2. Someone presses "Run the analysis now" on the Vercel site at least once a week (the self-audit runs in the run after a
   press). Until then that site's money table says "Not measured this week". Who: the practice manager to name.
3. Record work in an A/R note or in the app: a call or a portal fix nobody records is invisible to the rules (CLAUDE.md).

The owner:
4. A judge read of build 1's items (lines allowed below the payer's own rate, all of it on the patient's share). Built,
   held off and measured; the read needs the owner's yes. It costs tens of thousands of tokens an item.
5. Step 2e, the list's accuracy by category on the Results tab: showing 95% for about eight categories takes 9 to 14
   spot checks a working day (45 to 135 minutes a week of staff time). Not built until the owner says yes to that cost.
6. Step 3b, a daily check of one gap the self-audit found (owed, not owed, already settled): a person answers it. Built
   with 2e, after the owner's yes.
7. Step 3d, judge reads where the claim auditor and the self-audit disagree: the owner's yes first.
8. CO-24 (capitation): which payer groups, if any, the practice has a capitation agreement with. Until then CO-24 counts
   as a denial; the owner can accept the pattern on the Write-off policy page.
9. Payment vendors' fees already taken: whether to ask the vendors for them back. Until then they show beside the money
   on the table, never in it.
10. CO-29 with no proof of a timely send: counted as lost (filed late), shown, never on the table. Confirm.
11. The filing-window table's differences (34 on 26 Nov): some rows say a contract may set another period, which only the
    owner's contracts answer. The test ships with them frozen.
12. The rank of a whole claim's item the patient's credit holds only part of (C-1): sized at the part, still ranked by the
    whole claim's codes. Narrowing the rank needs the part recorded in the evidence: the owner's choice.
13. The insurer map's open questions 5 (do filing windows follow the contract class's line of business?) and 11 (the name
    of an employer plan paid through two administrators), and its units 6 to 9, which wait for the owner.
14. The modifier-25 rule text the owner was asked for (CMS), for the cut model's readings A and B.
15. Ask on the Vercel site needs ANTHROPIC_API_KEY set there; the button shows only where the key is set.
16. The other patient-group denials: still "bill the patient" in Work now, 50 items, $5,972.08 on the 24 Nov copy
    (PR-49 routine service 33, $2,518.08; PR-288 no referral 5, $1,187.76; PR-204 not covered 6, $494.78; PR-227 2,
    $1,140.13; four others, $631.33). Whether they too should leave Work now, as the coverage lapses did, is the owner's
    call.
17. Patient names show only where REMITWATCH_SHOW_PHI=1 is set; a site without it shows initials. Set on each site by
    whoever runs it (the server: its administrator, in its environment file; Vercel: its environment variables).
18. Not a person's: 837s a site has no copy of (pulled from TriZetto's folder; on Vercel the first load's zip) keep no
    name until a build fetches them again. The server's Data tab says how many 837 files were not found when read
    again; if that count is large, build the fetch.
19. The owner: when the insurer map ships, its first run on each site keeps the reviews of the release before that the
    map no longer makes (the self-check keeps every item that vanishes with no reason until a person accepts it). The
    owner accepts them on the Data tab, or says yes to an acceptance written in the code (as for the 27 Nov release,
    selfcheck.RELEASE_ACCEPTANCES). Fix round 4 counts how many in each test case; the private measure counts them on
    the copy.

### Earlier on 7 Dec (session on `claude/epic-davinci-imb6tj`): the service split is released; C-1, C-2 and #706 are built and measured, and their independent check sent all three back for a mend

**Start here.**
1. `git log --oneline origin/main | head`. The service split (task 718, section 1 of the 5 Dec block below) is on main
   with this block. Each site's /api/health shows the commit it runs.
2. Never press "Run the analysis now" on the live site, and never start a judge read, without the owner's yes.
3. The plan is section 2 of the 5 Dec block, in its order. Step 1 (the split) is done. Step 2: (a) still waits on the
   owner's answer of who clears the 109 in the app; (b) #706 and (d) C-1 and C-2 are built and measured (below), and
   their independent check found problems in each: a mend round is under way, and none ships before its mend passes its
   own check; (c), build 1 against rt_chk703, is not started; (e) waits until the owner has heard its cost.
4. C-1, C-2 and #706 are on local branches only (the owner's rule: push only this session's branch and main). Each is
   one commit on main 0acc5ab: `wip/fix-c1` 5ba9387, `wip/fix-c2` daed81b, `wip/fix-706` 82aab6d.

**The service split, as released.**
- Built to the 5 Dec spec. The independent check (two lenses, every finding put to a second reader who tried to refute
  it) found two things, both confirmed and fixed, each with a test that fails without its fix:
  - The items the self-check keeps (selfcheck._keep_vanished) and the worklist a held run puts back (selfcheck._hold)
    come back from the run's before-copy. On a store saved before the label they had none, and no later analysis would
    give them one: Today would have shown a "Not labeled yet" part for good. One helper (selfcheck._label_put_back) now
    labels both from the item's own codes. A label only; the hold test checks every other column is as it was.
  - Today hid a figure's only part, even when it was radiation. Now only a lone "the rest" part is hidden, since it
    repeats the figure.
- Measured on the private copy (the 24 Nov data, two server cycles, counted as of 5 Dec with the app's own code): all
  16,372 items are as before apart from the label (other 12,570, radiation 3,629, skin substitutes 173, none unlabeled);
  the order of Work now and of the owner's line is unchanged; Today's parts equal the Worklist's filtered counts to the
  cent. Work now: 2,216 items, $230,192.70: the rest 1,883, $182,351.02; radiation 330, $33,843.19; skin substitutes 3,
  $13,998.49. The owner's line: 537 items, $949,690.12: the rest 517, $881,755.81; radiation 20, $67,934.31.
- Why "the rest" is 8 items ($150.49) above the 5 Dec answer: not the split. The 5 Dec figures came from a chain of
  release runs on one copy; a fresh copy run twice by the same code lists 9 work-now items ($196.89) differently: 8 in
  Work now's rest and 1 takeback. No rule reads the machine's clock and no note was read on either copy, so it is the
  path the copy took. Which version of those 9 is right is not settled. Measure a change against its own baseline on
  the same copy, never against figures from a chain.
- After the release the server shows the split after its next cycle (the rules version changed, so it analyses again);
  Vercel after the next "Run the analysis now", which a person presses. Until then Today shows a "Not labeled yet" part.

**C-1, C-2 and #706, measured on the private copy** (the same fresh two-cycle copy, each against that baseline):
- C-1 (once.listed_once's F pass waits under a listed credit only when the credit holds every service the item is
  about; tests/test_c1_credit_holds_all.py, 47 tests): moves nothing.
- C-2 (detect._answer_days_837 reads each claim id's answers from the latest back, so a same-day answer is its own
  send's unless that send has a later answer; tests/test_answer_wait_real_time.py, 14 cases): moves nothing.
- #706 (a denial answered by a new claim to the payer it points to, shown as Payment Pending in EMA's A/R, waits on that
  payer; a takeback a call note is working waits on the call; tests/test_706_worked_rules.py, 76 tests): one item moves
  from Work now to waiting (a whole-claim denial, $112.80), one the judges had marked as wrongly listed. Nothing else
  moves. Its takeback half cannot show on this copy, which has no A/R note readings.
- The independent check (a reader per fix, a second reader per finding who tried to refute it; the readers' tests, on
  invented data, are in the session's scratch folder, not in the repository) confirmed:
  - #706, high: both new waits could run past the item's deadline, so an item went from Waiting straight to Expired,
    never on Work now and never counted as at risk. Every other piece of work nobody can confirm falls due
    FOLLOW_UP_MARGIN days before the deadline (states._follow); these two waits must too. Low: a whole-claim item waited
    when only some of its services went to the new claim; a new claim that was never pending counts as a day of work
    while the item's words still say nobody worked it; a Medicare takeback never matched, as EMA's Medicare name falls
    in another payer group than the 835's contractor.
  - C-1: a $0 line on the claim (a quality code) kept the item listed beside the credit, the same work twice (new with
    the fix); an item kept beside the credit was sized with the visit's dollars, which the credit carries; a G2211 the
    rules do pursue was exempted (older than the fix). Refuted: that the kept item's words alone mislead the bulk list.
  - C-2: a resend on the denial's day that never gets an answer of its own makes the denial read 0 days for good (new
    with the fix, and early rather than late); a reprocessing or a crossover answer still pairs with the wrong send
    (older); one branch had no test. Where the payer sends the date it received the claim, that date decides.

**The owner's question of 7 Dec: how much is left before the insurer map?** The answer given: by the owner's order of
4 Dec, step 2 (the first 95) and step 3 (the second 95) of section 2 come first. 2a to 2d are close; 2e and step 3 are
the bulk (several builds). The map does not need 2e or step 3 to start, so moving it up is the owner's call. Its branch
`wip/imap-integ` (43dea2f, units 1 to 5 built) is in this clone under refs/bundle/ (from the owner's 5 Dec bundle). Its
own path: the independent check of its fix round 3; a merge of main since 4 Dec (detect.py and cloud.py change on both
sides); #694; the four environments and a run on a private copy. Units 6 to 9 wait for the owner (open questions 5 and
11 in plans/progress/insurer-map.md on that branch). The map changes the rates short payments are measured against, so a
category figure measured before it ships moves after.

**Running the suite on a small disk.** The four environments once filled the container's disk: pytest kept every test's
temporary folder, about 1.3 GB a shard. plans/tools/shard.sh now passes `-o tmp_path_retention_policy=failed`, so only a
failed test keeps its folder. A private copy takes about 1.4 GB; delete a measured copy once its result is written down.

### Earlier on 5 Dec (afternoon UTC, session on `claude/ecstatic-fermi-orfcgo`): the owner's goals are in CLAUDE.md; the plan that serves them; the service split specified (released on 7 Dec, the block above); the libraries pinned

On 5 Dec the owner set out what the software is for, and asked for Claude's reading of it to be written into CLAUDE.md
("What the software is for", near the top). Read that first: this block is the plan that serves it. The owner's newest
line, word for word: "I want you to just be able to look at the dashboard and give me the answer, and I want your
answer and the dashboard's answer to match." So every money answer Claude gives is read off the dashboard and checked
against Claude's own count, and a question the dashboard cannot answer is a gap to build.

**Start here.**
1. `git log --oneline origin/main | head`. This block, CLAUDE.md's goals and the pinned libraries are on main. The
   service split (1 below) was not built: it is the first thing to build.
2. Never press "Run the analysis now" on the live site, and never start a judge read, without the owner's yes.
3. The owner holds a git bundle of every branch this session never pushed, `remitwatch-unfinished-2026-12-05.bundle`
   (34 branches). One of them is the insurer map's `wip/imap-integ` (43dea2f, 42 commits that are on no remote). If this
   container is gone, ask the owner for the file, then: `git bundle verify <file>` (it needs only commits that are on
   origin), `git fetch <file> 'refs/heads/*:refs/remotes/bundle/*'`, and `git switch -c wip/imap-integ
   bundle/wip/imap-integ` for each branch you need. The 3 Dec bundle (the 3 Dec block below) is older: use this one.
4. Each site's /api/health shows the commit it runs (plain `curl` works from the container; the addresses come from the
   owner and never go in the repository).

**The owner's question of 5 Dec and the answer.** "Excluding radiation and skin subs, how much money is open to be
worked on our current list." On the private copy of the 24 Nov data, release code 157b551, the dashboard counted as of
5 Dec (plans/tools/dashboard/figures.py reads these with the app's own code):
- Work now (Today's tile and the Worklist's default list, the billers' items): 2,208 items, $230,042.21. Without skin
  substitutes and radiation: 1,875 items, $182,200.53. Radiation: 330 items, $33,843.19. Skin substitutes: 3 items,
  $13,998.49.
- The owner's line: 537 items, $949,690.12. Without radiation: 517 items, $881,755.81. Radiation: 20 items,
  $67,934.31. No skin substitutes.
- Checked two ways, and they agree on every billers' item: the app's own code readers (states._skin_label_codes,
  codes.skin_substitute_kind, codes.code_category) and each item's bill lines. 71 billers' items have no code of their
  own (whole-claim denials) and take their bill's codes: 69 other services ($12,927.31), 2 radiation ($400.04); no bill
  mixes the two. The skin substitute policy holds back no item on this copy. The radiation rule counts any code that
  starts with 77; every such code on this copy is 77261 or above (radiation oncology). At a practice that bills 77001 to
  77092 (imaging guidance, mammography, bone density) the rule would count those as radiation: narrow it before then.
- A correction. Claude first told the owner that the older 2,498 items, $278,313.47 (the fifth release block's
  "billers' list") came from a run before the fifth release. That was wrong, and Claude corrected it with the owner on
  5 Dec. Both figures come from the same rules on the same copy. The 2,498 counts every item in the work-now state
  outside the owner's line. Work now counts the claim categories only (api_ema.MONEY_CATS: denial, bundling,
  downcoding, underpayment, owner), so it leaves out 334 items, $54,159.58: credit balances to refund (267,
  $34,503.43; Today's "credits to refund"), payments EMA never posted (39, $18,331.56) and takebacks (28, $1,324.59),
  the last two on the Fees page. 2,498 less 334 is 2,164 on 24 Nov; 44 waiting items came due by 5 Dec ($5,888.32):
  2,208. The block below gives Work now's expected money back (about $50,900 at the app's rates, about $126,900 if
  every item is chased) on the 2,498, credits included: work them out again on Work now's own items before they feed
  the pricing basis.
- The live site has analysed newer data than the copy, so it shows its own figures.

**The owner's other answers of 5 Dec (afternoon).**
- "If a payment isn't posted within a certain amount of time, is that something we catch?" Yes, on the server only:
  C4 (section 3 below has the rule, the 24 Nov copy's count and the gap to build).
- Pin the libraries: yes, done. requirements.txt names all 42 runtime libraries at the exact versions the four
  environments passed with (FastAPI 0.165.2, Starlette 1.10.0, anthropic 2.17.0, cryptography 51.0.1, pydantic
  2.14.4), and requirements-dev.txt pins pytest, httpx and cfn-lint. Move a version only on purpose: the new version in
  requirements.txt on a branch, a fresh virtual environment, the four environments, then main (CLAUDE.md, "Tests").
  The commit that pinned them made the server rebuild its image once.
- "Finish ASAP. You're burning too much usage." The owner stopped this session's agents to save usage. Use as few
  agents as the work allows, and say what a large run will cost before starting it.

**1. Next to build: the service split (task 718), so that the dashboard answers that question itself.** The spec:
- remitwatch/codes.py: `is_radiation_code(code)`: the code's base (read the way `_SKIN_CODE` reads one, an `HC:` prefix
  and modifiers dropped) is in `RADIATION_CODES` or starts with 77, today's `code_category(...) == "radiation"` rule in
  one place. `service_family_of_code(code)`: "skin_substitute" when `skin_substitute_kind` names it, else "radiation",
  else "other"; None for no code. `SERVICE_FAMILIES`. `code_category`, activity.py and story.py use it; story.py's own
  shorter radiation list goes, so its bundled-radiation appeal wording covers every radiation code.
- remitwatch/states.py: `service_family(item)`: "skin_substitute" when `skin_kind(item)` is set (so the two labels never
  disagree), else "radiation" when any code `_skin_label_codes(item)` returns is radiation, else "other".
- remitwatch/detect.py: a findings column `service_family`, set wherever skin_kind is set, on every save path on both
  hosts (with no EMA reports too). A label only: no state, outcome, closure, ranking or decision reads it, and the
  decision log does not track it. NULL means "not labeled yet": a part of its own until the next analysis, never
  guessed or dropped. cloud.SERVING_BUILD becomes "18". The rules version changes, so the server analyses again once at
  its next cycle, and Vercel at the next "Run the analysis now" press.
- The API: `family` (a comma list of skin_substitute, radiation, other, unlabeled; an unknown name is a 400) on every
  Worklist endpoint and on api_ema._where, so a count, its list, its CSV and any bulk action are the same items;
  "Appeal everything appealable" takes the filter or is not offered under it. A split helper gives a figure's parts by
  COALESCE(service_family, 'unlabeled'), each with its pattern delta and its own filter, and the parts add up exactly.
  /api/ema/today's Work now and the owner's line carry their parts. The CSV gets a Service column.
- The pages: under Work now on Today, one line such as "Without skin substitutes and radiation $182,201 (1,875) ·
  Radiation $33,843 (330) · Skin substitutes $13,998 (3)", each part a link to its list, whole dollars rounded so the
  parts add up to the whole shown, exact cents on hover, and a "Not labeled yet" part when there is one. The owner's
  line shows its parts that are not zero. The Worklist gets a Service select.
- Tests (invented data, both store kinds): edge codes ('77401 GC', 'HC:77401:GC', 'g6001', '0394T', '77336', 'Q4101',
  'a2005', '15271', 'C5271', 'C9363' which is not a skin substitute, '99213', empty, None, junk), item shapes and the
  invariant with skin_kind, every finding labeled after detection, the parts add up and a count equals its list on
  both hosts, the 400, a store without the column, story's radiation wording for 77336.
- State at this block's commit: not built. A build started in this session was stopped on the owner's word (to save
  usage) before it wrote any code. Build it from this spec.
- Before it ships: the new code's run on a private copy (plans/tools/world/cycle_run.py, TODAY 2026-11-24) changes
  nothing but the label (no item's state, amounts, id or Work now place moves, and every finding is labeled), and the
  dashboard's own parts as of 5 Dec (plans/tools/dashboard/figures.py) equal the figures above to the cent. Then the
  four environments, the node checks, the private-words docs check, push to main, /api/health on both sites. Tell the
  owner the server shows the split after its next cycle and Vercel after the next press, which a person makes.

**2. The plan, in order.** The owner set the order of the first three on 4 Dec: what Work now lists is right and no
money is left behind; then the insurer map; then the scoreboard. The 5 Dec goals add the rest; where they sit is
Claude's proposal, not the owner's decision. Every step ships on its own the usual way: a failing test first with
invented data on both store kinds, a before-and-after run on a private copy, the four environments, a release, both
sites' health. Nothing waits for a big release.

1. **Ship the service split** (1 above). Done when both sites run it and figures.py's parts equal the dashboard's.
2. **What Work now lists is right (the first 95).** In this order:
   a. People clear the 109 in the app (the fifth release block below says how; about an hour of a person's time). Ask
      the owner who does it.
   b. The two causes that repeat, as rules (#706; the fifth release block's step 2), each test first with a control.
   c. Build 1 against rt_chk703 (seven high and six medium problems), then switch it on, measure on a private copy,
      and have its items read again (a small read, but a read: the owner's yes first).
   d. C-1 and C-2 (#702), tests already written (plans/review_tests/frchk_2026-12-04/).
   e. **The list's own figure, by category, in the product** (CLAUDE.md, "How the goals are held"). Today Results has
      five random spot checks a day (results.py:165-172 and 4553-4832, api_results.py:316-378, results.js:443-470),
      drawn by state, not category, and only from RETURN_CATEGORIES (results.py:105): credits, takebacks, fees and the
      owner's line are never checked. Agreement by signal is worked out (results.py:4816-4832) but never drawn, and a
      wrong amount or deadline counts the same as already worked. The self-audit's looks-settled share
      (selfcheck.py:5260-5306) is a rules cross-check, never the figure, and its denominator counts Started and Sent
      items its numerator never checks (selfcheck.py:4754-4755 against 1366). Build:
      - One category table both 95s share, beside selfcheck.CATEGORY_ORDER (selfcheck.py:4812): denials
        (denial_in_window, auto_written_off_appealable; denial and bundling items), short payments
        (short_vs_payer_rate; underpayment, downcoding, contract), never answered (unanswered_in_filing_limit;
        NO_ANSWER, REJECTED_PRE_PAYER), second payer, payment not posted, open balance in EMA, credits, takebacks and
        fees (the list figure only, until 3c gives them a money rule), the owner's line (OWNER_WORK_SIGNALS,
        detect.py:1058, split by service family), and Other, shown and never dropped (a test fails when a signal has
        no row).
      - Each spot pick keeps its row (a column in spot_checks, results.py:250-252, and the same field in Vercel's
        state-file picks, results.py:4748-4791). The same five a day, re-split: three listed picks rotating by row, one
        closure pick, one gap pick (3b). Fixed meanings: not real work (already worked, already paid, paid right, the
        patient's to pay, not owed: mistakes.REASONS, mistakes.py:64-72); needs work but the amount or step is wrong
        (counted apart); a closure pick's answer counts against closures, not the list. Unanswered picks are shown,
        never dropped (results.py:4818). A repeat pick is stopped by the item's heir chain, not its id (results.py:168).
      - Per row, over 13 rolling weeks: checked, wrong, the share and the exact one-sided 95% lower bound (a binomial
        sum in plain Python). "95% shown" only when the bound reaches it: 59 checks with none wrong, 93 with one, 124
        with two, 153 with three. Otherwise the page says how many more checks would show it.
      - Judge reads in development go into the same table, marked as judge reads, and only measure. Today a "disagree:
        already worked or paid" takes the item off the lists (api_results.py:359-369); that must not run for them, and
        no deployed figure rests on them.
      - Tell the owner what it costs before building it. Five picks a day is about two checks per row a week: enough
        to find a row near 80% within a quarter, never to show 95%. Showing 95% for about eight rows each quarter takes
        9 to 14 picks a working day (45 to 135 minutes a week). Weight the picks toward the rows with the most money and
        the rows headed for work all, and pool the small rows. At the 95.6% the judges measured, no practical sample
        shows 95%: the page will show the range and "not shown yet" for months. Rules that raise the rate (a to d) fix
        that; more checks do not.
3. **No money left on the table (the second 95).** Today the weekly self-audit walks every 2025+ line its own rules
   call recoverable, in seven categories (selfcheck.py:4699-4809, 4812-4813), and counts each as listed, held by a
   person's decision, or a gap. The gaps open on the Data tab (static/ops.js:89-92, api_ops.py:201-205) and a new gap
   raises an alert. The share is by count, with no dollars per category. It has no rule for credits, takebacks or fees;
   with no usual payment it guesses 40% of the charge (selfcheck.py:5013); it misses partial postings (around 5100);
   it leaves out four denial codes (EXCLUDED_DENIAL_CARCS, 4851); and it shares codes.py's windows with detection. So
   money both miss is invisible, and a zero gap proves nothing. The claim auditor (plans/tools/claim_audit_a17.py) is
   the independent pass, and it stays a development tool: it needs the Production ledger, which Vercel does not read;
   it covers 2026+ services only; its outputs hold patient data; and its own error is large (#690: most of its $71,349
   with no item was its own mistake). Build, in order:
   a. Dollars by category from the rows self_audit already builds: listed, held and gap dollars per row of the table in
      2e; the share is listed over listed plus gap, in dollars, with the count share beside it. One entry per ISO week
      (a by-hand audit replaces the week's entry instead of adding one, 4741), 26 weeks in meta selfcheck:audit. The
      matrix's listed cents become line cents only (4761). Each row shows its blind dollars (selfcheck.blindness, 3803)
      and whether safe mode was on, and a week with no audit says "not measured this week". The server runs the audit
      weekly (pipeline.py:933); on Vercel it runs in the tidy run after a press (cloud.py:2727), so someone presses at
      least once a week. No new pass over the store and no ledger: Vercel's analysis already peaks at 1,933 MB and its
      tidy run at 1,757 MB of the 2 GB function (plans/progress/hook.md:107-112).
   b. Gap picks: one a day from the latest audit's gap rows (kept for three audits, 4799), chance in proportion to
      dollars, answered "owed, and no item works it", "not owed", "already settled" or "other". Each needs a claim link
      a person can open from the gap's key (gap rows carry no finding id, 5399-5409). The confirmed share corrects the
      figure, and each "owed" is a rule to write. 59 picks with none owed shows that under 5% of the gap dollars are
      real.
   c. Money rules for credits, takebacks and fees in the self-audit, and the four holes above, each test first.
   d. The auditor teaches. Run it on a private copy at each release; where its no-item money and the self-audit's gaps
      disagree, a judge reads a sample (the owner's yes first); each pass it proves becomes a `_cov_*` rule with a test
      first, as tests/test_left_on_table.py did for groups D1, D2, E1, E2 and N1. #690 and #711 (the closed money the
      rules missed) belong here. The scopes differ (the self-audit 2025+, the auditor 2026+, the judges one day's list):
      never read them as one figure.
   e. One Results panel, "Is the list right?": a row per category with listed now (count, dollars), the list figure
      (checked, wrong, range, bound), the rules' looks-settled share, the money figure (dollars, count, gap dollars),
      gap checks and blind dollars, a 13-week strip, and each number opening its list and CSV (results.list_entries
      4115, list_rows 4174, list_csv 4244). The rules' figures are worked out in the run and kept in meta, which the
      dashboard's copy carries to Vercel; the people's part is worked out at page time from the spot rows
      (api_results.py:174). The panel is not leave to send in batches (7).
4. **The insurer map** (#683, #688, #694; the owner's second). wip/imap-integ (43dea2f) exists only in the bundle the
   owner holds (Start here, 2): its fix round needs its own independent check, then the merge of every release since,
   then units 6 to 9, which wait for the owner. Fold in #694. plans/progress/insurer-map.md on that branch has the
   state; windows and routes stay on the payer group until the owner answers the map's open question 5 (settled since rules 2.29:
   `codes.payer_group_kind` reads the plan type from the remittance's filing indicator).
5. **The scoreboard** (the owner's third). Rule fixes 1, 7 and 8 first (the earlier 5 Dec block's list; they move the
   lost count most), then 2 to 6, then the figures in 3 below in the order given there.
6. **Pattern alerts.** POLICY_STALE first (the one gap that loses money with nobody seeing it), then COVERAGE_OPENED and
   RATE_RISE (designs in the earlier 5 Dec block). Each a rule in alerts.py that saves alerts rows, so both hosts show
   it.
7. **Work all, one category at a time.** What exists: bulk appeal on the Worklist ("Appeal everything appealable",
   desk.js appealEverything, behind REMITWATCH_BULK_APPEAL; the signals never sent in bulk are api.BULK_EXCLUDED_SIGNALS),
   the fax line (fax.py), payer routes by payer and request type (#563) and appeal packets (appeals.py). Not mapped in
   detail (the reader was stopped). The bar (CLAUDE.md): a category is switched on only once it measures 98 to 99% on the
   panel in 3e and its packet has been checked, and a person still presses the button. Calls, portals that need a login
   and payers that want their own form for each claim stay one by one, ranked by money.
8. **The provider dashboard.** What exists: the provider tables (activity.py), the owner-only Providers tab, the
   practice calculator (calculator.py) and the strategy lab. Not mapped against the owner's 5 Dec ask (the reader was
   stopped). Next: list what each provider's page lacks against "insanely detailed data on the production and details of
   every single provider, so we know their opportunities for growth" (the owner), each as a hardcoded figure from the
   835s and EMA's Production report that updates every cycle, then build in that order. Only the server reads Production
   today.
9. **The rest.** The charge record (#680); the pricing basis (#712), with Work now's expected money back worked out
   again on Work now's own items; the ModMed sandbox test of visit notes (#621).

Parked until the owner says yes: the judge read of the owner's line (534 items) and of the rest of the closed money.

**3. Money figures Claude gave the owner that the dashboard cannot show yet.** Each one is a gap to build (rules, tests,
both hosts), in the plan where it fits. Until it is built, give the owner the figure and say plainly that the dashboard
cannot show it yet. Read on 5 Dec against a5dfd99 (file:line as of that commit).
- How a figure reaches both hosts: work it out in results.refresh (results.py:3879, which every cycle runs on both hosts)
  and save it in meta `results:dashboard` or `results:lists` (results.py:94-96), or count it live from findings. A new
  findings column goes in detect.EXTRA_FINDING_COLS (detect.py:281) and reaches Vercel's copy through
  detect.ensure_schema (cloud.py:1668). results_items and results_snapshots are not in Vercel's copy.
- Work now and the owner's line, split into skin substitutes, radiation and the rest. Not shown. The service split (1).
- Work now's expected money back (the earlier 5 Dec block: about $50,900 at the app's rates, about $126,900 if every
  item is chased). Partly: each item has expected_value_cents and Work shows "Worth about $X"; the only total is the
  at-risk one (results.py:3002-3010). Build: that sum for Work now (billers' items) in results.live_figures, with how
  much of it rests on a pattern rate (items with no history keep their full dollars), and Work now's dollars times the
  chased rate (next).
- The recovery rate when a person chases (62.9% of dollars). Partly: results.lift (results.py:2188) is a share of items
  and counts only work done in RemitWatch; selfcheck.recovery_rates (selfcheck.py:4159) mixes worked and unworked items.
  Build: a chased table in results.compute: items with work days between the payer's answer and the last day
  (plans/tools/year_loss/rr.py:30-35), dollars back over dollars at stake, by payer group, code and reason, falling back
  to group and reason below RATE_MIN_CASES, mature items only (RATE_MATURE_DAYS).
- Lost this year by kind, by service year, worked or not. Partly: lost by the week it was lost (results.year_figures,
  results.py:3438; Results' Week by week), with no kind, year or worked mark. Build: tag each lost row with its service
  family, service year and worked-in-window, a lost_by table in meta, drawn under Week by week; after rule fixes 1, 7, 8.
- Given up this year and what would have come back. Partly: by write-off week from 2026 (results.year_figures) and by
  service from 2025 by payer, reason and month (selfcheck.given_up, selfcheck.py:3685): two definitions on two pages.
  Build, after rule fix 8: the sum of the items' expected_value_cents and their dollars times the chased rate; name
  both definitions on the page or pick one.
- Never answered by payer group, and whether EMA still shows a balance. Partly: each item carries ema_balance_cents;
  nothing sums it. Build: rule fix 7, then a never_answered table by payer group (open and lost, on EMA's A/R, EMA's
  balance), on Results and the never-answered page.
- The size bands (items, share worked, back when worked, back with no work) and closed unworked under $150, $200, $300
  and $400. Not shown. Build: a size_bands table in results.compute with the bands of plans/tools/year_loss/bands.py,
  billers' items by family, services from 2025, with running totals at the four cutoffs and the still-open count.
- The monthly leak (lost unworked by month). Partly: lost by week, 2026 only. Build: a monthly total for services from
  2025, by the month lost and by the month of the payer's answer, with the part under $150.
- Patterns that never pay (prevention, such as no-authorization denials of one code). Partly: "Stop the leaks" by
  signal (insights.denial_causes), the policy page for EMA write-offs and codes a payer rarely pays. Build: a never_pays
  table from recovery_rates' payer group, code and reason levels (at least RATE_MIN_CASES cases, 5% or less paid), each
  with dollars a month, months seen and a fixed prevention step per reason family (authorization, eligibility, coding).
- The owner's line by kind (contract gaps, Medicare Advantage below Medicare). Partly: the Overview's Signals table
  counts status open and mixes in the billers' signals. Build: by_signal from results.owner_work_figure and
  api._owner_work_figure with the owner's own live filter, opened from the owner's line.
- 95 and 95 by category. Not built: plan steps 2 and 3.
- Payments the payer made that EMA never posted (C4, REMIT_NOT_POSTED, ema_checks.unposted_remits): caught for payments
  of the last 365 days once EMA's Production report covers 21 days after the payment (UNPOSTED_SERVICE_LAG,
  UNPOSTED_POSTED), when over $1 is missing or $25 or more was posted short. They are on the Fees page, not in Work
  now's dollars (39 items, $18,331.56 on the 24 Nov copy), and only the server reads Production, so the Vercel site
  cannot run the check. Build: show them beside Work now on Today, as credits to refund are, so a money answer that
  counts them reads them off the dashboard.
- Shown and right, the controls: the scoreboard (Results' Week by week, Today's strip; lost and given up run high until
  rule fixes 1, 7 and 8) and rate cuts and rising denials (alerts.py).
- Worked out but never drawn: results._denials by family (results.py:2802), win_by_pattern (results.py:2579), the
  self-check's rates (meta selfcheck:rates). Results' lists show no EMA balance, family or worked mark.
- Order inside this list: the service family first (the split, lost by kind and the size bands use it); the chased rate
  next (expected back and given up use it); rule fixes 1, 7 and 8 before anyone trusts lost, given up, the leak or the
  scoreboard.

**4. How to answer a money question (the owner's rule of 5 Dec).**
1. Read the figure with the dashboard's own code on a private copy (plans/tools/dashboard/figures.py, or the API call
   the page makes, read-only: `api._ARCHIVED_DB.set("file:<store>?mode=ro")`, `runtime.practice_today` pinned with
   `lambda offset=0: ...`, never the app's lifespan or scheduler).
2. Count it a second way from the raw rows, without the app's code.
3. The two agree to the cent, or one of them is wrong: find which, and fix it with a test.
4. Say which copy and which day the figure is from: the live site has newer data.

### Earlier on 5 Dec (06:50 UTC, session on `claude/ecstatic-fermi-orfcgo`): the owner's AI-light rule; the money that closed unworked, read in part; what to build next

No code changed after the fifth release (157b551, live on both sites). This block adds the owner's rule of 5 Dec, the
analysis of the money that closed this year without being worked, what reading that money found wrong in the rules, the
pattern flags the owner asked about, and the order of work. The analysis ran in the session's scratchpad, which does not
survive the container: every figure is copied here, and its scripts are in plans/tools/year_loss/ (README there). The
private packs and verdicts were not kept.

**The owner's rule (5 Dec): RemitWatch is AI-light.** It will be deployed to independent practices, so it has to run
cheaply and quickly without a large model. In the owner's words, analysis like this "will have to be hardcoded and run
locally without heavy AI. Haiku to read notes or something sure". Nobody can spend 10 million tokens on a practice. For
the code this means:
1. Every number a practice sees (Work now, the scoreboard, Results, the weekly email, pattern alerts) comes from rules
   inside the cycle, on its host, from the store. No figure depends on a model reading items.
2. A model is called only where CLAUDE.md already allows it: Haiku reads each A/R note once into fixed facts; a visit
   note is reviewed for an appeal, an incoming fax is read and a template is drafted, each on a person's request.
3. Judge reads (the billers' list, the closed money below) are a development tool. Each thing a read finds becomes a
   rule with a test, so the next practice gets it without a read. For scale: the pilot of the closed-money read took
   about 1.8 million tokens for 32 items in 47 minutes; all 547 items would have taken about 30 million.
4. Quality at a new practice comes from people and rules: people's marks in the app, the weekly self-audit and the track
   record (selfcheck), and a one-time sample a person checks in the app (under two minutes an item).

**What closed unworked this year** (private copy of the 24 Nov data). "Closed" means past its last day: it can no longer
be worked. For this analysis only, the owner treats skin substitutes and radiation as unrecoverable; the app keeps
listing them. EMA's postings and notes start with services of January 2025, so for older services "worked" is
undercounted.
- The rules' lost list for the year: 1,179 items, $353,914. Skin substitutes 25 items $187,842; radiation 324 items
  $46,200; the rest 830 items $119,872 (services from 2025: 175 items $18,560; older services: 655 items $101,312, of
  which 213 items $39,703 were never answered).
- Never answered, all kinds: 247 items, $45,345, and one Medicare Advantage payer group holds 188 of them ($38,283). EMA
  shows an open balance on none of the 247, so most were probably settled outside the 835s and should not count as lost
  (rule fix 7).
- Given up this year (written off with no person's decision): $73,455. At the app's recovery rates about $13,400 of it
  would have come back; at the rate when a person chases, about $53,600.
- When a person chased an item, 62.9% of its dollars came back (all done items).
- The billers' Work now (2,498 items, $278,313): about $50,900 back at the app's rates, about $126,900 if every item is
  chased. This is a one-time backlog, not a monthly figure. (Corrected in the afternoon block: the 2,498 is the work-now
  state outside the owner's line, credits, unposted payments and takebacks included; Today's Work now tile held 2,164 of
  them.)

**The owner's hunch about small claims: half right.** Services from 2025, all kinds but skin substitutes and radiation,
billers' items, by the item's dollars:

| | $0-25 | $25-50 | $50-100 | $100-150 | $150-200 | $200-300 | $300-400 | $400+ |
|---|---|---|---|---|---|---|---|---|
| Items | 766 | 812 | 2,898 | 857 | 203 | 211 | 229 | 281 |
| Worked | 35% | 37% | 47% | 42% | 56% | 57% | 71% | 63% |
| Back when worked | 69% | 67% | 69% | 76% | 68% | 78% | 79% | 60% |
| Back with no work | 14% | 31% | 27% | 31% | 22% | 46% | 56% | 58% |

- Small items are worked less. When worked they come back as often as big ones (people may pick the easy ones, so read
  this as an upper bound). On their own they rarely come back. That is why they die: of what closed unworked, 87% of the
  items and 54% of the dollars were under $150.
- Closed unworked, 2025 services (386 items, $34,458): under $150, 334 items $18,535 (54%); under $200, 361 items
  $23,234 (67%); under $300, 369 items $25,336 (74%); under $400, 376 items $27,709 (80%). 1,986 items of the same
  period are still open.
- No cutoff above about $25 is worth setting. A $50 item at 68% is worth about $34, about $135 for an hour of a biller's
  time at 15 minutes an item.
- Answers from February to September 2025: $13,719 lost unworked (153 items), about $1,700 a month by the rules; $6,930
  of it (130 items) under $150. Older services: $281,769 (1,684 items) by the rules, not checked.

**The read of the closed money (stopped at the owner's word, 5 Dec).** Judges read each item's raw rows (packs from
plans/tools/world3/packs.py). The read set was 547 items, $78,244: the 2025 year list (175), the 2025 items given up and
closed (71), the 2025 items closed earlier or written off (160), older items of $500 or more (41), and a random 100 of
the other 614 older items. When it stopped, 184 had verdicts; 16 were checked by a second judge and none was overturned.
- The 2025 year list: 158 of 175 read ($18,052 of $18,560). 40% of the decided dollars are really lost; $2,681 could not
  be decided. Applied to all 175, about $7,400 of the $18,560 is lost. The year list overcounts lost about 2.5 times.
- The 2025 items given up and closed: 15 of 71 read ($579), 99% lost. The given-up count looks right.
- The 2025 items closed earlier or written off: none read.
- Older items of $500 or more: 11 of 41 read, 34% lost. The random older sample: 6 read, too few to use.
- Confirmed lost by size, 2025 services (157 decided items, $15,950 counted): under $150, 65 items $4,111; under $200,
  70 items $4,932; under $300, 73 items $5,777; under $400, 75 items $6,497; all, 76 items $6,686.
- So the leak of about $1,700 a month is about $700 a month once the year list's 40% is applied, before the rule fixes
  below. Treat both as rough.

**What the read found wrong in the rules** (none built; each needs a failing test first, on both store kinds, and a
measure on a private copy).
1. B13 restatement (#713): a reprocessed line where B13 plus CO-253 (2%) plus the patient's share equals the allowed
   amount was paid, not lost. Older services: 42 lines, $18,030 read as paid before; $2,485 read as paid by another
   payer. The scoreboard must not count as lost an item the rules themselves read as likely paid.
2. A crossover (claim status 19, 20 or 21, or MA18 or N89) means the second payer was billed. Its window runs from that
   answer.
3. An 837 sent to the secondary or supplement inside the window is that item's work.
4. CO-109 with N105: the work is a new claim to the right payer inside that payer's own filing limit.
5. An A/R note's facts carry no date of their own: the note existed by its A/R row's as-of date.
6. When another open item holds the same dollars, count them once.
7. A never-answered item with no balance in EMA is not lost.
8. Given up should leave out write-offs on items another payer paid later (about $4,500; about $6,300 among done items).

The read also confirmed real losses the rules count right: G6001-59 denied CO-197 (no authorization; none of 314 such
lines was ever paid, so the value is in getting the authorization first), E/M with modifier 25 denied CO-97 M144, CO-29
timely filing, and CO-97 N525 after two corrected claims.

**Patterns (the owner asked, 5 Dec, whether the app will flag opportunities and risks over time).** Already flagged by
rules: ramps in downcoding, code changes, bundling, denials and underpayments, rising denials, one clinician targeted,
swings, new reason codes, deadlines and stale feeds (alerts.py); rate cuts (rate_cut_rule: payer group, code, tier and
place, 60 days against 180); denial patterns (selfcheck.pattern_watch, 30 days against 90), a batch the payer
reprocessed (BATCH_REPROCESSED), clinicians below their group, credentialing, given up rising, wasted work, the track
record and recovery rates by pattern (selfcheck). Missing (designs only, not built):
- POLICY_STALE (build first): check each accepted write-off policy and each "rarely paid" code against what the payer
  pays now. It is the cheapest, and it is the one gap that loses money with nobody seeing it.
- COVERAGE_OPENED: a payer and code mostly denied in the base window and mostly paid now. Bill it again, reopen denials
  still inside their window, and flag any policy that writes it off.
- RATE_RISE: the mirror of rate_cut_rule. Shows which contracts got better.
- Detail: detect where there is volume (payer group and code), then break the finding down by plan, network, clinician
  and office once the insurer map gives those labels. Plan-level detail across practices needs de-identified pooling,
  which client contracts have to allow.

**Reports to hardcode** (not built; rules in the cycle, shown on Results): closed unworked by size band; lost unworked
by month; recovery when worked by pattern (selfcheck already computes rates by pattern, at least 10 cases); patterns
that never pay (repeat denials never paid later, such as the no-authorization ones), shown as prevention.

**Pricing (#712, not done).** Inputs so far: the leak (about $1,700 a month by the rules, about $700 after the read);
the one-time backlog ($50,900 to $126,900); prevention (the no-authorization pattern); the owner's line (534 items,
$949,622.68: contract gaps 57 items $679,283.08, Medicare Advantage below Medicare 134 items $247,723.64), which is
mostly contract terms to negotiate, not claims to work; biller hours saved. Price from the app's own scoreboard once
rule fixes 1, 7 and 8 are in.

Next, in this order (the owner's priorities of 4 Dec: what Work now lists is right and no money is left behind; then
the insurer map; then the scoreboard):
1. Work now: people clear the 109 in the app; the #706 rules; build 1 against rt_chk703; C-1 and C-2 (#702). Do not
   start another judge read (the owner's 534 or the rest of the closed money) without the owner's yes: each costs tens
   of millions of tokens.
2. The insurer map (#683, #688, #694): `wip/imap-integ` (local) and plans/progress/insurer-map.md on it.
3. The scoreboard: rule fixes 1, 7 and 8 first (they move the lost count most), then 2 to 6; then the hardcoded
   reports.
4. POLICY_STALE, then COVERAGE_OPENED and RATE_RISE.
5. Pin the libraries; the charge record (#680); the pricing basis (#712).

### Earlier on 5 Dec (05:30 UTC, session on `claude/ecstatic-fermi-orfcgo`): the fifth release is live; what stands between the owner's question and a yes

The owner asked (5 Dec): has every item listed to be worked been traced, does each one need work, and is no money left
on the table. On the private copy of the 24 Nov data the answer at this release is: traced, yes, for the billers' list;
needs work, yes for all but 109 items that people now have to clear; money on the table, not proven zero. The figures:

- Released (d2fb618 and this block's commit on top of it; `wip/acc10` local): the older C-3 and P1 findings [4] to [7] (`wip/acc7`; the block below
  says how each works), the owner's build 2 (the E/M-25 owner item takes every E/M code the payer halves with modifier
  25, priced at the clinician tier's rate) and build 1, held (below). Against the fourth release on the private copy, Work
  now is identical: 3,032 items, $1,227,936.15. Five items gain or lose one Worked day and two items' state basis reads
  differently (C-3 [4]). Build 2 moves nothing on the 24 Nov data: the E/M-25 item that existed keeps its amount, and the
  wider coverage pays off on future visits.
- Build 1 (the owner's rule of 5 Dec: a line allowed below the payer's own rate, with all of it on the patient's
  deductible, coinsurance or copay, is listed at the gap) is built and held: `detect.ON_PATIENT_RATE = False`. The judges
  read the 55 items it added on the copy: 47 were the patient's own plan's amount, not short. The plan rule now in the code
  (`detect._plan_amount_repeats`, tests/test_rate_to_patient_plan.py) removes those 47 and keeps 6 of the 8 confirmed,
  about $259. The independent check then found 7 high and 6 medium problems with the rule on
  (plans/review_tests/chk703_2026-12-05/README.md; rt_chk703.py holds the tests). Turn it on only when all of them pass,
  then measure on a private copy and have the items read again.
- C-3's known limits: plans/review_tests/c3chk_2026-12-05/README.md, last paragraph (three shapes the fix leaves; a
  candidate fix moved no Work now item on the copy and was not shipped).
- The billers' list (Work now less the owner's line, `OWNER_WORK_SIGNALS`): 2,498 items, $278,313.47. Every item was read
  by the judges against its raw rows. 2,389 items ($265,324.25) need the work shown. 32 ($4,130.76) need work at another
  amount. 20 ($4,156.98) could not be settled from the data. 57
  ($4,701.48) show the wrong thing: by cause, already worked or waiting on the payer (19, $1,428.33), paid later or
  elsewhere (8, $876.73), the patient paid (5, $732.33), past the payer's last day (8, $595.84), nothing owed (8,
  $569.76), duplicates (3, $118.54), written off on purpose (2, $56.40), other (4, $323.55). An earlier count split the
  57 into 32 that should leave the list and 25 that need work but show the wrong step.
- The 109 (57 + 32 + 20) are in a private review list in the session's scratchpad (finding ids, signal, payer group,
  amount, what the judges found, what to do, the judges' note; no names or claim ids; never in git). A person opens each
  with `#item=<finding id>` in the app and marks it. The file does not survive the container: rebuild it from
  verdicts_all.json and the copy's findings (score57.py's join) if it is gone.
- The owner's line (534 items, $949,622.68: contract rate gaps 57 items $679,283.08, Medicare Advantage below Medicare
  134 items $247,723.64, fees taken out of payments 217 items $14,201.44, enrollment denials, second rates and the
  rest) was not read item by item. Most of its dollars are contract terms to negotiate, not claims to work.
- Money on the table is not proven zero: build 1's $259 is held, and the sample of services the auditor found with no
  item (#690) put about $1,000 more within reach on the 24 Nov data.
- The libraries: this release's newest-libraries run used a fresh install of that hour's releases (FastAPI 0.165.1,
  anthropic 2.17.0, cryptography 51.0.1, reportlab 5.1.3). They are still not pinned.

Next, in this order (the shortest way to a yes):
1. People clear the 109 in the app (about an hour). Then every billers' item on the copy needs the work it shows.
2. Two causes repeat and get rules, each test first with a control (#706): a denial for the wrong payer (CO-109) or for
   coordination of benefits answered by a new claim id to the right primary, which EMA's A/R shows as Payment Pending,
   counts as that denial's work (about 4 items, $426.10); an A/R note of a call to the payer after a takeback counts as
   the takeback's work (2 items, $42.88). The rest are one-offs.
3. Read the owner's 534 items as the billers' were read (packs from the release code on the private copy, judges that
   only read, two runs).
4. Pin the libraries (the next block down says why).
5. Build 1 against rt_chk703; then C-1 and C-2, the insurer map (#683, #688, #694), the charge record (#680), the
   scoreboard.

### Earlier on 5 Dec (02:50 UTC, session on `claude/ecstatic-fermi-orfcgo`): the day's fourth release is live; next the older C-3 and P1 findings (fixed, in their check), the already-worked rule, the owner's two money questions, C-1 and C-2, then the insurer map

The owner's order (4 Dec): first, accuracy of everything Work now lists and no money left on the table ("as close to 100%
as possible with the data you have up to Nov 24"); then the insurer map (units 2 to 9, the partner's ask); then the
scoreboard. The fourth release of 4 Dec (the block below) is on main. After the third release's deploy (21:15 UTC) Vercel
answered HTTP 500 on every page until the next commit's deploy: a library's new release broke FastAPI, not our code (the
third release's block says what happened; docs/TROUBLESHOOTING.md says how to spot and fix it).
- Before the next push to main: pin the libraries (the fourth release did not; a fresh install of the newest libraries
  was started and its health check passed before the push). requirements.txt names only the lowest versions, so each Vercel build
  installs whatever was published that hour, while the server's image keeps what it installed when requirements.txt last
  changed: the two hosts can run versions different from each other and from the test runs, and a broken release
  reaches Vercel with no change of ours. Recommended: one file of exact versions, the set a full four-environment run
  passed, installed by both hosts, and each upgrade made on purpose with its own full run.
- Next, in this order:
  1. The older C-3 and P1 findings of the second check (plans/review_tests/c3chk_2026-12-05/: README.md says what each
     is; rt_c3chk_older.py holds their tests, 8 cases that fail on the release). [4] and [7] can keep a denial nobody
     worked out of Work now: [4] a later bill of the claim id to the patient's other plan reads as a resend to the payer
     that denied, because `answered` takes the payer id of every send of the claim id up to the payment date (in
     _resends_837 and in P1's correction_lost); [7] two answers of one claim id on one day, where the replacement the
     second answered still reads as the resend. [5] (P1 misses a corrected claim's answer received the day before its
     837 date) and [6] (an older unanswered send of the claim id to the same payer blocks the day-after reading) are the
     same lag on other paths. Measure each on the private copy first (items moved, counts and dollars, a hand trace of
     each), then fix with its own before-and-after run.
     In progress: all four are fixed on `wip/acc7` (local: eae2beb, then baf0baf and 5d3ec9f, on top of 873d311) with
     tests/test_837_sends_older.py (54 cases on both store kinds; the target cases fail on 873d311, each clause was
     broken on purpose and seen to fail). [6]'s bound comes from the private copy: 95% of answered claims are received
     within a week of the latest file on or before the receipt, so a day-after file reads as the claim received when no
     fitting send is on file on or before the receipt, or when the latest one is more than a week older than the
     receipt and the payer never answered the day-after file on its own (RECEIPT_LAG_DAYS = 7 in states.py). Measured on
     the private copy against 873d311: [5], [6] and [7] move nothing. eae2beb's [4] (leave out a send whose payer name
     the rules place at another company) moved 5 items, all wrongly, because some of a Medicaid plan's claims go out
     under the state program's name; baf0baf redoes [4] from the payer's received date (states._known_ids; the review
     tests' README says how). With baf0baf no item changes state and Work now stays 3,032 items, $1,227,936.15. One bill
     changes, each item traced by hand: 2 items' wording (its later bills went to Medicare, as Medicare's 835s prove) and
     one day of Worked on 5 items (a bill to Medicare dated the denial's own day, which the release reads as a resend).
     The release runs first and every run keeps the work days found before (detect.merge_work_days), so that day stays
     on the server: one week's Worked holds up to 5 items of one bill that baf0baf alone would leave out. Still to do
     before its release: the independent check (running on baf0baf), the four environments.
  2. Already-worked items still in Work now (the fourth release block's list: 11 items, $795.58, none of them C-3). The
     one group worth a rule: a denial for the wrong payer (CO-109) or for coordination of benefits that the practice
     answered by sending a new claim id to the right primary, which EMA's A/R shows as Payment Pending, counts as that
     denial's work (4 items, $426.10). Write the test first, with a control where the new claim went to the same payer.
  3. The owner's two money questions below (deductible or copay below the payer's rate; modifier 25 denials at codes
     the rule leaves out). Build only what the owner says yes to.
  4. C-1 and C-2, tests written (plans/review_tests/frchk_2026-12-04/; the check's fix for each is in that folder's
     README; C-3 shipped in the fourth release). C-1 (older, high): a whole claim's denial waits under the patient's
     credit when the credit holds only part of its money, so another line's CO-16 is on no list (once.listed_once's F
     pass; none on the private copy today, but it holds with every switch as shipped). C-2 (rated low): a payer that
     answers the day a bill is sent reads two months of answer time when a few claim ids had an earlier send that
     nothing answered, so a resend to it comes due a month late (detect._answer_days_837; no Work now item moved on the
     private copy). Each gets its own before-and-after run on the private copy before it is merged.
  5. The insurer map, `wip/imap-integ` at 43dea2f (local, not pushed: the owner's rule is to push only this session's
     branch and main). Its second independent check (on 7f80409) found three highs, none live (the map is unreleased): a
     plan's routine-rate review changed its id when the map read its lines by type or by an 837 group number (two ways),
     and a product's claims with no 837 fell to the network's rate. 43dea2f is the fix round for all three; it needs its
     own check, then the merge of this release, then units 6 to 9 (they wait for the owner). Fold in #694: a denial only
     EMA shows is priced at the physician's office rate even for an NP or PA line or another setting (on the private
     copy, 5 NP/PA items, $444.41, and 3 facility items, $212.20, in Work now; 47 Work-now EMA_DENIED items have no 837),
     and the VA payer group is read from EMA's posting name instead of the 837's VACCN id. plans/progress/insurer-map.md on
     that branch has the state. Windows and routes stay on the payer group until the owner answers the map's open
     question 5.
  6. The hand-check of the money the auditor finds with no item ($71,349 over 1,292 services; #690). Batches 1 to 4 are
     read; most of that money is the auditor's own error (no unit reference: 145 rows, $29,265.20; the owner's hide rules
     it cannot see: 28 rows, $13,197.52; a VA CO-29 filed late). RemitWatch's gaps found: G2211 (fixed in this release),
     #694 (above), the code-change item's "later remittance" words on a -59 twin, the waiting list (one payer group's
     70-day wait on 4 claims, $528.71; 1 settled claim on the waiting list). The blind check was stopped to free a slot;
     resume it from its saved script with the same run id (batches 1 to 4 come back from cache).
  7. Item 5 (the 837 in the whole equation; step 1 is the charge record, read-only, with its disagreement report); the
     ModMed sandbox test of visit notes.
- Money on the table (measured on the private copy for the owner's question of 4 Dec; nothing changed in the fourth
  release, aggregates only):
  - The rate check reads a line only when the payer paid something (detect.py, the gate before UNDERPAID_VS_OWN_RATE),
    so a line whose whole allowed amount went to the deductible or a copay is never checked: 97 such lines were allowed
    below the payer's own rate ($3,814.59 below it), mostly money the patient would have owed; $1,347.26 of it is on
    lines of patients whose deductible was met later that year. The owner's question below.
  - A visit with modifier 25 denied at a code the bundling rule leaves out: 4 lines, $242.49. The owner's question below.
  - A paid line whose answer gives units of 0 is read as units not reported and never rate-checked: 21,222 paid lines,
    mostly Medicare supplements paying the coinsurance; a hand-check of 50 of them found 1 short ($171.30).
    Not worth a rule on that evidence; measure again with the insurer map.
  - One payer group's 70-day wait on 4 claims ($528.71, item 6 above) is timing, not money lost.
- How to work (the lesson of this release): a reviewer's claim about how payers send data is checked on the private copy
  (aggregates only) before any code is written for it, and every fix gets its own before-and-after run on the private
  copy before it is merged, not at release time. The NDC units change of this release's fix round rested on a claim the
  private copy contradicted (339 of 339 answers) and was caught only by the release's own run.
- Known and left as they are (no money on the private copy today; fix when one appears or with the next rate work):
  - The fix round check's findings older than this release (the release block below, plans/review_tests/frchk_2026-12-04/
    has their tests and the check's suggested fixes): a reversed top-up with no new answer listed at the whole rate; a
    newer answer sized from the payer's earlier payments without a later provider-level takeback; a whole-claim denial
    that adds nothing for its drug line (7 items in Work now, listed without their drug's value); a drug dose of several
    units paid short a unit, on no list. The late count's two highs and its lows (Data tab only). The two tests that read
    SVC05 under an NDC as a package count are kept as the record of that claim, not to be made to pass. Lens C's other
    older ones: Medicaid names written with punctuation, or a plan's newer name (C-4, C-5; no such name on the private
    copy).
  - The G2211 check after its fix (the same folder): at a payer whose deductible answers name no allowed amount (no
    AMT*B6), a listed G2211 is priced as any other denied line, so with few paid lines it has no amount (35 such answers
    on the private copy; all 21 G2211 items in Work now have an amount); the same answers with a contractual write-down
    beside the deductible are read as denials (older than this release; none on the private copy).
  - Two answers of one payer to one billed line (an answer and a top-up that still left it short) can make two
    UNDERPAID_VS_OWN_RATE items for one shortfall when the line has no control number and its code is billed twice that
    day. With two lines of one code and a re-answer of one, an item of $0.00 short can land in Work now. Both are on the
    live build since before this release; $0 on the private copy.
  - The scoreboard check's lows (plans/progress/lost-ahead.md): two put-backs of one item by one person in the same second
    pick the same put-back line, so the other stays 'manual' and counts as work until a later analysis; Mark billed's
    'billed' line stays when its Sent is not applied, and an Undo of that press returns 'not_applied'; the Work list's
    'missed' filter binds one parameter per closed id and builds a set for each (slow on a large store); results._lost
    keeps one loss per chain key (the newest heir), so two lost items that ever shared one newest heir would count once; on
    Vercel, Today's "window closed in the last 30 days" and the missed filter read the stored Results figures, which a
    tidy run refreshes one run after an analysis that had no time left for them.
  - The put-back fix's check (plans/review_tests/pbchk_2026-12-04/, with the check's fix): a put-back takes away the day
    of a note read after the report once the next A/R holds only a newer note (medium, older than the fix; the
    scoreboard's Worked loses that day), and three lows. Fix with the next scoreboard work.
- Owner decisions of 4 Dec 2026 (recorded): #677 closes a self-pay credit also when the payer's answer names another
  plan to bill that never answered ("Refunds aren't something that adds value to the practice"); the hold is built and
  switched off (`states.NAMED_PAYER_HOLDS`). A denial the patient paid in full stays closed the same way. An answer that
  names a Medicaid plan keeps the credit listed (by the word Medicaid or by its brand). Later on 4 Dec, on the judges'
  still-wrong list: fix C-3; a write-off a person posted in the days before the answer's payment date is that person's
  decision; credits that are posting problems say so in the worklist; and the 6 credits left are one-offs a person
  looks at, no rule ($655.07: a refund the guard holds where up to $92 may be owed, the judge unsure; a charge EMA
  never updated; an appeal in process; a PR-49 from an answer a later one replaced; a CO-29 from a reversal, $35.43
  still open; a line whose EMA charge is $0). All four shipped or recorded in the fourth release.
- Owner questions waiting (the defaults stay until answered):
  - Deductible or copay below the payer's rate (above): list a line whose allowed amount is below the payer's own rate
    when the patient's share took all of it? Most of that money is the patient's, and the payer has to reprocess the
    line to change it. Default: not listed. Recommended: list them at the gap, with the next step to ask the payer to
    reprocess at its rate (no dollar floor, the owner's rule).
  - Modifier 25 denials at the codes the bundling rule leaves out (4 lines, $242.49): add those codes? Default: not
    listed. Recommended yes, with a test per code.
  - G2211: (a) a corrected claim sent without modifier 25 stays off the list when an earlier send of the same bill
    carried 25; let only the newest send count? (b) each calendar year starts a new count, so a January denial at a payer
    that paid G2211 all last year waits for 10 answers of the new year; count the last 12 months instead? (c) since 2025
    Medicare pays G2211 beside a visit with modifier 25 when the other service that day is an annual wellness visit, a
    vaccine or a Part B preventive service (the check's own knowledge, not checked against a source here); leave such a
    visit out of the 25 check? Defaults: unchanged.
  - Drug lines billed at a nominal charge: 15 denials of one drug billed at $1.50 a line are in Work now with no amount (12
    before this release, 3 more now that NDC answers are read). Keep them in Work now? Default: listed (with no amount,
    they sort among the $0 items).
  - #677: close the 4 credits left listed too (CO-45 $380.00, CO-252 $145.78, OA-A1 $185.59, CO-16 $156.64; $868.01)?
    Recommended no: a CO answer puts the amount on the practice by contract, so the patient's payment may be owed back,
    and CO-16 and CO-252 should be corrected and sent again.
  - T-N4: list a new rate item whose claims are past our target date but inside the payer's own last day (one-off items
    and reviews alike)? Default: not listed; the Data tab counts them (LATE_LINE). Recommended: list them while the
    payer's own window is open, dated by the payer's last day, as every other item is.
  - A new review mixing claims inside our target with claims past it but inside the payer's last day: count the late
    claims in its dollars? Default: not counted (054c869). A new clinician's rate gap or repricing request counts them.
    Answer this with T-N4.
  - The scoreboard's frozen weeks (#685): a frozen week keeps the loss of an item that came back to Work now, so the week
    rows add up to more than Since by its amount while the item or its heir is listed; a loss taken back because the item
    came back is not counted again if a person then lets it go, and is never counted on the Since line if a person decides
    the item after its new last day with no analysis in between (rv-money-5's question and the check's low; one rule
    should decide all three).
  - A visit with a level remark paid exactly a lower level's own amount, sized by the next year's rate because the payer
    has no rate of its own year (Option C): keep it listed? Default: listed.
  - A second payer's short answer and another payer's answer to work show one date, the later of our target and the
    payer's own last day; show our target first, as one-off items do? Default: unchanged.
  - CO-186 at least the gap to a later year's rate: the item is worth the gap to that rate ($9.00 for a $20.00 cut), never
    more than the payer's adjustment; or the payer's own adjustment? Default: the gap.
  - F7b: a denial EMA shows with a line that has no reason on file, on a service whose credit the patient settled, stays
    in Work now; wait under the settled credit instead? Default: Work now.
  - Review C: (a) a service with no rate of its own year or the year before is never called short against the next year's
    rate; list a large gap anyway? (b) a service is held to the year before's rate when it has none of its own year; keep?
    (c) pattern claims show the payer's own last day, not our earlier target (FEP 180 days); show both? (d) the Rates tab's
    own-year median mixes physician and PA/NP lines.
  - B-3 ($0 item where a second payer paid part of the share), B-6 (a reversal with no line that finds no payment is not
    counted), B-7 (a positive L6 read as interest given back); the Results questions (E-1, E-6, "older rules" until the
    next press on Vercel).
- Still open from the list of 4 Dec: review C's leftovers (a facility line whose office record is a later year's is never
  called short; the rate book lacks the detector's allowed-equals-paid rule; the owner split's pricing leaves out the
  clinician's tier and the patient's EMA keys; the drawer's "Written off in EMA" note still reads our target date; no Work
  now item on world3 today); the named-payer hold's four defects (fix before anyone switches `NAMED_PAYER_HOLDS` on,
  plans/review_tests/relchk2_2026-12-04/); with status 4 the whole claim's item (rule patient_paid_co) says "appeal it, or
  refund the patient" while the credit's verdict says no refund is due (no case on world3); 2 claims where a Medicaid plan
  paying second denied CO-B7 and CO-96 (the provider is not enrolled with it; 4 lines, $297.18 billed, settled by the first
  payer's payment): worth asking the practice whether it should enroll with that plan.

This session took over from the handoff of 3 Dec below. The bundle's 30 branches are local branches of this session's
container, not pushed (the owner's rule: push only to the session's own branch and to main); the private package is
unpacked outside the repository. Released from this session: items 1, 2, 4 and 9 (the two "Released 2026-12-03" blocks),
item 3's nine fixes ("Released 2026-12-04"), the accuracy release ("Released 2026-12-04 (second)"), the scoreboard with
the next accuracy items ("Released 2026-12-04 (third)") and the owner's answers on the judges' still-wrong list
("Released 2026-12-04 (fourth)"). Item 3 notes: in world3 no A/R note was read by the note reader
(tests make no AI calls), so items whose answer turns on a note's words are judged `note_unread` and stay listed; on the
live site the reader reads them.

### Released 2026-12-04 (fourth): resends counted as work, early write-offs, credits that are posting problems (session on `claude/ecstatic-fermi-orfcgo`)

Pushed to main as 873d311 with this handoff on top (`wip/acc6`: 8842897, then 5885195 and dd5a0bc after the first
independent check and 873d311 after the second, on dbcf059). It carries the owner's answers of 4 Dec on the judges' still-wrong list: "Fix the C3 thing", "Yes to
your write offs", "Identify the credits as posting problems in the worklist (wherever you say what needs to be done)",
the one-offs handled as proposed, and "as close to 100% as possible with the data you have up to Nov 24".

What the billers see:
- C-3 (older than the third release): a corrected claim sent on the denial's own day or the day before now counts as the
  work on that denial (states._resends_837), so Work now no longer says nobody has worked it. In those days a send counts
  only when it went to the payer that answered (the same claim id billed to the patient's other plan is a bill elsewhere),
  and with no received date on file a replacement claim of the answer's own claim id counts only when an earlier send of
  it was still waiting for an answer. An 837 is dated by the day its file was made, and in about one claim in forty on file
  that is the day after the payer's received date. A send dated that day after is the claim the payer answered, never a
  resend, when it went to the payer that answered (the same company), no send of the claim id to that payer is dated on
  or before the received date, and its frequency fits the answer's CLP09 (a replacement is not the original answered
  unless its claim id is a newer submission of the bill; an original is not the replacement answered). After a same-day
  answer that makes the day after the answer itself. States.answered_received holds this, read by this rule and by the
  sweep's lost corrected-claim rule.
- Early write-offs: an ERA reaches the practice up to SEND_LEAD_DAYS days before the payment date it carries, so a
  write-off a person posted in EMA in those days is that person's decision, as one posted after the answer is
  (settled._early_answer, settled.staff_writeoff). It counts only when it is of the kind of reason the answer gave the
  line (bundling for bundling; a contractual write-down is the payer's price, never its reason) and every payment EMA
  posted on the line from those days on is its posting of an 835 on file. The item is accepted (staff_writeoff), its
  proof the write-off and the answer.
- Credits that are posting problems: a credit EMA shows only because it posted a payer's reason 23, 18 or B13 as an
  adjustment (reasons that report an earlier payer's processing or a copy of a claim, never money off it) is a posting
  problem in EMA, not money owed back (once.credit_posted_off, read only when no 835 sizes the credit). The adjustments,
  netted across the claim's lines, must hold the whole credit, and insurance and the patient together must have paid no
  more than the charge. An 18 or a B13 explains a credit only when the credit is the whole of it: a smaller credit is money
  paid twice on a copy (the patient's or the payer's), a refund to decide as before. Where EMA posted the adjustment and
  took part of it back on another line, the item names both and the next step reverses only what is still posted. The
  item stays in Work now for the payment poster (credit_posting_gap), worth $0, with no clock; its next step is to
  reverse the adjustment and not refund it. The Work list row, the drawer and the panel name every credit whose rule is
  a posting rule (this one and a takeback EMA never posted) "Posting problem in EMA", and the verdict and next step say
  so too.

Measured on the private copy of 24 Nov (plans/tools/world, one server cycle of each build, compared item by item,
dbcf059 against dd5a0bc; 873d311's run equals dd5a0bc's in every item and column):
- Work now goes from 3,033 items ($1,228,011.92 short) to 3,032 ($1,227,936.15). No item appears or vanishes; 1 changes
  state and 8 change rule.
- C-3 moves no Work now item. One item already lost ($100.31) was sent again the day before the payment date and the
  payer answered that send as a duplicate a week later: its reason now says the work was done (work_unanswered_expired;
  its words say never answered, though the answer was a duplicate denial; it was lost either way). 8842897 alone had
  moved 4 Work now items and changed 3 lost ones, and all but that one were misreads: 4 ($915.86) were the same claim id
  billed to the patient's other plan in those days (the independent check's finding), 2 ($223.44) the claim's own send
  dated the day after the payer received it (found checking the items the fixed build still moved). The third release's
  rough upper bound for C-3 (41 items, $4,151.68) matched no payer.
- The early write-off rule accepted 1 item ($75.77).
- 6 credits ($374.23) went from refund to posting problem. The judges had called 4 of them not owed and the other 2 a
  posting error to reverse, which is the new next step. Work now holds 226 credits to refund or decide ($17,612.82),
  18 credits EMA's own postings made ($2,344.34 of credit) and 23 takebacks EMA never posted ($14,546.27).

What is left of the judges' still-wrong list (126 items; the list is in the private folder, never in git):
- 11 items ($795.58) already worked and waiting for an answer, still in Work now. None is C-3 (the owner was told on 4
  Dec they were mostly C-3; that was wrong): 4 sent to the right payer under a new claim id after a wrong-payer or
  coordination-of-benefits denial ($426.10; the Now block's item 2); 1 billed again as its two components ($98.00); 1
  sent again 8 days before the copy's date, its answer not yet due ($127.80); 1 sent again to the second payer ($63.89);
  2 takebacks with a billing note of a call after them ($42.88); 1 crossed over to a secondary that has not answered
  ($14.30); 1 credit whose lines EMA shows as an appeal in process ($22.61).
- 4 items ($204.70) a later answer settled, still in Work now: a second payer's deductible answer, a visit the payer
  reprocessed and the patient paid, a Medicaid denial settled once Medicare paid as primary, a duplicate denial the
  payer's final answer settled.
- The 6 credits left as one-offs (the Now block's owner decisions, $655.07).

Known limits (no Work now item on the private copy):
- The credit rule reads one claim: a copy sent under another claim id and answered 18 there does not explain a credit on
  the first claim, which stays a refund to decide.
- A send after the payment date to a payer id the claim went to before the answer reads as a resend to the payer that
  answered, whatever plan that id is (older than this release; the second check's [4], below, with a test).
- Only the one-day lag is read as the received claim: 24 claims on file have their only sends 3 to 10 days after the
  receipt (none 2 days), and they read as resends.

The independent check of 8842897 (one reviewer: the diff, the rules it touches and the private copy) found five problems
and one low, all fixed in 5885195, its cases ported as tests with invented data on both store kinds
(tests/test_credit_posted_off_check.py, tests/test_837_sends_check.py), each fix broken on purpose and seen to fail, then
restored exactly:
- An 18 or a B13 read as holding a smaller credit: the patient's payment on a copy, and the payer's second payment on a
  copy it later answered B13. Both are money paid twice: refunds to decide.
- A posting partly taken back on another line: the next step said to reverse all of it.
- The same claim id billed to the patient's other plan in the days before the payment date, read as a resend to the
  payer that answered.
- A replacement claim the denial itself answers (no received date on file), read as that denial's work.
- The low: a reason line cut mid-amount at 300 characters (it now picks the fullest words that fit).
Checking the items the fixed build still moved against the release found the 837 date lag (dd5a0bc). Measured on the
private copy: of the 835 claims with a received date and a send on file, 4,821 have every send after the received
date, 4,645 of them exactly one day after, 24 three to ten days after and 152 later. dd5a0bc's tests fail on the old rule
for both store kinds and pass on the new one; each half of the fix was broken on purpose and restored exactly. On the
private copy it puts the 2 bundling items back to open, as live, and stops counting the original claim's day as a day of
work on 17 items (14 of them closed), as live.

Checked on 873d311 with this handoff before the push (the handoff commit on top changes only plans/HANDOFF.md): newest
Python and libraries (3.13 with SQLite 3.53, FastAPI 0.165.0, Starlette 1.10.0) pass in full (4,642 and 4,217 passed in two
shards); Python 3.12 with SQLite 3.45 passes in full (4,642 and 4,217 passed); system Python 3.13 with SQLite 3.53 passes in
full (4,641 and 4,191 passed); Python 3.11.1 with SQLite 3.40.0 fails only the store-image tests that need
Connection.serialize (343 failures and errors, none new against the earlier releases' runs); the two node checks pass;
tests/test_docs.py with the private words passes; the private-words scan of the diff finds nothing. The first run of
the newest, 3.12 and 3.11 suites was cut short by its time limit and run again in full. A fresh install of the newest
libraries (FastAPI 0.165.1, Starlette 1.10.0, uvicorn 0.55.0, pydantic 2.14.4, opentelemetry-api 1.46.1) serves
/api/health with 200 on this tree and logs no traceback.

The second independent check, of dd5a0bc (two reviewers: one read the code and wrote invented cases, each of its findings
then put to its own verifier; the other re-derived every changed item on the private copy from the raw rows):
- On the private copy each of the 17 items dd5a0bc changes against 5885195 was re-derived from the raw 835 and 837 rows,
  and all 17 are right. The premise holds: of the 4,646 claims whose first send is dated the day after the received
  date, all went to the same payer company, 99.6% carry the answer's charge and all are originals, and those files are
  dated Tuesday to Saturday, never Monday (an evening batch whose file date rolls to the next day).
- The code review found three new flaws in states.answered_received, fixed in 873d311 with 40 cases on both store kinds
  (tests/test_837_sends_check.py, tests/test_sweep_fix.py), each part broken on purpose and seen to fail, then restored
  exactly: [0] a send to another payer read as the claim this payer received; [1] a send of the other frequency read so;
  [3] P1's proof said "none after the answer" beside a send dated after it. The reviewer's own cases for these pass on
  873d311. On the private copy 873d311 changes nothing.
- [2] was refuted by its verifier (plans/review_tests/c3chk_2026-12-05/README.md says why).
- Four older findings, [4] to [7], are open, with tests in plans/review_tests/c3chk_2026-12-05/ (the Now block's item 1).
- The private review's lows, none in Work now: a resend dated the day after its own receipt still counts as work when
  an older send of the claim id exists (33 answers; 1 closed item gets a day of work on the scoreboard); the day-after
  reading does not compare the send's charge with the answer's (99.6% match; nothing moves); detect.merge_work_days
  keeps every run's work days for good, so C-3 must never run without the day-after reading (this push carries both);
  runlog.TRACKED records neither state_rule nor closes_on, so a change of only those leaves no "Why did this change?"
  row; 595 open Work now reasons say "nobody worked it" twice.

### Released 2026-12-04 (third): the scoreboard and the next accuracy items (session on `claude/ecstatic-fermi-orfcgo`)

Pushed to main as ef1e517 with this handoff on top (`wip/next-b`: the scoreboard, `wip/rv-e4` up to 10df11b; the items of the
4 Dec list marked "in the release"; G2211; and the fix round after the two independent checks, on top of 731d855).

Vercel answered HTTP 500 on every page, even an address that does not exist, from this release's deploy (21:15 UTC)
until the next commit's deploy (handoff only); the server was fine. Not the release's code: Vercel's build installed
opentelemetry-api 1.46.0 (published at 17:20 UTC that day; FastAPI and the Anthropic SDK require it), and FastAPI's request
telemetry calls its get_logger() with arguments that version does not take, so every request raised a TypeError before
reaching the app. Checked locally: this release and the one before it (731d855) fail every request with 1.46.0 and
answer with 1.46.1 (published at 21:25 UTC). The server's image reuses the libraries it installed when requirements.txt
last changed, so it never had 1.46.0. The next commit's deploy rebuilt Vercel with the fixed release.

What the billers see:
- The scoreboard (#685, #691): one rule for the day of a loss, read by the scoreboard, Today's "lost this week" and "window
  closed in the last 30 days", the self-check's "given up" and the weekly email. A week that has passed is frozen and never
  changes. An item put back in Work now after a loss is not also counted lost (E-4). Mark billed's 'billed' line and a
  report's Undo lines never count as work. An item and the ids its money had before are one item: its loss counts once.
  "Put it back on the list" no longer takes a day off an item's days of work when that day was real work from another
  source (a biller's EMA note that day, a person's Sent or Started, a fax); a day only the report gave still goes
  (f626556; item_reports gains work_days_before, added to older stores and copies on their next run).
- Answer waits (item 1, 3a3d945 and this round): an answer is measured from the latest send of its claim id before it; a
  send dated the day of the answer counts only when no send came before it, so a bill sent again the day its denial is
  dated never turns the denial into a 0-day answer.
- Drug lines (#692, aceffaf and 279a18f): a drug line the payer answered under its NDC is read as the billed J-code with
  its modifiers, so its denials are listed, at the units the payer sends, as under the J-code (SVC05 the units paid, SVC07
  the units billed). The independent check took SVC05 under an NDC to count the drug's package; the private copy says
  otherwise (all 339 NDC answers carry the J-code's units, none with SVC07, at the same amount a unit as the same payer's
  J-code answers). Read the check's way, a J7345 denial paid in full on a later answer recovered $1.43 of $286.40 (21
  closed items) and 15 false done items appeared, so the fix round's units change was taken back (279a18f).
- G2211 (#693, 074f161 and baaf100): at a payer that paid G2211 on more than half of at least 10 answers in the line's
  year, a G2211 denied for missing or invalid information (CO-16 and its kin, the diagnosis pointer among them) is listed
  to correct and send again, at the payer's usual G2211 rate (with no usual rate yet, the middle of what the payer allowed
  for G2211, never above the charge). It is not listed when the visit carries modifier 25 on any answer the payer gave for
  that patient and day (Medicare does not pay G2211 with such a visit), or when no answer shows an office visit that day.
  A payer is its payer group, except the self-funded plans' administrators and the Medicare supplement carriers: there
  each payer is counted on its own. Any other G2211 denial stays the owner's question (G2211_DENIED, one per payer and
  year, once it has 25 answers). An item the rule stops listing leaves by a named rule in its decision log, unless a
  person worked it.
- Medicaid brands (3704cd0 and this round): an answer naming a Medicaid plan by its brand keeps the patient's credit
  listed, whatever the spacing between the brand's words; Healthy Blue Living and Healthy Blue Outcomes (a Blue plan's
  commercial products) are not read as Medicaid.
- The Data tab counts the rate items made too late to list (c47d9fd, T-N4), by signal and payer group, with the dollars
  still inside the payer's own last day apart. It counts payments, not items (a clinician's rate gap on 12 claims is 12
  payments), and leaves out a line that is on a list through a newer answer of the payer, a line paid in full since, and
  an item with nothing short.

Measured on the private copy of 24 Nov (plans/tools/world, one server cycle of each build, compared item by item):
- Against the live build (731d855): Work now goes from 3,004 items ($1,227,521.69 short) to 3,033 ($1,228,011.92). The 29
  more are 21 G2211 lines denied for missing information at payers that pay G2211 ($288.89); 4 claims sent again to one
  Medicaid plan that has not answered, now due a follow-up ($201.32: measured from the latest send before each answer, that
  plan answers a resend within 30 days, the 95th percentile of 82 answers, where the live build measured 189 days over 155
  answers, some of them from an earlier send of the same claim id); 3 drug lines answered under their NDC, billed at a
  nominal $1.50 and listed with no amount (12 such lines were listed before); and the G2211 owner question per payer (2)
  in place of one for a payer group. One item moved $0.02 (a payer with no rate of its own is priced by the share of
  charges it allows, and that share now counts the drug lines read under their J-code). Outside Work now, 34 more denials
  for missing information are on file as done ($6,591.73), and the Data tab's late count reads 2,032 items (3,851
  payments, $54,749.13), 1 of them ($32.14) still inside the payer's own last day.
- The fix round alone (074f161 against the release): Work now goes from 3,032 items to 3,033 with the same dollars; the
  group-wide G2211 question left by its named rule and two per-payer questions came in. The 47 G2211 lines in Work now
  ($1,603.00), the answer waits (123,979 answers; middle 10 days, 90th percentile 24) and the 53 payer groups are
  unchanged. With the units change taken back (279a18f) the private copy reads exactly as on 074f161.

Checked on ef1e517 before the push: newest Python and libraries pass in full (4,684 and 4,098 passed in two shards);
Python 3.12 with SQLite 3.45 passes in full (4,684 and 4,098 passed); system Python 3.13 with SQLite 3.53 passes in full
(4,683 and 4,072 passed); Python 3.11.1 with SQLite 3.40.0 fails only the store-image tests that need
Connection.serialize (the known list, plus the new Vercel cases of the scoreboard's tests, the same error); test_panel's
[server-1400] case, which failed in the earlier 3.11.1 runs, passed in this one; the two node checks pass;
tests/test_docs.py with the private words passes; the private-words scan of the diff finds nothing. The handoff commit
on top changes only README's G2211 passage, one sentence of docs/OPERATIONS.md (the put-back check's medium, below) and
plans/ files; tests/test_docs.py and tests/test_owner_work.py pass on it.

Independent checks before the push:
- The scoreboard (731d855..10df11b): one medium, fixed (a put-back took away a day of real work another source gave the
  item that day). A second medium was judged not a bug (the relabel of an older put-back writes no decision row: it
  changes history lines and work days, not the item's state). Seven lows, recorded in the Now block.
- The rest (10df11b..074f161): twelve findings. Fixed in this release: the Data tab's late count (lines a list holds
  through another answer, payments not items, nothing short), a send dated the day of its answer, Medicaid brand spacing and Healthy Blue's commercial products, and the five G2211 findings (one count per payer in a group of many payers, the visit's modifier 25 read on every
  answer that day, a price for a payer with no usual rate, no item without a visit that day, and a named rule for an item
  the rule stops listing). Its test
  names were reworded to say the rules. One was judged against the data and not taken: NDC answers' units (Drug lines
  above).
- The fix round (074f161..7324fe5, the units change before 279a18f), in three lenses: nineteen findings, each
  verified by a second agent (eighteen confirmed, one refuted); none is a money error in Work now on the private copy. Lens A's and B's: the first high (a one-unit dose answered under
  its NDC stopped making the payer's rate) is what 279a18f took back. Three rest on reading SVC05 under an NDC as a package
  count, which the practice's data contradicts (Drug lines above): a drug denied under its NDC valued at SVC05, a J-code
  denial paid in full under its NDC left partly paid, and the self-audit's usual rate for a drug. Four are older than this release, sized on the private copy:
  a reversed top-up with no new answer listed at the whole rate (none in Work now); a newer answer sized from the payer's
  earlier payments without a later provider-level takeback (16 such items in Work now, 1 with a later adjustment naming
  its claim); a whole-claim denial that adds nothing for its drug line (7 such items in Work now, $933.74 listed); a drug
  dose of several units paid short a unit, on no list (a rough count gives 158 lines and $173,350.79, but 13 lines,
  $166,032.80, are one biologic billed at a nominal $1.00, and most of the rest were allowed at the practice's own charge;
  services of 2026: 15 lines, $233.94). The late count's findings (a late line dropped because a newer answer's item lists
  $0.00; a top-up the payer took back by a provider-level adjustment; the other line of a claim answered in two parts;
  $5.00 counted twice; a stale comment) change the Data tab's count, not Work now. Lens C's:
  one is new in this release (C-2: a payer that answers the day a bill is sent reads two months of answer time when a few
  claim ids had an earlier send that nothing answered, so a resend to it comes due for a follow-up a month late; no Work
  now item moved on the private copy, 074f161 against the release; its verifier rated it low, since it needs a payer
  whose payment date equals the bill's send date on at least 5 percent of its answers). Four are older: a replacement claim sent on the
  denial's own day or the day before is not counted as its work (C-3; a rough upper bound on the private copy, payer not
  matched: 41 Work now denials, $4,151.68, 9 of them saying nobody has worked it, $1,315.95); a whole claim's denial waits
  under the patient's credit when the credit holds only part of its money (C-1, high: it holds with every switch as
  shipped; none on the private copy, where the 11 items waiting under a credit are all held by it); Medicaid names written with punctuation, and Healthy Blue's commercial
  products written that way (C-4, C-5; no such name on the private copy). The tests are in
  plans/review_tests/frchk_2026-12-04/.
- The G2211 fix (baaf100), checked on its own: findings 2, 3, 4 and 9 fixed, and 5 fixed where the payer sends an allowed
  amount. Where it does not (AMT*B6): a listed G2211 can have no amount (35 such answers on the private copy; all 21 G2211
  items in Work now have an amount), and an answer with a contractual write-down beside the deductible is read as a
  denial (none on the private copy). README now says the first, and that a line a person worked stays listed beside the
  owner's question. Its three questions are in the Now block.
- The put-back fix (f626556), checked on its own: one medium and three lows, none in Work now
  (plans/review_tests/pbchk_2026-12-04/, 8 fail on the release). The medium, older than the fix: a put-back takes away
  the day of a note a run read after the report once the next A/R holds only a newer note; docs/OPERATIONS.md said the
  day stays and now says it stays while the A/R still shows the note. The lows: a put-back of a report that stood on an
  earlier report keeps only the first report's record; a put-back of a report an older release made does not read the
  evidence on file; safe mode brings back a day a put-back took away while the held run ran (older). Its two questions
  (a server run saving back a day a put-back took, older; 0.4 s inside the write lock on a large invented store) are in
  that folder's README.

### Released 2026-12-04 (second): the accuracy release (session on `claude/ecstatic-fermi-orfcgo`)

Pushed to main as fe41dbf with this handoff on top (`wip/rv-fix`: the reviews' fixes, the owner's #677 decision and review C's rate fixes on top
of 8f2c88f).

What the billers see:
- Credits (#677, the owner's decision of 4 Dec): a self-pay credit on a service the payer said was another payer's or not
  covered is settled by the patient, the way a denial the patient paid in full already was. The item is done with its
  proof, and a denial on that service waits under the credit. That holds also when the answer names another plan to bill
  that never answered (the owner's decision: a refund takes money from the practice); a hold for that case is built and
  switched off (`NAMED_PAYER_HOLDS`). An answer that names a Medicaid plan keeps the credit listed. The four answer kinds
  the owner did not decide (CO-45, CO-252, OA-A1, CO-16) stay listed.
- An open item past the date it showed names the payer's own last day as the day to act by, instead of leaving the list
  at our earlier target (after review D).
- Never-answered claims (review A): a void ends only the submission it names; one item for an 837 claim whose denial only
  EMA shows; a claim is never matched to another patient's EMA claim; the patient is named from the claim's own evidence;
  a claim whose visit was settled on another bill leaves the list by a known route.
- Money (review B): a service a recoupment took in full is listed even when the claim was taken only in part; a takeback
  is judged by the part of the service its payment paid; a second payer's answer closes only by what its claim paid; a
  denial closed as voided names the void; a payment reversed without service lines is judged like a line reversal; the
  precision guard nets a claim's PLB entries as the ledger does.
- Deadlines (review D): a never-answered claim sent on time keeps the payer's own last day; a second payer's short answer
  and another payer's answer take their windows from that plan's facts; an Anthem clinical denial names the clinical
  appeal.
- Rates (review C): a visit is never called short against a payer's rate of a later year; a claim no payer answered is
  priced at the rate of the setting it was billed from (its 837's place of service, else its EMA location); each claim of
  a rate review or repricing request keeps its payer's own window; the Rates tab reads units, the year and the Medicare
  yardstick as detection does, and counts a remittance the payer sent again once.
- People (F8, F1, G-2): Humana's Medicaid plan is named Humana Medicaid; a second payer's takeback says bill the patient
  only when the first payer left it on the patient; the route card reads the call form's Denied as the payer's no.
- The panel's Undo puts an item back exactly as before the change it names, and neither line counts as work (G-1).
- The weekly email and the deadline alert count only what Work now lists (E-3). Results (review E): Recovered through
  RemitWatch counts only money from the payer the work was aimed at; a PLB withhold takes the payment back; money on the
  other part of a service is not money back on a denied part; a payment EMA posts later is never Recovered; "I asked the
  payer" is a logged call. The figures are worked out again after the deploy (VERSION 4).
- Hosts (review F): a Vercel store image cut short is a stop, never a partial store; an item a held run puts back keeps
  its fax, packets and history; Vercel's check of the dashboard's copy reaches the self-checks; a status written before
  decision 1 still says when the site last analysed. Four reads that swallowed an error now log it.

Measured on world3 (the kept copy of the last release, one server cycle of the new code, then
plans/tools/world3/gold_check.py against the original; the gold check leaves out the owner's rate items): Work now 2,540
items ($278,478.21) on 8f2c88f, 2,539 ($280,708.44) on this release. Gold: RIGHT kept 261 to 259, RIGHT left 72 to 74 (the
two are #677 credits: the owner's decision), WRONG still listed 82 to 81. Left Work now: 24 credits closed by #677
($3,797.56) and 2 referral denials now waiting after their resend ($447.30; see "For the next release" 1). Came in: 9
claims EMA shows Rejected that never reached the payer ($3,167.11; live listed none of them; each checked by hand against
the raw rows, and the auditor agrees on 6: the other 3, a rejected second-payer claim and two rejections dated after the
send, are outside what it reads), 14 never-answered claims back from expired by the payer's own last day ($3,130.98), 1
never-answered claim sent on time that keeps the payer's own last day ($93.34) and one G2211 item at $0. Five items that
stayed changed amount (+$83.66). Outside the gold count: the owner's MPPR_POLICY item went from $458.21 to $391.06 (priced
by the claim's setting); one never-answered item ($65.08) left because it is folded into the EMA denial it was listed
under, which is still listed; seven expired underpayment items retired because the rate they were held to was a later
year's. Credits listed 291 to 267.

The auditor (plans/tools/claim_audit_a17.py, as of 2026-11-24), money left on the table in scope (owed services no Work
now item names): $71,654.28 (1,491 services) on 8f2c88f, $71,349.36 (1,292 services) on this release. Denied services
$33,397.42 to $33,027.42, never answered $27,875.45 to $27,940.53 (the $65.08 item above: the auditor does not see it
under its EMA denial), short payments $10,376.97 both.

Checked on fe41dbf before the push: the newest Python and libraries, and Python 3.12 with SQLite 3.45, pass in full
(4,554 and 3,901 in two shards each); the system Python (3.13 with SQLite 3.53) passes in full (4,553 and 3,875 passed, no failures); Python 3.11.1 with SQLite
3.40.0 fails only the store-image tests that need Connection.serialize (the last release's list plus the compact case
of test_undo_moments, new with Undo, the same error) and the clock-dependent test of item 7 above; the two node checks
pass; tests/test_docs.py with the private words passes (41); the private-words scan of the diff finds nothing.

### Released 2026-12-04: the sweep's nine fixes (item 3, session on `claude/ecstatic-fermi-orfcgo`)

Pushed to main at 8f2c88f (the branch's commits 1af9280 to 8f2c88f on top of d73d641).

What the billers see:
- A bill to the patient asks for what is still open on the line, not the denied amount, and a whole claim's balance
  counts every line of the bill once (tests/test_guard_a_settled.py, tests/test_story.py, tests/test_decisions.py).
- A second payer's payment that EMA posted on another line of the claim settles the share: no "bill the second payer".
- A patient's share a person wrote off by hand in EMA (non-contractual, after the payer's last answer, not in a batch)
  is that person's decision: the item is done with the write-off as its proof and counted on the owner's list of staff
  write-offs. Not for a pattern the owner chose Pursue for, and not with the staff_writeoffs switch off.
- A later payer's patient-group answer never bills the patient more than the first payer left on them.
- A whole service billed again in its two parts (26 and TC) on other claims is done once each part is followed
  (tests/test_guard_jlm.py, c18b).
- Credit balances (tests/test_guard_credit.py, both store kinds): the refund asked is what EMA's credit still holds after
  takebacks it never posted, and a credit the 835s show is a posting gap (nobody paid too much) is done with its proof.
  The payer named is the one that paid too much, and the refund deadline follows that payer: Medicare's 60 days only when
  Medicare is named. A takeback EMA never posted counts only what EMA still holds of that payer's money. A credit the
  patient overpaid is refunded to the patient, with no payer card, no call and no payer deadline. A mixed credit names
  both parts, and the card asks the payer for its part only.

Measured on world3 (the kept copy of the last release, one server cycle of the new code, then plans/tools/world3/
gold_check.py against the original): Work now 2,565 items ($279,107.39) before, 2,540 ($278,478.21) after. Gold: RIGHT
kept 263 to 261, RIGHT left 70 to 72, WRONG still listed 82 (the same), amounts now right 21 to 22. The two right items
that left are patient-share write-offs from the third fix, each checked by hand. Credits listed: 291 before and after;
refunds asked $39,294.70 before, $38,300.99 after. Every item each fix moved was checked by hand (private notes).

Four environments on 8f2c88f's code, two shards each, every shard run to its end. Python 3.13 with SQLite 3.53: 4,213
and 3,626 passed (22 and 44 skipped, 1 xfailed), nothing failed. Newest libraries: 4,215 and 3,651 passed (20 and 19
skipped, 1 xfailed), nothing failed. Python 3.12 with SQLite 3.45: 4,215 and 3,651 passed (20 and 19 skipped, 1
xfailed), nothing failed. Python 3.11.1 with SQLite 3.40.0: 3,960 and 3,435 passed; 314 failures and errors (98 and 94
failed, 92 and 30 errors), every one a store image's Connection.serialize or deserialize, which that build lacks; the
same 314 tests as the last release. Node checks pass.

### Item 3: what is still open (4 Dec)

Against the judges, on world3 after the release: 43 of the 152 flagged items are resolved (17 left Work now, 26 amounts
now right). 77 are still listed although the judges say they should not be (32 credits, $6,616 of refunds asked; 45
others, $3,390 listed). 19 amounts are still off ($1,814 listed) and 13 more cannot be compared by script.

Credits (the owner's calls; nothing built): 32 listed credits the judges call wrong (12 shown as a takeback EMA never
posted, 17 as refunds, 2 posting gaps, 1 already worked) and 6 refunds whose amount they dispute.
- The largest group, about 26 across the credit list: the payer said the claim was not its own or not covered, and the
  patient then paid as self-pay. EMA nets to zero once the self-pay charge it posted off the claim's link is counted.
  The app says refund the patient. Whether anything is owed depends on coverage. The judges split: 10 close, 11 keep,
  6 unsure. Options: leave as is; change the step to "check coverage first, refund only if another plan pays"; or
  close them the way the denial side closes a service the patient paid (settled by the patient).
- The others differ item by item. The ones read so far: an OA-23 posted as contractual, automatic OA-18 or CO-29
  write-offs, a stale PR-49, a stale charge, duplicate contractual postings, an appeal in process, the wrong carrier
  named. No one rule covers them.
- The 2 posting gaps wait on the owner's policy.

Others (groups of 1 to 8 items):
- 8 prior-auth denials of one code sized at the expected rate ($152.94) where the payer's own 835 states its allowed
  ($119.46): $268 over in all. A general rule (size a denial at the payer's own allowed when its 835 states one) would
  move many items; not built.
- 5 bundled E/M denials (modifier 25) and 4 single items a person wrote off in EMA. The judges call them done; the
  owner's rule 2 keeps write-offs counted with what is still recoverable. The owner's call.
- 5 items whose answer is in an A/R note that world3 never read. On the live site the note reader reads them.
- The rest are single items: a payment on another bill, a follow-up past its window, a duplicate item, a second payer
  that already paid.

Seen in the sweep's notes and not checked since:
- The drawer can say "the claim carries None more than once" (remitwatch/story.py, the repeated-code check of the
  balance) when the item that reaches it has no procedure code: 68 of the 2,565 packs showed it. Find the caller.
- The whole-claim view shows nothing for a bill sent only on an 837 (no remits, no EMA rows).
- Range lookups by bill without the exact-bill filter (the audit after the parts fix): archive.py, archive_rules.py,
  detect.py, ema_checks.py, results.py, selfcheck.py, states.py.
- Rule J (send to the covering payer) can fire after the covering payer already processed the service, and
  next_payer_answer matches on the item's code, so a claim-level item never sees a later payer's answer. Both seen only
  in invented cases.

Owner questions from item 3 (not decided; each is built the conservative way today):
- Patient-share write-offs leave Work now for the owner's list of staff write-offs.
- A credit's patient part is refunded to the patient (the rule of the last credit fix).
- Medicare above its 835s, and Medicare Secondary Payer cases, keep Medicare's name and 60 days. Another plan is named
  beside traditional Medicare only within twice the share, or at an exact whole number of shares.
- A refund or a mistyped takeback under numbers no 835 carries; a third-party administrator's group beside the Medicare
  Advantage plan it runs (3 items); a few dollars of another insurer riding in the named payer's part on the EMA path.
- The first-filing date as the closing day of a non-Medicare credit.

### Released 2026-12-03: guard JLM's follow-ups, the note reader's leftovers and the setup test (session on `claude/ecstatic-fermi-orfcgo`)

Live on both sites (the merge of `wip/integ-jlm`, which carries `wip/jlm-follow` and `wip/note-leftovers`; /api/health
shows main's tip on each). The branches stay local; plans/progress/guard-JLM.md and plans/progress/note-reader.md have the
details.

What changes:
- Guard JLM's three follow-ups (item 2): their hooks sit beside sweep fix 3's in `remitwatch/detect.py`, and the "nothing
  at stake" case is a post-op visit (99024), since the owner's decision of 2 Dec removed the dollar floor.
- The note reader (item 4): a run that cannot read counts only the notes with no reading as not read, and the AI's
  sentence about a note reaches the drawer and nothing else (not the state, the trace, the decision log or the bundle).
- The setup page's test (item 9) sets the free disk it reads, so it passes when the suite runs in shards.

Measured on world3 (the same copy and tools as sweep fix 3): every figure the same as main before it. Work now 2,565 items
($279,107.39). Against the old review: 263 items it called right still listed, 70 right items not listed, 82 it called
wrong still listed, 21 amounts it called off now right. Only the rules' version markers differ.

Four environments on 3a0ea52's code, two shards each, every shard run to its end. Python 3.13 with SQLite 3.53: 7,677 passed, 29 skipped, 1 xfailed, nothing failed. Newest libraries: 3,851 and 3,853 passed (1 skipped each, 1 xfailed), nothing failed. Python 3.12 with SQLite 3.45: 3,851 and 3,853 passed (1 skipped each, 1 xfailed), nothing failed. Python 3.11.1 with SQLite 3.40.0: 3,655 and 3,578 passed; 314 failures and errors (58 and 134 failed, 34 and 88 errors), every one a store image's Connection.serialize, which that build lacks (Vercel's has it), checked in each failure's traceback. Node checks pass.

### Released 2026-12-03: sweep fix 3, mended after its independent check (session on `claude/ecstatic-fermi-orfcgo`)

Live on both sites (the merge of sweep fix 3 and its two mends (code identical to fc448db); main's tip adds only these notes; /api/health shows main's tip on each). Branches `wip/sweep-fix-3`, `wip/integ3` and `wip/sf3-mend`
stay local; this branch carries all three. The unit's notes: plans/progress/sweep-fix3.md.

What the billers see: seven kinds of item the rules sized or listed wrongly before are now right (the progress note has
each with its tests). A: a second payer's takeback EMA never posted, hidden by the first payer's own reversal. P3: a
reversal filed under another payer group of the same company. D: a crossover payer's answer kept open after Medicare's
own final $0 denial. P5: a denial sized at the payer's rate when the payer's own reversed answer put the service on the
deductible. P2: a credit made by joining patient money to a line whose charge was posted off the claim's link. P4:
MPPR_EXCESS paid at the policy share of the plan's own full rate. B: a second payer's denial priced at its own primary
rate when the first payer's payment is in EMA only. The measuring tools also apply the owner's 96904 rule.

The independent check of the merge (two reviewers, one verifier per finding) found 14 problems. The mend answers each:
- A1, A2: a remittance delivered twice is read once (the superseded copy's PLB rows are left out).
- B1, B2: a later write-off closes a P5 item only where guard A's own exits do not hold.
- B3, B6: the P5 and B block runs after guard A, the once rules and guard JLM, and steps aside when an A/R note says the
  claim was paid.
- A3 to A6, B4, B5, one rule: a CO or PI answer means the patient owes nothing under it. P5 bills the patient only while a
  standing PR answer puts the share on the patient, with exactly one EMA line, no insurance money posted, not Medicaid
  and more than $1 left. Under a standing CO or PI denial the item is worth the share and the work is the payer's. With
  no EMA line P5 steps aside and rule 8 decides: a visit the Production report covers is billed as decided, an
  uncovered one is can't check (A4's real case, tested both ways: a report that starts after the visit, and none on
  file).
- B7: B steps aside when the second payer's own payment is posted in EMA under a check no 835 carries.
- B8: B and P5 leave out a service billed again under another code, and the size counts it once.
Each fix was broken on purpose, its test failed, and it was restored. The verifiers of A5, A6 and B6 to B8 stopped on the
weekly usage limit and were not run again; each of those findings has a reviewer's test that fails on the merge and
passes here. A second independent check, of the mend itself: six findings, V1 to V6, each fixed with the checker's own tests (tests/test_verify_sf3_mend.py); measured again on world3, the fixed tip moves no item from the mend.
Tests: the shell's browser check waits for the page's own loads before it puts in its invented alerts (it failed once
under load on Python 3.12).

Measured on copies of world3, two server cycles each, aggregates only (the reviewers' original rebuilt here lists 4,438
Work now items, $1,813,506.11). Work now: release 3 alone 2,589 items ($282,794.38); this release 2,565 ($279,107.39).
Gold: RIGHT kept 263 and RIGHT left 70 on both; WRONG still listed 85 on release 3, 82 here; amounts off now right 21
on both. Release 2's 86 known-wrong items: release 3 lists 81, the unmended merge 78 (the mend was not counted against
this list). The mend moves 5 of 16,316 items from the unmended merge, each by its rule: three Anthem/BCBS
CLAIM_DENIED_UNPAID items from bill the patient to the payer's work (same amount, still Work now); one $51.00 bill to the
patient now expired; one UMR DENIED_NONCOVERED item still done, now by applied_to_patient_share instead of P5's
payer_share_was_patients.

Four environments on fc448db's code: Python 3.13 with SQLite 3.53: 7,634 passed, 29 skipped, 1 xfailed, nothing failed. The other three ran as two shards each; those runs stopped at the session's 30-minute limit after 88 to 99.5 percent of their tests, and the rest of each was run from the test file where it stopped (a few files ran twice). Newest libraries: 3,998 and 3,372 passed before the stop, 334 after, nothing failed. Python 3.12 with SQLite 3.45: 3,979 and 3,238 before, 51 and 476 after, nothing failed. Python 3.11.1 with SQLite 3.40.0: 314 failures and errors, every one a store image's Connection.serialize, which that build lacks (Vercel's has it); the 304 from before the stop were run again by id and failed the same way, the rest passed. Node checks pass.

Open, for the owner or the next unit:
- Rule 8's words and size disagree on 9 Work now items (bill_patient_denial): the words say "bill the patient $X" where X
  is not the item's size (8 above, 1 below; words $2,758.07 in all, sizes $1,244.07). The same 9 are on release 3 alone,
  so sweep fix 3 did not cause them. Needs a claim-by-claim look: should the words net what the patient paid, or is the
  size short?
- Under a standing PR-227 with no EMA line on a covered visit, rule 8's words bill the charge ($190.00 in the test) while
  P5's size is the share ($98.00). This release keeps the share as the stake. The owner decides which is right.
- states.taken_back_since and paid_proof's PLB reading do not leave out a superseded copy's rows (seen by A1's reviewer;
  older than this release, and nothing measured here moves by it).

### Handoff of 3 Dec 2026, 03:00 UTC (session on `claude/epic-davinci-imb6tj`): read this first

The session that wrote this ends here. Everything it knew that is safe in a public repository is below. The owner holds
two private files for the next session: the unfinished branches (`remitwatch-unfinished-2026-12-03.bundle`) and a private
package (the private word list for `tests/test_docs.py`, the reviewed items for the gold check, who is who). Ask the
owner to upload both before you start.

**The owner's goal (since 2 Dec; it is the sole focus).** "Why are there still claims listed that have been worked? The
whole point of everything we're doing is to avoid that." The billers' Work now list holds only what still needs work:
nothing already worked, paid or settled, and nothing that needs work left off. The practice manager tests the list; she
should find no item that was already worked. Worked once is never done: a new denial after the work brings the item
back. Rules only. A person's decision is never overwritten. Earlier words that still stand: "100% accuracy. No lost money,
no unnecessary work." The 837 is part of the algorithm that decides what is paid and what still needs work, not an
afterthought.

**Where things stand.**
- main: release 3 (below), pushed with this note after all four environments and the node checks passed on its code.
  Before it, the hotfix of 2 Dec (762a7e1) was live on the server from 16:35 UTC on 2 Dec. The server deploys main by
  itself within minutes: check that `/api/health` on the server's site shows the new commit (the owner has the address;
  it is never written in this repository). The Vercel site builds main too, but analyses only when someone presses "Run
  the analysis now" on the Data tab; nobody has run it on release 3. This sandbox cannot reach the Vercel site.
- `claude/epic-davinci-imb6tj` points at main. `claude/ecstatic-fermi-orfcgo` (the other session's name) is behind:
  fast-forward it to main when that session resumes.
- Release 3 is the sweep fixes, parts 1 and 2 (merges aeac95c and a9ec2a5 on `wip/integ`). A sweep of every listed item
  for work already on file found patterns the rules missed; these two parts fix eleven of them:
  - Part 1 (`plans/progress/sweep-fix.md`, `tests/test_sweep_fix.py`): a second payer pending in EMA's A/R (secondary
    coverage, payment pending) waits; a second payer's 837 sent before the first payer's payment date, or with the COB
    loop, counts as billed; a corrected-claim action in EMA no longer keeps a lost item listed past every window; a
    recorded decision not to appeal is accepted (counted once, as a staff decision); a claim-level denial whose code was
    replaced on a paid corrected claim is settled. The mend after the independent check: pending work in a note keeps the
    item; a corrected claim sent within the remittance's lead days is not lost; second-payer work states expire past
    every window.
  - Part 2 (`plans/progress/sweep-fix2.md`): staff clean-up sweeps, filed late by EMA's own entry date, whole tiny lines
    a person wrote off, spending-account offsets, add-ons taken back. The mend: these rules never close an item kept for
    the patient's payment or a note that says paid; a newer payer answer brings the item back; CO-15 and CO-197 with M62
    (an invalid number) never expire.
- Measured on world3 (the private copy with every 837 read again at READ_VERSION 4, as the live server holds them; two
  server cycles on 2026-11-24; the owner's 77600 rule applied; the gold check against the 1,200 reviewed items). The
  hotfix: Work now 2,770 items once the no-floor decision was in; 91 of the 723 items the reviewers judged wrong were still
  listed. Part 1 on its own: 35 fewer items ($1,302). Part 2 on its own: 2,705 items (65 fewer, $10,107); wrong items still
  listed 87; real items lost: none beyond release 2's 68 (the same 68, each by design). The merged tip (both parts) is not
  measured yet: measure it first.

**The owner's steps now (on the server's site).**
1. 96904 is not pursued (the owner, 2 Dec: "don't work the 96904s"). Write-off policy page, box "Codes not pursued from
   any payer": type 96904 and the reason, press "See what it lets go", type the count back, press "Stop pursuing code
   96904", the owner's password. The same steps as 77600. Measurements must apply it too (`apply_api.py` does 77600 only).
2. The CO-29 clean-up items stay listed (the owner, 2 Dec). No dollar floor (2 Dec). The second payer's limit not
   confirmed in its manual counts from the date of service (2 Dec; one $15 item expired by it, accepted).
3. Open questions for the owner: the trace's three (ten CO-96 rests on paid lines past their windows, $480: lost, or the
   payer's price?; should a denial closed by EMA's closure or by "Paid on this line" list its denied rest?; the wording
   when the first payer answers again on an item held on the next payer's bill); guard CI's posting-gap credits on Work now
   (posting work for the billers, or the owner's?).

**Unfinished work, in order.** All of it is on local branches of this session's container. The bundle has every one;
upload it, then run `git fetch <bundle file> 'refs/heads/*:refs/heads/*'` (or the owner lets a session push them as
branches). Each unit's progress note says what is done, what is half done and the next command.
1. Sweep fix 3 (`wip/sweep-fix-3`: 12 commits on 762a7e1, then a WIP commit of its progress note;
   `plans/progress/sweep-fix3.md`, `tests/test_sweep_fix3.py`). Seven more patterns: (A) a second payer's takeback that
   EMA never posted, with recoupments of a forwarded balance judged company by company; (B) a second payer's denial is
   worth the share the first payer left, never its own primary rate; (D) a supplement's answer to Medicare's crossover of
   a claim Medicare denied as filed late is no work; (P2) a credit that only a charge posted off the claim's link makes is
   no credit; (P3) a reversal filed under another payer group of the same company cancels the answer with its claim
   number; (P4) a later procedure paid the policy share of its plan product's own full rate is no MPPR excess; (P5) a
   denial the payer's own reversed answer put on the deductible is the patient's, and work on file holds the item.
   Measured on its own: no real item lost beyond the release's 68. Next: merge it onto main (expect conflicts in
   `remitwatch/states.py` with parts 1 and 2), the four environments, an independent check, measure, release.
2. Guard JLM's follow-ups (`wip/jlm-follow`, 3 commits): the settlement rules decide before the can't-check, filed-late
   and nothing-at-stake rules (a settled item could show on a list); a whole-claim item is not closed when only one of
   its codes was paid as global (`_global_answered`); K3 retires the item's own id, never a downcode still owed. Next: the
   four environments, an independent check, merge.
3. Sweep again. After 1 and 2, check every item still listed for work already on file: A/R notes, EMA actions and
   postings, 835s and 837s to any payer, worked marks, patient payments. Known before these fixes: 87 reviewed-wrong
   items still listed (their ids are in the private package), 43 listed items had no evidence pack, 59 failed the screen.
   Judge each with a strong model or by hand, never by a cheap screen's flag (see the mistakes below). Fix each pattern at
   its rule, failing test first on both store kinds, then measure.
4. The note reader's leftovers (`remitwatch/note_reader.py`): when the client cannot be made, the Data tab counts every
   note on the A/R as not read, also notes read on earlier runs (count only notes with no reading; test first). The
   trace's A/R note sentence is patient data: make sure it never reaches the decision log or the bundle
   (`hindsight.record`, `diagnose`).
5. The 837 in the whole equation (the owner, 2 Dec): one reconciled record per charge (837 billed, 835 answered,
   Production posted, A/R open) that every paid or still-to-work decision reads. The design is written:
   `plans/charge-chain/design.md`, with `code_map.md` (how the four feeds come together per charge; the 837's REF*6R
   join is never used; "paid" is worked out in eight places) and `data_map.md` (aggregates only). It was written against
   release 2. Next: check it against release 3, then build it in units, each with failing tests first.
6. The insurer map, units 2 to 9 (the partner's ask): `wip/insurer-map` (unit 1, the insurer product key),
   `wip/insurer-map2` (unit 3b, plus a WIP commit), `wip/insurer-837` (unit 2b with the 837 at READ_VERSION 5, plus a WIP
   commit).
7. The catch-up review's fixes: `wip/rv-A`, `wip/rv-B`, `wip/rv-AB`, `wip/rv-CD` (started), `wip/rv-E`, `wip/rv-F` (WIP
   commits of fixes and tests) and `handoff/rv-A` to `handoff/rv-G` (the reviewers' failing tests for their findings, on
   1d958e5). Check each finding against main first: later releases fixed some of them.
8. Older units with WIP: `wip/guard-E` (sizing: a reversed payment denied again is worth the payment taken back) and
   `wip/guard-D`. Guard DE (released) covers most of both: compare before continuing. `handoff/fxc-*` and
   `handoff/sk-sweep-base` hold checkers' base checks only.
9. `tests/test_aws.py::test_setup_on_a_server_checks_what_a_server_needs` fails only when the suite is split into shards
   (state an earlier test leaves behind). Find the leak.
10. Deferred by the owner: the AAD trial product.

**How the measuring works** (tools in `plans/tools/world3/`; they print aggregates only).
- Rebuild a private world with `plans/tools/world/README.md` (about 30 minutes), then world3 with `build_world3.py`
  (every 837 read again from its raw file by the app's own reader; 5,383 files, a few minutes).
- `measure.sh TREE WORLD LEDGER OUT` (set `RW_PRIVATE` to the private folder holding `gold.json`): copies the world, runs
  two server cycles on 2026-11-24, applies the owner's 77600 rule through the app (`apply_api.py`), runs the second
  cycle, then `gold_check.py` against the reviewed items. It deletes its copy at the end. Keep a copy of the original
  world for the gold check's first argument.

**Mistakes made in this stretch. Do not repeat them.**
1. Too many agents at once used up the owner's usage; the five-hour limit stopped work four times on 2 Dec. Run at most
   two agents at a time, use a small model only for mechanical sorting, stop low-priority work first.
2. An agent ran `pkill -f pytest` and killed every test run in the container. Never kill by pattern; kill only the
   process ids you started.
3. The disk filled several times (pytest temp folders of 7 to 9 GB, 1.2 GB store copies). Set
   `PYTEST_ADDOPTS="-o tmp_path_retention_policy=failed"`, delete store copies after measuring, check free space.
4. A measurement ran on a copy whose 837s were read by an old reader, so its numbers did not match the live server.
   Read every 837 again at the live READ_VERSION before measuring (world3).
5. The owner was told items were checked when only the 1,200-item sample had been. The full sweep found more. Say
   exactly what was checked and what was not.
6. A cheap screen's flags were treated as findings: it flagged 84% of items, and stronger reading found about a quarter
   to a third truly wrong. A screen only orders the reading.
7. Release 2 shipped before the independent checks finished; they found blocking problems and forced a hotfix. Wait for
   the checks.
8. A builder encoded a $5 "owner's default" the owner never gave, against an earlier decision. Never invent an owner
   decision: use the owner's last word and ask.
9. A private name nearly reached the repository twice (once in this file, once in a progress note's folder name).
   `tests/test_docs.py` did not catch the second. Before every push, after `git add` (the index is what the commit will
   hold), also scan the added lines against the core list words_scan.py keeps (plans/tools/privwords/README.md); this
   must print 0:
   `git diff --cached origin/main | grep '^+' | grep -i -w -c -F -f $RW_PRIV/words/core_scan.txt`
10. `pytest -n 0` is not valid here (no pytest-xdist); the error was hidden by `tail`. Read the start of the output too.
11. Times were promised ("minutes away") and missed. Give the true state, not a time.
12. Stopping a workflow loses its agents' context; only committed files survive. Agents commit at each milestone.
13. Merges: most conflicts are both sides adding lines; keep both. Raise `SERVING_BUILD` once. When a merge changes which
    rule decides first, fix the test's expectation only after checking the new order is right.
14. The owner was told resubmitted items would "leave Work now". They move to Waiting (still visible), not closed. Name
    the state exactly.
15. Long silences: the owner could not tell whether work was going on. Say in one line what you are doing before each
    long step, and answer the owner's questions first.
16. Writing a full transcript export with the old export script tripped an automatic filter and cut off several replies.
    Write handoffs from git and notes instead.

**Working here.**
- Four environments: `RW_RUNS=<folder> plans/tools/shard.sh <tree> <python> <label> 2` for each of python3 (newest
  Python), a virtual environment with the newest libraries, Python 3.12 with SQLite 3.45 and Python 3.11.1 with SQLite
  3.40 (only tests that serialize a store image may fail there); then the two node checks.
- Before any push: the checks of `plans/progress/money-gaps.md`, step 2a: the word scan of every tracked file and path
  against main ("new hits: 0"), the diff scan in mistake 9, the added lines' shapes (no em dash, site address or real
  id), and `REMITWATCH_PRIVATE_WORDS=<private word list> python3 -m pytest -q tests/test_docs.py`.
- Each unit on its own `wip/<unit>` branch and worktree, its state in `plans/progress/<unit>.md`, failing tests first on
  both store kinds, a break check, an independent check, a mend for every blocking finding, then merge.

### Hotfix of 2 Dec, after the second release: the independent checks' mends and the owner's two decisions (read this first)

On top of the second release (all four environments and the node checks pass; world3's gold check unchanged: Work now
2,757 items, $298,955; 86 of the 723 wrong items still listed; no right item lost beyond the second release's 68):
- Guard DE's mend: an EMA-only denial day never cuts a code the multiple-procedure rule never reduces; an unpriced line
  keeps its place in the day's ranking (the day is not sized as if it were not there).
- Guard ML's mend: the run's precision guard holds (no item already paid after its denial is listed); one claim-file line
  of several units is not several lesions.
- Guard JLM's mend: the enrollment relabel keeps whole-claim denials followed from run to run; can't check never turns an
  expired item back into a listed one; a one-off underpayment a person worked is never folded into the owner's item.
- The owner's decisions (2 Dec): no dollar floor (push 2 decision 9 stands): the default floor for nothing at stake is
  none; only a line charged $0 that no rate prices, and 99024 (the post-op visit no payer pays), are accepted as nothing
  at stake; the owner can still set a floor on the Write-off policy page. A second payer's limit not confirmed in its
  manual is counted from the date of service (guard JLM's C22, kept as built: 20 items, $283 on world3, now expired).

Next, in order (the usage window ran short; each resumes from its saved steps):
1. Guard JLM's three remaining findings (workflow jlm-followups, run wf_d3906b5f-188, branch wip/jlm-follow): the
   settlement rules must decide before the can't-check, filed-late and nothing-at-stake rules (a settled item can show on a
   list today); a whole claim-level item closed when only one of its codes was paid as global; a downcode retired by the
   wrong id.
2. The charge chain design (workflow charge-chain-design, run wf_e3b36a0c-11f: the code map and the real-data map are done),
   then its build.
3. The insurer map units 2 to 9 (run wf_05c5a441-d42), then the catch-up review fixes (run wf_bbd6c6f2-36d).

### Released 2026-12-02, second release: the trace, the A/R note reader and the last already-worked patterns

The owner (2 Dec): the billers' list holds only what still needs work; worked once is never done; the 837 is part of the
algorithm, not an afterthought; the biller tests the list on 2 Dec.

In this release (all on `wip/integ`, each unit failing tests first on both store kinds, an independent checker, a mend for
its blocking findings, its record in `plans/progress/`):
- The trace (`remitwatch/hindsight.py`, guard-S): before an item is listed, everything on file for its claim since its
  evidence (835s and 837s to any payer, EMA postings, status and actions, A/R notes, worked marks, patient payments) is
  read and shown on the item. Activity holds an item only until the payer answers it, never past two weeks before its
  deadline; a denied rest of a part payment is an item of its own; a person's To do is never overridden; every item listed
  but already handled is recorded with the evidence that showed it (weekly email section, the bundle's misses.json).
  It is the last fallback under every named rule (a named rule, like the second payer's bill, decides first).
- The A/R note reader (`remitwatch/note_reader.py`): each billing note is read once by Claude Haiku into fixed facts
  (what was done, when, any wait); the rules decide; the keyword reader stands when there is no key or the reading is off
  (`REMITWATCH_AR_NOTES_PER_RUN=0`). Names (each half of a hyphenated surname, without accents too), record and claim
  numbers, ids and birth dates are removed before a note is sent; dates go as tokens. No transaction is open while notes
  are read; the run's own deadline bounds it on Vercel. A note that says "paid" never closes an item (check rule).
- Each dollar listed once (`remitwatch/once.py`, guard CI): corrections netted, the -59 twin, a visit paid on another
  claim, one item per piece of work (the other waits under it), an EMA line never claimed for more than it can be owed,
  credit balances sized from the 835s.
- What is at stake (`remitwatch/stakes.py`, guard JLM): a part already paid whole, a post-op visit, a timely-filing denial
  filed late, EMA's Ready for Posting, the payer's paper-check posting time before "no answer", and an owner's floor for
  token charges (below).
- Same-day ranking and expected amounts (guard DE): one person's day (member number with the first name, or the whole
  name), each line at its own setting's rate, the day judged by its total; expected amounts from the payer's own rates.
- Money owed that no item lists (guard ML).
- Integration: two serverless report paths now log what they contain (runlog.caught); the serving copy's build is 16.

Measured on world3 (the private copy with every one of the 5,383 837 files read again at READ_VERSION 4, as the live
server holds them; the gold check on the billers' list, the owner's 77600 rule applied): Work now 4,454 items
($1,815,047) to 2,757 ($299,291); release 1 on the same copy: 2,951 ($326,577). Of the 723 items the reviewers judged
wrong, 637 left (577 in release 1); 86 are still listed. Of the reviewers' real items, 266 stay; 68 left: release 1's 60
by design, 6 folded into the day's top line (still listed under that item), 1 held by the paper-check wait (back on its
day), 1 second-payer item ($15) now expired: its window counts from another answer now: check it. 21 amounts the
reviewers corrected are now right (4 in release 1).

The owner's steps after this release:
1. The token-charge floor (guard JLM): a line charged under $5 that no rate prices is accepted, with its reason, as
   nothing at stake. It is a default the owner must confirm (push 2 decision 9 said no dollar floor): Write-off policy
   page, "Nothing at stake" floor; $0 turns it off.
2. The note reader reads only where ANTHROPIC_API_KEY is set (the server); `REMITWATCH_AR_NOTES_PER_RUN=0` turns it off.
3. Owner questions: the trace's (ten CO-96 rests on paid lines past their windows, $480: lost or the payer's price?;
   should a denial closed by EMA's closure or "Paid on this line" list its denied rest?; the wording when the first payer
   answers again on an item held on the next payer's bill); guard CI's posting-gap credits on Work now (posting work).

Not in this release, in order:
1. The charge chain (the 837 in the whole equation): one reconciled record per charge from the 837, the 835, the
   Production postings and the A/R that every paid or still-to-work decision reads. The code map is done (the 837's
   REF*6R line join is never used; "paid" is worked out in eight places); the design runs in workflow wf_e3b36a0c-11f
   (files under the session's private `chain/`), then the build.
2. The insurer map, units 2 to 9 (`wip/insurer-map2` at unit 3b, `wip/insurer-837` with the 837 at READ_VERSION 5 at unit
   2b; workflow wf_05c5a441-d42 stopped at the usage limit).
3. The catch-up review fixes (`wip/rv-AB` and `wip/rv-CD` started; workflow catch-up-2, run wf_bbd6c6f2-36d).
4. Any blocking finding the independent checks of guards DE, ML and JLM report after this release (their mends merge next).

### Released 2026-12-02: the already-worked guard, first part (read this first)

The owner (1 and 2 Dec): "I don't want a single claim to be 'already worked' when somebody checks." "Leave items saying
they need to be worked only if they actually need to be worked." "If a payer denied something, it got worked, and the
payer denied it again, it still needs to be worked." "No money left on the table." Usage is short this week: work lean.

In this release (merged on `wip/integ`, local branches under the session's `fx/`; each unit failing tests first, both
store kinds, an independent checker, a mend for every blocking finding, its own progress file in `plans/progress/`):
- member-core: a member id with and without a plan prefix is one person when the name agrees (the practice manager's item).
- owner-work: contract questions (CONTRACT_RATE_GAP, MA_BELOW_MEDICARE, the routine-rate patterns, EMA_DENIAL_AS_CONTRACTUAL,
  FEE_SKIM) leave the billers' list and totals for one line "For the owner".
- recovery-rates: the ranking rate comes from the payer's own answers for the code (835s and EMA), with whose count it is.
- guard-F: "Already worked or paid?" on every item: the person's decision, off everyone's list at once; the Results tab's
  "Listed by mistake" panel groups the reports by pattern with the similar items still listed.
- code-policy: the owner's rule for a code from every payer. Not active until the owner makes it (below).
- guard-A (`remitwatch/settled.py`): a person's work on file waits for the payer's answer to it (an A/R note, an EMA
  appeal action, a rebill to any payer); a staff write-off posted in EMA after the answer goes to the owner's "Written off
  by staff" list; charges EMA removed; lines a corrected claim dropped or recoded; work whose windows all closed expires;
  the patient's side (paid by the patient, applied to the deductible, rule 8).
- guard-B: what EMA posted, judged claim by claim (PLB, fees, backed-out postings); payments found on another claim.
- tests/test_worked_again.py: worked once is never done (a new denial after the work brings the item back at once).

Measured on the private copy (main's run of 2026-11-24, with the owner's rule for 77600 made as the owner would, the
owner's work on the owner's line): the billers' Work now 4,454 items ($1,815,047) to 2,969 ($328,193). Of the 723 items
the reviewers judged wrong, 575 left; 148 are still listed (the units not yet built, below). Of the reviewers' real items,
274 stay; 63 left, each by design: 32 by the owner's 77600 rule, 20 to the owner's line, 10 to "Written off by staff"
(the owner's switch), 1 shown paid (its review was wrong). 5 joined ($122, three of them rule 8 "bill the patient").

The owner's steps after the release (the server's site, where the billers work):
1. The 77600 rule: Write-off policy, box "Codes not pursued from any payer": type 77600 and the reason, press "See what
   it lets go" (450 items, $196,155 on the copy), type the count back, press "Stop pursuing code 77600", the owner's
   password. Undo: "Pursue it again" there, or "Show again" in the Hidden list.
2. Two switches on the Write-off policy page, both on by default: staff_writeoffs (a write-off a person posted in EMA
   after the payer's answer takes the item off the billers' list, onto the owner's counted list) and patient_paid_settles
   (a patient's payment of the whole charge settles a payer's denial or missing answer).
3. Owner questions with defaults built (the session's private `eit/w2_early_clusters.json` has each with its evidence):
   codes a payer has paid 0 of 20 or more times stay listed, ranked last (decision 4); enrollment denials and G2211 items
   to the owner's list (not built yet); token charges under $5 (not built yet); late first claims closed as lost (not built
   yet); the contract facts (Ambetter HMO capitation and its 50% cut with modifier 25, Anthem MA corrected claims after 120
   days, 29580 with 36471, Medicaid above the copay as second payer).

Not in this release, in order (each with its spec in the session's workflow scripts and private cluster files):
1. The trace of every item (`wip/guard-S`, workflow wf_0c65ccef-2e1): before an item is listed as needing work the app
   checks everything on file for its claim; anything worked or settled waits visibly or closes with proof; the trace is
   shown on the item; every miss is recorded with why. Then run it over the whole list and fix each kind of miss at its
   detection rule.
2. Money owed with no item: the A17 auditor counts about $68k of 2026 services ($32k denied, $25k never answered, $11k
   short) that no item lists. Check a sample by hand, turn each real gap into a rule.
3. The deferred guard units: C (takebacks in a correction, one claim item per bill, the -59 twin), D (same-day ranking),
   E (amounts), and wave 2a's I (each dollar once), J (nothing at stake, late filing, enrollment), L (coding read right),
   M (answers missed), plus owner-work 2 (G2211 and enrollment to the owner's list).
4. The insurer map (`wip/insurer-map`, unit 1 of 9 done), then waves of review on the new list until a pass finds nothing.

### Running now (2026-12-01 01:30 UTC, session on `claude/epic-davinci-imb6tj`): every Work now item on trial

**State at 2026-12-01 12:40 UTC (read this first; the blocks below it are the history of the morning).**

Wave 1 is final: the top 600 Work now items by value, each argued wrong first, 331 with a blind second opinion. 456 are
wrong ($1.09M of the $1.18M they carry), 102 right, 22 right with the wrong amount, 20 unsure. Fifteen cause clusters, each
with its code path and a test that fails today, are in the session's private `eit/w1_causes.txt`:
K1 commercial contract fee read as money owed (58 items, $680k); K2 Medicare Advantage paid a fixed share of Medicare
(113, $268k); K3 the payer's rate taken from another product or clinician tier (3); K4 Anthem 77600 with surface
radiation (178); K5 VA 77600 ranked by other payers' rates (33); K6 Medicare reopening kept for judgment denials (8,
$30k); K7 a person's work not read as done (16); K8 REMIT_NOT_POSTED when EMA posted the money (18); K9 paid elsewhere
(8); K10 takebacks that are part of a correction (5); K11 patient responsibility read as a payer denial (7); K12 a second
procedure rightly paid at half (6); K13 every procedure of the day cut, money on the wrong line (11, amount off); K14 the
wrong yardstick for the amount (11, amount off); K15 not owed or listed twice (3).

Wave 2a (600 items drawn across every item kind and payer, breadth first): first opinions done, 295 wrong (already worked
87, not owed 61, patient share 40, expired 26, already paid 26, duplicate 16, correctly paid 15, other 24), 236 right, 35
amount off, 34 unsure. Second opinions and its causes agent run in wf_e8fc73ff-f6e; an early clustering of the first
opinions runs in wf_9ad383a8-e02 so the next fixes can start sooner.

Fix units (each a local branch and worktree under the session's `fx/`, from 52cf5eb unless named; failing tests first,
both store kinds, an independent checker, a mend when the checker finds a blocking problem; none pushed):
| branch | covers | state |
|---|---|---|
| wip/member-core | K12's member id with and without the plan prefix, everywhere "same patient" is decided | done and checked, 3b71a87; 108 tests pass in the four environments |
| wip/owner-work | K1, K2: contract questions leave the billers' list for the owner's line | mend running (wf_e491e172-3fd) |
| wip/recovery-rates | K5: the ranking rate from the payer's own answers (835 and EMA) | fixer running (wf_e782cb4b-56e) |
| wip/code-policy | the owner's rule of 1 Dec: 77600 is not pursued (K4, K5) | fixer running (wf_ec5f412e-b82) |
| wip/insurer-map | K3 and the partner's ask: products, fees per product, tier, office and year, network gaps | build unit 1 of 9 (wf_b73c3d7b-fbf) |
| wip/guard-A | K6, K7, K11: a person's work on file, the patient side, the Medicare reopening (states.py) | fixer running (wf_8ca27f15-32d) |
| wip/guard-B | K8, K9: what EMA posted, payment found elsewhere (ema_checks.py) | fixer running (wf_8ca27f15-32d) |
| wip/guard-C | K10, K15, the -59 twin: takebacks netted, one claim item per bill | fixer running (wf_8ca27f15-32d) |
| wip/guard-D (from wip/member-core) | K12, K13: the day judged by its total, the top procedure's missing half on its own line | fixer running (wf_b74c04fa-fe3) |
| wip/guard-E | K14: expected amounts (reversals, Medicare net of the supplement, second procedures, deduplicated lines) | fixer running (wf_b74c04fa-fe3) |
| wip/guard-F | one click on any item: "Already worked or paid?", closes it as the person's decision, feeds a patterns report | builder running (wf_7b27321e-265) |

The measure every unit runs (private, in the session's `eit/`): copy `run/world.sqlite` and `run/ema_ledger.sqlite`
(main's run of 2026-11-24, Work now 4,454 items), run one cycle of the branch with `plans/tools/world/cycle_run.py`, then
`python3 -I -B eit/gold_check.py run/world.sqlite <copy> 2026-11-24`. It checks the reviewers' verdicts (`eit/gold.json`):
every wrong item of the unit's clusters leaves Work now, an amount-off item carries the reviewer's amount, and no item the
review judged right leaves. That file grows with every wave; it is the regression set for real data (finding ids and
verdicts only, never in the repository).

Next, in order: merge the units as they pass (member-core, owner-work, recovery-rates, code-policy, guard A to F, then
the insurer map's units); the four environments on the merged tree; one cycle on the private copy with the gold check;
the new Work now list goes back on trial (waves 3 and on, `eit/wave3_order.txt` plus whatever the fixes leave) until a
pass finds nothing wrong; then release, with a RELEASE_ACCEPTANCES entry for each rule change whose vanished items the
self-check would otherwise keep (member-core leaves 3 such UNDERPAID items, $790.70). Then the paused catch-up review
(below) and the trial snapshot.

**Why.** The owner's practice manager found a listed item that was already worked and correctly paid (owner, 12-01: "think
about each and every claim; ask why you are wrong first"). The item: an Anthem Mohs 17311 paid at exactly half, listed as
UNDERPAID_VS_OWN_RATE ($330 short). The same patient had a higher procedure (14021) the same day with the same clinician on
another claim, so half was the payer's correct multiple-procedure share. `_settle_mppr_candidates` (detect.py) left the
14021 out of the day because `patient_keys` needs the member id to match exactly, and Anthem writes it with and without its
3-character plan prefix (880 Anthem patients on the private copy carry both forms). Raw member-id comparisons also sit in
detect.py (the 837 member lookups near 6460, 6474, 8906, the paid-before query near 4369), states.py (near 3062) and
story.py (near 1912). Comparing past the prefix in `patient_keys` alone removes 4 items ($904), the named one among them.

**A correction to the catch-up's earlier figures.** The C2 "in scope" headline counted only the unit-judged items of 2026
services. On the whole Work now list (4,397 items, $1.81M, all years, the list the billers work), both auditors call 1,912
correct; 695 are items the auditors cannot judge by unit; 546 they call already paid, of which 464 are
SECONDARY_NOT_BILLED. That last group is mostly the auditors' blind spot: for 743 of the 766 listed SNB items EMA shows
only the primary's posting (no second payer, patient or write-off), so the item stands; 16 show a second payer's payment or
a write-off. A16 also called the manager's item CORRECT (A17 said not short). Agreement of the auditors is not proof.

**Now running:** workflow wf_3e1d067b-40c, "every item on trial", wave 1 (top 600 by value of 4,454 Work now items; main's
code run on a private copy of world2, the full 837 history, at 2026-11-24). A private evidence pack per item (835s of the
bill, the same person's claims within 7 days by name and member id past the prefix, 837 sends, EMA postings and line
status, the A/R status and note kind, the payer's rate within the item's product, plan, clinician tier, setting and year);
reviewers argue each item wrong first, blind second opinions, then the causes grouped and traced to rules. Then: fix each
cause for all items with failing tests; waves for the other 3,854 items.

**Wave 1 so far (2026-12-01 02:40 UTC, first opinions on 240 of the top 600; second opinions and the causes agent pending).**
Private outputs: the evidence packs in the session's `eit/packs` (4,454, privacy scan clean: the only "name" hits were a
5-letter procedure code that equals a stored name word), the verdicts in the workflow journal wf_d87e0630-602.
Causes seen so far, each to be fixed for every item with failing tests (units in flight in brackets):
1. **Contract questions ranked as billers' work** [wip/owner-work]. CONTRACT_RATE_GAP, MA_BELOW_MEDICARE (and the other
   'contract' signals, FEE_SKIM) keep their full dollars as value (selfcheck.expected_value: "a contract question: ranked
   by its full dollars") and are not in OWNER_SIGNALS (desk.js) / PATTERN_SIGNALS (detect.py), so they rank among claims:
   444 items, $972,581 = 54% of Work now's dollars, 24 of the first 25 rows. Reviewers: each payer pays its contracted
   fee on 97 to 99% of lines; 141 of 147 such items reviewed are correctly paid.
2. **Recovery rates miss EMA's history** [next]. selfcheck.recovery_rates reads only the 835 archive. VA Community Care's
   77600 denials come through EMA (3 of 232 answered lines paid), so the payer x code level has no cases and the item
   falls back to the reason level across payers (83%): 29 of 30 EMA_DENIED items reviewed. Owner decision 4 (26 Nov) keeps
   such codes pursued: keep them listed, rank them by the payer's own rate, group them as one question per payer and code.
3. **Medicare reopening keeps judgment denials as work** [next]. 8 high-dollar DENIED_MEDICAL_NECESSITY items (skin
   substitutes, Q4316; payments reversed about a year later and re-denied CO-50) are past the redetermination window and
   stay in Work now only on a clerical-error reopening clock, which is no remedy for a medical-necessity denial. Owner,
   28 Nov: skin substitutes are flagged separately ("We aren't going to get those back"); check the switch's default.
4. **Takebacks**: 5 of 5 reviewed wrong (a reversal with a repayment under the same payer claim number, a corrected claim,
   EMA already netted).
5. **Member id with and without Anthem's plan prefix** [wip/member-core].
6. Already worked per the A/R (appeal noted, records sent, follow-up date) but listed as Work now; REMIT_NOT_POSTED where EMA
   voided or reversed the posting. NO_ANSWER holds up best (16 of 22 right).
Corrected pitch figures (Work now without the owner's contract items, before the review's other corrections): 4,006 items,
$841,286; $1,000 and up: 37 items, $355,293; expired unworked about $1,900 a business day over 90 days.

**Waves 1 and 2a so far (2026-12-01 05:50 UTC, first opinions on 680 items; second opinions and causes running).**
Contract items: 162 of 177 correctly paid (the product's contracted fee). Claim items: 503 reviewed: 107 right, 18 right
with the amount off, 346 wrong, 32 unsure. Wrong by cause: not owed 219, already worked 51, already paid 21, expired 19,
patient share 18, duplicate 9. By kind (real share): CODE_CHANGED 0 of 161, EMA_DENIED 7 of 53, DENIED_OTHER 2 of 26,
DENIED_NONCOVERED 2 of 18, EMA_DENIAL_AS_CONTRACTUAL 0 of 11, DENIED_TIMELY_FILING 0 of 6, TAKEBACK 0 of 5; holding up:
PROCEDURE_BUNDLED 23 of 27, CREDIT_BALANCE 12 of 13, NO_ANSWER 22 of 33.
Patterns to encode as rules (the already-worked guard, task 83), with what proves each:
- P1. A payer's standing refusal of a code (Anthem bundles 77600 into 77436/77437, CO-97 N19 or CO-45 at $0 allowed; VA
  Community Care paid 3 of 232 answered 77600 lines; EMA wrote them off, Resolved): about 220 items. Owner decision 4 (26
  Nov) keeps such codes pursued: one question per payer and code for the owner (with the payer's answers as proof), not an
  item per claim on the billers' list.
- P2. EMA settled it: the line Resolved with balance $0 and an adjustment, a patient transfer (pat_adj) or a payment posted;
  an adjustment posted later than the remittance is a person's decision (worked_how posting, written_off_later): Done with the
  posting as proof; a write-off on the posting day is the posting rule, counted under "given up without a decision".
- P3. Drug lines billed at a nominal charge ($0.01 a unit) or items with nothing at stake: never Work now.
- P4. Patient share already moved to the patient (PR group, pat_adj posted, balance 0): done; else rule 8 (bill the patient).
- P5. CO-29 timely filing where the first 837 to that payer went out after its limit: correct and final, let go with reason.
- P6. EMA_DENIAL_AS_CONTRACTUAL with no window left or whose lines are under another listed item: not Work now.
- P7 contract questions, P8 recovery rates, P9 member ids, P10 the Medicare reopening for judgment denials and skin
  substitutes, P11 takebacks with a repayment, a corrected claim or EMA's netting: see above.

**Paused by the 5-hour usage limit (11-30 23:05 to 12-01 00:20), to resume after the trial's fixes:**
- the catch-up review (wf_c424a5d9-a72): areas A to F reported 41 findings with failing tests (private files
  `c3/findings_<area>.md`, the reviewers' tests in their worktrees); areas G (people, UI, routes) and H (privacy) and every
  skeptic were stopped. Nothing from it is verified yet.
- its fixers (wip/rv-A, B, E, F, local worktrees only, partial and uncommitted work): to be redone or finished.
- the fetch of the 5,383 837 files for the reread world (1,786 stored) and the trial-snapshot measurement.

Done in the catch-up: the four environments on 1d958e5 (green: three with 0 failures, 3.11.1 only the serialize failures;
node 79/143), the private-word docs test, and three identical real-data cycles of 1d958e5 (gate 4 holds).

This branch holds these notes and a merge of main (6851169); fast-forward to it on resume.

### The owner's rule of 1 Dec: 77600 is not pursued

The owner (12-01): "Just ignore all the 77600s. We are not supposed to chase any of those. That's a new rule." Code 77600
is never pursued from any payer: on the private copy 438 Work now items ($199,976) across 11 payer groups, plus 21
claim-level items whose claim holds a 77600 line among others. Being built on `wip/code-policy` (workflow wf_ec5f412e-b82):
a hide rule for every payer that names a code, set by the owner in the app; wholly-77600 items go to Let go with the rule as
their reason, claim-level items drop the 77600 lines' money and stay for the rest, money owed back (credit balances) is never
hidden, a person's later decision is kept, and what it lets go is counted as an owner-approved policy (rule 2), never as
given up without a decision. Until it is released, the existing Hide feature does it one payer at a time (any reason, code
77600). The reason the owner gave names an outside partner: keep that name out of the repository.

### The trial snapshot for the AAD launch (owner, 30 Nov; built after the catch-up release, on its own branch)

The owner presents RemitWatch at AAD in March (twice). Prospects should be able to upload their own files and see what they
are missing, then ask to buy. The owner's words and decisions (30 Nov):
- **A snapshot, not the product.** A prospect uploads their 835s, 837s and EMA's A/R and Production reports for the dates
  they choose (one upload box per kind, each saying exactly what to ask their billers for), sees the analysis, and the files
  are deleted within 24 hours. No worklist actions, no Dropbox, fax, mail or AI. Upload limit 2 GB.
- **Accounts:** email and password, no two-factor. The NPI is checked against the national registry (NPPES), and the
  uploaded files' billing NPI must match it. One trial per NPI; the owner can reset one by hand.
- **A separate trial server** (agreed): its own AWS account with AWS's BAA, so prospects' data never touches the practice's
  server. The same code in a trial mode.
- **Systems** (agreed): EMA practices get the full analysis. Others get an 835-and-837-only mode with an honest box saying
  what it cannot see, and a field naming their system so the next report reader is chosen by demand.
- **Honest and urgent:** what their team already did and what it brought back; what was missed in the uploaded dates,
  split into still recoverable and past its deadline; the blind spots, each with the data that would close it. Dollars per
  business day passing their deadlines, from their own files; at risk in the next 14, 30 and 90 days; breakdowns by size,
  payer, kind and deadline week. Every item with its proof line.
- **No AI in the analysis.** The owner asked whether Claude should analyse a prospect's files; advised against (about $300
  of model reading per year of a practice's files at Opus 5.5's price, a one-million-token window that cannot hold the
  data, and answers that can differ between runs). The rules engine is the only analysis. National tables (every Medicare
  locality from CMS's public files, each state's Medicaid, payers by payer id) are built as code and tested.
- **Agreements:** a click-through BAA at sign-up (agreed). The owner wants to keep prospects' data for benchmarks ("other
  practices estimate $X"). Advised, and pending the owner's answer: delete the files and every patient detail at 24 hours
  as promised, keep only de-identified totals, and say so plainly at sign-up; a healthcare attorney writes the BAA and the
  terms. A clause meant not to be noticed was declined (deceptive, and HIPAA limits a business associate's use anyway).
- **Before AAD:** a beta with 3 to 5 outside practices (other states, ideally another system), their billers checking the
  results, in January and February.

### Start here (2026-11-30, session on `claude/ecstatic-fermi-orfcgo`)

**Released 2026-11-30: the Medicare rule** (its block below; the unit's record is `plans/progress/medicare-window.md`).
Next, in order: the third, lighter check of the Medicare rule that was stopped to save usage (the progress file's last list
says what it covers); the owner's open questions in the progress file's "Not changed" lists (a rebill to an appealable
payer can put two items for one service on the bulk list; the drawer's "bill the patient only where allowed" on a Medicaid
crossover, where a dual-eligible patient is never billed); then decision 3 below and the paused units.

State: the code that runs is the Medicare rule's release (the merge of `wip/medicare-window`; main carries it with this
handoff on top). Four environments passed on f98a0fd: python3 2,025 + 2,292 + 1,715 passed in three shards, the newest
libraries 2,027 + 2,292 + 1,740, Python 3.12 the same, Python 3.11.1 only the tests that make a store image (no
Connection.serialize in that build; Vercel has it); the node checks pass (79 and 143 true).
`/api/health` on the server gives the commit it runs. The server's automatic deploy skips a push that changes only
`docs/` and `*.md` files; any other file, `plans/` scripts included, rebuilds it. No unit is in progress:
`wip/medicare-window` is merged (`plans/progress/medicare-window.md` stays its record).

Private paths in these notes: `$S` is the session's own private scratch folder (never in the repository). The private
world (a copy of the real store with EMA's reports, `plans/tools/world/README.md`) is built from the serverless site's
store image in Dropbox. The billers work on the server, whose store (and every person's action) is on the server's disk:
the private world does not hold their work, and no session here has a route to the server's store or its backups. Ask the
owner for one before measuring anything that depends on people's actions.

**Latest (30 Nov, evening): the Rates tab is live (b0499ff)**, the owner's request to see what each insurer actually
pays per code and plan, with insurer plus patient against allowed. Its block below ("Released 2026-11-30: the Rates
tab") has the state, the test results and the owner's likely next
asks (payer groups, CSV, a contract fee schedule upload to compare allowed against the contract).

The owner's decisions of 29 Nov evening, in the order to build them:

1. **Released 2026-11-30** (the block below): "RemitWatch hasn't saved us any money because nothing has been worked on
   the platform yet." What RemitWatch claims as its own (Recovered, the Results top line, the return, Today, the weekly
   email) is money paid after a person's work in RemitWatch, inside the payer's answer time (results' bucket a). Money
   that came back after a flag with no such work stays visible, never as RemitWatch's. On the private copy: $2,021.29 came
   back after a flag on 24 items, none of it after work in RemitWatch; Recovered $0.
2. **Medicare rule (states C60): "Yes."** A claim Medicare denied, then rebilled to Medicaid (or another payer) as the
   payer that pays first, stays open while Medicare's own appeal window is open, even after the other payer answered and
   its window closed. C60 (states._follow, near line 4000: `other or (lastw and today > lastw)`) closes it today. Keep
   C60's shortcut for a first payer whose denial says it is the wrong payer (the hospice case of
   tests/test_states.py::test_rebilled_to_the_right_payer_whose_denial_window_closed_is_expired, where the first payer
   is a Medicare Advantage plan), not for a denial by traditional Medicare (payer_kind "medicare") that still stands. The
   two wrong-payer code lists differ (states.OTHER_PAYER_CARCS has B9; archive_rules.WRONG_PAYER_CARCS has 24, 32 and
   33): use one list for this rule, the union, and say so in a test. The state's words and next step then point to
   Medicare's appeal. The owner's "Yes" answered: "Should the app keep claims like these open while Medicare's window is
   open?" Ask before widening it to Medicare Advantage or other payers. Status (30 Nov): built on `wip/medicare-window`
   (f98a0fd; its progress file has the design, the tests and the private copy's before and after), reviewed twice,
   fixed and released on 30 Nov (its Released block below). On the private copy the four items are Medicare's own crossovers to Indiana Medicaid (Medicare's remittance
   names the crossover), which Medicaid denied for its own reason: nobody rebilled them, though the old words said
   "Rebilled to". 4 expired items reopen ($325.44) and 5 open ones ($36,419.17, two of them over $15,000 each)
   move from "work Anthem's answer" to Medicare's own reopening or appeal.
3. **"I'm not worried about the small bug."** The loss dated in a week still to come (`plans/progress/lost-ahead.md`)
   is low priority. Its older findings (the weekly report and the due alert list an item the rules closed as still
   appealable, rv-readers-5/6/8) are small and can wait too.

Then: `wip/ui-signin` (the branded sign-in page, paused: it needs finishing and two security reviews; every other UI unit
is merged and live), and the ModMed sandbox test of visit notes (later).

The private word list for `tests/test_docs.py::test_private_words_stay_out_of_the_repository` (REMITWATCH_PRIVATE_WORDS)
lives only in the session that built it (`$S/docs_private/all_words.txt`: practice names, staff names, the Site ID, the tax
ID, the live addresses). A new session without it sees that test skip; rebuild it from the store and the EMA reports
(practice and clinician names, payee tax IDs from the 835s) or ask the owner where a private copy is kept. Run it on its
own, never through `plans/tools/shard.sh` or `four_envs.sh` (they unset every REMITWATCH_ variable, so the test skips
there): `REMITWATCH_PRIVATE_WORDS=<the list> python3 -m pytest -q tests/test_docs.py tests/test_style.py`.

The four environments: `plans/tools/four_envs.sh <tree> <tag>` with `PY_NEWEST`, `PY312` and `PY311` naming the three
interpreters. Build them with `uv venv -p <python> <dir>` and `uv pip install -p <dir>/bin/python -r
requirements-dev.txt` (Python 3.12 with SQLite 3.45: `/usr/bin/python3.12`; Python 3.11.1 with SQLite 3.40.0: `uv python
install 3.11.1`). A full python3 run takes about 15 minutes in three shards and about 3 GB of temporary space.

### Released 2026-11-30: the Rates tab (owner's request: what each insurer actually pays per code) — live at b0499ff

State: on main and live on both sites (/api/health showed b0499ff on both). Commits 3a5280b, ad6cd65, b0499ff (code),
bd724aa (this note's first version).

- remitwatch/ratebook.py builds `rate_book` and `rate_book_recon` with the provider tables (activity.refresh; activity.stale
  is true while the rate book is behind, so the first run after a deploy rebuilds both). Both tables are in the dashboard's
  copy (SERVING_BUILD 14). Route `/api/ratebook` (the older `/api/rates` is the Payers & rates page's; do not reuse it).
  Page: static/rates.js, sidebar under Insights; its look is in rw.css (.rb-*), no inline styles (test_style caps them).
- Per code, payer name and plan type (the claim's filing indicator): allowed per unit, collected per unit (insurer's
  payment plus every PR adjustment, i.e. deductible, coinsurance, copay), this year's median allowed and its share of
  Medicare Part B's, and the gap between allowed and collected by reason: CARC 253/144 ("law"), other named reductions,
  or none given (red). Lines paid above allowed are not counted as short.
- Left out of the rates (VERSION 2), each counted in a reconciliation bucket: second payer / reversed / denied, paid
  nothing, no allowed amount, fewer than 3 lines per code+payer+plan, and reduced-share lines: modifiers 50-56, 62, 73,
  74, 78, 80-82, AS, or any line carrying CARC 59 (the payer's own multiple-procedure cut, with or without a modifier).
  The build raises (and saves nothing) unless the buckets add up to the store's lines and paid cents.
- tests/test_ratebook.py: both store kinds, route + auth, dashboard copy, empty copy, reconciliation, the reduced-share
  rules (break-and-restore done for collected = paid + PR, the recon sum and the CARC 59 rule).
- Tests run before the push: the touched suites (ratebook, activity, docs, style, cloud) passed on python3, the newest
  libraries and 3.12/SQLite 3.45; on 3.11.1 only the allowed missing-serialize failures. Docs with the private words
  passed. Node checks 79/143 true. The full four-environment run (tag `rates`, started on
  3a5280b, finished after the push): python3, newest libraries and 3.12 with 0 failures; 3.11.1 only the missing-serialize
  failures plus tests/test_aws.py::test_setup_on_a_server_checks_what_a_server_needs, which passes on its own there and
  on 09ff52b (order-dependent in a shard, not this change). Node checks 79/143 true. b0499ff (the reduced-share rule) was
  checked with the touched suites only; a rerun of `four_envs.sh <tree> rates2` on main is still worth doing.
- Findings on the live store copy (24 Nov image, payments to 27 Nov), told to the owner: insurer + patient equals allowed
  (or the remittance names why) on nearly every line; only about 1,600 lines / about $12,000 came up short with no reason,
  mostly small supplemental plans, one of which sends remittances with its payer name left as a placeholder. The money
  is in the allowed amount itself: the largest commercial PPO allows about half of Medicare Part B for the most common
  visit code. Comparing allowed with the contract needs the contract fee schedules, which the store does not have.
- Owner's published page (private claude.ai artifact, not in the repo): same figures as the tab; rebuilt from the live
  store copy in the session's scratchpad (rates/page/). It goes stale; the tab does not.
- Open ideas the owner may ask for: merge payer name variants into groups, a CSV download, upload a contract fee schedule
  to compare allowed against the contract (that is what finds the real underpayment), owner-only gate if billers should
  not see rates (today any signed-in user sees the tab).

### Released 2026-11-30: a Medicare denial another payer answered stays open while Medicare's window is open (session on `claude/ecstatic-fermi-orfcgo`)

- The owner's decision 2 of 29 Nov: "Yes". When traditional Medicare (a Medicare contractor or Railroad Medicare; never
  Medicare Advantage, nor a plan that only carries Medicare's filing indicator) denied a line for a reason that names no
  other payer, and another payer answered the claim afterwards (Medicare's own crossover to Medicaid or a supplement, or a
  claim sent to that payer), the item is Work now under its own rule (`medicare_open`) while Medicare's last window is open,
  routed like Medicare's own answer (an appeal, a decision, or the reopening of a clerical error once only that is left), and
  dated by Medicare's window. Once Medicare's window has closed the other payer's answer is worked while its window is open,
  and the item closes on the later of the two days. A Medicare denial whose reason names another payer (one list: CO-22, 24,
  26, 27, 31, 32, 33, 109, 177, 200, B9, B11, and the remark N418) and every other first payer keep the old rule (C60). Ask the
  owner before widening it.
- Holds stand: a decision not to appeal on file, Medicare's own reversal of the line and the archive's likely payment keep
  the old rule; such an item is never reopened for Medicare's appeal nor put on Appeal everything appealable.
- Medicare's crossover is named as Medicare's own act, never "Rebilled to", and is nobody's work: the practice's own work
  (an EMA note of an appeal, a corrected claim sent through the portal, a person's Sent) comes first, and a crossover is no
  day of the scoreboard's Worked column (days an earlier run kept for one are taken out).
- For every payer: the drawer shows the newest data's rule and words when the rule moved since the last analysis; the card and
  the step for another payer's answer carry that payer's own claim number, line, reasons and payment; a window for a
  corrected claim (Kentucky Medicaid takes no appeal) is never called a dispute; the last day saved for an item working a
  payer's answer is that answer's window when later, and an expired item is dated by the day it closed.
- Two reviews (wf_d990aa15-62d: 13 findings; wf_aaf376e3-814: 12), each finding fixed with its test
  (tests/test_medicare_window*.py); a third, lighter check was stopped to save usage (rerun it). Break-and-restore: 45 + 33
  breaks, all caught but one guard no data reaches.
  The unit's file: `plans/progress/medicare-window.md`.
- Private copy (24 Nov store): 9 items move. 5 in Work now go from "work Anthem's answer" (or Pekin's) to Medicare's own
  reopening or appeal ($36,419.17; four, Medicare KY CO-50 crossovers to Anthem, have only the reopening left, closing within
  two weeks of the release: the owner was told on 30 Nov). 4 expired Indiana Medicaid crossovers ($325.44) reopen as "check where it
  stands" (each has the practice's own work on file). The last day changes on 160 items: 15 Work now items read as past are
  workable; 93 expired items are dated by the day they closed, so the scoreboard moves their losses to that week, and 13 of
  them ($2,743.16 at most) move from 2025 into the year's Lost to deadlines.
- Release check (money-1, on the server after its first run with this code; nobody here can reach the server's store):
  `SELECT r.finding_id FROM results_items r JOIN findings f USING (finding_id) WHERE r.expired_on IS NOT NULL AND
  f.work_state IN ('work_now','waiting','cant_check')` should return nothing. An item it returns had its loss recorded under
  the old rule: Results still counts that loss until the lost-ahead unit's step 5 lands (`plans/progress/lost-ahead.md`).
- Open, for the owner: a rebill to an appealable payer lists that payer's own item and the Medicare item, so both can go on
  the bulk list (which should go is the owner's call). Open, for later: EMA's reason postings that repeat an 835 are read as
  answers for every payer; a Kentucky Medicaid answer with no corrected-claim rule leaves no closing day; the drawer's
  "bill the patient only where allowed" on a Medicaid crossover (a dual-eligible patient is never billed for Medicare's cost
  sharing); Medicare's fax channels for WPS J8 and Railroad Medicare; a reopening card for a short payment.

### Released 2026-11-30: Recovered counts only money after work in RemitWatch (session on `claude/ecstatic-fermi-orfcgo`)

- The owner, 29 Nov: "RemitWatch hasn't saved us any money because nothing has been worked on the platform yet." So
  Recovered through RemitWatch (Results' headline and Week by week tile, Today's Recovered, the return on cost and the
  weekly email's first line) is results' bucket (a) and nothing else: money paid after a person's work in RemitWatch (a
  fax, an appeal or claim marked Sent, a call or portal check logged, a bill to the patient or a second payer), inside the
  payer's answer time. Money that came back after the flag with no such work stays visible as "Missed by your systems,
  not worked in time" (b) or "Flagged, not worked in time" (c), never as RemitWatch's. Marking a payment posted is
  bookkeeping, never such work. Money back and the weeks' "after flag" keep their meaning (worked or not).
- Two independent reviews (wf_efd1bcae-da9, wf_d4247f79-d1a) and their fixes: `plans/progress/recovered-worked.md`
  (the rules, the tests: tests/test_recovered_worked.py, test_recovered_review.py, test_recovered_review2.py). The money
  rules a person can hand-check: a reversal takes back the payment it names; money taken back and paid again counts in
  the weaker of the two payments' groups and names the day it was first paid; work after RemitWatch read the payment's
  remittance never brought it; a reprocessing never turns money paid before the work into money the work brought.
- Serverless: a run works the Results figures out when it has more than 45 s left (`cloud.RESULTS_MIN_LEFT_S`), the run
  that analyses included, so a press stays one run; a run without the time leaves them to the chain's last run
  (`cloud.tidy_due` 'results') and its weekly email waits for them. The server works them out in each cycle that analyses.
- Private copy (24 Nov store): $2,021.29 came back after a flag on 24 items, all of it with no work in RemitWatch;
  Recovered $0. The figures take about 5 s and 117 MB.
- Open, for the owner: Week by week has no per-week Recovered column (each week would read $0 until someone works an
  item in RemitWatch). Small and older: the list a Results figure opens is wider than a phone screen (it scrolls sideways).

### Released 2026-11-29: the scoreboard counts the year from Jan 1 (session on `claude/ecstatic-fermi-orfcgo`)

- The owner asked (29 Nov): "Make sure the scoreboard already accounts for what was worked and what was given up this
  year", then "Starting Jan 1. Then it should continue from there". So Results' week by week has a row for every week from
  the week holding Jan 1, 2026 (`results.SCOREBOARD_FROM`), with no reset at a new year and no week dropped. Each week
  shows items worked, money back (and the part after RemitWatch flagged it), lost to deadlines and given up without a
  decision; the "Since Jan 1, 2026" line adds them up (an item once) and every figure opens its list. One definition of
  each column: `results.year_figures`, with `YEAR_BASIS` saying what it counts (docs/OPERATIONS.md, "The Results
  scoreboard"). The top tiles' Lost to deadlines and Given up are the same totals since Jan 1; the write-offs standing
  now with no decision (whenever made, the self-check's reading) moved to a cross-check line under the Given up tile.
- Weeks before RemitWatch's first run are worked out from the files each time they are read; a week is frozen with its
  year columns when it ends. Worked is an undercount by design: it reads the store's own evidence (EMA's worked dates and
  A/R notes, kept per item in `findings.work_days`, the app's marks, faxes sent). A call nobody recorded is not counted.
- The review's y-1 to y-10 are fixed except y-7 (the week table on a phone scrolls sideways; `plans/progress/scoreboard-year.md`).
- Private run of the release on the real store: no item moved, no decision row added, every state total unchanged.
- Known, open: an item the rules close early (states C60: rebilled to another payer whose window closed) while its
  own date is still ahead has its loss dated by that own date, so a week still to come can show it. Totals are right.
  A first fix was reverted after review (it moved losses between weeks); the findings, three older problems the
  reviews found and the design for the real fix are in `plans/progress/lost-ahead.md`.

### Released 2026-11-29: skin substitutes stay workable, with a label (session on `claude/ecstatic-fermi-orfcgo`)

- The owner's decisions: on 28 Nov, "Skin subs should be flagged separately. We aren't going to get those back."; on 29 Nov,
  "Skin subs should be able to be worked if they are within the claim window, but they should have a label attached to
  clearly indicate it's a skin sub case." So the release is: (1) the 28 Nov policy (`wip/skin-subs`, reviewed, findings
  s-1 to s-8 and b-1 to b-8 fixed; `plans/progress/skin-subs.md`) is in the code but OFF by default: with no switch on
  file nothing is held, and the owner's switch on the Write-off policy page turns it on (owner's password); (2) every item
  that involves a skin substitute (HCPCS Q4100 to Q4999, A2000 to A2999; application codes 15271 to 15278 and a surgery
  center's C5271 to C5278) carries a "Skin substitute" tag on the Work row, the phone card, the panel, Find a claim,
  Results' and Data's item lists and the CSV (`wip/skin-label`, reviewed, findings r-1 to r-5 and r-7 fixed;
  `plans/progress/skin-label.md`). The tag changes no state, count, figure or ranking; its words follow the work (money
  owed back or to post says so).
- The merge onto main keeps main's one last day (findings.closes_on, states.last_day). Two reviews of the merge (m-1 to
  m-4, o-1 to o-5) found that the Work row's Due cell did not read closes_on, so a row still open under a later window
  could read "Window closed" and drop out of Appeal by fax and bulk Sent and Started; fixed, with the reviewers' tests
  (tests/test_merge_last_day.py, tests/test_merge_skin_rows.py). The DEADLINE alert and the weekly report's due list now
  date a last-chance item by the same last day.
- Left for later: the takebacks list on a phone cuts the tag (r-6); the policy's pages date it to 28 Nov even when the
  owner switches it on later (r-8); C5271 to C5278 are labeled but outside the policy's scope (owner question).
- Vercel's site stopped answering from this container on 2026-11-28 (between about 19:00 and 23:00 UTC its name no longer
  connected). The billers work on the server.

### Was running on 2026-11-28 (history: all of it merged and released since)

The owner asked (2026-11-28): accept the vanished items "in line with the new code"; look into the 33 closures with no
payment named; keep the recovery cap and show money above it; replay the data month by month; route each request to the
payer's accepted channel, easiest first, with the fields prefilled; and say whether the app is usable today.

- ac18813 (pushed to both working branches, NOT yet on main): `selfcheck.RELEASE_ACCEPTANCES` accepts, on each host's first
  run, the vanished items last written by a run that started before 2026-11-27 21:05 UTC (the owner's acceptance, in the
  acceptance history); `Detector._paid_words` names the payment credited to another item of the same service (closure_proof
  33 -> 0 on the private real-data run); Results shows money paid above the amount flagged. Suites: python3 4,313 passed,
  newest libraries 4,340, 3.12 4,340, 3.11.1 only the 217 allowed serialize failures; node checks pass.
- Private run of ac18813 (`$S/tk/final_world3`): 2,260 items accepted ($219,851), none kept; Work now 4,444 ($1.82M).
- Held before main: 131 of the accepted never-answered/rejected items ($20,113) have no answer the new code can see (no EMA
  answer, no 835 after the send) and the new run lists nothing for them. Also 1,557 sent claims ($629,759 billed, 1,237 of
  them VA Community Care) whose answer no source shows are only counted (meta ema:unanswered_unseen), never listed.
- Done since: the gap investigation (wf_620ce5d4-0af, private notes `$S/tk/gap/q1.md`, `q2.md`): 129 of the 131 are
  right to be off the list (EMA shows the payer's answer, or inside the payer's answer time on the waiting view, or billed
  at $0); 2 VA print-batch claims ($260) are on no list (G1). Of the 1,557 unseen, 1,542 are 2023-2024 visits no EMA
  report in the store reaches; the Data tab shows none of it in dollars, the stated reason is wrong, and the archive would
  drop them silently (G2, G3). The payer routes research is done (wf_c3711a72-b66; private `$S/tk/routes/research_raw.json`,
  public facts only). The replay ran all 11 months before a container restart; its analysis is being finished.
- Merged on the integration branch (2026-11-28, 11:50 UTC): `wip/gapfix` (cdd3463, G1 to G8 and the fix round's 14
  findings) and `wip/routes` (8fe6a7e, the payer routes card and the fix round's 21 findings); python3 suite on the merge:
  4,528 passed, 0 failed. Item ids from the private copy in plans/progress and one test comment are now neutral labels.
- Merged on the integration branch (2026-11-28, 15:00 UTC): `wip/replay-fix` (eef678f), `wip/replay-fix-2a` (3ad88c7)
  and `wip/replay-fix-2b` (e625f69), each built, reviewed and fixed, then the Results fix the 2b review routed (1d0c069:
  an item a rule closes as done after its deadline is not counted lost). The merged units' test files: 764 passed.
- Release 1 (logic only) runs on 1d0c069: the suites in four environments and the private run on a copy of the live
  store (final_world3), compared item by item with the store before. Then main, and /api/health on both sites.
- Release 2 (the premium UI) follows: `wip/ui-a` (8c1ed1a), `wip/ui-work` (9178bef), `wip/ui-panel` (bef1bee),
  `wip/ui-pages` (d9ebb9c) and `wip/ui-words` (1a554e6) are built; to save usage they had no review of their own. A trial
  merge in the order ui-panel, ui-pages, ui-work, ui-words resolves its six conflicts keeping both sides (DESIGN.md both
  bullets; rw.css both new sections, ui-work's renumbered 24; desk.js and index.html take the later rewrite, with the
  person's name beside the panel's status; shell.js exports both units' functions; STYLE_ATTRS_MAX at the merged count).
  Then one review of the whole app (a designer and a biller walking it; engineering, privacy and both hosts), one fix
  round, the suites and main. Each unit's progress file lists what it left. The branded sign-in page is paused
  (`wip/ui-signin` a904f25 needs finishing and two security reviews before it merges).
- Visit notes: the owner will not pay for ModMed's practice API for now. Notes come in by hand (the Upload page or the
  item's appeal step); the Release 2 review walks that path on both hosts. A later task checks, in ModMed's sandbox,
  whether EMA's own visit notes come through for test patients. The sandbox values live only in the hosts' settings and
  nothing in the code reads them yet; never put them, the firm's prefix or the sandbox's address in the repository.
- Disk: pytest's own temp folders (/tmp/pytest-of-root) filled the disk once (13 GB from many suites at once). A private
  cleaner removes folders untouched for an hour (a background job stops after two hours; run one pass by hand before
  a long suite); run suites with a private TMPDIR per shard and delete it after.
- The replay audit is done. Its verdicts are private (`$S/tk/replay/replay_finish_result.json`, `verify2_result.json`): no
  automatic closure without proof in any month, no person's decision overwritten; ten code bugs, all routed to the units
  above; the rest expected or the harness's own. Delete the big replay stores once replay-fix-2 merges (keep the JSON).
- Vercel's /api/health answers (commit 330f4b5 at 08:07 UTC). The server's address is not in this session's notes; find
  it before the release check (never write it into the repository).
- Next: merge into the integration worktree in this order: wip/gapfix, wip/routes, wip/replay-fix, wip/replay-fix-2a,
  wip/replay-fix-2b, wip/ui-a; four-env suites, a private real-data run with a hand-trace of moved items, push main, check
  both sites; then the UI units ui-work, ui-panel, ui-pages, ui-words, ui-signin (brief section "The units after ui-a"),
  suites, deploy.

### UI release: what waits after its review (review d-15, 2026-11-28, `wip/ui-release`)

The one review of the UI release (findings d-1 to d-15, e-1 to e-4; `plans/progress/ui-release.md`) fixed every high and
medium. These can wait; none hides money or a person's decision:
- Results: its repeated tiles (This week, Scoreboard and Week by week say the same figures) and its length (review d-12).
- Dates: insights and alerts lines say "paid in 2026-11" and cents in a list; faxes fall back to a UTC time where the
  practice's time zone is not known yet; day() writes the current year (review d-10; the panel's filing date is fixed).
- From the units' own lists: the Progress chart's colors and its move into Results; Data's section tabs and the folded
  checks line; payer fax numbers moving to Settings; Setup grouping beyond ModMed; phones opening on the Summary; analyst
  tables on a phone; the call log's follow-up date and answer rules; a fax that came in leading the panel; "Appeal late
  anyway" on Expired; steps as a stepper and tabs; two-minute kept answers; the four prefetch requests per open; "Log one
  call" per payer group; the portal-first sentence; payer names in display case; the weekly email's 7-day wording; "Who:"
  as a role; the three "Your name" boxes (Policy, Results, Upload); Start skipping someone else's items and a Mine view;
  empty and loading states.

### Before that (updated 2026-11-27, session on `claude/ecstatic-fermi-orfcgo`)

The owner asked (2026-11-27) to stop fanning out agents, finish within the usage limit, and release: merge, fix, test,
push to main, deploy, and prove the logic by hand on August 2026 claims. No unit workflows run any more.

Done on the integration worktree (`$S/tk/wt/integ`, not yet pushed when this was written):
- Batch 2 merged onto 47286fd: fx-hosts, fx-windows, fx-recover (one conflict in detect.py, both sides kept), fx-ema,
  fx-people, fx-passes (fe98814). Every fix-wave test file passes on the merge (881 tests).
- 5706789: the 18 bugs the batch-1 merge review found (wf_ca69ba12-665), each fixed against its ported failing test
  (`tests/test_m1_*.py`, invented data, both store kinds). The commit message lists each one.

- c10f9cf and 330f4b5: two bugs the real-data run and the August 2026 hand test found (a negative line inside a processed
  answer now takes back that service's payment; the content bridge chooses a claim's EMA claim by its patient when several
  share its content). The hand test and what it shows: `plans/final_trace_2026-11-27.md`.

Released 2026-11-27 21:05 UTC: main = 330f4b5, both sites' /api/health show it (Vercel's self-test passes). Suites on
330f4b5: python3 4,306 passed; newest libraries 4,333; Python 3.12/SQLite 3.45 4,333; Python 3.11.1/SQLite 3.40 only
the allowed serialize failures (217, and the many-requests self-test, which fails on serialize too); both node checks
pass; tests/test_docs.py with the private words passes. main was left at the code commit (the plans commits after it
would only restart the server during its first cycle). Owner's step after the deploy: accept the vanished change on the
Data tab (plans/final_trace_2026-11-27.md). Open: the 33 automatic closures with no payment named (self-check
closure_proof, Data tab), the auditor's 79 "already done" August items by class (the trace file), the F2 cap question.

### Integrator's notes on what the units found (2026-11-26 20:45 UTC)
- **privacy-3 is a merge blocker for the hook.** Its verifier refuted it only because nothing runs the self-check at
  fc73dec; with the hook's wiring, closure_proof holds the run in safe mode on a $0 'settled by the payer's answer'
  closure (the verifier's test does exactly this). Before the hook merge is pushed: those closures get proof rows (the
  settling answer, dated, reconciled to the charge) or has_proof accepts them; test on both store kinds.
- **Vercel reads the A/R only, never Production (orchestrator decision, from the hook's real-data runs and hosts-6).**
  On Vercel's own image (722 MB) a pressed analysis fits (first press 218 s here, peak 1,931 MB; the regulation hands the
  analysis on when it must). With the Production summaries in the image (893 MB) no run fits (240 s, peak 2,317 MB with
  a 900 s budget). Billers work on the server site, which reads everything; Vercel's pages say they show the A/R only.
  The integrator checks the hook's 'ar' mode keeps Production out of the serverless image entirely.
- **Checked on wip/hook 8d172ae (21:30 UTC), before its reviews end.** privacy-3: `selfcheck.has_proof` now accepts
  `settled_by` (date, claim, how); `_close_by_answer` is the only writer of that key, so the clause opens nothing else.
  The proof rows CLAUDE.md asks for come in the fix wave (F2). Decision 6: `ema_reports.switch()` is 'ar' on a
  serverless host, so a Production file waits and is never applied; no Production rows reach the Vercel image
  (tests/test_ema_intake.py::test_a_serverless_run_reads_the_ar_and_keeps_production_waiting_until_its_switch_allows).
  At the merge: CLAUDE.md's daily-cycle paragraph still says Vercel's cron calls /api/cron/cycle at 10:17 UTC; the
  hook removed that cron (vercel.json keeps the fax cron only), so the integrator rewrites the paragraph for the press.
  Safe mode listed the 33 new items ($2,279) of a run whose ledger check failed: sent to the fix wave (F6).
- **Private word lists (22:05 UTC).** The repository scan uses `$S/docs_private/all_words.txt` (it holds every entry of
  words.txt, practice_names.txt, tin_candidates.txt and removed_tokens.txt): the tip passes it. Two other files there
  "fail" by design and are not leaks: ema_hosts.txt holds ModMed's public sign-in host (in test_docs's MODMED_PUBLIC)
  and removed_words.txt holds two generic words taken off the list. A17's report of hits in OPERATIONS.md,
  TRIZETTO_REQUEST.md and audit_pass1 came from its checkout before it merged 7ff4387; its branch has no such hit.
- **At the deadlines merge (22:10 UTC).** A17's table has 34 rows that disagree with codes.py; the 28 items the deadlines
  unit fixes cover all 34. One more point from A17 reached no unit: codes.py marks Humana Medicare Advantage's
  corrected-claim rule verified, but the research could not find the tip sheet it cites. After the deadlines merge the
  integrator marks it unverified (or finds the source), with a test, unless the deadlines fix round already did. Also
  (A17 review a17-r1-3, 23:05 UTC): the VA Community Care claims go out under 837 payer id VACCN and every send is named
  as Optum/UnitedHealthcare, so the name rules may give them UHC's windows; check the product's group and windows for
  that payer id against the va_ccn rows of plans/tools/a17/payer_windows.json and fix by the payer id if they differ.
- **The release's re-analysis leaves open items the new rules no longer produce.** On the merged code at 947203b (hook,
  decisions, the merge fixes; one server cycle on a private world copy, 2026-11-27 02:00 UTC, no error, safe mode off,
  detection 245 s at a 1.1 GB peak): 2,255 items, $219,047 (UNDERPAID_VS_OWN_RATE 1,586 / $80,702, NO_ANSWER 364 /
  $93,022, MPPR_EXCESS 108, CLAIM_DENIED_UNPAID 73, REJECTED_PRE_PAYER 72, SECOND_RATE 30, others 22), plus 9 items
  ($5,387) the left-record check warns about. On wip/hook alone it was 1,892 ($203,702); the rise is fix7c's
  plan-level rates. The vanished self-check keeps them listed until a person accepts. The final stage explains them by
  rule (A17 and hand-traces per group) and writes the explanation the owner reads before pressing Accept; none is
  accepted unexplained. The fix wave will move these numbers again: measure on the final merge.
- **Batch 1's builders (2026-11-27 00:50 UTC): what they routed.** F1's three needs and two of its open questions are in
  the brief's F2 section (a part paid as the whole service on another bill; the Medicaid share's size; denials of voided
  claims; one service on a rejected and a denial item; 129 second payers' shares taken back in full, $6,424.85, on no
  item). F3a and F3b need each other's functions: a new section F3c runs after both merge. F3a's page and host needs are
  in F5's and F6's sections (the 837 files read again once on each host: until then F3a's patient, sibling and
  secondary-send rules stay dormant on real data, since every 837 row was read before READ_VERSION 2).
- **For the final stage's auditor (A17) and hand traces.** F3b: a payer's CO-45 posted after the send with the patient
  paying the rest is an answer (a Cigna claim A17 calls never answered). F1: EMA often shows a line settled while the
  835's WO took its payment back (the recoupment was not posted against the line); the new TAKEBACK items surface these
  and A17's unit model calls them paid, so trace them by hand. A17's per-year tiers made 23 Cigna and 3 UMR units newly
  short: hand-check them. 320 of 364 send-day twin bills cannot be proven to be the same patient or another (A17's new
  TWIN_UNPROVEN state).
- **A stray file outside the repository.** F3a left a copy of detect.py (code only, no patient data) at `/detect_keep.py`
  in this container's root; a safety check blocks Claude from deleting a file at the root. Harmless; it goes with the
  container, or a person can delete it.

## 0. Taking over (written 2026-11-25 13:50 UTC; read this first)

**2026-11-26 12:10 UTC: taken over by the session working on `claude/ecstatic-fermi-orfcgo`.** That branch was
fast-forwarded to this branch's tip (4a4ea05) and is the integration branch from now on. The owner answered the four
decisions (section 3b).

The session that wrote this ran out of usage. Everything is pushed. Nothing is on `main` since the release (f601b6c,
2026-11-24 04:22 UTC); both live sites run it.

**The integration branch** `claude/epic-davinci-imb6tj`: push 2 + the release + fixers 1-6, fix837, fix5, fix4 (with the
f773a10 follow-up), fix7a (cycles converge) and fix7b (a bare $0 row is no answer; 26/TC). Tests:
- the full suite passed on f773a10 (2,798);
- fix7a and fix7b were merged after it; their tests and the earlier fixers' pass together (423);
- the full suite has not been run on the tip yet.

Two clock tests fail between 00:00 and about 05:00 UTC on the tip; `wip/fix7d` fixes them.

**Work in progress, pushed as `wip/*` branches** (each agent stopped at the account's 5-hour usage limit; resume by
checking out the branch and continuing from its state below):
1. `wip/fix7d` (b560e0e, on d9366ee): **one practice day for the whole site.**
   - Done: every window, day count and freshness figure now counts from `runtime.practice_today()`, never SQL's
     `date('now')` or the machine's UTC date (commit f76260a). The tests that assumed Eastern or a fixed UTC hour now run
     on the practice's calendar (b560e0e). New test module: tests/test_practice_day.py.
   - Left: `states.facts` dates a person's Sent/Started/packet, appealed_at and a fax's sent_at by the UTC date of the
     moment (use `runtime.practice_date`, with a test on both stores); a few display-only words (features.js
     "Appealed", fax.py "number was changed on").
   - Then run the suite three times: normally, with `REMITWATCH_TZ=Etc/GMT-14` and with `REMITWATCH_TZ=Etc/GMT+12`.
     Those two zones reproduce the US evening window at any hour. Then merge.
2. `wip/hook` (71b6971; it has merged the tip through fix7a): **the hook-in unit**
   (`plans/brief_HOOK_2026-11-24.md`).
   - Done: the hooks of needs_E, needs_G and needs_H on both hosts; the 1 GiB fix; regulation carried over idle Vercel
     runs; self-check facts count only new input; a left_record check.
   - Measured on the real data:
     - three server cycles converge;
     - the five fault injections are each detected, contained or repaired;
     - the fresh-agent drill found the injected bug in about 5 minutes;
     - forced high memory sheds work to level 4 with the alert and the panel;
     - NEAR_CEILING is raised at 76% of the 1,024 MB;
     - the PHI scan of 129 log, manifest and bundle files found nothing.
   - Left, in order:
     1. the ceiling budgets (the image against 1,024 MB, a loud warning in dollars and items);
     2. `api_ops.py` and its include line, the archive routes, data health and the banner;
     3. `ops.js` and its index.html tag;
     4. the CLI commands, and fax calls wrapped as `resilient`;
     5. the README layout and the docs names (tests/test_docs.py);
     6. merge the tip again;
     7. the real-data runs again (world2 server ×2, the image chain plus an idle run, img_ema, the faults, forced
        memory, the PHI scan);
     8. the suites (3.13, 3.12, 3.11.1) and the node checks.
3. `wip/fix7c` (237951e, on d2aa861): **underpayment rules from the hand-check**, unfinished and uncommitted when it
   stopped (committed as WIP).
   - Built: rates keyed by plan (the 835 group number or contract class), the PA/NP tier by the office's state, a
     separate surgical site's schedule, cross-claim procedure ranking, and new-year services paid on the old schedule;
     tests in tests/test_plan_rates.py.
   - Left: finish moving the yardstick loop onto cached arrays, run the tests and the suite, then measure on a private
     copy against the base and hand-check.
   - The bar from the hand-check (`plans/next_fixes_2026-11-24.md`, section 3): the 7 real underpayments come back (4
     Humana MA Mohs and surgery-center repair pairs, 3 UHC MA January lines), and the 23 plan-rate cases stay off.
4. **Auditor A17**: not started (the agent stopped before writing anything). Brief: copy
   `plans/tools/claim_audit_a16.py` to `claim_audit_a17.py`, then add:
   - plan-level rate keys and the office-state PA/NP rule;
   - the separate-site schedule;
   - cross-claim procedure ranking;
   - a payer window table with sources (not a flat 180 days);
   - the never-answered twins and $0-to-patient answers.

   It must agree with the two hand-checked samples (31 underpayments, 76 dropped never-answered claims; their verdicts
   are summarised in `plans/next_fixes_2026-11-24.md` and section 3 below). Keep its 182 self-checks.

**Then, in order** (rewritten 2026-11-26 21:30 UTC; the list written on 11-25 is superseded):
1. Merge the 11-26 units as each finishes its fix round: fix7d, fix7c, decisions, hook, deadlines, then a17's tool
   (`$S/tk/tools/integ_merge.sh <unit>` merges in a dedicated worktree; then the full suite from a frozen worktree of the
   merge commit; push to both branch names). Check `git status` before every merge commit. At the hook merge, the
   integrator's notes at the top of this file list what to check and change (CLAUDE.md's daily-cycle paragraph).
2. The fix wave, `plans/briefs/2026-11-26_fixwave.md`: seven fixers with the functions each owns. F1 (ledger), F3a (the
   837 pass) and F3b (the exports) may start once fix7d is merged, since no other open unit edits their functions; F2,
   F4, F5 and F6 start once decisions, hook and deadlines are merged. Each fixer is a workflow: build, two reviews, one
   fix round. Then F7 (every except block logs).
3. A17 scores the merged code again; then the final stage, `plans/briefs/2026-11-26_final.md`: every claim since
   2026-01-01 scored, at least 30 blind hand-traces per verdict class, 100% agreement on the owner's three failure kinds
   (already worked or paid but listed, owed but not listed, closed wrongly), every disagreement catalogued in
   `plans/final_trace_<date>.md` and fixed with a failing test, the stage run again; the 1,892 vanished items explained by
   rule before the owner presses Accept.
4. The release gates (the four environments and the node checks on a clean checkout, the catch-up harness on a fresh
   live copy, the PHI scan, the docs, the release note), then push to main and check `/api/health` on both sites.

**Rebuilding the private data** (a new session has none of it): see `plans/tools/world/README.md`. The store image is in
the Dropbox state folder, and EMA's four reports are in Dropbox. Build world.sqlite with `world_ingest.py`, and world2
with `build_world2.py`. Score runs with `plans/tools/claim_audit_a16.py` and `plans/tools/a16/`.

**Usage:** this account's 5-hour limit stopped every agent three times in a day with 4 or 5 agents running. Run at most
3 at a time, and push after each milestone.

## 1. Where things are

- **Released 2026-11-24 04:22 UTC**: `main` is `f601b6c` (the live hotfix bundle and both review rounds). The server's
  `/api/health` showed `f601b6c` at 04:25 UTC. Vercel builds main itself; check its first run (10:17 UTC daily) in the state
  folder: `status.json` (no `error`, `memory_mb.peak` under 2,278) and `serving.json` `build` "7" (only the new code writes
  7). The first runs re-analyse once (rules 2.9) and read the six-week catch-up and the 837s; the swing alarm is expected
  to fire high on the catch-up run (about +900 open items, +$217k): acknowledge it once the files are checked.
  **Checked 10:29 UTC**: the run chain read every file (7,736 wanted, 0 remaining, 0 errors), memory peak 2,008 of 2,278 MB
  on the release code, `serving.json` build "7" (data_rev 8), 17,281 findings, image 144 MB gz (the full 837 history,
  158,573 claims 2024-01 to 2026-11). The 835 side of that image equals the private world copy's row for row; a second
  world copy with the full 837 history is in the session's private folder (`world2/world2.sqlite`, built by
  `world2/build_world2.py`) for the final measurements.
- Before the release: both sites ran `main` at `949c4db`. The server's `/api/health` shows the commit it
  runs. Vercel's last run is in the state folder's `status.json` (Dropbox, `/RemitWatch-state`).
- **This branch** (`claude/epic-davinci-imb6tj`) is the integration branch. Its code is the live hotfix bundle:
  main + `hotfix/chaos-r0` (hotfix 2, H1-H11) + `hotfix/swing-alarm` (2b) + `hotfix/deadlines` (2c) +
  `hotfix/supersede-and-heirs` (2d) + I1 (no faxed first-level appeal to CGS, Medicare KY J15: myCGS or mail) + integration
  fixes: the practice's day in three places, a 2d fix (a site whose first runs saved no store is still a first load; a
  refused run keeps the proof), the swing alarm's item-by-item counts (`swing_moves`, guard finding L3-9), and a feed-date
  rule for missing weeks (more than 7 days with no payment from any payer, then newer files: the feed reaches the day before
  the gap). One rules version: `DETECT_RULES = "2.9"`. The merge history keeps the other session's four WIP commits.
- **On main since 2026-11-24** (see above).
- **New data in Dropbox** (`/Trizetto Data`, the folder RemitWatch reads): six weekly folders of remittances (2026-10-12 to
  11-20, with that week's 837s and EMA exports) and six folders of 837s (2024 to September 2026, about 5,400 files). The live
  sites had not read them as of this update. Four `.exe` files and one `.zip` of EMA exports sit in the 10-19 to 10-23
  folder: RemitWatch ignores both (the zip is chaos finding 0e-6, push 2).

## 2. What was verified

- Full suite in the four environments (3.13/SQLite 3.53; newest libraries; 3.12/3.45; 3.11.1/3.40.0) and both node checks,
  on the merged tree before the review fixes: all green except the failures 3.11.1 is allowed (no `Connection.serialize`).
- On a private copy of the live Vercel store (2026-11-23 10:19 UTC image), old code against new: no person's decision
  overwritten; 4,677 open items get later deadlines (calendar months, Medicare +5), none earlier; 13 items ($1,010) that read
  expired are open again; six remittances wrongly hidden by the old supersede rule come back; the release's own re-run
  raises no swing.
- Catch-up on a private copy, new code (the six weeks and about 1,276 of the 837 files): 1,472 new remittances read, 466
  files skipped as exact repeats, feed date 2026-11-20 (one remittance is dated 2026-11-27, in the future: the old code would
  take that as the feed date), 186 items closed as paid ($21,046), 71 left the findings without a payment ($12,981; being
  accounted for, see 4), 1,140 new open items ($206,976). The swing alarm fires (high) on the catch-up, as it should.

- Catch-up hand-trace done (`plans/catchup_trace_2026-11-23.md`): ingest exact, old and new code agree on every shared item,
  184 of 186 closures right, every departure explained except 12 whose primary remittance is missing. It also found that
  the detection logic live today (older than the hotfix) lists the same service more than once, keeps items on payer
  decisions the payer reversed, lists voided claims and services already paid, and never reads the 837s, so 1,986 claims
  sent and never answered ($927k billed, 713 of them VA Community Care) have no item. Those are the next phase's work
  (step 5), with that file as its acceptance cases; the hotfix does not change them.

## 3. Next steps, in order

1. Round-1 review fixes: all merged here (mr-1, mr-2, mr-3, mr-4 in-flight case, mr-5, mr-7, mr-8, mr-9, mr-10, mr-11,
   mr-12), each with failing-first tests (tests/test_feed_and_day.py, tests/test_notes_bodies_cli.py and others).
2. Round 2: all merged here: CH-1, CH-2, CH-3, CH-4, CH-6, CH-10, CH-14, and the money fixes T-C1 (a payment for one part
   of a service, 26 or TC, closes only that part), T-C2 (a claim answered only by a secondary stays listed until its
   primary's remittance is in), T-N5 (no item from an answer to a voided claim), CH-8 (a payer whose remittances stopped
   has its claims counted on the Data tab, not listed as never answered).
   Final checks on e0021cf: the suite in the four environments (1,234 passed in each of 3.13, newest libraries and
   3.12; 3.11.1 only the allowed serialize failures) and both node checks; the catch-up again on a fresh copy of the live
   store: every item that moved against the first run is explained (20 items on voided claims gone, $1,157.50; the 2
   split-service closures reopened plus 2 TC denials a 26 payment had closed and 1 claim denial; 30 never-answered items
   whose bill only a secondary answered, the primary's remittance missing and EMA showing payment pending, hand-checked).
3. Run the four environments and the node checks (`plans/tools/four_envs.sh`), and the catch-up harness on a fresh copy of
   the live store (`plans/tools/catchup.py`). Every item that closes or leaves must be explained by a payment, a newer copy
   of its remittance, or an heir.
4. Push this branch's tip to `main` (fast-forward; pushing to main is authorized after review). Check the server's
   `/api/health` shows the commit; watch Vercel's next run (`status.json`: errors, `memory_mb.peak` with the 837s; the limit
   is 2,278 MB, the last peak 1,529 MB).
5. Audit pass 1 done (`plans/audit_pass1_2026-11-24.md`, auditor `plans/tools/claim_audit.py`), then checked by hand
   (`plans/audit_calibration_2026-11-24.md`: 196 verdicts traced, 131 right, 57 wrong, 8 undecidable; the auditor is
   trustworthy on already-done, duplicate and closed-correct verdicts, not yet on money left on the table, closed-wrongly,
   wrong-amount and already-worked: its biggest blind spot is EMA's Production ledger). Push 2 scored by the same auditor
   (`plans/push2_eval_2026-11-24.md`). **Decision (2026-11-24): finish push 2, not the released detection.**
6. **Now, in order** (the owner's bar: not one item already worked or paid, no owed money missing, nothing closed wrongly):
   1. Merge the release (main f601b6c) into push 2 on this branch: **done (2026-11-24 08:00 UTC)**, commits 9e8f006 (the
      merge: 13 files, 48 conflict spots, each resolved to keep both sides), 38b2dcb (follow-ups), 2712707 (payer patterns
      pursued by default) and 38d83d8 (follow-ups 2: the units rule never closes a downcode; detection records the newest
      person's event it saw, by id; the walk keeps its panel mark; the release's browser test drives push 2's fax preview). Resolutions to know: five-part hide rules (push 2) keep the release's preview, owner password,
      typed reason, count check and in-flight faxes left out (`/api/hide/preview` takes code, modifier and reason too);
      `appeal_deadline` uses calendar months and Medicare +5 (release) beside `legal_deadline` (push 2: shown only when
      later); the never-answered pass holds a claim whose own payer's answers stop before its due day (CH-8) unless EMA's
      postings for that payer reach past the feed (push 2's `answers_through`); the secondary-only answers (T-C2) feed push
      2's EMA checks; person status changes keep the release's checks and push 2's let-go reasons; the stale-feed fax hold
      names the gap and takes push 2's EMA vouch; the swing moves are recorded after push 2's hide hook; serving build 9;
      rules 2.12; the Detector's day is the practice's. Follow-ups found by the merged suite: the archive-rule hooks are
      wired (needs_B2 section 1); a save in the middle of a run (push 2's Production slot) records its image in the run's
      own status (else a run stopped after it made every later run refuse a good store); the one-time EMA clean-up saves
      the store only when it cleaned something (CH-2); push 2's panel actions send the status they showed (H3) and its fax
      preview sends once, asks for the note check and never acts on another item when its answer comes late (H1, H6); an
      item done by posting in EMA takes Paid with $0; a person's change in a run's start second counts as after it. A code
      a payer almost never pays is pursued until the owner accepts it (decisions 14 and 16; push 2 deleted 580 such items
      under a default 'accept'). Still failing: push 2's own unfinished docs and fax-command tests (7: README layout,
      runbook settings, the fax commands), its docs unit's work. The third full run (python 3.13) on 38d83d8 was in
      progress at the push; the other three environments are not run yet.
      Measured on a private copy of the real store (world.sqlite: the post-catch-up store with EMA's A/R and Production
      reports): the merged detection (at 2712707) ran in 129 s, peak 962 MB, server mode; its scoring by the A15 auditor
      was running (scripts in the session's private audit folder: `m1_run.py`, `p2_analyze.py m1/world_m1.sqlite m1`). Push 2's other unit branches (`wip/archive`, `wip/results`,
      `wip/today-data`, `wip/unit-h`, `wip/intake-sweep`) are not merged: product features around detection, integrated
      later per `wip/plans:plans/wire/PLAN.md` (units E, R, C2, H, SWEEP, INT, HOOK).
      From now on this branch carries push 2 + the release; `main` stays at the release for hotfixes (a hotfix goes on a
      local branch off `main`, reviewed, then pushed to `main`).
   2. Auditor pass 2 (rules A16): the 13 fixes in `plans/audit_calibration_2026-11-24.md` section 3, EMA's Production
      postings and A/R notes first; re-check by hand; then score the merged code. **Running (08:00 UTC)** as a background
      agent in the session's private audit folder (`claim_audit_a16.py`, outputs `a16/`, notes `a16_notes.md`). The merged
      code scored by A15 is in `plans/push2_eval_2026-11-24.md` section 4.
   3. Push 2's remaining needs (`plans/push2_eval_2026-11-24.md` section 2): done: no default "accept" (pursue until the
      owner accepts, decisions 14 and 16) and the archive-rule hooks wired. Left: the shared failure kinds, each with a
      failing test from invented data, and serverless memory. **Running (08:15 UTC)** as two background agents, each in
      its own git worktree from 389c267, committing on local branches for the integrator to merge: (a) settled elsewhere
      (T-C3/T-N3 a coordination denial the same payer settled as secondary, T-N6 processed to the patient on the same
      bill, T-N8 CO-151 M86), (b) money accounting (T-I1 PLB references that embed the claim id, T-I5 a reversal of a
      version not on file, T-C5/T-C6 recovered dollars and the closure's remittance). Each measures on its own private
      copy of the world and hand-traces samples. (a) is merged (6c34e08): already done on Work now in scope 173 ($15,690)
      -> 131 ($11,863); 23 of 23 hand-traced closures right; left: rule 8's patient-group items 52 ($2,540, the owner's
      ruling), 23 moved-to-patient claim denials whose own reason puts the amount on the patient or that another payer
      answered, 40 paid by another family, 10 voided by EMA, 6 small. Open points from it: two conventions for a recovery
      when a payer denies as primary and pays later as secondary (archive rule 3 records $0, the new closure the payment:
      choose one: the amount is what arrived, the Results tab attributes it); the primary's remittance behind 32 such
      closures ($5,066) is on no list (handed to the 837 pass); another payer's answer never closes an item (a supplement's
      PR-96 after Medicare's PR-1 stays listed). (b) is merged (acbf60c): closures whose recovery differs, in scope 172 ->
      76; closures on a payment taken back 6 -> 0; 170 payment lines on 126 claims taken back ($24,114); 13 wrongly closed
      items reopened; a Data-tab check counts reversals of payments not on file (64 claims, $26,627; 90 lines are second
      reversals of an amount already reversed, possibly duplicate deliveries). Open points from it, for the next batch:
      a service whose payment a take-back left unpaid has no item when the recoupment is under $500 (TAKEBACK lists PLB WO
      of $500 or more; 12 services in scope, $823): list such a service whatever the amount (owner decision 9, no dollar
      floor), not every small recoupment (about 320 a year are legitimate recoveries of double payments); a claim-level
      take-back is split across lines largest first; an empty SVC05 is read as 1 unit (also the auditor's fix 2);
      paid_cover counts a secondary only at half the expected amount, so a 20% coinsurance is not in a recovery; Medicare
      J1 entries are not read. (c) the 837 pass (plans/design_837_never_answered.md), (d) the duplicate, already-paid
      and voided leftovers and (e) item amounts (sizes by units and component, the calibration's rate rules) are running.
      Full suite on acbf60c (python 3.13): 2,640 passed, 0 failed; the other three environments not run yet.
      (d) is merged (8ed3b76): Work now in scope: voided 10 -> 0; paid 40 -> 21 (12 the auditor's artifacts: line
      position, a second payer's answer, the second payer's open share); duplicates 40 -> 24 (20 the auditor's artifact:
      Anthem's 77600 answered as 77436, each the only item on its service; 4 real left); already worked 36 -> 33; 21 of
      21 hand traces right. Open points from it: the ledger pairs a reversal with a payment by payer id, so a reversal
      under another of the payer's ids leaves a taken-back payment standing (guarded only in the secondary-settlement
      check); TAKEBACK items look at no service of the claim; a same-day payment on another bill of a once-a-day code
      gives only a hint; the whole-charge CO-45 rule misses claim-level payments, codes rebilled under another code and
      payers with no rate; a payer's re-processing that lists a line twice is read as two units; two same-day deliveries
      of one underpayment (T-I3); a claim-level second-payer denial should name the primary's payment (as rule 2 does
      for lines); an archive Done shows only its rule's label as its state basis.
      **A16 view of the merged tip** (0e6ef4a, scored 10:25 UTC by `plans/tools/claim_audit_a16.py` through
      `plans/tools/a16/`; Work now, services since 2026-01-01; push 2 alone in brackets): correct 1,449 [1,419]; already
      done 324, $77,541 [374]; already worked 29 [41]; duplicate 8 [112]; wrong amount 346 [330]; undecided 71 [75];
      closed wrongly 1 [9]; money left on the table 656 services, $66,823 [650, $63,277]. Already done is mostly paid
      off-feed by EMA's books (181 items, $61,896), in three kinds: (1) 77 denials whose line EMA shows paid, almost all a
      Kentucky Medicaid fee-for-service denial (CO-96, CO-24, CO-109) of a service UHC Community Plan had paid before
      (routes settled_in_ema, note, check_first; C6 never closes on a payment before the denial): **fixer fix6 running
      (10:40 UTC)**; (2) 54 never-answered and (3) 49 rejected-before-the-payer claims (the item carries no EMA link; the
      auditor ties them by the patient or the only matching claim) with insurance payments posted since: **handed to the
      837 fixer** (one "answered in EMA" rule for every never-answered item). The rest of already done: moved to the
      patient 66 ($4,157, mostly rule 8's patient-group items: the owner's ruling), not payable 21 ($7,237, owner rule
      4.2), paid on an 835 13, the 26/TC global 12, small kinds. Money left on the table: denials 233 services ($26,619,
      102 of them on items waiting for a follow-up date, which this view counts as off the list), never answered 213
      ($30,174: the 837 fixer's), short 198 ($9,319: the amounts fixer's).
      Fixers running at 10:45 UTC, each in its own worktree, committing on a local branch for the integrator: fix837 (the
      837 pass, `plans/design_837_never_answered.md`, base 2b72f47 + 6c34e08), fix4 (item amounts, base 383d99e), fix5
      (ledger and leftovers, base 0e6ef4a), fix6 (EMA paid before the denial, base 0e6ef4a). Integrate each (merge, the
      suite, push), bump DETECT_RULES once, then measure the whole on world2 with A16 and hand-trace.
      **15:15 UTC.** All four fixers stopped at the account's 5-hour usage limit at 10:45; they were resumed at 14:55
      after it reset (a fixer stopped that way resumes from its saved transcript with SendMessage). fix6 is merged
      (d27ce98): a Medicaid plan's denial of a service another payer had paid first (EMA's first payer on the claim is a
      Medicare Advantage plan; UHC's checks are posted in EMA under a 'Medicaid Community Plan' name, which the name rules
      put in the Medicaid catch-all and C6 read as the denier's own) and a duplicate denial of a service the same payer
      paid first are done, with the payments as proof rows. A16: already done on Work now 324 -> 249 (paid 204 -> 133),
      closed wrongly unchanged, money left on the table +$18.42. Left from it: the Medicaid catch-all is still read as one
      family in C6's same-payer reading and the older paid-before branch; C6 ignores the patient's copay when it compares a
      payment with half of the expected amount (an Anthem MA 99212 fully paid with the copay stays listed); about 70 of the
      denials carry KY Medicaid provider-enrollment reasons (B7, N570, N288): a question for the owner, no money on these
      items. The hook-in unit (E, G, H wired into both cycles, the Data tab panels, the 1 GiB fix) started at 15:10 as a
      background agent on branch `hook` from d27ce98.
      fix837 is merged (c52a54c): the 837s are a source of sends (a send date where EMA has none; a resend to the denying
      payer waits for its answer); claims only the 837s know get one item each (837_OPEN_CLAIM, priced at the payer's own
      rate per line and component, capped at the charge; voids end a claim; CH-8 holds a payer whose remittances stop; the
      Data tab names payers with no ERAs and holes in either feed); one "answered in EMA" rule serves every never-answered
      and rejected claim (exports, reports, 837s). A16 against the merged tip: already done on Work now 324 -> 219, paid
      204 -> 113, undecided 71 -> 41; of the 103 EMA-paid never-answered and rejected items 7 stay (claims dated only by the
      visit day with look-alikes). Detection 163 s (was 129 s). Open points from it: a claim sent to a payer as its
      secondary is priced at that payer's full rate (the 837's SBR01 is not read); export claims dated only by the visit day
      get no send-day twins; a print-batch duplicate made after the visit was paid stays listed; a dependent's 837 carries
      the subscriber's id; 2024 sends cannot be checked against EMA (its ledger starts later); story.py shows no 837 rows
      (full visibility); the claim filing indicator is not read; unanswered claims are not grouped by send week (T-N13).
      **Both merged, measured (c52a54c, 15:52 UTC; A16 on a fresh copy of world.sqlite, Work now, in scope; the merged tip
      in brackets):** correct 1,433 [1,449]; already done 155, $19,591 [324, $77,541] (paid 42, $7,030 [204, $64,163]);
      already worked 21 [29]; duplicate 5 [8]; wrong amount 343 [346]; undecided 41 [71]; closed wrongly 1 [1]; money
      left on the table 666 services, $66,686 [656, $66,823]. EMA-paid items still listed: 16 ($4,269) [181, $61,896].
      Full suite on c52a54c: 2,694 passed, 0 failed (python 3.13). Item by item against the merged tip
      (`plans/tools/a16/moves_w.py`): resent denials now wait for the resend's answer (correct: they were already worked);
      25 never-answered claims came onto the list ($8,695, owed); 76 never-answered or rejected claims left it
      ($16,546: 43 the auditor calls owed, 33 undecided). These 76 are being hand-traced by an independent workflow
      (16:00 UTC) before the merge is trusted: any wrongly dropped claim becomes a failing test.
      fix5 is merged (373da95, 16:08 UTC; no textual conflicts, the three fixers' tests pass together: 420): money taken
      back is listed at any amount, reversals pair under the claim payer's joined ids, Medicare's J1 entries are read, a
      secondary's share counts in recoveries, a whole-charge CO-45 that is no denial is not listed, one answer delivered
      twice is one item, a second payer's claim-level denial names the primary's payment. A16 on its own run: closures
      whose recovery differs 507 -> 123, money left on the table -$563, closed wrongly unchanged. Its open points, and
      every other fixer's, are in `plans/next_fixes_2026-11-24.md` (the next batch, in order; determinism first).
      fix4 is merged (32e4de6, 16:45 UTC): sizes by units and component, the payer's own rate by product class and
      recognised tier (PROVIDER_RATE_GAP for an unexplained clinician discount), backed underpayments. Merge resolutions:
      one pricing for every never-answered pass (fix4's price_unanswered_lines; the 837 pass's own pricer removed), and one
      component_of (two definitions existed; the later silently won and returned None where fix4's rate tables key on '').
      All four fixers' and the touched tests pass together (608). **Determinism measured (16:45 UTC)**: two fresh copies
      give identical items, but consecutive cycles on one store do not: 17,829 -> 17,509 -> 17,828 items, 321
      SECONDARY_NOT_BILLED items flipping every cycle, and a one-time settle of 34 PR-204 and coverage-date items after the
      first cycle. Cause: the EMA line summary keeps a bill's lines by the run's own items. Fixer fix7a started 16:50
      (release gate 4: a second cycle changes nothing).
      **f773a10** fixes the fix4 merge commit (it staged detect.py before a shadowed variable was renamed, so every
      never-answered claim raised TypeError at 32e4de6). Suite on f773a10: 2,798 passed, 0 failed. A16 on f773a10 (Work
      now, in scope; c52a54c in brackets): correct 1,301 [1,433]; already done 157 [155]; already worked 21 [21];
      duplicate 4 [5]; wrong amount 144, $10,193 [343, $22,344]; undecided 26 [41]; closed wrongly 1 [1]; closures whose
      recovery differs 123 [507]; money left on the table $72,808 [$66,686], up because fix4's firmer rate rule (a 60%
      share plus backing) dropped 151 underpayments ($9,400) that A16 (a 50% mode) still calls owed, while 201 it calls
      not short ($9,081) rightly left. That threshold is being settled by hand: workflow wf_74399af8-fcf (03:20 UTC), a
      stratified sample of 31 against each payer's own paid history.
      **The 76 dropped never-answered claims, hand-traced (workflow wf_d630475e-230):** 75 rightly dropped (58 paid, 8 a
      $0 answer or to the patient, 3 denied with the denial listed elsewhere, 5 owed but covered by another item or not
      yet due, 1 settled otherwise); 1 wrongly dropped: a bare $0 row on a batch check (no CARC, no allowed amount) taken
      as an answer, the claim still pending in EMA ($167.22). Its blind second trace was cut by the usage limit and is
      rerunning. Both rule bugs found (that one and the 26/TC one) are in `plans/next_fixes_2026-11-24.md`.
      Usage limits stopped every agent at 10:45 and again at about 17:00 UTC on 11-24; fix7a and the hook-in unit were
      resumed at 03:15 UTC on 11-25.
      **fix7a merged (d9366ee, 04:00 UTC 11-25)**: a cycle converges in one run (release gate 4). The EMA line summary
      keeps every line, so a run's input no longer depends on the last run's items; three cycles on the real copy give
      16,043 items each, identical in every field. A16: second-payer items on Work now 688 -> 422, already done 157 -> 145,
      money left on the table unchanged. The server's EMA line tables grow 37 -> 145 MB, and Vercel's image with
      Production 779 -> 894 MB.
      **Two "todays" (found 04:05 UTC)**: push 2's api_ema.py and other modules count windows and days from the UTC or
      machine date, while the release's lists use the practice's day. Between 7 or 8 PM and midnight Eastern, views
      disagree on whether a deadline passed. A partial fix and a pinned-zone test are on branch `fix7d` (9f3fda6, not
      merged). Fixer fix7d is finishing it (every 'today' in the app, the suite run under zones a day off UTC).
      **The self-repair drill (hook-in unit, acceptance 4, 04:55 UTC 11-25)**: a fresh agent given only a diagnostic
      bundle and a repository copy with one injected code bug (DENIED_AUTH raised only after a later payment) found the
      file, function, line and cause in about 5 minutes. It worked from the run manifests' rule version, the decision log's
      `no_longer_raised` rows and the vanished check's examples. It noted that the vanished check excuses a flip as
      `facts_changed` when only RemitWatch's own summary changed; this was passed to the hook-in unit to tighten.
      **fix7b merged (0efcb74)**: a bare $0 row is no answer (it needs an allowed amount or the payer's reason), and an answer
      counts only for its own part (26, TC or the whole). 31 claims back on the list on the real copy, 23 owed ($7,017).
      **m9 = 0efcb74 measured (05:07 UTC; A16, Work now, in scope; push 2 alone in brackets)**: correct 1,305 [1,419];
      already done 146 [374]; already worked 21 [41]; duplicate 5 [112]; wrong amount 144 [330]; undecided 29 [75]; closed
      wrongly 1 [9]. Money left on the table, as A16 counts it: $72,518. That figure is inflated: A16 still mixes plan rates
      (A17, running, fixes it). EMA-paid items still listed: 16 ($4,095), 10 of them never-answered claims dated only by
      the visit day. Residuals for the next batch (fix7e): denials paid on an 835 but routed to note or check-first (about
      20), $0 lines (9), voided (6), short (5), resends whose answer is late routed to 'call' (A16 counts 20 as already
      worked: to decide by hand). Waiting on the owner: rule 8 (58 patient-share denials, $4,234) and rule 4.2 (20
      code-change items for codes the payer almost never pays, $7,150).
      **Determinism**: fix837 saw the SECONDARY_NOT_BILLED "already done" count swing between 690 and 424 across runs of the
      same code on fresh copies (it blames the ledger refresh after detection): to check (two runs, compare item by item).
      Next after them: the 837 as a source of sends and the never-answered
      pass (T-I2, T-I4, T-N11, T-N13; needs the full 837 history from Vercel's image), one item per unit leftovers
      (duplicates 40 in scope), sizes (T-C7, T-N9), paid-before leftovers (T-C4), short payments.
   4. Iterate (fix, audit, trace every disagreement by hand) until the auditor and the hand traces find no failure; then
      the release gates (four environments, node checks, catch-up on a fresh live copy, privacy scan) and release.
      Docs: push 2's modules, page scripts, the `ema-reports` command and nine settings are now in the README and both
      runbooks (merge fadf79b; tests/test_docs.py passes). Still stale, to fix before release: docs/OPERATIONS.md (around
      its lines 48, 357, 364) says A/R and Production reports are not read or are refused and that uploads are a
      server's only; the README's "What you get" table has nothing of push 2 and its "Upload from EMA" row says three
      exports, server only; the runbook's Backups section lacks the posting ledger's daily copy and its restore;
      .env.example lacks REMITWATCH_EMA_STRICT and REMITWATCH_EMA_STALE_DAYS; six settings read through helpers are named
      in neither runbook (REMITWATCH_RETENTION_MONTHS, _MEMORY_BUDGET_MB, _ARCHIVE_DIR, _TODAY, _CYCLE_BUDGET_SECONDS,
      _AUDIT_WASTED_ITEMS). CLAUDE.md overstates the wiring: nothing the app runs imports selfcheck.py or diagnose.py,
      the cycle never calls runlog.start_run, and repair is used only by runlog's panel code and diagnose (push 2's units
      G and H are built, not wired: its HOOK unit). A held ledger retention cannot be released on Vercel (only the
      server's `ema-reports --retain-force`).
   5. Full visibility (837 to 835 to EMA posting to open balance, per charge, reconciled to the cent), built on the merged
      code with the 837 as a first-class source.
   Started 2026-11-24 04:35 UTC: the audit's private foundations (a private EMA-ledger world from the four A/R and
   Production reports with push 2's readers; the auditor's first pass on the post-catch-up store copy). Its outputs live
   in the session's private scratch folder; the auditor's code (no patient data) is in plans/tools, its aggregate results
   in plans/. If that work is lost, start it again from claim_audit_design.md.
   The owner's decision (2026-11-23): ship the hotfix, then work every claim before the next release
   (`plans/claim_audit_design.md`). The acceptance cases from the catch-up trace (`plans/catchup_trace_2026-11-23.md`)
   still apply: one item per unit of service across resubmissions and reversals; void claims; services already paid;
   secondary processing settles a COB denial; take-backs whose reference embeds the claim id; the 26/TC split; an
   837-based never-answered pass. Push 2's plan for the rest is in `wip/plans:plans/wire/` (units E, R, C2, SWEEP fix
   stages, INT, HOOK, docs, verification).

## 3b. The owner's decisions (answered 2026-11-26)

1. **Which host analyses.** The owner: "The Vercel can run an analysis when the user hits 'run' or something, not
   automated. The AWS can run automated." So:
   - The server (AWS) runs the whole daily cycle on its schedule, as today, and is the site that sends faxes, pulls from
     TriZetto and sends mail.
   - Vercel runs no analysis on a schedule. Its daily cron is removed. A signed-in person can press "Run the analysis
     now" on the Data tab; the press starts the same serverless run chain (lock, journal fold, intake, Dropbox delta,
     detection, saves). Every page on Vercel says when this site last analysed and that it analyses only when someone
     presses Run.
   - The memory limit does not go away on a press: the hook-in unit's regulation (shed work by level, the 1 GiB fix,
     NEAR_CEILING) must keep a pressed run from dying, and the page must say in dollars and items what was shed.
   - Each site keeps its own store. Work recorded on Vercel is not on the server, so the billers work on the server's
     site (OPERATIONS.md says so).
   - Measured 2026-11-24 15:00 UTC on Vercel's real image, loaded the way Vercel loads it (load and detection only, no save):

     | code | image | load peak | detection peak | detection time |
     |---|---|---|---|---|
     | release (live today) | 720 MB | 1,403 MB | 1,662 MB | 37 s |
     | merged, A/R only | 720 MB | 1,397 MB | 1,762 MB | 105 s |
     | merged, A/R and Production | 779 MB | 1,510 MB | 1,813 MB | 129 s |

     The release's 17,281 items equal the live site's. The live site runs about 1.75 times slower and adds about 170 MB
     before detection and 176 MB at the save. So the merged code there would peak at about 2,110 MB with A/R only and
     2,230 MB with Production, against 2,278 MB. Detection alone would take about 185 to 225 s of the run's 240 s budget,
     so it would need its own invocation every day.
2. **Rule 8, patient-group denials that are not deductible, coinsurance or copay** (PR-204 plan exclusion, PR-288
   referral, PR-27 coverage ended; about 58 to 66 items, $4.2k on Work now). The owner: "Needs to bill the patient. But
   can be marked done too if user desires." So the item stays listed with the next step "Bill the patient $X" (the
   patient's share as the payer set it). For PR-27 the statement asks for current insurance; for PR-288 the panel also
   offers getting a retro referral and resubmitting. A person can mark it done ("Billed the patient" or "Done") and that
   choice is never overwritten by a run.
3. **The recovery when a payer denies as primary and later pays as secondary.** The owner: "whatever you think is best
   for getting our money." Decided: the recovery is the amount that actually arrived, in both rules (archive rule 3 and
   the settled-as-secondary closure); the Results tab attributes it. If what arrived is less than the service is owed
   (the payer's allowed amount less the other payers' payments and the patient's share), the remainder stays listed.
4. **Codes a payer almost never pays** (rule 4.2; 20 items, $7.2k on Work now). The owner: "Keep pursuing them and find
   the reason they aren't paying, so that we can adapt our notes to get them paid if possible." So no item is accepted
   by default. For each payer and code: the denial reasons on file, the modifiers, place of service and diagnoses of the
   paid and the unpaid lines, and the payer's published rule with its source. Each item then says why this payer does not
   pay this code and what the note or the claim must show (or that no documentation can change it, with the rule).
   Rule 4.1 (a provider's own rate counts only as a recognised tier) was not asked; the recommended version stands.

## 4. Open findings

Round 1 (merge review, being fixed): mr-1 a payment date that is not a real day crashes the gap rule (high); mr-2 the Data
tab's feed check and the lists' warning still read the newest payment (high); mr-3 the hourly retry re-faxes a request for a
claim shown paid; mr-4 a fax in flight when its item is re-keyed stays on the old id; mr-5 a lost Dropbox answer after a good
store save stops the serverless site; mr-7 a single patient's note with five procedure lines is refused as several patients;
mr-8 days behind counted on the UTC day; mr-9 a status journaled for an old id never reaches its heir; mr-10 an old gap holds
the feed back for 120 days; mr-11 422 instead of 400 for bad bodies; mr-12 the send-appeals command prints visit dates.

Round 2 (misuse check): CH-1 (high) on Vercel a status pressed on a page drawn before a run erases the run's Paid at the next
fold; CH-2 a new serverless site with an empty data folder stops for ever (the cursor is written without a store save);
CH-3 after deploy a high swing banner about the old code's own earlier runs; CH-4 a send that finishes after the run marked
the item Paid, or after a hide, overwrites it with Sent; CH-6 missing weeks are not named anywhere; CH-8 one payer stopping
while others continue turns its paid claims into never-answered items; CH-10 Paid accepts $0; CH-14 an old id answers
404 instead of pointing to its heir.

Deferred to push 2 (documented, not fixed in the hotfix): CH-7 a remittance cut short with no complete copy is counted
silently (needs a Data-tab check with dollars); CH-12 a store-missing stop shows only on the Data tab; CH-13 a wrong
"two versions differ" message; mr-6 on the server a new or unmounted data volume still starts an empty store (the marker
shares the volume). Also the chaos round 0 backlog in `wip/plans:plans/wire/chaos_r0_backlog.md`.

## 5. How to work here

- **Test environments**: `python3` (newest Python, SQLite 3.5x); a fresh venv with `pip install -r
  requirements-dev.txt` (the pinned libraries both sites run); Python 3.12 with SQLite 3.45 (Ubuntu's `python3.12`); Python 3.11.1 with SQLite
  3.40.0 (`uv python install 3.11.1`, then a venv). Unset `ANTHROPIC_BASE_URL` and every `SRFAX_`, `DROPBOX_`, `TRIZETTO_`,
  `SMTP_`, `MODMED_` variable before running tests. `plans/tools/shard.sh` runs the suite in three parallel shards (about
  5 minutes per environment on 4 CPUs).
- **Page tests** load Chart.js from `cdnjs.cloudflare.com`: the cloud environment's network allowlist must include it
  (it does in the `Billing-Optimizer` environment).
- **Real data** is patient data. Read it only in a private scratch folder, print aggregates only (counts, dollars, codes,
  payer groups, finding ids, the store's own keys), never names, birth dates, member or claim numbers, or one claim's dates,
  never into the repository, a test, a log, an issue or a pull request.
- **Getting the data**: the Dropbox connector (`list_folder`, `download_link`). Single-use links cost about 13 KB of tool
  output per 25 files, and an agent re-reads its whole history on every call, so keep each download agent to about 250
  files; `plans/tools/dlx.py` builds the work list from the agent's own listings and fetches each batch with curl, so the
  agent never re-types a listing or a link (set RW_TRANSCRIPTS and RW_DROPBOX_NS, see its header). The live store image is one
  file: `/RemitWatch-state/store.sqlite.gz`.
- **Usage**: big parallel fan-outs hit the 5-hour limit (about 25 agents in 25 minutes did on 2026-11-23). Keep two to four
  agents at a time, push after every milestone, and update this file before starting anything long.
