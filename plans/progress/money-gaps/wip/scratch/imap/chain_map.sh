#!/bin/bash
# The four test environments on the map's final tree, one after another; none crosses 05:00 UTC (midnight at the practice).
SP=/tmp/claude-0/s/878973820359/scratchpad; export RW_RUNS=$SP/runs PYTHONDONTWRITEBYTECODE=1 TMPDIR=$SP/shtmp_map
for e in "/root/rw-envs/py312/bin/python py312" "/root/rw-envs/py311/bin/python py311" "/root/rw-envs/pinned/bin/python pinned" "python3 py3"; do
  set -- $e
  while h=$(date -u +%H%M); [ "$h" -ge 0428 ] && [ "$h" -lt 0501 ]; do sleep 20; done
  S=$(cat $SP/map_final.txt); L=$(basename $S)_$2; echo "$2 on $S started $(date -u +%H:%M:%S)"; bash $SP/queue.sh $S $1 $L 4
  echo "$2 ended $(date -u +%H:%M:%S): $(head -1 $SP/runs/$L/summary.txt | cut -c1-300)"
done
echo "all done $(date -u +%H:%M:%S)"
