"""Private: name every downloaded 837 by its SHA-256 in $RW_PRIV/f837/raw (hard links, the RAW_DIR build_world3.py reads),
and compare with the 837 files the store holds. Prints counts only.
usage: RW_PRIV=<mode-700 private folder> python3 -I -B link_raw.py [WORLD.sqlite (default $RW_PRIV/world/audit/world.sqlite)]"""
import hashlib, os, sqlite3, sys
P = os.environ["RW_PRIV"]
DL, RAW = P + "/f837/dl", P + "/f837/raw"
os.makedirs(RAW, mode=0o700, exist_ok=True)
have, dup = {}, 0
for d, _, fs in os.walk(DL):
    for f in fs:
        p = os.path.join(d, f)
        h = hashlib.sha256(open(p, "rb").read()).hexdigest()
        if h in have: dup += 1; continue
        have[h] = p
        dst = os.path.join(RAW, h)
        if not os.path.exists(dst): os.link(p, dst)
c = sqlite3.connect(f"file:{sys.argv[1] if len(sys.argv) > 1 else P + '/world/audit/world.sqlite'}?mode=ro", uri=True)
cols = [r[1] for r in c.execute("pragma table_info(files)")]
kind = "kind" if "kind" in cols else ("file_type" if "file_type" in cols else None)
q = f"select sha256 from files where {kind} = '837'" if kind else None
store = set()
if q:
    try: store = {r[0] for r in c.execute(q)}
    except sqlite3.Error as e: print("files query failed:", type(e).__name__)
need = {r[0] for r in c.execute("select distinct file_sha256 from claims_837")}
print("downloaded files", sum(len(fs) for _, _, fs in os.walk(DL)), "| distinct contents", len(have), "| same content twice", dup)
print("store 837 files", len(store), "| claims_837 file shas", len(need), "| of those on disk", len(need & have.keys()),
      "| missing", len(need - have.keys()), "| on disk but not in the store", len(have.keys() - need))
