#!/bin/bash
# Recreate the build agents' worktrees from the patches saved beside this script (the checkpoint README.md here
# describes): one worktree per folder, on a branch of the folder's name made at the branch head the builders started
# from, with the folder's commits applied (git am) and its uncommitted work applied but not committed. Folders with no
# patch yet get a clean worktree: their builders start there. It prints each worktree's commits and files changed (new
# files counted one by one, as save.sh counts them); the progress file's step 2 gives the counts of the last checkpoint.
# If a patch does not apply, the script removes that worktree and its branch and stops: find the cause, then run it
# again. A worktree or branch that already exists is left as it is and not checked by the run ("left as it is").
# usage, from the checkout of claude/serene-rubin-kr4sui: bash plans/progress/money-gaps/wip/apply.sh <folder for the worktrees>
set -euo pipefail
WT=${1:?usage: apply.sh <folder for the worktrees>}
BASE=0a348cbde803af6ba5895dfbc38ae27afd7ca387
HERE=$(cd "$(dirname "$0")" && pwd)
git cat-file -e "$BASE^{commit}" 2>/dev/null || { echo "commit $BASE is missing: fetch the branch first"; exit 1; }
mkdir -p "$WT"
for name in g-writeoffs g-short_payments g-takebacks g-holdings g-states g-detection g-denials \
            g2-unanswered g2-unposted g3-second_audit g3-second_detect; do  # the two detection groups: save_r2.sh, apply_r2.sh
  d="$WT/$name"
  if [ -e "$d" ]; then echo "$name: $d exists, left as it is"; continue; fi
  if git show-ref --verify --quiet "refs/heads/$name"; then echo "$name: a branch of that name exists, left as it is"; continue; fi
  git worktree add -q -b "$name" "$d" "$BASE"
  ok=1
  if compgen -G "$HERE/$name/*.patch" >/dev/null; then
    git -C "$d" am -q -3 "$HERE/$name"/*.patch || { ok=0; git -C "$d" am --abort >/dev/null 2>&1 || true; }
  fi
  if [ "$ok" = 1 ] && [ -s "$HERE/$name/uncommitted.diff" ]; then
    git -C "$d" apply "$HERE/$name/uncommitted.diff" || ok=0
  fi
  if [ "$ok" = 0 ]; then
    git worktree remove --force "$d"; git branch -q -D "$name"
    echo "$name: a patch did not apply; its worktree and branch were removed."
    echo "Stopped: find the cause, then run apply.sh again"
    exit 1
  fi
  changed=$(git -C "$d" status --porcelain --untracked-files=all | wc -l)
  echo "$name: $(git -C "$d" rev-list --count "$BASE"..HEAD) commits, $changed files changed"
done
