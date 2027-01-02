"""miss_kinds.py NAME…: private. The misses of past days by kind, state and year of the visit, both halves; and whether ModMed's report holds the visit's year. Counts and dollars only."""
import os
PRIV = os.environ.get("RW_PRIV", "/root/rw-priv")
import json, sys, glob
from collections import defaultdict
for N in sys.argv[1:]:
    g = defaultdict(lambda: [0, 0]); tot = [0, 0]
    for h in ("train", "test"):
        for rows in json.load(open(f"{PRIV}/o0101/pf2_{N}_{h}.json")).values():
            for r in rows:
                by = str(r["by"])
                k = (r["kind"], str(r["w"]), str(r["sr"]), str(r["sig"]), "visit " + r["k"][1][:4])
                g[k][0] += 1; g[k][1] += r["after"]; tot[0] += 1; tot[1] += r["after"]
    print(f"== {N}: {tot[0]} misses ${tot[1]/100:,.0f}")
    for k, (n, c) in sorted(g.items(), key=lambda kv: -kv[1][1])[:40]:
        print(f"{n:4d} ${c/100:9,.2f}", *k, sep=" | ")
