# The charge chain: one reconciled record per charge (design)

Written 2 Dec 2026, against release 2 (`wip/integ` at 291bc03, worktree `scratchpad/fx/integ`); while it was written the
mends of guards DE, ML and JLM merged into `wip/integ` (dc07152), and the design names their changes where they touch the
record (section 8). Built on the two maps in
this folder (`code_map.md`, `data_map.md`) and on new measurements made for this design on a private in-memory copy of
`w3/r2_on_world3.sqlite` (release 2's two cycles on world3: every 837 read at READ_VERSION 4, EMA's reports as of
2026-11-20). The scripts are in `chain/design_scripts/` (d00 to d04; no data in them). The copy was made with the SQLite
backup API into the process's own memory (the disk had about 1.5 GB free, too little for a 1.3 GB file copy beside the
other units' work); it lived only as long as each script and left nothing on disk. Everything below is aggregates: counts,
dollars, shares, seconds, megabytes. No row, id, name or date of one claim appears. Examples with amounts are invented.

---------------------------------------------------------------------------------------------------------------------

## 0. In one page

**What it is.** One record per charge, built from the four feeds at the start of every analysis, on both hosts:
- the charge is one billed service line, named by the 837's line control number (REF*6R, EMA's bill item), which every
  send of the line repeats and which the 835 echoes on 85% of its lines;
