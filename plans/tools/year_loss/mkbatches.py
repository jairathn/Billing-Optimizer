"""Assemble the full read's batch files from the private packs (never in git).

Usage: python3 -I -B mkbatches.py <full dir> <pilot sample.json>
Writes <full dir>/batches/F<n>.txt and <full dir>/order.json ([[batch, n], ...]) and prints counts only.
Items read in the pilot are left out (their verdicts are merged later)."""
import json
import os
import sys

full, pilot_path = sys.argv[1], sys.argv[2]
read = json.load(open(os.path.join(full, "read_set.json")))["read"]
pilot = set(json.load(open(pilot_path)))
CAP, MAXN = 110_000, 10


def pack(fid):
    for d in ("packs", "packs2", "packs3"):
        p = os.path.join(full, d, fid + ".txt")
        if os.path.exists(p):
            return open(p, encoding="utf-8").read()
    return None


items, missing = [], []
for fid, (stratum, counted) in sorted(read.items(), key=lambda kv: (kv[1][0], -kv[1][1], kv[0])):
    if fid in pilot:
        continue
    text = pack(fid)
    if text is None:
        missing.append(fid)
        continue
    items.append((fid, int(counted), text))
if missing:
    print("missing packs:", len(missing))
    sys.exit(1)

batches, cur, size = [], [], 0
for it in items:
    n = len(it[2].encode("utf-8")) + 120
    if cur and (size + n > CAP or len(cur) >= MAXN):
        batches.append(cur)
        cur, size = [], 0
    cur.append(it)
    size += n
if cur:
    batches.append(cur)

out = os.path.join(full, "batches")
os.makedirs(out, mode=0o700, exist_ok=True)
order = []
for i, b in enumerate(batches, 1):
    name = f"F{i:03d}"
    with open(os.path.join(out, name + ".txt"), "w", encoding="utf-8") as f:
        for k, (fid, counted, text) in enumerate(b, 1):
            f.write(f"######## ITEM {k} of {len(b)}: {fid}\nCOUNTED LOST: {counted}\n")
            f.write(text if text.endswith("\n") else text + "\n")
    os.chmod(os.path.join(out, name + ".txt"), 0o600)
    order.append([name, len(b)])
json.dump(order, open(os.path.join(full, "order.json"), "w"))
os.chmod(os.path.join(full, "order.json"), 0o600)
sizes = [sum(len(t.encode()) for _, _, t in b) for b in batches]
print("items", len(items), "batches", len(batches), "max bytes", max(sizes), "mean bytes", sum(sizes) // len(sizes))
