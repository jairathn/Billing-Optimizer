#!/bin/bash
# Save the build agents' worktrees beside this script, a checkpoint that apply.sh makes them again from: for each
# worktree below that exists in <folder of the worktrees>, its commits since 0a348cbd as `git format-patch` files (zero
# commit ids and full blob ids, so a save of the same work gives the same files in any clone), and its work in hand
# (changed files and new files, a rename as a deletion and a new file, as apply.sh counts it; new scratch files,
# tests/test_scratch_* and *.keep, left out, though a change to a tracked file of that name is kept) as
# uncommitted.diff, in a folder of its name here. A worktree with nothing to save keeps its folder as it was. The old
# folder is moved aside as .old.<name> until the new one is in place: a run stopped midway puts it back, and one killed
# outright leaves it there, so the next run stops and says what to do (and `git checkout --
# plans/progress/money-gaps/wip` restores the last commit's).
# usage, from the checkout of claude/serene-rubin-kr4sui: bash plans/progress/money-gaps/wip/save.sh <folder of the worktrees>
# Then: update README.md here and the counts in the progress file's step 2 (what this prints; apply.sh prints the same),
# `git add plans/progress/money-gaps/wip` (by name, never -A), the checks of the progress file's step 2a, commit, push.
set -euo pipefail
WT=${1:?usage: save.sh <folder of the worktrees>}
BASE=0a348cbde803af6ba5895dfbc38ae27afd7ca387
HERE=$(cd "$(dirname "$0")" && pwd)
for o in "$HERE"/.old.*; do
  [ -e "$o" ] || continue
  n=${o##*/.old.}
  echo "save.sh: $o is left from a run that was killed: if $HERE/$n is missing, \`mv $o $HERE/$n\`; else remove $o. Then run again."
  exit 1
done
tmp=; old=; d=
restore() {
  rm -rf "${tmp:-}"
  if [ -n "${old:-}" ] && [ -e "$old" ]; then
    if [ -e "$d" ]; then rm -rf "$old"; else mv "$old" "$d"; fi
  fi
}
trap restore EXIT
trap 'exit 1' INT TERM HUP
SCRATCH=(':(exclude)tests/test_scratch_*' ':(exclude)*.keep')
for name in g-writeoffs g-short_payments g-takebacks g-holdings g-states g-detection g-denials \
            g2-unanswered g2-unposted g3-second_audit g3-second_detect; do  # the two detection groups: save_r2.sh, apply_r2.sh
  w="$WT/$name"; d="$HERE/$name"
  if [ ! -d "$w" ]; then echo "$name: no worktree, left as it is"; continue; fi
  n=$(git -C "$w" rev-list --count "$BASE"..HEAD)
  tmp=$(mktemp -d "$HERE/.save.XXXXXX")
  if [ "$n" != 0 ]; then git -C "$w" format-patch -q --zero-commit --full-index "$BASE"..HEAD -o "$tmp"; fi
  {
    git -C "$w" diff --binary --full-index --no-renames HEAD -- . "${SCRATCH[@]}"
    git -C "$w" diff --binary --full-index --no-renames --diff-filter=a HEAD -- 'tests/test_scratch_*' '*.keep'
    git -C "$w" ls-files -z --others --exclude-standard -- . "${SCRATCH[@]}" |
      while IFS= read -r -d '' f; do (cd "$w" && git diff --binary --full-index --no-index -- /dev/null "$f") || true; done
  } > "$tmp/uncommitted.diff"
  [ -s "$tmp/uncommitted.diff" ] || rm "$tmp/uncommitted.diff"
  if [ -z "$(ls -A "$tmp")" ]; then rmdir "$tmp"; tmp=; echo "$name: nothing to save, its folder left as it was"; continue; fi
  old="$HERE/.old.$name"
  if [ -e "$d" ]; then mv "$d" "$old"; fi
  mv "$tmp" "$d"; tmp=
  rm -rf "${old:?}"; old=
  h=0; [ -f "$d/uncommitted.diff" ] && h=$(grep -c '^diff --git' "$d/uncommitted.diff")
  echo "$name: $n commits, $h files in hand"
done
