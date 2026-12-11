# The fold of 11 Dec: each list branch's early commits folded into one

Builders had copied a few values from the judge read's private task files (amounts, code combinations, day offsets)
into early test commits, which later commits replaced. At the pause each list branch was rebuilt: its first commits,
through the last commit that replaced such values, became one commit with the same tree; every later commit was
replayed on top unchanged (new hashes). The tree at each new head is identical to the old head's. The saved patches
in l-<name>/ are made from the folded branches. Reviews and results written before the fold name the old hashes:
find a commit here by its subject.

## list/unposted: old head 7e57687, new head 375cc64

Folded into 3982f84 ("List fix unposted, part 1: the first 17 commits folded into one"):
- 5d6d2f5 Leave a payer's bonus check off "Post the payment"
- 030eb23 A $0 row under the 835's own number no longer hides a payment posted elsewhere
- 50592c3 A takeback the payer's own credit gave back is not money to post
- 793764e Pin that a payer's bonus taken back never offsets its real payment
- da7ac13 An over-posting on another patient's claim no longer shrinks a payment to post
- aea9803 A reversal of another payment is no longer taken from the payment a person backed out
- f1a9954 Tell the judge's items in invented figures in the unposted tests and notes
- cb831c6 Name the claims a short-posted payment lacks, and check a person's reversal before re-posting it
- 4d87b22 A claim whose EMA charge was voided asks for a decision, not a posting
- 9190326 A reversal of another payment EMA never posted no longer cuts a payment's item
- 7e992c0 A payer's reversal EMA filed under the payment's own check is not a person's back-out
- 5c35dd9 A payer's bonus beside real claims is left out of what EMA must hold under the check
- d2cfcb4 The payer EMA names under a payment's own number is its payer, whatever its place on the claim
- 96406ca A short-posted payment's step says where EMA holds the money its named claims lack
- d3a6112 Say to post a payer's reversal of another payment when EMA never posted it
- d6af980 Pin the gates of the unposted rules that no test held
- 6fa8d2d Tell the guard's twice-taken-back reversal in invented figures

Kept, old hash then new:
- c96078a -> 7e471eb Name the payer's bonus in the deposit a payment to post is found by
- 9a9c7d3 -> 3c08ba2 A bonus check whose claims EMA posted leaves Work now on purpose
- 0e38eb2 -> 8d882fe A payer's bonus EMA holds never hides what a claim of its check lacks
- e0e023d -> c427d34 A reversed claim's step never says to post it all again when part is elsewhere
- 68d9e4f -> e8209bf Only a set-aside reversal's own amount stays off a payment's offset
- 7e57687 -> 375cc64 A reversal of another 835 EMA posted under a paper number is that payment's story

## list/states: old head 601532e, new head 1578e0c

Folded into 9787465 ("List fix states, part 1: the first 17 commits folded into one"):
- a9f1f2e Past the corrected-claim limit, a denial is disputed instead of corrected
- 2cc06fd A late-filing write-off made while the filing limit is open is reversed, not lost
- fcd60f2 A follow-up date on a Medicare claim never sent again is the new claim still to send
- 00fe718 A claim moved to the payer another answer named waits on that payer
- efd6702 A dispute a person started shows the dispute's last day, not the corrected claim's
- c1336b9 The new tests use codes and amounts of their own
- 732fcb6 A Qualified Medicare Beneficiary's denial is worth the payer's share only
- ed31989 A person's write-off is theirs though EMA kept the reason with no money at posting
- 3d584df An undated A/R note of a resubmission the 837s show was already answered holds nothing
- f7001ac A Medicaid member's missing referral is worth the plan's rate, not the charge
- 82ba214 A Medicaid plan's own few agreeing amounts for a code size its denial
- 76ab76a A claim sent again unchanged after a referral denial is no follow-up call
- da5a409 A Medicaid member's missing-referral item never offers to bill the patient
- 59970fd A reprocessing request the payer's reprocessing answered is lost once its windows close
- c0dfcbb A corrected claim denied again the same way is a person's decision, not unworked
- 202096c A post-op visit sent again with 24 alone and denied again is included in the global
- 3a00010 The new tests use a payer and codes of their own

