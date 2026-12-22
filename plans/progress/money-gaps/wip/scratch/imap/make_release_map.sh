#!/bin/bash
# make the release commit: make_release.sh <tree id> <message file> ; prints the commit. Pushes nothing.
set -eu
cd /home/user/Billing-Optimizer
git fetch -q origin main
P=$(git rev-parse origin/main); [ "$P" = "$(git rev-parse c44a32c5e3ed70a7288f685d4c6bf6b2d7f527e8)" ] || { echo "main has moved to $P: stop"; exit 1; }
T=$1; git cat-file -e "$T^{tree}"
C=$(git commit-tree -S "$T" -p "$P" -F "$2")
[ "$(git rev-parse "$C^{tree}")" = "$T" ] || { echo "tree differs"; exit 1; }
git cat-file commit "$C" | grep -q '^gpgsig' || { echo "not signed"; exit 1; }
git merge-base --is-ancestor "$P" "$C"; [ "$(git rev-list --count "$P..$C")" = 1 ]
echo "$C"
