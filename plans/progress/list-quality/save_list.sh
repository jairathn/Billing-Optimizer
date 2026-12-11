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
# The step-5 fixes (the earlier review's confirmed findings, s5-sp and s5-dw) are saved the same way, from their own base:
# the merge branch's head f18ecc7 (to make one again: git worktree add -b s5/<stream> <folder> f18ecc7, then git am).
for name in unposted story states amounts patient prows s5-sp s5-dw; do
  case "$name" in s5-*) d="$WT/$name"; out="$HERE/$name"; base=f18ecc7 ;; *) d="$WT/l-$name"; out="$HERE/l-$name"; base=$BASE ;; esac
  [ -d "$d" ] || continue
  BASE_SAVED=$BASE; BASE=$base
  n=$(git -C "$d" rev-list --count "$BASE"..HEAD)
  dirty=$(git -C "$d" status --porcelain --untracked-files=no | wc -l)
  if [ "$n" = 0 ] && [ "$dirty" = 0 ]; then echo "$(basename "$out"): nothing to save"; BASE=$BASE_SAVED; continue; fi
  rm -rf "$out.new" && mkdir -p "$out.new"
  if [ "$n" != 0 ]; then git -C "$d" format-patch -q --zero-commit --full-index -o "$out.new" "$BASE"..HEAD; fi
  if [ "$dirty" != 0 ]; then git -C "$d" diff --full-index -- . ':(exclude)tests/test_scratch_*' > "$out.new/uncommitted.diff"; fi
  rm -rf "$out" && mv "$out.new" "$out"
  echo "$(basename "$out"): $n commits, $dirty files in hand"
  BASE=$BASE_SAVED
done