Kept, old hash then new:
- 7fe4d2d -> 19e6ed4 An 837 line whose units are no number never stops the states
- 4c9bb32 -> 23de9db An answered reprocessing request is lost only when nothing came since, takebacks aside
- c300400 -> 7563243 A payer's reprocessing of the same claim never restarts its original-determination window
- f5d82f7 -> 2851331 Medicare's open denial with a billing note nobody can read is read first, never bulk-appealed
- beaa6b8 -> 092d822 A payer no remittance of the practice's carries is priced by its own kind: the VA by Medicare's rate
- 8fc00da -> 765e75b A referral or authorization denial only EMA shows is worked by finding one, not by an EOB
- 5f834fa -> 9c3ff20 A QMB denial's size leaves out a deductible or copay its paid line took once
- 7913c51 -> 0e10f09 A post-op visit is closed only by the payer's answer to the claim sent again
- 1fed36a -> e60cada EMA's bulk write-off on the day a kept reason's money was posted is nobody's decision
- e987a17 -> 266ac8a The takeback test reads the takeback as the denying payer's own posting
- 4354f2a -> eb4306b A claim that left the item's own line as it was is not the work the payer denied again
- 5943813 -> 86db3de Two tests of the new state rules run on the compact image too
- e10fabe -> b607317 A billing note never holds Medicare's open denial past the margin before its window
- db44ab5 -> 728eaa6 A referral denial's resend is read with its referral number, which the 837 reader now keeps
- 6910b9d -> b48aa14 The dashboard's copy reads how far the 837 feed runs as the analysis did
- 583f368 -> dca231f Past a corrected-claim limit that stands in for the agreement's, the step checks it first
- 06dd17d -> e232a25 With names off, Ask never reads an 837's referral number
- da17a04 -> 22a79e4 A post-op visit is closed by the resend's answer only, whatever number EMA keyed the first check under
- 601532e -> 1578e0c Work done before EMA posted the remittance it followed is not answered by that posting

## list/story: old head 9619639, new head 18f0e1b

Folded into e633371 ("List fix story, part 1: the first 7 commits folded into one"):
- 860a420 An add-on denied for its main procedure is worked with that procedure, never another paid line
- 697f7a2 Past the appeal window, a denial with only its corrected-claim limit open is corrected, never appealed
- 53d5fe9 A claim the payer never answered must reach it by its first-filing limit, not the later date
- c7235ba A denial worked by a corrected claim past its appeal window is "Fix and resubmit" in every list
- 93074ca A claim sent under a payer ID that never answers names the ID the plan paid the patient's claim under
- 3d81604 One reading of a never-answered claim's first-filing limit for both of its steps
- 044d167 The new rules' tests, docs and comments use invented code combinations and plans of the same shape

Kept, old hash then new:
- 5a24488 -> 0f32647 Past its corrected-claim limit, a corrected claim's denial is disputed, never sent as a corrected claim
- 4d11c49 -> 4a341c6 A modifier denial the payer itself paid as billed is asked to be reprocessed as billed, never corrected
- 54b6a78 -> 991384e A procedure denied inside another surgery's global period without the 79 its paid twin line carries gets the 79 added
- 21f498d -> 501361f A strap denied as not meeting its category's criteria beside a paid surgery is a coding dispute, not a benefits check
- 59d66e4 -> b29ce54 "Fax it to the payer" sends the dispute past a corrected-claim limit and holds an appeal past its window
- a79d0b8 -> 3ad2457 The Worklist export says the corrected claim, and its date, for an appeal's denial past its window to appeal
- cca4b3d -> 3542792 The Worklist export's "What to do" reads the evidence a modifier denial's step rests on
- 31b2d4f -> 6210243 Past a corrected-claim limit, a line that lacks its paid twin's 79 is disputed with the 79, never as billed
- d5ecbe4 -> 0d65714 M144 argues modifier 79 only where an earlier surgery's global period on file covers the date
- 16761e4 -> 8bc34f0 The earlier surgery an M144 denial falls after is found at detection, so the dashboard copy argues the same
- 6af3d44 -> 736d218 Past its window to appeal, a procedure inside another surgery's global period is corrected with 79, never XS
- 0a44983 -> 6e9e052 A visit with 57 beside only 0- or 10-day procedures never borrows the payer's record of major surgery days
- af15e65 -> ad9021c A claim the payer never answered names the payer ID of the send the plan paid, never the first resend
- 41a161f -> 88b1b04 The dashboard-copy tests of the late corrected claim and the strap dispute check the copy's own step
- 30b4bfe -> 5807dbe An add-on whose main procedure was answered $0 with no denial reason is told it is on the claim
- 0487bc8 -> 00a8145 A dispute past a corrected-claim limit RemitWatch only estimates says the limit is not confirmed
- e641d49 -> ed30c25 Medicare's reopening to add a line's missing 79 says where its 20 percent coinsurance goes once paid
- 98bb52b -> a8edda8 A check-first item still goes by fax once a person checked it: the send reads only a later window's kind
- 9619639 -> 18f0e1b The dispute letter's sentence on a minor surgery day loses a stray f-string prefix

