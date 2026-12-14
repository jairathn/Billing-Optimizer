"""The ids and names check of the lines a commit adds. A capitalized word that fewer than 5 of main's files use
is flagged and looked up in the store's names (names.txt); every run of 5 or more digits or letters-and-digits is looked
up in the store's ids (ids_*.txt), and runs of 7 or more digits are counted. Prints counts and masked shapes only, never the token.
usage: git diff --cached | python3 -I -B ids_check.py /home/user/rw-main"""
import collections, glob, os, re, sys
main = sys.argv[1]
P = os.environ.get('RW_PRIV', '/root/rw-priv') + '/words/'
names = {w.strip().lower() for w in open(P + 'names.txt', encoding='utf-8', errors='ignore') if w.strip()}
ids = set()
for f in glob.glob(P + 'ids_*.txt'):
    ids |= {w.strip().lower() for w in open(f, encoding='utf-8', errors='ignore') if w.strip()}
use = collections.Counter()
for root, dirs, files in os.walk(main):
    dirs[:] = [d for d in dirs if d not in ('.git', 'node_modules', '__pycache__')]
    for f in files:
        try:
            text = open(os.path.join(root, f), encoding='utf-8', errors='ignore').read()
        except OSError:
            continue
        for w in set(re.findall(r'[A-Za-z][A-Za-z\'-]+', text)):
            use[w] += 1
flag_w, id_hits, digit_runs, lines = collections.Counter(), 0, 0, 0
for line in sys.stdin:
    if not line.startswith('+') or line.startswith('+++'):
        continue
    lines += 1
    body = line[1:]
    for w in re.findall(r'[A-Za-z][A-Za-z\'-]+', body):
        if w[0].isupper() and use[w] < 5 and use[w.lower()] < 5 and use[w.upper()] < 5:
            flag_w[w] += 1
    for t in re.findall(r'[A-Za-z0-9]{5,}', body):
        if t.lower() in ids:
            id_hits += 1
    digit_runs += len(re.findall(r'(?<![\w.])\d{7,}(?![\w.])', body))
in_names = [w for w in flag_w if w.lower() in names]
print(f"added lines {lines}; ids of the store found {id_hits}; 7+ digit runs {digit_runs}; "
      f"rare capitalized words {len(flag_w)}, of them in the store's names {len(in_names)}")
for w in in_names:
    print(f"  in names: {w[0]}{'*' * (len(w) - 1)} ({len(w)} letters) x{flag_w[w]}")
