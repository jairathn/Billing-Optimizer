#!/bin/bash
# wait until a pushed save holds this commit of sim-r2 (or a later one of the same branch), then start GitHub's checks on it: ci_when_saved.sh <sha>
SP=/tmp/claude-0/s/878973820359/scratchpad
cd /home/user/Billing-Optimizer
SHA=$(git rev-parse "$1^{commit}")
W=${2:-sim-r2}
B=plans/progress/money-gaps/wip/r2/$W/$W.bundle
for i in $(seq 1 100); do
  P=$(grep -o "pushed [0-9a-f]*" $SP/autosave.log | tail -n 1 | cut -d' ' -f2)
  git show "$P:$B" > $SP/ci_wait.bundle 2>/dev/null && H=$(git bundle list-heads $SP/ci_wait.bundle | grep "$W" | cut -d' ' -f1)
  if [ "$H" = "$SHA" ] || git merge-base --is-ancestor "$SHA" "$H" 2>/dev/null; then
    echo "$(date -u +%T) save $P holds ${H:0:8}"; bash $SP/ci_run.sh "$SHA"; exit $?
  fi
  sleep 10
done
echo "gave up at $(date -u +%T): the last save $P holds ${H:0:8}"; tail -n 3 $SP/autosave.log; tail -n 1 $SP/autosave_flag.txt | cut -c1-200
