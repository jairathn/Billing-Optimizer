"""Private: the release's privacy scan over a git tree's tracked files, with the lists words_build.py made.
- core.txt and soft.txt: case-sensitive whole words or phrases, matched exactly as tests/test_docs.py's private-word test
  matches them (the test's regex, run only where every alphanumeric piece of the phrase is in the file).
- ids_*.txt: claim, check, member, record and EMA claim numbers, as whole tokens (case ignored); numbers shorter than 7
  digits and date-shaped numbers are counted apart as weak.
- names.txt: patients' first and last names next to each other (FIRST LAST or LAST, FIRST), case ignored.
Each tracked file's path (its folders' and its own name) is scanned the same way, as one line, with case ignored (a
folder's name is often in lower case): a hit there is listed under path_<list> with line 1 (mistake 9 of HANDOFF: a
private name in a folder's name).
Prints counts, and each hit as path:line with its list and the list's line number, never the word itself.
usage: RW_PRIV=<private folder> python3 -I -B words_scan.py TREE [--vocab MAIN_TREE] [--max N] [--json OUT.json]"""
import re, subprocess, sys
TREE = sys.argv[1]
MAX = int(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else 60
import os
W = os.environ["RW_PRIV"] + "/words"
TOK = re.compile(r"[A-Za-z0-9]+")
DATE = re.compile(r"(19|20)\d\d(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])")
def lines_of(name):
    return [l.rstrip("\n") for l in open(f"{W}/{name}", encoding="utf-8")]
phr = {}
for lst in ("core_all.txt", "soft.txt"):
    phr[lst] = [(i + 1, w, TOK.findall(w)) for i, w in enumerate(lines_of(lst)) if w and not w.startswith("#")]
ids = {}
import glob, os
for p in sorted(glob.glob(f"{W}/ids_*.txt")):
    k = os.path.basename(p)[4:-4]
    ids[k] = {w: i + 1 for i, w in enumerate(lines_of(os.path.basename(p))) if w}
names = set()
for l in lines_of("names.txt"):
    a, _, b = l.partition("\t")
    if a and b: names.add((a, b))
# Common words: a list word (or every alphabetic piece of a phrase) that main's own files use in 5 or more files is
# ordinary vocabulary (a placeholder such as "None", a city that names a CMS locality): left out, as the scrubber does.
if "--vocab" in sys.argv:
    VT = sys.argv[sys.argv.index("--vocab") + 1]
    df = {}
    for f in subprocess.run(["git", "-C", VT, "ls-files", "-z"], capture_output=True, check=True).stdout.decode().split("\0"):
        try: d = open(os.path.join(VT, f), "rb").read()
        except (IsADirectoryError, FileNotFoundError): continue
        if b"\0" in d[:8192]: continue
        for t in set(x.lower() for x in TOK.findall(d.decode("utf-8", errors="replace"))): df[t] = df.get(t, 0) + 1
    common = lambda pieces: bool(pieces) and all(p.isalpha() and df.get(p.lower(), 0) >= 5 for p in pieces)
    dropped = {k: sum(1 for e in v if common(e[2])) for k, v in phr.items()}
    phr = {k: [e for e in v if not common(e[2])] for k, v in phr.items()}
    names = {(a, b) for a, b in names if not (df.get(a.lower(), 0) >= 5 and df.get(b.lower(), 0) >= 5)}
    print("common words left out:", dropped)
files = [f for f in subprocess.run(["git", "-C", TREE, "ls-files", "-z"], capture_output=True, check=True).stdout.decode().split("\0") if f]
hits = {}; weak = 0; scanned = 0
RAW = []
def hit(bucket, path, lineno, idx):
    RAW.append((path, lineno, bucket, idx))
    hits.setdefault(bucket, []).append(f"{path}:{lineno} ({bucket} list line {idx})")
def scan(f, text, label=""):
    """Every list's matches in one text: a file's content (label "") or its path (label "path_")."""
    global weak
    toks = set(TOK.findall(text))
    fold = (lambda t: t.lower()) if label else (lambda t: t)   # a path: case ignored
    ftoks = {fold(t) for t in toks}
    for lst, entries in phr.items():
        for idx, w, pieces in entries:
            if pieces and all(fold(t) in ftoks for t in pieces):
                m = re.search(rf"(?<![A-Za-z0-9]){re.escape(w)}(?![A-Za-z0-9])", text, re.I if label else 0)
                if m:
                    hit(label + {"core_all.txt": "core"}.get(lst, lst[:-4]), f, text.count("\n", 0, m.start()) + 1, idx)
    up = {t.upper() for t in toks}
    for k, s in ids.items():
        for t in up & s.keys():
            weak_one = sum(ch.isdigit() for ch in t) < 4 or (t.isdigit() and len(t) < 7) or bool(DATE.fullmatch(t))
            if weak_one: weak += 1; continue
            m = re.search(rf"(?<![A-Za-z0-9]){re.escape(t)}(?![A-Za-z0-9])", text, re.I)
            hit(label + "id_" + k, f, text.count("\n", 0, m.start()) + 1 if m else 0, s[t])
    for n, line in enumerate(text.split("\n"), 1):
        w = [t.upper() for t in re.findall(r"[A-Za-z]+", line)]
        for a, b in zip(w, w[1:]):
            if (a, b) in names or (b, a) in names: hit(label + "patient_name", f, n, 0); break
for f in files:
    scan(f, f, "path_")   # the path itself, binary files' too
    p = os.path.join(TREE, f)
    try: data = open(p, "rb").read()
    except (IsADirectoryError, FileNotFoundError): continue
    if b"\0" in data[:8192]: continue
    scanned += 1
    scan(f, data.decode("utf-8", errors="replace"))
if "--json" in sys.argv:
    import json
    with open(sys.argv[sys.argv.index("--json") + 1], "w") as fh: json.dump(RAW, fh)
print(f"scanned {scanned} tracked text files of {len(files)}, and every path; "
      f"weak id tokens (short or date-shaped) {weak}")
for b in sorted(hits):
    print(f"{b}: {len(hits[b])}")
    for h in hits[b][:MAX]: print("  ", h)
