# member-core: one person's member id, with and without the payer's plan prefix (progress)

Branch `wip/member-core`, from 52cf5eb. Commits: feff2c1 (the failing tests), ba6aebb (the fix), b9b1313 (tests in both
directions), then this note with the registration's last change. Not pushed, not merged.

## What happened
The practice manager found a listed item that was already settled (2026-12-01): an Anthem Mohs 17311 paid at exactly half,
listed as UNDERPAID_VS_OWN_RATE, $330 short. The patient had a higher-valued procedure (14021) the same day, with the same
clinician, on another claim, so half was Anthem's correct multiple-procedure share. `Detector._settle_mppr_candidates`
left the 14021 out of the day because `detect.patient_keys` builds the same-person key from the member id and the name,
and the two remittances wrote the member id differently: one with Anthem's 3-character plan prefix (12 characters), one
without it (9). Every other place that asks "is this the same person" compared the ids as written too.

## The rule: `codes.member_core`
The id upper-cased, letters and digits only; then, when it is 12 or more characters long and its first 3 characters hold
a letter, without those 3. None when fewer than 6 letters and digits are left (`MEMBER_CORE_MIN`): a short id is no key,
as before. The comment beside it says why it is safe: the short form is the long form's last nine or more characters, so
the cut only makes the two forms equal; the same-person key also needs the name, so two people are taken for one only
when they share their whole name and the last nine or more characters of their ids; a family on one subscriber id shares
the core but not the first name. An id of digits only keeps its first 3 (some states' Medicaid ids are twelve digits), so
the 3-digit prefix a few payers print is left alone. SQL compares cores with `rw_member_core(id)`
(`codes.register_member_core`, which `ema_reports.register_functions` calls beside `rw_name_key`).

## The sites (every place that compares a payer member id), and what each does now
- `detect.patient_keys` (the same-person key: member id AND name) compares the core. Through it: `resolve_elsewhere`
  (a denial or a bundled visit closed by a payment on another claim, both look-ups), `_patient_of_claims` (the CO-45 rule's
  "answered elsewhere", the takeback rule), `_settle_mppr_candidates` (the manager's case), `archive._pday_fn`.
- `resolve_elsewhere`'s count of codes paid more than once in a patient's day (the paid-before query): grouped by the core
  in SQL; a patient paid twice that day on two claims under two forms was two patients paid once.
- `_settle_mppr_candidates`' `ident` and `_same_person`: the core.
- `_billed_same_day` (the 837s' procedures of the patient's day): the 837's subscriber id against the remittance's patient
  id by their cores, and, where both sides key a first name (the 837 since READ_VERSION 3, the remittance by
  `rw_name_key(NULL, first)`), another first name is another person. Without that, the core would make a family member's
  837 under the other form of the subscriber's id this patient's procedure (under the same form it already did).
- `Detector._member_forms` (new): every member id on file as written (835 patient and insured ids, 837 subscriber ids) with
  its core, in `temp.rw_member_forms`, built once a run (again after `load`). SQL that matched ids with `IN (list)` is given
  every written form of the cores it wants, so it keeps its plan and calls no function per row: `_patient_keys` (the names
  a member id carries), the 837 pass's payer group by the member's other claims (`sub_votes`), `_837_answered_carriers`,
  `_837_paid_elsewhere`.
- `_837_patients` (`member`), so `_837_one_visit`; `_who` and `_twin_kin` (`members`), so `_one_patient` and
  `_twins_by_name`; `_print_batch_paid`: cores on both sides. `_claim_member(cd)` is the core of a never-answered claim's
  own member id, used wherever `cd['k']['member']` was read.
- `states.same_day_lines` and `story._payer_paid_like` (the story, its check-first sentence and the appeal text): through
  `states._same_patient_rows`, the patient's other claims by detection's own key (core AND name). Before, the id as
  written alone, so a family member's claims under the same id were "this patient's".
- `api._filters` "this patient's items" (`api._same_patient_claims`): the same name as before, the same member number by
  its core (exactly as before for an id too short to have one).
- The two search boxes (`api._filters`' text search and `/api/claims/search`, `api._member_search_forms`): a number typed
  with the plan prefix is also searched by its core, so the claims a remittance wrote without it are found.
- `fax.match_inbound` (a payer's letter's member id with the date): cores; an id under 6 characters names no one (was 5).
- `archive`: `_pday_fn` changes with `patient_keys`; `_pday_whole_fn` is the key a day archived before this change holds,
  so `_day_rows` keeps both keys for a prefixed id and `_day_touched` looks a store claim up by both (a search on
  archive_days' key either way: checked with EXPLAIN on SQLite 3.40 and 3.53).

Left as they are: EMA's own `patient_id` (ema_rows: EMA's patient number, not a payer's member id); member ids only shown,
exported or printed (api `member_id`, api_ema's export, routes' letter fields, appeals' letter); `link.py`, `uploads.py`
and `modmed.py` (EMA patient numbers).

## Tests
`tests/test_member_core.py`, invented data only; every test that runs detection runs on the server's file store and on the
compact in-memory store (72 cases). All 72 fail on 52cf5eb (the file run there: 71 on their own assertion, the unit test of
the new function on its absence):
- the manager's case, five shapes of the two forms (letters + 9, letter-digit-letter + 9, short forms holding letters),
  either claim holding either form: no item, the day counted as the payer's multiple-procedure share; the control (the
  14021 another first name's) still lists the 17311 $330 short;
- an 837 sent with one form, its visit paid under another bill whose remittance writes the other: not chased (both
  directions); a sibling's payment does not pay the child's visit;
- a family: the son's 17311 and the mother's 14021 under one id (as written and in the other form, on a remittance or on
  an 837 not answered yet): two people, the 17311 listed;
- a short id (5 characters) is never a key (`member_core`, `patient_keys`, the 837 pass, a payer's letter);
- each other site with its own test, the sites that look ids up in both directions: a denial closed by its payment on a
  claim with the other form; a whole-charge CO-45 answered on such a claim; the answered and the unanswered 837 procedure
  of the day; the count of codes paid twice a day; `_patient_keys`' names; one visit billed twice; an older bill giving
  way to the newer answered one; the payer group; a twin's kin; a print-batch claim's visit; the archive's patient day
  (and a day archived before the change); the story's same-day lines and paid-like dates; this patient's items and the
  search boxes on the store and on the dashboard's copy; a payer's letter; `rw_member_core` as registered.

Broken on purpose and restored with `git checkout` (remitwatch/ clean against the commit after each), 18 breaks, each
failing its tests: the core without the cut (36 fail), patient_keys on the whole id (26), the paid-twice count (2),
`_billed_same_day` on the whole id (2) and without the first name (2), `_same_person` (2), the written forms not expanded
(10), `_837_patients` (2), the payer-group votes (2), `_twin_kin` (2), `_print_batch_paid` (2), `_837_paid_elsewhere`
(2), the story's name check (2), the archive's old key (2), this patient's items (2), the search (2), the letter (2), the
SQL function's registration (1). The breaks were scripted with a private tool kept beside the measurement.

Runs: the 47 test files that cover the changed functions (every test file naming them, plus test_fx_passes,
test_837_sends, test_cloud, test_runlog, test_remitwatch) on python3 (3.13, SQLite 3.53): 2,523 passed, 1 skipped; after
the search change, test_member_core with test_claims, test_api_review, test_features, test_desk, test_ema_pages2: 232
passed; after the last change (rw_member_core registered as deterministic directly, no fallback that swallowed an
error), test_ema_reports, test_archive and test_ema_wiring: 213 passed. tests/test_member_core.py, 72 passed on each of
Python 3.13 (SQLite 3.53.1), 3.11.1 (SQLite 3.40.0) and 3.12.3 (SQLite 3.45.1). The four environments are for the
release.

## Measured (private copy of main's run of 2026-11-24 on the full 837 history; aggregates only)
One cycle of this tree (`plans/tools/world/cycle_run.py`, 2026-11-24) on a copy, against the original's lists. A control
cycle of 52cf5eb on another copy gave the original's Work now list exactly (4,454 items, $1,815,046.53), so every
difference below is this change's.
- Work now as stored (stale 0, open/in_progress/appealed, work_now or waiting due by 11-24): 4,454 items, $1,815,046.53
  before; 4,452, $1,814,802.99 after. Left: 2 items, $243.54, EM_BUNDLED_MOD57_MINOR, Anthem / BCBS (closed with proof:
  the visit paid on another claim of the same patient whose remittance writes the other form). Joined: none. No item kept
  changed dollars or signal.
- Detection itself settles 7 Work now items (its own work_now count 4,454 to 4,447). The self-check that keeps any Work now
  item a run stops producing without a route (selfcheck vanished, action keep, not hold: safe mode stayed off) kept 5 of
  them with its "kept" note until a person accepts them on the Data tab (or the owner accepts the release in code, as for
  the 2026-11-27 release): 3 UNDERPAID_VS_OWN_RATE, Anthem / BCBS, $790.70 (two 17311 at $330 and one 13101 at half,
  each now ranked as the payer's second procedure beside the 14021, 15220, 13160 or 17313 on the claim with the other
  form; an instrumented run confirmed the day's verdict "second" for each), and 2 NO_ANSWER, Anthem / BCBS, $211.88 (two
  837 claims the 837 pass now counts as answered in EMA, by the names the member id carries in either form). A fourth look-alike (a 13101 at half) stays
  listed on its merits: the day's higher procedure was denied.
- The whole open list (every state): 10,539 items, $3,447,031.72 before; 10,532, $3,446,128.18 after. Left: the manager's
  item and one like it (UNDERPAID_VS_OWN_RATE, Anthem, expired, 2 items, $660: the payer's multiple-procedure share now),
  the 2 EM_BUNDLED_MOD57_MINOR above plus 2 more of them already done ($0), and one Anthem whole-charge DENIED_OTHER
  (expired, $54.74, plus its done twin, $0) whose claim's CLAIM_DENIED_UNPAID reopened (expired, $54.74): with the core,
  J3490 (an unclassified drug) is no longer a code "paid once a day" (114 codes to 113 of the 200 most paid), so a J3490
  payment on another claim no longer closes the claim's denial by itself. These match the earlier quick check ("4 items,
  $904": $660 + $243.54).
- Detection's counters, control to this tree: co45_answered_elsewhere 43 to 53, mppr_other_claim 92 to 97,
  mppr_billed_837 161 to 171, 837_answered_in_ema 4,924 to 4,926, 837_no_answer 732 to 730; items emitted: DENIED_OTHER
  136 to 126, UNDERPAID_VS_OWN_RATE 243 to 238, NO_ANSWER 770 to 768.
- On the copy's 835s: 915 member ids are written both with and without a plan prefix, 908 of them Anthem's; 210 more
  cores carry two different prefixes and no bare form. 44 twelve-digit ids end in a nine-digit id on file, at two
  payers (36 and 8): the 3-digit prefix the rule leaves alone (a decision for later).
- Time of the detection step, the two trees alternately on one copy with compiled code and nothing else of this work
  running: 52cf5eb 189.6 s and 196.9 s, this tree 197.2 s and 197.6 s (means 193.3 s and 197.4 s); 52cf5eb alone varied
  by 7.3 s between its two runs, so the change's cost is within a run's own variation. Peak memory 1,183 to 1,185 MB
  either way. (The first measured cycle, beside a test run: 207.8 s, against the control's 197.3 s.) The pieces: the paid-twice query 1.09 s to 1.41 s (219,087 rows, the 40 most-paid codes, best of 3); the
  written-forms table 0.29 s (45,700 ids as written, 44,437 cores); `patient_keys` over every claim in `resolve_elsewhere`
  calls `member_core` once a claim.
- The copies (the store and the ledger, and the run's private outputs) were deleted after the measurement.

## Next
- The owner (or a person on the Data tab) accepts the five items the self-check keeps after release, or keeps them.
- The 3-digit prefix of the two payers above (44 ids): only if the owner wants it.
- Release: the four environments on a clean checkout, then main.
