"""Private: the release's privacy scan over a git tree's tracked files, with the lists words_build.py made.
- core_all.txt and soft.txt: case-sensitive whole words or phrases, matched exactly as tests/test_docs.py's private-word
  test matches them (the test's regex, run only where every alphanumeric piece of the phrase is in the file).
- ids_*.txt: claim, check, member, record and EMA claim numbers, as whole tokens (case ignored); numbers shorter than 7
  digits and date-shaped numbers are counted apart as weak.
- names.txt: patients' first and last names next to each other (FIRST LAST or LAST, FIRST; a name of several parts,
  such as a double last name, part by part), case ignored.
Every occurrence is a hit, so a second one in a file where main has one is a new hit for words_compare.py.
Each tracked file's path (its folders' and its own name) is scanned too, as one line, with case ignored and any
separator, or none, between a phrase's or a name's parts (jane-doe, Jane_Doe, JaneDoe): a hit there is listed under
path_<list> with line 1 (mistake 9 of HANDOFF: a private name in a folder's name).
--vocab MAIN_TREE leaves out what main's own files use as ordinary vocabulary: a single word (letters only) that five
or more of main's files use; a phrase (letters only) that stands as that phrase in five or more; a patient's names
that stand side by side in five or more. The live sites' addresses (core_extra.txt) are never left out. With --vocab
it writes the core list it keeps, people's names included, to $RW_PRIV/words/core_scan.txt (mode 600): the list for
the diff scan of HANDOFF's mistake 9.
In a saved patch of the work branch (SAVED) the unchanged lines git shows around a change are not read again: each is a line
of main's own file or one an earlier patch added, and is read there. Everything else in it is: the message, every line
added or taken out.
Prints counts, and each hit as path:line with its list and the list's line number, never a word. A path that holds a
private word (a path_ hit) is never printed: it shows as "path withheld" with a digest of it; --json keeps it.
usage: RW_PRIV=<private folder> python3 -I -B words_scan.py TREE [--vocab MAIN_TREE] [--max N] [--json OUT.json]"""
import bisect, glob, hashlib, json, os, re, subprocess, sys
TREE = sys.argv[1]
MAX = int(sys.argv[sys.argv.index("--max") + 1]) if "--max" in sys.argv else 60
W = os.environ["RW_PRIV"] + "/words"
os.umask(0o077)
TOK = re.compile(r"[A-Za-z0-9]+")
ALPHA = re.compile(r"[A-Za-z]+")
DATE = re.compile(r"(19|20)\d\d(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])")
L_EDGE, R_EDGE = r"(?<![A-Za-z0-9])", r"(?![A-Za-z0-9])"
BUCKET = {"core_all.txt": "core", "soft.txt": "soft"}


def lines_of(name, missing_ok=False):
    """A list's lines, each stripped as tests/test_docs.py strips them."""
    if missing_ok and not os.path.exists(f"{W}/{name}"):
        return []
    with open(f"{W}/{name}", encoding="utf-8") as fh:
        return [l.strip() for l in fh]


def tracked(tree):
    out = subprocess.run(["git", "-C", tree, "ls-files", "-z"], capture_output=True, check=True).stdout
    return [f for f in out.decode("utf-8", "surrogateescape").split("\0") if f]


def text_of(tree, f):
    """A tracked file's text; None for a binary file or one the work tree does not hold."""
    try:
        with open(os.path.join(tree, f), "rb") as fh:
            data = fh.read()
    except (IsADirectoryError, NotADirectoryError, FileNotFoundError):
        return None
    return None if b"\0" in data[:8192] else data.decode("utf-8", errors="replace")


SAVED = re.compile(r"plans/progress/money-gaps/wip/.*\.(patch|diff)")
HUNK = re.compile(r"@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@")


