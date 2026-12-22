#!/bin/bash
# release_scan.sh <tree id> <label>: every privacy check on a release tree against origin/main. Counts only.
set -u; export RW_PRIV=/root/rw-priv RW_MAIN=/root/rw-main
SP=/tmp/claude-0/s/878973820359/scratchpad; R=/home/user/Billing-Optimizer; P=/root/rw-priv; M=/root/rw-main; H=$R/plans/tools/privwords
T=$1; L=$2; D=$SP/rt_$L; [ -e "$D" ] && { echo "$D exists"; exit 1; }
mkdir -p "$D"; git -C $R archive $T | tar -x -C "$D"
(cd "$D" && git init -q . && git add -A)        # words_scan.py lists the files with git
cd $R
UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_)' | sed 's/^/-u /' | tr '\n' ' ')
added() { git diff origin/main $T | grep '^+'; }
echo "tree $T: $(git diff --shortstat origin/main $T)"
echo "core words in added lines: $(added | grep -i -w -c -F -f $P/words/core_scan.txt)"
echo "server host in added lines: $(added | grep -i -c -F -f $P/words/core_extra.txt)"
echo "payer names of the practice in added lines: $(added | grep -i -c -F -f $P/words/payer_aliases.txt)"
echo "long dashes in added lines: $(added | grep -c "$(printf '\xe2\x80\x94')")"
echo "real figures main held: $(for f in $(cat $P/tools/rf.txt); do a=$(git grep -h -o -F -- "$f" origin/main 2>/dev/null | wc -l); b=$(git grep -h -o -F -- "$f" $T 2>/dev/null | wc -l); [ $b -gt $a ] && echo more; done | grep -c more) of $(wc -l < $P/tools/rf.txt) beyond main's"
echo "files only the work branch may hold: $(git ls-tree -r --name-only $T | grep "release-checks.yml\|plans/progress/money-gaps/\|plans/progress/list-quality/" | wc -l)"
echo "judge read amounts in added lines: $(git diff origin/main $T | RW_TASKS=$P/tasks RW_MAIN=$M python3 -I -B $H/taskvals_check.py diff | head -1)"
python3 -I -B $H/words_scan.py $M --vocab $M --json $P/rel_main.json > /dev/null || echo "SCAN MAIN FAILED"
python3 -I -B $H/words_scan.py "$D" --vocab $M --json $P/rel_tree.json > /dev/null || echo "SCAN TREE FAILED"
echo "words: $(python3 -I -B $H/words_compare.py $P/rel_main.json $P/rel_tree.json | grep -i 'new hits' | head -2 | tr '\n' ' ')"
echo "ids and names in added lines: $(git diff origin/main $T | RW_PRIV=$P python3 -I -B $H/ids_check.py $M | head -1)"
echo "ids by place: $(git diff --unified=0 origin/main $T | python3 -I -B $P/tools/ids_where.py $M | tail -n 3 | cut -c1-200 | tr '\n' ' ')"
cd "$D" && echo "docs test: $(env $UNSET REMITWATCH_PRIVATE_WORDS=$P/words/core_small_ok.txt timeout 1200 python3 -m pytest -q -p no:cacheprovider tests/test_docs.py 2>&1 | tail -1)"
echo "secrets by shape in added lines: $(cd $R; added | grep -c -E 'sk-ant-|AKIA[0-9A-Z]{16}|-----BEGIN|ghp_[A-Za-z0-9]{20}|xox[bp]-')"
echo done
