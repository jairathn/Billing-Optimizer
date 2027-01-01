"""mini_miss.py TREE MISS.json FILE[,FILE] WORLD DAY OUTDIR: run today's rules on the bills past_eval2 calls missed, in a small world of that day; one line a miss: what the site says now. Hashes only."""
import json, sys, hashlib, subprocess, sqlite3, shutil, os
TREE, MISS, FILES, WORLD, DAY, OUT = sys.argv[1:7]
d = json.load(open(MISS)); rows = [r for f in FILES.split(",") for r in d[f]]
bills = list(dict.fromkeys(r["k"][0] for r in rows)); shutil.rmtree(OUT, ignore_errors=True)
p = subprocess.run([sys.executable, "-B", os.path.join(os.path.dirname(os.path.abspath(__file__)), "mini.py"), TREE, WORLD, DAY, OUT, *[f"bill:{b}" for b in bills]], capture_output=True, text=True)
print(p.stdout.strip().splitlines()[-1:] or p.stderr[-300:])
c = sqlite3.connect(f"file:{OUT}/world.sqlite?mode=ro", uri=True); c.row_factory = sqlite3.Row
h = lambda b: hashlib.sha256(b.encode()).hexdigest()[:6]
for r in sorted(rows, key=lambda r: -r["after"]):
    b, svc, code = r["k"]
    got = [(f["finding_id"][:8], f["signal"], f["procedure_code"], f["work_state"], f["state_rule"], round((f["shortfall_cents"] or 0) / 100, 2)) for f in c.execute(
        "SELECT * FROM findings WHERE substr(patient_control_number,1,9)=? AND COALESCE(stale,0)=0", (b,)) if f["procedure_code"] in (code, None)]
    if not got:             # an item that hangs on EMA's claim, whose bill number may be another one or none
        who = {x[0] for x in c.execute("SELECT person_key FROM claims_837 WHERE substr(patient_control_number,1,9)=? AND person_key IS NOT NULL UNION SELECT person FROM ema_lines WHERE bill=?", (b, b)) if x[0]}
        links = [x[0] for x in c.execute("SELECT DISTINCT link, person, bill FROM ema_lines WHERE svc=? AND cpt=?", (svc, code)) if x[1] in who or x[2] == b]
        got = [("EMA", f["finding_id"][:8], f["signal"], f["procedure_code"], f["work_state"], f["state_rule"], round((f["shortfall_cents"] or 0) / 100, 2)) for lk in links
               for f in c.execute("SELECT * FROM findings WHERE ema_link=? AND COALESCE(stale,0)=0", (lk,)) if f["procedure_code"] in (code, None)]
    print(h(b), code, "later", round(r["after"] / 100, 2), r["kind"][:30], "| now:", got or "NOTHING")
