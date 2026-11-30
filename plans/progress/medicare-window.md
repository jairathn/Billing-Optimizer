# Unit medicare-window: a traditional Medicare denial another payer answered stays open while Medicare's window is open

Branch `wip/medicare-window` (from the integration merge def6d5f). The owner's decision 2 of 29 Nov (plans/HANDOFF.md,
"Start here"): "Yes", keep claims like these open while Medicare's window is open. Ask before widening it to Medicare
Advantage or other payers.

## What the code does today (states.py `_follow`, the C60 clause)

An item whose newest work is another payer receiving the claim (the 835 row "Rebilled to <group>: it received the claim
on ...", states.py `_evidence`, or an 837 send to another payer after a reason that names another payer) waits on that
payer's answer. When the answer came (`_payer_answers_after`), the item is "work its answer" (`work_answered`) until that
answer's dispute window closes, and then expires at once when the answer came from another payer group (`other`),
whatever the item's own windows say. `closed_on` is always the other payer's window.

## What the private copy showed (24 Nov store, wf_5ea09120-c53)

- 38 live items reach that clause with another payer's answer; 19 expired by it, 19 in Work now.
- 4 traditional Medicare denials (CO-97 twice, CO-50 twice; $325.44) expired while Medicare's window was open (+8, +59
  days by its own date; +71, +80 days by a reopening). All four are Medicare's crossovers to Indiana Medicaid (Medicare's
  remittance carries MA07/MA18 or a crossover carrier), which Medicaid denied for its own reason (CO-208): nobody rebilled
  them, though the evidence row says "Rebilled to Medicaid IN". 20 of the 24 traditional Medicare items on this path are
  crossovers like these.
- 9 more traditional Medicare items expired by the clause after Medicare's window had closed too ($1,123.38): they stay
  expired; their `closed_on` names the other payer's window, 58 or 109 days before Medicare's last one on 5 of them.
- 5 Medicare Advantage or commercial items and 1 Medicare denial with CO-109 (wrong contractor) keep today's rule.
- 9 traditional Medicare items in Work now answered by Anthem or Pekin ($38,167.95): "work its answer" today.

## The rule (design)

1. Who: the item's own payer is traditional Medicare (payer_kind "medicare" and a group that is Medicare itself:
   `^(Medicare|Railroad Medicare)\b`, the inverse of codes.NOT_MEDICARE_ITSELF), and no reason Medicare gave for the item
   says another payer is responsible: none of its codes (the item's carc, the adjustments on its own remittance rows, any
   group) is in the union of the two wrong-payer lists (states.OTHER_PAYER_CARCS and archive_rules.WRONG_PAYER_CARCS:
   22, 24, 26, 27, 31, 32, 33, 109, 177, 200, B9, B11), and none of its remarks is N418 (a misrouted claim). N30 ("patient
   ineligible for this service") is left out on purpose: Medicare sends it for a service a patient is not eligible for
   (frequency, coverage), which an appeal can still fix; the eligibility reasons themselves are in the code list.
2. While Medicare's last window (the item's own `last_window`, the date the store keeps as `closes_on`) is open, the other
   payer's answer never closes the item: it is Work now with its own rule, `medicare_open`, routed like Medicare's own
   denial (route_of falls through to the signal's route: an appeal, a decision, a reopening when only the reopening is
   left), with no appeal block of its own. Its words: the other payer's answer, then "Medicare's denial still stands" and
   the date Medicare's window closes (and the other payer's, when that one is open too).
3. Once Medicare's last window has closed: the other payer's answer is worked while its window is open (`work_answered`,
   as today); then the item expires, `closed_on` the later of the two windows with that window's basis.
4. Evidence words: an answer that came on Medicare's crossover (Medicare's own remittance names a crossover carrier, claim
   status 19, or remarks MA07, MA18 or N89 that fit the answering payer, and no 837 sent the claim to that payer before it
   received it) says so ("forwarded by Medicare, a crossover") instead of "Rebilled to".
5. Unchanged: a person's Sent (person=True never expires by this clause), Medicare Advantage and every other first payer,
   a Medicare denial with a wrong-payer reason, the same payer's own answers.

