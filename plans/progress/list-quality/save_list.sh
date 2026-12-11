#!/bin/bash
# Save the list-fix builders' worktrees (l-unposted, l-story, l-states, l-amounts, l-patient, and l-prows, the answer to the row fix's review, made at 074e68c, the merged
# head of 11 Dec 08:00) beside this script: for each, its commits as `git format-patch --zero-commit --full-index` files in
# l-<name>/, and the work in hand as l-<name>/uncommitted.diff (new scratch tests, tests/test_scratch_*, left out).
# To make one again: git worktree add -b list/<name> <folder> 074e68c; then in it: git am <saved folder>/0*.patch and,
# if there is one, git apply <saved folder>/uncommitted.diff.
# usage, from the checkout of claude/serene-rubin-kr4sui: bash plans/progress/list-quality/save_list.sh <folder of the worktrees>
set -eu
WT=${1:?usage: save_list.sh <folder of the worktrees>}
HERE=$(cd "$(dirname "$0")" && pwd)
BASE=074e68c
for name in unposted story states amounts patient prows; do
  d="$WT/l-$name"
  [ -d "$d" ] || continue
  out="$HERE/l-$name"
  n=$(git -C "$d" rev-list --count "$BASE"..HEAD)
  dirty=$(git -C "$d" status --porcelain --untracked-files=no | wc -l)
  if [ "$n" = 0 ] && [ "$dirty" = 0 ]; then echo "l-$name: nothing to save"; continue; fi
  rm -rf "$out.new" && mkdir -p "$out.new"
  if [ "$n" != 0 ]; then git -C "$d" format-patch -q --zero-commit --full-index -o "$out.new" "$BASE"..HEAD; fi
  if [ "$dirty" != 0 ]; then git -C "$d" diff --full-index -- . ':(exclude)tests/test_scratch_*' > "$out.new/uncommitted.diff"; fi
  rm -rf "$out" && mv "$out.new" "$out"
  echo "l-$name: $n commits, $dirty files in hand"
done
