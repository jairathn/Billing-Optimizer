#!/bin/bash
# The checks to run before every push of claude/serene-rubin-kr4sui (the progress file's step 2a), on what the commit
# will hold: run it after `git add` (files by name). Prints counts only. Settings: RW_PRIV (the private folder),
# RW_MAIN (a worktree of main at 92ec0681), RW_TASKS (the judge read's private task files, if this session has them).
# usage, from the checkout: RW_PRIV=<folder> RW_MAIN=<main worktree> bash plans/tools/privwords/check_push.sh
set -u
: "${RW_PRIV:?set RW_PRIV}"; : "${RW_MAIN:?set RW_MAIN}"
HERE=$(cd "$(dirname "$0")" && pwd)
UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_)' | sed 's/^/-u /' | tr '\n' ' ')
python3 -I -B "$HERE/words_scan.py" "$RW_MAIN" --vocab "$RW_MAIN" --json "$RW_PRIV/main.json" > /dev/null || echo "SCAN MAIN FAILED"
python3 -I -B "$HERE/words_scan.py" . --vocab "$RW_MAIN" --json "$RW_PRIV/branch.json" > /dev/null || echo "SCAN BRANCH FAILED"
echo "compare: $(python3 -I -B "$HERE/words_compare.py" "$RW_PRIV/main.json" "$RW_PRIV/branch.json" | grep -i 'new hits' | head -2 | tr '\n' ' ')"
echo "core words in added lines: $(git diff --cached origin/main | grep '^+' | grep -i -w -c -F -f "$RW_PRIV/words/core_scan.txt")"
echo "server host in added lines: $(git diff --cached origin/main | grep '^+' | grep -i -c -F -f "$RW_PRIV/words/core_extra.txt")"
if [ -f "$RW_PRIV/words/payer_aliases.txt" ]; then echo "payer names of the practice in added lines: $(git diff --cached origin/main | grep '^+' | grep -i -c -F -f "$RW_PRIV/words/payer_aliases.txt")"; else echo "payer names of the practice: SKIPPED, no payer_aliases.txt (build it with words_payers.py)"; fi
echo "em dashes in added lines: $(git diff --cached origin/main | grep '^+' | grep -c "$(printf '\xe2\x80\x94')")"
echo "ids and names in the lines this commit adds: $(git diff --cached | python3 -I -B "$HERE/ids_check.py" "$RW_MAIN" | head -1)"
if [ -d "${RW_TASKS:-/nonexistent}" ]; then echo "judge read amounts in the branch's added lines: $(git diff --cached origin/main | RW_MAIN="$RW_MAIN" python3 -I -B "$HERE/taskvals_check.py" diff | head -1)"; else echo "judge read amounts: SKIPPED, no task files (RW_TASKS); after 11 Dec the list branches are folded and their saved patches hold none"; fi
echo "docs test: $(env $UNSET REMITWATCH_PRIVATE_WORDS="$RW_PRIV/words/core_small_ok.txt" timeout 1200 python3 -m pytest -q -p no:cacheprovider tests/test_docs.py 2>&1 | tail -1)"
