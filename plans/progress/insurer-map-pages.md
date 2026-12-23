# The insurer map: design

**Built, 23 Dec 2026.** This is the design as it was approved; HANDOFF's block of 23 Dec lists where the built map differs from it and why.
One change came from the owner (22 Dec: Ask is to be "a chatbot with full data access"): Ask gives every price the page shows, also one on
few payments or few patients, and says so beside it. So "or given to Ask" in the table of minimums (3), "and Ask" in 5.1 and the free
queries of 6.3 no longer hold: the minimums stay for the half of the meeting sheet that is handed to an insurer.

For the agent that will have it built. A design only: nothing in the repository was changed, no test suite was run, no
real data was opened.

Read in the worktree `q-owner` between commits 635b12ae and a8a71d8e. The tree moved while I read it, so this names
functions and constants, never line numbers. Where a constant's value matters, read it from the code. At a8a71d8e every
existing name cited here was still in the code, and the parts of detection the map leans on (`run_detection`,
`_rate_line`, `_rate_lines`, `_build_yardsticks`, `_on_patient`) were read again.

---

## 0. The design in one page

**What it is.** A new page, **Insurers**, that lists every insurer and plan that pays the practice, what each pays for
each code, how that compares with Medicare's published fee and with the practice's other insurers, and what a year of
the same services would bring at a price the owner picks. From any price a person can go down to one clinician at one
office, to the lines behind it, and to the short payments still open. A sheet per plan prints for a contract meeting.

**How it is made.** Detection already decides, line by line, which plan a line belongs to, whether its price counts,
and what the usual price is. Today that knowledge dies with the run. The map saves it: one new step reads the finished
run in memory and writes tables of its own. It decides no price a second way.

| Question | Decision | Reason |
|---|---|---|
| Where the figures come from | The finished detection run, in the same process, right after it | The page and the worklist can never use two different prices |
| What one row is | A plan: insurer, line of business, product type, named product, and the price list it is paid from | A few thousand raw combinations become a few hundred rows a person can read |
| The price shown | The usual price detection holds (its yardstick). Where the plan has 20 or more lines of its own that agree on another amount, that amount | Plans up to 5 percent under their insurer are no longer read apart by detection. The owner still has to see them |
| The main comparison | Medicare's published fee, same year, same state, same place, same type of clinician | It is public, it is what contracts are written against, and anyone can check it |
| What it would gain | What the plan allowed in 12 months x (comparison price / its price - 1), codes above and below both counted | It can be checked on a calculator, and it does not hide the codes where the plan already pays more |
| Every dollar | Each line on file is in exactly one of 11 named uses, by plan. The build refuses to save if the totals miss by a cent | Rule 1, as the Rates tab does |
| Small groups | A plan with fewer than 11 patients is folded into "Small plans of ..." and never named | One patient's employer plan must not be a row |
| Who may open it | The owner's password, as the Providers tab | It shows what each clinician is paid and the practice's negotiating position |
| Serverless site | One sentence that sends the reader to the server's site. No new tables there | That site is being retired |
| Contract fee schedules | Their own tables later, matched to the same plan, code, place and clinician keys. Every answer carries an empty contract field from day one | Adding them needs no rebuild |

**The first version** is all of section 2. **Left for later** (section 11): contract fee schedules, signs of a
network problem, alerts by plan, a friendly name for a coded plan, and the retiring of the older rate pages.

---

## 1. Words used on the page

| Word | Meaning | In the code |
|---|---|---|
| Insurer | The company: Aetna, Humana, Anthem | `InsurerProduct.family` |
| Plan | One product of an insurer, as the remittances name it | family, line of business, product type, contract class |
| Price list | A set of prices one or more plans are paid from. Two plans on one list are paid the same | detection's rate group (`Detector._rate_group`) |
| Price | What the plan allows for one unit of a code: its share plus the patient's | the usual amount per unit |
| Medicare's fee | What Medicare publishes for the code, that year, in that state | `mpfs.medicare_amount` |
| The year | The last 12 full months of payments | `insights.fee_months(detect.feed_date(conn))` |

Never on the page: product key, rate base, rate group, yardstick, mode, cell, contract class, CLP06.

---

## 2. What the owner sees (question 1)

All money below is invented. Medicare's fees are the published Kentucky ones.

### 2.1 Insurers: the list

```
Insurers                                                                         Figures of Dec 22
What each plan pays you, read from its own remittances. Payments of Dec 2025 to Nov 2026.

+----------------------------------------------------------------------------------------------------+
| Start with Aetna commercial PPO.                                                                    |
| On the services you bill it, it pays 80% of Medicare's fee. At Medicare's fee the same services     |
| would allow about $40,100 more a year: about $31,700 from the insurer, the rest from patients.      |
| This is a contract question. None of it can be appealed.          [ Open Aetna commercial PPO ]     |
+----------------------------------------------------------------------------------------------------+

Compare with [ Medicare's published fee v ] at [ 100 ] %   Show [ Insurers you can negotiate with v ]   Find [ plan or code ]

Insurer and plan           Allowed,    Of your   Of Medicare's  Of your other  Since       A year at this   Short payments
                           12 months   money     fee            insurers       last year   comparison       still open
Aetna                      $232,546    8%        82%            86%            0%          +$43,575         4, $212   [ Sheet ]
  Commercial PPO           $189,346    7%        80%            85%            0%          +$40,108         4, $212
  Commercial HMO            $36,900    1%        91%            94%            +1%          +$3,467         0
  Small plans (9)            $6,300    <1%       -              -              -           -                0
Humana                     ...
Together                   ...

> No payment in the last 12 months (31 plans)
> Pays second (what second insurers paid)
> Every line accounted for
> How these figures are worked out          > What the remittances cannot tell
```

**What each part does**

- **The lead** follows docs/DESIGN.md: the one thing to do next and what it is worth. It names the plan with the
  largest gain under the comparison chosen, among insurers the practice can negotiate with, and only where at least
  half of the plan's services money could be compared. If none pays below the comparison it says: "Every insurer you can
  negotiate with pays at least this. The lowest is X, at 104%."
- **Compare with** has three choices: Medicare's published fee (100 percent, or a percent the owner types), the middle
  of the practice's other insurers of the same kind, or one plan the owner picks. The column heading and the lead
  always name the choice. "The best price anyone pays for each code" is never offered: no insurer pays that list, so
  its total is a number nobody can reach.
- **Show**: insurers you can negotiate with (commercial, Medicare Advantage), prices set by the government, all. The
  split is `calculator._negotiable`'s. Government payers show their percent of Medicare's fee and no gain: "set by the
  government". A Medicaid managed-care plan is with them, with "its contract seldom goes above the state's list".
- **Together** adds the rows shown, with one sentence: "No practice gets all of this. Use it to choose where to start."
  The lead and Today never carry this total.
- An insurer's row is the sum of its plans, never an average of percents. Its **Sheet** button prints one sheet with a
  part for each of its price lists (2.6).
- Any heading sorts: "Since last year" puts the price cuts on top. A click on a plan opens it. A typed code opens 2.5.

### 2.2 One plan

