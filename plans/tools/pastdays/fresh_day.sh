#!/bin/bash
# fresh_day.sh NAME DAY NEW_CHECKOUT OUT_FOLDER: a past day with the live rules first and then the new ones, each scored on both halves (counts only on screen)
set -u
N=$1; T=$2; NEW=$3; O=$4; PRIV=${RW_PRIV:-/root/rw-priv}; MAIN=${RW_MAIN:-/root/rw-main}; WHOLE=${WHOLE:-$PRIV/m_u7}; D=$PRIV/p_$N; here=$(cd "$(dirname "$0")" && pwd)
score() { for h in train test; do python3 -B "$here/past_eval.py" "$D" "$WHOLE" "$T" "$O/pf_${N}_$1_$h.json" $h > "$O/pf_${N}_$1_$h.txt" 2>&1; grep "IN ALL" "$O/pf_${N}_$1_$h.txt"; done; }
python3 -B "$here/past.py" "$MAIN" "$WHOLE" "$D" "$T" 2>&1 | tail -4; echo "EXIT ${PIPESTATUS[0]}"; score old
python3 -B "$here/mark_now.py" "$MAIN" "$D" 2>&1 | tail -1
python3 -B "$here/past_run.py" "$NEW" "$D" "$T" 2>&1 | tail -4; echo "EXIT ${PIPESTATUS[0]}"; score new
