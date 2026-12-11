# The independent review of the branch's commits (10 Dec 2026): every area read; the first two areas' fixes paused in `../wip/`

The workflow `../workflows/branch_review.js` gave fresh readers the diff between main (92ec068) and d785ca3b and the
project's rules, not these notes, in four areas. Two areas finished: their findings are here as JSON (claim, failure
scenario, evidence from invented-data probes on the file store, the compact store and the image, and a suggested fix).
The verifiers, the other two areas and the critic were stopped by a usage limit, then by the pause. On 10 Dec the other
two areas were read at 0a348cbd (below); their verifiers and the critic were stopped by the usage limit of 08:05. The
fixes of the first two areas' findings are in `../wip/`, not merged yet: takebacks-1, -2, -3, -5 and -6 in
`g-takebacks`, holdings-1 in `g-holdings` (holdings-2 in hand, -3 not done), takebacks-4 not started (`g-states`).

## Holdings (`review_findings_holdings.json`, commits 606fce7e, 6a84dde0, 3d8604cb, f30b6717, fc0b29cf, 17955c98, 99b3ec84)

- holdings-1 (medium, hides money; 606fce7e). A whole-claim denial item holds every EMA write-off and every takeback on
  its bill, including services its evidence does not list, other payers, and a takeback after a payment a person marked
  Paid. Fix: index it by the services its evidence lists; a takeback only when the item's answer came on or after it,
  from the same payer group; never by an item a person resolved.
- holdings-2 (medium, hides money; f30b6717, fc0b29cf). A person's decision on a stale item holds every later line of any
  kind on the same service, also money from a later answer or takeback, which detection treats as a new matter. Fix: a
  stale decided item holds only what its decision was about, and never beside a current item on the same service.
- holdings-3 (low; 17955c98). A whole-claim item that left out a code the owner never pursues still holds that code's
  line. holdings-1's fix answers it.
- Checked and right: 3d8604cb, 6a84dde0, 99b3ec84; the SQL is 3.40's; caught exceptions are logged.

## Takebacks (`review_findings_takebacks.json`, commits ce156973, 347b67ee, a95a0068, 6518764e)

- takebacks-1 (high, hides money; a95a0068, 6518764e). A repaid takeback's worth is the payer group's one-unit usual
  amount: too small for a service of several units, a plan paying above its group, or a repayment itself taken back.
- takebacks-2 (medium, hides money; a95a0068). The takeback of a payment no 835 on file carries drops out with no trace
  (main counted it).
- takebacks-3 (medium, hides money; a95a0068). A supplement's crossover answer (status 1 with CARC 22 or 23) is read as
  the primary paying again.
- takebacks-4 (medium, counts money not there; ce156973, states.py: what the billers see). EMA's late posting of the
  835's own takeback is subtracted again, so a takeback the payer repaid stays in Work now.
- takebacks-5 (low; 347b67ee). The audit settles at half the worth, the item closes at 95% of what was taken: between the
  two, the line is counted nowhere.
- takebacks-6 (low, but it stops the whole weekly audit; a95a0068). Two answers on the same day where one has no
  filing indicator or payer name raise a TypeError in the comparison of `again`.

## Short payments (`review_findings_short_payments.json`, commits 03b9ee4b, 6088df3a; read on 10 Dec at 0a348cbd)

Not verified yet: the verifiers and the critic were stopped by the usage limit of 08:05.
- short_payments-1 (high, hides money; 6088df3a). The plan-rate rule holds a short line to a "plan rate" made of as few
  as 3 lines at a 2-in-3 share, under keys detection never uses this way (the group number, the product type, the
  contract class), counting the lines being judged, the PA/NP 85% lines and facility claims; the first key with a rate
  wins. Underpaid lines can make their own rate and drop out, while detection lists them (and the owner's SECOND_RATE
  line). Which lines drop depends on the filing indicator. Fix: hold a line only where detection's K12 would (its own
  amount on 2 in 3 of at least 3 lines of detection's narrow key, on another line), read a plan apart only where
  detection's _plan_schedules does, keep SECOND_RATE lines counted on the owner's line.
- short_payments-2 (medium, hides money; 03b9ee4b). "Made up since" counts every later answer to the same bill, date
  and code, so another lesion of the code paid later makes up the first one's shortfall. Fix: only the same line, as
  states.same_line decides it.
- Also noted (not a finding): the rule's run time on a large store grew (17 s on Vercel's SQLite at 0a348cbd against
  6.4 s before); folding the plan counts into the second pass would remove most of it.

## Denials and write-offs (`review_findings_denials_writeoffs.json`, commits 7dbe2a51, 37795dc0, b0a0812e, 4e6fc6cf, e731bc59)

Not verified yet, as above.
- denials_writeoffs-1 (high, hides money; e731bc59). The write-off rule takes EMA's allowed amount less the insurance
  money as the patient's share, so a priced denial (the payer priced the line, paid $0, EMA wrote the denied money off)
  reads as settled and drops out; detection lists it (a bundled visit beside a paid biopsy, D2). Fix: take the
  patient's share only from evidence of one (the 835's PR, EMA's patient rows, EMA's patient money), or cap EMA's
  allowed amount at what the charge leaves after EMA's write-offs.
- denials_writeoffs-2 (medium, hides money; e731bc59). A write-off whose only reasons are CO-42 or B6 is dropped as
  routine; detection lists a whole-charge CO-42 or B6 denial (DENIED_OTHER). Fix: routine only beside a payment, an
  allowed amount or a patient share, in both audit rules.
- denials_writeoffs-3 (low, counts money not there; 37795dc0). The G2211 question that holds a written-off line is
  found by EMA's payer name; in the many-payer groups, where the 835's name is part of the key, a differently spelled
  EMA name leaves the line a gap.
  Confirmed on 11 Dec by a test written by hand at 0a348cbd (step 5 of the progress file): with the 835 that denied the
  G2211 on file and EMA naming the administrator another way, the line is a gap on the file, compact and image stores;
  with no 835 on file it is a gap as it should be. `drafts/denials_writeoffs-3.diff` holds the test and a fix (the payer
  as the service's newest 835 answer of the line's group names it, EMA's name only when none is on file): with it the
  holdings file passes (286), without it the three new cases fail. To apply on the merged head, then the audit's tests.
- Judged right: 4e6fc6cf, b0a0812e, 7dbe2a51.
- Drafts, untested and unreviewed: two agents of a workflow run of 10 Dec (07:30 and 07:40 UTC) left fixes for -1 and
  -2 uncommitted in their worktrees at 0a348cbd; they were saved at 18:40 as `drafts/denials_writeoffs-1.diff` (EMA's
  allowed amount beyond the insurance money is the patient's only up to what the charge leaves after the insurance
  money and EMA's adjustments) and `drafts/denials_writeoffs-2.diff` (CO-42 or B6 alone on a service no payer paid is
  a whole-charge denial in `_cov_auto_writeoffs`, with its docs; not yet in the other audit rule the finding names).
  Each applies at 0a348cbd. A lead for step 5 of the progress file, never applied as they are: tests first.

## Not reviewed yet

- The verifiers of the four high and medium findings of the last two areas (short_payments-1 and -2,
  denials_writeoffs-1 and -2) and the review's critic: `../workflows/verify_unread.js` (the findings are copied into it;
  set OUT at its top). It does not test the low denials_writeoffs-3: write its failing test by hand. The session's own
  copy of the review script and its run of 10 Dec are gone.
- Every commit in `../wip/` (their own review stage).
