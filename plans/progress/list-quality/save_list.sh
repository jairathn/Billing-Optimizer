#!/bin/bash
# Save the list-fix worktrees (made at 074e68c, the merged head of 11 Dec 08:00): .claude/worktrees/l-unposted, l-states,
# l-story, l-amounts, l-patient (the judge read's fixes, branches list/<name>) and l-prows (the answer to the Work rows
# fix's review, branch list/prows); and the two step-5 worktrees, s5-sp (branch s5/short_payments) and s5-dw (branch
# s5/denials_writeoffs), made at f18ecc7 (the merge branch's head when they were made; merged into the work branch with
# it at 6600124). Each is saved beside this script, in l-<name>/ or s5-sp/ and s5-dw/: its commits as `git format-patch
# --zero-commit --full-index` files, and its work in hand (staged or not, new files included; scratch tests
# tests/test_scratch_* and *.keep left out) as uncommitted.diff.
# To make one again, from the checkout: git worktree add -b list/<name> .claude/worktrees/l-<name> 074e68c (or
# git worktree add -b s5/<stream> .claude/worktrees/s5-<sp|dw> f18ecc7); then in it: git am <saved folder>/0*.patch
# (a folder with no patches has none to apply) and, if there is one, git apply <saved folder>/uncommitted.diff.
# The files 0001-0003 directly in plans/progress/list-quality/ are the Work rows fix's own patches, already merged at
# 074e68c: never apply them.
# usage, from the checkout of claude/serene-rubin-kr4sui: bash plans/progress/list-quality/save_list.sh <folder of the worktrees>
set -eu
WT=${1:?usage: save_list.sh <folder of the worktrees>}
HERE=$(cd "$(dirname "$0")" && pwd)
BASE=074e68c
for name in unposted story states amounts patient prows s5-sp s5-dw; do
  case "$name" in s5-*) d="$WT/$name"; out="$HERE/$name"; base=f18ecc7 ;; *) d="$WT/l-$name"; out="$HERE/l-$name"; base=$BASE ;; esac
  [ -d "$d" ] || continue
  BASE_SAVED=$BASE; BASE=$base
  n=$(git -C "$d" rev-list --count "$BASE"..HEAD)
  dirty=$(git -C "$d" status --porcelain -- . ':(exclude)tests/test_scratch_*' ':(exclude)*.keep' | wc -l)
  if [ "$n" = 0 ] && [ "$dirty" = 0 ]; then echo "$(basename "$out"): nothing to save"; BASE=$BASE_SAVED; continue; fi
  rm -rf "$out.new" && mkdir -p "$out.new"
  if [ "$n" != 0 ]; then git -C "$d" format-patch -q --zero-commit --full-index -o "$out.new" "$BASE"..HEAD; fi
  if [ "$dirty" != 0 ]; then
    {
      git -C "$d" diff --binary --full-index --no-renames HEAD -- . ':(exclude)tests/test_scratch_*' ':(exclude)*.keep'
      git -C "$d" ls-files -z --others --exclude-standard -- . ':(exclude)tests/test_scratch_*' ':(exclude)*.keep' |
        while IFS= read -r -d '' f; do (cd "$d" && git diff --binary --full-index --no-index -- /dev/null "$f") || true; done
    } > "$out.new/uncommitted.diff"
    [ -s "$out.new/uncommitted.diff" ] || rm "$out.new/uncommitted.diff"
  fi
  rm -rf "$out" && mv "$out.new" "$out"
  echo "$(basename "$out"): $n commits, $dirty files in hand"
  BASE=$BASE_SAVED
done
