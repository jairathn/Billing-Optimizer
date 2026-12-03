# Private: two server cycles of a code tree on a copy of a world (with the owner's code rules, 77600 and 96904, applied between them, as
# the owner applies them live; RW_CODES picks the codes, default 77600,96904), then the gold check on the billers' list. Prints aggregates only; the copy is deleted
# unless KEEP_COPY=1.
# usage: RW_PRIVATE=<private folder holding gold.json> bash measure.sh <code tree> <world.sqlite> <ema_ledger.sqlite> \
#        <out dir> <original world.sqlite the reviewers saw>
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
: "${RW_PRIVATE:?set RW_PRIVATE to the private folder that holds gold.json}"
TREE=$1; WORLD=$2; LEDGER=$3; OUT=$4; ORIG=$5
[ -n "$ORIG" ] || { echo "usage: measure.sh TREE WORLD LEDGER OUT ORIGINAL_WORLD"; exit 2; }
mkdir -p "$OUT" && chmod 700 "$OUT" && cd "$OUT"
python3 -I -B - "$WORLD" "$LEDGER" "$OUT" <<'PY'
import sqlite3, sys
for src_path, name in ((sys.argv[1], 'world.sqlite'), (sys.argv[2], 'ema_ledger.sqlite')):
    src = sqlite3.connect('file:' + src_path + '?mode=ro', uri=True); dst = sqlite3.connect(sys.argv[3] + '/' + name)
    src.backup(dst); dst.close(); src.close()
PY
chmod 600 "$OUT"/*.sqlite
F5_SRC=$TREE P2_DIR=$OUT P2_DB=world.sqlite python3 -I -B "$HERE/../world/cycle_run.py" 2026-11-24 > cycle1_out.txt 2> cycle1_err.txt
python3 -I -B "$HERE/apply_api.py" "$TREE" "$OUT/world.sqlite" "$OUT" "${RW_CODES:-77600,96904}" > rule_out.txt 2>&1
F5_SRC=$TREE P2_DIR=$OUT P2_DB=world.sqlite python3 -I -B "$HERE/../world/cycle_run.py" 2026-11-24 > cycle2_out.txt 2> cycle2_err.txt
GOLD_EXCLUDE_AFTER=SECOND_RATE,OLD_FEE_SCHEDULE,CONTRACT_RATE_GAP,MA_BELOW_MEDICARE,MPPR_POLICY,CHARGE_BELOW_RATE,PROVIDER_RATE_GAP,EMA_DENIAL_AS_CONTRACTUAL,FEE_SKIM \
  python3 -I -B "$HERE/gold_check.py" "$ORIG" "$OUT/world.sqlite" 2026-11-24 "$RW_PRIVATE/gold.json" > gold_out.txt
[ "${KEEP_COPY:-0}" = 1 ] || rm -f "$OUT/world.sqlite" "$OUT/ema_ledger.sqlite"
echo "measured $(date -u +%H:%M); results in $OUT/gold_out.txt"
