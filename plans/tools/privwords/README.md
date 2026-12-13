# privwords: the release's private-word scan

The repository is public. Before a release, every tracked file is scanned for the practice's own words, names and ids,
read from the private copy, and tests/test_docs.py runs with REMITWATCH_PRIVATE_WORDS pointing at a list of them. The
lists are private: they live only in a mode-700 folder outside the checkout ($RW_PRIV/words, mode 600 files), never in
git, a log or a message. Every tool here prints counts, paths, line numbers and list line numbers only, never a word
(and never a path that holds one).
Run them with `python3 -I -B`.

1. Build the private world first (`../world/README.md`, "Downloading", about 30 minutes): the store in
   `$RW_PRIV/world/audit/world.sqlite`, EMA's four reports in `$RW_PRIV/world/reports/`.
2. `RW_PRIV=<folder> python3 -I -B words_build.py` writes `$RW_PRIV/words/`:
   - `core.txt`: the practice's payee names, tax id, NPIs, payee ids and address, bank numbers and trading-partner ids,
     the clinicians' and staff's names in their usual spellings, EMA's host and its first label (on 10 Dec: 4,391);
     `core_origin.json` says where each came from.
   - `soft.txt`: last names, cities and zip codes (common words: read its hits by eye).
   - `names.txt`: patients' first and last names (the scan looks for the two side by side).
   - `ids_*.txt`: claim, payer claim, member, check, EMA link, record and A/R numbers.
3. By hand, `$RW_PRIV/words/core_extra.txt`: the live sites' addresses, one a line. The server's host is in the cloud
   environment's allowed hosts (the owner added it on 10 Dec), with its first label, its www form and the addresses it
   resolves to; the Vercel deployment hosts are named by GitHub's commit statuses for main's commits
   (`gh api repos/<owner>/<repo>/commits/<sha>/statuses`). Never write any of them anywhere else. Then
   `cat core.txt core_extra.txt > core_all.txt` in that folder.
4. Scan main and the branch, and compare: `words_scan.py <tree> --vocab <main> --json <out.json>` on each, where
   `<main>` is a worktree of main at 92ec0681 (`git worktree add --detach <folder> 92ec0681`; a local `main` may be an old
   one), then `words_compare.py <main.json> <branch.json>`. The scan reads the files git tracks, every occurrence, and
   their paths (a folder's or a file's name, case ignored, with any separator or none between a name's parts): `git
   add` new files (by name) before scanning the branch. The bar is "new hits: 0". `--vocab` leaves out what main's own
   files use as ordinary vocabulary (a word in five or more of them, a phrase that stands as that phrase in five or
   more, a patient's names side by side in five or more; never a site address) and writes the core list it keeps,
   people's names included, to `core_scan.txt`: the list for the diff scan of HANDOFF's mistake 9. Main's own remaining
   hits are words with another meaning in the code (a county or city name in the CMS tables, a placeholder id, a test's
   invented name). A path that holds a private word is never printed: it shows as "path withheld" with a digest, and
   the JSON keeps it (read it there only to rename the folder or file). On 10 Dec main took 38 s.
5. The docs test's list: `words_small.py` writes `core_small_ok.txt` (the core words that are not people's names, plus
   `core_extra.txt`, less the words in `other_meanings.txt`, if it exists yet). Run
   `tests/test_docs.py::test_private_words_stay_out_of_the_repository` in main's worktree with
   REMITWATCH_PRIVATE_WORDS=$RW_PRIV/words/core_small_ok.txt: each word it finds there is one main already uses with
   another meaning; write it in `other_meanings.txt` (one a line, a tab, then why; three on 10 Dec) and run
   `words_small.py` again, until main passes (285 words on 10 Dec). Then run all of tests/test_docs.py on the branch with
   the same setting (about 4 minutes; 42 passed on 10 Dec). shard.sh unsets REMITWATCH_ variables: run this test on its own.

## The checks before every push (added 11 Dec)

`check_push.sh` runs the checks of the progress file's step 2a in one go, after `git add` (files by name): the scan of
main and the branch and their compare, the core words, the server's host and the practice's payer names in the lines the
branch adds, em dashes, then `ids_check.py` and `taskvals_check.py` (when `RW_TASKS` names the judge read's private task
files), and tests/test_docs.py with the private list. Settings: `RW_PRIV`, `RW_MAIN` (a worktree of main at 92ec0681).
A list it cannot find is printed as SKIPPED, never passed over in silence.
- `words_payers.py <world.sqlite> <main>` builds `$RW_PRIV/words/payer_aliases.txt`: every payer name the practice's data
  holds (835s, 837s, EMA's reports) that no file of main holds (on 11 Dec: 396). Run it after step 2; a name a review
  flags by hand is added to the list (one a line) and kept by later builds.
- `ids_check.py` reads a diff: a capitalized word fewer than five of main's files use is looked up in `names.txt`, and
  every run of five or more letters and digits in `ids_*.txt`; it prints counts and masked shapes only. A store id it
  finds is checked by hand (on 11 Dec every match was a common English word that main's own files use). Long digit runs
  it counts are checked against the practice's data too: on 11 Dec they were commit hashes made only of digits, the
  session's scratch path, invented dates and invented numbers that the data does not hold.
- `taskvals_check.py` looks for the judge read's real amounts (an amount with cents other than .00 that main never
  holds) in a diff or in files. On 11 Dec two list-fix reviews found that builders had copied a few of them, with code
  combinations and day offsets, into early test commits that later commits replaced; the saved list patches held 5 of
  them. Every list branch is folded into clean commits before it is merged, and the saved patches are made again.
  It looks for 1234.56, 1,234.56 and the cents form 123456. On 13 Dec the cents form's eight hits on the branch were all
  line numbers and hashes (a saved patch's hunk headers and index lines, `detect.py 7668-7700`), so the cents form is no
  longer looked for there or beside a letter. Planted values in an amount's places are still found.
