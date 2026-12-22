#!/bin/bash
# build the release's tree from a commit of sim-r2: release_tree.sh <sha> ; prints the tree's id. Changes no branch, no checkout.
set -eu
cd /home/user/Billing-Optimizer
SHA=$(git rev-parse "$1^{commit}"); MAIN=$(git rev-parse origin/main)
BASE=5a4e0ae9d89814f2c7e0f776f2405add15153654            # release 1's own code, the one both sides start from
OUT=$(git merge-tree --write-tree --merge-base=$BASE "$MAIN" "$SHA") || { echo "CONFLICT:" >&2; echo "$OUT" | tail -n +2 | head -n 40 >&2; exit 1; }
T=$(echo "$OUT" | head -n 1)
export GIT_INDEX_FILE=/tmp/claude-0/s/878973820359/scratchpad/release.idx
rm -f /tmp/claude-0/s/878973820359/scratchpad/release.idx
git read-tree "$T"
# plans/ is main's own, whole: nothing of the work branch's notes goes there by this road (HANDOFF.md is written by hand, below)
git ls-files -z -- plans .github/workflows/release-checks.yml | git update-index -z --force-remove --stdin      # (the temporary index only)
git read-tree --prefix=plans/ "$MAIN:plans"
if [ "${2:-}" ]; then            # HANDOFF.md as written for the release
  git update-index --add --cacheinfo "100644,$(git hash-object -w "$2"),plans/HANDOFF.md"
fi
git write-tree
rm -f /tmp/claude-0/s/878973820359/scratchpad/release.idx
