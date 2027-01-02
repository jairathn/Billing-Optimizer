# The site as of a past day: three years of files as the test set (2 Jan 2027)

Why: the owner asked for software that finds everything by itself, and the files on hand already hold the answers. For a past day the store is built from the rows that had come by then, the rules run
for that day, and what the insurers paid afterwards says which refused, unanswered or short-paid services should have been on a list. A service that was on none is a miss: read it, turn it into a rule
with a test, and run the day again. No model, and no labels written by hand.

All of it opens patient data. The outputs hold claim numbers: keep them in a private folder (`RW_PRIV`, default `/root/rw-priv`), never in git. What is printed is counts, dollars, codes and ages.
`RW_MAIN` (default `/root/rw-main`) is a checkout the scoring reads the payer names with.

1. `python3 -B past.py <checkout> <private store, whole> <new folder p_YYMM> <day>`: builds the store of that day and runs the checkout's rules on it (5 to 10 minutes, about 1 GB).
2. `python3 -B past_eval.py <p_YYMM> <private store, whole> <day> <private>/pf_YYMM_old_train.json train`, and the same with `test`: every service the insurers paid for after that day, beside what the site
   said of it on the day. The halves are made by claim (sha256 of the claim number).
3. `python3 -B mark_now.py <new checkout> <p_YYMM>` and `python3 -B past_run.py <new checkout> <p_YYMM> <day>`: the new rules on the same day. Score them into `pf_YYMM_new_….json`.
4. `python3 -B past_eval2.py <whole store's folder name> <private>/misses.json <private>/pf_YYMM_old_test.json <private>/pf_YYMM_new_test.json …`: the fairer yardstick, for both versions alike. It leaves out, and
   counts, what nobody could have asked for on that day: not sent yet, no trace in any file, the patient's own part then, an insurer's usual price it raised later by itself, the add-on G2211.
5. `python3 -B mini.py <checkout> <world's folder name> <day> <new folder> bill:<9 characters> …` runs the rules on a few patients alone (5 seconds), and `mini_miss.py` runs them on every miss of a result at
   once: the quickest way to see whether a new rule lists what was missed.

6. `bash past_many.sh <checkout> new <name>:<day> …` does 1, 2 and 4 for many days, one after the other, for one version of the rules, keeps every item the site called finished (`closed_list.py`) and deletes each
   world (1.5 to 8 minutes a day, 1 GB while it runs). Then `miss_all.py [show] <name> …` counts each missed service once over all days, by kind; `miss_kinds.py <name> …` does it day by day; and
   `closed_rate.py [show=<rule>] <name> …` says for every rule that calls a service finished how many of those an insurer paid later.

`mini.py` keeps one A/R row for every year of service and report day beside the patients' own rows: without it the rules that ask for that report's day never fire, and an item reads "work" there and "done" in the whole store.

**What may be read.** Read the misses of the `train` half while the rules are being written, and never give a figure of a half whose misses were read as the proof. The `test` half of a day is read only after its
figures were told. A day's halves share claims with the days near it, so a proof wants a day some months from every day that was read. **By 2 Jan 2027 every month end from 30 Sep 2024 to 31 Oct 2026 has been scored (31 Mar
2026 too), and nearly all of their misses have been sorted or read; `plans/HANDOFF.md` has the table.** So the files on hand hold no day that is still new. They still show whether a change loses something (28 Feb and
30 Apr 2026 are run for every version: 287 of 301 and 568 of 581 with rules 2.32). A new proof needs new files.

**Why the days of 2024 and early 2025 score lower (75 to 85%), and what they can't tell.** ModMed's Production report on file holds visits from January 2025 on, so nothing says who an older visit's second insurer was
unless it answered; J7345 was priced too low by one Medicare contractor for 20 months and corrected by itself (the rules hold no drug prices); and some payments came by checks that never reached the files.

**Flaws of the yardstick, known and left. They count against the site, never for it.**
1. A service an insurer paid twice with no reversal counts as "paid more later".
2. Where a service has a finished item and one that staff wrote off, `past_eval.py` takes the finished one and may call the service missed.
3. A first insurer's refusal that it has answered since with a deductible is counted without the 45 days' wait for the second insurer.
4. An insurer that raises its own price later by itself, for many claims at once, makes misses of services nobody could have called short.
5. A second claim for the same codes that was sent only after the day, and a claim sent to the right insurer only days before it, count as unanswered.
6. A supplement's ordinary payment within 30 days is counted where Medicare had also answered a copy of the claim as a duplicate.
7. A claim paid before by a check that never reached the files, and printed again later with the old payment taken off (CO-B13), counts as paid later.

**What a past day cannot show.** ModMed's report keeps only the newest status and action of a line: a line touched after the day gets the status its postings up to the day give it, and no action. Before
20 Nov 2026 there is no A/R report. So a claim staff were already working shows as open. An insurer that pays after refusing did so for a reason the files may not hold (a call, a portal). And it shows only money that came
later: what an insurer left unexplained and nobody ever corrected has to be found by arithmetic (what the first insurer left, less every payment and every reason given), bill by bill.
