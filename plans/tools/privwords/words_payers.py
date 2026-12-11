"""Build $RW_PRIV/words/payer_aliases.txt: the payer names the practice's data holds (the 835s, the 837s and EMA's
reports) that no file of main holds, one a line, for check_push.sh's "payer names of the practice" count. Prints counts
only. usage: RW_PRIV=<folder> python3 -I -B words_payers.py <world.sqlite> <a worktree of main>"""
import os, re, sqlite3, sys

world, main = sys.argv[1], sys.argv[2]
out = os.path.join(os.environ['RW_PRIV'], 'words', 'payer_aliases.txt')
conn = sqlite3.connect(f'file:{world}?mode=ro&immutable=1', uri=True)
cols = [('transactions', 'payer_name'), ('claims', 'payer_name'), ('claims', 'corrected_payer_name'),
        ('claims_837', 'payer_name'), ('claims_837', 'other_payer_name'), ('ema_rows', 'payer'),
        ('ema_line_payments', 'payer'), ('ema_line_reasons', 'payer'), ('ema_checks', 'payer'), ('ema_months', 'payer')]
names = set()
for t, c in cols:
    try:
        for (v,) in conn.execute(f'SELECT DISTINCT {c} FROM {t} WHERE {c} IS NOT NULL'):
            v = ' '.join(str(v).split())
            if len(v) >= 6 and re.search(r'[A-Za-z]{3}', v):
                names.add(v)
    except sqlite3.Error:
        continue
text = []
for root, dirs, files in os.walk(main):
    dirs[:] = [d for d in dirs if d not in ('.git', 'node_modules', '__pycache__')]
    for f in files:
        try:
            text.append(open(os.path.join(root, f), encoding='utf-8', errors='ignore').read().lower())
        except OSError:
            pass
blob = '\n'.join(text)
keep = sorted(n for n in names if n.lower() not in blob)
old = set()
if os.path.exists(out):
    old = {l.strip() for l in open(out, encoding='utf-8', errors='ignore') if l.strip()}
os.makedirs(os.path.dirname(out), exist_ok=True)
with open(out, 'w', encoding='utf-8') as fh:
    fh.write('\n'.join(sorted(set(keep) | old)) + '\n')
os.chmod(out, 0o600)
print(f'payer names in the data {len(names)}; not in main {len(keep)}; kept from the list before {len(old)}; written {len(set(keep) | old)}')
