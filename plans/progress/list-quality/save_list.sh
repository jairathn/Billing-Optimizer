#!/bin/bash
# Save the list-fix worktrees (made at f6f2d07, the merged head of 11 Dec 08:00): .claude/worktrees/l-unposted, l-states,
# l-story, l-amounts, l-patient (the judge read's fixes, branches list/<name>) and l-prows (the answer to the Work rows
# fix's review, branch list/prows); and the two step-5 worktrees, s5-sp (branch s5/short_payments) and s5-dw (branch
# s5/denials_writeoffs), made at dafa564 (the merge branch's head when they were made; merged into the work branch with
# it at 6e86766). Each is saved beside this script, in l-<name>/ or s5-sp/ and s5-dw/: its commits as `git format-patch
# --zero-commit --full-index` files, and its work in hand (staged or not, new files included; scratch tests
# tests/test_scratch_* and *.keep left out) as uncommitted.diff.
# To make one again, from the checkout: git worktree add -b list/<name> .claude/worktrees/l-<name> f6f2d07 (or
# git worktree add -b s5/<stream> .claude/worktrees/s5-<sp|dw> dafa564); then in it: git am <saved folder>/0*.patch
# (a folder with no patches has none to apply) and, if there is one, git apply <saved folder>/uncommitted.diff.
# The merge worktree too, .claude/worktrees/m-merge (branch merge/money-gaps), its commits since a23f74da (the merge
# branch's head merged into the work branch at 6e86766), in m-merge/: make it again with git worktree add -b
# merge/money-gaps .claude/worktrees/m-merge a23f74da, then git am of m-merge/0*.patch (13 Dec on).
# The panel test's wait, .claude/worktrees/l-panelwait (branch list/panelwait, made at main 92ec0681, 14 Dec), in
# l-panelwait/: make it again with git worktree add -b list/panelwait .claude/worktrees/l-panelwait 92ec0681, then git am.
# The merge round's chain of fixes left out of release 1 (14 Dec), .claude/worktrees/r20-chain (branch r20/chain, on the
# merge branch's 6e7f3d5a), in r20-chain/: make it again with git worktree add -b r20/chain .claude/worktrees/r20-chain
# 6e7f3d5a, then git am. m-merge/ then holds the merge branch without that chain.
# Release 1's last fix round (14 Dec), three worktrees made at 026f91a8 (merge/money-gaps after the CO-147 fix):
# .claude/worktrees/f-unposted, f-states, f-amounts (branches fix/r1-unposted, fix/r1-states, fix/r1-amounts), in
# f-unposted/, f-states/, f-amounts/: make each again with git worktree add -b fix/r1-<name> .claude/worktrees/f-<name>
# 026f91a8, then git am.
# The files 0001-0003 directly in plans/progress/list-quality/ are the Work rows fix's own patches, already merged at
# f6f2d07: never apply them.
# usage, from the checkout of claude/serene-rubin-kr4sui: bash plans/progress/list-quality/save_list.sh <folder of the worktrees>
set -eu
WT=${1:?usage: save_list.sh <folder of the worktrees>}
HERE=$(cd "$(dirname "$0")" && pwd)
BASE=f6f2d07
for name in unposted story states amounts patient prows s5-sp s5-dw m-merge panelwait r20-chain f-unposted f-states f-amounts; do
  case "$name" in
    s5-*) d="$WT/$name"; out="$HERE/$name"; base=dafa564 ;;
    m-merge) d="$WT/$name"; out="$HERE/$name"; base=a23f74da ;;
    panelwait) d="$WT/l-$name"; out="$HERE/l-$name"; base=92ec0681 ;;
    r20-chain) d="$WT/$name"; out="$HERE/$name"; base=6e7f3d5a ;;
    f-*) d="$WT/$name"; out="$HERE/$name"; base=026f91a8 ;;
    *) d="$WT/l-$name"; out="$HERE/l-$name"; base=$BASE ;;
  esac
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
