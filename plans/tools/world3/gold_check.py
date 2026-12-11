"""Private gold check: compare a measured store's Work now with the original and with the review's verdicts.
Prints finding ids, signals, payer groups, counts and dollars only (no patient data).
usage: python3 -I -B gold_check.py ORIG.sqlite NEW.sqlite [TODAY] [GOLD.json]"""
import json, os, sqlite3, sys, collections
orig, new = sys.argv[1], sys.argv[2]
today = sys.argv[3] if len(sys.argv) > 3 else '2026-11-24'
gold_p = sys.argv[4] if len(sys.argv) > 4 else os.path.join(os.environ.get('RW_PRIVATE', '/nonexistent'), 'gold.json')
gold = json.load(open(gold_p)) if os.path.isfile(gold_p) else {}   # private copy: no gold file, no gold part
Q = ("select finding_id, signal, payer_group, shortfall_cents, coalesce(expected_value_cents, shortfall_cents) from findings "
     "where stale=0 and status in ('open','in_progress','appealed') and (work_state='work_now' or (work_state='waiting' and follow_up_on<=?))")
def load(p):
    c = sqlite3.connect(f'file:{p}?mode=ro', uri=True)
    cols = {r[1] for r in c.execute("pragma table_info(findings)")}
    q = Q
    if "expected_value_cents" not in cols:     # an older store (the 11-24 image): its sort value is the shortfall
        q = q.replace("coalesce(expected_value_cents, shortfall_cents)", "shortfall_cents")
    missing = [col for col in ("work_state", "follow_up_on", "stale") if col not in cols]
    if missing:   # an uncycled world: no Work now to compare (measure.sh takes "-" as ORIGINAL for main's own run)
        sys.exit(f"gold_check: {p.rsplit('/', 1)[-1]} has no {', '.join(missing)} column: compare with a world a cycle ran on")
    return {r[0]: r[1:] for r in c.execute(q, (today,))}, c
a, ca = load(orig); b, cb = load(new)
# The billers' lists leave out the owner's work (detect.OWNER_WORK_SIGNALS: such an item stays in work_state work_now on
# the owner's line). GOLD_EXCLUDE_AFTER filters NEW's list; GOLD_EXCLUDE_BEFORE filters ORIG's, when ORIG is a world of
# the same kind (measure.sh sets it when ORIG is another run's copy). A world from before the owner's line existed keeps
# those items on its billers' list: leave GOLD_EXCLUDE_BEFORE empty there, so that they show as having left.
for _name, _var in (("before", "GOLD_EXCLUDE_BEFORE"), ("after", "GOLD_EXCLUDE_AFTER")):
    _ex = set(x for x in os.environ.get(_var, "").split(",") if x)
    if _ex:
        if _name == "before":
            a = {k: v for k, v in a.items() if v[0] not in _ex}
        else:
            b = {k: v for k, v in b.items() if v[0] not in _ex}
        print(f"{_name}: leaving out the owner's work:", ",".join(sorted(_ex)))
d = lambda cents: f"${(cents or 0)/100:,.2f}"
for name, src in (("before", a), ("after", b)):
    print(f"Work now {name}: {len(src)} items, shortfall {d(sum(x[2] or 0 for x in src.values()))}, sort value {d(sum(x[3] or 0 for x in src.values()))}")
left = set(a) - set(b); joined = set(b) - set(a)
def by_sig(ids, src):
    cnt = collections.Counter(); amt = collections.Counter()
    for i in ids:
        s = src[i][0]; cnt[s] += 1; amt[s] += src[i][3] or 0
    return ', '.join(f"{s} {cnt[s]} {d(amt[s])}" for s in sorted(cnt, key=lambda s: -amt[s]))
print(f"left {len(left)}: {by_sig(left, a)}")
print(f"joined {len(joined)}: {by_sig(joined, b)}")
changed = [i for i in set(a) & set(b) if (a[i][3] or 0) != (b[i][3] or 0) or a[i][0] != b[i][0]]
print(f"changed amount or signal: {len(changed)}")
# gold
tot = collections.Counter(); bad = []
for i, g in gold.items():
    v = g['v']; on_a = i in a; on_b = i in b
    if not on_a: tot['gold item not on the original Work now'] += 1; continue
    if v == 'W':
        tot['WRONG still listed' if on_b else 'WRONG gone'] += 1
    elif v == 'R':
        if not on_b: bad.append((i, g.get('signal'), g.get('k'), 'RIGHT left Work now')); tot['RIGHT left'] += 1
        else: tot['RIGHT kept'] += 1
    elif v == 'A':
        if not on_b: tot['AMOUNT_OFF left'] += 1; bad.append((i, g.get('signal'), g.get('k'), 'AMOUNT_OFF (real) left Work now'))
        else:
            r = g.get('r'); now = b[i][2] or 0
            ok = r is not None and abs(now - r) <= max(500, 0.05 * abs(r))
            tot['AMOUNT_OFF now right' if ok else 'AMOUNT_OFF still off'] += 1
    elif v == 'S':   # right to list, wrong step (the judge read's verdict): it stays; its step is checked by reading it
        if not on_b: bad.append((i, g.get('signal'), g.get('k'), 'STEP_WRONG (real) left Work now')); tot['STEP_WRONG left'] += 1
        else: tot['STEP_WRONG kept (read its step)'] += 1
    else:
        tot[f'UNSURE {"listed" if on_b else "gone"}'] += 1
print('gold:', dict(tot))
by_k = collections.Counter(); amt_k = collections.Counter()
for i, g in gold.items():
    if g['v'] == 'W' and i in b: by_k[g.get('k') or '-'] += 1; amt_k[g.get('k') or '-'] += b[i][3] or 0
print('WRONG still listed by cluster:', ', '.join(f"{k} {by_k[k]} {d(amt_k[k])}" for k in sorted(by_k)))
for row in bad: print('  CHECK', *row)
