#!/bin/bash
# Which build branches change the same lines: for each pair of the branches below that have commits since 0a348cbd,
# `git merge-tree` (git 2.38 or newer) merges them in memory, touching no worktree, and prints the pairs that conflict,
# each with the functions (or constants) where the conflicting lines are and their size. Committed work only: save and
# commit what a worktree holds first. Run it before merging (step 4 of the progress file's "Resume here"), from the checkout.
# If git cannot merge a pair at all (an older git, a missing commit), it says so and stops (exit 2): no pair is passed
# over as clean.
# usage: bash plans/progress/money-gaps/wip/conflicts.sh [branch ...]
set -uo pipefail
BASE=0a348cbde803af6ba5895dfbc38ae27afd7ca387
if [ $# -gt 0 ]; then ALL=("$@"); else
  ALL=(g-writeoffs g-short_payments g-takebacks g-holdings g-states g-detection g-denials g2-unanswered g2-unposted
       g2-unposted_detect g2-unanswered_detect g3-second_audit g3-second_detect); fi
B=(); found=0
for b in "${ALL[@]}"; do
  git rev-parse -q --verify "$b^{commit}" >/dev/null || { echo "$b: no such branch"; continue; }
  found=$((found + 1))
  [ "$(git rev-list --count "$BASE".."$b")" != 0 ] && B+=("$b")
done
[ "$found" != 0 ] || { echo "no branch found: run apply.sh first (or name the branches)"; exit 1; }
WHERE='import re, sys
CONST = re.compile(r"([A-Z][A-Z0-9_]+)\s*[:=]")
lines = sys.stdin.read().split("\n"); out = []; enc = "(top)"
for i, l in enumerate(lines):
    m = re.match(r"(?:    )?(?:def|class)\s+(\w+)", l) or CONST.match(l)
    if m: enc = m.group(1)
    if l.startswith("<<<<<<<"):
        j = i
        while j < len(lines) and not lines[j].startswith(">>>>>>>"): j += 1
        where = enc
        if lines[i - 1].startswith("#"):   # a comment block: name the constant it stands above
            nxt = [CONST.match(x).group(1) for x in lines[i:j + 40] if CONST.match(x)]
            if nxt: where = nxt[0] + " and the comment above it"
        out.append("%s [%d lines]" % (where, j - i - 1))
print("; ".join(out))'
n=0
for ((i = 0; i < ${#B[@]}; i++)); do for ((j = i + 1; j < ${#B[@]}; j++)); do
  a=${B[$i]}; b=${B[$j]}
  git merge-tree --write-tree --name-only --no-messages "$a" "$b" >/dev/null 2>&1; rc=$?
  [ "$rc" = 0 ] && continue
  [ "$rc" = 1 ] || { echo "$a x $b: git merge-tree failed (exit $rc): it needs git 2.38 or newer and branches with a common commit"; exit 2; }
  t=$(git merge-tree --write-tree --no-messages "$a" "$b" 2>/dev/null | head -1)
  for f in $(git merge-tree --write-tree --name-only --no-messages "$a" "$b" 2>/dev/null | tail -n +2 | sort -u); do
    echo "$a x $b: $f: $(git show "$t:$f" 2>/dev/null | python3 -I -B -c "$WHERE")"; n=$((n + 1))
  done
done; done
echo "branches with commits: ${#B[@]}; conflicting files in pairs: $n"
