# world3: measuring a code tree on the private copy as the live server sees the data

Private data never enters git. These tools read a private world (built with `plans/tools/world/README.md`) and print
aggregates only: counts, dollars, finding ids, signals and payer groups.

- `build_world3.py TREE SRC_WORLD DEST_WORLD RAW_DIR`: copies a world and reads every 837 again with the code tree's own
  reader (as the live server does at a new READ_VERSION), from the raw files named by their SHA-256 in RAW_DIR.
- `measure.sh TREE WORLD LEDGER OUT ORIGINAL_WORLD` (with `RW_PRIVATE` set to the private folder holding `gold.json`):
  two server cycles on 2026-11-24 with the owner's code rules (77600 and 96904) applied between them through the app (`apply_api.py`),
  then `gold_check.py` compares the billers' Work now with the original world's and with the reviewers' verdicts. The
  copy is deleted at the end unless `KEEP_COPY=1`.
- `gold.json` (private, from the owner's private package) holds the 1,200 reviewed items by finding id: the verdict
  (W wrong, R real, A amount wrong, U unsure), the corrected amount and the signal.

`apply_api.py` applies both of the owner's codes not pursued from any payer, 77600 (1 Dec) and 96904 (2 Dec), as the owner
applies them live (a fourth argument picks the codes, for example `77600` alone to compare with a measure made before 3 Dec).
