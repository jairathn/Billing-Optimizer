# The real-data map: the four feeds joined per charge (release 2 on world3)

What was measured: a private copy (SQLite backup API, folder chain/priv, chmod 700, deleted at the end) of
`w3/r2_on_world3.sqlite` and its ledger: release 2 (wip/integ, 4408136) after its two cycles on world3, the practice's
data as of 2026-11-24 with every 837 read at READ_VERSION 4. EMA's Production and A/R reports are as of 2026-11-20; the
newest 835 payment dates fall a few days after the cycles' date (EFT dates run ahead). The gold set is `eit/gold.json` (1,200 judged items), joined
by finding id as `eit/gold_check.py` does. The A17 view is `rel/a17_base` (an earlier copy of the same data, A17's own
rules). The scripts are in `chain/data_scripts/` (m00 to m08 and cl.py, run in that order on a private copy; no data in them; `earlier_attempt/` holds an
interrupted attempt on the older store, not used here).

Aggregates only: counts, dollar sums, shares, by payer group, code, month. A group of fewer than 5 shows its count and no
dollars. No row, name, id, date or amount of one claim appears here.

Words used:
- charge: one 837 line control number (REF*6R). It is EMA's bill item: the same number on every send of that line.
- service: bill + date of service + code. EMA's Production line has no modifier and no line id, so the charges of one
  code on one day are reconciled together (197,289 of 199,938 services with an 837 charge in Production's window hold one
  charge; 2,649 hold two to five).
- bill: the claim id less its submission suffix (detect.bill_of).
- Production's window: services of 2025 and 2026 up to the reports' date (2026-11-20), the only dates EMA's facts cover.

---------------------------------------------------------------------------------------------------------------------

## 0. The feeds on file (m01)

| feed | size | span | money |
|---|---|---|---|
| 837 | 158,573 claims (153,907 claim ids, 149,785 bills), 327,332 lines, 307,542 charges | sent 2024-01 to 2026-11 | billed $61,735,250 |
| 835 | 34,094 live transactions (74 superseded copies), 201,306 claims, 437,792 lines | paid 2024-01 to 2026-11 | paid $31,284,709 (claims), reversals -$1,858,510 |
| Production | 204,359 EMA lines (link, date, code), 928,925 postings | services of 2025 and 2026 to 2026-11-20 | charges $39.44M = insurance paid $23.38M + contractual $10.48M + written off $0.39M + patient paid $3.25M + patient adjusted $0.15M + open $1.80M |
| A/R | 9,653 rows (one snapshot per service year) | as of 2026-11-20 | balance $1,118,731; denial amounts $190,342 |

