# The insurer map's pages: rules for every builder

Read first: CLAUDE.md of the repository, then the whole design, /tmp/claude-0/s/878973820359/scratchpad/imap/design.md, then what unit 0
committed (remitwatch/insurer_map.py with the shapes, tests/imap_world.py, tests/imap_answers.json, tests/test_insurer_map_frame.py).
Several units are built at the same time. Each owns its files (design 9.1); nobody edits another unit's files. Where your unit needs
something of another unit that is not there yet, work against unit 0's shapes and ready-made rows, never against a guess.

## Where you work
- Your git worktree is named in your task. Work only there. Never push, never touch another worktree or branch, never `git stash`.
- Start each shell command with `cd <your worktree> &&`. Scratch files go in a folder of your own under
  /tmp/claude-0/s/878973820359/scratchpad (named after your unit). Disk is short: delete your scratch files when done, by their literal path.
- Commit in small steps, only your own files. Each message: plain words, the subject ends with ` [skip ci]`, and the last two lines are
  Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_01CEMVgEtRgxAPMTNCdMiAoG
  Never name an AI model anywhere else.

## Privacy (the repository is public)
- Invented data only, amounts included. Never open /root/rw-priv or any other private folder. No practice, clinician, office, employer or
  plan name that could be real; payers' public names are fine. No claim id, check number, NPI (invented NPIs: 1777777772 and the like in
  tests/), no address of a live site. No em dash anywhere.
- Never put a value read from a file into an exception message or a log line (CLAUDE.md, Privacy).

## How to build
- A failing test first, then the code. Break each rule on purpose once, see its test fail, restore it exactly.
- Plain English on pages and in comments: short sentences, no jargon, comments say why. House style of the neighbouring modules.
- Small and direct: no option nobody asked for, no second way to compute what detection already knows, no abstraction for one caller.
- SQL no newer than SQLite 3.40, no outer table named inside a subquery's ORDER BY.
- Where the design is wrong about the code, check the code, take the smallest honest way, and say so in your report. Where the design is
  open, decide and say what you decided.

## Tests and the machine
- The machine is shared with a release's test runs: prefix every test or long command with `nice -n 15`, run one pytest process at a time,
  only your own files and the neighbours you touch. Example:
  TMPDIR=<your scratch folder> PYTHONDONTWRITEBYTECODE=1 nice -n 15 timeout 900 python3 -m pytest -q -p no:cacheprovider -o addopts="" <file>
- Before you finish, run your own files with /root/rw-envs/py312/bin/python and /root/rw-envs/py311/bin/python too (on 3.11 a test that
  serializes a store image fails or is skipped, nothing else may), tests/test_one_name_one_function.py, and
  /root/rw-envs/lint/bin/python -m pyflakes on your files. Browser checks: Playwright and Chromium are installed (`node`, require('playwright')).
- Say what you ran and what it printed, failures included. Never skip, delete or loosen a test to get green.

## What you return (at most 40 lines)
The commit ids; what a person can now do; decisions you made; what the design had wrong; what is left or uncertain; the tests and results.
