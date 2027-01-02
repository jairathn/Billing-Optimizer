"""miss_all.py [show] NAME…: private. The misses of many past days, each service once: groups, then the ones left to read. Hashes, months, codes, cents."""
import os
PRIV = os.environ.get("RW_PRIV", "/root/rw-priv")
import json, sys, hashlib, sqlite3
from collections import defaultdict
show = sys.argv[1] == "show"; names = sys.argv[2:] if show else sys.argv[1:]
h = lambda b: hashlib.sha256(str(b or "").encode()).hexdigest()[:6]
seen = {}
for N in names:
    for half in ("train", "test"):
        for rows in json.load(open(f"{PRIV}/o0101/pf2_{N}_{half}.json")).values():
            for r in rows:
                k = tuple(r["k"]); e = seen.setdefault(k, {"days": [], "max": 0, "r": r}); e["days"].append(N)
                if r["after"] >= e["max"]: e["max"] = r["after"]; e["r"] = r
def group(r):
    y = r["k"][1][:4]; code = str(r["k"][2])
    if code in ("J7345", "70621010101"): return "1 J7345"
    if y < "2025" and r["kind"].startswith("second insurer"): return "2 second insurer, visit before 2025 (no ModMed report)"
    if y < "2025" and str(r["w"]).startswith("verdict unseen"): return "3 nobody answered, visit before 2025 (no ModMed report)"
    if str(r["sr"]) == "forwarded_paid": return "4 forwarded_paid (paid before, on a check not in the files)"
    return "9 to read"
g = defaultdict(lambda: [0, 0]); rest = []
for k, e in seen.items():
    x = group(e["r"]); g[x][0] += 1; g[x][1] += e["max"]
    if x[0] == "9": rest.append((k, e))
print("distinct services missed:", len(seen), f"${sum(e['max'] for e in seen.values())/100:,.2f}")
for x, (n, c) in sorted(g.items()): print(f"{n:5d} ${c/100:10,.2f}  {x}")
kinds = defaultdict(lambda: [0, 0])
for k, e in rest:
    r = e["r"]; x = (r["kind"], str(r["w"]), str(r["sr"]), str(r["sig"])); kinds[x][0] += 1; kinds[x][1] += e["max"]
for x, (n, c) in sorted(kinds.items(), key=lambda kv: -kv[1][1]): print(f"   {n:4d} ${c/100:9,.2f}", *x, sep=" | ")
if show:
    for k, e in sorted(rest, key=lambda ke: -ke[1]["max"]):
        r = e["r"]; print(h(k[0][:9]), k[1][:7], k[2], f"{e['max']/100:.2f}", r["kind"], "|", r["w"], r["sr"], r["sig"], "| before", r.get("before"), "open", r.get("open"), "|", ",".join(e["days"]))