- Every 837 line carries an 8-digit REF*6R. Each line control number belongs to exactly one bill, date and code; 15,391
  of them recur across sends (resends, corrected claims, the second payer's claim). Payer place: P 154,132 claims, S
  4,393, T 48. Frequency: 1 157,661, 7 876, 8 36.
- 409,169 of the 437,792 live 835 lines echo a REF*6R.
- EMA's box identity (charges = insurance paid + contractual + written off + patient paid + patient adjusted + open)
  holds on every one of the 204,359 lines: Production cannot disagree with itself, only with the other feeds.
- 15,156 EMA lines carry no bill: 13,727 that EMA's link map could not map, 1,421 surgery-center lines, 8 conflicts.
- The A/R holds notes on 1,542 rows; the keyword reader gave a note kind to 326. The AI note reader read none in this
  copy (ema_note_readings is empty). With one snapshot per year, ema_ar_items has no history: no worked date and no
  changed note on any row.

---------------------------------------------------------------------------------------------------------------------

## 1. Coverage of each join

### 1.1 The 837's charges and the 835's lines (m03)

The 835's lines, by how each found its charge:

| how | lines | share | paid on the 835 |
|---|---|---|---|
| by the line control number the 835 echoes | 371,493 | 84.9% | $29,017,014 |
| by bill + date + code (+ the part and distinct-procedure modifiers when two charges share a code and day) | 51,598 | 11.8% | $1,800,517 |
| to the service only (several charges of one code and day, modifiers do not tell them apart) | 910 | 0.2% | -$21,768 |
| no charge found | 13,791 | 3.2% | $631,596 |

Why no charge was found (dollars paid on the 835):
- the bill has no 837 at all, paid before 2024-03 (sent before the 837 history starts in January 2024): 7,503 lines, $487,665;
- the bill has no 837 at all, paid 2024-03 or later (sent outside the feed: paper, another route): 5,487 lines, $76,753;
- the bill is on the 837, the code is not (the payer recoded without SVC06): 595 lines, $65,258;
- the bill is on the 837, the date is not: 193 lines, $1,594; other: 13 lines.

423,091 lines found one charge; 1,298 of them answer a claim id of the bill that no 837 on file carries (a resubmission
sent another way).

The 837's charges, by whether any 835 answered them:

| charge | charges | share | billed (837) |
|---|---|---|---|
| answered, found by the line control number | 276,968 | 90.1% | $51,111,248 |
| answered, found by bill + date + code | 9,139 | 3.0% | $1,480,457 |
| answered only as a service of several charges | 82 | 0.03% | $18,517 |
| no 835 line at all | 21,353 | 6.9% | $4,111,585 |

The 835 echoes the 837's charge exactly on 356,153 of 361,184 lines matched by line control number (the 835's billed
charge equals the 837 line's).

### 1.2 The 835's lines to Production, and the posting of their checks (m04)

Of the 268,744 live 835 lines whose own date of service is in Production's window, 267,930 (99.7%) find their EMA line by bill +
date + code, 119 more by the patient key (EMA line with no bill), 400 find the bill in EMA but not the service ($58,204
paid) and 295 do not find the bill ($10,230 paid).

The payment on each of the 200,449 lines with money, against EMA's posting of its check (EMA's payment rows carry the
835 transaction their check number matched):

| payment | lines | share | amount |
|---|---|---|---|
| paid, posted on its own EMA line | 194,874 | 97.2% | $20,872,989 |
| taken back, posted on its own EMA line | 3,383 | 1.7% | -$867,509 |
| paid, its check never posted in EMA | 1,619 | 0.8% | $122,669 |
| paid, posted on another line of the same bill | 347 | 0.2% | $66,303 |
| paid, its check posted but not on this bill's lines | 181 | 0.1% | $10,690 |
| taken back, its check never posted in EMA | 33 | 0.0% | -$3,534 |
| taken back, its check posted but not on this bill's lines | 8 | 0.0% | -$1,038 |
| taken back, posted on another line of the same bill | 4 | 0.0% | (under 5) |

### 1.3 The 837's charges to Production (m04, m04b)

Of the 202,747 charges in Production's window:

| how the charge found its EMA line | charges | share | billed (837) |
|---|---|---|---|
| by bill + date + code | 189,566 | 93.5% | $35,000,750 |
| only by the 837's patient key + date + code (the EMA line has no bill) | 12,978 | 6.4% | $2,521,350 |
| by the patient key, the EMA line mapped to another bill (or mixed) | 41 | 0.0% | $5,937 |
| no EMA line (the bill is not in EMA) | 162 | 0.1% | $22,810 |