```
< All insurers
Aetna commercial PPO                                                                         [ Meeting sheet ]
Paid under two names on its remittances. Its price list is shared with 2 other plans: see them.

Allowed, 12 months   Of Medicare's fee   Of your other insurers   Since last year          Patients   A year at Medicare's fee
$189,346             80%                 85%                      0%                       655        +$40,108
7% of your money     read on 94% of      the middle of 6          Medicare's fee: +6%                 below +$41,110, above -$1,001
                     its services

Short payments still open: 4, worth $212. These can be appealed, and they are not part of the figure above.   See them

The codes that make 90% of its money: 7 of 31                                                 Show all 31
Code   Service                     Where   Clinician  Units  Price now  Medicare  Of   Other     Since  A year at this
                                                                        2026      it   insurers  2025   comparison
99213  Established patient visits  Office  Physician  640    $70.20     $89.52    78%  $84.10    0%     +$12,365
99214  Established patient visits  Office  Physician  412    $98.12     $127.80   77%  $117.40   0%     +$12,228
17000  Destruction, premalignant   Office  Physician  380    $47.10     $61.33    77%  $58.00    +2%    +$5,407
99213  Established patient visits  Office  PA or NP   300    $59.67     $76.09    78%  $71.49    0%     +$4,926
88305  Pathology and lab           Office  Any        260    $52.00     $65.08    80%  $60.25    0%     +$3,401
11102  Biopsies                    Office  Physician  210    $74.10     $87.35    85%  $88.00    0%     +$2,783
17110  Destruction, benign         Office  Physician   95    $112.00    $101.46   110% $104.00   0%     -$1,001
...and under Show all, a row whose lines do not agree:
11305  Excisions and shaves        Office  Physician   43    no one price: $61.10 on 24 lines, $74.00 on 19

> Drugs, skin substitutes and radiation (kept apart, $18,204 of the $189,346)
> What changed since last year
> How these figures are worked out          > What the remittances cannot tell
```

- Sorted by the last column, so the first rows are what to ask for first. Any heading sorts.
- `Service` is the app's own family word (`activity.FAMILY_LABEL`). The official code descriptions belong to the AMA and
  are not in the code, so no page shows them.
- **Meeting sheet** is the page's one filled button.
- **See them** lists the plan's open short-payment items here (title, money, days left). Each opens the item's own
  panel (`openDetail`). The Worklist has no filter by plan, and version one does not add one.
- **What changed since last year** lists the codes whose price moved 1 percent or more, largest money first, beside
  what Medicare's fee did. Where a "rate cut" alert is open for the insurer it is linked, with: "The alert compares the
  last 60 days with the months before. This table compares two years."
- Where a plan's prices sit within 4 points of one share of Medicare on 5 codes or more (the rule of
  `calculator.indexed`), one sentence says so: "It pays a flat 92% of Medicare's 2026 fee." Otherwise: "Its prices run
  from 64% to 142% of Medicare's fee, code by code."
- **Drugs, skin substitutes and radiation** have a table of their own. Their money is in "Allowed", so the page adds up,
  but not in the percent, the gain or the lead. Drugs and skin substitutes are priced by product, and the owner counts
  skin substitutes and radiation apart. "Its services" means the rest.

### 2.3 One code at one plan: who is paid what, and where

A click on a row of 2.2 opens this under the row (on a phone, as its own view).

```
99213 at Aetna commercial PPO: who is paid what, and where                         Year [ 2026 v ]
Clinician            Type        Office A        Office B        Office not known    Against the plan's price
Dr. One              Physician   $70.20 (210)    $70.20 (95)     -                   the same
Dr. Two              Physician   $70.20 (173)    -               $70.20 (7)          the same
Dr. Three            Physician   $59.67 (22)     $70.20 (120)    -                   $10.53 under at Office A
PA Four              PA or NP    $59.67 (212)    $59.67 (88)     -                   the PA and NP price
No clinician named               $70.20 (13)     -               -                   the physician price

Amounts paid: $70.20 on 618 lines, Jan to Nov.  $59.67 on 322 lines, Jan to Nov.
```

- Each figure is the amount most of that clinician's lines at that office were allowed, with the lines in brackets.
  A red mark only where it is under the plan's price for that type of clinician by the detector's own floor for a short
  payment (`SHORT_MIN_SHARE` and `SHORT_MIN_CENTS`). If an item is open for it, the mark links to it. If not, the page
  says why not in the detector's words where it has them ("the clinician's own level, listed once for the contract").
- Clinicians' names come from the Providers tab's own list (`provider_roster`, keyed by NPI), offices' from EMA's
  location names. An office the store cannot place is a column of its own, never guessed.
- Any figure is a link to 2.4.

### 2.4 The lines behind a price

```
99213 at Aetna commercial PPO, 2026, Dr. Three at Office A, paid $59.67: 22 lines
Service day   Clinician   Office     Units   Charge     Allowed   Paid     Patient
Nov 12        Dr. Three   Office A   1       $160.00    $59.67    $47.74   $11.93    [Open the claim]
```

Read live from the store by line key. **Open the claim** is the existing drawer (`openClaim`), so the claim id goes in
the `X-Claim` header, never in an address. 100 lines a page. Lines the archive has moved out are counted, not listed.
This view is on screen only: it is never printed, downloaded or given to Ask.

### 2.5 One code at every insurer

```
99214 at every insurer     Where [ Office v ]   Clinician [ Physician v ]
Medicare's published fee in 2026: $127.80 in Kentucky, $128.33 in Indiana.

Insurer and plan                     Price now   Of Medicare's fee   Units, 12 months   A year ago
Aetna commercial PPO                 $98.12      77%                 412                $98.12
...lowest price first
```

This answers "who pays least for this code". Plans on one price list are one row with their names under it, except a
plan whose own payments show another price (3.3, step 1), which has its own.

### 2.6 The meeting sheet

One sheet per plan, or per insurer (a part for each price list, plans on one list printed once). Two halves with a
button each, so the second can never be handed over by accident.

**To hand over**

```
[Practice name]                                                                        December 22, 2026
What Aetna commercial PPO pays us
From Aetna's own remittances, paid December 2025 to November 2026. Patients seen: 655.

Code  Service  Where  Clinician  Units,     Price  Medicare  Of     Medicare  Price in  Change
                                 12 months  now    2026      2026   2027      2025
...
The services listed: $160,873 allowed, 80% of Medicare's 2026 fee for the same services.
How it was read: the usual allowed amount for one unit, first procedure of the day, on at least 20 payments each.
```

**For you only** (marked so on every page): the ten codes worth the most, the middle of the other insurers (never a
name), what 100, 110 and 120 percent of Medicare's fee would bring, the codes where this plan already pays more, and
the short payments still open.

Rules for the sheet:
- Only prices from 20 lines or more that agree, from 11 patients or more.
- Never another insurer's name or price on the page to hand over, never a clinician's name, never a `#` label. The
  title uses the short plan name (`display_label(short=True)`), as letters to payers already do.
- Medicare's fee for the year after is printed where it is published: it falls 4 to 6 percent on common codes in 2027,
  and the insurer will bring it up.
- **Download (CSV)** is made in the browser from the same answer (as `static/claim.js` does), only the half to hand
  over. A text cell that begins with `=`, `+`, `-` or `@` gets a leading apostrophe.
