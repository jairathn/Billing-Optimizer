# Private: two server cycles of a code tree on a copy of a world (with the owner's code rules, 77600 and 96904, applied
# between them, as the owner applies them live; RW_CODES picks the codes, default 77600,96904), then the billers' Work now
# compared with the original world's (gold_check.py; its reviewers' part only when $RW_PRIVATE/gold.json exists), the
# weekly self-audit (../probes/audit_probe.py, audit_out.json) and its gap lines by holding (../probes/gap_holdings.py,
# gaps_out.json). Prints aggregates only; the copy is deleted unless KEEP_COPY=1.
# usage: [RW_PRIVATE=<private folder holding gold.json>] [KEEP_COPY=1] bash measure.sh <code tree> <world.sqlite> \
#        <ema_ledger.sqlite> <out dir> <original world.sqlite>
# ORIGINAL is the world whose Work now the measured one is compared with: for a branch, main's measured copy of the same
# world (measure main first with KEEP_COPY=1); for main's own run, "-" (no comparison: an uncycled world has no
# work_state column). Paths may be relative: they are made absolute before the script moves into OUT.
set -e
umask 077
HERE=$(cd "$(dirname "$0")" && pwd)
[ -n "${5:-}" ] || { echo "usage: measure.sh TREE WORLD LEDGER OUT ORIGINAL_WORLD|-"; exit 2; }
abs() { case "$1" in /*) printf '%s\n' "$1" ;; *) printf '%s\n' "$PWD/$1" ;; esac; }
TREE=$(abs "$1"); WORLD=$(abs "$2"); LEDGER=$(abs "$3"); OUT=$(abs "$4"); ORIG=$5
[ "$ORIG" = - ] || ORIG=$(abs "$ORIG")
[ -z "${RW_PRIVATE:-}" ] || RW_PRIVATE=$(abs "$RW_PRIVATE")
for f in "$WORLD" "$LEDGER"; do [ -f "$f" ] || { echo "measure.sh: no such file: $f"; exit 2; }; done
[ -d "$TREE/remitwatch" ] || { echo "measure.sh: not a code tree: $TREE"; exit 2; }
[ "$ORIG" = - ] || [ -f "$ORIG" ] || { echo "measure.sh: no such file: $ORIG"; exit 2; }
for k in $(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_|VERCEL)'); do unset "$k"; done
mkdir -p "$OUT" && chmod 700 "$OUT" && cd "$OUT"
python3 -I -B - "$WORLD" "$LEDGER" "$OUT" <<'PY'
import sqlite3, sys
for src_path, name in ((sys.argv[1], 'world.sqlite'), (sys.argv[2], 'ema_ledger.sqlite')):
    src = sqlite3.connect('file:' + src_path + '?mode=ro', uri=True); dst = sqlite3.connect(sys.argv[3] + '/' + name)
    src.backup(dst); dst.close(); src.close()
PY
chmod 600 "$OUT"/*.sqlite
t0=$(date +%s)
F5_SRC=$TREE P2_DIR=$OUT P2_DB=world.sqlite python3 -I -B "$HERE/../world/cycle_run.py" 2026-11-24 > cycle1_out.txt 2> cycle1_err.txt
python3 -I -B "$HERE/apply_api.py" "$TREE" "$OUT/world.sqlite" "$OUT" "${RW_CODES:-77600,96904}" > rule_out.txt 2>&1
F5_SRC=$TREE P2_DIR=$OUT P2_DB=world.sqlite python3 -I -B "$HERE/../world/cycle_run.py" 2026-11-24 > cycle2_out.txt 2> cycle2_err.txt
t1=$(date +%s)
GOLD=/nonexistent; [ -n "${RW_PRIVATE:-}" ] && GOLD="$RW_PRIVATE/gold.json"
if [ "$ORIG" = - ]; then echo "no ORIGINAL: no list comparison" > gold_out.txt; else
GOLD_EXCLUDE_AFTER=SECOND_RATE,OLD_FEE_SCHEDULE,CONTRACT_RATE_GAP,MA_BELOW_MEDICARE,MPPR_POLICY,CHARGE_BELOW_RATE,PROVIDER_RATE_GAP,EMA_DENIAL_AS_CONTRACTUAL,FEE_SKIM \
  python3 -I -B "$HERE/gold_check.py" "$ORIG" "$OUT/world.sqlite" 2026-11-24 "$GOLD" > gold_out.txt || echo "gold_check failed: gold_out.txt"
fi
python3 -I -B "$HERE/../probes/audit_probe.py" "$TREE" "$OUT/world.sqlite" "$OUT/ema_ledger.sqlite" 2026-11-24 "$OUT/tmp_audit" > audit_out.json 2> audit_err.txt
python3 -I -B "$HERE/../probes/gap_holdings.py" "$TREE" "$OUT/world.sqlite" > gaps_out.json 2> gaps_err.txt
t2=$(date +%s)
[ "${KEEP_COPY:-0}" = 1 ] || rm -f "$OUT/world.sqlite" "$OUT/ema_ledger.sqlite"
echo "measured: cycles $((t1-t0)) s, checks $((t2-t1)) s; results in $OUT (gold_out.txt, audit_out.json, gaps_out.json)"
