# The independent review of the branch's commits (10 Dec 2026): half done, nothing fixed yet

The workflow `../workflows/branch_review.js` gave fresh readers the diff between main (92ec068) and d785ca3b and the
project's rules, not these notes, in four areas. Two areas finished: their findings are here as JSON (claim, failure
scenario, evidence from invented-data probes on the file store, the compact store and the image, and a suggested fix).
The verifiers, the other two areas and the critic were stopped by a usage limit, then by the pause. No finding has been
fixed: the fix workflow (`../workflows/review_fixes.js`) was stopped before its first commit.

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

## Not reviewed yet

- Short payments (03b9ee4b, 6088df3a) and denials and write-offs (7dbe2a51, 37795dc0, b0a0812e, 4e6fc6cf, e731bc59):
  run `branch_review.js` with args `{"only": ["short_payments", "denials_writeoffs"], "noVerify": true}` after editing
  its paths, then its critic.
- Every commit in `../wip/` (their own review stage).
