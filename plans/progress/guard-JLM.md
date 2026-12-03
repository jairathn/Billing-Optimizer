# Guard JLM: nothing at stake, coding read right, answers the app misses, the owner's own questions

Branch wip/guard-JLM (from dcc7194, the base of wip/integ). Commits: 121b667 and edbfae6 (an earlier run of this unit:
the rules and their tests), d381faf (this run: O's rebill counted from another payer's answer and 837s that begin after
the service, K14 weighed code by code, K17 only for a line allowed at nearly nothing, C16's twin visits and level
denials, and the existing tests that now see the CO-208 claim on the owner's line), 5df247b (the owner's floor on the
Write-off policy page, both hosts; README's layout), 2bfaa8a (existing tests that met the owner's enrollment
question; this file), 376db6f and f4d90d2 (C15's waiting claims routed out by name, the longer wait only where EMA's
exports show the claim sent and not rejected; the crossover test reads the owner's C22 default), and the mend of the
independent checker's three blocking problems (section Mend, below).

Where the code is: `remitwatch/stakes.py` holds every rule. Hooks, each commented with its cluster:
- `detect.py`: `run_line_rules` (K3 `code_change`/`emit_em_bundled`/`n22_listed`, K20 `hmo_zero`, K19 `modifier_question`,
  K7 B20, K9 `postop_of`, K17 `denial_instead`, K14 `em25_hold` then `settle_em25` after the multiple-procedure
  candidates), the G2211 block (A `g2211_answer`, `g2211_route`), `_answer_wait` (C15 `answer_wait`),
  `run_ema_report_claims` (C14 `retire_answered_rejections`), the EMA denials step (C17 `retire_remainders`),
  `run_secondary_not_billed` (C22 `second_limit`), `run` (N `after_rules`, after every rule, before the save),
  `Detector.__init__` (N `whole_claim`: the whole-claim denials the next run follows, the owner's enrollment ones too),
  `OWNER_WORK_SIGNALS` (+ G2211_DENIED, DENIED_ENROLLMENT, EM25_REDUCTION_POLICY, HMO_ZERO_ALLOWED).
- `ema_checks.py`: `rejected_claims` (C14 `rejected_answered`), `ema_denials` (C17 `pricing_remainder`).
- `states.py`: `_context` (`stakes.context`: the floor, EMA's posting lag), `facts_of` (`stakes.facts`), `_decide` (one
  call to `stakes.decide` after a person's status, the payment proofs and guard A's settled rules), `_cant_check`
  (`stakes.cant_check`, C16 and T, after the base's own reasons: so after expiry and every rule that decides), `route_of`
  (ready_for_posting is a posting; DENIED_ENROLLMENT decides), `CONTRACT` (+ EM25_REDUCTION_POLICY, HMO_ZERO_ALLOWED).
- `story.py` (`_corrected_change` K9, `_post_step` C25, `_appeal_needs` and `_decide_choices` for DENIED_ENROLLMENT),
  `insights.py` (labels), `appeals.py` (DENIED_ENROLLMENT's packet), `actions.apply` (kind `owner_floor`),
  `api_ema.py` (`POST /api/ema/policy/floor`, the floor in `/api/ema/policy`), `static/policy.js` (the floor's panel).

An item a rule stops raising leaves by a named rule (`stakes.retire` -> `Detector.retired`, its counter in meta
ema:wiring with its dollars), never kept as vanished: the decision log names the rule.

## Per cluster

Verdict: fixed, partly fixed, owner question (the default built or nothing changed, as the task says), not a bug.
Every test below is in tests/test_guard_jlm.py, invented data, on the file store and the compact image where it runs a
detection (`[file]`, `[compact]`) and on the server and the serverless site where a person sees it (`[server]`,
`[serverless]`). Break checks: each new test was run with the rule taken out (git stash of the source) and failed, then
the source was restored and `git diff --stat` matched. The earlier run's tests were checked the same way by it.

### Nothing at stake or nothing left to do

- C (denials C, token charges). Fixed. A line charged under the owner's floor ($5 by default) that no rate gives an
  amount is accepted, rule `nothing_at_stake`, the reason on the item and in the decision log. The floor is the owner's
  setting: shown on the Write-off policy page with what it holds now, changed by the owner alone (whole cents, $0 to
  $100), kept with who and when, through the journal on the serverless site. Tests:
  `test_c_a_token_charge_with_no_rate_is_nothing_at_stake_under_the_owners_floor`, `test_c_the_floor_refuses_what_is_no_floor`,
  `test_c_the_owners_floor_is_shown_set_by_the_owner_alone_and_kept_with_who_and_when_on_both_hosts`. All 5 WRONG gone;
  RIGHT 768d2388 and 902e6197 ($5.17) stay.
- O (timely filing filed late). Fixed but one. Lost (expired, `filed_late`, scoreboard's lost) when the first 837 for the
  service to any payer went after this payer's limit, with the 837 dates, the limit and the CO-29 as proof. An earlier
  send to another payer inside the limit keeps it listed (proof of timely filing), unless the claim reached this payer
  later than its own limit counted again from that payer's answer (7ba216d6: 391 days after Medicare's answer). The 837s
  on file may begin after the service when they begin before the limit, the 835s begin before the service and no payer
  answered the bill before the first send on file. Tests: the five `test_o_*`. Left: 6fb86c13: the files on file begin
  after its service, so no earlier send can be ruled out; it stays listed. RIGHT 1dc24d59 stays listed.
- C22 (a second payer past its confirmed limit). Fixed by the owner's default: a second payer whose rule does not say how
  it counts a second claim keeps its limit from the date of service; past it the item is a loss (snb_past_limit, or
  expired inside the month's grace). Test: `test_c22_*`. Both WRONG gone. RIGHT b6565843 ($15.22) leaves with them: its
  review counted the unconfirmed day from the remittance, which the owner's default no longer counts (owner question 3).
- K9 (post-op visit). Partly fixed, as the default says. A visit with no modifier denied as bundled, no procedure that
  day, inside the global period of the practice's 10- or 90-day procedure: titled and stepped as a post-op visit (24 only
  for an unrelated problem, with the note); its resend with 24 denied again is done, `included_in_global`. Tests: the
  three `test_k9_*`. Left: 10abcf26, 2d63c4fc, df55be19 carry the post-op words but no denied resend with 24 is on any 835,
  so they stay listed (the default). RIGHT 1b958fd5, 10bccc14, 4a1f691c unchanged; e6943f1d left already in the base
  (guard A's staff write-off).
- K17 (authorization denial on a nearly $0 line). Fixed. A line allowed at a tenth of its rate or less whose
  authorization or coverage reason makes up nine tenths of its shortfall is that denial (DENIED_AUTH, under its old id),
  never a rate shortfall; a line the payer priced keeps the rate rules (the first build pulled seven G6001 lines at one
  amount with CO-210 out of the payer's routine amount; the measurement caught it). Tests: both `test_k17_*`. d44d0d4f is
  listed as an authorization denial, as the default says.
- K11. Owner question, nothing changed (RIGHT 4a1f691c and 160c776c depend on it).
- U (29580 with 36471). Owner question, nothing changed. 9224e020 is guard A's (work dated before the service).

### Coding and bundling read right

- K3 (CODE_CHANGED). Fixed. Only a code the payer adjudicated instead: never a second payer's echo (its only reasons
  OA-23, CO-45, CO-253), a write-down or the patient's share of another line's service reported as a line, a visit bundled
  under the procedure's code (the visit's own bundling denial, under the id the line had) or $0 short (N22 with nothing
  short or a B13 answer). Tests: the four `test_k3_*`. All 6 WRONG gone (44a1e2ea was already guard A's).
- K7 and C18 (B20, a part billed after the global). Fixed. B20 on a procedure is DENIED_OTHER "check who was paid"
  (under its old id), never a bundling appeal; a -26 or -TC part whose whole service the payer adjudicated on another
  claim for at least as many units is done, `global_answered`, the global's 835 line its proof. Tests: `test_k7_*`,
  `test_c18_*`. K7 WRONG gone, both C18 WRONG gone; RIGHT 2a48676a and 8258d5e4 kept.
- K14 (a payer's half rate for a visit with 25). Fixed. One owner's item a payer and year (EM25_REDUCTION_POLICY, the
  owner's line) when the payer halved a visit code with 25 beside a minor procedure on 3 lines or more and 40% of such
  visits of that code; weighed code by code (Ambetter: 99213 4 of 8, 99214 4 of 7; pooled with its 99203 visits, whose
  usual rate is read from another schedule, it looked like chance). Tests: both `test_k14_*`. WRONG 0cfb34f5 and UNSURE
  54bff991 now sit on the owner's item ($369.44, 8 lines); RIGHT f1ceae8b (85% of the rate) untouched. A one-off a person
  already worked is never held: it keeps its own item, status and dollars, and the owner's item counts it only as one of
  the payer's halved visits (lines_worked_apart, said in its note). Test: `test_k14_a_one_off_a_person_already_worked_*`.
- K19 (CO-16 N657 with 24 or 57). Fixed (relabel). DENIED_MISSING_MODIFIER, correct and resubmit with the corrected-claim
  window, under its old id; never a level denial. Test: `test_k19_*`. One item the level appeal window had expired is
  listed again under the corrected-claim window (joined, $0 sort value).
- K20 (HMO $0 allowed, CO-45 the whole charge). Fixed. HMO_ZERO_ALLOWED, the owner's contract question, sized at the paid
  code's rate. Test: `test_k20_*`.
- C17 (EMA pricing remainder). Fixed. A line the payer allowed (on a check) and that was paid to that amount by the
  insurer and the patient carries no denial: counted (meta ema:c5_left_out pricing_remainder), never listed; CO-150 and
  CO-186 stay denials. Test: `test_c17_*`. Both WRONG gone; A items 82126e4d and 98c060e8 (CO-186) kept.

### Answers the app misses and what it cannot check

- C14. Fixed. No REJECTED_PRE_PAYER when the payer it was sent to answered every line of the bill on an 835 (12 claims,
  counted); a $0.01 99024 is nothing at stake. Tests: both `test_c14_*`. All 3 WRONG gone; RIGHT 7247eced, c65af2ea,
  ff0f05f3, 8258d5e4 kept.
- C15. Built as the default says, for a payer whose payments mostly reach EMA with no 835 (20 lines or more, half of what
  it paid): the wait before NO_ANSWER is the 95th percentile of those payments' lag from the service. Eleven payer groups
  of the copy qualify (VA Community Care, Tricare, CHAMPVA, Medicaid (other) and seven smaller plans; 41 to 133 days
  against the 835s' 45). Only the exports' never-answered pass waits longer, where EMA shows the claim sent and not
  rejected; the 837 pass keeps the 835s' time (a claim that never reached the payer is never waited on for its checks:
  the third measurement showed one, VA, RIGHT 2a3cbc58, now listed again). A claim due under the 835 wait and waiting
  under the checks' leaves by name (`no_answer_waits_for_paper_checks`: 82 claims, $31,748.82 billed) and is listed again
  under the same id once its due day passes unanswered; before that route out, the self-check kept 16 such items as
  vanished. Tests: the three `test_c15_*`. Cigna is not one of the eleven, so the cluster's three UNSURE items stay
  listed. RIGHT 10824cf9 (Imagine 360, paper checks up to 97 days after the service, its answers on file not yet reaching
  that day) waits: owner question 8.
- C16. Fixed. An EMA denial whose answer needs a document the store does not hold is can't check, saying what is missing:
  an authorization denial with no authorization number on any claim sent (`authorization_not_on_file`), a level denial
  with no remittance (`level_needs_record`: the EOB and the note), a claim billed again at the same charges inside the
  10- or 90-day global period of a paid one (`twin_visit_needs_notes`; a weekly treatment with no global period, such as
  radiation, never counts). Tests: the three `test_c16_*`. All 3 UNSURE items are can't check; RIGHT EMA_DENIED items
  untouched (the twin rule first caught two radiation series; the global period condition keeps them). Said only where
  the base's own can't check is (`states._cant_check`, through `stakes.cant_check`): after expiry, a person's work, the
  payment proofs and every rule that decides an item. Past every window it is expired, as in the base. Test:
  `test_c16_t_past_every_window_is_expired_never_cant_check` (all four shapes of C16 and T).
- C25. Fixed. EMA's Ready for Posting after the send: waiting for EMA's posting lag, then "post the remittance"; never
  closed on the status. Test: `test_c25_*`. WRONG gone (waiting).
- T. Fixed. A line of an 835 claim id 5 patients or more share, that no 837 and no EMA line of the patient carries, is
  can't check (after expiry, as C16). Tests: both `test_t_*` and the four shapes' test above. All 3 WRONG gone.
- C26. Left to the unit that owns REMIT_NOT_POSTED, as the task says.
- J. Already in the base (`rebill_covering_payer`): a07b09c3 is listed with the rebill route, which is what its review
  asked; RIGHT 1a6034d8 still bills the patient, RIGHT 4c769e87 is rebilled.

### The owner's own questions (owner's line, detect.OWNER_WORK_SIGNALS)

- A (G2211). Fixed. G2211_DENIED is the owner's; a zero line counts as denied only when its reason is a denial (not
  PR-1/2/3, not OA-18, not allowed above $0); one payer-year the new count no longer raises leaves by rule
  (g2211_not_denials). Kept per payer and year (ids stable). RIGHT e7de8752, 6ab1848f, 6363d94a are on the owner's line.
- N and C23 (enrollment). Fixed. Every denial whose reason is CO-208, N570, CO-185 with N767 or CO-147 with M16 becomes
  DENIED_ENROLLMENT under the id it had (205 items, $17,913.19), on the owner's line with its own dollars and windows.
  Tests: both `test_n_*`, and the desk, home-screen and owner-work tests now count the CO-208 claim there. RIGHT 811dc78e and
  231c3098 moved to the owner's list, not off it. A whole claim's denial keeps the whole claim's id and is followed on
  every later run as a whole-claim denial (`Detector.prev_claims` through `stakes.whole_claim`): listed before, worked,
  closed by a later payment on the bill (done, the payment recovered). Test: `test_n_a_whole_claim_enrollment_*`.

## Mend: the independent checker's three blocking problems (2 Dec 2026)

Each confirmed with a failing test (invented data, [file] and [compact]), fixed, broken in place to see the test fail,
and restored byte for byte (md5 and `git diff` identical).

1. The enrollment relabel and the whole-claim pass. Confirmed: a whole-claim denial `after_rules` made DENIED_ENROLLMENT
   was missing from the next run's `Detector.prev_claims` (read by the signal CLAIM_DENIED_UNPAID alone), so a later
   payment on the bill could not close it: it vanished with no Done, no recovery and no rule. Fixed: `stakes.whole_claim`
   names the stored findings the next run follows: every CLAIM_DENIED_UNPAID, and a DENIED_ENROLLMENT whose id is the
   whole claim's (every whole-claim finding is keyed by its claim; a line's enrollment denial is not one). Test:
   `test_n_a_whole_claim_enrollment_denial_is_followed_on_every_later_run`: the CO-208 claim is the owner's item; the next
   run knows it as listed and, once a person works it, as worked; the bill paid $80.00 closes it (done, auto_closed,
   $80.00 recovered), exactly as the base closes a CLAIM_DENIED_UNPAID (checked with the relabel off). The other readers
   of the signal were checked: the archive's whole-claim rules run before `after_rules` in the same run; the patient-group
   rules (settled.claim_on_patient, states.patient_denial and its sizing) are for PR answers, never an enrollment reason;
   codes' clerical list and story's duplicate words name no enrollment reason; selfcheck.is_whole_claim reads no signal.
   Private copy: 141 whole-claim enrollment items (27 open) are followed again, the checker's count.
2. C16 and T said can't check before the base's expiry. Confirmed. Fixed: the four rules (`no_own_bill`,
   `authorization_not_on_file`, `twin_visit_needs_notes`, `level_needs_record`) moved from `stakes.decide` to
   `stakes.cant_check`, which `states._cant_check` asks after the base's own reasons. Expiry, a person's work, the payment
   proofs, EMA's settled lines, the archive's hints and every other rule that decides an item now come first, as for the
   base's own can't check. Test: `test_c16_t_past_every_window_is_expired_never_cant_check` (the four shapes). Private
   copy: can't check is 103 items, $12,725.65: the base's own 77 ($9,636.01, unchanged) and the unit's 26 inside their
   windows (authorization 21, no own bill 3, level 1, twin 1). The 43 items the checker found moved from expired (40
   EMA_DENIED, 3 DENIED_OTHER) are expired again.
3. K14 folded a one-off a person already worked. Confirmed. Fixed: `em25_hold` never holds a line in
   `detect.worked_underpaid` (its status changed, a note, an appeal date), so `_emit_underpaid` keeps its own item, status
   and dollars; `settle_em25` counts it only as one of the payer's halved visits (`lines_worked_apart`, said in the
   owner's item's note) and never retires its one-off. Test: `test_k14_a_one_off_a_person_already_worked_stays_theirs_*`:
   the appealed line stays appealed and listed, the owner's item holds the other four ($217.22). Private copy: no
   instance (its 8 lines were all open); EM25_REDUCTION_POLICY unchanged (1 item, $369.44).

The billers' list on the private copy is the same as f4d90d2's (below): the first fix acts only when a payment comes on
a later run, the second moves items between expired and can't check (neither is Work now), the third had no instance.

## Owner questions (defaults built)

1. The floor for nothing at stake: $5 (any line under it with no rate), settable on the Write-off policy page.
2. Timely filing after a wrong payer's answer: the payer's own limit counted again from that answer (built); or a fixed
   number of days?
3. A second payer past its confirmed limit and inside an unconfirmed day from the remittance: lost (built; RIGHT b6565843
   leaves). Keep listing those?
4. K9: a post-op visit with no resend with 24 on file stays listed with "24 only if unrelated"; one whose resend was denied
   is done. Drop the first kind too?
5. K11: the corrected-claim limit for a line that already carried the right modifier (Anthem Medicare Advantage after its
   120-day reconsideration window; Anthem commercial's own limit). Nothing changed.
6. U: 29580 billed with 36471 on the same leg: mark never pursued, as 77600 is? Nothing changed.
7. K14: is Ambetter's half rate for a visit with 25 in its contract? K20: is the HMO product capitated?
8. C15: the wait for a payer paid by paper checks is the 95th percentile of their lag (built; RIGHT 10824cf9 waits for
   it). A shorter percentile? And for a member whose payments come by paper check from a payer that mostly sends 835s
   (the cluster's Cigna example), wait longer too?
9. C23: work Medicaid crossover denials for enrollment (CO-208)? They are on the owner's line now.

## Measurement (private copy of main's run of 2026-11-24, one cycle of f4d90d2's detection code; aggregates only)

Measured again with the mend's code (one cycle, the prescribed command): every figure below is the same (Work now
3,158 items, $224,659.73; WRONG still listed 309, gone 414; RIGHT left 36; AMOUNT_OFF left 3, still off 50, now right
4; joined 6; the counters), with can't check and expired as in the Mend section above.

The prescribed command (GOLD_EXCLUDE_AFTER = the owner-work list), base dcc7194 against this tree:
- Work now after: base 3,300 items, sort value $228,834.68; this tree 3,158 items, $224,659.73.
- WRONG still listed 343 -> 309; WRONG gone 380 -> 414; RIGHT left 34 -> 36: b6565843 (C22, owner question 3) and
  10824cf9 (C15, owner question 8), both by the owner's defaults, their evidence above; AMOUNT_OFF unchanged (left 3,
  still off 50, now right 4).
- Joined 6: EM25_REDUCTION_POLICY 1 ($369.44, the owner's item), the base's own 3 CLAIM_DENIED_UNPAID and 1
  REMIT_NOT_POSTED, and the K19 relabel above.
With this unit's owner signals left out too (G2211_DENIED, DENIED_ENROLLMENT, EM25_REDUCTION_POLICY, HMO_ZERO_ALLOWED):
3,091 items, $223,868.71; WRONG still listed 296; RIGHT left 41 and AMOUNT_OFF left 4 (the 36 and 3 above, and the 5
RIGHT items and 1 AMOUNT_OFF item of A and N moved to the owner's line).
This unit's clusters (denials A C J N O T U, ema-side C14 to C26, coding K3 to K20): all 52 WRONG items were on the
original Work now; 41 left it (34 under the prescribed list, which still counts the 7 WRONG items of A and N moved to the
owner's line); the 11 still listed are K11 (2, owner question), U (2, owner question and guard A's), C26 (1, another
unit), K17 (1, listed as an authorization denial by design), J (1, listed with the rebill route by design), K9 (3, no
denied resend on file: listed with the post-op words by design) and O 6fb86c13 (the files on file cannot rule out an
earlier send).
What left, by rule (the base measurement's Work now -> this tree, owner signals left out, 189 items): enrollment to the
owner 45; second payer past its limit 30; authorization not on file 21; code changes 18 retired and 8 with nothing short;
nothing at stake 16; claims waiting for paper checks 13; global answered 12; filed late 5; EM25 policy 5 one-offs;
rejected but answered 5; no own bill 3; B20 closed elsewhere 2; EMA pricing remainders 2; level and twin can't check 2;
Ready for Posting 1; HMO to the owner 1. None of the 189 is a RIGHT or AMOUNT_OFF item of the review but b6565843 and
10824cf9 (above) and the 6 moved to the owner's line (RIGHT e7de8752, 6ab1848f, 6363d94a of A, 811dc78e and 231c3098 of
N; AMOUNT_OFF 2a62152d of N, $580.00).
Counters (meta ema:wiring): code_change_echo 5, code_change_split 3, code_change_nothing_short 18, em25_policy 8
($369.44), ema_pricing_remainder 4, enrollment_to_owner 205 ($17,913.19), g2211_not_denials 1, rejected_answered 12,
no_answer_waits_for_paper_checks 82 ($31,748.82 billed).
The run's self-check: vanished and left_record fail on 6 items that are not this unit's: three second-payer shares of
the shape guard A's C21 rule settles (two of them its test's named examples) and three Anthem underpayments of 17311
and 13101 that no rule of this unit reaches (no code change, no authorization or coverage reason, no visit with 25).
This unit's own route-outs are all named (the first measurement of this run had 16 more, the C15 waits: 376db6f).

## Tests run

- tests/test_guard_jlm.py (78 tests) in the four environments: Python 3.11.1 with SQLite 3.40.0, 3.12.3 with 3.45.1,
  the newest libraries (3.13.18 with 3.53.1) and python3 (3.13 with 3.53): all pass.
- The existing files whose expectations met the owner's defaults (test_claim_after_primary, test_desk, test_ema_wiring,
  test_payer_windows_review; test_insights and test_owner_work earlier) in the four environments: pass, but for two
  test_owner_work tests that serialize a store image on 3.11.1 (no Connection.deserialize in that build: the one failure
  CLAUDE.md allows there).
- The whole suite on python3, in three parts (the machine is shared): the files before test_claim_after_primary: 717
  passed, 1 skipped, 1 xfailed; from there to test_hotfix2_pages (stopped by the host's time limit at 39%): no failure
  but the two old expectations named above; from test_hotfix2_pages to the end, on the final detection code: 3,509 passed,
  and test_payer_windows_review's old expectation (since updated). The 32 earlier files that touch the never-answered
  passes, the EMA checks or the policy page, again on the final code: 2,024 passed, 1 skipped.
- tests/test_docs.py passes (README's layout names stakes.py).
- node tests/calc_model_check.js and node tests/lab_review_check.js: pass (static/policy.js changed).
- The mend: tests/test_guard_jlm.py (90 tests) in the four environments: all pass. The 68 files that cover the changed
  functions (states' can't check, the whole-claim pass and its denials, the owner's enrollment and EM25 items), in
  chunks of 10: python3 2,409 passed; the newest libraries 2,409 passed; 3.12.3 with SQLite 3.45.1 2,408 passed and one
  test that reads the real clock (test_fx_people's billed-the-patient wait, [compact]) failed once under the loaded host,
  then passed alone three times and in its whole file (114 passed), as on the commit before the mend; 3.11.1 with SQLite
  3.40.0 2,283 passed, 21 skipped, and 88 tests that serialize a store image fail there (no Connection.serialize in that
  build: the one failure CLAUDE.md allows). One chunk first ran while the shared disk was full (setup errors) and was run
  again. tests/test_docs.py passes. No page changed (no node check needed).

## Follow-ups after the release (3 Dec 2026), merged onto sweep fix 3

Three follow-ups found after guard JLM's release, each with tests in tests/test_jlm_follow.py (invented data, the file
store and the compact image), merged onto sweep fix 3's mended tip (dd0700d):
1. Where the money is settled, the settlement rules decide before guard JLM's (1cf95af). stakes.decide ran before the
   base's later settlement rules, so filed late (expired), nothing at stake (accepted) and Ready for Posting (waiting)
   could decide a line EMA shows settled, a CO denial the patient paid in EMA (refund or appeal), or a denial the 835
   archive proves settled. states.settled_first names those items and JLM's rules step aside for them.
2. The global answers only the codes it covers (6667117). A claim-level item (EMA_DENIED, NO_ANSWER) was asked about its
   one procedure code, so a claim with a pathology part beside other owed codes closed as done on one code's global.
   Now every line the claim lists is asked: done ('global', one proof row a part) only when every line with money on
   it is answered; otherwise 'global_part' keeps the usual state, names the answer among the evidence and stores the
   item at what the codes still owed are worth (meta ema:wiring global_part_sized and its cents).
3. K3 retires the id the item has, and never a downcode still owed (5b18698). A second payer's $0 line with only OA-23,
   CO-45 or CO-253 is an echo of a downcode only when the first payer's answer of the service is on file; the hook
   retires DOWNCODE_SVC06's id for a level lowered within its family (CODE_CHANGED's otherwise); a downcode in $0
   pieces is a split only beside a piece that carries the service's money.

The merge (dd0700d) keeps both sides: in states._decide, JLM's settled-first gate around its own rules, then sweep fix 3's
note-read-as-paid list and its P5 and B block, unchanged; in detect.py, sweep fix 3's sizing first, then JLM's
global-part cap, so the smaller wins. Follow-up 1's first test used a $1.50 drug line as its nothing-at-stake case;
release 3 carries the owner's decision of 2 Dec 2026 (no dollar floor: only a line charged nothing or the post-op visit
99024 is nothing at stake), so the test now uses 99024 and still fails when the gate is removed.

The independent check of the merge (a fresh reader on dd0700d, its own invented cases on both store kinds) found no
real problem. Each follow-up broken in place fails its tests (the settled-first gate off: 10; the global answering the
whole claim again: 6; K3 back to CODE_CHANGED and the old echo and split rules: 8). No CLAUDE.md rule broken: the global
closes with one proof row per part, the part's cap is counted and never applies to a done item, a person's status still
decides first, no AI decides, no new exception handling, log line or setting. Its case for the merge's open question
(where the money looks settled, sweep fix 3's P5 still decides before the base's settlement rule, and must, because it
can still collect what that rule would close) is kept as a guard: tests/test_verify_jlm_merge.py (743e1ff).
Open, for the next unit (no defect):
- Two of follow-up 1's tests (the CO denial the patient paid, and can't check said only of money nothing settles) still
  pass with the gate removed, because base rules that run before or after JLM's decide those cases now. They no longer
  guard the gate; the other ten do.
- B's second-payer share is not asked for when paid_proof closes the item first (rule 2), as before the merge.

Measured on a kept copy of world3 (two server cycles as measure.sh runs them, aggregates only), the combined tip of
these follow-ups, the note reader's leftovers and the setup test fix (074138e) against sweep fix 3's fixed tip (fc448db):
every figure is the same. Work now 2,565 items ($279,107.39); gold RIGHT kept 263, RIGHT left 70, WRONG still listed 82,
amounts off now right 21, on the same items; every counter the run keeps is the same (code_change_echo 5, split 3,
nothing short 18; no claim sized by a global part, no new state rule). The runs' rules markers differ (2.12-6b6070df and
2.12-fb09170f), so the new code ran: on world3 no item meets the follow-ups' cases. Their tests build those cases.

Four environments on 3a0ea52's code, two shards each, every shard run to its end. Python 3.13 with SQLite 3.53: 7,677 passed, 29 skipped, 1 xfailed, nothing failed. Newest libraries: 3,851 and 3,853 passed (1 skipped each, 1 xfailed), nothing failed. Python 3.12 with SQLite 3.45: 3,851 and 3,853 passed (1 skipped each, 1 xfailed), nothing failed. Python 3.11.1 with SQLite 3.40.0: 3,655 and 3,578 passed; 314 failures and errors (58 and 134 failed, 34 and 88 errors), every one a store image's Connection.serialize, which that build lacks (Vercel's has it), checked in each failure's traceback. Node checks pass.
