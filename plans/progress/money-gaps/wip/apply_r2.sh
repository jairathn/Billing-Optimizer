#!/bin/bash
# apply_r2.sh (17 Dec): apply.sh for the worktrees save_r2.sh saves (made at 5a4e0ae9, patches in r2/; m-r2 is on
# branch merge/r2). Run it after apply.sh.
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
BASE=5a4e0ae9d89814f2c7e0f776f2405add15153654
# the last fix round (22 Dec): r3-* branches start at this commit of the release tree, which comes with sim-r2's bundle
BASE_R3=65f4d31439cb9fc2d9fb14311382d450a26f8ce1
# the owner's answers of 22 Dec (release 3): q-owner starts at main's own commit, its four builders at commits of q-owner
BASE_Q=6bc83a2b61f1426158f8c30de34516bfe70d7dbd
HERE=$(cd "$(dirname "$0")" && pwd)/r2
git cat-file -e "$BASE^{commit}" 2>/dev/null || { echo "commit $BASE is missing: fetch the branch first"; exit 1; }
mkdir -p "$WT"
for name in g2-unposted_detect g2-unanswered_detect g4-critic5 g4-r1left g5-gaps m-r2 r2-next sim-r2 r2-fast r3-unposted r3-second r3-holdings r3-pages q-owner q-small q-cuts q-short q-second im-0 im-1 im-2 im-4 im-5 im-6 im-7; do
  d="$WT/$name"
  from=$BASE; case "$name" in r3-*) from=$BASE_R3 ;; q-*|im-*) from=$BASE_Q ;; esac
  git cat-file -e "$from^{commit}" 2>/dev/null || { echo "$name: commit $from is missing (sim-r2's bundle brings r3's, a fetch of main q-owner's)"; continue; }
  if [ -e "$d" ]; then echo "$name: $d exists, left as it is"; continue; fi
  if git show-ref --verify --quiet "refs/heads/$name" || { [ "$name" = m-r2 ] && git show-ref --verify --quiet refs/heads/merge/r2; }; then echo "$name: a branch of that name exists, left as it is"; continue; fi
  br=$name; [ "$name" = m-r2 ] && br=merge/r2
  if [ "$name" = r2-next ] || [ "$name" = sim-r2 ] || [ "$name" = r2-fast ] || [[ "$name" = q-* ]] || [[ "$name" = im-* ]]; then     # the trial of the last merge, and the release tree: merges, kept as bundles
    [ -f "$HERE/$name/$name.bundle" ] || { echo "$name: nothing saved yet"; continue; }
    git fetch -q "$HERE/$name/$name.bundle" "refs/heads/$name:refs/heads/$name" && git worktree add -q "$d" "$name"
  elif [ "$name" = m-r2 ] && [ -f "$HERE/m-r2/m-r2.bundle" ]; then
    git fetch -q "$HERE/m-r2/m-r2.bundle" "refs/heads/merge/r2:refs/heads/merge/r2" && git worktree add -q "$d" merge/r2
  else
    git worktree add -q -b "$br" "$d" "$from"
  fi
  ok=1
  if compgen -G "$HERE/$name/*.patch" >/dev/null; then
    git -C "$d" am -q -3 "$HERE/$name"/*.patch || { ok=0; git -C "$d" am --abort >/dev/null 2>&1 || true; }
  fi
  if [ "$ok" = 1 ] && [ -s "$HERE/$name/uncommitted.diff" ]; then
    git -C "$d" apply "$HERE/$name/uncommitted.diff" || ok=0
  fi
  if [ "$ok" = 0 ]; then
    git worktree remove --force "$d"; git branch -q -D "$br"
    echo "$name: a patch did not apply; its worktree and branch were removed."
    echo "Stopped: find the cause, then run apply.sh again"
    exit 1
  fi
  changed=$(git -C "$d" status --porcelain --untracked-files=all | wc -l)
  echo "$name: $(git -C "$d" rev-list --count "$from"..HEAD) commits, $changed files changed"
done
