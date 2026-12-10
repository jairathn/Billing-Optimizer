#!/bin/bash
# Save the build agents' worktrees beside this script, a checkpoint that apply.sh makes them again from: for each worktree
# below that exists in <folder of the worktrees>, its commits since 0a348cbd as `git format-patch` files, and its work in
# hand (changed files and new files; scratch files, tests/test_scratch_* and *.keep, left out) as uncommitted.diff, in a
# folder of its name here. A worktree with nothing to save keeps its folder as it was.
# usage, from the checkout of claude/serene-rubin-kr4sui: bash plans/progress/money-gaps/wip/save.sh <folder of the worktrees>
# Then: update README.md here and the counts in the progress file's step 2 (what this prints; apply.sh prints the same),
# `git add plans/progress/money-gaps/wip` (by name, never -A), the checks of the progress file's step 2a, commit, push.
set -euo pipefail
WT=${1:?usage: save.sh <folder of the worktrees>}
BASE=0a348cbde803af6ba5895dfbc38ae27afd7ca387
HERE=$(cd "$(dirname "$0")" && pwd)
tmp=
trap 'rm -rf "${tmp:-}"' EXIT   # a run stopped midway leaves no half-made folder here (one moved into place is gone)
for name in g-writeoffs g-short_payments g-takebacks g-holdings g-states g-detection g-denials \
            g2-unanswered g2-unposted g2-unposted_detect g2-unanswered_detect g3-second_audit g3-second_detect; do
  w="$WT/$name"; d="$HERE/$name"
  if [ ! -d "$w" ]; then echo "$name: no worktree, left as it is"; continue; fi
  n=$(git -C "$w" rev-list --count "$BASE"..HEAD)
  tmp=$(mktemp -d "$HERE/.save.XXXXXX")
  if [ "$n" != 0 ]; then git -C "$w" format-patch -q "$BASE"..HEAD -o "$tmp"; fi
  {
    git -C "$w" diff --binary HEAD -- . ':(exclude)tests/test_scratch_*' ':(exclude)*.keep'
    git -C "$w" ls-files -z --others --exclude-standard -- . ':(exclude)tests/test_scratch_*' ':(exclude)*.keep' |
      while IFS= read -r -d '' f; do (cd "$w" && git diff --binary --no-index -- /dev/null "$f") || true; done
  } > "$tmp/uncommitted.diff"
  [ -s "$tmp/uncommitted.diff" ] || rm "$tmp/uncommitted.diff"
  if [ -z "$(ls -A "$tmp")" ]; then rmdir "$tmp"; echo "$name: nothing to save, its folder left as it was"; continue; fi
  rm -rf "${d:?}"; mv "$tmp" "$d"
  h=0; [ -f "$d/uncommitted.diff" ] && h=$(grep -c '^diff --git' "$d/uncommitted.diff")
  echo "$name: $n commits, $h files in hand"
done