def without_context(text):
    """A patch's text with its unchanged lines blank (the line numbers stay): only inside a hunk, by the hunk's own counts."""
    out, old, new = [], 0, 0
    for line in text.split("\n"):
        if old > 0 or new > 0:
            if line[:1] in (" ", ""):
                old, new, line = old - 1, new - 1, ""
            elif line[0] == "-":
                old -= 1
            elif line[0] == "+":
                new -= 1
        elif m := HUNK.match(line):
            old, new = (int(m[1]) if m[1] else 1), (int(m[2]) if m[2] else 1)
        out.append(line)
    return "\n".join(out)


def weak_id(t):
    return sum(ch.isdigit() for ch in t) < 4 or (t.isdigit() and len(t) < 7) or bool(DATE.fullmatch(t))


EXTRA = {w for w in lines_of("core_extra.txt", missing_ok=True) if w}
phr = {lst: [(i + 1, w, TOK.findall(w)) for i, w in enumerate(lines_of(lst)) if w and not w.startswith("#")]
       for lst in BUCKET}
ids = {}
for p in sorted(glob.glob(f"{W}/ids_*.txt")):
    k = os.path.basename(p)[4:-4]
    ids[k] = {}
    for i, w in enumerate(lines_of(os.path.basename(p))):
        if w:
            ids[k].setdefault(w.upper(), i + 1)
names = {}   # a patient's names as a run of upper-case parts (first then last, and last then first): names.txt's line
for i, l in enumerate(lines_of("names.txt")):
    a, _, b = l.partition("\t")
    first, last = [t.upper() for t in ALPHA.findall(a)], [t.upper() for t in ALPHA.findall(b)]
    if first and last:
        names.setdefault(tuple(first + last), i + 1)
        names.setdefault(tuple(last + first), i + 1)


def index_names():
    global P2, LENS
    P2 = {s[:2] for s in names}
    LENS = sorted({len(s) for s in names}, reverse=True)


def name_runs(words):
    """Each run of one patient's names in a line's words (upper case), longest first, not overlapping."""
    out, i, n = [], 0, len(words)
    while i < n - 1:
        step = 1
        if (words[i], words[i + 1]) in P2:
            for size in LENS:
                if i + size <= n and tuple(words[i:i + size]) in names:
                    out.append(tuple(words[i:i + size])); step = size
                    break
        i += step
    return out


def line_words(line):
    return [t.upper() for t in ALPHA.findall(line)]


index_names()
common_token = lambda t: False
if "--vocab" in sys.argv:
    VT = sys.argv[sys.argv.index("--vocab") + 1]
    texts = [t for t in (text_of(VT, f) for f in tracked(VT)) if t is not None]
    df, where, seen = {}, {}, {}
    need = {p.lower() for v in phr.values() for _, _, pieces in v if len(pieces) > 1 for p in pieces}
    for n, t in enumerate(texts):
        for x in {x.lower() for x in TOK.findall(t)}:
            df[x] = df.get(x, 0) + 1
            if x in need:
                where.setdefault(x, set()).add(n)
        for s in {s for line in t.split("\n") for s in name_runs(line_words(line))}:
            seen[s] = seen.get(s, 0) + 1
    common_token = lambda t: df.get(t.lower(), 0) >= 5

    def common(w, pieces):
        if w in EXTRA or not pieces or not all(p.isalpha() for p in pieces):
            return False
        if len(pieces) == 1:
            return common_token(pieces[0])
        cands = set.intersection(*(where.get(p.lower(), set()) for p in pieces))
        if len(cands) < 5:
            return False
        rx = re.compile(L_EDGE + re.escape(w) + R_EDGE, re.I)
        return sum(1 for n in cands if rx.search(texts[n])) >= 5
    dropped = {}
    for lst in phr:
        keep = [e for e in phr[lst] if not common(e[1], e[2])]
        dropped[lst] = len(phr[lst]) - len(keep)
        phr[lst] = keep
    before = len(names)
    names = {s: i for s, i in names.items() if seen.get(s, 0) < 5}
    index_names()
    del texts
    print("common words left out:", dropped, "| patients' names left out (side by side in five or more of main's files,"
          " each order counted):", before - len(names))
    with open(f"{W}/core_scan.txt", "w", encoding="utf-8") as fh:
        for _, w, _ in phr["core_all.txt"]:
            fh.write(w + "\n")
    print("core_scan.txt:", len(phr["core_all.txt"]), "entries")


