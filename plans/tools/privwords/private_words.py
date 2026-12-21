"""The docs test's private-words check (tests/test_docs.py test_private_words_stay_out_of_the_repository), the same rule in
one pass: every tracked file, each word between characters that are not letters or digits. Prints file and list line only."""
import re, subprocess, sys, time
from pathlib import Path
t0 = time.time()
words = [w.strip() for w in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines()]
idx = {}
for i, w in enumerate(words):
    if w and not w.startswith("#"): idx.setdefault(w, i + 1)
files = subprocess.run(["git", "ls-files", "-z"], capture_output=True, text=True).stdout.split("\0")
low = [w.encode() for w in idx]
bad = []; n = 0
for f in files:
    p = Path(f)
    if not f or not p.is_file(): continue
    b = p.read_bytes(); n += 1
    hit = [w for w in idx if w.encode() in b]          # a plain search first: the regular expression only where it can match
    if hit:
        t = b.decode("utf-8", errors="ignore")
        bad += [f"{f}: word on line {idx[w]} of the list" for w in hit if re.search(rf"(?<![A-Za-z0-9]){re.escape(w)}(?![A-Za-z0-9])", t)]
print(f"private words: {len(bad)} hits in {n} files, {len(idx)} words, {time.time()-t0:.1f} s")
for x in bad[:20]: print(x)
sys.exit(1 if bad else 0)
