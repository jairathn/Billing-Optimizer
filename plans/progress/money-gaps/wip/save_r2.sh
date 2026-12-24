#!/bin/bash
# save_r2.sh (17 Dec): save.sh for release 2's worktrees made at release 1's code 5a4e0ae9 (the two detection groups,
# critic5, release 1's leftovers and the merge worktrees: m-r2 on merge/r2, r2-next, and sim-r2, the release tree), into r2/
# beside this script. A merge worktree is saved as a git bundle (merges cannot be patches) beside its diff and messages as text.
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
BASE=5a4e0ae9d89814f2c7e0f776f2405add15153654
# the last fix round (22 Dec): r3-* branches were made at this commit of the release tree (in sim-r2's bundle), so their
# commits are saved as patches on it
BASE_R3=65f4d31439cb9fc2d9fb14311382d450a26f8ce1
# the owner's answers of 22 Dec (release 3): q-owner starts at main's own commit
BASE_Q=6bc83a2b61f1426158f8c30de34516bfe70d7dbd
BASE_R2=$BASE
HERE=$(cd "$(dirname "$0")" && pwd)/r2; mkdir -p "$HERE"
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
for name in g2-unposted_detect g2-unanswered_detect g4-critic5 g4-r1left g5-gaps m-r2 r2-next sim-r2 r2-fast r3-unposted r3-second r3-holdings r3-pages q-owner q-small q-cuts q-short q-second im-0 im-1 im-2 im-4 im-5 im-6 im-7 nx-locks a-tests rel-b b-rates b-second b-windows b-pages b-refused b-map rel-c c-contracts c-page c-moves c-signs c-center c-rates c-refund c-ask c-docs c-check d-over e-list e-dollar e-steps e-sizes e-noans e-second e-price; do
  w="$WT/$name"; d="$HERE/$name"
  case "$name" in r3-*) BASE=$BASE_R3 ;; q-*|im-*|nx-*|a-tests|rel-b|b-*|rel-c|[cde]-*) BASE=$BASE_Q ;; *) BASE=$BASE_R2 ;; esac
  if [ ! -d "$w" ]; then echo "$name: no worktree, left as it is"; continue; fi
  # q-owner's builders (22 Dec): q-owner takes their commits in as they come, so each is saved as what q-owner lacks
  not=(); from=$BASE
  # (the insurer map's units, im-*: im-0 is the map's own branch, made on q-owner, and takes the other units in the same way)
  case "$name" in
    q-owner) ;;
    q-*|im-0) not=(^q-owner); from=$(git -C "$w" merge-base q-owner HEAD) ;;
    im-*) not=(^q-owner ^im-0); from=$(git -C "$w" merge-base im-0 HEAD) ;;
    nx-*) not=(^q-owner ^im-6); from=$(git -C "$w" merge-base im-6 HEAD) ;;     # (the release after the map: made on its tree, im-6)
    a-tests|rel-b|b-*) not=(^q-owner ^im-6 ^nx-locks); from=$(git -C "$w" merge-base nx-locks HEAD) ;;     # (23 Dec: the rest of the list, made on nx-locks)
    rel-c) not=(^q-owner ^im-6 ^nx-locks ^rel-b); from=$(git -C "$w" merge-base rel-b HEAD) ;;     # (release C, the rest of the insurer map: made on rel-b)
    c-*) not=(^q-owner ^im-6 ^nx-locks ^rel-b ^rel-c); from=$(git -C "$w" merge-base rel-c HEAD) ;;     # (its builders: made on rel-c)
    d-*|e-*) not=(^q-owner ^im-6 ^nx-locks ^rel-b ^rel-c); from=$(git -C "$w" merge-base rel-c HEAD) ;;     # (24 Dec: overpayments off the billers' list, d-over, and the list read again, e-list: made on rel-c)
  esac
  n=$(git -C "$w" rev-list --count "$BASE"..HEAD "${not[@]}")
  tmp=$(mktemp -d "$HERE/.save.XXXXXX")
  if [ "$name" = m-r2 ] || [ "$name" = r2-next ] || [ "$name" = sim-r2 ] || [ "$name" = r2-fast ] || [[ "$name" = q-* ]] || [[ "$name" = im-* ]] || [[ "$name" = nx-* ]] || [[ "$name" = a-tests ]] || [[ "$name" = rel-b ]] || [[ "$name" = b-* ]] || [[ "$name" = rel-c ]] || [[ "$name" = [cde]-* ]]; then
    # merge commits do not survive format-patch: keep the branch as a bundle, with its whole diff and its messages as text
    # (what the privacy checks read; the merged branches' own commits are saved in their own folders)
    if [ "$n" != 0 ]; then
      git -C "$w" bundle create -q "$tmp/$name.bundle" "$BASE".."$(git -C "$w" symbolic-ref --short HEAD)" "${not[@]}"
      # git packs the same commits a little differently each time: a branch that has not moved keeps the bundle it had, so
      # that a save with nothing new changes no file (a bundle's first lines name its base and its tip)
      if [ -f "$d/$name.bundle" ] && cmp -s <(sed '/^$/q' "$d/$name.bundle") <(sed '/^$/q' "$tmp/$name.bundle"); then
        cp -p "$d/$name.bundle" "$tmp/$name.bundle"
      fi
      git -C "$w" diff --full-index "$from" HEAD > "$tmp/tree.diff"
      git -C "$w" log --format='%H %P%n%B' "$BASE"..HEAD "${not[@]}" | cut -c1-400 > "$tmp/log.txt"
    fi
  elif [ "$n" != 0 ]; then git -C "$w" format-patch -q --zero-commit --full-index "$BASE"..HEAD -o "$tmp"; fi
  # git repeats the enclosing function's line after a change's "@@ ... @@": main's own words at a new path, which held the
  # saves up on 22 Dec. The line is only for reading, so it is left out
  sed -i -E 's/^(@@ -[0-9,]+ \+[0-9,]+ @@).*/\1/' "$tmp"/*.patch 2> /dev/null || true
  if [ -f "$tmp/tree.diff" ]; then sed -i -E 's/^(@@ -[0-9,]+ \+[0-9,]+ @@).*/\1/' "$tmp/tree.diff"; fi
  {
    git -C "$w" diff --binary --full-index --no-renames HEAD -- . "${SCRATCH[@]}"
    git -C "$w" diff --binary --full-index --no-renames --diff-filter=a HEAD -- 'tests/test_scratch_*' '*.keep'
    git -C "$w" ls-files -z --others --exclude-standard -- . "${SCRATCH[@]}" |
      while IFS= read -r -d '' f; do (cd "$w" && git diff --binary --full-index --no-index -- /dev/null "$f") || true; done
  } > "$tmp/uncommitted.diff"
  sed -i -E 's/^(@@ -[0-9,]+ \+[0-9,]+ @@).*/\1/' "$tmp/uncommitted.diff"
  [ -s "$tmp/uncommitted.diff" ] || rm "$tmp/uncommitted.diff"
  if [ -z "$(ls -A "$tmp")" ]; then rmdir "$tmp"; tmp=; echo "$name: nothing to save, its folder left as it was"; continue; fi
  old="$HERE/.old.$name"
  if [ -e "$d" ]; then mv "$d" "$old"; fi
  mv "$tmp" "$d"; tmp=
  rm -rf "${old:?}"; old=
  h=0; [ -f "$d/uncommitted.diff" ] && h=$(grep -c '^diff --git' "$d/uncommitted.diff")
  echo "$name: $n commits, $h files in hand"
done
