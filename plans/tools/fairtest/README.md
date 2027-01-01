# The test on files the rules have never seen (fixed on 31 Dec 2026, before any of them came)

Why: the rules were tuned on the files on hand, so being right about those files proves little. The owner is told two figures on new files, and the goal is 95% for each. This page says how they are
worked out. It was written before the files arrived. Do not change it, or the seed, once they are here.

**Changed once, on 1 Jan 2027, before any of those files came:** the owner lifted the freeze on the rules on 31 Dec, and the past files are the test set now (`plans/tools/pastdays/README.md`). This test
stays as an extra check, on the version that is live when the files come. Nothing else of it was changed.

**What is run.** The released rules exactly as they are on main, on a private copy with the new files. Run the old files too, for the same day, so that only the files differ. No rule is changed until both figures
have been told to the owner, whatever is found on the way. A mistake that would cost staff time or money before then is told to the owner at once.

**Figure 1: how much of the list is right (goal 95% of the rows).** Every row of the billers' list that is new or changed is read by hand against the raw remittances, the claim files and ModMed's reports:
its page, its letter and its card. A row is right when all four hold:
1. the money is still owed, by the insurer the row names;
2. nothing in the files shows that it was already worked and is waiting for its answer;
3. the amount is right (within a dollar, or 2% on larger amounts);
4. the next step is right, and the letter and the card say what the page says.

**Figure 2: how much of the recoverable money the site found (goal 95% of the dollars; the count of services is told beside it).**
- `python3 -B pick.py <checkout of main> <private store with the new files> <private store without them> <day of the run> 20261231 60 <private folder>/picks.json` lists every service that could still bring
  money, from the raw rows alone (its docstring names the kinds, A to H). New means that the store without the new files does not hold the remittance, whatever its date. The seed is 20261231.
- What the site shows (work now, waiting, can't be checked) counts as found.
- Of the rest, read the 20 dearest in full and the 60 random ones: `python3 -B read.py <picks> top | bash mask.sh` and the same with `pick`.
- A miss is a service on no list for which staff could still get a dollar or more from an insurer today. It is no miss when nobody owes it any more, when its answer is not due yet, or when the site already
  says that it cannot see it (the kinds with "waiting" or "unseen" beside them): those are counted and told apart.
- Misses in all = those among the 20, plus the share of misses among the 60 times the services that were not read. Found share = shown / (shown + misses), in dollars and in services.
- 59 random services with no miss, or 93 with one, show that at least 95% of what is left off the lists is rightly left off. With more misses than that, say so and read on.
- G2211 is counted apart: whether to chase it is the owner's question. 77600 and 96904 are left out (the owner's decision).

**What the test cannot see**: calls and portal work that nobody wrote down, the surgery center's and the VA's remittances (none on file), and services never entered in ModMed.

**If a figure is under 95%**: tell the owner what was wrong, fix it with a failing test first, and test again on other new files, never on the same ones.

The scripts open patient data and print counts, dollars, codes and days after the visit. The pick file holds claim numbers. Keep all of it in a private folder.