- The practice's name is `appeals.PRACTICE["name"]`; when it is not set the line is left out.

### 2.7 On a phone (390 px)

- The lead, the comparison and the filter stack. The list becomes cards: plan name; "$189,346 allowed, 7% of your
  money"; "80% of Medicare's fee"; "+$40,108 a year"; "4 short payments open, $212".
- The plan page's figures are two to a row. The code table becomes cards (code and service; price against Medicare;
  units; the year's money).
- 2.3 stays a table in `.scroll` with the clinician column fixed (`pvTable`'s first column does this already).
- The page is reached under More: the bottom bar keeps its five places.

### 2.8 When something is missing

| Case | The page says |
|---|---|
| Never built | "The insurer map is made by the next analysis. Press Sync and analyse now on the Data tab." |
| The last build failed or was stopped | The last good figures, and on top: "Figures of Dec 20. The newer analysis of Dec 22 is not in them: the last build stopped (ValueError)." |
| The feed is behind | The banner every page already has, in dollars. The page's own months end where the feed does |
| Fewer than 12 full months on file | "Payments of Jun to Nov 2026 (6 months)." The gain is for those months and says so. It is never scaled up to a year |
| An insurer sends no allowed amounts | Its row shows what it paid and: "Its remittances give no allowed amount, so its prices cannot be read" |
| Locked | The unlock form, with words of its own: "This page shows what each insurer pays you and what each clinician is paid, so it is kept for the owner" |
| Serverless site | "The insurer map is on the practice's server site." with `REMITWATCH_SERVER_SITE` where set |

### 2.9 The two help folds (text to use)

**How these figures are worked out.** "A price is what the insurer allows for one unit of a code: its own part plus the
patient's. We read it on payments at full price only: the insurer paying first, the first procedure of the day, no
modifier that changes the price. Physicians are kept apart from PAs and NPs, and the office from a surgery center or
hospital. A price is compared only when at least 20 payments back it and at least 60% of them are the same amount.
'Of Medicare's fee' weighs each code by what this plan allowed on it in the 12 months. 'A year at this comparison' is
what those same services would have allowed at the other price, less what they did allow. Codes where this plan pays
more are taken off. It is a measure of last year's services, not a promise about next year's. The Providers tab counts
by the day of the visit; this page counts by the month of payment, so their totals differ."

**What the remittances cannot tell.** "The name of a network, unless the plan's own name says it. Whether a clinician is
in the network. What your contract says: these are the prices the insurer paid, not the prices it agreed to. When a
contract starts, ends or renews. Who owns the price when a company only handles claims for an employer: the network it
rents may set it. Two price lists at one insurer mean two sets of prices, and nothing more."

---

## 3. The rules behind each figure (question 2)

### 3.1 Every line has one use

Checked in this order; the first that fits decides.

| Use | On the page | Which lines | Gives a price | In the year's money |
|---|---|---|---|---|
| `orphan` | The remittance it came on is not on file | the store has it, detection does not load it | no | no |
| `no_code` | No procedure code | | no | no |
| `reversal` | The insurer's own entry taking money back | claim status 22, or a negative payment inside a processed claim | no | no |
| `second` | Answered as a second insurer | claim status in `detect.SECOND_ROLE` | no | no |
| `other` | Another claim status | not 1, 19 or 4 | no | no |
| `replaced` | Taken back later, or answered again | paid, and none of it stands any more (`Detector.standing`); or a line that would be `patient` below and that the insurer later reversed or answered again | as detection reads it | no |
| `patient` | Allowed, all of it the patient's share | status 1 or 19, paid $0, every cent allowed is deductible, coinsurance or copay | no | yes |
| `nothing` | Denied, or nothing paid | status 4, or paid $0 otherwise | no | no |
| `no_allowed` | Paid, with no allowed amount given | | no | no, its dollars shown |
| `full` | Paid at its full price | `Detector._rate_line` gives an amount | yes | yes |
| `special` | Paid at a reduced or special share | every other paid line with an allowed amount: a second procedure of the day, a modifier that changes the price, a cut for bundling, a price set by the clinician's own contract, Medicare's 2027 same-day rule, several doses of a drug | no | yes |

- **Which lines give a price is detection's own answer**, not a copy of its rule: the map reads the two arrays
  `_rate_lines` makes (4.2). So a multiple-procedure cut, a component, a unit count or the 2027 same-day rule can never
  be read two ways.
- `replaced` keeps the year's money honest: a visit paid, taken back and paid again counts once. A payment taken back
  in part still counts, since the service stands. For `patient` lines (nothing paid, so nothing in `standing`) the map
  keeps a small index of those services only (bill, code, day), finds a later answer or a reversal of the same insurer,
  and counts the newest.
- The test for `patient` is detection's own (`Detector._on_patient`, with what `_pt_share` leaves out: a bundled part,
  and an answer given after another insurer's). It sits behind a switch that is off (`ON_PATIENT_RATE`). Take the test
  out into a function without the switch that both call. Detection's switch and behaviour stay as they are.
- The order matters: a line is asked whether it was replaced before it is asked anything about its money. Otherwise a
  visit left to the patient's deductible and answered again would count twice.
- Copies the store hides (a remittance sent twice) are counted apart, as the Rates tab does.
- The build adds all of it up by plan and by use and compares lines and paid cents with a direct SQL total. One cent
  out and nothing is saved.

### 3.2 Plans, and how a small one is named

1. A line's plan starts from detection's own product (`det.products[l.iprod]`). The map never reads a payer's name
   itself.
2. The plan is: insurer, line of business, product type, contract class (named or coded), and price list
   (`det._rate_group(l)`). The employer group is not part of it, **unless** detection found that the group pays prices
   of its own. Then the group's price list is the row. This keeps the useful part (an employer plan with its own
   prices) and drops thousands of groups that change nothing.
3. **Under 11 patients, a plan is folded.** Patients are those with a line in the 12 months (for a plan with none, on
   any line on file), told apart by `detect.patient_keys`. Fold step by step until the row has 11:
   "Small plans of Aetna, commercial" on one price list; the same across its price lists; "Small plans of Aetna";
   "Small insurers". A fold says how many plans it holds. It shows prices only while it holds one price list that a
   named plan also uses. If even the last fold is under 11, its lines and dollars are in the accounting table only, as
   "Plans too small to name".
4. A plan with enough patients and too few payments for a price keeps its name and its money, and in place of a
   percent says "Too few payments to tell its prices".
5. A payer's name from the remittances ("Paid under the names ...") is shown only where 11 patients stand behind that
   very name, 8 names at most.
6. Names are `insurer_key.display_label` (without "filed as", and without the group unless rule 2 keeps it) and
   `split_display` for the price list. An employer group or a coded plan is a `#` and six characters keyed with the
   store's salt, the same label the item panel shows.

### 3.3 The price now

For each plan, code, part of the service (whole, 26 or TC), place and type of clinician, take the newest service year
on file. (A line dated after its own payment never sets the newest year.) Then, in this order:

1. **The plan's own price.** 20 or more of its own full-price lines, at least 60 percent (`FULL_SHARE`) at one amount,
   read by `detect.full_rate`. Shown as its price. If its price list says another amount: "4% under the price list it
   shares".
