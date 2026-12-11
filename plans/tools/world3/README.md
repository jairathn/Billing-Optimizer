# world3: measuring a code tree on the private copy as the live server sees the data

Private data never enters git. These tools read a private world (built with `plans/tools/world/README.md`) and print
aggregates only: counts, dollars, finding ids, signals and payer groups.

- `build_world3.py TREE SRC_WORLD DEST_WORLD RAW_DIR`: copies a world and reads every 837 again with the code tree's own
  reader (as the live server does at a new READ_VERSION), from the raw files named by their SHA-256 in RAW_DIR.
- `measure.sh TREE WORLD LEDGER OUT ORIGINAL`: two server cycles on 2026-11-24 with the owner's code rules (77600 and
  96904) applied between them through the app (`apply_api.py`); then `gold_check.py` compares the billers' Work now with
  ORIGINAL's (`gold_out.txt`; the owner's work, the tree's `detect.OWNER_WORK_SIGNALS`, left out of both lists: each run
  writes its tree's list to `OUT/owner_signals.txt`, and the next run reads ORIGINAL's beside it; with the reviewers'
  verdicts too when `RW_PRIVATE` names a folder holding `gold.json`), `../probes/audit_probe.py` runs the weekly
  self-audit (`audit_out.json`: coverage, precision, the gaps by kind) and `../probes/gap_holdings.py` sorts its gap
  lines by what holds them (`gaps_out.json`). The copy is deleted at the end unless `KEEP_COPY=1`. Measure main first,
  with `-` as ORIGINAL (an uncycled world has no Work now to compare) and KEEP_COPY=1; then a branch with main's kept
  copy (`<main's OUT>/world.sqlite`) as ORIGINAL, on the same world. TREE, WORLD, LEDGER and ORIGINAL may be relative.
  OUT must be an absolute path in `$RW_PRIV`, outside any git work tree, and each run needs an OUT of its own:
  `$RW_PRIV/m_main` for main, then `$RW_PRIV/m_head` for the branch with `$RW_PRIV/m_main/world.sqlite` as ORIGINAL (the
  script stops otherwise: a run writes its copy into OUT before it compares). It needs RW_PRIV set, as in
  `RW_PRIV=<folder> bash measure.sh ...`, and refuses an OUT a run has used, unless REUSE_OUT=1, which deletes that
  run's copy and results first. A run that stops midway says at which step, writes it to `OUT/FAILED` and deletes its
  copy (KEEP_COPY=1 keeps it, to look into); a later run refuses an ORIGINAL with FAILED beside it. On 10 Dec main took
  18 minutes (detection 312 s at 1.5 GB) and the self-audit 105 s; delete main's copy once the branch is measured.
- `gold.json` (private, from the owner's private package) holds the 1,200 reviewed items by finding id: the verdict
  (W wrong, R real, A amount wrong, S right to list but its step wrong, U unsure), the corrected amount and the signal.
  A judge read's verdicts can be written in the same form (S comes from it).

`apply_api.py` applies both of the owner's codes not pursued from any payer, 77600 (1 Dec) and 96904 (2 Dec), as the owner
applies them live (a fourth argument picks the codes, for example `77600` alone to compare with a measure made before 3 Dec).

## Every 837, fetched from Dropbox (as on 10 Dec 2026)

`build_world3.py` needs the raw 837s named by their SHA-256. The store image keeps only what it read from them, so they
are fetched again from Dropbox, through the Dropbox connector's single-use links (no token): on 10 Dec, 5,425 claim files
(194 MB) listed in the weekly claim folders under `/Trizetto Data`, plus the files of eight weekly folders of 28 Sept to
20 Nov 2026 that the first listing missed; 5,383 distinct files, every one the store names. The tools print counts and
opaque ids only; no agent ever reads, lists or names a downloaded file.

- `f837.sh` (settings `RW_PRIV`, `RW_TRANSCRIPTS`, and for build `RW_DROPBOX_NS`, at its top) wraps `../dlx.py`: `init K
  MARKER` finds the agent's own transcript by a marker it echoed; `build K` turns the list_folder results in that
  transcript into a work list of claim files (paths with `PROFESSIONAL_Claims`); `cycle K` fetches every download link
  the agent asked for since, checks each file's size and Dropbox content hash, and prints the next ids to ask links for.
- The workflow scripts below take their settings in the Workflow call's args, never edited into the files: `priv`
  (`$RW_PRIV`), `trn` (the session's transcripts folder,
  `/root/.claude/projects/-home-user-Billing-Optimizer/$CLAUDE_CODE_SESSION_ID`: `dlx.py init` looks there, under
  `subagents/`, for the one agent transcript holding the marker the agent echoed, so the listing is done by a workflow
  agent, never by the session itself), `checkout` if the branch's checkout is not /home/user/Billing-Optimizer, and for
  the listing `ns` (the shared folder's namespace id, digits: list_folder's `ns_path` for any file in `/Trizetto Data`
  shows it as `ns:<id>//...`; it is private, so it goes in the args only, never into the repository). Each run of a
  script in one session takes a new `run` number in its args, else a marker is found in two transcripts and `init` stops.
- One listing for everything: `fetch_837_weekly.js` with args `{"paths": ["/Trizetto Data"], "k": "master",
  "fetch": false, "priv": ..., "trn": ..., "ns": ...}` (one agent lists the folder recursively, files only, following
  each cursor, and builds `$RW_PRIV/f837/state_master/work.tsv`, the claim files only). Split it into 18 slices:
  `for k in $(seq 0 17); do mkdir -p -m 700 $RW_PRIV/f837/state_$k; awk -F'\t' -v k=$k -v n=18 '(NR-1)%n==k' $RW_PRIV/f837/state_master/work.tsv > $RW_PRIV/f837/state_$k/work.tsv; done`.
- `fetch_837_files.js` (args `{"n": 18, "priv": ..., "trn": ...}`): one agent per slice, each asking the connector for
  links 100 ids at a time (four calls of 25) and running `cycle` until nothing is pending. On 10 Dec, 18 slices fetched
  5,425 files in about 20 minutes (two agents at a time); one link call was refused for its rate and asked again.
- `fetch_837_weekly.js` with only the settings in its args: one agent lists the weekly folders named in FOLDERS (the
  eight of 28 Sept to 20 Nov 2026 that the first listing of 10 Dec missed), builds their work list and fetches them. Run
  it, or another list of folders in `paths`, when `link_raw.py` says files are missing.
- `link_raw.py` (`RW_PRIV`): hard-links every download into `$RW_PRIV/f837/raw/<sha256>` (the RAW_DIR of
  `build_world3.py`) and says how many of the store's 837 files are on disk (on 10 Dec: all 5,383, none missing).
- Then `build_world3.py <main's tree> $RW_PRIV/world/audit/world.sqlite $RW_PRIV/world/world3.sqlite $RW_PRIV/f837/raw`
  (the world of `../world/README.md`, read again with main's 837 reader): on 10 Dec, READ_VERSION 6, 5,383 files read,
  158,573 claims updated, 41 s. Measure on `$RW_PRIV/world/world3.sqlite` with `$RW_PRIV/world/audit/world_ema_ledger.sqlite`
  as LEDGER.
