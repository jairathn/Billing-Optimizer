#!/bin/bash
# wait (at most $2 seconds) for a group's parts, then show failures and the last line of each. usage: groupwait.sh <label> [seconds]
SP=/tmp/claude-0/s/878973820359/scratchpad; L=$1; S=${2:-100}; t=0
while [ $t -lt $S ]; do n=0; for f in $SP/grp_${L}_*.out; do grep -q '^EXIT' "$f" || n=$((n+1)); done; [ $n -eq 0 ] && break; sleep 5; t=$((t+5)); done
for f in $SP/grp_${L}_*.out; do echo "== $(basename $f): $(grep -E '^(FAILED|ERROR)' "$f" | cut -c1-210 | head -40)"; tail -n 2 "$f" | cut -c1-200; done