2. **No one price.** 20 or more lines that do not agree. No price, no percent, no gain. The page shows the amounts, how
   many lines had each and in which months, and the middle half. It does not fall back on the list: the plan's own
   lines say otherwise. Two amounts that do not overlap in time read "$61.10 until March, $74.00 since April".
3. **Its price list's price.** Detection's own record for the list (`det.yard`), backed by 20 lines
   (`det._backed`) and 60 percent. Used only if at least half of the plan's own lines, where it has any, are at that
   price. The page says "from the price list it shares".
4. **Few payments.** 5 to 19 lines: the usual amount and the number of lines, in gray, never compared.
5. Under 5: nothing.

If the newest year ends at step 4 or 5, try the year before, and name the year. In January most codes read 2026 until
2027 has 20 payments. That is right and the page says so.

**Physicians, PAs and NPs.** For a clinician's own service (`detect.professional_service`) the two are kept apart. The
physician price is read as detection reads it: on every line not known to be a PA's or NP's, and on the physicians'
lines alone where those do not agree. The list's price for a PA or NP is what detection would hold one to
(`det._np_rate`). For a drug, a supply or a lab code the clinician does not change the price, so all lines are read
together ("Any").

**Lines that name no clinician.** Where the 837 names one and detection has read it (`_np_by_837`), that is used.
Otherwise the line joins the row whose price it was paid (within 1 percent, `SAME_BAND`): the physician's or the PA's.
If it matches neither, it stays in a row of its own, "clinician not named": counted, never compared.

**Office and facility.** `codes.pos_class`. The surgery center's own claims (`ema_reports.is_facility_claim` on the
claim id) are a third place, "Surgery center's own fee": shown, never compared with a clinician's fee. If such lines
sit behind a facility price of a list, the map reads that price without them and counts how often it had to.

### 3.4 How much is needed before a figure is shown

| Figure | Needs |
|---|---|
| A plan's name | 11 patients |
| An amount for a code | 5 lines, marked "few payments" under 20 |
| A price that is compared, printed, downloaded or given to Ask | 20 lines, 60% at one amount, 11 patients |
| A plan's percent or gain | Prices compared on at least half of its services money. The share is always shown beside it |
| "Your other insurers" | 3 other insurers with a price for the code |
| "Since last year" | A price in both years, read the same way (3.8) |

20 lines and 60 percent are the detector's own bar for calling a payment short (`_backed`, `FULL_SHARE`). A price the
worklist would not rely on is not one to take to a meeting.

### 3.5 The year's money

`insights.fee_months` on `detect.feed_date`: the 12 full months of payments before the newest one, the same months
"Your fees" uses. Payment months are complete as soon as the feed is; service months take weeks to fill. Allowed
dollars are detection's (`allowed_cents` after `load`, which corrects the payers that report allowed equal to paid).

### 3.6 Medicare's fee

- `mpfs.medicare_amount` for the price's own year, for the place, averaged over the states the plan's lines were seen
  in (`det._office_state`). A line whose office nothing places takes the mix of the others: Kentucky and Indiana are
  about 1 percent apart.
- 85 percent of it for a PA or NP, rounded to the cent, for a clinician's own service. That is Medicare's own rule.
- Where the table has no fee (26 and TC, some codes), what Medicare paid the practice for it (`det.medicare_yard`),
  marked "what Medicare paid you". Where there is neither: no comparison. The table begins in 2025.
