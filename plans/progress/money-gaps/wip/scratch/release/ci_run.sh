#!/bin/bash
# start GitHub's release checks on a commit: usage ci_run.sh <full sha> (the sha must be on the branch or in a bundle already pushed)
set -eu
cd /home/user/Billing-Optimizer
SHA=$(git rev-parse "$1^{commit}"); BR=claude/epic-davinci-imb6tj
(
  flock -w 900 9
  git diff --cached --quiet || { echo "something else is staged:"; git diff --cached --stat | tail -3; exit 1; }
  mkdir -p plans/progress/money-gaps/ci; printf '%s\nstarted %s\n' "$SHA" "$(date -u +%FT%TZ)" > plans/progress/money-gaps/ci/ref.txt
  git add plans/progress/money-gaps/ci/ref.txt .github/workflows/release-checks.yml
  git diff --cached --quiet && { echo "ref.txt names it already"; exit 1; }
  git commit -q -m "GitHub's release checks on ${SHA:0:8}

Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01CEMVgEtRgxAPMTNCdMiAoG"
  git push -q origin "HEAD:$BR" && echo "pushed $(git rev-parse --short HEAD) for ${SHA:0:8}"
) 9>/tmp/rw-autosave.lock
