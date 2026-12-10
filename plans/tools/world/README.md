# Private-world tools (copied from the 2026-11-24/25 session's scratch folder)

These build and run private copies of the real store. Everything they touch is patient data: run them only in a private
scratch folder (mode 700), with `python3 -I -B`, print aggregates only, never copy their outputs into the repository.
Some scripts (`build_world2.py`, `build_img_ema.py`, `p2_serverless.py`, `three_cycles.sh`, `trace16.py`) still name the
old session's scratch folder in a constant near their top: point it at your own. The others take their paths as
arguments or from the environment: `world_ingest.py` reads RW_PRIV and RW_TREE (below), `cycle_run.py` F5_SRC, P2_DIR and
P2_DB.

What a world is and is not: it is the serverless site's store image (`/RemitWatch-state/store.sqlite.gz`) with EMA's
reports read in, so it holds every 835, export and report the hosts read, and the detection a cycle runs on them. It does
not hold the billers' work: they work on the server, whose store (statuses, calls, faxes, notes) is on the server's disk,
and no route from a Claude session to it or to its backups is set up. Measure only what rests on the files on a world; for
anything that depends on people's actions, ask the owner for a copy of the server's store first.

- `world_ingest.py` (`RW_PRIV=<private folder> RW_TREE=<code tree>`): reads EMA's four reports (A/R and Production, 2025
  and 2026) in `$RW_PRIV/world/reports/` into the store image unzipped as `$RW_PRIV/world/audit/world.sqlite`, with the
  tree's own readers (main's, a worktree at 92ec0681, on 10 Dec), then refreshes the posting ledger. The result is the
  "world" (`world.sqlite` and `world_ema_ledger.sqlite` beside it). How to fetch the five files: "Downloading" below.
- `build_world2.py`: replaces a world's 837 tables with those of a newer Vercel image (the 835 side must be identical).
- `build_img_ema.py <tree>`: Vercel's compact image plus EMA's tables, as the merged code would hold them on Vercel.
- `cycle_run.py`: one server cycle on a world copy (`F5_SRC`=code tree, `P2_DIR`=folder, `P2_DB`=store file name;
  argument: the day, e.g. 2026-11-24): ledger refresh, payer answer times, detection, activity, the refresh after.
- `snap.py <store> <snapshot>` and `three_cycles.sh`: snapshot the findings and compare consecutive cycles item by item
  (release gate 4: a second cycle with no new data changes nothing).
- `p2_serverless.py <tree> <uncompressed image> <day>`: loads an image as Vercel does and runs detection, printing memory.
- `reread_837.py <tree> <store> <folder>`: reads the 837 files again into a world copy, as the release does on each host's
  first cycle: every file the store read before the tree's `x12_837.READ_VERSION`, found by SHA-256 in a folder of files
  named by their SHA-256. The integrator fetched all 5,383 files the 11-24 store read (197 MB) into the private folder
  `$S/tk/f837/raw` with Dropbox's single-use links (read-only), each checked against the store's SHA-256. On a copy of
  the 837 tables (2026-11-27, READ_VERSION 3): 5,383 files read in 117 s, all 158,573 claims updated, every one with a
  patient key; payer's place P 154,132, S 4,393, T 48; the patient is the subscriber on 141,442, a spouse 9,553, a child
  7,450, other 128; 3,087 member ids carry more than one patient; 4,441 claims carry an other payer's loop (what the
  payers before paid: $872,195.11) but `other_left_cents` is empty on all of them; the payer, member id and clinician
  fields the old reader could take from another payer's loop changed on no claim.
- `trace_lib.py`, `trace16.py`: private hand-tracing helpers (keys, codes, dollars, days relative to the service).

The auditor that scores a run is `../claim_audit_a16.py` with the scripts in `../a16/` (see `../README.md`).

## Downloading the store image and EMA's reports (as on 10 Dec 2026)

Everything here is patient data. Keep it in one private folder outside the checkout, `$RW_PRIV`, made with the two
folders the steps below write into, all of them mode 700:

    (umask 077; mkdir -p "${RW_PRIV:?set RW_PRIV first}/world/audit" "$RW_PRIV/world/reports")

Each Bash call starts a new shell: set RW_PRIV in each one. Use absolute paths only: a relative output path lands in the
shell's folder, which may be the checkout. git ignores `*.sqlite`, `*.xlsx`, `*.csv` and `*.gz`, but never rely on that:
add files to git by name, never with `git add -A`.

1. With the Dropbox connector, find the five files' ids (`id:...`): the store image `/RemitWatch-state/store.sqlite.gz`
   (the serverless site's state folder) and EMA's four reports in `/Trizetto Data/Trizetto/AR and Collections Reports
   from EMA` (A/R 2025 and 2026, Production 2025 and 2026).
2. One download_link call for the five, `expiration_in_sec` 900. Each link works once, from a host of its own under
   dl.dropboxusercontent.com, which the environment allows (`*.dl.dropboxusercontent.com`, since 10 Dec).
3. Fetch each with curl reading its link from a config file, never from the command line: write `url = "<link>"` and
   `output = "<absolute path in $RW_PRIV>"` into a mode-600 file in `$RW_PRIV`, run `curl -sS --fail -K <that file>`,
   then delete the file. Never print, log or write a link anywhere else. Write the image into `$RW_PRIV/world/` and
   each report straight into `$RW_PRIV/world/reports/` under its own file name (the readers record it): a link works
   once, so an output path that fails costs a new link.
4. Check each against the content_hash the connector gave for it: `python3 -I -B plans/tools/dbx_hash.py <file> ...`
   prints Dropbox's content hash of each, by its place in the arguments. On 10 Dec the five came to 512 MB and all
   five matched.
5. `gunzip -c <the image> > $RW_PRIV/world/audit/world.sqlite`. `$RW_PRIV/world/reports/` must hold the four reports
   and nothing else (world_ingest.py reads every file there).
6. `RW_PRIV=$RW_PRIV RW_TREE=<a worktree of main at 92ec0681> python3 -I -B plans/tools/world/world_ingest.py`
   (`git worktree add --detach <folder> 92ec0681` makes the tree). That is the world the private word list
   (`../privwords/`) and world3 (`../world3/`) start from. About 30 minutes in all.