- A price under a quarter or over four times Medicare's fee is not compared. It is nearly always not the same thing
  (a facility's own fee, a count of units). Those codes are named in the fold.
- **The end-to-end check:** Medicare's own rows must read 100 percent, PAs and NPs too (against their 85 percent). If
  they do not, units, state, place or type of clinician is wrong somewhere, and no other percent can be trusted.

### 3.7 The practice's other insurers

For each code, place and type of clinician: the price now of every other insurer of the same kind (commercial with
commercial, Medicare Advantage with Medicare Advantage), **each insurer once**, at the plan it allowed most on. Take the
middle one; with an even number the lower of the two (`detect.middle_amount`'s rule). At least 3. The insurer itself is
never in it, whichever of its plans is looked at.

### 3.8 The percent, the gain, and the change

For each code row *c* that has a price *P* and a comparison price *Q*, with *A* the money the plan allowed on it in the
year:

- **Percent** = sum of A / sum of (A x Q / P).
- **Gain** = sum of A x (Q / P - 1). Q is never above the practice's own average charge a unit on those lines, since a
  payer pays the lower of the two. Rows held at the charge are marked "this is your own charge: raise your fee first".
- **Below** and **above** are the two halves of the gain, always shown.
- **The insurer's part** = gain x (what the plan paid / what it allowed, over the year). The rest falls to patients.
- **Since last year** = sum of A / sum of (A x last year's price / P) - 1, with Medicare's own change on the same rows
  beside it. Only like with like: the plan's own price in both years, or the list's in both. Mixing them would show a
  cut that never happened.

Why this form: money allowed already holds the units and the multiple-procedure cuts, so a higher price moves it in
proportion. The percent and the gain come from the same sums, so they cannot disagree. The 12 months can hold services
paid at last year's price. The ratio is today's, which is the one a contract talk is about.

**A worked example** (the seven rows of the plan in 2.2, which are all it has that can be compared):

| Row | Units | Price | Medicare 2026 | Allowed | At Medicare's fee | Difference |
|---|---|---|---|---|---|---|
| 99213 physician | 640 | $70.20 | $89.52 | $44,928.00 | $57,292.80 | +$12,364.80 |
| 99214 physician | 412 | $98.12 | $127.80 | $40,425.44 | $52,653.60 | +$12,228.16 |
| 17000 physician | 380 | $47.10 | $61.33 | $17,898.00 | $23,305.40 | +$5,407.40 |
| 99213 PA or NP | 300 | $59.67 | $76.09 | $17,901.00 | $22,827.00 | +$4,926.00 |
| 88305 any | 260 | $52.00 | $65.08 | $13,520.00 | $16,920.80 | +$3,400.80 |
| 11102 physician | 210 | $74.10 | $87.35 | $15,561.00 | $18,343.50 | +$2,782.50 |
| 17110 physician | 95 | $112.00 | $101.46 | $10,640.00 | $9,638.70 | -$1,001.30 |
| **All** | | | | **$160,873.44** | **$200,981.80** | **+$40,108.36** (80.0%) |

**What the gain is not**, said on the page: not an underpayment, not appealable, not a forecast, and not all from the
insurer. Denied services are not in it. Short payments are not in it (they are on the worklist). Codes the owner never
pursues (`actions.owner_codes`) are left out, as "Raise the rates" does today.

### 3.9 Open short payments

The items of `detect.RATE_SIGNALS` in Work now, each on exactly one plan: the plan of its line, or for a review of
several claims the plan with most of its lines. Status and money are read live from `findings`, so the page always
agrees with the Worklist. Items waiting for an answer are counted beside them. The contract questions
(`CONTRACT_RATE_GAP`, `MA_BELOW_MEDICARE`) are listed under the price list they were made for, with: "These add up every
year on file. The figure above is one year."

### 3.10 Networks

Decision: keep the code's default for the owner's open question 7. The map shows price lists and never calls one a
network, in or out. Two price lists at one insurer are two sets of prices: they can be two networks, two products or
one employer's own deal, and the 835 does not say which. The signs phase 1 prepared (`insurer_key.signals_of`,
`oon_level`) stay unused in version one. A page that says "out of network" and is wrong sends someone to argue with an
insurer about nothing. The fold in 2.9 says what cannot be known.

---

## 4. The data (question 3)

### 4.1 Tables

New module `remitwatch/insurer_map.py`. Every table starts with `imap_` and is rebuilt whole each time. On the server's
store only.

```
imap_plans        one row a plan or fold                                              200 to 400 rows
  plan_id TEXT PRIMARY KEY, insurer_id TEXT      12 hex characters each (5.2)
  insurer, lob, kind, negotiable ('yes' 'rarely' 'no'), ptype, name, short_name TEXT
  payer_names TEXT              JSON, at most 8, each with 11 patients of its own; empty for a fold
  list_id TEXT                  NULL for a fold across price lists
  fold TEXT, folded INTEGER     '' or the step of 3.2, and how many plans it holds
  patients INTEGER, first_month TEXT, last_month TEXT

imap_uses         one row a plan and use (3.1): the page's "Every line accounted for"     about 3,000
  plan_id, use                  PRIMARY KEY (plan_id, use)
  lines, paid_cents             every line on file
  year_lines, year_charge_cents, year_allowed_cents, year_paid_cents, year_patient_cents    the 12 months

imap_lists        one row a price list                                                 50 to 150
  list_id TEXT PRIMARY KEY, base TEXT, name TEXT, apart INTEGER, plans INTEGER

imap_list_prices  detection's own record for a price list, copied, every year on file    10,000 to 30,000
  list_id, year, code, part, place     PRIMARY KEY of the five
  price_cents, lines, share, lines_all, middle_cents, pa_np_cents, pa_np_how

imap_cells        one row a plan, code, part, place and type of clinician               10,000 to 70,000
  cell_id INTEGER PRIMARY KEY, plan_id, code, part, place, clinician    UNIQUE (the five)
                                part '' '26' 'TC'; place 'office' 'facility' 'center';
                                clinician 'physician' 'pa_np' 'any' 'unnamed'
  group_name TEXT               'services' 'drugs' 'skin' 'radiation'
  year_lines, year_units, year_charge_cents, year_allowed_cents, year_paid_cents, year_patient_cents
  price_year, price_cents, price_from ('plan' 'list' 'differ' 'few' 'none'), price_lines, price_share, list_cents
  last_cents, last_list_cents
  medicare_cents, medicare_last_cents, medicare_next_cents, medicare_from ('published' 'paid')
  few_patients INTEGER          1 when fewer than 11 patients are behind it: on screen only
  + index (code, place, clinician)

imap_lines        the lines behind the prices and the year's money, about 24 months     300,000 to 400,000
  cell_id, year, per_cents, line_key    PRIMARY KEY of the four, WITHOUT ROWID
  priced INTEGER, npi TEXT (NULL unless it is a person's), office_id INTEGER

imap_offices      EMA's location names and their state                                 under 20
imap_items        finding_id PRIMARY KEY, plan_id, list_id, code, signal                hundreds
meta              imap:info, imap:error, imap:key
```

`imap:info` holds: the map's version, detection's version and run id, when it was built, the 12 months, the newest
service year, the newest payment, totals, the checks' counts and the seconds taken. Counts, dates of the feed and
dollars only.

Why a table of lines: a price has to lead to its lines (rule: a person can check any item in under two minutes). A
line's plan and its amount a unit are detection's work and cannot be worked out again in SQL. Only the store's line key
is kept, never a claim id. The amounts behind a price and the clinician and office table are read from it when asked.

### 4.2 When it is built

In `detect.run_detection`, on the server, between the run and the `del det` that frees it:

```python
det = Detector(store, run_id)
det.keep_rate_lines = not skip_activity      # new: _build_yardsticks then keeps the two arrays it makes anyway (about 5 MB)
summary = det.run()
if not skip_activity:
    insurer_map.refresh(det)                 # new: never raises, writes only its own tables
del det
```

Two more changes in detection, neither of which changes what it decides: the test inside `_on_patient` becomes a
function (3.1), and so does the reading of one price from its counts, now the body of a loop in `_build_yardsticks`
(which lines, `full_rate`, the fallback to physicians' lines, the PA and NP level). The map calls that same function on
a plan's own lines, so there is one reading of a price and not two.

Do the two arrays still fit the lines when the run ends? A search of `detect.py` at a8a71d8e says yes: `self.lines` is
filled only in `load`, and a line's allowed amount, place, rank, plan and type of clinician are set in `load` and at
the start of `build_baselines`, before the prices are read. Nothing touches them later, and nothing the map reads
(`adj`, `standing`, `yard`, `yard_obs`, `claim_location`, `_np_by_837`) is let go during the run. The builder should
still assert it (same length, and check 2 of 4.4).

The serverless cycle builds its own `Detector` and never calls `run_detection`, so nothing changes there.

`refresh(det)` is a step of the run's log (`runlog.current()`), so its time and memory are in the manifest. It works in
this order: (1) one pass: each line's use, plan and row, with the sums; (2) one query over `claims` for patients, held
as hashes in sets for as long as the count takes; (3) folds; (4) a second pass for the amounts of the rows with 20
lines or more; (5) prices, Medicare's fee; (6) the checks of 4.4; (7) one write transaction that replaces every `imap_`
table and `imap:info` together.

### 4.3 How it stays right when detection changes

- It is made from the run that just finished, by that run's rules. Any change to a file in `detect.RULE_FILES` changes
  `DETECT_VERSION`, the pipeline analyses again, and the map is made again in the same step.
- `insurer_map.py` itself is **not** a rule file: it decides nothing. Add it to `NOT_RULES` in
  `tests/test_rule_files_cover_the_deciding_modules.py` with that reason. Otherwise a change to the page would make
  every item be decided again.
- When only the map's own `VERSION` changes, `insurer_map.stale(conn)` joins the pipeline's `analyse` condition. It is
  true only if neither the built tables nor the last failed try carry this version, and never in a cycle that has put
  off its optional steps ("activity"). Without the second half a build that keeps failing would start a full analysis
  every cycle.
- The edit to `detect.py` re-analyses once at release, so the first map is made without anyone pressing anything.
- Readers check `imap:info` against the newest `detection_runs` row and say so when the map is behind (2.8).
- The archive pass runs after detection in the same cycle, so the map can count lines the archive moves out minutes
  later. The next build corrects it. The check in 9.4 therefore runs on a copy taken before that pass, or allows for it.

### 4.4 Checks inside the build (a failure saves nothing)

1. Lines and paid cents by plan and use equal a direct SQL total of the standing lines, and the hidden copies make up
   the rest of the store.
2. For every key of a year the archive has not locked, the lines counted for a price equal `det.yard_obs`. This one is
   recorded with its count and does not stop the save. The tests hold it at 0.
3. The rows' money adds up to the plans' money, by use.
4. Every `imap_items` row has one plan.

### 4.5 Time and memory

I timed the passes and the write on 600,000 invented lines (`/tmp/claude-0/s/878973820359/scratchpad/imap_bench.py`:
nothing of the repository's code, no real data). The machine was busy (load about 10 on 4 processors) and the script
ran at the lowest priority: **14 seconds in all**, 5 of them the write of 384,000 line rows, which take 20 MB on disk.
It used 130 MB on top of the lines, part of it one sorted list the build does not need to make.

What that timing leaves out: each line's office state, its adjustments, the query for patients, the price readings. My
estimate for the real step is 20 to 30 seconds on a machine like this one, and more on a smaller server: measure it on
a copy of the store before anything else is tuned. If it is over 30: first drop `imap_lines` to the 12 months, then
make it one pass by service year. Detection's own peak was 962 MB at about 420,000 lines (from the repository's notes).
The map starts after the run is saved, so clear what only the run needed (`findings`, the note and EMA structures)
before it starts, and the peak may not move at all. The run's manifest has both numbers per step.

The write holds the store's write lock for about 5 seconds. Readers are not held up (the store is in WAL mode). A
person's press waits, and every writer in `api.py` already waits 30 to 60 seconds before it gives up.

### 4.6 It can never fail the run

`refresh` follows `ratebook.refresh`: everything inside one `try`; on any exception `runlog.caught(exc,
"insurer_map")`, roll back, keep the last tables, write `imap:error` with the exception's type name and the map's
version. Never a value read from a file. A guard checks the clock every 20,000 lines and stops the step at 60 seconds
the same way. It runs after detection has committed, so nothing of detection's can be lost.

---

## 5. Privacy (question 4)

### 5.1 What is never stored in an `imap_` table, shown, logged or given to Ask

An employer group's name or number, a contract class that is a code, a patient's name or number, a claim id, a check
number, the 837's employer group names, office states and ZIPs (the owner's open question 13 stays as it is). The one
thing that points at a claim is the store's line key in `imap_lines`. It stays in the store, and only 2.4 reads it.

### 5.2 How a small group is kept from pointing at one person

- **11 patients** before a plan has a name, a price or a figure of its own (3.2). Phase 1 calls a contract class a
  product's name from a product word alone, whatever the number of patients, so a named product can still be one
  patient's. The map needs its own minimum. Eleven, because Medicare's own publishing rule hides counts of 10 and under
  (from memory: I could not look it up).
- The fold's own count must reach 11 too, or it folds further. An insurer's total is the sum of the rows under it, so
  money folded out of an insurer is not in its total and cannot be found by subtraction.
- No count of patients under 11 is stored. The build keeps only the row's final number.
- A code row with fewer than 11 patients is marked and kept off the sheet, the download and Ask.
- Ids in addresses are 12 hex characters keyed with `imap:key`, 16 random bytes made once for the map.
  `insurer_key.product_id` has no key, so anyone could test a guessed group number against it: never use it outside.
- The minimum holds for each payer's name too, not only for the plan: a large plan can hold one patient's remittance
  under a name that gives the employer away.
- One case the rules cannot see: an employer that pays its own plan under its own name. `insurer_key.family_of` takes
  that name as the insurer, as the Rates tab shows it today. With 11 patients it is a row under that name; with fewer it
  is in "Small insurers". Owner's question 5.

### 5.3 What leaves the building

The printed sheet and the CSV: codes, prices, units, one patient count (11 or more). Logs and the diagnostic bundle:
counts, seconds and dollars. `diagnose.store_layout` lists the new tables with columns and row counts, which is fine.
A test plants invented names, group numbers and codes and searches every `imap_` table, answer, log line and the CSV for
them, as `tests/test_runlog.py` does.

---

## 6. Endpoints, password, Ask, the serverless site (question 5)

### 6.1 The password: the owner's, for all of it

`Depends(require_owner)`, as the Providers tab. Three reasons: 2.3 shows what a named clinician is paid; the page is the
practice's negotiating position; and some contracts forbid passing prices around. The app already hides how many lines
a rate rests on when that is one clinician's volume (`_solo_rate_groups`). Billers keep what their work needs: the Rates
tab and the usual price on each item.

Ask is different, by the owner's own decision of 7 Dec 2026: it answers anyone signed in, clinicians' figures included.
So staff can get these figures by asking. I followed that decision. It is question 1 in section 10.

### 6.2 Endpoints: `remitwatch/api_insurers.py`, all GET

| Path | Answers |
|---|---|
| `/api/insurers?against=medicare&pct=100&show=negotiable` | the list, the lead, the accounting table |
| `/api/insurers/plan?plan=` | one plan: figures, code rows, changes, items |
| `/api/insurers/code?code=&place=&clinician=` | one code at every price list |
| `/api/insurers/who?plan=&code=&part=&place=&year=` | clinicians by offices, and the amounts with their months |
| `/api/insurers/lines?plan=&code=&part=&place=&clinician=&year=&amount=&who=&office=&page=` | the lines at one amount, for all or for one clinician (`who`, the Providers tab's id) at one office |
| `/api/insurers/sheet?plan=` or `?insurer=` | the meeting sheet, both halves |

- `against` is `medicare`, `others` or `plan` (with `with=<plan id>`). `pct` is 50 to 300 and only for `medicare`.
- Requests name a plan, code, place, clinician and office (by its name), **never a `cell_id` or an `office_id`**: a
  rebuild gives them new numbers, and a page left open would then show another code's lines.
- Each endpoint reads inside one read transaction, so a rebuild in the middle cannot mix two maps.
- An unknown plan is a 404 with "This plan is not in the newest figures. Go back to all insurers."
- A refusal is 403, 429 or 503, never 401, as `require_owner` does now. `api()` in `index.html` sends the owner's key
  only to listed paths: add `insurers` to that pattern, or every call is refused.

**The shapes** (fixed in unit 0 so the units can be built apart):

```
PlanRow   plan_id, insurer_id, name, insurer, lob, kind, negotiable, ptype, list_id, list_name, fold, folded, patients,
          year_allowed_cents, share, compared_cents, compared_share, pct, others_pct, others_n, change, medicare_change,
          gain_cents, below_cents, above_cents, insurer_part_cents, open_n, open_cents, waiting_n, note
CodeRow   code, family, part, place, clinician, group, units, allowed_cents, price_cents, price_from, price_year,
          price_lines, price_share, list_cents, last_cents, change, medicare_cents, medicare_next_cents, medicare_from,
          against_cents, pct, others_cents, others_n, gain_cents, at_charge, few_patients, amounts, note,
          contract_cents (always null for now)
Every answer   ready, message, built_at, months: {from, to, n}, price_year, behind: {map_run, newest_run} or null,
               against: {kind, pct, plan_id, words}
```

### 6.3 Ask

`remitwatch/ask_insurers.py`, one tool, `insurers`, four views: `list`, `plan`, `code`, `changes`. It calls the page's
own readers, so its figures are the page's. It returns only prices that may be printed (20 lines, 11 patients), plan
names as the page shows them, no NPI, no claim, no finding id, and never the lines of 2.4. Register it in
`api_chat.TOOL_MODULES`, `BLIND_TOOLS` and `SCREENS`, and give the prompt one sentence: what a plan pays, is it under
Medicare, who pays least. `ask_query.TABLES` does not list the `imap_` tables, so a free query cannot go around the
minimums.

A fact for the lead: a question to Ask can read `exposure.plan` and `claims.contract_class` today, which hold raw
contract classes, and neither column is in `ask_query.PHI_COLUMNS` or `NEVER_COLUMNS`. (Group numbers are: they are read
only where the site shows names.) That is older than this feature. It should be decided, not inherited.

### 6.4 The serverless site

`runtime.serverless()` makes every endpoint answer `ready: false` with the sentence of 2.8. No entry in
`SERVING_TABLES`, no change to `SERVING_BUILD` (a test pins it), no work in its cycle. "Raise the rates" there keeps
today's figures (7).

---

## 7. No two pages that disagree

| Page | Today | After |
|---|---|---|
| Bigger wins: Raise the rates. Contracts: Every payer against Medicare. Ask: vs_medicare | `insights.contract_levers`: last calendar year, usual rate x number of lines, against what Medicare paid | The same function reads the map: the same months, percent and dollars as the Insurers list, added up by insurer and line of business. Its words name the months. Where there is no map (serverless, or not built) it works as today and says which year |
| Overview: "Contract gap vs Medicare" | The contract items, every year on file added up | Same number. The small print becomes "every year on file; one year is on Insurers" |
| Contracts: the heat table, Payers and rates | `payer_rates` | Same. A line links to Insurers for plans. Both come from detection's records, so the main price list agrees. The check in 9.4 counts any that do not |
| Rates | `ratebook`: averages by payer name | Takes detection's correction for payers that report allowed equal to paid (a known gap). One line on top: "This tab averages every payment under a payer's name. For each plan's price, open Insurers." |
| Worklist | The short payments and contract questions | No change to any item, state or amount |
| Providers, Calculator | Their own | No change |

Why the first row is part of the feature and not left for later: without it the owner sees two percents of Medicare for
the same insurer on the day of release. The old one counts lines and not dollars, so it overstates second procedures.

---

## 8. The practice's contract fee schedules (question 6)

Not in version one. What is fixed now, so that adding them needs no rebuild: the answers already carry
`contract_cents`; the page already names its prices "what it paid"; and the keys a fee is matched on (plan, price list,
insurer and line of business, code, part, place, type of clinician, date) are the map's own.

**Until one is on file** the plan page says: "These are the prices this plan paid. Your contract's own fees are not on
file, so this page cannot say whether it paid what it agreed to. Kentucky law lets you ask the insurer for its fee
schedule." (KRS 304.17A-577 is marked unverified in docs/RESEARCH_DOMAIN.md: check it before this sentence is shipped.)

**What to accept**
- A CSV or an Excel file with a code, a fee, and if given a modifier (26, TC), an office fee and a facility fee, a
  start date. The person says which column is which; the software shows ten rows back before anything is saved.
- A rule in place of a list: "115 percent of Medicare's 2024 fee", with exceptions by code or family, a rate for PAs
  and NPs, and what is paid for a code not on the list.
- A PDF is typed in or turned into a CSV by a person. Reading it with AI needs a new decision of the owner's: the
  project's rules list what AI may do, and this is not on the list.

**Tables of their own**, never touched by the map's rebuild, since they are a person's work: `contract_schedules`
(insurer, plan or price list or line of business, list or rule, start and end, source file's name, who confirmed it and
when) and `contract_fees` (schedule, code, part, place, type of clinician, cents).

**How a fee is matched to a price**: the schedule confirmed for the plan; else for its price list; else for the insurer
and line of business. Then the date of service inside its dates. Then code, part, place and type of clinician; no PA
fee means the schedule's PA percent, and no percent means no match. Two schedules that fit equally well: neither is
used, and the page names both. A fee is never guessed from a near code or a near year.

**What it adds**: a fourth comparison, "your contract"; a Contract column; on the plan page "Paid under your contract on
14 codes". Before a schedule is confirmed the page shows how it fits: how many of its codes the practice bills, on how
many the usual price equals the fee, is lower, is higher. If most differ, the schedule is probably another plan's.

**Not in it**: detection does not judge a payment by a contract fee until the owner says so. That changes items, so it
is a separate step with its own tests and its own yes.

---

## 9. The build (question 7)

### 9.1 Units

Each unit owns its files. Nobody else edits them.

| Unit | What | Files it owns |
|---|---|---|
| **0. The frame** (first, alone) | The table definitions, constants, `info`, `stale`, `ensure_schema`, a `refresh` that does nothing yet. The shapes of 6.2 as text. An invented practice in two forms: remittance files for the build, and ready-made `imap_` rows with their expected answers for everyone else (five commercial insurers, so that "your other insurers" has enough; two Medicare Advantage plans; Medicare in both states; a Medicaid plan; a second payer; two offices, two physicians, a PA, an unnamed clinician). The names `insurers` in `shell.js` NAMES and `api_chat.SCREENS` (a test keeps them equal, so they must land together) | `insurer_map.py`, `tests/imap_world.py`, `tests/imap_answers.json`; one line each in `shell.js`, `api_chat.py` |
| **1. The build** | 3.1 to 3.6, 4, 5.1, 5.2 | `insurer_map.py` (from unit 0), `detect.py` (4.2 only), `pipeline.py` (`analyse`), `tests/test_insurer_map.py`, the `NOT_RULES` list |
| **2. The readers** | 3.7 to 3.9, the shapes | `insurer_map_read.py`, `tests/test_insurer_map_read.py` |
| **3. The endpoints** | 6.1, 6.2, 6.4 | `api_insurers.py`, two lines in `api.py`, `tests/test_insurers_api.py` |
| **4. The page** | 2, and the Overview's small print in 7 | `static/insurers.js`, `index.html`, `shell.js`, `providers.js` (unlock words, `OWNER_TABS`, `pvForget`), `rw.css`, `tests/insurers_view_check.js`, `test_shell.py`, `test_desk.py`, `test_style.py` |
| **5. Ask** | 6.3 | `ask_insurers.py`, `api_chat.py`, `tests/test_ask_insurers.py` |
| **6. Agreement** (after 1 and 2 are merged) | 7 | `insights.py`, `ratebook.py`, `ask_rates.py`, `static/rates.js`, `static/today.js`, `static/desk.js`, their tests |
| **7. The check** (by someone who built none of it) | 9.4 | `scripts/check_insurer_map.py`, `tests/test_check_insurer_map.py` |
| **8. Documents** (last) | README, ARCHITECTURE, OPERATIONS, TROUBLESHOOTING, one line in CLAUDE.md's map | those |

Order: 0; then 1, 2, 3, 4, 5 and 7 at the same time; then 6; then 7's run on a copy of the store; then 8; then the
release. No new setting is needed. `detect.py` is being changed by others now: keep unit 1's edit there to the four small
changes of 4.2, in a commit of its own, made late and merged first.

### 9.2 Tests every unit needs

Invented data only, on both store kinds (the server's file and the compact in-memory image) where the code runs on a
store, in the four environments. Each fix broken on purpose once, to see its test fail. SQL no newer than SQLite 3.40,
and no outer table named inside a subquery's ORDER BY (3.45).

### 9.3 Tests by unit

**Unit 1**
- Accounting: every use of 3.1 present in one invented store; lines and cents equal a direct SQL total and
  `rate_book_recon`'s total; a remittance sent twice; a line whose remittance is missing. A build made to lose one line
  saves nothing and keeps yesterday's tables.
- It only reads: a dump of every other table is the same before and after `refresh`; `run_detection` gives the same
  findings, rates and exposure as the commit before it, on the invented stores the detector's own tests use; an exception, a full disk and the 60 second stop each leave a finished run.
- Prices: equal to `det.yard` for a list; a plan 4 percent under its list shows its own; with 12 lines of its own that
  contradict the list, no price; lines that agree on nothing; two amounts split in time; PA and NP prices from
  `_np_rate`; an unnamed clinician at each of the two prices and at neither; 26 and TC; the surgery center's own claim.
- Money once: paid, reversed, paid again; on the patient's deductible, then answered again (counted once, as
  `replaced` and then its new use); taken back in part.
- Medicare: each state, both, unknown; a facility; 85 percent rounding; 2024; a code not in the table; a price five
  times the fee. Medicare's own rows read 100 percent.
- Dates: the first week of January; a service on Feb 29; a service in December paid in January; a line dated 2099;
  fewer than 12 months; a feed that stopped in the summer.
- Privacy: 10 patients fold and 11 do not; each step of the fold, the last one too; an insurer's total is the sum of its
  rows; a payer's name with one patient on a plan with 400 is not
  stored; planted group numbers, codes and names are in no `imap_` table; ids change when the key does.
- Odd input: an empty store, one line, no payer name, a payer name in another alphabet, negative and zero amounts, 999
  units, a malformed service date.
- `stale` never asks for a second analysis after a failed build or in a cycle that put off its optional steps.

**Unit 2**: the table of 3.8 to the cent; a plan above the comparison; the cap at the charge; the middle of 2 (none), 3
and 4 insurers; an insurer with two plans counted once; a never-pursued code; government payers show no gain; own price
this year against list price last year is not a change; every total equals the sum of its rows; an item on one plan only,
and all plans together equal the Worklist's count; the sheet holds no other insurer, no clinician and no `#`.

**Unit 3**: each route without sign-in, without the owner's password, with a wrong one; serverless; not built; behind;
an unknown plan; bad numbers; a rebuild between two reads of one request; two readers at once.

**Unit 4**: the node check renders `imap_answers.json` (list, plan, clinicians, lines, one code, sheet, each case of
2.8); the CSV and its guard; the lock drops the page's data; the browser checks at the four sizes of docs/DESIGN.md,
light and dark; `STYLE_ATTRS_MAX` does not go up; `test_shell.py`'s Owner group and the lock button's words are updated.

**Unit 5**: every figure equals the reader's; nothing under 20 lines or 11 patients; no id of any kind; the serverless
answer. **Unit 6**: `contract_levers` equals the Insurers list to the cent, and still passes its old tests without a map.

### 9.4 How to check the result against the store independently

A script that imports nothing of `detect`, `insurer_key` or `insurer_map`: only SQL and `mpfs`. On a copy of the store:

1. Lines, paid cents and the 12 months' allowed cents, straight from `lines`, `claims`, `transactions`. Two differences
   are expected and must be counted, not waved through: detection raises the allowed amount where a payer only repeats
   what it paid, and the map leaves replaced payments out of the year. `exposure` (status 1 and 19, a code, a charge) has
   the first and not the second, so it is the bridge between the two totals.
2. 60 random prices, a third of them small plans: list the amounts behind each by its own SQL and compare. (59 checked
   and none wrong is what it takes to say at least 95 percent are right.) Have a person hand-check ten from the page:
   under two minutes each.
3. Medicare's own rows at 100 percent, by state, place and type of clinician.
4. The gain of the five largest plans worked out again from the downloaded CSV alone, in a spreadsheet.
5. `payer_rates` against the main price list of each insurer: count the differences, explain each kind.
6. Detection's tables with and without the map's step: the same, byte for byte.
7. The map built twice from the same store: the same.
8. Seconds and memory from the run's manifest.

No judge read is needed. If the owner wants one, it needs their yes.

### 9.5 Six counts to take first

I had no data. Someone with a copy of the store should take these before unit 1 is finished, since they can change the
design: how many plans are left after folding; the share of the year's allowed money that gets a price; the share of
lines in each use; the share of lines that name no clinician; how many facility lines are the surgery center's own
claims; how many cells have 20 lines. If less than about 70 percent of the money gets a price, look at `few` and
`differ` before building the pages.

---

## 10. Questions only the owner can answer (question 8)

| # | Question | Built until answered |
|---|---|---|
| 1 | Who may open Insurers? Ask answers anyone signed in, by your earlier decision. Should it give these prices to staff too? | The page: your password. Ask: everyone signed in, as decided |
| 2 | Which comparison should open first? | Medicare's published fee, 100 percent |
| 3 | May the page to hand over ever name another insurer's price? | Never |
| 4 | Should skin substitutes, drugs and radiation stay out of the headline? | Yes, in a table of their own |
| 5 | Is 11 patients the right minimum before a plan is named? And may an employer that pays its own plan under its own name be a row? | Yes. Yes, with 11 patients, as the Rates tab shows it today |
| 6 | Bigger wins and Contracts take the map's figures (12 months of payments, dollars, by plan). Their numbers will change on the day of release. Is that all right? | Yes |
| 7 | Can you send your contracts' fee exhibits? Which insurers first? May AI read a PDF one? (Open question 3) | None on file. No AI |
| 8 | Should the page say when a clinician looks out of network with a plan you are in? (Open question 7) | It says nothing about networks |
| 9 | What should an employer plan paid through two companies be called? (Open question 11) | "Insurer, line of business, group #a1b2c3" |
| 10 | Do you want to give a coded plan a name of your own ("the school district's plan")? | Not yet. It keeps its `#` label |
| 11 | Decision 6, as narrowed in round 6 (a large product leaves its type only when its prices differ): is that right? It decides which price lists the map shows | As built |

---

## 11. Later, and what I could not check

**Later, in the order I would do them**: contract fee schedules (8); a name of the owner's own for a coded plan; alerts
by plan (a price rise, a price cut, a new plan), found where there is volume and then broken down by plan; the signs of
a clinician not loaded on a plan (`signals_of`), once question 8 is answered; the surgery center's fees against
Medicare's own for it (`ascrates`); one contract question per plan in place of one per code and year, which changes
items and needs the owner's yes; retiring the Rates and Payers and rates pages into this one.

**What could prove this wrong**
- **Few plans may have 20 lines on enough codes.** Then most rows lean on their price list. 9.5 shows it early.
- **Remittances that name no clinician** weaken the physician and PA split. The rule in 3.3 stays on the safe side: it
  counts the money and does not compare it.
- **A facility price may mix two things** (the clinician's fee and the surgery center's). 3.3 and 3.6 guard against it.
- **The detector is changing this week**: prices up to 5 percent apart are now one price list, and small short payments
  are settled by the plan's own price (`_price_in_doubt`). The map's own-price rule was written for that. If the rule
  moves again, unit 1 has to read it again.
- **I did not measure** the real step's time or memory, the number of plans, or any figure on real data. The rows
  counts in 4.1 are estimates; the 14 seconds in 4.5 are a timing on invented lines.
