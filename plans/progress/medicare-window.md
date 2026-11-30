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
  are $20,491.78 and $15,604.16; the next step moves from calling Anthem to Medicare's reopening or appeal). 5 expired
  items keep their state with `closed_on` on Medicare's later window (58 or 109 days later, all long past). 21 items'
  words changed (20 crossovers named as Medicare's). Work now 4,447/$1,816,476.09 -> 4,451/$1,816,801.53; Expired
  4,821/$679,823.95 -> 4,817/$679,498.51. The four reopened items have no loss in Results' registry (expired_on empty),
  so the year's Lost drops them while they are open.
- [ ] break-and-restore; review workflow; four environments; merge; release.

Not changed on purpose: selfcheck's past_window watch reads the item's own dates (appeal_deadline, legal_deadline), not
closes_on, so adding `medicare_open` there would flag every item in its reopening phase. desk.js shows the late window's
verb in the Due cell for open_late only; a medicare_open item in its reopening phase shows the item's own date as passed
(the row's closes_on keeps it in every count). Both are for the review to weigh.

## Open, for later (not in this unit)

- The scoreboard's Worked column counts a crossover's received date as a day the item was worked (states.work_days reads
  the row as "resubmitted"), and findings.work_days keeps days from every run. Measure and fix in its own unit.
