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
- Its denial where the first payer's payment is in EMA alone (a paper check). @@F_LEFT@@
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
- @@LEFT_REVIEW@@

**The owner's questions** (each keeps today's behaviour until answered):
@@QUESTIONS@@

**Private files** (never in git): the private download (the judge's verdicts, the word lists, main's measure) is needed again
in a new container; the measures can be made again with measure.sh. Results, with no private value, are in
`plans/progress/money-gaps/wip/results/` on the work branch.