def path_rx(pieces):
    """A phrase in a path: any separator or none between its parts, at least one where the parts joined are a word
    main uses (so a phrase never matches an ordinary word of a path)."""
    sep = "[^A-Za-z0-9]+" if len(pieces) > 1 and common_token("".join(pieces)) else "[^A-Za-z0-9]*"
    return re.compile(L_EDGE + sep.join(map(re.escape, pieces)) + R_EDGE, re.I)


ENTRIES = {lst: [(i, w, pieces, "".join(pieces).lower(), re.compile(L_EDGE + re.escape(w) + R_EDGE), path_rx(pieces))
                 for i, w, pieces in v if pieces] for lst, v in phr.items()}
JOINED = {"".join(s): i for s, i in names.items() if not common_token("".join(s))}   # janedoe in a path
FIRSTS = {s[0] for s in names}
RAW = []   # [path, line, list, list line] for every hit: --json and words_compare.py
weak = 0


def scan_ids(f, text, label):
    global weak
    found = []
    for k, s in ids.items():
        for t in {t.upper() for t in TOK.findall(text)} & s.keys():
            if weak_id(t):
                weak += 1
                continue
            found += [(m.start(), label + "id_" + k, s[t])
                      for m in re.finditer(L_EDGE + re.escape(t) + R_EDGE, text, re.I)]
    return found


def scan_path(f):
    sq = re.sub(r"[^a-z0-9]", "", f.lower())
    for lst, entries in ENTRIES.items():
        for i, w, pieces, joined, crx, prx in entries:
            if joined in sq:
                RAW.extend([f, 1, "path_" + BUCKET[lst], i] for _ in prx.finditer(f))
    RAW.extend([f, 1, b, i] for _, b, i in scan_ids(f, f, "path_"))
    words = line_words(f)
    RAW.extend([f, 1, "path_patient_name", names[s]] for s in name_runs(words))
    RAW.extend([f, 1, "path_patient_name", JOINED[t]] for t in words if t in JOINED)


def scan_text(f, text):
    toks = set(TOK.findall(text))
    found = []
    for lst, entries in ENTRIES.items():
        for i, w, pieces, joined, crx, prx in entries:
            if all(t in toks for t in pieces):
                found += [(m.start(), BUCKET[lst], i) for m in crx.finditer(text)]
    found += scan_ids(f, text, "")
    if found:
        starts = [0] + [m.end() for m in re.finditer("\n", text)]
        RAW.extend([f, bisect.bisect_right(starts, at), b, i] for at, b, i in found)
    if {t.upper() for t in ALPHA.findall(text)} & FIRSTS:
        for n, line in enumerate(text.split("\n"), 1):
            RAW.extend([f, n, "patient_name", names[s]] for s in name_runs(line_words(line)))


files = tracked(TREE)
scanned = 0
for f in files:
    scan_path(f)   # the path itself, binary files' too
    text = text_of(TREE, f)
    if text is not None:
        scanned += 1
        scan_text(f, without_context(text) if SAVED.fullmatch(f) else text)
if "--json" in sys.argv:
    with open(sys.argv[sys.argv.index("--json") + 1], "w") as fh:
        json.dump(RAW, fh)
hidden = {r[0] for r in RAW if r[2].startswith("path_")}


def shown(p):
    if p not in hidden:
        return p
    return "path withheld (%s)" % hashlib.sha256(p.encode("utf-8", "surrogateescape")).hexdigest()[:12]


by = {}
for p, n, b, i in RAW:
    by.setdefault(b, []).append(f"{shown(p)}:{n} ({b} list line {i})")
print(f"scanned {scanned} tracked text files of {len(files)}, and every path; "
      f"weak id tokens (short or date-shaped) {weak}")
for b in sorted(by):
    print(f"{b}: {len(by[b])}")
    for h in by[b][:MAX]:
        print("  ", h)
