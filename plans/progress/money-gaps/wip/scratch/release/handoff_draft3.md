### Now (22 Dec 2026, @@TIME@@ UTC, session on `claude/epic-davinci-imb6tj`): release 2 is checked and goes to main; what is left waits on the owner's answers

**Start here.** Release 2 (the money no list named) passed every check of the owner's rule ("Release when all checks
pass") and goes to main as one commit (below); whether both sites run it is in the progress file's newest notes. The next
session reads, in order: this block, then `plans/progress/money-gaps.md` on the work branch ("Resume here, 22 Dec").
Nothing is half done: what is left is the list below, and most of it waits on an answer of the owner's.

**The owner's words of 15 to 22 Dec:** "Start release 2 now", "Redo it all" (after a container change lost two days of
work on 17 Dec: "That work loss is unacceptable", hence the save every 15 minutes), "Be more efficient with your usage",
"I want you to finish all of your work now".

**What release 2 holds.** The older list of release 1's plan, group by group, each reviewed and merged, then a review of
the whole and one last fix round:
- Takebacks: what a payer took back and never paid again, read by who took it, the units, the same day, and EMA's own
  postings.
- Payments EMA never posted: read check by check and claim by claim, with a check split over several 835s, copies and
  versions of an 835 with no trace number, and what another check's posting explains.
- The second payer: a share it was never asked for, denied, answered with $0 or took back; a share only the patient owes
  is counted apart and says so.
- Denials and claims never answered: another lesion on a claim of its own, a claim voided and entered again, the weekly
  exports read as evidence of what was sent, a claim EMA calls paid while money is still open on one of its lines.
- What release 1's review left: the export, Ask and the What to do box say the step the drawer says; dates; Medicaid's
  missing referral sized by the plan's own lines where three or four of them agree.
- The weekly self-audit reads all of this by rules of its own (AUDIT_VERSION "5"; its first run on a live site shows the
  new words, and it runs the next Monday, or at once with "Run the self-audit now" on the Data tab).

**What it measured** (the private world of 11 Dec, plans/tools/world3/measure.sh; main, then release 2):
- Lines with money still recoverable that have an item or a person's decision: 64.7%, then @@COV@@.
- Work now with no sign of being settled (precision): 97.66%, then @@PREC@@. Work now 2,489 items, then @@WN@@.
- The judge's verdicts of 11 Dec: @@JUDGE@@.
- The whole suite on the release tree: @@SUITE@@.
- The scans of the release diff: @@SCANS@@.

**How it goes to main:** one new signed commit on main (git commit-tree, parent main), never the branch's history. Its tree is
the release tree's without `plans/progress/list-quality/`, `plans/progress/money-gaps/` and the work branch's own test
workflow (`.github/workflows/release-checks.yml`, which runs the whole suite in three environments on GitHub for the
commit named in `plans/progress/money-gaps/ci/ref.txt`). Then both sites' /api/health must show the new commit.

**Left, and known** (none is new with this release unless said; the counts are of the private copy, 22 Dec):

