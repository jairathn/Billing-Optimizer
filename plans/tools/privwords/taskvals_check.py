"""Find the judge read's real amounts (from its private task files, in the folder RW_TASKS) in text, printing counts and masked shapes only.
An amount with cents other than .00 is distinctive; it is looked for as 1234.56, 1,234.56 and, from $10, as cents (123456).
usage: python3 -I -B taskvals_check.py diff  < a diff (only added lines are read)
       python3 -I -B taskvals_check.py files <path>...   (every line of each file)
       python3 -I -B taskvals_check.py list             (how many values it looks for)"""
import glob, os, re, sys

TASKS = os.environ.get('RW_TASKS', '/tmp/rw-tasks') + '/'
vals = set()
for f in glob.glob(TASKS + '*.md'):
    for m in re.finditer(r'\$?(\d{1,3}(?:,\d{3})+|\d+)\.(\d\d)\b', open(f, encoding='utf-8', errors='ignore').read()):
        whole, cents = m.group(1).replace(',', ''), m.group(2)
        if cents == '00':
            continue
        vals.add((int(whole), cents))
# An amount main's own files already hold (a fee schedule's rate, an invented test value) is public and says nothing of
# a claim: only amounts main never holds are looked for.
MAIN = os.environ.get('RW_MAIN', '/nonexistent')
main_text = set()
for root, dirs, files in os.walk(MAIN):
    dirs[:] = [d for d in dirs if d not in ('.git', 'node_modules', '__pycache__')]
    for fn in files:
        try:
            t = open(os.path.join(root, fn), encoding='utf-8', errors='ignore').read()
        except OSError:
            continue
        main_text.update(re.findall(r'\d[\d,]*\.\d\d', t))
        main_text.update(re.findall(r'\d{3,}', t))
def in_main(whole, cents):
    return f'{whole}.{cents}' in main_text or f'{whole:,}.{cents}' in main_text or (whole >= 10 and f'{whole}{cents}' in main_text)
vals = {v for v in vals if not in_main(*v)}
pats = {}
for whole, cents in vals:
    forms = {f'{whole}.{cents}', f'{whole:,}.{cents}'}
    if whole >= 10:
        forms.add(f'{whole}{cents}')
    for s in forms:
        pats[s] = (whole, cents)
rx = re.compile(r'(?<![\d.,])(' + '|'.join(sorted(map(re.escape, pats), key=len, reverse=True)) + r')(?![\d])') if pats else None
# The bare cents form (12345 for $123.45) also matches line numbers and hashes, which cannot hold an amount (13 Dec: all
# eight hits of a branch were these). It is not looked for in a saved patch's own hunk headers and index lines, beside
# a letter (a hash, an id), or as a line reference (detect.py 7668, test.py:7668, lines 7668-7700).
META = re.compile(r'(@@ -\d+(,\d+)? \+\d|index [0-9a-f]{7,}\.\.[0-9a-f]{7,}|diff --git |similarity index )')
LINEREF = re.compile(r'(\.(py|js|md|json|jsonl|sh|html|css|sql|txt)(:|\s|#L)*|\blines?\s+)(\d+[-–])?$')

def bare_not_amount(ln, m):
    if not m.group(1).isdigit():
        return False
    if META.match(ln.lstrip(' +-')):
        return True
    before, after = ln[m.start() - 1:m.start()] if m.start() else '', ln[m.end():m.end() + 1]
    if before.isalpha() or after.isalpha():
        return True
    return bool(LINEREF.search(ln[max(0, m.start() - 30):m.start()]))

def scan(lines, where):
    hits = {}
    for ln in lines:
        for m in rx.finditer(ln):
            if bare_not_amount(ln, m):
                continue
            hits.setdefault(pats[m.group(1)], []).append(where)
    return hits

mode = sys.argv[1] if len(sys.argv) > 1 else 'diff'
if mode == 'list':
    print(f'{len(vals)} distinct amounts with cents in the task files that main never holds')
    sys.exit(0)
total = {}
if mode == 'diff':
    cur = '?'
    for line in sys.stdin:
        if line.startswith('+++ '):
            cur = line[6:].strip()
            continue
        if line.startswith('+') and rx:
            for k, w in scan([line[1:]], cur).items():
                total.setdefault(k, []).extend(w)
else:
    for p in sys.argv[2:]:
        try:
            lines = open(p, encoding='utf-8', errors='ignore').read().splitlines()
        except OSError:
            continue
        for k, w in scan(lines, p).items():
            total.setdefault(k, []).extend(w)
print(f'task-file amounts found: {len(total)} distinct, {sum(len(v) for v in total.values())} times')
for (whole, cents), w in sorted(total.items(), key=lambda kv: -len(kv[1]))[:40]:
    files = sorted(set(os.path.basename(x) for x in w))
    print(f'  {len(str(whole))}-digit dollars .{"*" * 2} x{len(w)} in {len(files)} file(s): {", ".join(files[:4])}')
