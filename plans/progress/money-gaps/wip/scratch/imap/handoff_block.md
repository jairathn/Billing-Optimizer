### Now (23 Dec 2026, @@TIME@@ UTC, session on `claude/epic-davinci-imb6tj`): the insurer map's own pages

**Start here.** Release 3 (the next block) is live since 22 Dec, 22:55 UTC, as `c44a32c5`. This release adds the Insurers page. It goes to
main as one commit on `c44a32c5` once every check passed; /api/health says whether the server runs it. The billers' lists stay as they
are: detection's rules did not change, and two runs on the private copy gave the same items, amounts and states as release 3. The next
session reads this block, then `plans/progress/money-gaps.md` on the work branch (its newest "Resume here").

**What it shows** (Insurers in the menu; the owner's password, as on Providers; the server only):
- *Every insurer and its plans:* what each allowed in the last 12 full months, its share of the practice's money, what it pays as a percent
  of Medicare's published fee and of the middle of the other insurers, the change since last year, what a year would bring at Medicare's
  fee (or another percent of it, the other insurers' middle, or one plan's prices), and the short payments still open. On top stands the
  insurer to start with. Medicare and Medicaid, whose prices nobody negotiates, are under "Show".
- *One plan:* each code by place and type of clinician, with its price now and a year ago. Under a code: what each clinician was paid at
  each office, and the lines behind each figure, down to the claim.
- *One code at every insurer:* type a code in Find.
- *The meeting sheet:* two halves, printed one at a time. The first can be handed to the insurer: its own prices and Medicare's fee, no
  other insurer, no clinician, no count of patients under 11. The second is for the practice only. The first half also comes as a CSV.
- *Ask* answers from the same readers, for everyone signed in, and leaves out a price on fewer than 20 payments or 11 patients. Bigger
  wins, Contracts and Today now give the map's percents, so one insurer never has two.

**How it is made:** ARCHITECTURE.md, "The insurer map". In short: after an analysis is saved, `insurer_map.refresh` builds eight tables from
the finished run in 13 to 17 seconds, with detection's own reading of a price, and checks its lines and dollars against the store before
it saves. Whatever goes wrong there leaves the last good map and never touches the lists.

**Where it differs from its design** (`plans/progress/insurer-map-pages.md` on the work branch), on purpose:
1. A price on 5 to 19 payments counts in the percents and totals where 60 percent of them agree. It is marked on the page, and never
   printed, exported or given to Ask. Without them half the plans had no percent.
2. What a year at another price would bring is held to the practice's own average charge: an insurer pays no more than is billed.
3. The box on top names an insurer's commercial (or Medicare Advantage) plans together, as Bigger wins does, not one plan.
4. Where the remittance names no clinician, the practice's own claim does. One insurer names none on any line; it can be compared now.
5. A price list with such lines behind it is read again with those clinicians.

@@REVIEW@@

@@CHECKS@@

**Known, and left:**
- An insurer whose remittances never name the clinician: detection still reads its physicians' and its PAs' and NPs' payments as one price, so
  a physician's visit paid at the lower price is not listed. Only the map reads the claims as sent. Doing it in detection too changes the
  lists, so it needs its own measure.
- Some plans have no percent: too few of their payments agree on one price, or too few were paid at full price. Each says so in words.
- A plan's total minus the prices given can show about what one left-out code came to. Free questions to Ask can read the raw contract
  classes, for anyone signed in, as before.
- On a phone the tables of the sheet, the clinicians and the lines scroll sideways. Only Chromium was tried.
- The page makes no claim about the law and none about a clinician's network status. The prices are what was paid, not what a contract says.

**Next, in this order:**
- The owner's answer on the 11 bills left wholly to the patient's deductible with Medicaid as the second insurer (asked on 22 Dec; Claude
  recommended listing them). They are counted, not listed (`snb_medicaid_second_whole`).
- The practice's contract fee schedules, when the owner has them: until then the page shows what is paid, not what was agreed.
- Payments of several units short of the usual amount, and payments a payer took back in part: both counted, on no list (the next block).
- Detection for an insurer that never names the clinician (above).
- When the owner says the Vercel site is off: take its parts out of the code, the tests and the documents.
- What the block below lists as known and left still stands.

