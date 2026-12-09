"""Private: items whose state, rule, amount or presence differ between two copies, in aggregate (signal, category, state
and rule before and after, dollars) plus finding ids. No names, claim ids or dates.  usage: trace_moves.py BASE NEW"""
import collections, sqlite3, sys
cols = "finding_id, signal, category, payer_group, work_state, state_rule, shortfall_cents, COALESCE(stale,0)"
def load(p):
    c = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    return {r[0]: r[1:] for r in c.execute(f"SELECT {cols} FROM findings")}
a, b = load(sys.argv[1]), load(sys.argv[2])
moves = collections.Counter(); dollars = collections.Counter(); ids = collections.defaultdict(list)
for fid in sorted(set(a) | set(b)):
    x, y = a.get(fid), b.get(fid)
    if x == y:
        continue
    if x is None:
        k = ("NEW", y[0], y[1], "-", f"{y[3]}/{y[4]}", "stale" if y[6] else "")
        d = y[5] or 0
    elif y is None:
        k = ("GONE", x[0], x[1], f"{x[3]}/{x[4]}", "-", "")
        d = -(x[5] or 0)
    else:
        k = ("MOVED", x[0], x[1], f"{x[3]}/{x[4]}" + (" stale" if x[6] else ""), f"{y[3]}/{y[4]}" + (" stale" if y[6] else ""),
             "amount" if x[5] != y[5] else "")
        d = (y[5] or 0) - (x[5] or 0)
    moves[k] += 1; dollars[k] += d; ids[k].append(fid)
print(f"items differing: {sum(moves.values())}")
for k, n in moves.most_common(40):
    print(f"{n:5d}  ${dollars[k] / 100:>12,.2f}  {' | '.join(k)}  e.g. {ids[k][0]}")