- its history in date order: each 837 send (original, sent again, corrected, voided, to the second and third payer, what
  each was asked to pay), each 835 answer (paid, denied with its reasons, adjusted, reversed, taken back), each EMA posting
  (payment with its check, contractual, write-off, the patient's money, transfers), the A/R row and its note's facts, and
  the work people did in RemitWatch;
- its money, reconciled to the cent: billed = insurer paid + patient paid + contractual + written off + open, plus or
  minus credits. A dollar that does not reconcile is a gap with an amount and a named reason;
- its position: paid in full; owed, by whom (this payer, the next payer, the patient) and how much; worked and waiting for
  which answer since when; needs work now; or "can't check", with what is missing.

**Who decides what.** The record decides money facts only (rules, no AI). `states.py` stays the one place an item's state
is decided: it reads the record instead of gathering its own facts per item, and its eight "paid" computations and its
several "worked" computations become one reading of the record. A person's decision is never overwritten.

**What the measurements say** (section 14 has the tables):
1. The joins hold. 84.9% of the 835's lines find their charge by the line control number, 96.9% with bill + date + code as
   the fallback; the 837's keyed patient ties 14,539 of the 15,156 EMA lines EMA's link map leaves without a bill, and
   980 of the 1,234 A/R patient rows that carry no claim link. Today no rule joins on the line control number, only the
   never-answered pass reads the 837's keyed patient, and nothing ties A/R rows by name.
2. The money reconciles. With EMA's insurer money from checks no 835 carries counted as "paid, proof in EMA only", about
   97% of the services with an 837 charge and an EMA line reconcile to the cent; the rest carry named gaps.
3. The record is not a "handled" detector. Read conservatively, as this design does, on release 2's billers' list (3,222
   items): 28 items ($4,656) close with money proof that came after their listing (no item the reviewers judged right among
   them), 3 close as voided, 23 ($2,361) wait on work done on their own charge (4 of them judged right: hand check), 59
   stay on Work now with the work and the newer answer shown, and 12 items held today by A/R work on another line of their
   bill come back to Work now. The 59 of 179 reviewer-judged "handled" items with nothing in any feed stay a person's
   catch (one click, the miss record).
4. Money owed that no item lists is small where the record is sure: 234 services still open ($14,504 owed; 178 of them,
   $12,585, to list, the 56 short ones counted) and 415 closed in EMA with no payment and no decision ($26,791). Larger sums are the owner's questions (G2211, 77600: $154,965) or
   depend on the payer's product rate (paid short: up to $241,551).
5. Cost. Built set-based in SQL, the whole chain takes 33 to 53 s on this shared machine (about 60 to 90 s on the
   serverless host, which runs 1.75 times slower), needs a scratch database of 21 to 176 MB (by the number of chunks) and
   15 to 122 MB of Python memory, and keeps 44 MB (18 MB compressed) for all 316,597 charges. Built with Python
   dictionaries instead, it needed 1.9 GB: that design is ruled out. On the serverless host the chain needs its own
   invocation before detection.
6. Determinism. Builds at 1, 3 and 8 chunks of bills, on the server's store and on the serverless image's shape, kept
   byte-identical rows for every charge (one hash of all 316,597 rows).

**What it will not do.** It will not take an item off the list because "something happened" (the data map: such facts
also follow 9% of right items and reach under half of the handled ones). It holds an item only while an answer to work on
its own charge is pending, closes only on money that reconciles, and shows everything else.

**How it is built.** Ten units in six waves (section 15): one key module, the chain core, then the hosts, the drawer and
the money checks in parallel, then the states reader and the detection reader in parallel, then money owed with no item,
then the docs. Every unit: failing tests first on both store kinds, break checks, the four environments, the gold check.

---------------------------------------------------------------------------------------------------------------------

## 1. The owner's words, read as requirements

| The owner (2 Dec) | What the record must do | Where |
|---|---|---|
| "I don't want a single claim to be 'already worked' when somebody checks" | Hold an item while an answer to work on its own charge is pending; show every dated step so a person sees the work in under two minutes; never hold it on another line's work | 6.2, 7, 10 |
| "there should be no money left on the table either" | Every charge the record shows owed is either on an item, waiting on work, the owner's question, or counted with the reason it is not listed | 9 |
| "anything that actually needs to be worked should be worked" | A newer payer answer ends a wait at once; a wait never passes the deadline; nothing leaves Work now without proof | 6.2, 7 |
| "[the 837] should be fed in the same way you read the 835, AR, production reports ... part of the algorithm to figure out what's been paid and what still needs to be worked" | The 837 line is the charge's identity and its billed side: units, modifiers, what each payer was asked, resends and corrections tie by line, not by bill + date + code | 2, 3, 5 |
| Worked once is never done | Work only sets a wait; the wait ends at the payer's answer or its due day | 6.2 |
| No thresholds, no learned drops, nothing leaves the lists in secret | Fixed rules, named shares only where a rule needs one (and the same share everywhere for the same question), every move in the decision log with the record as evidence | 6, 8, 11.7 |
| Rule 1: every dollar accounted for | The identity per charge and per service, gaps with amounts and reasons, a money check every run | 5, 12 |
| Rule 3: blindness is loud | The 837 feed's freshness, EMA money with no 835 by payer and month, the facility stream, what the serverless site cannot check, all in dollars | 11.9 |

---------------------------------------------------------------------------------------------------------------------

## 2. The charge and its keys

### 2.1 What a charge is

One service line the practice billed: one patient, one date of service, one code, its modifiers and units. EMA calls it a
bill item; the 837 carries its number in REF*6R on every send of the line. Measured: all 327,332 837 lines carry an
8-digit REF*6R; each of the 307,542 numbers belongs to exactly one bill, date and code; 15,391 recur across sends (resends,
corrected claims, the second payer's claim). On 184,472 services with one charge and one EMA line, no number was ever sent
with two different charges, and EMA's charge differs from the 837's on 198 of them (209 show $0 in EMA: a charge EMA
reversed, or a line billed at $0).

### 2.2 The charge key, in order

1. **The line control number** (`lcn`), from the 837 line, or from the 835 line's REF*6R echo when the 837 is not on file
   (a bill sent before the 837 history began). An echo counts only on the same bill: a number echoed on another bill is
   ignored (rare, but a payer's typing must never move money between patients).
2. **The service with its distinguishing modifiers**, for an 835 line no line control number ties: bill + date of service
   + the code billed (SVC06 when the payer recoded, else SVC01) + the part (26, TC or whole) + the modifiers that make a
   second line another service (59, XE, XS, XP, XU, 76, 77, 91, RT, LT, 50, the finger, toe and eyelid modifiers). When
   exactly one charge of the bill has that service, the line is its answer. When several do and the modifiers do not tell
   them apart, the line answers the **service of several charges**: the record says so and no rule judges one charge of
   that service from it alone (910 lines, 0.2%).
3. **A charge of its own** for an 835 line no 837 charge answers (sent before the history or outside the feed): keyed by the
   service with its modifiers, its billed side read from the 835 (`billed_from = '835'`), its missing 837 named.
4. **An EMA-only service** for an EMA line no 837 or 835 charge reaches (the surgery center's facility claims, office claims
   missing from the 837 feed): keyed by EMA's link, date and code, its billed side read from EMA (`billed_from = 'ema'`).

Measured on the 835's 437,792 live lines (d01): line control number 371,493; bill + date + code 54,727; the same with the
modifiers 1,793; a service of several charges 917; no 837 charge 8,862 (a charge of its own). The data map's own count of
the last group is 13,791 because it also counts recodes without SVC06 (595) and date mismatches (193) as no charge: this
design ties those by step 2 where the code or date of the 835 line still names one charge of the bill.

### 2.3 The service (EMA's unit)

EMA's Production line is `(link, date, code)`: no modifier, no line id. Two charges of one code on one day share one EMA
line. So the record has two levels:
- the **charge**: its 837 sends and its 835 answers are its own;
- the **service** (bill + date + code): EMA's postings and the A/R row live here. 197,289 of the 199,938 services with an
  837 charge in Production's window hold one charge; 2,649 hold two to five.

For a service of one charge, EMA's money is the charge's. For a service of several, the identity is checked on the
service and each charge shows its own 837 and 835 money beside the service's EMA money, with the sentence "EMA posts these
charges together".

### 2.4 One `bill_of`

The bill is the claim id less its submission suffix (C017, C024 ...). It is written five times today and the copies
disagree on the surgery center's F-prefixed ids and on whitespace (code map, finding 11). The record needs one: a new
`remitwatch/keys.py` holds `bill_of`, `submission_no`, `part_of`, `unit_modifiers` and `charge_id`, with `detect.bill_of`'s
rule as the reference (an F-prefixed facility id is its own bill: the record never joins a facility claim to a clinician's
line, as the facility-twin check demands). The other four call it.

### 2.5 The charge id (safe in a log)

`charge_id` = the first 24 hex characters of SHA-256(store key salt + "|charge|" + the key of 2.2). It has the finding id's
shape, so `runlog.KEY_SHAPES` keeps it as it is (new keys `charge_id`, `charge_ids`), while the line control number and the
bill, which are patient data, never leave the store. The salt makes the id impossible to reverse from an 8-digit number.
Each host's store has its own salt, so the two hosts' charge ids differ; bundles from the two hosts compare by finding id,
as today.

---------------------------------------------------------------------------------------------------------------------

## 3. The joins: how each feed reaches a charge

Every join records **how** it was made, so the drawer can say it and the measurement can count it.

| Join | Rule, in order | Measured (release 2 on world3) | When it fails, the record says |
|---|---|---|---|
| J1 837 line to charge | its line control number; else the service with its modifiers on the send | 327,332 lines to 307,542 charges; 0 lines without a number | "billed on an 837 with no line number: tied by its service" |
| J2 835 line to charge | 2.2 steps 1 to 3 | 371,493 by number, 56,520 by service, 917 to a service of several charges, 8,862 a charge of its own | "answered for a service of several charges: which one is not on the 835" |
| J3 EMA line to service | EMA's link map (`ema_lines.bill`) + date + code; else, for a line with no bill, the 837's keyed patient (name + birth date, the same salt as EMA's `person`) + date + code when it names exactly one bill; else none | 188,249 by the map; 14,539 by the 837's patient; 45 the patient names several bills; 441 no 837 of that patient's service; 809 a bill EMA has that no 837 or 835 serves; 102 no key; facility lines apart | "EMA's line could not be tied to this charge: EMA's money is not counted here" |
| J4 A/R row to service | its claim link + date + code; else its claim id's bill + date + code; else (a row with no claim link) the 837's keyed name (`patient_key` = the A/R's `name_key`) + date + code when it names one bill | 7,254 by link; 980 patient rows and 333 insurance rows by keyed name; 963 by keyed name to no 837 service; 59 patient rows with no key; 55 with a link no service carries; 9 to several bills | "the A/R row could not be tied to this line" |
| J5 item to charges | written by detection when it raises the item (`finding_charges`): its 835 line's charge, else the services its evidence lists on its bill, else its claim's lines, else its EMA claim's lines | today, read back from evidence: 12,708 by the 835 line, 1,550 by bill and services, 361 by EMA claim, 44 by claim; 143 claim items with no charge found; the owner's pattern items (1,523) have no charge of their own and need none | an item with no charge keeps today's rules and its drawer says "no charge of its own (a pattern or a whole-claim question)" |
| J6 work to charge | an 837 send by the charge's own line number; the payer's reversal of an answer on the charge; an A/R note on the charge's own service; RemitWatch's work on any item of the charge; EMA's claim action on the EMA claim (claim level, said so) | the per-line A/R join moves 12 Waiting items today held by work on another line of their bill | "work on the claim, not on this line" (EMA's claim action) |

Two joins this design makes general: the 837's keyed patient for EMA lines with no bill (J3; today only the
never-answered pass reads that key, through its own bridges, and EMA's link map never does), and the 837's keyed name for
A/R rows with no claim link (J4; nothing reads it today). The first is exactly the claims nobody answered on an 835 (12,915
of the 12,978 charges reached only this way); the second is what lets the record read "moved to the patient" per line,
which the data map found impossible with the claim link alone.

Two joins this design keeps from today's code and makes the only copy: the reversal pairing (states._pair_reversals and
the ledger's: one pairing, the ledger's netting of PLB takebacks with `ledger_taken`), and the corrected claim's tie (an
837 frequency 7 or 8 whose REF*F8 equals an 835 payer claim number on the same bill; 840 of 911 do; else its reused line
numbers; else the bill).

---------------------------------------------------------------------------------------------------------------------

## 4. The history

The build keeps each charge's aggregates (section 12). The full history of a charge is assembled on demand by
`chain.record(conn, charge_ids)` with the same join rules, for the drawer, the story and the tests. Each step:

| Source | Step | Date | What it carries | Hosts |
|---|---|---|---|---|
| 837 | billed: original, sent again, corrected (7), voided (8), to the second or third payer (SBR01 S or T) | the send day (BHT04) | payer and its place, frequency, the payer claim number it corrects (F8), charge, units, modifiers, what the payers before paid (AMT*D) and left the patient | both |
| 835 | answered: paid, paid in part, denied, applied to the patient's share, adjusted to $0, forwarded (19 with a carrier), reversed (22), taken back (a PLB naming the claim, from the ledger's netting) | the payment date (and the payer's received date when it matters) | payer, claim status, paid, allowed, units paid, the code paid against the code billed, every reason with group and amount, remarks, the check's last four | both |
| EMA | posted: the charge, each payment with its check and whether an 835 carries it, contractual, write-off with its code (and the posting-day test that tells a posting rule from a person), the patient's money, moved to the patient, moved to the next payer (the line's secondary payer and its postings), an adjustment put back, the charge posted again or reversed | the posting day | EMA's summaries in the store (`ema_line_payments`, `ema_line_reasons`, `ema_lines`); every single posting from the ledger on the server | server (the serverless site reads no Production: section 11.3) |
| A/R | open: the row as of its pull, by coverage (primary, secondary, patient), balance, denial amount, status, action, follow-up day | the pull | the note's facts (the note reader's kind, work date and wait, or the keyword reader's kind); never the note's words | both |
| RemitWatch | worked: a person's status (Started, Sent, Paid, Lost, Let go, Billed the patient, Done), a fax, a packet, an appeal sent, a one-click report | the event's day | who and what, from `finding_events`, `faxes`, `appeal_packets`, `item_reports` of the items on the charge | both |

Order: by date, then 837 before 835 before EMA before the A/R before RemitWatch on the same day (a send precedes its
answer; an answer precedes its posting), then by the source's own key. Same inputs, same order, on both hosts.

---------------------------------------------------------------------------------------------------------------------

## 5. The money: the identity and its gaps

### 5.1 The terms

| Term | From | Notes |
|---|---|---|
| billed | the 837 line's charge (the newest send to the first payer); else the 835's billed charge; else EMA's charge | measured: the sends of one line never differ in charge |
| insurer paid | the 835's payments on the charge, net of the reversals paired to them and of the PLB takebacks the ledger netted onto them; plus EMA's insurer payments on the service from checks no 835 on file carries ("proof in EMA only") | the two parts are kept apart: the second is never a gap, it is a blind spot (5.4) |
| patient paid | EMA's patient payments joined to the line (`pat_paid_joined`) | patient money EMA could not tie to one line is a gap reason, never spread silently |
| contractual | EMA's contractual adjustments | the 835's CO-45 and kin beside it, as a check |
| written off | EMA's non-contractual adjustments, each marked as a posting rule's (the remittance's own posting day) or a person's | rule 2 counts the second |
| patient adjusted | EMA's patient adjustments | |
| open | EMA's balance; the newest A/R's balance beside it when the A/R was pulled after the last posting | a credit is a negative open |

### 5.2 Where it is checked

- **Per charge**, for a service of one charge (98.7% of services): billed = insurer paid + patient paid + contractual +
  written off + patient adjusted + open.
- **Per service**, for a service of several charges: the same with the charges' billed and 835 money summed.
- **Per bill**, as the last word on allocation: a check EMA posted on another line of the same bill nets to zero over the
  bill (1,830 of the 2,136 such check and bill pairs do). A gap that nets to zero over its bill is shown as "posted on
  another line of this bill" with no dollars missing.
- **Per month and payer group**, in the money check (12, U5): the sums of the above, with every gap reason's dollars.

### 5.3 The gap reasons

Each gap has an amount and exactly one reason code. A dollar is never dropped: what fits no reason is `other`, which
fails the money check.

| Code | Reason | Measured (data map, Production's window) | What a person does |
|---|---|---|---|
| `charge_reversed_in_ema` | EMA's charge is $0 while the 837 billed it | 206 services, $142,473 | check whether the charge was voided on purpose |
| `units_differ` | EMA's units differ from the 837's | 157 services, $39,409 | correct the charge in EMA or the claim |
| `charge_differs` | EMA's charge is higher or lower for another reason | 3 | as above |
| `not_posted` | an 835 payment or takeback EMA did not post on this line or bill | 1,229 services, $99,698 | post it (today's REMIT_NOT_POSTED) |
| `posted_other_line` | the same check, a different amount on this line, netting to zero over the bill | 1,830 of 2,136 check and bill pairs | nothing: allocation (shown, no dollars missing) |
| `posted_short` / `posted_long` | the same check, EMA posted less or more than the 835 paid on the bill | 217 pairs $62,822 short; 89 pairs $119,253 long | correct the posting |
| `takeback_not_posted` | a PLB takeback the ledger nets onto the line that EMA did not post | 125 services, $8,168 | post the takeback |
| `patient_money_unjoined` | patient money EMA could not tie to one line (claim-level payments, a code billed twice) | (counted per service by `ema_lines.pat_join`) | nothing to collect: allocation |
| `ar_differs` | the A/R's balance differs from EMA's postings, the A/R pulled after them | 491 services | pull both reports again; else check the line in EMA |
| `no_ema_line` | an 837 charge with no EMA line | 162 charges in the window | the charge was never posted in EMA |
| `no_837` | an EMA or 835 service with no 837 charge | 3,259 EMA-only services ($1,794,665 of EMA charges: 1,562 facility, 1,697 office, mostly recent); 1,279 with an 835 | blind spot lines (11.9) |
| `other` | anything else | must be 0 | the money check fails and the bundle names the charge ids |

### 5.4 "Paid, proof in EMA only" is not a gap

EMA's insurer money from checks with no 835 on file ($1.96M over 20,283 services in the window) is real money the payer
paid: the record counts it as insurer paid, marks the charge "paid, proof in EMA only", and puts the dollars on the
blindness line by payer group and month (EMA's own causes: another payee's 835, the VA with no ERA, months with holes in
the 835 feed, payers with no ERA). The feed holes fall in a few posting months (2025-10 $86K, 2025-12 $167K, 2026-01 $61K,
2026-10 $161K among them): rule 3 says them in dollars.

### 5.5 Measured

With EMA-only proof counted as insurer paid (d01, Production's window, services with an 837 charge and an EMA line):
174,202 services reconcile to the cent, 20,070 more reconcile with EMA-only proof, about 5,400 carry a gap (the prototype's
charge comparison over-counts services that EMA's lines tied twice; the data map's careful count above is the reference).
That is about 97% reconciling, against 87.9% when EMA-only money is called a residual. Per bill, the data map found 88.6% of
bills reconcile before the EMA-only proof is counted.

---------------------------------------------------------------------------------------------------------------------

## 6. The position: what the record says about the money and the work

The position is a fact about a charge, worked out by fixed rules from its record. It is not an item's state. Each rule
returns the position, who owes, how much, the basis in words, and the proof rows (dated steps of the history).

### 6.1 The money position, in order

| # | Position | When | Owed |
|---|---|---|---|
| P0 | nothing billed | billed under $1 (detect.NO_CHARGE_CENTS) and no money anywhere (a post-operative 99024 at a penny) | nothing |
| P1 | void | the newest 837 send of the charge voids it (frequency 8) and no later send carries it; or EMA reversed the charge to $0 | nothing |
| P2 | paid in full | every payer that answered as the one owing has a standing answer that pays with only the contract's own reductions (CO 45, 253, 144, 59, 131, 94, 237, 2) and the patient's share; nothing it paid is reversed or taken back unrepaid; where EMA is read, the identity holds and nothing is open beyond the patient's share | nothing by the payers; the patient's share goes to P4 |
| P3 | settled by a decision | the rest was written off in EMA by a person (posted after the payer's last answer, on a day no remittance was posted: settled.staff_writeoff's test), or a person decided in RemitWatch (Paid, Lost, Let go, Done) on an item of the charge | nothing to work; counted by rule 2 with who and when |
| P4 | owed by the patient | the payers' standing answers leave only the patient's share (PR 1, 2, 3, or another PR reason), and no second payer is on file for it | the share less what the patient paid; the A/R patient row (tied by keyed name) beside it |
| P5 | owed by the next payer | the first payer's standing answer leaves a patient share and a second payer is on file (an 837 to an S or T payer, the 837's other-payer loop, the 835's crossover carrier, EMA's secondary payer) with no standing answer of its own | the share; waiting while a crossover (status 19 naming a carrier) is inside FORWARD_WAIT_DAYS |
| P6a | owed by this payer: denied | the newest standing answer of the payer that owes it pays $0 with a denial reason (CO, OA or PI other than the contract's own and OA-23), and no later payment covers it | the expected amount from the item, else the payer's own usual payment for the code |
| P6b | owed by this payer: paid in part | paid, with a denial on the rest (the rest of a part payment, today's `rest_denied`) | the rest |
| P6c | owed by this payer: taken back | paid, then reversed or recouped, nothing standing and nothing paid since | what was taken |
| P6d | owed by this payer: never answered | no 835 answer, and no insurer answer in EMA on its service (tied by the map or by the 837's patient), sent longer ago than the payer's own answer time | the expected amount |
| P6e | closed in EMA without a payment | EMA shows $0 by adjustments only, no insurer money, after a denial or no answer, and no person decided it | the expected amount while a window is open; else counted as given up without a decision |
| P6f | possibly paid short | the payer paid less than detection's yardstick for its product, day ranking and clinician says | only where a detection item lists it; the record never prices on its own |
| P7 | can't check | what the rules need is missing: no 835 and no EMA line (the serverless site reads no Production); answered only as a service of several charges; EMA's line not tied; the 837 read before version 2 (no keyed patient); an answer with no money and no reason | nothing is assumed; `missing` names what is not on file |

Shares are named once, in one table in `chain.py`, and used everywhere the same question is asked: a second payer's
payment counts as paying a primary's denial only at half the expected amount (today's paid_cover), a short payment is
settled at 95% of the shortfall (today's paid_proof), an EMA closure needs half the expected amount (today's CLOSE_SHARE).
Today these live in eight places with drifting copies; tomorrow in one, each with the question it answers.

### 6.2 Work, waiting and the answer that ends it

Work on a charge is any of (J6):
- an 837 send of the charge (its own line number) after its newest answer: to the same payer company (sent again; a
  corrected claim when frequency 7, naming the answer by F8 when it does); to another payer only when the answer says the
  claim is another payer's (the coordination reasons and remarks states._resends_837 reads) or the position is P5 (the
  next payer's bill);
- the payer's reversal of its own answer (a reprocessing, asked or not: the data map found it after 13 handled items and 2
  right ones);
- an A/R note on the charge's own service, as the note reader (or the keyword reader) read it: its kind, its work date,
  its wait;
- RemitWatch: a person's Started, Sent, a fax, a packet, an appeal sent, Billed the patient, on any item of the charge;
- EMA's claim action (appeal, corrected, records): on the EMA claim, so on every service of it, and said so.

The wait after the newest work: the payer's own answer time after a send (its 95th percentile from the 837s, today's
`detect:answer_days_837`), or the wait the note itself names, never past FOLLOW_UP_MARGIN (14) days before the item's next
deadline still ahead (the trace's mend). **A newer answer ends the wait at once**: an 835 answer on the charge dated on or
after the work (never the reversal itself), or an EMA insurer posting on the service from a check other than the listing's.
The position is then decided from that answer. If the wait passes with no answer, the charge is back to needing work, with
the work named ("Sent again on Apr 10; no answer by May 25: call or check the portal").

### 6.3 The next step

The record gives the facts; the words stay in `story.next_step` and `states.route_of`: appeal, corrected claim, records,
call, bill the next payer, bill the patient, post the payment, refund the credit. The record adds the step's subject (which
send, which answer, which check) so the step names it.

### 6.4 What the record never does

- decide from AI output: the note reader's facts enter as work (they can make an item wait, never close it; a note that
  says "paid" is checked against the money first, as today);
- close on EMA's claim status, on EMA's $0 alone, or on activity alone (a write-off, a routine contractual posting and a
  $0 balance do not separate handled from right items: data map 3.1);
- hold an item past a payer's newer answer, or past two weeks before its deadline;
- overwrite a person's decision: the record is an input of `states._decide`, after a person's status, as today;
- guess: when two charges share a service and the 835 does not tell them apart, the position of each says "can't check"
  for the money it cannot place.

### 6.5 The owner's example, through the record

A charge denied, then sent again as a corrected claim, then paid in EMA's Production report:
- the denial is an 835 answer on the charge; the corrected claim is an 837 send of the same line number (frequency 7, its
  F8 naming the denial's payer claim number); the record makes that send the newest work and waits for its answer;
- a payment the payer makes for the corrected claim arrives as an 835 answer on the charge dated after the send, or as an
  EMA posting on the service from a check posted after the send: the wait ends at once, and the position is paid in full
  (P2) when it covers what the denial left, else the rest is owed (P6b);
- the trap the code map found: of 33 listed items where EMA showed a payment posted after the resend and no 835 answer
  since, 32 were EMA posting the earlier answer late (the check's 835 answered the service before the send). The record
  ties each EMA payment to its check's 835 transaction (`ema_line_payments.trace_key`), so a late posting of the earlier
  answer is that answer's money, never the corrected claim's, and the item keeps waiting for the real answer.

---------------------------------------------------------------------------------------------------------------------

## 7. Where `states.py` reads it

`states.facts_of` gathers the item's facts from the record: the item's charges (`finding_charges`), each charge's history
and aggregates, its service's EMA lines and A/R rows (its own line, not the bill's), and the work timeline. The `fx`
dictionary keeps its shape (`r835`, `ema`, `ar`, `s837`, `rw`, `exports`), so `_decide`'s order and its named rules stay;
their inputs change:

| `_decide` today | Reads from the record |
|---|---|
| a person's status, report, reopen | unchanged (first, as today) |
| `paid_proof` | `chain.paid_since(fx, since, want)`: the charges' standing money after the listing, with the named share for the item's kind; the same rule names (`paid_later_835`, `paid_later_ema`, `rebilled_paid`, `paid_as_secondary` ...) |
| archive proven done, `paid_by_another_contractor`, `settled_in_ema`, `paid_first_elsewhere`, `previously_paid` | the positions P1 to P4 of the item's charges, with their proof rows |
| guard A (settled.py) | the same named rules, reading the record's money, sends and the patient's tied A/R row |
| `_evidence`, `_work_seen`, `_resends_837`, `_follow`, `_note_or_follow` | the work timeline of the item's own charges and its wait (6.2) |
| the trace (`hindsight.decide`, the last fallback) | the record's history after the anchor, per charge (`hindsight.touches` reads it); HANDLED_KINDS and the settled test stay |
| expired, can't check, open | unchanged, with the record's `missing` added to "can't check" |

Measured effect on release 2's billers' list (3,222 items; d03; the readers applied as written above):

| The record's reading | Items | Dollars | Gold: right (R or A) | Gold: handled | Gold: other W | Gold: unsure |
|---|---|---|---|---|---|---|
| done: money since the listing covers what the item claims | 28 | $4,656 | 0 | 1 | 1 | 0 |
| done: the newest 837 voids every charge of the item | 3 | under 5 | 0 | 0 | 0 | 0 |
| waiting: work on its own charge, the answer not due | 23 | $2,361 | 4 | 2 | 1 | 3 |
| stays Work now, the work and its overdue answer shown | 41 | $1,551 | 0 | 3 | 0 | 0 |
| stays Work now, a newer answer after the work shown | 18 | $2,562 | 3 | 2 | 2 | 0 |
| unchanged (the record agrees with today's state) | 2,532 | $264,711 | 274 | 28 | 31 | 45 |
| no charge of its own (the owner's patterns, credits, fees) | 577 | $970,106 | 49 | 13 | 189 | 18 |

And the per-line A/R join: of the Waiting items held by A/R work (`work_waiting`, `ema_follow_up`), 12 rest on work rows of
other lines of their bill only; they come back to Work now (one gold item among them, judged wrong). The four right items
that would wait (a missing-information denial, a referral denial, a modifier-25 bundling and a claim never sent, each with
work on its own charge after its listing) are the hand check of U6's measurement: the owner's rule says they wait for the
answer to that work; if the work was the wrong fix, the answer brings them back.

---------------------------------------------------------------------------------------------------------------------

## 8. Replace, not duplicate

Each line names a rule today, what it becomes, what stays, and what is removed (removed only after its reader passes the
gold check and the four environments; the unit in brackets does it).

| Today (file: function) | Becomes | Stays | Removed |
|---|---|---|---|
| five `bill_of`s (detect, archive_rules, states, selfcheck, ema_reports) | `keys.bill_of` [U1] | the reference rule | four copies |
| states.facts_of: `_r835`, `_ema`, `_ar`, `_s837` | readers of the record [U6] | the `fx` shape | the per-bill scans, the per-bill A/R join, the per-bill sends |
| states.paid_proof, settled_in_ema, paid_first_elsewhere, previously_paid, paid_by_another_contractor, `_second_payer_paid`, next_payer_settled | read the record's positions and `paid_since` [U6] | rule names and order | their own netting and EMA totals |
| settled.py (guard A): applied_to_share, charge_reversed, staff_writeoff, settled_by_patient, patient_share_written_off, paid_on_work, paper_answer, recoded_on_837, redecision_rows, secondary_sends | read the record [U6] | the named rules, the owner's switches | their own fact gathering |
| states `_evidence`, `_work_seen`, `_resends_837`, `_follow` | the record's work timeline per charge [U6] | the waits' words and margins | the bill-level joins |
| the trace (hindsight `touches`, `_touches`, `_settled`, `summary`) | reads the record's history after the anchor [U6] | the hook, HANDLED_KINDS, the miss record | its own per-bill gathering |
| detect `later_payment`, `paid_cover`, `with_second_shares`, `units_paid`, `units_billed`, `_billed_on_837`, `_units_from_bill`, `billed_units_of`, Detector.load's `bill_units` and `billed` | read the record's units (the 837 line's) and standing payments per charge [U7] | the closures and their proof, `rest_denied` | `bill_units`, `billed`, `_units_from_bill`'s fallbacks, `_billed_on_837` |
| the second lesion's patches (guard ML's D1 and its mend of 2 Dec): `archive_rules.claim_file_units(lines=...)`, `states._filed_units`, `states.code_once`'s units test, `selfcheck._other_lesions_unpaid` | each lesion is its own charge by its line number: another lesion's payment is never this charge's money [U6, U7, U5] | the tests of `tests/test_left_on_table.py` (they must pass unchanged) | all four, once the record's tie is in |
| archive_rules: `claim_file_units`, `_groups`, `_group_of`, `_net_payments`, `_restated_claims`, `_missed_takebacks` | the record's charges and net money [U7] | rules 1 to 7 as named closures | `claim_file_units`, the archive's own netting |
| ema_checks: `_targets`, `_outcome_chunk`, `_outcome_of`'s paid tests, `paid_in_ema`, `_paid_with_patient`, `_paid_at_rank`, `line_parts` | the record's EMA ties and paid facts; CLOSE_SHARE, SHORT_SHARE, RANKED_SHARE move to the one table [U7] | C1 to C7 as named checks | the bill to link to line join of its own |
| ema_checks (guard B): C4 `unposted_remits` and `_claims_unposted`, `_posted_elsewhere`, `_offset_touches`, `_overpaid_proto`, `_final_word_gap`; K9's `_paid_at_rank`; `patient_paid_no_answer`; states `paid_by_another_contractor` | C4 reads the record's gap reasons per claim and check (`not_posted`, `posted_other_line`, `posted_short`, `posted_long`, `takeback_not_posted`); the rank share, the patient's payment and the other contractor's payment read the record's money [U7, U6] | REMIT_NOT_POSTED with its refund and wait rules; the rule names | C4's own claim-by-claim netting of the 835 against EMA |
| ema_checks (guard ML): `ema_denials`, `_left_unpaid`, `_later_payer_answers`, `_first_payers_own_denial`; detect `_denied_as_priced` | stay as named detectors; their "answered" and "paid since" tests read the record [U7] | the rules | nothing |
| once.py (guard CI): `twin_paid`, `correction_net`, `replaced_by`, `credit_by_835` | the -59 twin is its own charge by line number; the reversal pairing and the corrected claim's tie are the record's [U7] | `listed_once`, `takeback_settled`, `second_share_correct`, `visit_paid_elsewhere`, `inside_global` | `twin_paid`'s modifier reading |
| the never-answered pass (detect `_run_837`, `_answered_rule`, `_837_ema_answers`, `_ema_by_patient`, `_answered_by_name`, `_send_day_twins`, `_twins_by_name`, `_ema_claims_found`) | "answered" is the record's: an 835 on the charge, or an insurer answer in EMA on its service tied by the map or the 837's patient [U7] | the pass, its waits, its sizes | each bridge the record's tie is measured to cover (U7 counts what each finds that the record does not; only those finding nothing more go) |
| detect `run_secondary_not_billed` | the record's P5 and its S or T sends by line [U7] | the item and its words | its own keys from `ema_reports.bill_of_claim` |
| stakes (guard JLM): `first_837`, `_timely_facts` | the record's first send per charge [U7] | the rules | its own 837 scan |
| selfcheck `precision_guard`, `later_payments`, `_sent_again`, `_posted_in_ema`, `_answered_since`, the self-audit's `_cov_*` | read the record [U5] | the checks and their holds | their own paid and sent rules |
| selfcheck `_conservation`, `line_balance`, `blindness`, `given_up` | the record adds the 837's billed side, the gap reasons, the blind lines [U5] | the ledger checks (`ledger_store`, `posted_money`) | nothing |
| story `_rows_837`, `_rows_835`, `_rows_production`, `_rows_ar`, `_balance` | `chain.record` [U4] | the verdict, the next step, the buttons | the per-item assembly |
| guard DE: `_billed_lines`, `_billed_at_facility`, `_tier_from_837` | may read the record's 837 facts later | the day ranking and amounts | nothing in this build |

What stays exactly as it is: what is listed and why (detection's signal rules), the yardsticks and expected amounts, the
windows and deadlines, the owner's switches, policies and hide rules, a person's decisions and their precedence, the
note reader, the posting ledger and its summaries, EMA's link map (the record adds ties beside it), the archive, the
scoreboard.

---------------------------------------------------------------------------------------------------------------------

## 9. Money owed that no item lists

### 9.1 The rule

A charge is **owed with no item** when its position is P6a to P6e, it is inside a window, the payer pays the code (its own
835s or EMA postings show at least three payments of the code since the start of the prior year: a payer that never pays a
code is the owner's question, not an item), the charge is over $1, it is not the owner's question (G2211, 77600 or any code
the owner's hide rules name), no open item covers its service, and no work on it waits for an answer. Such a charge is
listed by `detect.run_charges_owed` (U8) as an item of its own:
- signal `OWED_NO_ITEM` ("Owed, and no other rule listed it"), category by kind (denial, unanswered, takeback), sized by
  the payer's own usual payment for the code (its median paid per unit), the record as its proof and its evidence;
- every such item is also a lead: the weekly email and the bundle count them by kind, payer group and code, so the named
  rule that should have listed it gets fixed (as the trace's miss record does);
- P6e inside its window joins today's "written off in EMA but still workable" (C2); outside it, `selfcheck.given_up`
  counts it as given up without a decision (rule 2);
- P6f (possibly paid short) is never listed by the record: it is counted on the Results tab as "may be paid short; needs
  the payer's product rate" until the insurer map's product rates (wip/insurer-map2) let detection judge it.

Keeping what is truly open is a check, not a hope: a new self-check `owed_kept` (critical, action "keep", U5) lists every
item that leaves the billers' list while the record shows its charges owed by a payer (P6a to P6e) and not waiting on work,
with no person's decision and no named rule's proof. Such an item is kept on the list with a note, as the `vanished` check
keeps items today, and the bundle names it by finding id and charge id.

### 9.2 Measured (data map section 4, the same rule)

| Set | Services | Owed | What happens |
|---|---|---|---|
| still open in EMA, no item, no work since the last answer | 234 | $14,504 | listed (`OWED_NO_ITEM`): never answered 132 ($6,310), denied 30 ($3,718), taken back 12 ($2,397), short 56 ($1,919, counted, not listed), EMA-only denials 4 |
| closed in EMA without a payment, no item, no decision | 415 | $26,791 | inside a window: listed with C2; else given up without a decision (EMA-only denials 291 $16,892, 835 denials 79 $3,400, taken back 37 $3,432, never answered 8 $3,068) |
| the owner's questions | 7,989 | $154,965 | the owner's line (G2211 7,472 $28,126; 77600 517 $126,839) |
| paid short with the rest adjusted off | 4,622 | up to $241,551 | counted, waiting on product rates (3,509 on days with another procedure) |
| lost on items that expired | 697 | $95,748 | the scoreboard's "lost to deadlines" (denied 639, taken back 23, never answered 35) |

### 9.3 Against the A17 auditor

A17 leaves 853 services on the table in Production's window (an earlier copy, its own per-unit rules); 360 are in the
record's sets (154 the owner's, 94 paid short, 94 given up, 15 still open, 3 other). Where they differ: A17 calls short
where the record sees the payer's money (107) or a $0 answer (115), and never answered where EMA shows the line at $0 with
no 835 (120). The other way, the record's sets hold 12,900 services A17 does not: 7,247 G2211 denials A17 calls not
payable, 4,506 short payments A17 calls paid. Both agree where the money is (denials EMA closed without a payment,
never-answered claims, the owner's questions); they disagree on short payments, which is why P6f is never listed by the
record.

---------------------------------------------------------------------------------------------------------------------

## 10. The drawer: "This charge from billing to now"

A block in the item's drawer (`story.explain` adds `chain`; `static/features.js` draws it), one per charge of the item,
above the story's rows. An invented example:

> **This charge from billing to now** (99213 on Mar 2, 2026; billed $150.00; 1 unit)
> - Mar 4: billed to Blue Cross (837, an original claim).
> - Mar 28: Blue Cross paid $0.00 and denied it: CO-16 (information missing) $150.00 (835, check ending 0001).
> - Mar 31: EMA posted the $0 answer (check ending 0001).
> - Apr 10: sent again to Blue Cross as a corrected claim (837, replacing the payer's claim of Mar 28).
> - Apr 20: Blue Cross paid $95.00; CO-45 $35.00; coinsurance $20.00 (835, check ending 0002).
> - Apr 23: EMA posted $95.00 (check ending 0002), $35.00 contractual (CO-45), $20.00 moved to the patient.
> - May 1: EMA's A/R shows $20.00 open on the patient.
>
> **Money:** billed $150.00 = insurer paid $95.00 + patient paid $0.00 + contractual $35.00 + written off $0.00 + open
> $20.00. Reconciles to the cent.
>
> **Position:** paid by Blue Cross on Apr 20 after the corrected claim. $20.00 is the patient's coinsurance, open on the
> patient. Nothing to work with the payer.

What makes it a two-minute check:
- every step is dated and names its source and its check's last four, so a person can find it in EMA or the portal;
- the money line adds up in front of them, or names the gap and its reason ("EMA has not posted the 835 payment of Apr
  20: $95.00");
- the position names the step that decided it, and "Why did this change?" (the decision log) names the record's rule;
- what the record cannot see is said ("EMA's Production report is read on the practice's server; this site cannot check
  what was posted"; "answered for two lines of 11102 on the same day: the 835 does not say which").

On the server, the steps are built from the store and the ledger (every single posting). On the serverless dashboard,
from the dashboard's copy, which carries the rows of the items' bills; the copy gains `chain_charges` and `chain_ties`
for those bills, and the 837 columns the steps need (`line_control_number`, `original_reference_number`) in
`LINES_837_COLUMNS` and `CLAIMS_837_COLUMNS` (SERVING_BUILD 17). A step that arrived after the analysis is shown and
marked "new since the analysis of <day>: the next analysis decides it again".

---------------------------------------------------------------------------------------------------------------------

## 11. Both hosts, cost, determinism, people, rules, privacy

### 11.1 Where the build runs

A step of its own, `chain`, after the reports and the ledger refresh and before detection, in both cycles:
- **server** (`pipeline.run_cycle`): after `ema_refresh`, the money checks and the archive's restores, before
  `run_detection`, in the same child process;
- **serverless** (`cloud.run_cloud_cycle`): after `slot.finish`, when detection is due. When the time left cannot hold
  the chain and detection (estimates in meta `chain:seconds` and `cloud:detect_seconds`), the run builds the chain, saves
  the store, and hands detection to the next invocation (`cloud:detect_pending`), as it hands detection on today. Under the
  self-regulation's pressure levels, the chain uses more chunks (11.2);
- `Detector.run` calls `chain.ensure_fresh(conn)` first, so a detection run from the command line or a test never reads a
  stale record: the record is fresh when meta `chain:inputs` equals the inputs' position (the files, the ledger's
  revision, the A/R files, the newest finding event, CHAIN_VERSION).

The record holds no "today": waits are stored as due days, and `states.py` compares them with the run's today. So a
record built yesterday from the same inputs is the same record.

### 11.2 Measured cost (d02; this machine, 4 cores, shared with other work)

| Shape | Chunks of bills | Build | Scratch database at its largest | Python memory at its peak | Kept for every charge |
|---|---|---|---|---|---|
| server (file store, 1,211 MB) | 1 | 33 to 47 s | 176 MB | 122 MB | 44.0 MB, 316,597 charges |
| server | 2 | 43 s | 88 MB | 61 MB | 44.0 MB |
| server | 3 | 41 s | 59 MB | 41 MB | 44.0 MB |
| server | 4 | 40 s | 44 MB | 31 MB | 44.0 MB |
| serverless image shape (compact, no Production, 652 MB) | 1 | 33 to 37 s | 166 MB | 122 MB | 44.0 MB |
| serverless image shape | 8 | 47 to 53 s | 21 MB | 15 MB | 44.0 MB |

Times vary with the machine's other work (several runs of each); memory does not.

The kept table compresses to 18 MB in the image the serverless site uploads. The subset the drawer needs (the charges of
items and of money owed) is 25,001 charges, 2.8 MB. A first prototype that held the feeds in Python dictionaries needed
1.9 GB above the store: the build is set-based SQL in an attached scratch database that is detached (freed) at the end of
each chunk, with one ordered pass in Python per charge.

The serverless host runs about 1.75 times slower and its detection already takes 185 to 225 s of a 240 s budget (plans
HANDOFF, decision 1), so the chain (about 60 to 90 s there) takes its own invocation before detection. Memory there: the
kept table adds 44 MB to the loaded image, and the build's scratch is 21 MB at 8 chunks. The serverless peak was estimated
on 24 Nov at 2,110 to 2,230 MB of 2,278 MB, before the two releases of 2 Dec: **U3 must measure the peak on the real
image loaded the way the serverless host loads it (`plans/tools/owner_hosts_measure.py`) before merging**, and pays for the
chain where the record replaces structures: states' per-item fact gathering (U6) and detection's `paid_events`,
`bill_units` and `billed` maps (U7). If the peak still passes the ceiling, the serverless site keeps the record only for
the items' bills (2.8 MB) and builds the rest per chunk inside detection, a fallback measured in U3, not a second design.

### 11.3 What the serverless site can and cannot check

It reads the 837, the 835 and EMA's A/R report; not Production (`ema_reports.switch` is 'ar' there). Its record has no
EMA postings, so "paid, proof in EMA only", EMA-only denials and the identity's EMA terms are absent. Each position that
needs them says "can't check on this site: EMA's Production report is read on the practice's server", and the Data tab
says the dollars that applies to. The billers work on the server's site (the owner's decision 1), whose record is whole.

### 11.4 Determinism

- Every query that feeds a decision orders by full keys (the charge key, the source's key, the date); every window
  function's ORDER BY ends in a unique key; Python reads ordered rows and keeps no unordered iteration;
- no clock: today is not an input of the record (11.1);
- measured: the builds at 1, 3 and 8 chunks, on the server's store and on the serverless image's shape, kept
  byte-identical rows for every charge (one hash over all 316,597 rows, d02);
- test (U2): two builds of the same store and a build split in chunks give byte-identical `chain_charges` (its rows
  ordered by `charge_id`, hashed).

### 11.5 A person's decision

The record never writes an item's status. `_decide` reads a person's status, report and reopen before any rule, as
today. When the record shows money a person's decision contradicts ("Marked Lost on May 2; the record shows Blue Cross
paid $95.00 on Apr 20"), the drawer says so and offers the button, as today's `conflict` sentence does. Tests: a person's
Paid, Lost, Let go, To do and Done each survive a record that says otherwise, on both store kinds.

### 11.6 Rules only, plain words

No position or state comes from AI. The note reader's facts are inputs that can hold, never close. Every position is a
sentence a biller can read ("Owed by Blue Cross: $95.00. Denied Mar 28 (CO-16). Sent again Apr 10; its answer is due by
May 25"). No "false positive", no codes without their meaning, no em dashes.

### 11.7 The decision log

Every automatic change an item takes because of the record has an `item_decisions` row whose rule is the record's rule
(`chain:paid_since`, `chain:void`, `chain:waiting_on_work`, `chain:newer_answer`, `chain:owed_no_item`), with
CHAIN_VERSION as the rule version and the charge ids and source keys as its evidence (never a claim id or a line
number). "Why did this change?" reads it.

### 11.8 Privacy

- The record holds claim ids, line numbers and keyed names: patient data, kept in the store and the state folder only.
  The dashboard's copy holds what it holds today plus the record of the items' bills.
- Logs, manifests, bundles: counts, dollars, gap reasons, positions, charge ids, finding ids. `runlog.KEY_SHAPES` gains
  `charge_id` and `charge_ids` (the finding id's shape); the line control number, the bill and the F8 reference never
  enter a log line or an exception message.
- The bundle (`diagnose`) gains `chain.json`: counts by join method, position and gap reason, by payer group and month,
  with up to five example charge ids per gap reason; no claim id, no date of one claim.
- `tests/test_runlog.py`'s full-cycle privacy test runs the chain on both hosts with its planted names, birth dates,
  member ids and record numbers, and checks no byte of any log, manifest or bundle holds them.

### 11.9 Blindness in dollars (rule 3)

New lines on every page's blind-spot list and on the Data tab, each in dollars:
- **the 837 feed**: EMA charges posted (and A/R rows pending) with no 837 on file, by week posted. Measured: 1,046 open A/R
  office rows (978 pending, $195,670) have no 837 by bill or by patient; 924 of 1,051 such rows are services of October
  and November 2026. A new check `feed_837` warns when the newest 837 send is older than the newest EMA charge posting by
  more than a week;
- **insurer money with no 835**: by payer group and posting month ("paid, proof in EMA only"), with EMA's own cause;
- **the surgery center's facility claims**: 1,562 services, $1,283,248 of EMA charges with no 837 and no 835 on file:
  "RemitWatch cannot check these claims";
- **payers that never answer on an 835**: 55 payer ids, 388 sends, $140,181 (today's `feed:no_era_837`, now in dollars).

---------------------------------------------------------------------------------------------------------------------

## 12. The schema

```sql
-- one row per charge, rebuilt by every analysis (chain.build), ordered by charge_id
CREATE TABLE IF NOT EXISTS chain_charges (
  charge_id TEXT PRIMARY KEY,             -- keys.charge_id: 24 hex, the store's salt
  key_kind TEXT,                          -- 'lcn' | 'service' | 'ema'
  lcn TEXT, bill TEXT, dos TEXT, code TEXT, part TEXT, umods TEXT,
  shared INTEGER,                         -- charges on the same service (EMA posts them together)
  units REAL, billed_cents INTEGER, billed_from TEXT,       -- '837' | '835' | 'ema'
  first_sent TEXT, last_sent TEXT, sends INTEGER, sends_next INTEGER, corrected INTEGER, voided INTEGER,
  first_payer TEXT, read_version INTEGER, -- the oldest 837 read version among its sends
  answers INTEGER, how_835 TEXT,          -- 'lcn' | 'service' | 'service_of_several' | 'own'
  newest_answer TEXT, newest_answer_kind TEXT, newest_payer TEXT,
  ins_835_cents INTEGER, ins_ema_only_cents INTEGER, pat_paid_cents INTEGER, contractual_cents INTEGER,
  written_off_cents INTEGER, written_off_by TEXT, pat_adj_cents INTEGER, open_cents INTEGER, ar_open_cents INTEGER,
  ar_as_of TEXT, gap_cents INTEGER, gap_reasons TEXT,
  position TEXT, owed_by TEXT, owed_cents INTEGER, owed_basis TEXT, proof TEXT,       -- proof: JSON of source keys
  work_kind TEXT, work_on TEXT, waits_for TEXT, due_on TEXT, answered_after_work TEXT,
  missing TEXT, version TEXT
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS ix_cc_service ON chain_charges(bill, dos, code);
CREATE INDEX IF NOT EXISTS ix_cc_lcn ON chain_charges(lcn);

-- an item's charges, written by detection's save for every item it keeps
CREATE TABLE IF NOT EXISTS finding_charges (finding_id TEXT, charge_id TEXT, PRIMARY KEY (finding_id, charge_id)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS ix_fc_charge ON finding_charges(charge_id);

-- the ties the build made across bills (the 837's keyed patient), so the drawer rebuilds the same history on demand
CREATE TABLE IF NOT EXISTS chain_ties (source TEXT, source_key TEXT, bill TEXT, how TEXT, PRIMARY KEY (source, source_key)) WITHOUT ROWID;

-- the money check's cells (U5): per month and payer group, the identity's sums and each gap reason's dollars
CREATE TABLE IF NOT EXISTS chain_money (month TEXT, payer_group TEXT, measure TEXT, services INTEGER, cents INTEGER,
  examples TEXT, PRIMARY KEY (month, payer_group, measure)) WITHOUT ROWID;
```

Meta: `chain:version`, `chain:inputs`, `chain:built_at`, `chain:seconds`, `chain:peak_mb`, `chain:counts` (JSON: by join
method, position, gap reason). `chain.py` joins `detect.RULE_FILES`, so a change to its rules re-analyses after a deploy.
The money columns are integers (cents); dates are ISO days; positions and reasons are fixed words from tables in
`chain.py`.

---------------------------------------------------------------------------------------------------------------------

## 13. Tests

All with invented data: claim ids from `tests/ema_fixtures.py` (`F.claim_id`, `F.link_no`, `F.check_no`), the 835
builders of `tests/test_ema_wiring.py` (`remit`, `charge`, `pay`, `adj`, `load`, `run`), and a new
`tests/chain_fixtures.py` whose 837 builder writes REF*6R on every line, the 2320/2330B loops (AMT*D, AMT*EAF, CAS*PR),
SBR01 P, S or T, and frequency 1, 7 or 8 with REF*F8; its 835 builder echoes REF*6R (or not). Every case runs on
`params=["file", "compact"]`, and the host cases on `"image"` too (a store saved and loaded as the serverless host does).

### 13.1 By unit

- **U1 `tests/test_keys.py`**: `bill_of` on EMA ids with five- and six-character tails, suffixes C1 to C999, F-prefixed
  facility ids, whitespace, lower case, None and ''; every module's bill agrees with `keys.bill_of` on the same inputs;
  `charge_id` is stable, salted (two salts, two ids) and passes the scrubber as a key while the line number does not.
- **U2 `tests/test_chain_build.py`, `test_chain_money.py`, `test_chain_position.py`**: each join's rule and its `how`; the
  identity per charge, per service and per bill; each gap reason, one test each, and `other` failing; each position P0 to
  P7 with its proof rows; the waits and the newer answer; determinism (two builds and a chunked build identical).
- **U3 `tests/test_chain_hosts.py`**: the step runs in both cycles; a serverless run short of time builds the chain and
  hands detection on, and the next invocation reads the fresh record; `ensure_fresh` rebuilds after a new file and not
  after nothing; the dashboard's copy carries the record of the items' bills (SERVING_BUILD 17); the meta counts.
- **U4 `tests/test_chain_drawer.py`**: the block's rows and sentences; the money line adds up or names the gap; "can't
  check" on the copy; a step newer than the analysis; the API's `chain` key; the copy and the store give the same block.
- **U5 `tests/test_chain_checks.py`**: the money check per month and payer group with the 837 side; `owed_kept` keeps an
  item a rule stopped raising while its charge is owed; `feed_837`; the blind lines in dollars; `line_balance` per line;
  `precision_guard` reading the record; the bundle's `chain.json` has no claim id.
- **U6 `tests/test_chain_states.py`** plus every existing states file (test_states, test_guard_a, test_guard_a_settled,
  test_trace_net, test_answer_needs_proof, test_paid_first_elsewhere, test_worked_again, test_fx_people ...): the per-line A/R
  join (work on another line no longer holds); a resend by line number waits, a resend of another line of the bill does
  not; a newer answer ends the wait; a wait never passes two weeks before the deadline; money proof closes with the named
  rule; a person's decision survives.
- **U7 `tests/test_chain_detection.py`** plus test_guard_ci, test_left_on_table, test_837_sends, test_fx_837,
  test_archive_rules, test_ema_checks: units from the 837 line; the -59 twin by line number; a never-answered claim EMA
  paid through the 837's patient tie is not chased; the second payer's claim by line number; every bridge removed is shown
  to find nothing the record does not.
- **U8 `tests/test_chain_owed.py`**: each set of 9.2 listed, counted or sent to the owner as written; nothing listed twice
  (one open item per service); a person's decision on such an item stands.

### 13.2 The edge cases (each in the unit whose rule it tests)

| Case | What must hold |
|---|---|
| empty store; a store with only 835s; only 837s; only EMA's reports | the build runs, positions say what is missing, no gap is invented |
| the same 837 file twice; one claim id sent twice in two files | one charge, two sends (or one, for the identical file); nothing doubled in money |
| an 837 line with no REF*6R; an 835 line with no REF*6R; an echo naming another bill | the service rule ties them; the stray echo is ignored |
| an 835 line with no service date (claim dates only) | keyed by the claim's statement date, never a NULL key (the prototype's own bug: NULL parts made one key of many lines) |
| a reversal (22) of an answer, the same day as the new answer | paired as the ledger pairs it; the new answer stands |
| a recoupment (PLB WO, FB or J1) months later naming the claim | the payment is taken back in the record; "taken back" if nothing is paid since |
| a corrected claim (7) with a new claim id under the same bill, F8 naming the first answer | one charge (its line number), the correction as a send, its answer ending the wait |
| a void (8), then a new original | the void is a send; the charge is not void while a later send carries it |
| a line split by the payer across two answers (MA15) | both answers on the charge; units summed |
| two lines billed, answered on one 835 line (merged: one line, two units, one line number echoed) | the echoed charge takes the answer; the other charge says "answered on another line of the bill" and "can't check" for the money; never paid by the twin's payment |
| two lesions billed as two lines of one code (one with 59), the payer paying one and denying the other as a duplicate | two charges by line number; the paid one does not pay the denied one |
| two lines of one code and day the 835 does not tell apart | a service of several charges; each charge "can't check" for the money it cannot place |
| units: the 835 leaves SVC05 empty | the 837 line's units |
| 26 and TC on two lines; the whole service on another claim | three charges; a TC payment never pays the 26 |
| modifier 25 visit beside a procedure; bundled code denied CO-97 | the visit's own charge; its denial its own |
| a crossover (19 naming a carrier) and the second payer's answer with no 837 to it | P5 while the crossover is inside its wait; then the second payer's answer on the charge |
| the second payer's 837 (S) with AMT*D equal to the first payer's payment | the send on the charge; AMT*D checked against the 835 (a difference is a gap reason) |
| the patient paying at the visit, before any claim (claim-level patient money) | `patient_money_unjoined` until EMA joins it; never spread |
| a refund to the patient; a credit balance | a negative open; the credit's own item unchanged |
| $0 and negative amounts; a $0.01 charge | P0 for the penny; negatives only as reversals and takebacks |
| an EMA charge reversed to $0 | P1 void |
| an EMA line with no bill, tied by the 837's keyed patient; the same patient with two bills that day | tied when one bill fits, else "can't tie" |
| an A/R patient row with no claim link | tied by the 837's keyed name when one bill fits |
| an 837 read at version 1 beside others at version 4 or 5 | no patient tie for the old one; `missing` says so |
| a leap day (2028-02-29) and a year end (Dec 31 to Jan 2) in service dates, sends, answers, postings and waits | due days and windows right across both |
| a unicode payer name; a payer name of letters only | read and grouped as today |
| two people acting at once (one sets Lost while a run builds the record) | the person's status wins at the save (`_reapply_person_changes`), the record unchanged |
| a large store split in chunks | identical to the unchunked build |

### 13.3 Break checks

Each rule broken on purpose and its tests seen to fail, then restored exactly (`git diff` clean), as every unit does
today: the line number join off, the patient tie off, a gap reason folded into another, `other` allowed, the newer answer
ignored, the wait cap off, the per-line A/R join back to the bill, the chunked build sharing a key across chunks, the
salt left out of the charge id.

---------------------------------------------------------------------------------------------------------------------

## 14. Measurement

`plans/tools/chain_measure.py` (U9, no patient data in it; run with `python3 -I -B` in a private folder on a copy, as the
other tools are) measures each unit's tree on the private copy and prints aggregates only:
1. **the gold check** (`eit/gold.json` by finding id, as `eit/gold_check.py` matches it): the billers' list before and
   after; every reviewer-judged right item (R or A) that leaves is printed by finding id with the record's proof row for a
   hand check, and must have proof (a payment that reconciles, a void, or work on its own charge whose answer is not due);
   handled items (already worked, already paid, the patient's share, a duplicate) that leave, by the record's rule;
2. **the A17 view**: A17's left-on-table services (`rel/a17_base`, or a fresh A17 run on the same copy) against the record's
   positions and the sets of 9.2;
3. **the reconciliation**: services and dollars by gap reason, month and payer group; `other` must be 0;
4. **the cost**: the build's time and peak on the server's shape and the serverless image's shape, at 1 and 8 chunks, and
   the run's peak on the real serverless image (`owner_hosts_measure.py`);
5. **determinism**: two runs, identical `chain_charges` hash and identical worklists.

The measured world: world3 read again at READ_VERSION 5 (wip/insurer-837) once that merges, so the measurement holds what
the live server will hold after its own reread.

Today's numbers (release 2 on world3), the baseline each unit compares with:

| Measure | Value |
|---|---|
| 835 lines tied by line number / by service / to a service of several / a charge of their own | 371,493 / 56,520 / 917 / 8,862 |
| EMA lines tied by the map / by the 837's patient / not tied | 188,249 / 14,539 / 1,571 |
| A/R rows tied by link / by keyed name / not tied | 7,254 / 1,313 / 1,086 |
| services reconciling, with EMA-only proof counted (Production's window) | about 97% |
| billers' list: done with money proof / void / waiting on own work / back from another line's A/R work | 28 / 3 / 23 / 12 |
| right items (R or A) closed / waiting | 0 / 4 (hand check) |
| money owed with no item, sure: open / closed without a decision | 234 ($14,504) / 415 ($26,791) |
| build: server 1 chunk / serverless 8 chunks | 33 to 47 s, 176 MB scratch / 47 to 53 s, 21 MB scratch |
| determinism: kept rows at 1, 3, 8 chunks on both shapes | one hash |
| kept for every charge | 44 MB (18 MB compressed) |

---------------------------------------------------------------------------------------------------------------------

## 15. Build units and the order they merge

The base: `wip/integ` at dc07152 or later (the mends of guards DE, ML and JLM merged there on 2 Dec, after release 2)
with wip/insurer-837 (READ_VERSION 5) merged into it. Call it `wip/chain-base`. Each unit works on its
own `wip/chain-<unit>` branch from it, keeps `plans/progress/chain-<unit>.md`, writes failing tests first on both store
kinds, runs its break checks, the four environments (and the node checks when `static/` changed), and the measurement of
section 14 on the private copy before it merges.

| Wave | Unit | Depends on | Files it owns |
|---|---|---|---|
| A | U1 keys | base | `remitwatch/keys.py` (new); one-line delegations in detect, archive_rules, states, selfcheck, ema_reports; `runlog.KEY_SHAPES` |
| B | U2 chain core | U1 | `remitwatch/chain.py` (new), `tests/chain_fixtures.py` (new) |
| B | U9 measurement tool | U1 (U2's interface as written here) | `plans/tools/chain_measure.py` (new) |
| C | U3 hosts | U2 | `pipeline.py`, `cloud.py`, `detect.Detector.run` and `save` (finding_charges), `diagnose.py` |
| C | U4 drawer | U2 | `story.py`, `api.py` (explain), `static/features.js` |
| C | U5 money checks and blindness | U2 | `selfcheck.py` (checks, conservation, blindness, precision guard, self-audit coverage), `report.py`, `static/data.js` |
| D | U6 states reader | U3 | `states.py`, `settled.py`, `hindsight.py` |
| D | U7 detection reader | U3 | `detect.py` (later_payment and its family, the never-answered pass, secondary not billed), `archive_rules.py`, `ema_checks.py`, `once.py`, `stakes.py` |
| E | U8 money owed with no item | U6, U7 | `detect.run_charges_owed` (new), `results.py`, `insights.py`, `selfcheck.given_up` lines |
| F | U10 docs and settings | all | README.md, ARCHITECTURE.md, docs/OPERATIONS.md, docs/TROUBLESHOOTING.md, docs/SERVER_RUNBOOK.md, docs/VERCEL_SETUP.md, .env.example, tests/test_docs.py; plans/HANDOFF.md |

Merge order: U1, then U2 (U9 alongside), then U3, U4 and U5 (any order; their files are apart), then U6 and U7 (any
order; their files are apart: states, settled, hindsight against detect, archive_rules, ema_checks, once, stakes), then
U8, then U10. U3 merges before U4 and U5 only where they share `detect.save`'s `finding_charges` (U4 and U5 can be built
against the schema of section 12 and merged after U3). Each merge into `wip/chain` runs the four environments and the
measurement again; the release is `wip/chain` merged into the integration branch, with a RELEASE_ACCEPTANCES entry for
each rule change whose vanished items the self-check would keep.

Details per unit:
- **U1 keys.** One `bill_of` and the helpers; every module's copy delegates; tests on every id shape; `charge_id`; scrubber
  shapes. Small: a day. Nothing changes in any list (tested: the full suite passes untouched).
- **U2 chain core.** `chain.build(conn, *, chunks)`, `chain.record(conn, charge_ids)`, `chain.facts(conn, items)`,
  `chain.paid_since`, `chain.position`, the shares table, CHAIN_VERSION, `ensure_fresh`, the schema. No reader changes.
  Tests of 13.1 and 13.2 for the build, money and position.
- **U9 measurement tool.** As section 14; run on U2's tree first (the record alone), then on each reader unit.
- **U3 hosts.** The step in both cycles, the serverless hand-off, the memory marks, the dashboard's copy, `finding_charges`
  at the save, the bundle's `chain.json`, the self-regulation's chunk count. The serverless peak measured on the real image
  (gate).
- **U4 drawer.** The block on both hosts, its words, the conflict sentence, "new since the analysis".
- **U5 money checks.** `charge_money` (a warning until a full week on the server shows `other` at 0, then critical),
  `owed_kept` (critical, keep: 9.1), `feed_837`, the blind lines, the precision guard and the self-audit reading the
  record, the weekly email's lines.
- **U6 states reader.** `facts_of` from the record; paid and worked readers; settled.py and the trace on the record. The
  gold check must show no right item closed without proof and each waiting right item named for the hand check.
- **U7 detection reader.** Units and payments from the record; the never-answered pass's "answered"; secondary not billed;
  the archive's and EMA checks' netting; the -59 twin; each bridge removed only when measured to add nothing.
- **U8 money owed.** `OWED_NO_ITEM` and the counted sets; the weekly lead count.
- **U10 docs.** Every new setting named in .env.example and the runbooks (`REMITWATCH_CHAIN_CHUNKS`, the serverless chunk
  count by default 8, the server's 1); TROUBLESHOOTING: how to read a gap reason and `chain.json`; ARCHITECTURE: the record.

---------------------------------------------------------------------------------------------------------------------

## 16. Questions for the owner

1. **Work on its own charge holds the item until its answer is due.** Four items the reviewers judged right would wait
   because work was done on their own charge after their listing (a resend or a corrected claim to the same payer, the
   payer's reversal, a note). By your rule they wait for the answer to that work and come back on its due day or at once on
   an answer. Confirm, or name the kinds of work that should not hold.
2. **Money owed that no rule listed.** List it as items ("Owed, and no other rule listed it"), sized at the payer's usual
   payment for the code? On the copy: 178 services, $12,585 (and 56 possibly paid short, $1,919, counted under 4).
3. **Closed in EMA without a payment and without a decision** (415 services, $26,791): inside a window, back to Work now as
   "written off but still workable"; outside, counted as given up without a decision. Confirm.
4. **Possibly paid short** (up to $241,551, mostly on days with another procedure): counted, not listed, until the insurer
   map's product rates let the rules judge them. Confirm.
5. **The serverless site** has no EMA postings: its record says "can't check" for what needs them. Acceptable, since the
   billers work on the server?
6. **The surgery center's facility claims** (1,562 services, $1.28M of EMA charges) reach neither the 837 nor the 835 on
   file. Can their 837s and 835s be added to the feed (they may come under the facility's own billing number)? Until then
   they are a blind line in dollars.
7. **Recent office claims with no 837 on file** (1,046 open A/R rows, $195,670 pending, mostly October and November 2026):
   does the practice send some claims another way, or is the 837 feed behind? The new `feed_837` check will warn either way.

---------------------------------------------------------------------------------------------------------------------

## 17. Risks

1. **Serverless memory.** The kept table adds 44 MB to the loaded image; the build adds 21 MB of scratch at 8 chunks. The
   margin was about 50 to 170 MB on 24 Nov, before the releases of 2 Dec. Mitigation: the build in its own invocation; the savings of
   U6 and U7; the items-only fallback; the gate in U3 on the real image.
2. **Serverless time.** About 60 to 90 s there: an analysis on a press takes one more invocation (one more load and save of
   the image).
3. **Behaviour change in hot spots.** U6 and U7 change the inputs of `later_payment`, `paid_proof`, `_decide`, which three
   guard units edited this week. Mitigation: the base holds every mend first; one reader at a time; the gold check and the
   self-check's vanished check on every merge; DETECT_VERSION moves with each.
4. **Services of several charges.** EMA cannot split them (2,649 services) and the 835 sometimes cannot (917 lines): the
   record says "can't check" for that money instead of guessing; a rule that needs it keeps today's reading.
5. **Mixed 837 read versions.** Each host rereads every 837 at READ_VERSION 5; files a host cannot find stay older. The
   patient tie needs version 2: the record names the charges it could not tie and why.
6. **The record cannot see what no feed holds.** 59 of the 179 handled gold items show nothing after their listing in any
   feed. The drawer, the one-click report and the miss record remain the way such work comes to light.
7. **Determinism under chunking.** A key built from NULL parts merged unrelated lines in the first prototype; the design
   forbids NULL in keys and tests a chunked build against an unchunked one.
8. **Privacy.** The record multiplies places a claim id or line number could reach a log (keys, proof rows, examples). The
   charge id is salted, KEY_SHAPES name only it, and the full-cycle privacy test covers the new step on both hosts.

---------------------------------------------------------------------------------------------------------------------

## Appendix: the measurement scripts (no data in them)

In `chain/design_scripts/`, each run with `python3 -I -B` on the measured store, read with `?immutable=1` or copied into the
process's memory with the backup API; nothing written to disk but these aggregate printouts:
- `d00_tables.py`: table sizes (rows, MB) of the store.
- `d01_chain.py`: the dictionary prototype of the whole record (joins, money, gaps, positions, items, money owed, A17):
  its output `out_server.txt`; the source of 3.J2 to J4 and 5.5; its 1.9 GB is why the build is set-based.
- `d02_sql_build.py`: the set-based build with chunks; the source of 11.2 and the determinism check.
- `d03_base.py` + `d03_items.py`: the readers of section 7 on the billers' list against the gold; output `out_d03.txt`.
- `d04_billed.py`: which 837 send's charge EMA posts (2.1).