The charges reached only by the patient key are the claims nobody answered on an 835 (12,915 of the 12,978): EMA's link
map takes a link's bill from 835 checks and the A/R, so a claim with no 835 stays unmapped. The 837's patient key
(keyed name + birth date, the same salt as EMA's) maps 14,539 of the 15,156 EMA lines with no bill to exactly one 837
bill (96%; 46 match two or more bills, 571 none). Today only the 837 never-answered pass reads it (detect._837_send_info, _who); EMA's link map does not.

EMA's 204,359 lines the other way: 186,945 (91.5%) carry a charge on the 837 by bill + date + code; 14,732 (7.2%) by the
patient key; 1,282 lines ($243,110) have no 837 charge though an 835 answered them; 3,259 services ($1,794,665 of EMA
charges) have no 837 charge and no 835: 1,562 surgery-center facility services ($1,283,248: their claims are not in the
837 feed) and 1,697 office services ($511,417), most of them recent (below, 1.4).

### 1.4 Production and the A/R (m04, m04c)

- Every A/R row with a claim link has its Production line (8,199 of 8,199). 1,454 rows have no claim link: 1,234
  patient (self-pay) rows ($12,969), 220 insurance rows (165 secondary, $7,525; 53 primary, $6,945; 2 tertiary).
- The A/R is a window, not the open balance: of the 13,503 Production lines with a balance, 8,182 are on the A/R and
  5,321 are not (3,812 of them status paid with $389,658 open, the patient's part; 841 pending with $135,670).
- On the 8,193 lines both carry, the balances agree on 7,585; the A/R is lower on 561 (by $198,175) and higher on 47
  ($18,903). The A/R splits a line's balance by coverage and keeps the patient's part on a patient row with no claim
  link; measured per service against the 835's patient share, 62 differ by no more than it and 503 by more (likely: the A/R
  window keeps only some coverages of a line).
- A/R rows to the 837's charges: 7,004 (72.6%, $794,545) find their charge; 1,454 have no bill; 1,194 ($296,636) carry a
  bill the 837 does not have (m04c). Of those, 123 reach an 837 charge by the patient key (118 of them surgery-center
  claim ids); 1,046 office rows have no 837 by bill or by patient (978 pending, $195,670; 54 not sent, $9,487; 14
  denied or rejected), and 25 surgery-center rows. 924 of the 1,051 office rows are services of 2026-10 and 2026-11 (all
  but one carry submission C017): sends of the last weeks are missing from the 837 on file, or went another route (the
  837 on file runs to the reports' week). No check of the code watches the 837 feed's freshness.

### 1.5 837 claims never answered (m05)

10,734 of 158,572 sends with lines (6.8%) have no answer on any 835: 8,187 primary sends ($3,280,372), 2,099 primary
sends made on or after 2026-10-21 ($683,013), 388 to the 55 payer ids that never answered any charge on an 835
($140,181), 48 to a second payer (8 of them recent), 12 whose bill was answered under another claim id.

The 21,353 charges with no 835 answer, by what EMA shows:

| what EMA shows | sent earlier | | sent on or after 2026-10-21 | |
|---|---|---|---|---|
| | charges | billed | charges | billed |
| insurance paid, from a check no 835 on file carries | 10,306 | $2,033,259 | 289 | $52,741 |
| service before Production's window (no EMA facts) | 4,321 | $829,796 | - | - |
| open, nothing posted | 315 | $62,442 | 3,905 | $623,232 |
| $0 by adjustments (written off or contractual) | 1,849 | $335,806 | 11 | $666 |
| open, an insurance answer posted with no 835 | 119 | $24,747 | 9 | $1,021 |
| open, status rejected | 47 | $8,723 | 8 | $753 |
| open, status not sent (or not sent and rejected) | 7 | - | 1 | - |
| $0, the patient paid or was adjusted | 66 | $8,210 | - | - |
| $0, nothing posted (charge reversed or a $0 line) | 22 | $118,351 | 1 | - |
| no EMA line | 77 | $11,365 | - | - |

So half of "never answered on an 835" is answered and paid, on checks the store has no 835 for. Those checks, by EMA's
own cause (m06b): another payee's 835 (separate_payee) $919,368; the VA with no ERA $916,772; a gap in the 835 feed (the
payer sends 835s, this check's is missing) $697,871; no ERA $240,387; other $139,292; no check row $115,703; misnumbered
$14,435. The feed gaps fall in a few months (m06e): posted 2025-10 $86,498, 2025-12 $167,477, 2026-01 $60,951, 2026-04
$33,415, 2026-06 $49,134, 2026-07 $33,696, 2026-10 $160,565, 2026-11 $28,433.

### 1.6 Corrected (7) and void (8) claims and their originals (m05)

911 replacement and void claims (876 and 35):
- by REF*F8: 840 (92%) name the payer's claim number (CLP07) of an 835 claim of the same bill; 71 name no 835 claim on
  file; none names another bill's claim.
- by line control number: 777 reuse every line control number of an earlier send, 79 some, 55 none.
- by bill: 878 have an earlier send of the bill; 33 have none on file (their original predates the 837 history).
- their answers: 667 answered since with a payment, 176 answered since with $0 or a takeback, 68 not answered since.

4,186 frequency-1 sends also carry an F8 (4,055 naming an 835 claim of the same bill): EMA puts the payer's claim number
on resubmissions. The code reads F8 only to find voids.

### 1.7 The second payer and the first payer's answer (m05)

- 4,441 sends to a second or third payer (SBR01 S or T): 4,029 (91%) follow the first payer's 835 answer of their lines;
  247 come before it (the first payer answered again later); 165 have no first-payer answer on any 835 ($79,002).
- Their AMT*D (paid by payers before) equals the first payer's 835 payments on those lines to the cent on 3,830 of
  4,027 (95.1%); 184 say more paid ($84,922 more), 13 less.
- The 835's 103,329 secondary answer lines (status 2, 3, 20): 89,372 (86.5%, $2,963,875) came by crossover after a
  status-19 primary answer, with no 837 to the second payer; 8,533 (8.3%, $197,439) after an 837 to the second payer;
  3,993 have no 837 charge; 1,108 ($20,146) neither crossed over nor sent on an 837 on file; 323 only to a service group.

---------------------------------------------------------------------------------------------------------------------

## 2. Reconciliation per charge (m06, m06b, m06c, m06d, m06e)

The identity: billed (837) = insurer paid (835 net of reversals and of the line ledger's PLB takebacks) + patient paid +
contractual + written off + still open (EMA). Since EMA's box always holds, a service reconciles to the cent exactly when
the 837's charge equals EMA's charge and the 835's money equals EMA's insurance money (and the A/R's balance equals
EMA's where the A/R holds the line).

| service (Production's window) | services | share | billed | residual |
|---|---|---|---|---|
| 837 + EMA + 835: reconciles to the cent | 169,405 | 82.6% | $31,259,541 | $0 |
| 837 + EMA, no 835: reconciles (no insurance money on either) | 6,251 | 3.0% | $1,060,438 | $0 |
| 837 + EMA, no 835: EMA has insurance money no 835 on file carries | 10,323 | 5.0% | $2,056,152 | $1,490,250 |
| 837 + EMA + 835: EMA has insurance money from checks no 835 on file carries | 9,884 | 4.8% | $1,888,977 | $433,944 |
| 837 + EMA + 835: the same check, a different amount on this line | 1,538 | 0.8% | $697,273 | $208,451 |
| 837 + EMA + 835: an 835 payment EMA did not post on this line | 1,229 | 0.6% | $194,183 | $99,698 |
| 837 + EMA + 835: the A/R's balance differs from Production's | 491 | 0.2% | $94,258 | $0 |
| charge differs: EMA's charge $0 (reversed or voided in EMA) | 206 | 0.1% | $143,669 | $142,473 |
| charge differs: EMA's units differ from the 837's | 157 | 0.1% | $62,890 | $39,409 |
| 837 + EMA + 835: a PLB takeback the line ledger counts and EMA does not | 125 | 0.1% | $27,227 | $8,168 |
| 837 + EMA + 835: several money reasons at once | 117 | 0.1% | $37,639 | $21,643 |
| other (no 835: A/R differs 30, same check 14, several 3; charge lower or higher 3) | 50 | 0.0% | - | - |
| no 837 charge (EMA only, mostly facility lines and recent office claims) | 3,259 | 1.6% | EMA $1,794,665 | - |
| no 837 charge (EMA and 835) | 1,279 | 0.6% | EMA $241,825 | - |
| no EMA line (835 only, 837 and 835, 837 only) | 711 | 0.3% | $22,810 | - |

- All three feeds: 183,049 services; 169,405 (92.5%) reconcile to the cent, $31.26M of $34.26M billed.
- 837 and EMA: 199,776 services; 175,656 (87.9%) reconcile; the rest carry $2,446,150 of residual, about 80% of it EMA
  money from checks with no 835 on file ($1,962,145 over 20,283 services, m06 reason table).
- Per bill (m06d), 96,451 bills with an 837 charge and an EMA line: 85,444 (88.6%) reconcile to the cent; 1,013 bills
  reconcile though a line does not (money posted on another line of the bill). The "same check, different amount" lines
  are mostly allocation: of 2,136 (check, bill) pairs, 1,830 net to zero over the bill; 217 have EMA posting less than
  the 835 paid ($62,822), 89 more ($119,253).
- By month of service, 74.8% (2026-09) to 93.0% (2026-01) reconcile; the low months are those whose checks fell into the
  835 feed's gaps (1.5).
- The 835 is internally sound: 423,995 of 424,372 lines (not reversals) balance (charge = paid + every adjustment); the
  377 that do not are off by $26,304.
- The 837's charge equals EMA's on all but 366 services (charge differences are rare: EMA's units and charges EMA
  reversed).

---------------------------------------------------------------------------------------------------------------------

## 3. Work now: what the chain shows after each item's listing evidence (m07)

The billers' Work now (stale = 0, status open, in progress or appealed, Work now or Waiting due by 2026-11-24, the
product's owner's work left out): 2,690 items, shortfall $296,514 (2,757 with gold_check's narrower owner list, as the r2
measurement counted). The listing evidence is the trace's own 'since' (findings.trace) for 2,377 items; 310 have none
(300 credit balances, which the trace skips). 2,524 items have an 837 charge, 2,495 an EMA line.

What follows each item's listing evidence (an EMA posting of the listing's own check excluded):

| chain fact after the listing | items | shortfall |
|---|---|---|
| 837: corrected claim (7) | 9 | $1,144 |
| 837: to the next payer (S/T) | 51 | $2,441 |
| 837: sent again to a first payer (P, 1) | 14 | $1,635 |
| 835: a newer answer that paid | 22 | $2,722 |
| 835: a newer answer, $0 or denied | 120 | $10,921 |
| 835: a newer reversal | 18 | $2,089 |
| EMA: an insurance payment posted | 29 | $2,625 |
| EMA: an insurance takeback posted | 14 | $1,688 |
| EMA: a routine contractual adjustment posted (CO-45, 253, 144, 59) | 424 | $43,437 |
| EMA: a denial adjusted off as contractual (bundling, not covered, ...) | 301 | $25,952 |
| EMA: a write-off posted | 326 | $27,626 |
| EMA: moved to the patient (PR) | 33 | $2,545 |
| EMA now: balance $0 | 1,204 | $101,776 |
| EMA now: $0, the box reconciles, money came in since the listing | 15 | $1,733 |
| A/R: a note dated after the listing, on the line | 5 | $635 |
| A/R: a patient row on the line; worked or note changed | 0 | - |
| any of these | 1,552 | $136,860 |

Most of what follows a listing is EMA's own posting of the denial or of the routine adjustments (a postings check
excludes the listing's own check by EMA's check number and by the 835's trace number; excluding by trace number changed
no count). By signal, nearly every DENIED_AUTH (198 of 200), DENIED_MISSING_MODIFIER (166 of 167) and
EM_BUNDLED_MOD57_MAJOR (230 of 252) item shows such a posting; NO_ANSWER (3 of 175), EMA_DENIED (4 of 84) and NOT_SENT (0
of 34) items almost never show anything.

The A/R gives the chain almost nothing: patient rows carry no claim link, so "moved to the patient" cannot be read on a
line; one snapshot holds no history; 5 Work now items have a note dated after their listing.

### 3.1 Split by the reviewers' verdicts

Groups: W handled = W with cause already worked, already paid, the patient's share or a duplicate; R or A = right to
list (A: right, the owner's work or the amount); W other = not owed, correctly paid, expired, other.

| population | W handled | R or A | W other | U |
|---|---|---|---|---|
| gold items on this store's billers' Work now | 37 | 304 | 36 | 49 |
| every gold item found in this store (1,124 of 1,200), whatever its state | 179 | 373 | 489 | 83 |

On this store's Work now (the population a new rule would act on):

| reading | W handled shown as handled | R or A wrongly shown as handled | share of those shown that are W handled |
|---|---|---|---|
| any chain fact after the listing | 22 of 37 (59%) | 97 of 304 (32%) | 18.5% |
| the separating facts together (below) | 17 (46%) | 29 (9.5%) | 37.0% |
| work since the listing with no payer's answer since, or EMA settled with money in | 9 (24%) | 4 (1.3%) | 69.2% |

On every gold item in the store:

| reading | W handled | R or A | share W handled |
|---|---|---|---|
| any chain fact after the listing | 120 of 179 (67%) | 133 of 373 (36%) | 47.4% |
| the separating facts together | 79 (44%) | 32 (8.6%) | 71.2% |
| work not yet answered, or settled with money in | 20 (11%) | 7 (1.9%) | 74.1% |

Each fact on every gold item (W handled by cause | R or A):

| chain fact | already worked (92) | already paid (30) | patient's share (42) | duplicate (15) | R or A (373) |
|---|---|---|---|---|---|
| 837 corrected claim after the listing | 12 | 4 | 0 | 1 | 2 |
| 837 sent again (P) after the listing | 10 | 1 | 3 | 2 | 2 |
| 837 to the next payer after the listing | 6 | 0 | 1 | 0 | 2 |
| 835 newer reversal | 9 | 3 | 0 | 1 | 2 |
| EMA insurance payment posted after | 7 | 7 | 0 | 1 | 6 |
| EMA $0, box reconciles, money in since | 5 | 5 | 0 | 0 | 4 |
| the patient's money on the line (any time) | 8 | 5 | 30 | 1 | 22 |
| A/R note on the line after | 1 | 0 | 0 | 0 | 0 |
| 835 newer answer, paid | 6 | 3 | 0 | 1 | 6 |
| 835 newer answer, $0 or denied | 24 | 2 | 5 | 2 | 17 |
| the service paid on another line or claim (any time) | 11 | 11 | 0 | 1 | 21 |
| EMA insurance money and $0 balance (any time) | 6 | 12 | 0 | 0 | 29 |
| EMA routine contractual posted after | 22 | 8 | 9 | 3 | 46 |
| EMA denial adjusted off as contractual after | 11 | 0 | 0 | 1 | 20 |
| EMA write-off posted after | 17 | 0 | 0 | 1 | 21 |
| EMA now: balance $0 | 38 | 19 | 20 | 1 | 103 |
| none after the listing | 28 | 6 | 14 | 11 | 240 |

- Separate cleanly (seldom on right items): the 837 sends after the listing (corrected 17 vs 2, sent again 16 vs 2, next
  payer 7 vs 2), the 835's reversal (13 vs 2), EMA's insurance payment (15 vs 6), EMA settled with money in (10 vs 4),
  the patient's money on the line for the patient's-share items (30 of 42 vs 22 of 373). They are few: together they
  reach 44% of the handled items.
- Do not separate: EMA's balance at $0 (78 vs 103), routine contractual (42 vs 46), a denial adjusted off as
  contractual (12 vs 20), write-offs (18 vs 21), the service paid elsewhere (23 vs 21), a newer $0 answer (33 vs 17: on
  right items it is the payer's answer that keeps the item worth working).
- 59 of the 179 handled items show nothing after their listing in any feed (28 already worked, 14 the patient's share,
  11 duplicates, 6 already paid): what showed them handled predates the listing or is in no feed the store holds.
- This matches the trace's calibration (plans/progress/guard-S.md): the chain can show work, but it cannot decide that
  an item is handled; held items must come back when the payer answers.

---------------------------------------------------------------------------------------------------------------------

## 4. Money left on the table (m08)

Services with an 837 charge in Production's window whose chain shows money still owed by a payer:
- denied: the payer's newest answer pays $0 with a denial (a CO, OA or PI reason other than the contract's own) and no
  payer money since; counted only when this payer paid the code three times since 2025 (2,220 denials of codes the payer
  never pays, $34,034 billed, are left out) and the charge is over $1;
- denied in EMA only: EMA shows a denial, no 835 on file, no payer money;
- never answered: no 835, no insurance answer or money in EMA, sent over 45 days ago;
- taken back: paid, then taken back, not repaid;
- paid short: the payer's newest answer allowed less than its own most common allowed amount for the same code, part,
  year, clinician and units (at least 5 answers, at least half of them at that amount), by over $1 and 5%; drugs left
  out (their price follows a quantity the 835 does not carry reliably).

Owed is the payer's own usual payment for the code (its median paid per unit since 2025; for never answered and EMA-only
denials, the code's median over payers when the payer has none), or the shortfall for a short payment.

16,897 services owed by a payer, billed $2,309,033, owed $713,478. Apart from the rest: the owner's questions and rules,
7,989 services, owed $154,965: G2211 denied (7,472 services, $28,126; detect.OWNER_WORK_SIGNALS) and code 77600 (517
services, $126,839; the owner's hide rule, "not pursued from any payer").

The other 8,908 services, by state, item and work since the payer's last answer:

| chain state (services, owed) | listed (Work now or Waiting) | item expired | item closed | no item, work since | no item, no work since |
|---|---|---|---|---|---|
| denied | 1,270 ($86,979) | 639 ($63,298) | 542 ($32,357) | 6 ($438) | 201 ($13,155) |
| denied in EMA only | 30 ($1,471) | - | 2 | 1 | 296 ($17,092) |
| never answered | 130 ($9,042) | 35 ($2,187) | 18 ($1,072) | 19 ($1,655) | 207 ($11,995) |
| taken back | 34 ($2,666) | 23 ($30,263) | 14 ($1,680) | 2 | 65 ($7,663) |
| paid short, a day with another procedure | 87 ($7,023) | 21 ($901) | 293 ($9,172) | 17 ($581) | 3,546 ($189,178) |
| paid short, alone on its day | 107 ($8,839) | 24 ($1,203) | 140 ($3,866) | 7 ($160) | 1,132 ($54,292) |

Work since the payer's last answer is rare: 132 services had an 837 sent since, 10 an A/R note (an EMA posting is read as
EMA closing or moving the money, not as work).

Where denied, never answered or taken-back money has only closed items, the items closed as (a service can have several
items): accepted, a staff write-off 345 ($19,635); done on the patient's side (applied to the patient's share 68,
settled by the patient 34, moved to the patient 20, the patient paid with no answer 16, paid by the patient after the
first payer 12) 150 ($8,200); resolved, auto-closed 39 ($4,239); done, voided in the archive 18 ($1,198); done, the
global period answered 14 ($745); done, charge removed 6 ($521); 16 more in groups under 5.

The three sets with no item and no work since the last answer:

| set | services | owed | billed |
|---|---|---|---|
| left on the table: still open in EMA | 234 | $14,504 | $37,794 |
| given up without an item: closed in EMA with no payment (written off or adjusted as contractual) | 415 | $26,791 | $165,670 |
| paid short, the rest adjusted off in EMA (a possible underpayment; the contract decides) | 4,622 | $241,551 | $974,267 |

- Left on the table, still open (234): never answered 132 ($6,310), denied 30 ($3,718), taken back 12 ($2,397), paid
  short 56 ($1,919), denied in EMA only 4. By age of the last answer or send: 0 to 90 days 111 ($6,318), 91 to 180 days
  51 ($2,462), 181 to 365 days 63 ($4,653), over a year 9 ($1,071). E/M 94 ($3,509), destructions 50 ($1,901), biopsies
  37 ($1,993). Top payer groups: Anthem / BCBS 33 ($3,658), Cigna 17 ($2,201), Humana Medicare Advantage 19 ($1,463).
- Given up without an item (415): denied in EMA only 291 ($16,892), denied on an 835 79 ($3,400), taken back 37
  ($3,432), never answered 8 ($3,068). By age: 181 to 365 days 145 ($11,284), over a year 141 ($7,900), 0 to 90 days 74
  ($3,827), 91 to 180 days 55 ($3,781). Top payer groups: VA Community Care 94 ($6,009), Humana Medicare Advantage 58
  ($3,961), Anthem Medicare Advantage 33 ($3,765), Anthem / BCBS 85 ($3,673), UHC Medicare Advantage 56 ($3,643). Top
  codes: 99024 85 ($1: the post-operative visit pays nothing), G6001 79 ($9,135), 99213 43 ($1,560), 99214 38 ($2,548),
  88305 24 ($2,334), 77280 16 ($2,708).
- Paid short with the rest adjusted off (4,622): 3,509 on days with another procedure ($187,764), where the payer may
  rank the day; 1,113 alone on their day ($53,787). Mohs 388 ($85,197), repairs and flaps 439 ($62,596), destructions
  1,402 ($37,236), biopsies 1,002 ($30,892), E/M 1,096 ($15,867). Humana Medicare Advantage 1,561 ($102,664) and
  Anthem / BCBS 1,495 ($97,951) carry 83% of it. A payer group mixes products with different fee schedules (the 837's
  group numbers, READ_VERSION 5 on wip/insurer-837, would split them): read this set as an upper bound.

### 4.1 Against the A17 auditor's left-on-table

A17 (rel/a17_base, an earlier copy, its own per-unit rules) leaves 853 services on the table in Production's window. 360
of them are in this chain's sets: 154 in the owner's set (A17 counts G2211 and 77600 denials), 94 paid short, 94 given
up, 15 still open, 3 other. Of the other 493: A17 short where this chain sees the payer's money (107) or a $0 answer
(115); A17 never answered where EMA's line is at $0 with no 835 (120), where payer money is on file (13), or where EMA
posted an insurance answer with no 835 and no denial (12); A17 denied where this chain sees an EMA-only denial that is
listed (23), payer money (17), a $0 answer with EMA at $0 (14), or no 835 with EMA at $0 (15); 10 have no 837 charge
here; 47 in smaller groups.

The other way, this chain's sets hold 12,900 services A17 does not leave on the table: denials A17 calls not payable
(7,266, of which 7,247 are G2211), short payments A17 calls paid (4,506), denials A17 also calls denied but not left on
the table (496: 329 on 835s and 167 in EMA only, listed or outside its windows), EMA-only denials A17 calls zero charge
or no feed (195), never answered that A17 also calls never answered (111), and 326 more in smaller groups.

The two agree on where the money is (denials EMA closed without a payment, never-answered claims, the owner's
questions) and disagree on short payments: A17 ranks procedures across the day and reads its own rates, and calls nearly
all of this chain's "paid short" paid. A per-charge record needs the payer's product and the day's ranking before it
can call a payment short.

---------------------------------------------------------------------------------------------------------------------

## 5. What one reconciled record per charge would decide

1. The charge's identity is already in the data: the 837's line control number is unique per bill, date and code,
   repeats on every send of the line, and the 835 echoes it on 84.9% of lines. With bill + date + code (+ the 26/TC and
   distinct-procedure modifiers) as the fallback, 96.9% of 835 lines and 93.1% of charges join. No rule reads it today.
2. The 837's patient key joins the 6.4% of charges (and 14,539 EMA lines) EMA's link map cannot: the claims never
   answered on an 835, exactly the ones the never-answered rules and the left-on-table measure need.
3. With the three feeds present, 92.5% of services reconcile to the cent. What breaks the identity is mostly not a
   mistake on the line: $1.96M of EMA's insurance money comes from checks the store has no 835 for (another payee's
   835, the VA, months with gaps in the 835 feed). A record per charge would show these as "paid, proof in EMA only",
   and the gaps as blindness in dollars (rule 3), month by month.
4. "Never answered on an 835" is half paid: 10,595 of 21,353 charges have the payer's money in EMA. Only 315 charges
   ($62,442) sent before 2026-10-21 are open in EMA with nothing posted.
5. Corrected claims and the second payer join cleanly (F8 to CLP07 on 92%, line control numbers on 94%; AMT*D equal to
   the first payer's 835 to the cent on 95%), and 86% of secondary money arrives by crossover with no 837 at all.
6. The chain cannot decide "already handled": its separating facts reach 44% of the reviewers' handled items and also
   appear on 9% of right items; 59 of 179 handled items show nothing in any feed after their listing. It can show the
   evidence on the item, hold an item while a resend or appeal waits, and bring it back on the payer's answer.
7. Money left on the table that no item lists is small where the chain is sure (234 services, $14,504 still open; 415
   services, $26,791 closed in EMA without a payment or an item), large where it is a question for the owner (G2211 and
   77600, $154,965) and uncertain where it depends on rates (paid short, up to $241,551).
8. Two feed checks the data asks for: the 837's freshness (1,046 open A/R rows have no 837 by bill or by patient, most
   of them services of the last two months) and the 835's completeness by check (EMA's checks with no 835, by payer and
   month).
9. One whole stream is outside both X12 feeds: the surgery center's facility claims (1,562 services, $1,283,248 of EMA
   charges) have no 837 and no 835 on file; only EMA's reports see them, so no rule that starts from an 835 or an 837
   can list or close them.
