# The site as of a past day: three years of files as the test set (1 Jan 2027)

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

**What may be read.** Read the misses of the `train` half while the rules are being written, and never give a figure of a half whose misses were read as the proof. The `test` half of a day is read only after its
figures were told. A day's halves share claims with the days near it, so a proof wants a day some months from every day that was read. **On 1 Jan 2027, 19:00 UTC, both halves of all six days had been read:
31 Oct and 31 Dec 2025, 31 Mar, 30 Jun, 31 Jul and 30 Sep 2026.** So the proof of the next version needs new days (31 Aug 2025, 28 Feb 2026 and 30 Apr 2026, say), scored for the live and the new rules before
anything of them is read.

**Two flaws of the yardstick, known and left.** (1) A service an insurer paid twice with no reversal counts as "paid more later" (one in December 2025). (2) Where a service has a finished item and one that staff
wrote off, `past_eval.py` takes the finished one and may call the service missed (one in October 2025). Both count against the site, never for it.

**What a past day cannot show.** ModMed's report keeps only the newest status and action of a line: a line touched after the day gets the status its postings up to the day give it, and no action. Before
20 Nov 2026 there is no A/R report. So a claim staff were already working shows as open. An insurer that pays after refusing did so for a reason the files may not hold (a call, a portal).
