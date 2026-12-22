#!/bin/bash
# The whole suite as a queue: P processes take the next test files (the largest first, each big one alone, small ones five
# at a time), so that no processor waits for the slowest shard. usage: queue.sh <tree> <python> <label> [P]
# Results in $RW_RUNS/<label>/: one log a group, summary.txt (counts, ends with DONE) and failures.txt.
TREE=$1; PY=$2; LABEL=$3; P=${4:-4}
OUT=${RW_RUNS:?}/$LABEL; rm -rf "${OUT:?}"; mkdir -p "$OUT"
cd "$TREE" || exit 1
for v in $(env | grep -o -E '^(SRFAX|DROPBOX|TRIZETTO|ANTHROPIC|SMTP|REMITWATCH|MODMED|CRON)_[A-Z_]*' | sort -u); do unset "$v"; done
ls tests/test_*.py tests/review*/test_*.py | xargs wc -l | grep -v ' total$' | sort -nr | awk -v o="$OUT/groups" '
  $1 >= 400 { print $2 > o; next } { g = g (g ? " " : "") $2; if (++n == 5) { print g > o; g = ""; n = 0 } } END { if (g) print g > o }'
one() {  # the group's number, then its files
  i=$1; shift
  timeout 3000 "$PY" -m pytest -q -p no:cacheprovider -o addopts="" -o tmp_path_retention_policy=failed "$@" > "$OUT/g_$i.log" 2>&1
  echo "exit=$?" >> "$OUT/g_$i.log"
}
export -f one; export OUT PY
awk '{print NR, $0}' "$OUT/groups" | xargs -P "$P" -L 1 bash -c 'one "$@"' _
python3 - "$OUT" > "$OUT/summary.txt" <<'PY'
import glob, re, sys, collections
out = sys.argv[1]; n = len(open(out + "/groups").read().splitlines()); c = collections.Counter(); bad = []
logs = glob.glob(out + "/g_*.log")
for p in logs:
    t = open(p, encoding="utf-8", errors="replace").read(); last = [r for r in t.splitlines() if re.search(r"\d+ (passed|failed|error|skipped|deselected)", r)]
    for k, w in re.findall(r"(\d+) (passed|failed|errors?|skipped|xfailed|xpassed)", last[-1] if last else ""): c[w] += int(k)
    e = re.search(r"exit=(\d+)\s*$", t)
    if not e or e.group(1) not in ("0", "5"): bad.append((p.rsplit("/", 1)[1], e.group(1) if e else "none"))
print("groups", len(logs), "of", n, dict(c), "not clean:", bad)
PY
grep -h -E '^(FAILED|ERROR) ' "$OUT"/g_*.log | sort > "$OUT/failures.txt"
echo DONE >> "$OUT/summary.txt"
