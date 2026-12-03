# Code map: how the four feeds come together per charge (release candidate dcc7194)

Read from the detached worktree `scratchpad/chain/code` (dcc7194). Line numbers are dcc7194's unless a branch is named.
Numbers in [brackets] are aggregates measured read-only on `scratchpad/rel/r2_measure/world.sqlite` (the candidate's
own cycles on the practice's data as of 2026-11-24) by the count-only scripts in `scratchpad/chain/q/`. No row, name,
id, date or amount of one claim appears here.

A "charge" below is one service line the practice billed: one patient, one date of service (DOS), one code, its
modifiers and units.

---------------------------------------------------------------------------------------------------------------------

## 0. One charge, five identities

| Feed | Store tables | Row identity | What names the charge | Modifiers | Units | Measured |
|---|---|---|---|---|---|---|
| 837 (what was sent) | `claims_837`, `lines_837` (x12_837.py 49-63) | `claim_837_key` = file sha256[:16]:envelope:ST:claim seq (x12_837.py:280); `line_837_key` = + line seq (:359) | CLM01 claim id (PCN) + DTP*472 DOS + SV1 code + **REF*6R line control number** (:330) | SV1-01-3..6 | SV1-04 | [158,573 sends, 153,907 claim ids, 327,332 lines; every line has a REF*6R] |
| 835 (the payer's answer) | `transactions`, `claims`, `lines`, `adjustments`, `remarks`, `plb` (store.py 29-152) | `line_key` = transaction_key:claim seq:line seq (x12_835.py:361, 518, 603) | CLP01 PCN + DTM*472 DOS + SVC code (SVC06 = billed code) + REF*6R echo (:466) | payer's echo | SVC05 / SVC07 | [438,665 lines; 409,994 carry a REF*6R] |
| Production (what EMA posted) | ledger `postings` (separate file, ema_ledger.py 107-126) summarised into `ema_lines`, `ema_line_payments`, `ema_line_reasons`, `ema_checks`, `ema_link_events`, `ema_link_map` (ema_reports.py 1416-1470) | `(link, svc, cpt)` (ema_lines PRIMARY KEY) | EMA claim **link number** only: no claim id, no line id | **none** (the report has no modifier column, ema_reports.py 1732-1745) | per posting | [204,359 lines; 13,727 with no bill mapped] |
| A/R (what EMA says is open, with notes) | `ema_ar`, `ema_ar_items`, `ema_claim_links` | `item_key` = `I|claim id|cpt|svc|coverage|k`, k = the order the same base appears in the file (ema_reports.py 2136-2145) | claim id + cpt + svc | none | none | [9,653 rows] |
| Weekly exports (legacy fifth feed) | `ema_rows` | `row_fingerprint`; `bill_item_id` | claim id + cpt + DOS + modifiers + units + charge | yes | yes | [94,660 rows] |

The key every rule actually joins on is the **bill** (`bill_of(PCN)`: the EMA claim id less its submission suffix
C017, C024 ...) plus **DOS plus code**, with the part of the service (26, TC, whole) read from the 835's modifiers
(codes.component_of). REF*6R is used only inside the 835 (states.paid_proof 2325-2347, archive_rules._group_of 721-756).
**No code reads `lines_837.line_control_number`** (grep of the whole package), although
[371,281 835 lines match an 837 line on (PCN, REF*6R)].

`bill_of` itself is written five times: detect.py:1029 (regex :979), archive_rules.py:131, states.py:351,
selfcheck.py:264, ema_reports.bill_of_claim 1159. They disagree on the surgery center's F-prefixed ids and on
whitespace (detect and archive_rules keep `F...C017` whole; selfcheck and ema_reports strip the suffix and keep the F;
states strips only 14-character ones). detect itself uses both its own `bill_of` and `ema_reports.bill_of_claim`
(run_secondary_not_billed 12043, 12071). [F-shaped ids: 0 on 835s, 0 on 837s, 120 on the A/R]: latent today.

---------------------------------------------------------------------------------------------------------------------

## 1. Each feed's way into the store

### 1.1 The 835
- Entry: dropbox_sync.ingest_new_files (router 905-931: x12 files that are not 837 go to `remits`), trizetto.pull 555
  (batches to the same loaders), uploads and intake (intake.ingest_queued 199-224 calls the same router),
  store.ingest_835_paths 661-712 (bulk folder load).
- Parser: x12_835.parse_835_bytes 220. Everything is kept: CLP, NM1 (patient, insured, rendering, crossover carrier TT,
  corrected payer PR), REF (F8, 1L, CE, EA, 1W, BB, G1, 6R, LU, others in JSON), DTM, CAS triplets (adjustments, one row
  each), LQ/MOA/MIA (remarks), AMT, QTY, PLB. Unhandled segments become `problems` rows.
- Store: store.ingest_parsed 612-659. A file seen by sha256 is skipped; a transaction whose content fingerprint (ST..SE
  without control numbers, x12_835.py:700) is known is skipped. The compact store (serverless image) drops `file_sha256`
  on claims and lines (store.py 634-638).
- Copies of one remittance: store.mark_superseded 713-777 (`transactions.superseded`; SUPERSEDE_RULE "2"); every
  reader filters `superseded = 0`. recheck_supersession 773 re-decides after a rule change or a run stopped mid-way.
- Reread: **none**. x12_835.VERSION ("1.0", :24) is not stored; a parser change reaches only files read after it.

### 1.2 The 837
- Entry: the same routes as the 835: dropbox_sync 916-927 (head contains `*837*` or `GS*HC*`), store.ingest_835_paths
  679-686 (same sniff), TriZetto batches (trizetto 620-627 count `claims_837`), uploads and intake through the router.
  An upload's preview parses without the salt (uploads.py:330).
- Parser: x12_837.parse_837_bytes 146-380, READ_VERSION 4 (:47).
  Kept per claim (CLAIM_COLS 75-77, EXTRA_CLAIM_COLS 67-71): CLM01 PCN, total charge, frequency (CLM05-3), place of
  service (CLM05-1), payer name and id (2010BB), billing and rendering NPI, member id (2010BA NM1*IL), BHT04 as the send
  day, REF*F8 original reference, REF*G1 prior auth, SBR01 payer place (P/S/T), SBR09 filing indicator, relationship,
  keyed patient name / name+DOB / first name (never the name), the other payer just before this one (2320/2330B: name,
  id, place, AMT*D paid by payers before, AMT*EAF or lines' AMT*EAF or CAS*PR left to the patient).
  Kept per line (LINE_COLS 78-79): code, modifiers, charge, units, DOS (line DTP*472, else the claim's), diagnosis
  pointers, REF*6R, rendering NPI.
  Dropped: HI diagnosis codes (pointers only), every REF and NM1 of the other payers' loops except 2330B's name and id
  (326-329, 249-253), so the other payer's own claim number is lost; 2430 SVD line paid amounts (SVD only marks the loop
  adjudicated, 321-325); CN1, NTE, K3, AMT*F5; addresses and SBR03/04 (until READ_VERSION 5 on wip/insurer-837); 2420
  line providers other than NM1*82; LIN/NDC.
- Store: ingest_837_file 389-404 (INSERT OR IGNORE; a `files` row of kind '837'). No catalog, no supersession, no
  de-duplication across files: one claim id sent twice is two rows [3,509 claim ids sent more than once; 8,287 (PCN,
  REF*6R) pairs appear on more than one send]. No freshness check (selfcheck.CHECKS 824-900 has feed_835 and feed_ema
  only; selfcheck.blindness 3630 covers the 835 and EMA's reports only).
- Reread (what a new READ_VERSION brings): x12_837.files_to_reread 407-412 lists files whose claims have
  `read_version < READ_VERSION`; reread_837_bytes 415-430 updates, by claim key, only EXTRA_CLAIM_COLS plus
  REREAD_CLAIM_COLS (payer, payer id, member id, rendering NPI) and the lines' rendering NPI. It never adds or removes a
  claim or a line and never rewrites any other line field; a file whose keys changed stays "stuck" (pipeline.reread_stuck
  355-360).
  - Server: pipeline.reread_837 370-444, called once a cycle with a 1,200 s deadline (pipeline 804): the `files` row's
    path, else a file of the same name and bytes under REMITWATCH_DATA_DIR or the kept uploads.
  - Serverless: cloud.reread_837 1126-1210, called at cloud 2487-2496 with half the run's budget: Dropbox, by the name
    the file was read under (`dropbox_seen`), never the first-load archive.
  - A file a host cannot find is kept as read (meta `x837:reread`, pipeline 332-352): the two hosts can hold different
    837 facts for the same claims.
- **Measured worlds**: [`claims_837` has the 18 READ_VERSION-1 columns only, no `read_version`, in rel/r2_measure,
  eit/run and every fx/*_measure world]. plans/tools/world/cycle_run.py runs detection only, never reread_837, so every
  gold and A17 measurement ran without the 837's patient keys, payer place and other payer's answer (the code skips
  them when the column is absent: detect 8654-8691, 9255-9263, 10082-10086, 10188-10197; story 223-247).

### 1.3 EMA's Production report
- Entry: ema_reports.recognize 548 (exact column names) then ingest_file 2482 -> _ingest_production 2624 ->
  ema_ledger.apply_production_file 1176. Read only where `ema_reports.switch()` (1396-1402) says 'all': default 'all' on
  a server, **'ar' on a serverless host** (a Production file waits there; cloud.ema_reads_text 72-85 says so).
- Reader: iter_production 1714-1937 streams `Posting` tuples (1683-1710): posted, svc, cpt, units, link (from the claim
  link URL), check_no, reason group/code/kind, claim status and action, payer, plan, primary and secondary payer, payer
  claim control number, keyed person (name+DOB) and name, charges, insurance charges, insurance paid, patient paid,
  contractual, non-contractual, patient adjustment, allowed, flags. Dropped: names, DOB, descriptions, staff, **any
  modifier, any line id, the claim id**.
- Ledger: postings under the box invariant (ema_ledger.py header 1-31; Ledger.commit 787), retention RETAIN_DAYS 1100
  (730 serverless, :55-56). refresh 2161: Part A (_part_a 1400) summarises the whole ledger into ema_lines (one row per
  link, svc, cpt), ema_line_payments, ema_line_reasons, ema_checks, ema_months, ema_link_events; Part B (_part_b 2053)
  builds the claim-link map (_map 1747-1891), facility links (_facility 1893), patient_day (_patient_day 1924), keep marks
  (_keep 2010; every line is kept, keep_rule_sql 1309).
- Reread: the catalog's `waiting` / `reread` statuses (pipeline.reread_waiting 446); MAP_RULE, KEEP_RULE and the
  payer-name rules hash re-map without a new file.

### 1.4 EMA's A/R report
- Entry: recognize -> _ingest_one 2574 -> apply_ar 2995 -> apply_ar_snapshot 3019. Read on both hosts.
- Reader: iter_ar 1988-2172. Kept: claim id, link, party, coverage, balance type, current and bucket balances (exposure),
  denial amount, aging and follow-up dates, claim status (+ class), claim action, cpt, denial category, payers, keyed
  name and MRN, initials, and of the billing note only `has_note`, its length, a keyed hash, and what
  states.classify_note (418) reads into `note_kind`, `note_date` (resolved on the file's as_of, _stage_ar_notes 1960),
  `note_wait`. The note's words are dropped.
- The A/R is a window (header 18-20): lines with activity in 30 days, denied lines, lines with no aging date. Each file
  becomes the snapshot of the service years it spans; `ema_ar_items` keeps a history per item_key (first_seen,
  note_changed, worked_on, worked_how). Because k in the item key is the order of a repeated (claim, cpt, svc, coverage)
  in the file, a second line of one code and day can take the first one's key and history when the first leaves the
  A/R [11 of 9,653 rows are a second occurrence].

### 1.5 EMA's weekly exports (legacy)
- ema_exports.iter_rows 412 -> store.ingest_ema_rows (INSERT OR IGNORE by row fingerprint). link.build_links 133-250
  joins 835 lines to charge rows by claim id = PCN, DOS, code (SVC06 first), modifiers, units, charge (exact or
  fallback), and ERA rows by (claim id, cpt, DOS) into `line_handling` (WRITE_OFF / TRANSFER / IGNORE). Detector.load
  reads `line_links`, `line_handling`, EMA insurance payments (`ema_paid`, 1497-1516) and EMA patient ids.

### 1.6 Two hosts and the dashboard's copy

| | Server (file store) | Serverless (compact image, cloud.py) | Dashboard's copy (cloud.SERVING_TABLES 1587-1640) |
|---|---|---|---|
| 835 | all | all; no `file_sha256` on claims/lines; two indexes only (store.COMPACT_INDEXES) | claims/lines of the items' bills |
| 837 | all; reread from disk | all; reread from Dropbox by name | claims_837/lines_837 of the items' bills, **without** line_control_number, original_reference_number, subscriber_id, prior_auth or keys (CLAIMS_837_COLUMNS 1582, LINES_837_COLUMNS 1585) |
| Production | ledger + summaries | **not read by default** (switch 'ar'): no ema_lines, payments, reasons, link events, months; link map from the A/R only | summaries the store holds |
| A/R | yes | yes | ema_ar of the items |
| Detection | daily | only on "Run the analysis now" | never |

So on the serverless site every Production-based fact below (EMA payments closing items, settled_in_ema, staff
write-offs, money conservation, the trace's EMA kinds) is absent and its lists differ from the server's.

---------------------------------------------------------------------------------------------------------------------

## 2. The joins

### J1. 837 line to 835 line
- Keys used: bill_of(PCN) for the claim; (DOS, code) for the service. Never REF*6R, never the payer claim number.
  Places: Detector.load `bill_units` 1407-1420 (units > 1 only, by (PCN, DOS, code) then charge), `billed` 1485-1494
  ((PCN, DOS) -> codes, for DOWNCODE_VS_BILLED via billed_higher 2544); _fill_setting 1529-1577 (place of service by
  PCN, a frequency-7 send first); _billed_same_day 5873 (MPPR); _load_837 6362-6433 and the never-answered pass;
  states._s837 1252-1291 (sends of the bill with their (DOS, code) set); story._rows_837 213-275.
- Measured gaps of the 835 echo against the 837 line it names [of 371,281 matched lines]: units empty on the 835
  (SVC05 and SVC07 empty or 0) [56,065]; modifiers differ [2,037], an 837 modifier missing on the 835 [1,771]; code differs
  without SVC06 [288]; charge differs [5,070]; units differ [154]. Where the 835 leaves units empty the code falls back
  to `_units_from_bill` 3119-3131 (only when the line's adjustments account for its whole charge, then SVC07, then
  bill_units by (PCN, DOS, code) and charge) else 1.
- Fails when: no REF*6R (not used anyway); the payer drops 59/XS/76/RT/LT (archive_rules._group_of then cannot tell the
  lines apart and falls back to charge); two lines of one code and day (835 [13,352 groups, 33,968 lines]; 837 [4,436
  groups, 9,317 lines, 3,842 of the groups told apart only by modifiers]); a resubmission under a new claim id (joins by
  bill, fine) or under another bill (only resolve_elsewhere's patient keys find it, 4381).

### J2. 835 to 835 (reversals, takebacks, copies, re-adjudications)
- detect._build_ledger 2570-2911: payments by (bill, code, DOS); a claim status 22 line cancels a payment of the same
  service and amount from the same payer (ids and names joined claim by claim), else of the same payer claim number;
  PLB WO/FB/J1 (+CS/72 netting) naming a claim take from that payer's payments; `standing`, `took`, `plb_took`,
  `rev_took`, `ledger_taken` (_save_taken 2912). Copies of one answer the same day: _answer_copies 5305.
- archive_rules keeps its own view: _restated_claims 478, _link_submissions 527 (frequency family 1 vs 7/8),
  _missed_takebacks 548, _net_payments 580.
- states._r835 697-855 reads the 835 again per bill (every submission, every payer) with reversal pairing
  (_pair_reversals 867) and the ledger's `ledger_taken`.
- Fails when: a reversal's original is not on file [A17: 1,647 reversal lines, $327,825.52 not on file]; a recoupment
  names no claim [A17: 279]; the payer reverses under another id and name (handled by payer claim number + amount).

### J3. 835 to Production (EMA's postings)
- link -> bill: ema_ledger._map 1747-1891. Methods [86,908 payment, 4,288 ar, 1,244 facility, 227 patient_day, 3
  conflicts]: 'ar' (the A/R's claim id for the link), 'payment' (each EMA insurance row whose check is an 835 trace votes
  for the bill of the 835 line with the same check, DOS and code, narrowed by keyed name and amount; 2/3 of the votes;
  one visit's split goes to the denied bill), 'patient_day' (an 835 bill with no link takes the link sharing most (name
  key, DOS, code) with charges within 2%), 'facility'. One link maps to one bill; a bill can have several links.
- item -> EMA line: ema_checks._targets 2831-2853 and _outcome_chunk 2976-3054: (bill -> link map, no conflict, not
  facility) then (svc, cpt) with the billed code first, then SVC06's original, then the paid code. states._ema 900-1055
  does the same join on its own (outcome lines first, else the bill's mapped links x the item's services).
- Fails when: two lines of one code and day share one EMA line (`shared_line`, ema_checks 3125-3135, when code_once
  says no); a modifier distinguishes the lines (Production has none; ema_checks.line_parts 2281-2361 recovers 26/TC from
  the 837, the 835 or the weekly exports); a link with no 835 check and no A/R row (a claim nobody answered on an 835)
  is mapped only by patient_day, which reads 835 bills only (pd_bill from `main.claims`) [13,727 ema_lines unmapped];
  a payment posted to the wrong line or under a mistyped check (C1 classify_checks 652: misnumbered, damaged); EMA charge
  edits (no charge identity is kept against the 837).

### J4. Production to A/R
- `ema_claim_links` (claim id <-> link, from the A/R), A/R rows by link (states._ar 1057-1112: rows of the item's bill by
  claim id, plus rows on the item's EMA links). `ema_ar.link` = the A/R's own claim link.
- Not by service: states._ar returns every A/R row of the bill and of its links, and states._evidence 1517-1575 reads
  each row's action, note and follow-up as work on the item, whatever line of the bill the row is. hindsight._touches
  (wip/guard-S) does the same. [Of the listed items (Work now and Waiting) whose bill has A/R rows with a note, an action
  or a follow-up date, 636 have such rows only on other services of the bill (26 of them Waiting, $240; state rules
  work_waiting 14, ema_follow_up 8 among them); 374 have them on their own service.]
- selfcheck line_balance compares A/R lines with their postings (CHECKS 'line_balance').

### J5. 835 to the weekly exports: link.build_links (1.5). `line_handling` feeds `ema_handling` and `written_off_cents`
on items (Detector._emit 4756-4777).

### J6. A claim to its corrected and void claims
- 837 frequency 7/8 with REF*F8 [876 frequency-7 sends, 36 voids; 833 distinct F8 references, 763 of them equal an 835
  CLP07 payer claim number; 837 of the 876 replacements reuse a claim id already sent as an original]. REF*F8 is read
  only by detect._voided_services 12776-12832 (a void whose reference is the payment's payer claim number); a
  replacement is otherwise linked by bill, and its frequency only labels the resend (states._resends_837 1303-1351, "a
  replacement claim") and picks the place of service (_fill_setting).
- 835 side: CLP09 frequency (void answers make no item, load 1424-1427), the payer's received date of a later answer
  as work (states._evidence 1574-1596), archive rule 5 same_day_answers 1618 and _voided_after 1769.

### J7. The same service to the second and third payer, crossovers, COB
- 835: claim status 2/3/20/21 and 19 with NM1*TT (crossover_carrier 3187); paid_cover counts a secondary only when it
  covers half the expected amount (3059-3070); with_second_shares 3072. archive rule 2 other_payer_paid_first 1206, rule
  6 second_payer_share 2146; detect._cob_only 6476-6543 (a coordination denial then answered as secondary by the same
  payer).
- 837: SBR01 place and 2320/2330B (x12_837.later_payers_send 122-133) size and date claims sent to a later payer in the
  never-answered pass (detect 7782-7793, 10188-10197) and the story (story 223-247); settled.secondary_sends 654-680
  takes a bill to another company as work on SECONDARY_NOT_BILLED.
- Production: secondary payer on the line, ema_line_payments.role; run_secondary_not_billed 12015 (its own keys from
  ema_reports.bill_of_claim), _snb_second_postings 11824.

### J8. The patient across feeds
- 835: member id (codes.member_core) and names (detect.patient_keys 842) for resolve_elsewhere 4381 and the
  never-answered pass. 837: keyed names, name+DOB, first name (READ_VERSION 2-3). Production: keyed person and name
  (ema_lines.person, name_key). A/R: keyed name and MRN. The 837 pass joins EMA by keyed name (_ema_by_patient 6842,
  _answered_by_name 6779, _patient_keys 6632); the link map's patient_day and payment votes use the 835's names. Four
  separate implementations of "same patient".

### Failure cases asked about, and what the code does

| Case | What happens |
|---|---|
| No REF*6R | Nothing changes: REF*6R is never the join (it is a tie-breaker inside the 835 only). |
| New claim id after a resubmission | Same bill: joined everywhere by bill_of. Other bill: resolve_elsewhere by patient keys (835 only); EMA by link map; never by the 837's F8. |
| Split lines (payer splits a line across claims, MA15) | archive_rules._groups 692-712 joins halves by lcn; detect.units_billed counts every line. |
| Merged lines (two lesions answered on one line, or two lines one EMA row) | units_paid/units_billed by (bill, code, DOS); EMA shared_line; guard-ML adds the 837's units (claim_file_units). |
| Units | 835 SVC05/SVC07, else _units_from_bill (837 or weekly export, units > 1, only when adjustments cover the charge), else 1. |
| 59 / 25 / 26 / TC | 26/TC: component_of and pays_part (detect 1052) on the 835's modifiers; Production recovers parts via line_parts. 59/XS: unit-making modifiers in archive_rules._group_of; guard-CI's twin_paid. 25: EM bundling rules (run_line_rules), no join use. |
| Bundled codes | run_line_rules bundling branch (BUNDLING_CARCS, M80/N19/M15/N20); procedure paid elsewhere is a hint only (resolve_elsewhere). |
| Recoupments months later | _build_ledger PLB WO/FB/J1 by named claim; TAKEBACK items (_taken_back_items 12532); states.paid_proof drops payments taken back. |
| Claim-level patient payments | EMA posts patient money without a line: ema_lines.pat_paid_joined/pat_join (Part A pa_pat/pa_pj/pa_pad) spread by person, DOS, code; conservation counts unattributed patient money as a gap. |
| Charge edits in EMA | No identity between the 837 charge and EMA's charge: invisible except as a conservation or line_balance difference. |
| A payment posted to the wrong line | ema_checks C1 (misnumbered, damaged checks); an EMA-only payment of exactly the item's paid amount within the lag is taken as its own (_outcome_of own_guess 3168-3178); otherwise it is read as that line's money. |

---------------------------------------------------------------------------------------------------------------------

## 3. Every decision about a charge

### 3.1 Is it listed (detection, Detector.run 13546-13649, in amendment 4.5's order)

| Step | Function | Signals | Reads | Ignores that would change it |
|---|---|---|---|---|
| links | link.build_links 133 | (EMA weekly join) | 835, weekly exports | |
| 2-3 | _ema_prepare 10357 | map, causes, answer times | Production, A/R | |
| 4 | load 1313, build_baselines 1615 | rates, yardsticks | 835 (+837/EMA units, POS) | |
| lines | run_line_rules 4928-5303 | DOWNCODE_*, CODE_CHANGED, DENIED_* (by CARC class), EM_BUNDLED_*, PROCEDURE_BUNDLED, ADDON_BUNDLED, FORWARDED_TO_CARRIER, DENIED_DUPLICATE_UNPAID, UNDERPAID_VS_OWN_RATE, MPPR_EXCESS, SECOND_RATE ... each with `resolved_by=later_payment(...)` | 835 line + ledger; 837/EMA only for billed code (billed_higher) and units | the 837 line it echoes (REF*6R), Production, A/R |
| claims | run_claim_rules 6025 | CLAIM_DENIED_UNPAID | 835 | same |
| hooks | hook_expected 12313, fold_payer_policy 10497 | sizes, payer policy | 835 archive | |
| 5 | run_ema_open_claims 7055 | NO_ANSWER, REJECTED_PRE_PAYER, NOT_SENT (weekly exports' claims) | exports, 837 (dates), 835, Production (claim_answers) | |
| 5 | run_837_open_claims 8079 / _run_837 8099-8549 | NO_ANSWER under id 837_OPEN_CLAIM | 837 (bills no payer answered as primary; resends of answered bills adding services, _837_resends 9034), 835, Production, A/R | 837 facts of every bill a payer answered as primary (6400-6406) |
| 5 | run_ema_report_claims 11311 | NOT_SENT, REJECTED_PRE_PAYER, NO_ANSWER (reports) | A/R, Production | |
| 6 | run_ema_denials 11440 | EMA_DENIED | Production | |
| 7 | run_aggregate_rules 12880 | FEE_SKIM, TAKEBACK, MIPS, SEQUESTRATION, MPPR_POLICY, CONTRACT_RATE_GAP, MA_BELOW_MEDICARE ... | 835 | |
| | run_ema_contractual 11521 | EMA_DENIAL_AS_CONTRACTUAL | Production | |
| 8 | emit_second_rates 3741 | SECOND_RATE, OLD_FEE_SCHEDULE, PROVIDER_RATE_GAP | 835 | |
| 9 | hook_archive_rules 12319, resolve_elsewhere 4381, _voided_denials 12326 | closures, reclasses, folds | 835 archive, patient keys, weekly exports, 837 voids | |
| | run_ema_outcomes 11546 | closures (C6), rebilled | Production | |
| 10 | run_ema_unposted 11642 | REMIT_NOT_POSTED | 835 vs Production | |
| 11 | run_ema_writeoffs 11661 | written off in EMA (C2), overlays | Production | |
| | run_more_rules 11705 | SECONDARY_NOT_BILLED (12015), CREDIT_BALANCE (12228) | 835, Production | the 837 bill to the second payer (read only by states) |
| | _rarely_paid_step 10542, hook_fold 12374, archive.carry_locked_aggregates | | | |
| 12 | save 13122 -> _set_states 12428 -> states.states_of 4910 | heirs, stale rows, states | all (facts_of) | |

### 3.2 Its state (states._decide 3699-4214; facts from states.facts_of 1428-1449: r835, ema, ar, rw, exports, s837, outcome)
In order: a person's report (3757, _reported 4216); a person's status (resolved, dismissed, lost, in_progress,
appealed: 3760-3820); a person's reopen over an automatic closure (3822-3842); stale (3843); INFO_ONLY; EMA_DENIAL_AS_CONTRACTUAL policy;
CONTRACT (owner); BATCH; FEES (takeback repaid in EMA, second share taken back); ... second role short; possible
overpayment; **paid_proof** (2270-2563); archive proven done (_archive_done 2137); paid_by_another_contractor 3099;
credit (credit_of 2570, _credit_left 2846); write-off policy; guard A (settled.applied_to_share 232, charge_reversed
313, recoded_on_837 785, paper_answer 548, staff_writeoff 371, settled_by_patient 429); moved to patient; forwarded
(_forwarded 2579); settled_in_ema 3159; work seen (_work_seen 4250 over _evidence 1451-1608 incl. _resends_837 1303,
settled.redecision_rows 621, settled.secondary_sends 654) -> decided_no_appeal, _note_or_follow 4268, _follow 4505
(answers after the work: paid_on_work, patient_answer, a new denial = work now at once); archive waiting; patient
denial (patient_share 2925, covering_payer 604); expired; likely paid (check_first); _cant_check; open_late; open.

### 3.3 Its closure
- Detection's automatic closure (`auto_status='resolved'` with proof): later_payment 3197-3229 (835 standing payments of
  bill, code, DOS, part; covering every unit billed), resolve_elsewhere 4381 (patient keys; EMA_CLOSES from weekly
  exports), archive close_with_proof (proven only), ema_checks.paid_in_ema 3466 (C6), _mark_paid 4334.
- States' done (work_state, the item's status unchanged): paid_proof, archive done, guard A, settled_in_ema patient
  rules, recoded, voided.

### 3.4 Its amount
- line_expected 3154-3185 (payer's own rate x units billed, capped at the charge), expected_allowed 2486, usual_rate 2442,
  no_rate_size 2216, downcode_expected 2515; archive hook_expected (drug_expected); _owner_split 4712; states sizes
  patient-group denials (_payer_work_size 12478) and Medicaid after a partial first payment (12467-12475); selfcheck
  expected_value (dollars x recovery rate, ranking). Units come from J1's fallbacks.

### 3.5 Its next step: story.next_step (header 1-38), from the stored state and route (states.route_of 3392).

### 3.6 The money checks (selfcheck)
CHECKS 824-900: state_valid, followup_date, open_and_closed, closure_proof, facility_twin, precision_guard ("no item to
work was already paid after its denial"), past_window, vanished, money_conservation (_conservation 2942: per service
month x payer group from Production postings: charges = insurer paid + patient paid + contractual + written off +
patient adjustments + open - credits), posted_money (check_posted 3260), ledger_store, serving_copy, line_balance (A/R
vs postings), feed_835, feed_ema, counts_lists, left_record, deadline_basis. given_up 3522, blindness 3630, scoreboard
3734, recovery_rates 3986, self_audit 4500 (its own simpler rule set). The 837's billed charge is in none of them.

### 3.7 "Paid" is worked out in at least eight places, each its own way
1. detect.later_payment 3197 / paid_cover 3059: 835 only, (bill, code, DOS, part); a secondary counts at >= 50% of the
   expected amount; must cover every unit billed (units_billed 3109); "later" = after this remittance's date or the same
   day on another claim of the bill.
2. detect.resolve_elsewhere 4381: other bills by patient keys, units and parts; EMA weekly exports' insurance payments
   >= half of each code's expected amount.
3. archive_rules rules 1-7 (same_payer_paid_before 1034, other_payer_paid_first 1206, units_split 1416,
   short_pay_topped_up 1555, same_day_answers 1618, second_payer_share 2146): its own Archive with its own netting.
4. ema_checks._outcome_of 3082-3375 / paid_in_ema 3466: Production postings after an anchor (own posting, else
   remittance + median lag); thresholds CLOSE_SHARE 0.50 of expected, SHORT_SHARE 0.95 of shortfall (151),
   _paid_with_patient 2911, _paid_at_rank 2873 (RANKED_SHARE 0.40).
5. states.paid_proof 2270-2563: EMA paid_after / rebilled (net of 835 takebacks), 835 rows again with REF*6R matching and
   ledger_taken, 0.95 x shortfall for short pays, _close_floor 2591 for denials; plus settled_in_ema 3159,
   paid_first_elsewhere 2654, previously_paid 3076, paid_by_another_contractor 3099.
6. settled.py: paid_on_work 506, applied_to_share 232, recoded_on_837 785, settled_by_patient 429.
7. selfcheck.precision_guard and self_audit 4500 (independent rule set over raw tables). [On the copy's last run:
   precision_guard 0 offenders, closure_proof 0, vanished 7 ($1,026.70).]
8. Branches: once.correction_net / takeback_settled (guard-CI), hindsight._settled (guard-S: EMA line $0 and
   reconciling), claim_file_units in later_payment and paid_proof (guard-ML). And outside the product,
   plans/tools/claim_audit_a17.py builds its own per-service model with the 837's units and charges first (1585-1637,
   2810-2861).

### 3.8 "Worked" is worked out in several places
states._evidence 1451-1608 (RemitWatch statuses, faxes, packets; EMA claim action/status via ema_link_events dated by
the first Production report that showed them; A/R action, note_kind, follow-up date; the payer's received date of a
later 835; the weekly claim-status export's submission date; 837 resends) and _work_seen 4250; settled.redecision_rows
(a reprocess request inferred from the 835), settled.secondary_sends; detect.prev_claims 1252-1269 (notes, appealed,
statuses) and worked_* sets 1270-1311; archive_rules.worked_ids 2199; selfcheck._sent_again 1765 (later submission by
EMA rows, 837 or 835); mistakes (one-click reports, item_reports); hindsight.touches (guard-S); the note reader
(wip/note-reader: AI facts into note_kind). Each has its own date rule (event, first_seen, first_report, note_date,
payer received) and its own scope (bill, link, service).

### 3.9 The owner's example, through the code
"An item listed as denied while the 837 shows a corrected claim sent after the denial and Production shows the payment
of that corrected claim":
- The resend: states._resends_837 1303-1351 turns it into work (kind 'resubmitted', 'a replacement claim' for freq 7)
  when it carries the item's (DOS, code) and goes to the same payer or company (or any payer after a reason naming
  another payer); _follow 4505 makes the item wait for the payer's 95th-percentile answer time from the 837s
  (_answer_days_837 6545, meta detect:answer_days_837), then Work now.
- The payment: if an 835 carries it, later_payment closes the item in detection, else paid_proof finds it (same line by
  REF*6R, or code_once on another claim of the bill). If only Production carries it (a check no 835 has), the line
  outcome 'paid_after' and paid_proof's paid_later_ema close it; settled.paid_on_work closes it when the payer's answer
  after the work paid the service. A payment under another code is settled.recoded_on_837 (835 payment only).
- Measured [listed items, Work now and due Waiting: 3,435]: [84 items, $3,655 sort value] have a later 837 send of their
  service; [15] of them a frequency-7 replacement; [31] an 835 answer of the service on or after the send ([3] paid);
  [53] no 835 answer since the send. [42] show an EMA payment of the service posted after the send, but in [32 of the 33]
  with no 835 answer since the send, the 835 that carries that payment's check answered the service before the send:
  EMA posted the earlier answer late; it is not a payment of the resend. State rules of the 84: follow_up_due 48,
  work_answered 14, open 11, settled_in_ema 5, note_unread 3. So on this copy the example is rare; what remains are
  waits that passed and answers that came back denied (the owner's "worked once is never done").

---------------------------------------------------------------------------------------------------------------------

## 4. The branches in flight (read, not changed)

| Branch (state) | What it adds to this picture | Functions it touches | Overlaps |
|---|---|---|---|
| wip/guard-S (base 52cf5eb: dcc7194 adds 15,681 lines in 70 files over it; committed + uncommitted mend) | hindsight.py: the trace (every dated activity on the item's bill, DOS and code after its listing evidence, from 835, 837, Production, status, A/R, patient money), shown on the item; the hook (states._decide's last fallback): HANDLED_KINDS {ema_contractual, next_payer_billed} hold an item 30 days (capped 14 days before its deadline), a payer's answer after it brings it back at once, a reconciling EMA $0 line settles it; the miss record. detect.rest_denied / _emit_rests: the rest of a part payment denied again becomes its own item. | detect: load, later_payment, run_line_rules, _set_states, run, _record_decisions; states: decide hook, _open_basis; archive_rules.same_payer_paid_before; selfcheck, story, api, cloud (SERVING_BUILD 15) | Reads the same fx as states (A/R rows per bill, not per service); 837 resend kinds deliberately not held because states._resends_837 already holds them; edits later_payment like ML and CI |
| wip/insurer-837 (= insurer-map2 79ac2f5 committed; READ_VERSION 5 uncommitted in fx/imap2-B) | x12_837 READ_VERSION 5: SBR03/04 group, billing and service facility state/ZIP, facility NPI/name, rendering taxonomy; reread also from zips on the server. insurer_key.py (committed): the insurer product key. Not a line-level read: no REF*6R join, no SVD, no HI. | x12_837, pipeline.reread_837, cloud.reread_837 | Every host rereads every 837 again (both hosts, missing files differ); measured worlds still have version 1 |
| wip/guard-ML (nothing committed; uncommitted in fx/guard-ML) | D1: the units the bill's 837 billed for (code, DOS, part), largest single send (archive_rules.claim_file_units), must be paid before a payment of one lesion covers a second denied as its duplicate. | detect: _code_once, units_billed, later_payment, DENIED_DUPLICATE_UNPAID in run_line_rules; states: code_once, paid_proof (same_line); archive_rules.units_split | Keyed (bill, code, DOS, part), not REF*6R; edits later_payment and paid_proof like S and CI |
| wip/guard-CI (committed 2f77e45 + uncommitted once.py) | once.py: takebacks netted per service day (K10), second share taken back correctly (C12), one item per piece of work (listed_once), the -59 twin paid in the same answer pays the recoded line (twin_paid), a visit paid on another claim the same day and clinician (K16), inside a global period (K15). | detect: later_payment, _set_states, _taken_back_items, _emit_taken_back, run_aggregate_rules; states: _decide (FEES, before guard A); selfcheck; story | twin_paid widens later_payment's "later" while guard-ML raises its units needed: they meet on the same -59 lines |
| wip/guard-JLM (nothing committed; uncommitted, stakes.py) | What is at stake, coding read right, missed answers, the owner's questions; uses the 837 for timely filing (first send, first_837), the line's own 837 line, prior auth (C16). | detect: run_line_rules, run_ema_report_claims, run_ema_denials, run_secondary_not_billed, run_aggregate_rules, _turnaround_days; states: _context, facts_of, route_of, _decide; ema_checks; story; insights | Second reader of prior_auth (first in the product); edits run_ema_denials like DE |
| wip/guard-DE (nothing committed; uncommitted) | Day ranking and amounts: MPPR ranking across the patient's claims, product amounts, the clinician's tier from the 837 when the 835 names none (_tier_from_837), facility POS from the latest 837 (_billed_at_facility). | detect: _yardstick, _expected_allowed, line_expected, run_line_rules, _settle_mppr_candidates, _rank_day, _every_procedure_cut, _emit_day, _billed_lines, price_unanswered_lines, _emit_open_claim, run_ema_denials, run; ema_checks; selfcheck | Reads claims_837 for POS a second time (beside _fill_setting) |
| wip/note-reader (committed 248f7a5) | note_reader.py: each A/R note read once by a model into fixed facts that reach the rules only through note_kind/note_date/note_wait (new kinds paid, denied, patient_billed); a note that says paid is checked in EMA first and never closes. | ema_reports (iter_ar, apply_ar), states: _ar, _evidence, paid_first_elsewhere, route_of, _decide; story; api | Changes the A/R "worked" input that states and the trace both read |

Shared hot spots: `Detector.later_payment` (S, ML, CI), `run_line_rules` (S, ML, DE, JLM), `states._decide` (S, CI,
JLM, note-reader), `states.paid_proof` / `code_once` (ML), `run_ema_denials` (DE, JLM), `_set_states` (S, CI). guard-S
also sits on 52cf5eb, which dcc7194 extends by 15,681 lines in 70 files.

---------------------------------------------------------------------------------------------------------------------

## 5. The gaps and overlaps that matter most (see the structured result for evidence)

1. There is no per-charge spine. The 837 line, which names every charge with a REF*6R the 835 echoes, is never the
   join; each module re-derives "what was billed" from the 835's echo by (bill, DOS, code) with its own fallbacks.
2. "Paid" and "worked" are each decided in many places with different keys, windows and thresholds; the item's closure
   (detection), its state (states), the self-check (precision_guard), the trace and the auditor can disagree.
3. The 837 enters decisions on answered bills only as work evidence and a few fallbacks; the never-answered pass skips
   every bill a payer answered as primary; the 837's payer place and other payer's answer feed only unanswered claims.
4. The measured worlds have no READ_VERSION 2+ 837 facts, so measurements do not show what the live server does with
   the 837 (and wip/insurer-837 will reread again on both hosts).
5. Production has no modifier, no line id and no claim id: same-code lines share one EMA line, and EMA charges are never
   reconciled to the 837 charge. Unanswered claims cannot be tied to Production except through the A/R or name matching
   (patient_day reads 835 bills only).
6. The serverless host reads no Production by default: its states and closures run on a subset of the facts.
7. Money conservation is per service month and payer group from Production alone: the 837's billed charge is not in the
   identity, so a charge billed and never posted, or posted at another amount, is no visible gap. No 837 freshness
   check: a stopped 837 feed is silent.
8. A/R notes, actions and follow-ups are joined per bill and link, not per service: work on one line holds every item
   of the bill (states and the trace alike) [26 Waiting items rest on other services' A/R rows only].
9. Three in-flight branches change `later_payment`'s notion of "covers every unit" in different directions (S rests,
   ML 837 units, CI -59 twins); the integration needs one rule.