Takebacks
- One of two lines a payer paid for the same code and day, taken back (two lesions, or the lab's two parts), reads as settled by
  the other line's payment: in the audit always, in detection when the two were on two claims. 46 services, all but one closed in
  EMA, that one answered since. The fix belongs in `selfcheck._cov_takebacks` and `detect._taken_back_items`: worth and money back
  line by line, as the denial rule reads units.
- A takeback of several lines is sized at one payment. A second payer's share taken back with no new denial beside it, or answered
  in part by yet another second payer since, is on no list. A share the first payer took back with no new answer yet is no second
  payer's item, and the audit counts it beside the takeback.
- After a takeback, a $0 answer with no reason, or the whole charge as CO-45, is on no list; nor is a whole claim denied again.

Denials
- Detection closes a second lesion refused on another claim as a copy of the first ("answers another copy of the claim"). The audit
  names it now; three such lines, all past their window. A second lesion whose first line was paid after the denial, or whose
  answers carry no claim numbers of the payer's, still reads as settled in both.
- A copy refused as a duplicate (CO-18) whose original was answered on paper reads as a gap in the audit (one line).
- One visit paid as another visit of the same day; a whole service denied and billed again in both its parts, each denied on
  another bill; Kentucky Medicaid lines (B7, 96) with another payer's posting in EMA alone; two lines denied together and one
  paid since at half or more of both.
- N770 (a remark that asks for nothing) is read as a denial.

The second payer
- Its denial where the first payer's payment is in EMA alone (a paper check) is on the lists since this release ("get the first
  payer's EOB first"), but the weekly audit has no line for it: the lists hold more there than the audit counts.
- Money still on no list (invented cases, release 1 too): the first payer denies, the second denies as second payer, then the first
  pays and leaves a share (only the counter `snb_second_answered_835` holds it); the second payer's first answer pays part of the
  share and denies the rest; one line of two units denied, then one unit paid (the other unit); a share taken back with a denial of
  another answer beside it; a second payer's denial that only EMA shows while the first payer's 835 is on file.
- An item that should close and stays: an answer that owes nothing more (OA-23 alone) after a denial; one of two lesions denied and
  then paid under half at the payer's own price.
- An item that closes too early: lesion 1 denied, then lesion 2 paid or put on the patient on a claim of its own.
- Its $0 answer dated before the first payer paid settles the share that payer leaves later: no item. A share whose EMA line the
  practice's posting rule wrote off. Both plans of one payer group: nothing is listed. A first payer's paper check of half the
  share or more reads as another payer's money in the audit.
- A second payer's claim stuck in EMA is listed beside SECONDARY_NOT_BILLED for the same share.
- After a claim is voided and never entered again, `settled.staff_figure` still reads the voided claim (L2 of its review).

Payments EMA never posted
- A check posted in part that also paid a claim Production cannot show yet reads as a gap with no item (none of the six open ones
  is of that kind).

Amounts, days and words (all the same in release 1)
- With one to four physicians' lines among five or more, the year's rate is read with the PA's and NP's lines; and a PA's denial
  takes last year's physicians' rate whole when last year shows no PA rule.
- Past the window to appeal, a CO-197 still says "Find the authorization and appeal with it" in the export, Ask and the box
  (insights.SIGNAL_LABELS). For a claim denied twice at UHC or Humana the drawer's date is the first denial's.
- The Due soonest order and the 7 and 30 day filters read the later corrected-claim limit of a denial past its appeal.
- Drawer against export: a second payer's item on a claim the payer says it forwarded, and a payment posted short.
- The self-audit reads a claim answered in part, that EMA has since called Rejected, as never having reached the payer.
- One physician's line and one PA's or NP's line of a code this year, both cut in half as second procedures, size a denial at half the
  rate even where last year's lines show the full one (so do two physicians' halves); the middle of a disagreeing record counts such
  halves too. An employer plan's denial takes the network's usual amount over the plan's own single line.
- `CREDIT_BALANCE` says to refund the patient even where the patient paid nothing (detect.py: the patient's part is never held to
  what the patient paid).

What the last reviews of 22 Dec left (every one as in release 1, or in a shape no real line has; full text in `wip/results/` on the
work branch: sk_audit, sk_pages, sk_unposted, sk_second, last_readers, r3_fix_a and r3_fix_b)
- The weekly audit: a line the remittance answered under another code, or inside another line, is counted as never answered beside
  the listed line; it names both the takeback and the second payer's denial of one share; a denial for filing late (CO-29) is work on
  the list and "filed late: lost" in the audit; two lesions refused on one claim with one of them paid since count as settled; a
  lesion refused and never answered again is settled in silence by another lesion's later payment; a second payer named only on a
  voided claim, and a second payer's 835 denial where the first payer paid on paper, are in no figure of the audit.
- Payments EMA never posted: the items of a check split over several 835s can add up to more than its deposit lacks; one EMA
  posting stands for two 835s' payments of one line; an unposted takeback explains the payment it took back and also nets the other
  payment of its own remittance; a takeback of a posted claim comes off another unposted claim of the same 835; two real equal
  payments of one claim under one number within 7 days, with no claim number of the payer's, count once.
- Payments EMA never posted, amounts: an older payment with a takeback beside a later $0 correction can list its money twice; an 835
  that pays and takes back one amount, posted under a mistyped number, can list money not owed; one claim's unposted takeback can take
  off another claim's missing payment ($25 listed of $100, where release 1 lists nothing); a $0 remittance that pays one claim with
  another's money, or an older paper payment taken back and paid again on an 835 with only the takeback posted, lists nothing; one
  posting under a made-up number stands for two payments of a claim. `_undone_here` grows with the square of the claims one check
  number reverses and pays again (1,600 claims: 1.25 s).
