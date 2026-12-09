"""Private: compare the findings of two measured copies, column by column. Aggregates and finding ids only.

usage: python3 -I -B compare_items.py BASE.sqlite NEW.sqlite [IGNORE_COLS]

Every finding id in either copy; for each column both copies have (minus run-time stamps and IGNORE_COLS, a comma list),
the number of items whose value differs, with up to 5 example finding ids. Columns only one copy has are listed apart,
with how many rows hold a value. Exit code 1 when anything differs.
"""
import sqlite3
import sys
from collections import Counter, defaultdict

BASE, NEW = sys.argv[1], sys.argv[2]
IGNORE = set(filter(None, (sys.argv[3] if len(sys.argv) > 3 else "").split(",")))
# written from the wall clock or the run id, never from the data: they differ between any two runs
STAMPS = {"first_seen", "last_seen", "status_changed_at", "run_id"}


def load(path):
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    cols = [r[1] for r in c.execute("PRAGMA table_info(findings)")]
    rows = {r[0]: dict(zip(cols, r)) for r in c.execute(f"SELECT {', '.join(cols)} FROM findings")}
    c.close()
    return cols, rows


bc, b = load(BASE)
nc, n = load(NEW)
shared = [c for c in bc if c in set(nc) and c not in STAMPS and c not in IGNORE and c != "finding_id"]
only_new = [c for c in nc if c not in set(bc)]
only_base = [c for c in bc if c not in set(nc)]
print(f"items: base {len(b)}, new {len(n)}; only in base {len(set(b) - set(n))}, only in new {len(set(n) - set(b))}")
diff = Counter()
ex = defaultdict(list)
for fid in set(b) & set(n):
    for c in shared:
        if b[fid][c] != n[fid][c]:
            diff[c] += 1
            if len(ex[c]) < 5:
                ex[c].append(fid)
for c, k in diff.most_common():
    print(f"  differs: {c}: {k} items, e.g. {', '.join(ex[c])}")
for c in only_new:
    held = Counter("NULL" if r[c] is None else ("empty" if r[c] == "" else str(r[c])[:40]) for r in n.values())
    print(f"  only in new: {c}: {dict(held.most_common(8))}")
for c in only_base:
    print(f"  only in base: {c}")
bad = bool(diff) or (set(b) != set(n))
print("IDENTICAL apart from the new columns" if not bad else "DIFFERENT")
sys.exit(1 if bad else 0)
