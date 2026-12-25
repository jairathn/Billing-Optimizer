# Every dollar on your remittances: the design (24 Dec 2026, task 119)

The owner's rule 1 says every dollar is accounted for. Two checks run today (the money checks of each run and the weekly
self-audit), and both start from lines their own rules call recoverable, so money both miss is invisible. This pass
starts from the raw rows instead. It puts every cent in one named place, and what no place holds is shown as **money
nobody is working**. Rules only, no model, one pass after each analysis on the server (`remitwatch/every_dollar.py`).

## The four accounts, each to the cent

1. **The checks.** For each remittance: what the claims say was paid, less the payment-level adjustments (PLB, by kind)
   = the check. A check that does not add up is a row with its amount. A remittance that only reports (no money moved)
   is a row too. A remittance delivered again (superseded) is counted apart, once.
2. **The charges.** Every charge on every service line and claim = the services' own charges, each counted once, plus
   "the same service answered again" (a resend, a reversal and its redo, a second payer). A service is a bill, a day and
   the code billed.
3. **Where each service's charge went**: paid by insurers (posted in EMA, not posted, EMA cannot tell), above the
   payer's price, withheld by law (sequestration, quality cuts), the patient's side (paid by another insurer, paid by
   the patient, still open, closed in EMA, not known; a share the second insurer refused, priced out or has not answered),
   what the payer says another insurer paid, taken back, refused or cut, put on the patient with a refusal, short of the
   payer's usual price, and what the payer's own figures do not explain.
4. **Claims with no answer.** Every service EMA billed or a claim file (837) sent that no remittance answers.

## How one service is read

- Its answers are grouped by claim. A reversal cancels the older answer of the same payer it reverses.
- The base answer is the newest standing answer that allowed the service (paid it or left a share), else the newest
  refusal that is not only "duplicate". The charge counted is the base answer's. Where EMA billed more of the code that
  day than one answer covers (a second lesion on its own claim), further answers are added up to EMA's charge.
- The base answer's reasons split the charge. Money of the other answers then comes off the patient's share first (another
  payer) or off the refused part first (the same payer); what is left over is "paid beyond the charge", a row of its own.
  A payment reversed or recouped by a payment-level entry naming the claim, with nothing in its place, is "taken back".
- Amounts a payer writes at the claim's level are spread on the claim's lines, first where a line's own figures leave a
  part unexplained, then off its payments; what no line holds stays a row of the claim.

## Who holds what is open

The open parts (refused or cut, taken back, short, refused and put on the patient, no answer, never posted, a share a
second insurer on file refused or has not answered) are looked up in the items the way the audit looks its lines up (`selfcheck._line_entries`). Each part is
work now, waiting, accepted by a person or the owner's policy, done with its proof, expired, or cannot be checked. A part
with no item needs a reason the rows prove, from a short closed list. Everything else is the gap. The gap is split by
payer and reason, by deadline (inside, past, not known) and by year, and valued twice: at the charge and at what the payer
usually pays (the store's own rate tables).

## What it must never do

Leave a cent out in silence (each run checks the four accounts and says so when one does not close), inherit another rule's
filter, decide an item's state, or stop the cycle: it is a step of its own, its failure is logged and shown.

## Where it stands

Built: the pass (`every_dollar.account(conn)`) and its text (`python -m remitwatch.every_dollar <store.sqlite>`: counts and
dollars by place, payer and reason, read only, no claim or patient). About 30 seconds and 400 MB on an invented store of
430,000 service lines.

The reasons that need no item so far (PROVED): a $0 or token charge or a code that only reports; the practice cancelled the
claim; the same service paid or answered on another claim of the patient (the same half of it, on the same side, practice
or surgery center); a refusal the payer put on the patient for a reason the owner named (decision 2 of 26 Nov 2026); a known
price cut; an answer that is not due yet. "Short" is said only beside the payer's own price record (payer_rates, 5 payments
or more, half of them at one amount); the cuts no record can be held against are counted ("no record").

Kept and shown (`remitwatch/every_dollar_report.py`): each run's figures (meta `every_dollar:latest`), the services nobody is
working (`every_dollar_lines`) and one row a week (`every_dollar_weeks`, two years). A step of its own in
`pipeline.run_cycle` after detection, after each analysis and once a day without one, with a time budget of 240 seconds; a
run that fails is logged, keeps the last figures and never stops the cycle. Under memory pressure it waits with the
self-audit. Pages: Results' panel "Every dollar on your remittances" (`static/every.js`,
`GET /api/results/every-dollar`, `/lines` and `/lines.csv`), one line on Today, the alert EVERY_DOLLAR (an account that does not close, or
$500 and 5 percent or more grown since the week before). Ask reads the tables.

Remittances that never came (`remitwatch/missing_remits.py`): the days of the week a payer's remittances stopped arriving on,
and the weeks of claims left unanswered far above its usual share, each judged against chance over all the weeks looked at. In
the home screen's data checks and as the alert REMITS_NEVER_CAME.

What detection decided on every claim no payer answered is a table of its own (`remitwatch/claim_verdicts.py`), so a claim
judged settled is told from one nothing judged. The check found a way through both never-answered passes: a claim the weekly
exports name with no payer, or with no day of service, was left by the exports' pass, and the 837 pass left it because the
exports name it. The 837 pass now judges every claim sent on a bill the exports' pass said nothing of
(`_exports_left`), and a claim EMA called on hold before its newest claim file went out counts as sent. The other ways out
name their decision: no remittance on file at all, a claim file with no day, no payer named anywhere, a claim EMA's own
check lists under EMA's number, one that waits for the rest of an answer, one a denial posted in EMA answers, one whose visit
a newer bill or a newer charge in EMA carries, and one worth under a dollar. One that still says nothing shows on the panel
as "nothing judged it".

Not built, and why:
- One press that puts a service on the worklist. Every action a person can record is about an item that exists, or a policy.
  None makes an item from a service, and only the detection rules may. A row that fills up with one reason is a rule to add.
  In its place each row says what to do, and one press gives a biller its services as a list.
- The two 95 figures from people's checks, by category. The panel shows them by the rules: the share of the money that needs
  someone which the lists or a decision hold, and the share of Work now with no sign of being settled (the weekly
  self-audit's), both in dollars by kind. A random sample of each category, read by people, is still to build.

Next: read the largest rows of "nobody is working it" on a copy, by payer and reason. Each is a rule to add to detection, or a
reason to add to the closed list with its proof.