- Second payers, line by line, two lesions of one code and day: where the rest of one lesion's share is exactly the other's whole
  share, the other's answer still closes it ($20 of $30 and $20); both part paid on claims of their own, only the last rest is listed;
  both denied and one denied again alone, only that one's share is; shares of $40 and $20 denied on a claim of one line are split by
  charge ($30). 9 of the 1,000 or so invented histories are further from what is owed than before this release's last fixes. No real
  line has any of these shapes (none of 863). The list and the audit differ on a first payer's small paper check after the denial, on
  a deductible the first payer took back with no new answer, and on two denied lesions paid by one line of two units.
- Pages: past the window, under the rules for a patient-paid copay and a corrected claim denied again at a Medicare Advantage plan,
  the drawer shows the passed day where the row and the export show the later one; a second payer's share Medicare forwarded and a
  payment posted short have different steps in the drawer and the export; the export names the insurer's group where the drawer names
  EMA's carrier; a waiting item a person starts changes in the drawer only after the next analysis; a pattern whose only money is in
  a later window sorts as $0.

**The owner's questions** (each keeps today's behaviour until answered):
1. **Kentucky Medicaid takes a payment back: which clock counts?** The list gives 30 days from the takeback (the time to
   dispute it). The weekly audit keeps counting the money for 12 months (the time to send a corrected claim). Keep the item on
   the list for the 12 months, or stop the audit at 30 days? (TB11)
2. **Payments a little short.** The lists start at 5% under the insurer's usual rate (and $2). The audit counts from 3%.
   List the ones 3 to 5 percent short too? (SP9)
3. **A cut called "bundled" on a line the insurer paid in part.** No list shows these. List them? (SP12, AW4)
4. **A Medicaid denial for a missing referral, where the plan's own one to four payments for the code disagree.** Worth the
   full charge (today), the middle of those payments, or "size not known"? With five or more it is the middle already. (amounts-1)
5. **Small amounts.** Left out today: a denial under $5 that only EMA's write-off shows, and up to $25 left of a check EMA
   posted in part. You said recouping even $1 is worth it: drop these floors? (AW8, NP4)
6. **A claim sent again and refused as a duplicate (CO-18).** Today the first denial's day sets the last day to appeal.
   Does the duplicate's day open a new window? (denials' review)
7. **A bill the first insurer put wholly on the patient's deductible, with a second insurer nobody asked.** They are counted
   apart, on no list. Where they were asked, second insurers paid about 40% of such Medicare shares. List them? (OB1's note)
8. **The smaller ones**, each written out under its id in `plans/progress/money-gaps/`: DN10 (a capitation denial with a
   copay), DN12 (a claim forwarded to a carrier that never answered), SP10 (a rate item past our target day, inside the payer's
   own), AW3 (capitation on lines no 835 covers), NA8 (a whole claim hidden for one product line), NA4 (a claim nobody can
   check yet: held, or a gap?), NP9 (a Production report older than 14 days), SB4 and SB8 (the second payer's share).

**The Vercel site** (as in release 1, found while timing this release). Nobody has pressed "Run the analysis now" there since the
daily run stopped: its lists stand as the analysis of 24 Nov left them (status.json and the store's own date, read 22 Dec). And a
press may no longer finish: on a copy of its image, on the test machine, the analysis step alone took 422 seconds and 2,086 MB with
release 1's code and 467 seconds and 2,174 MB with this one, and a run there has 300 seconds and 2,278 MB (docs/VERCEL_SETUP.md says
so now). It saves nothing when it is stopped, and the page says it. The server is not affected. More than half of the time is the
states step, a third of the whole in two lookups the image has no index for. A fix for those two, with tests, is on the work branch
as `r2-fast` (not in this release); the memory is not touched yet. Vercel's Pro plan also allows 800 seconds and 4 GB. The owner's
choice: make the analysis cheaper there, change the plan, or let that site show what the server worked out.

**Private files** (never in git): the private download (the judge's verdicts, the word lists, main's measure) is needed again
in a new container; the measures can be made again with measure.sh. Results, with no private value, are in
`plans/progress/money-gaps/wip/results/` on the work branch.