## list/patient: old head 380b1c0, new head 38e7bc1

Folded into ee7ac1a ("List fix patient, part 1: the first 18 commits folded into one"):
- 161a7dc A credit made only by a second charge the patient's side cancels is no credit
- 34a5b02 A claim no payer answered that the patient paid on EMA's patient side is settled
- 725bb1d A corrected claim the payer answered on paper after its N770 note, paid by the patient, is done
- b2d4b52 Test the drawer's tie of the patient's money with the posting ledger too
- d0bae29 A second payer is not "never billed" before the practice usually bills it
- d382853 A claim to a Medicaid plan after the first payer is worth its rate less that payment
- 20f5e2f A visit with 57 on a surgery planned at an earlier biopsy is a check of the note at $0
- aa4799c A claim the payer answered in EMA says its amount is not confirmed and names the feed gap
- 14b8cb8 A second payer that paid $0 on every earlier bill is a patient balance at its follow-up
- b9dec63 Tests of the 11 Dec list fixes repeat no code, charge or day offset of a judged case
- 41431f9 A second payer's share waits no longer than two weeks before that payer's limit
- eb0de99 The W1 control's failure message names the item it checks
- aec9eab EMA's paper posting after an N770 note settles a denial only when it is a payment's reductions
- b882731 A visit with 57 is pre-op care only after the same clinician's biopsy of the series
- 376486a A second payer's $0 answers make the share the patient's only for the same kind of share, over a year
- d4b9662 The list names a second payer by its own name, never a group of many insurers
- 43a5d43 A claim to a Medicaid plan is sized at its rate less the payment before it only where its own answers show it
- 635bbb6 Tests of the list fixes now repeat no judged offset, figure or code

Kept, old hash then new:
- c120b2c -> 702de8d A patient who paid more than the charge on EMA's patient side is a credit to check
- 380b1c0 -> 38e7bc1 The patient's credit is said as what the patient side holds, not what the patient paid

## list/amounts: old head d16c386, new head 5fb8d54

Folded into 32682f3 ("List fix amounts, part 1: the first 20 commits folded into one"):
- b4835d1 A denial the payer priced on its own answer is worth that price, in the list and in the item
- 549e9ee The rate audit's priced biopsy is held to the payer's own price too
- 887aed5 A lesion denied on one part of a claim Medicare split is the day's second procedure
- 1592619 EMA's posting of a payer's answer on file is that answer, never work on the denied lesion
- 34c90bc A denial of this year is sized by the payer's own figure of this year, not by an older year's few lines
- 489b484 The trace's test: EMA's posting of a check that also paid the day's visit is still the answer
- a8996ca A denied visit on a thin rate is worth what the plan allowed the same patient's same visit
- 1de8d45 A line EMA closed with a later contractual adjustment is read as closed later, on that day
- 3a25fe3 A PA a Medicare Advantage plan pays 85 percent on every line since a date is paid the plan's PA rate
- 094493b A PA's line at her own level on every code is the owner's question about her rate, not a biller's appeal
- e219e42 A line paid short on a claim the payer priced on its lower schedule is the owner's question beside the claim's review
- e809c34 A clinician's review gives the same share in its title as in its note
- 3aeffc3 The rate tests use visit codes of their own
- d30687d The year and same-visit tests use a payer, codes and a remark of their own
- 9141732 A denial of this year is sized by its own plan's lines of the year, never by another plan's schedule
- dd38d06 A denied visit is sized by the same patient's visit only in the same setting and state
- ad2d0b1 EMA's one row of a reason over the days it posted two answers is those answers, never work
- 8662315 A line EMA closed with a contractual adjustment of its own is dated by it, whatever answer the item rests on
- cb36c05 A one-off moves beside a claim's lower-schedule review only where the schedule shows on it
- 6f63415 The test of a denial its own answer priced uses codes and amounts of its own

Kept, old hash then new:
- debfabe -> b580444 A PA's visits one remittance paid at 85 percent stay short until the plan shows it kept paying so
- d9a81c5 -> 1fdf43c A visit's modifier question the payer priced on its answer is worth that price in the list too
- d16c386 -> 5fb8d54 The reversed-share rule's test: a later answer's own contractual adjustment is no person taking the share off
