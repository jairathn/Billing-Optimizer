"""Private: world3 = a copy of a measured world with every 837 read again by the app's own reader (as the live server
rereads at a new READ_VERSION), from the raw files named by their SHA-256. Prints counts only.
usage: python3 -I -B build_world3.py <code tree> <source world.sqlite> <dest world3.sqlite> <raw folder>"""
import hashlib, os, sqlite3, sys, time
tree, src_path, dst_path, raw = sys.argv[1:5]
sys.path.insert(0, tree)
from remitwatch import x12_837
t0 = time.time()
if os.path.exists(dst_path):
    sys.exit("destination exists; remove it first")
src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
dst = sqlite3.connect(dst_path)
src.backup(dst)
src.close()
os.chmod(dst_path, 0o600)
before = dst.execute("SELECT COALESCE(read_version,0), COUNT(*) FROM claims_837 GROUP BY 1").fetchall() if \
    "read_version" in [r[1] for r in dst.execute("PRAGMA table_info(claims_837)")] else [("no column", dst.execute("SELECT COUNT(*) FROM claims_837").fetchone()[0])]
todo = x12_837.files_to_reread(dst)
read = missing = bad = claims = updated = 0
for sha in todo:
    p = os.path.join(raw, sha)
    if not os.path.isfile(p):
        missing += 1
        continue
    data = open(p, "rb").read()
    if hashlib.sha256(data).hexdigest() != sha:
        bad += 1
        continue
    r = x12_837.reread_837_bytes(dst, data)
    read += 1
    claims += r.get("claims", 0)
    updated += r.get("updated", 0)
after = dst.execute("SELECT COALESCE(read_version,0), COUNT(*) FROM claims_837 GROUP BY 1").fetchall()
left = len(x12_837.files_to_reread(dst))
dst.close()
print(f"READ_VERSION {x12_837.READ_VERSION}; claims by read version before {before}; files to reread {len(todo)}; read {read}; "
      f"missing {missing}; sha differs {bad}; claims parsed {claims}; claim rows updated {updated}; after {after}; "
      f"files still below the version {left}; {time.time() - t0:.0f}s")
