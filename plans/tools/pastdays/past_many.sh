#!/bin/bash
# past_many.sh TREE OUTTAG NAME:T [NAME:T …]: past days, one after the other, with one tree only; each scored on both halves, its closed items kept in a file, and its world deleted (counts only)
P=${RW_PRIV:-/root/rw-priv}; TREE=$1; TAG=$2; shift 2; O=$P/o0101      # (TAG must be "new": past_eval2.py looks for it)
cd "$P"
for X in "$@"; do
  N=${X%%:*}; T=${X#*:}; D="$P/p_${N:?}"
  echo "$(date -u +%H:%M:%S) $N $T build and run"; rm -rf "$P/p_${N:?}"
  python3 -B tools/past.py "$TREE" $P/m_u7 "$D" "$T" > $O/pm_$N.log 2>&1; echo "EXIT $?"; grep -ci "traceback\|no step failed\|error" $O/pm_$N.log
  for h in train test; do
    python3 -B tools/past_eval.py "$D" $P/m_u7 "$T" $O/pf_${N}_${TAG}_$h.json $h > $O/pf_${N}_${TAG}_$h.txt 2>&1
    python3 -B tools/past_eval2.py $P/m_u7 $O/pf2_${N}_$h.json $O/pf_${N}_${TAG}_$h.json > $O/pf2_${N}_$h.txt 2>&1
    echo "$h"; tail -3 $O/pf2_${N}_$h.txt | cut -c1-260
  done
  python3 -B tools/closed_list.py "$D" "$T" $O/cl_$N.json
  rm -rf "$P/p_${N:?}"
  echo "$(date -u +%H:%M:%S) $N done"
done
