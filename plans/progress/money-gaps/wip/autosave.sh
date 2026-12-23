#!/bin/bash
# autosave.sh (17 Dec): so that a container change costs at most the step in flight. At start and every INTERVAL seconds (default
# 900): save every worktree (save.sh, save_r2.sh) and the journals of this session's workflows, run the privacy checks
# on what the save adds, and push to the work branch only when every check is clean. When a check is not clean, nothing
# is committed (the save stays in the working tree, unstaged) and the reason goes to $FLAG for the session to read.
# The checks are the ones check_push.sh runs, on the staged lines only:
#   the words scan of the whole branch against main's (new hits: 0); core words, the server's host, the practice's payer
#   names and em dashes in the added lines (0); ids of the store in the added lines (0, but a token main's own files
#   or the work branch already use is public, not an id: "unknown" is in an id list); standalone runs of 7 or more digits (0, but the
#   numbers of this session's scratch path are allowed; digits inside a hash are part of the hash); the judge read's
#   task-file amounts (0); the private words in every tracked file (0: private_words.py) and tests/test_docs.py (passes).
# usage, from the checkout: RW_PRIV=/root/rw-priv RW_MAIN=<main worktree> RW_TASKS=/root/rw-priv/tasks JOURNALS=<the
#   session's subagents/workflows folder> RUNS=<the run ids whose journals to keep> FLAG=<file> ALLOW_DIGITS=<digits> nohup bash plans/progress/money-gaps/wip/autosave.sh
set -u
: "${RW_PRIV:?}"; : "${RW_MAIN:?}"; : "${JOURNALS:?}"; : "${FLAG:?}"
INT=${INTERVAL:-900}; BR=${BRANCH:-claude/epic-davinci-imb6tj}; ALLOW=${ALLOW_DIGITS:-}
HERE=plans/progress/money-gaps/wip
PW=plans/tools/privwords
UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_|CRON_)' | sed 's/^/-u /' | tr '\n' ' ')
LOCK=${LOCK:-/tmp/rw-autosave.lock}
once() {
  bash $HERE/save.sh .claude/worktrees > /dev/null || { echo "save.sh failed"; return 1; }
  bash $HERE/save_r2.sh .claude/worktrees > /dev/null || { echo "save_r2.sh failed"; return 1; }
  mkdir -p $HERE/results/journals
  for r in ${RUNS:-}; do  # only the runs named: the 837 fetch runs carry the private namespace id in their prompts
    # a journal's copy is for reading: a long number an agent invented is masked and an em dash made a hyphen, so that a
    # report's own words never hold up the save of the code (the checks below still read the copy)
    [ -f "$JOURNALS/$r/journal.jsonl" ] && ALLOW="$ALLOW" python3 -I -B -c '
import os, re, sys
allow = set(os.environ.get("ALLOW", "").split())
t = open(sys.argv[1], encoding="utf-8", errors="replace").read()
t = t.replace("\u2014", "-").replace("\\u2014", "-")
t = re.sub(r"(?<![A-Za-z0-9])\d{7,}(?![A-Za-z0-9])", lambda m: m.group() if m.group() in allow else "[number]", t)
open(sys.argv[2], "w", encoding="utf-8").write(t)' "$JOURNALS/$r/journal.jsonl" "$HERE/results/journals/$r.jsonl"
  done
  git add $HERE
  if git diff --cached --quiet; then echo "nothing new"; return 0; fi
  bad=""
  # main's own scan only changes with main or the word lists: kept until one of them moves
  key="$(git -C "$RW_MAIN" rev-parse HEAD) $(cat "$RW_PRIV"/words/*.txt $PW/words_scan.py | sha256sum | cut -c1-16)"
  if [ "$key" != "$(cat "$RW_PRIV/main.json.key" 2>/dev/null)" ] || [ ! -s "$RW_PRIV/main.json" ]; then
    python3 -I -B $PW/words_scan.py "$RW_MAIN" --vocab "$RW_MAIN" --json "$RW_PRIV/main.json" > /dev/null && echo "$key" > "$RW_PRIV/main.json.key" || bad="$bad scan-main"
  fi
  python3 -I -B $PW/words_scan.py . --vocab "$RW_MAIN" --json "$RW_PRIV/branch.json" > /dev/null || bad="$bad scan-branch"
  # (SOFT_OK: the lines of the list of soft words that main's own tests use as made-up codes, 99999 for one)
  [ "$(python3 -I -B $PW/words_compare.py "$RW_PRIV/main.json" "$RW_PRIV/branch.json" | grep '^  ' | grep -v -c -E "^  soft: .*\(list line (${SOFT_OK:-none})\)$")" = 0 ] || bad="$bad new-hits"
  add=$(git diff --cached | grep '^+' | grep -v '^+++')
  # (a line main holds word for word is public already: the saved diffs carry such lines around a change)
  new=$(printf '%s\n' "$add" | grep -i -w -F -f "$RW_PRIV/words/core_scan.txt" | while IFS= read -r l; do
    git -C "$RW_MAIN" grep -q -F -e "$(printf '%s' "$l" | sed 's/^+[-+ ]*//')" || echo new; done | wc -l)
  [ "$new" = 0 ] || bad="$bad core-words"
  [ "$(printf '%s\n' "$add" | grep -i -c -F -f "$RW_PRIV/words/core_extra.txt")" = 0 ] || bad="$bad server-host"
  [ ! -f "$RW_PRIV/words/payer_aliases.txt" ] || [ "$(printf '%s\n' "$add" | grep -i -c -F -f "$RW_PRIV/words/payer_aliases.txt")" = 0 ] || bad="$bad payer-names"
  [ "$(printf '%s\n' "$add" | grep -c "$(printf '\xe2\x80\x94')")" = 0 ] || bad="$bad em-dashes"
  idr=$(git diff --cached | ALLOW="$ALLOW" RW_PRIV="$RW_PRIV" python3 -I -B -c '
import sys, re, glob, os, collections
P = os.environ["RW_PRIV"] + "/words/"; main = sys.argv[1]; allow = set(os.environ.get("ALLOW", "").split())
ids = set()
for f in glob.glob(P + "ids_*.txt"):
    ids |= {w.strip().lower() for w in open(f, encoding="utf-8", errors="ignore") if w.strip()}
public = set()
for root, dirs, files in os.walk(main):
    dirs[:] = [d for d in dirs if d not in (".git", "node_modules", "__pycache__")]
    for f in files:
        try: public |= {t.lower() for t in re.findall(r"[A-Za-z0-9]{5,}", open(os.path.join(root, f), encoding="utf-8", errors="ignore").read())}
        except OSError: pass
import subprocess  # what the work branch already holds is public too: only what the save adds new can leak
public |= {t.lower() for t in re.findall(r"[A-Za-z0-9]{5,}", subprocess.run(["git", "grep", "-h", "-I", "-o", "-E", "[A-Za-z0-9]{5,}", "HEAD"], capture_output=True, text=True, errors="ignore").stdout)}
# a calendar date an invented test writes as eight digits (the day of an 835) is no number of a claim
for f in glob.glob(".claude/worktrees/*/tests/*.py"):
    try: allow |= set(re.findall(r"\b20(?:2[4-7])(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\b", open(f, encoding="utf-8", errors="ignore").read()))
    except OSError: pass
# the insurer map'"'"'s invented practice holds amounts in cents and ids of its own that are long numbers (the comparison with
# the store'"'"'s own ids below reads them all the same)
for f in glob.glob(".claude/worktrees/im-*/tests/*"):
    try: t = open(f, encoding="utf-8", errors="ignore").read()
    except OSError: continue
    allow |= set(re.findall(r"\b\d{7,}\b" if "/imap_" in f else r"\b\d{7,8}\b", t)) if "im" in os.path.basename(f) or "insurer" in f else set()
hit = digits = 0
for line in sys.stdin:
    if not line.startswith("+") or line.startswith("+++"): continue
    for t in re.findall(r"[A-Za-z0-9]{5,}", line[1:]):
        if t.lower() in ids and t.lower() not in public: hit += 1
        if re.fullmatch(r"\d{7,}", t) and t not in allow and t.lower() not in public:
            # (a short commit hash can be digits alone: one that names a commit of this repository is no number of a claim)
            named = subprocess.run(["git", "cat-file", "-t", t], capture_output=True, text=True).stdout.strip()
            digits += named != "commit"
print(hit, digits)' "$RW_MAIN")
  [ "$idr" = "0 0" ] || bad="$bad ids-or-digits($idr)"
  if [ -d "${RW_TASKS:-/nonexistent}" ]; then
    git diff --cached | RW_MAIN="$RW_MAIN" python3 -I -B $PW/taskvals_check.py diff | head -1 | grep -q 'found: 0 distinct' || bad="$bad task-amounts"
  fi
  # the docs test's private-words check takes 5 minutes a run (every word on every file): the same rule in one pass, 7 seconds
  python3 -I -B $PW/private_words.py "$RW_PRIV/words/core_small_ok.txt" > /dev/null || bad="$bad private-words"
  dt=$(env $UNSET timeout 1200 python3 -m pytest -q -p no:cacheprovider tests/test_docs.py --deselect tests/test_docs.py::test_private_words_stay_out_of_the_repository 2>&1 | tail -1)
  case "$dt" in *failed*|*error*) bad="$bad docs-test";; *passed*) ;; *) bad="$bad docs-test";; esac
  if [ -n "$bad" ]; then
    git reset -q
    echo "$(date -u +%FT%TZ) NOT PUSHED:$bad (docs test: $dt)" >> "$FLAG"; echo "blocked:$bad"; return 1
  fi
  git commit -q -m "Release 2's redo: the worktrees and the runs' journals saved ($(date -u +'%d %b %H:%M') UTC) [skip ci]

Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01CEMVgEtRgxAPMTNCdMiAoG" || return 1
  for i in 1 2 3 4; do git push -q origin "HEAD:$BR" && { echo "pushed $(git rev-parse --short HEAD)"; return 0; }; sleep $((i * 10)); done
  echo "$(date -u +%FT%TZ) PUSH FAILED" >> "$FLAG"; return 1
}
while true; do  # a save at once, then one every INTERVAL
  echo "$(date -u +%FT%TZ) $( (flock 9; once) 9>"$LOCK" 2>&1 | tail -1)"
  sleep "$INT"
done
