#!/bin/bash
# One fetch agent's Dropbox download state for the claim files (837s), around plans/tools/dlx.py. Private: prints counts and
# opaque ids only. Settings (the fetch scripts pass them on the command line):
#   RW_PRIV          a mode-700 private folder outside the checkout (downloads go to $RW_PRIV/f837/dl)
#   RW_TRANSCRIPTS   this session's transcripts folder, ~/.claude/projects/<project>/<session id> (dlx.py reads the
#                    agents' Dropbox results there)
#   RW_DROPBOX_NS    for build only: the shared folder's namespace prefix mapped to its folder name, as JSON, for example
#                    '{"ns:<id>//": "Trizetto Data/"}'; list_folder's ns_path for any file in that folder shows the id.
#                    Never write the id into the repository.
# usage: f837.sh init K MARKER | f837.sh cycle K | f837.sh build K
set -u
umask 077
: "${RW_PRIV:?set RW_PRIV}" "${RW_TRANSCRIPTS:?set RW_TRANSCRIPTS}"
export RW_TRANSCRIPTS
HERE=$(cd "$(dirname "$0")" && pwd)
# K names the agent's state folder: a number or a word (letters, digits, _), for example 0 to 17 for the slices, master
case "${2:-}" in ''|*[!0-9A-Za-z_]*) echo "usage: f837.sh init K MARKER | f837.sh cycle K | f837.sh build K"; exit 2;; esac
ST=$RW_PRIV/f837/state_$2
mkdir -p "$RW_PRIV/f837/dl" && chmod 700 "$RW_PRIV/f837"
cd "$RW_PRIV/f837" || exit 2
case "$1" in
  init)  python3 -I -B "$HERE/../dlx.py" init "$ST" "$3" ;;
  cycle) python3 -I -B "$HERE/../dlx.py" cycle "$ST" ;;
  build) : "${RW_DROPBOX_NS:?set RW_DROPBOX_NS}"; export RW_DROPBOX_NS
         python3 -I -B "$HERE/../dlx.py" build "$ST" "$RW_PRIV/f837/dl" || exit 1
         # keep the claim files only, and only the done marks of files still on the list
         grep -F 'PROFESSIONAL_Claims' "$ST/work.tsv" > "$ST/work.f"; mv "$ST/work.f" "$ST/work.tsv"
         : > "$ST/done.tmp"; cut -f1 "$ST/work.tsv" | grep -Fxf - "$ST/done" > "$ST/done.tmp" 2>/dev/null; mv "$ST/done.tmp" "$ST/done"
         echo "claim files kept: $(wc -l < "$ST/work.tsv")" ;;
  *) echo "usage: f837.sh init K MARKER | f837.sh cycle K | f837.sh build K"; exit 2 ;;
esac
