#!/bin/bash
# a runnable copy of a worktree's files as they are now (committed or not). usage: snap.sh <tree> <new folder in the scratchpad>
set -e
T=$1; D=/tmp/claude-0/s/878973820359/scratchpad/$2
[ -e "$D/remitwatch" ] && { echo "$D exists already: pick a new name"; exit 1; }
mkdir -p "$D"; cd "$T"
git --no-optional-locks ls-files -z -c -o --exclude-standard | grep -zv '^plans/' | tar --null -T - -cf - --ignore-failed-read | tar -xf - -C "$D"
mkdir -p "$D/plans"; echo "$D: $(find "$D" -type f | wc -l) files"
