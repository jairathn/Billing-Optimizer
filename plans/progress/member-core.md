# member-core: one person's member id, with and without the payer's plan prefix (progress)

Branch `wip/member-core`, from 52cf5eb. Commits: feff2c1 (the failing tests), ba6aebb (the fix), b9b1313 (tests in both
directions), 2781a14 (the SQL function registered directly, and the first note); then the checker's finding of 2026-12-01:
ff158d3 (its failing tests), 84bdc9e (the fix), 8fda2e5 and 8faa3ef (two more tests), and this note. Not pushed, not
merged.

## What happened
The practice manager found a listed item that was already settled (2026-12-01): an Anthem Mohs 17311 paid at exactly half,
listed as UNDERPAID_VS_OWN_RATE, $330 short. The patient had a higher-valued procedure (14021) the same day, with the same
clinician, on another claim, so half was Anthem's correct multiple-procedure share. `Detector._settle_mppr_candidates`
left the 14021 out of the day because `detect.patient_keys` builds the same-person key from the member id and the name,
and the two remittances wrote the member id differently: one with Anthem's 3-character plan prefix (12 characters), one
without it (9). Every other place that asks "is this the same person" compared the ids as written too.

## The rule: the core beside a name, the id as written alone
- `codes.member_written(id)`: the id as written: upper case, letters and digits only (a card's spaces and dashes aside),
  nothing cut. None when fewer than 6 letters and digits are left (`MEMBER_CORE_MIN`): a short id is no key, as before.
- `codes.member_core(id)`: that, then, when it is 12 or more characters long and its first 3 hold a letter, without those
  3. An id of digits only keeps its first 3 (some states' Medicaid ids are twelve digits), so the 3-digit prefix a few
  payers print is left alone.
- Which one a rule compares. The core, wherever the patient's name is compared too: the same-person key is the member id
  AND the name, so two people are taken for one only when they share their whole name and the last nine or more
  characters of their ids, and a family on one subscriber id shares the core but not the first name. The id as written,
  wherever a rule has the member id alone (an 837 read before the reader kept the patient, a member id's one remitted name,
  a letter that names no one, the payer group of a member's other claims): there only the core would tie the two forms,
  and nothing would tell a family member written under the other form from the patient, so such a rule compares the id
  as it did before. One rule takes the core alone: the count of codes paid more than once in a patient's day. Taking two
  people for one there can only make a code look paid twice a day, which keeps a denial listed and never closes one.
- SQL compares cores with `rw_member_core(id)` (`codes.register_member_core`, which `ema_reports.register_functions` calls
  beside `rw_name_key`). The comments beside `codes.member_core` and `codes.member_written` say why.

## The checker's finding (2026-12-01), and the mend
An independent check found that rules that compare the member id alone now treated a family member as the patient when
the subscriber's id was written the other way and no first name was on file. That is every 837 read before READ_VERSION 2
or 3: on the real copy no 837 has a patient key or a first key until the hosts read them again.
- `_billed_same_day`: a relative's unanswered 837 procedure, same day and clinician, under the other form of the id joined
  the patient's day (the first-name guard ran only when both sides had a first name). A real Mohs underpayment was then
  settled as the payer's multiple-procedure share and not listed.
- `_837_paid_elsewhere`: "one side names no patient: the member's" was keyed by the core, so a never-answered claim was
  dropped as paid by a relative's payment under the other form.
- `_patient_keys`' one-remitted-name rule had the same pattern: a name that only the other written form carried became the
  claim's patient's name. The same held for the send-day twins rule's member ids, the payer group the 837 pass takes from a
  member's other claims, and a payer's letter that names no one.
On 52cf5eb the two written forms never met, so these people stayed apart. On the real copy the checker counted 12 days
where the two written forms of one id carry the same last name and different first names on the same statement day, and
10 more where one first name starts the other: the case is real, though none of the items listed on the copy is such a
merge. The mend: each of these rules compares the id as written again. Three of them (`_billed_same_day`,
`_837_paid_elsewhere`, the letter) also take the core, but only where a first name (or the whole name) confirms it; the
one-name rule uses the core only to withhold a name that another form of the id gives someone else.

## The sites (every place that compares a payer member id), and what each does now
Beside a name: the core.
- `detect.patient_keys` (the same-person key: member id AND name). Through it: `resolve_elsewhere` (a denial or a bundled
  visit closed by a payment on another claim, both look-ups), `_patient_of_claims` (the CO-45 rule's "answered elsewhere",
  the takeback rule), `_settle_mppr_candidates` (the manager's case), the archive's patient days (below).
- `_settle_mppr_candidates`' `ident` and `_same_person`: the same core and first name, or the same full name.
- `_837_one_visit` (one visit billed again under a new bill): the keyed name under the core (`_837_patients`' `member`), or
  the keyed name with the birth date. Its candidates (`_837_answered_carriers`) are found by the core or by the 837's
  patient; the one-visit rule then needs the name.
- `_one_patient` (the exports' rules that join one person's claims): the shared keyed name, and the cores of the member ids
  `_who` keeps as written.
- `_print_batch_paid`: the keyed name with the member id's core.
- `states.same_day_lines` and `story._payer_paid_like` (the story, its check-first sentence and the appeal text), through
  `states._same_patient_rows`: detection's own key. `api._filters`' "this patient's items" (`api._same_patient_claims`):
  the same name as before, the same member number by its core.
- The archive's patient days (which archived bills come back with a day): `_pday_fn` is `patient_keys` (the core with the
  name); `_pday_whole_fn` (the whole id with the name) is the key a day archived before this change holds, so `_day_rows`
  keeps both keys for a prefixed id and `_day_touched` looks a store claim up by both (a search on archive_days' key either
  way: checked with EXPLAIN on SQLite 3.40 and 3.53).

The core where a first name confirms it, else the id as written.
- `_billed_same_day` (the 837s' procedures of the patient's day): an 837 procedure counts when the 837's subscriber id as
  written is the remittance's patient id as written; or the cores are the same and the 837's first name (READ_VERSION 3)
  is the remittance's; or the cores are the same and an answer on file is this patient's (`_billed_lines` keeps an answer
  only when `_same_person` says so). Another first name on both sides is another person. A procedure that only the core
  ties to the patient, with no first name and no answer on file, is left out.
- `_837_paid_elsewhere` (T-N10: the visit paid under another bill): where both sides name the patient, the core, and the
  names decide (another first name is a sibling, else the whole name); where one side names no one, the payment is the
  member's only under the id as written.
- `fax.match_inbound` (a payer's letter's member id with the date): the id as the claim's remittance writes it, or the core
  where the letter's first name agrees with the claim's. An id under 6 characters names no one (was 5).

The id as written: the member id alone.
- `_patient_keys`' one-remitted-name rule (and `_who`'s weak name, which comes from it): the one name the remittances give
  the id as written, and only when no written form of it (its core) is given another name.
- `_who`'s and `_twin_kin`'s member ids: the send-day twins rule (`_twins_by_name`) compares them alone.
- The 837 pass's payer group from the member's other claims (`sub_votes`): the prefix is part of the plan (one person's two
  plans, or two people's, can end in the same nine).
- The 837 pass's one-visit window key (`visit_of`: payer id, the member id as the 837 writes it, first day): unchanged.

The core alone.
- `resolve_elsewhere`'s count of codes paid more than once in a patient's day (the paid-twice query), grouped by the core in
  SQL: a patient paid twice that day on two claims under two forms was two patients paid once.

Look-ups and search (they decide nothing).
- `Detector._member_forms`: every member id on file as written (835 patient and insured ids, 837 subscriber ids) with its
  core, in `temp.rw_member_forms`, built once a run (again after `load`). SQL that matched ids with `IN (list)` is given
  every written form of the cores it wants, so it keeps its plan and calls no function per row; each rule then compares the
  core or the id as written, as above.
- The two search boxes (`api._filters`' text search and `/api/claims/search`, `api._member_search_forms`): a number typed
  with the plan prefix is also searched by its core, so the claims a remittance wrote without it are found.

Left as they are: EMA's own `patient_id` (ema_rows: EMA's patient number, not a payer's member id); member ids only shown,
exported or printed (api `member_id`, api_ema's export, routes' letter fields, appeals' letter); `link.py`, `uploads.py`
and `modmed.py` (EMA patient numbers).

## Tests
`tests/test_member_core.py`, invented data only. Every test that runs detection runs on the server's file store and on the
compact in-memory store: 108 cases.
- The first round: the manager's case, five shapes of the two forms (letters + 9, letter-digit-letter + 9, short forms
  holding letters), either claim holding either form: no item, the day counted as the payer's multiple-procedure share;
  the control (the 14021 another first name's) still lists the 17311 $330 short. An 837 sent with one form, its visit paid
  under another bill whose remittance writes the other: not chased (both directions). A family: the son's 17311 and the
  mother's 14021 under one id: two people, the 17311 listed. A short id (5 characters) is never a key (`member_core`,
  `patient_keys`, the 837 pass, a payer's letter). Each other site with its own test.
- The mend (ff158d3, 8fda2e5, 8faa3ef):
  - a relative's unnamed 837 under the other form, not answered, is not the patient's procedure: the 17311 is listed $330
    short (the checker's case a), both directions;
  - an unnamed 837 under the other form counts when its answer names the patient's first name (the core confirmed);
  - an unnamed 837 is not paid by a relative's visit under the other form (the checker's case b), both directions;
  - an unnamed 837's visit paid under another bill is the member's under the id as written (dashes aside), and not under
    the other form;
  - a member id's one remitted name is read under the id as written, and no other form of it may name another person;
  - the payer group from the member's other claims: under the id as written (case and dashes aside), and not under the
    other form or another prefix over the same nine;
  - a send-day twin is the claim's patient's by its kin's member id only as written;
  - a payer's letter that names no one ties by the member id only as written; with the patient's first name, by the core;
  - two claims naming one person under the two forms are one patient (`_who`, `_one_patient`); a family member under the
    id, or the same name under another id, is not.
- On 52cf5eb, 82 of the 108 cases fail: every test but the two that guard the checker's cases has a case failing there.
  On 2781a14 (the branch before the mend), 26 fail: the mend's cases, each on both store kinds. On this commit all 108
  pass.
- The checker's own file (kept outside the repository), on both store kinds: its cases a (the other form) and b pass on
  52cf5eb, fail on 2781a14, and pass now. Two other checks in it fail on 52cf5eb, on 2781a14 and now alike, so neither
  comes from this change: the same case with the relative's 837 under the same written id (on 52cf5eb the same written id
  already joined the day, and with no first name on the 837 nothing tells the two apart; the first-name guard does once the
  hosts read the 837s again at READ_VERSION 3), and a day archived before this change (below, under Left).

Broken on purpose and restored with `git checkout` (the tree clean against the commit after each), each failing its tests.
The first round's 18: the core without the cut (36 fail), patient_keys on the whole id (26), the paid-twice count (2),
`_billed_same_day` on the whole id (2) and without the first name (2), `_same_person` (2), the written forms not expanded
(10), `_837_patients` (2), the payer-group votes (2), `_twin_kin` (2), `_print_batch_paid` (2), `_837_paid_elsewhere`
(2), the story's name check (2), the archive's old key (2), this patient's items (2), the search (2), the letter (2), the
SQL function's registration (1). The mend's 15: `_billed_same_day` taking the core without a first name (4), without an
answer to confirm it (4), without the 837's first name to confirm it (2), and counting another first name (2);
`_837_paid_elsewhere` taking an unnamed side as the member's by the core (6), or never (4); `_patient_keys` without the
check on other forms (4), or reading the one name under the core (4); the payer-group votes keyed by the core (6);
`_twin_kin` by the core (2); `_one_patient` comparing the ids as written (2); the letter by the core without its first
name (4), or not by the id as written (4); `member_written` keeping the case (2). One more edit, the payer-group join
without its filter on written forms, failed nothing: the votes are keyed and read by the id as written, so that filter
only narrows the join.

Runs, on 8faa3ef (this note changes no code): the area's 48 test files (`tests/test_member_core.py`, every test file naming
the changed functions, and test_fx_passes, test_837_sends, test_cloud, test_runlog, test_remitwatch: both hosts' cycles
and the privacy checks) on python3 (3.13.18, SQLite 3.53.1): 2,571 passed, 1 skipped. `tests/test_member_core.py`, 108
passed on each of Python 3.13.18 (SQLite 3.53.1), 3.12.3 (SQLite 3.45.1), 3.11.1 (SQLite 3.40.0), and 3.13.18 with the
newest libraries (FastAPI 0.165.0, Starlette 1.10.0). `tests/test_docs.py` with this note in place: 40 passed, 1 skipped.
The full suite in the four environments on a clean checkout is for the release.

## Measured (private copy of main's run of 2026-11-24 on the full 837 history; aggregates only)
One cycle of this commit's code (`plans/tools/world/cycle_run.py`, 2026-11-24) on a fresh copy, against the original's
lists. In the first round a control cycle of 52cf5eb on another copy gave the original's Work now list exactly, so every
difference below is this change's.
- Work now as stored (stale 0, open/in_progress/appealed, work_now or waiting due by 11-24): 4,454 items, $1,815,046.53
  before; 4,452, $1,814,802.99 after. Left: 2 items, $243.54, EM_BUNDLED_MOD57_MINOR, Anthem / BCBS, closed with proof
  (the visit paid on another claim of the same patient, the same name, whose remittance writes the other form). Joined:
  none. No item kept changed its dollars, signal, payer group or state. This is the first round's result exactly.
- Detection itself settles 5 Work now items (its own work_now count 4,454 to 4,449; 7 in the first round). The self-check
  that keeps any Work now item a run stops producing without a route (selfcheck vanished, action keep, not hold: safe mode
  stayed off) kept 3 of them with its "kept" note until a person accepts them on the Data tab: 3 UNDERPAID_VS_OWN_RATE,
  Anthem / BCBS, $790.70 (two 17311 at $330 and one 13101 at half, each the payer's second procedure beside a higher one on
  the patient's claim with the other form: 835 claims under the same name, which the mend does not touch). The 2 NO_ANSWER
  items ($211.88) that the first round counted as answered in EMA, through the name the member id carries in its other
  written form, are listed by detection again, as on 52cf5eb: the one-name rule reads the id as written now
  (837_answered_in_ema 4,924 and 837_no_answer 732, as in the original).
- The whole open list (every state): 10,539 items, $3,447,031.72 before; 10,532, $3,446,128.18 after, the first round's
  result exactly. Left: the manager's item and one like it (UNDERPAID_VS_OWN_RATE, Anthem, expired, 2 items, $660: the
  payer's multiple-procedure share now), the 2 EM_BUNDLED_MOD57_MINOR above plus 2 more of them already done ($0), and one
  Anthem whole-charge DENIED_OTHER (expired, $54.74, plus its done twin, $0) whose claim's CLAIM_DENIED_UNPAID reopened
  (expired, $54.74): counted by the core, J3490 (an unclassified drug) is no longer a code "paid once a day", so a J3490
  payment on another claim no longer closes the claim's denial by itself.
- Detection's counters, original to this commit: co45_answered_elsewhere 43 to 53, mppr_other_claim 92 to 97,
  mppr_billed_837 161 to 171, settled_to_patient 190 to 188; items emitted: DENIED_OTHER 136 to 126, UNDERPAID_VS_OWN_RATE
  243 to 238. Unchanged: 837_answered_in_ema, 837_no_answer, 837_paid_under_another_bill, NO_ANSWER. mppr_billed_837 is 171
  as in the first round: every 837 procedure that only the core ties to a candidate's day has an answer on file (the
  checker found the same: those 835s name the same person), so the stricter `_billed_same_day` changes no item on the copy.
- Time of the detection step, 52cf5eb and this commit alternately on the same copy, with other work on the machine (load
  average 3 to 6 on 4 CPUs): 52cf5eb 258.3 s and 248.5 s, this commit 265.4 s and 237.3 s (means 253.4 s and 251.4 s).
  Each tree varied more between its own two runs (9.8 s and 28.1 s) than the means differ, so the mend costs no time a run
  can see. Peak memory 1,183 to 1,185 MB either way. (The first measured cycle, beside the area test run: 263.1 s. The
  first round, on a quieter machine: 52cf5eb 193.3 s, the branch 197.4 s, means of two runs each.)
- The copies (the store, the ledger, and the run's private outputs) were deleted after the measurement.

## Left
- The checker's same-form case, as on 52cf5eb: an 837 read before READ_VERSION 3 names no first name, so a relative's
  procedure under the same written id still joins the patient's day; and where nothing names an 837 claim's patient, a
  relative's payment under the same written id still pays its visit. The 837's names separate them once the hosts read
  the 837s again (the patient's name since READ_VERSION 2, the first name since 3); until then nothing on file tells the
  two apart.
- Days archived before this change under a prefixed whole id: `_day_touched` finds such a day only from a store claim that
  writes the same whole id; a claim that writes the id without the prefix cannot rebuild it (the checker's archive check).
  The copy of 2026-11-24 has no archived bill (archive_bills is empty), and every bill archived after this change keeps
  both keys. If a host archived prefixed days before this release, a one-time re-index of archive_days from the archive
  files (`_day_rows` for each record) would close it; it is not done here.
- The 3 items the self-check keeps after release: the owner (or a person on the Data tab) accepts them, or keeps them.
- The 3-digit prefix of two payers (44 ids on the copy, 36 and 8): only if the owner wants it.
- Release: the four environments on a clean checkout, then main.