## Status (first build, 30 Nov 00:15 UTC)

- [x] failing tests first: tests/test_medicare_window.py (31 tests, both store kinds, 63 runs), red on def6d5f for the
  expected reason (the crossover expired on Jun 3 by Medicaid's window).
- [x] states.py: `WRONG_PAYER_CARCS` (the union, archive_rules' list imported, so it is one list), `WRONG_PAYER_RARCS`
  (N418), `MEDICARE_ITSELF`, `medicare_itself`, `names_other_payer`, `_crossover`, the crossover words in `_evidence`, the
  branch in `_follow` (`_medicare_open`, then C60 with `closed_on` the later window for Medicare's own denial).
- [x] story.py: `medicare_open` gets the "Work now:" verdict with its rows; `LATE_RULES` (open_late, medicare_open) date
  the next step by the later window and give the reopening step; `_clean` keeps a cut basis's ellipsis whole (it turned
  "..." into "..", which every Medicare item's instructions showed: the deadline basis is longer than 120 characters).
- [x] docs/OPERATIONS.md section 8: the rule in plain words.
- [x] related suites: 521 passed (states, story, headlines, routes, 837 sends, EMA wiring, paid first elsewhere, claim
  after primary, link map, CO-45, second payer, one definition, review3 fold payers, review5 rebilled note); docs and
  style checks with the private words 53 passed.
- [x] private copy (r7 world, 24 Nov, old code def6d5f vs this branch, every live item's state): 10,537 items; 9 moved:
  4 expired -> Work now (medicare_open, $325.44: the four crossovers to Indiana Medicaid), 5 Work now "work its answer" ->
  Work now medicare_open ($36,419.17: Medicare's CO-50 and CO-97 denials crossed over to Anthem, which answered OA-23; two
  are over $15,000 each; the next step moves from calling Anthem to Medicare's reopening or appeal). 5 expired
  items keep their state with `closed_on` on Medicare's later window (58 or 109 days later, all long past). 21 items'
  words changed (20 crossovers named as Medicare's). Work now 4,447/$1,816,476.09 -> 4,451/$1,816,801.53; Expired
  4,821/$679,823.95 -> 4,817/$679,498.51. The four reopened items have no loss in Results' registry (expired_on empty),
  so the year's Lost drops them while they are open.
- [x] review workflow wf_d990aa15-62d (rules, words, money; each finding verified by a second agent with its own test):
  13 real findings, 4 refuted. Fixed, each with its test in tests/test_medicare_window_review.py (both store kinds):
  - sr-2, person-2: a crossover is Medicare's own act, never the item's work: the item's own work (an EMA note of a
    redetermination, dated or not) comes first, so it waits on Medicare's answer instead of asking for a second appeal.
  - sr-3: Medicare's own newer answer (a reversal, a reprocessing) is the answer that stands, never the other payer's.
  - sr-4: a payment Medicare made short says "Medicare's payment of $X still stands", never a denial (kept open: narrowing
    the rule to $0 lines would bring back the wrong closure).
  - sr-5, person-4: the words name the window to act by first (the item's own date while it is open, else the later window
    it is open under), by what it is for (an appeal, a reopening of a clerical error, a new claim), then Medicare's last.
  - sr-6: a later submission is the practice's own claim (a rebill); claim status 19 counts only for the carrier named.
  - person-1 (high): in Medicare's reopening phase, while the other payer's window is open, the step names that payer's
    answer and its date instead of Let go "window closed", and is dated by the nearer window.
  - person-3: the expired words keep "Medicare's last window closed on <date>, with no work pending" whole (_fit).
  - person-5 (older): the step that works another payer's answer names that payer, says "the claim Medicare sent on (a
    crossover)" for a crossover, and the route card asks that payer about its own claim (answers keep claim_key).
  - person-6: a state stored by another rule is shown as stored (with the newest data's words), never its words over the
    new rule's step.
  - person-7: the verdict cites Medicare's own remittance row.
  - person-9: docs say the next step is the one Medicare's answer takes for its reason, a short payment, the other window.
  - money-3: the weekly self-audit reads closes_on, so an item a later window keeps open (medicare_open, open_late) is
    never "possible wasted work: expired" (on the private copy 39 open_late items, $137,312, were listed so).
  - sr-1 (refuted: no live item reaches it): hardening, a second payer's own item never takes the Medicare branch.
  Not changed, by the reviews' verdicts: person-8 and money-4 (the decision log never tracked a rule move inside one state;
  that is its documented scope), money-2 (the track record logs each expiry as it happened). money-1 (low): Results keeps
  a loss its registry recorded when a run saw the item go from Work now to Expired under the old rule; on the private copy
  none of the reopened items has one (expired_on empty). Release check, on the server after its first run with the rule:
  SELECT r.finding_id FROM results_items r JOIN findings f USING (finding_id) WHERE r.expired_on IS NOT NULL AND
  f.work_state IN ('work_now','waiting','cant_check') should return nothing (the lost-ahead unit's step 5 is the fix).
- [x] break-and-restore (45 breaks, each fix broken on purpose, then restored exactly): 36 made a test fail at first; 8 more
  got a test of their own (a plan with Medicare's filing indicator that is not Medicare itself, a Medicare Advantage plan's
  forwarding marks, claim status 19 naming a supplement on the same claim number, the route card of the payer that answered
  and the answers' claim_key, the call step's crossover words, a cut basis's three dots, the fit helper's last resort). The
  45th, the "not person" guard of the Medicare branch, no data reaches: a person's Sent counts only the item's own payer's
  answers (_payer_answers_after with no rebill payer), so another payer's answer never gets there.
- [x] private copy again with the review's fixes (24 Nov store, old code def6d5f vs 7fdb609): the same 9 items move. 5 Work now
  "work its answer" -> Work now medicare_open ($36,419.17); four of them have only Medicare's reopening left, and it closes
  within two weeks of this release. The 4 Indiana Medicaid crossovers ($325.44) now go expired -> Work now "check where it
  stands" (work_stale, a call), not medicare_open: each has the practice's own work on file (an EMA billing note of an appeal,
  or a corrected claim or appeal sent through the portal, dated only by the first report), and nothing came back since, so
  the step is to check that work, never a second appeal (the review's sr-2). 5 expired items keep their state with closed_on
  on Medicare's later window. 16 items' evidence names Medicare's crossover.
- [x] second review (wf_aaf376e3-814: three lenses, each finding verified by an independent agent with its own test): 12
  findings, all confirmed. Fixed, with the reviewers' tests (tests/test_medicare_window_r2_*.py, r2v_*.py; both store kinds):
  - beyond-1 (high, a regression of the first round's person-6 fix, every payer): an item whose rule moved with the date
    inside one state since the last analysis (open to open_late, medicare_open to work_answered) showed the stored rule: a
    deadline already past, and the appeal held out of bulk. story._state_of now shows the newest data's rule, block and words
    whenever the rule moved (and always for medicare_open, whose words name windows that close with the date: mw2-3);
    a block the newest data shows is never lost before the next analysis (saved-2).
  - saved-1 (high): the rule wiped a hold: a decision not to appeal on file, the archive's likely payment, Medicare's own
    reversal. states.medicare_held keeps the old path for each; a crossover after a decision never counts as later work;
    the archive's likely payment is checked first when the only work is Medicare's crossover; the skin policy never reads a
    crossover as a person's work.
  - beyond-2, beyond-3: Medicare's own newer answer is an 835 of its own (never EMA's posting of the answer on file), and
    never replaces the right payer's answer when Medicare's reason names another payer.
  - beyond-4: the route card and the step for another payer's answer carry that payer's own claim number, line, reasons
    and payment (routes._answer_line, story._answer_facts), for every payer's rebill.
  - mw2-1: the other payer's window is named by what it is for (a corrected claim for Kentucky Medicaid, never a dispute),
    in the open words, the reopening step and the expired words (states.answer_window_words; the old C60 line too).
  - mw2-2: the other payer's open window is kept before the crossover's sentence when the words must be cut.
  - mw2-4: Medicare's own later answer answers its own claim, never "the claim Medicare sent on"; no "upheld after an
    appeal" step for a crossover; a reversal says Medicare is processing the claim again.
  - saved-3 (older): detection saves the later window as the item's last day (states.saved_last_day: the other payer's
    answer window while it keeps the item open, the day it closed on when later), so Results' at risk and lost days, Today
    and the weekly self-audit read it; an item C60 closed early keeps its last window (lost-ahead unit).
  - saved-4 (older): a crossover is no worked day (states.work_days), and the days an earlier run kept for one are taken
    out (states.crossover_days, detect.merge_work_days drop).
  Not changed (noted for the owner or a later unit): a rebill to an appealable payer lists that payer's own item and the
  Medicare item, so both can go on the bulk list (which item should go is the owner's call); EMA's reason postings that
  repeat an 835 are read as answers for every payer (pre-existing: the narrow fix above keeps the Medicare rule clear of
  it); a Kentucky Medicaid answer with no corrected-claim rule leaves no closing day (pre-existing); the drawer's text for
  a Medicaid crossover still offers "bill the patient only where allowed" (dual-eligible patients are never billed for
  Medicare cost sharing: a later unit); Medicare's fax channels for WPS J8 and Railroad Medicare; a reopening card for a
  short payment.
- [x] private copy with the second round (old def6d5f vs cf11e4e, 24 Nov store): the same 9 items move (5 to medicare_open,
  4 to "check where it stands"); none of them had a hold. The run caught a mistake of the round's saved last day: it took
  the other payer's answer window for a medicare_open item, so the four Medicare KY items with only a reopening left
  (closing within two weeks) would have been saved with Anthem's dispute window two years on, hiding Medicare's day from the
  Work page's due date, at risk and the deadline alerts. Fixed in 847ee25 (the other payer's window counts once the item works
  that payer's answer, work_answered), with its test. The saved last day then changes on 160 items: 67 Work now items working
  a payer's answer (work_answered) get that answer's later window (15 of them move from a day already past to one still ahead: they were
  workable but read as past); 93 expired items are dated by the day they closed, later than their own last window by 15 to
  501 days (median 38). The scoreboard dates a loss by that day, so those losses move to the week the item closed; 13 of them
  ($2,743.16 before the scoreboard's every-dollar-once cuts) move from 2025 into the year, which can raise the year's Lost to
  deadlines by up to that much. 21 items' words change; 29 items' crossover days are taken out of the worked days.
- [x] break-and-restore of the second round: 33 breaks, all caught once three more tests were added (the likely payment
  checked first after a crossover, the other payer's own claim number in the step, Medicare's reversal after its crossover).
- [x] full python3 suite on 1ec6bb2: 2,119 + 2,144 + 1,748 passed, none failed.
- The owner, 30 Nov: "Release when environments pass." The release steps, for any session: plans/HANDOFF.md on
  `claude/ecstatic-fermi-orfcgo` (and main), "Do this first".
- [ ] stopped to save usage (30 Nov): the adversarial check of the second round (wf_d8f775b4-382, lenses "fixes complete"
  and "nothing else broke" for every payer); rerun it before or after release. Then: four environments on the final
  commit (plans/tools/four_envs.sh), merge into claude/ecstatic-fermi-orfcgo, HANDOFF (draft block in the session's
  scratch: the numbers above), docs checks with the private words, push the branch and main, /api/health on the server.

Not changed on purpose: selfcheck's past_window watch reads the item's own dates (appeal_deadline, legal_deadline), not
closes_on, so adding `medicare_open` there would flag every item in its reopening phase. desk.js shows the late window's
verb in the Due cell for open_late only; a medicare_open item in its reopening phase shows the item's own date as passed
(the row's closes_on keeps it in every count). Both are for the review to weigh.

## Open, for later (not in this unit)

- The scoreboard's Worked column counts a crossover's received date as a day the item was worked (states.work_days reads
  the row as "resubmitted"), and findings.work_days keeps days from every run. Measure and fix in its own unit.
