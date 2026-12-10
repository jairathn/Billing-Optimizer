#!/bin/bash
# Recreate the build agents' worktrees from the patches saved beside this script (checkpoint of 10 Dec 2026, 12:40 UTC):
# one worktree per folder, on a branch of the folder's name made at the branch head the builders started from, with the
# folder's commits applied (git am) and its uncommitted work applied but not committed. Folders with no patch yet
# (g-states, g2-unposted_detect, g2-unanswered_detect) get a clean worktree: their builders start there.
# usage, from the checkout of claude/serene-rubin-kr4sui: bash plans/progress/money-gaps/wip/apply.sh <folder for the worktrees>
set -euo pipefail
WT=${1:?usage: apply.sh <folder for the worktrees>}
BASE=0a348cbde803af6ba5895dfbc38ae27afd7ca387
HERE=$(cd "$(dirname "$0")" && pwd)
git cat-file -e "$BASE^{commit}" 2>/dev/null || { echo "commit $BASE is missing: fetch the branch first"; exit 1; }
mkdir -p "$WT"
for name in g-writeoffs g-short_payments g-takebacks g-holdings g-states g-detection g-denials \
            g2-unanswered g2-unposted g2-unposted_detect g2-unanswered_detect g3-second_audit g3-second_detect; do
  d="$WT/$name"
  if [ -e "$d" ]; then echo "$name: $d exists, left as it is"; continue; fi
  if git show-ref --verify --quiet "refs/heads/$name"; then echo "$name: a branch of that name exists, left as it is"; continue; fi
  git worktree add -q -b "$name" "$d" "$BASE"
  if compgen -G "$HERE/$name/*.patch" >/dev/null; then git -C "$d" am -q -3 "$HERE/$name"/*.patch; fi
  if [ -s "$HERE/$name/uncommitted.diff" ]; then git -C "$d" apply "$HERE/$name/uncommitted.diff"; fi
  echo "$name: $(git -C "$d" rev-list --count "$BASE"..HEAD) commits, $(git -C "$d" status --porcelain | wc -l) files changed"
done
