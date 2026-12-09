"""Private probe: how many Work now denials pass each step of states._paid_elsewhere, on a copy. Aggregate counts only.

usage: python3 -I -B paid_elsewhere_stages.py TREE WORLD.sqlite (the copy's analysis day is 2026-11-24)"""
import inspect, sqlite3, sys, textwrap
REPO, DB = sys.argv[1:3]
sys.path.insert(0, REPO)
from remitwatch import states as S
from remitwatch.detect import OWNER_WORK_SIGNALS
src = textwrap.dedent(inspect.getsource(S._paid_elsewhere))
STAGES = {}
def mark(name, n):
    STAGES[name] = n
reps = [
    ("    if not cand or not all(_table(conn, t) for t in (\"transactions\", \"claims\", \"lines\")):",
     "    _mark('1 items with an EMA insurance posting under a check, on their own one line', len(cand))\n    if not cand or not all(_table(conn, t) for t in (\"transactions\", \"claims\", \"lines\")):"),
    ("    keys = {k for v in nets.values() for k in v}",
     "    keys = {k for v in nets.values() for k in v}\n    _mark('2 items whose checks still net to money on the line', sum(1 for v in nets.values() if v))\n    _mark('2b distinct checks', len(keys))"),
    ("    if not hits:\n        return out\n    ecols, pcols",
     "    _mark('3 items with a line of the same date and code on another bill on such a check (an 835 on file)', len(hits))\n    if not hits:\n        return out\n    ecols, pcols"),
    ("        if not hits:\n            return out\n    # every answer",
     "        _mark('4 items left after the guard: EMA holds the same service again for the patient', len(hits))\n        if not hits:\n            return out\n    # every answer"),
]
for a, b in reps:
    assert src.count(a) == 1, a[:60]
    src = src.replace(a, b)
ns = dict(vars(S)); ns["_mark"] = mark
exec(compile(src, "pe_stages", "exec"), ns)
conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
rows = [dict(r) for r in conn.execute("""SELECT * FROM findings WHERE COALESCE(stale,0)=0 AND work_state='work_now'
                                         AND category IN ('denial','bundling')""")]
rows = [r for r in rows if r.get("signal") not in OWNER_WORK_SIGNALS]
conn.row_factory = None
t = S._today("2026-11-24")
outcomes = S._outcomes(conn, rows, t)
ema = S._ema(conn, rows, outcomes)
out = ns["_paid_elsewhere"](conn, rows, ema)
print("Work now denials:", len(rows), "| with an unpaid denied service (_paid_elsewhere_item):", sum(1 for r in rows if S._paid_elsewhere_item(r)))
print("one EMA line:", sum(1 for r in rows if S._paid_elsewhere_item(r) and len(ema[r['finding_id']]['lines']) == 1))
for k in sorted(STAGES):
    print(f"  {k}: {STAGES[k]}")
print("  5 items with lines at the end:", sum(1 for v in out.values() if v))
