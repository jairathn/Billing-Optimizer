"""mini.py TREE WORLD DAY OUTDIR SPEC…: a small private world of some patients only, copied whole from WORLD (read only), with one analysis by TREE.
SPEC: gap:FILE:PART:WHEN[:CODE] (the lines of an every-dollar result), or bill:<9 characters>. Prints counts only. OUTDIR must be new."""
import sys, os, json, sqlite3, time
PRIV = os.environ.get("RW_PRIV", "/root/rw-priv")       # the private folder the worlds stand in
tree, world, day, out, specs = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5:]
sys.path.insert(0, tree); sys.dont_write_bytecode = True
os.makedirs(out, mode=0o700); path = f"{out}/world.sqlite"
bills = set(); links = set()
for s in specs:
    k = s.split(":")
    if k[0] == "gaplinks": links |= {x["link"] for x in json.load(open(k[1]))["gap_lines"] if x["part"] == k[2] and x["deadline"] == k[3] and x["link"]}; continue
    if k[0] == "bill": bills.add(k[1])
    elif k[0] == "sql": bills |= {r[0] for r in sqlite3.connect(f"file:{PRIV}/{world}/world.sqlite?mode=ro", uri=True).execute(open(k[1]).read()) if r[0]}
    else: bills |= {x["bill"] for x in json.load(open(k[1]))["gap_lines"] if (k[2] in ("", x["part"])) and (k[3] in ("", x["deadline"])) and (len(k) < 5 or k[4] in ("", x["code"])) and x.get("bill")}
t0 = time.time(); c = sqlite3.connect(path); c.execute("ATTACH ? AS src", (f"file:{PRIV}/{world}/world.sqlite?mode=ro",)) if False else None
c.close(); c = sqlite3.connect(f"file:{path}?mode=rwc", uri=True); c.execute(f"ATTACH 'file:{PRIV}/{world}/world.sqlite?mode=ro' AS src")
c.execute("CREATE TEMP TABLE b (bill TEXT PRIMARY KEY)"); c.executemany("INSERT OR IGNORE INTO b VALUES (?)", [(b,) for b in bills])
c.execute("CREATE TEMP TABLE who AS SELECT DISTINCT patient_last l, patient_first f FROM src.claims WHERE substr(patient_control_number,1,9) IN (SELECT bill FROM b) AND COALESCE(patient_last,'')<>''")
c.execute("CREATE INDEX temp.iw ON who (l, f)")
c.execute("INSERT OR IGNORE INTO b SELECT DISTINCT substr(patient_control_number,1,9) FROM src.claims c WHERE EXISTS (SELECT 1 FROM who WHERE who.l=c.patient_last AND who.f=c.patient_first)")
c.execute("CREATE TEMP TABLE p AS SELECT DISTINCT person FROM src.ema_lines WHERE bill IN (SELECT bill FROM b) AND person IS NOT NULL")
c.execute("CREATE TEMP TABLE k (link PRIMARY KEY)")
c.executemany("INSERT OR IGNORE INTO k VALUES (?)", [(x,) for x in links])
c.execute("INSERT OR IGNORE INTO k SELECT DISTINCT link FROM src.ema_lines WHERE person IN (SELECT person FROM src.ema_lines WHERE link IN (SELECT link FROM k) AND person IS NOT NULL)")
c.execute("INSERT OR IGNORE INTO k SELECT DISTINCT link FROM src.ema_lines WHERE bill IN (SELECT bill FROM b) OR person IN (SELECT person FROM p)")
c.execute("INSERT OR IGNORE INTO k SELECT DISTINCT link FROM src.ema_lines WHERE person IN (SELECT person_key FROM src.claims_837 WHERE substr(patient_control_number,1,9) IN (SELECT bill FROM b) AND person_key IS NOT NULL)")
c.execute("INSERT OR IGNORE INTO b SELECT DISTINCT bill FROM src.ema_lines WHERE link IN (SELECT link FROM k) AND COALESCE(bill,'')<>''")
tables = [(n, q) for n, q in c.execute("SELECT name, sql FROM src.sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'") if q]
for n, q in tables: c.execute(q)
by_bill = {"claims": "substr(patient_control_number,1,9) IN (SELECT bill FROM b)", "claims_837": "substr(patient_control_number,1,9) IN (SELECT bill FROM b)",
           "lines_837": "substr(patient_control_number,1,9) IN (SELECT bill FROM b)", "lines": "claim_key IN (SELECT claim_key FROM main.claims)",
           "adjustments": "claim_key IN (SELECT claim_key FROM main.claims)", "remarks": "claim_key IN (SELECT claim_key FROM main.claims)", "line_links": "claim_key IN (SELECT claim_key FROM main.claims)",
           "ema_lines": "link IN (SELECT link FROM k)", "ema_line_payments": "link IN (SELECT link FROM k)", "ema_line_reasons": "link IN (SELECT link FROM k)", "ema_link_map": "link IN (SELECT link FROM k)",
           "ema_claim_links": "link IN (SELECT link FROM k)", "ema_ar": "link IN (SELECT link FROM k) OR rowid IN (SELECT MIN(rowid) FROM src.ema_ar GROUP BY as_of, svc_year)", "ema_ar_items": "link IN (SELECT link FROM k)", "ema_patient_side": "person IN (SELECT person FROM p)", "ema_link_events": "link IN (SELECT link FROM k)",
           "ema_rows": "substr(COALESCE(claim_id,''),1,9) IN (SELECT bill FROM b)"}
skip = ("findings", "finding_", "item_", "selfcheck", "archive_", "exposure", "every_dollar", "hindsight", "claim_verdicts", "line_handling", "imap_lines", "imap_items", "ledger_", "detection_runs", "progress", "provider_services",
        "provider_days", "provider_payers", "provider_ema", "provider_panels", "provider_recall", "rate_points", "swing", "alerts", "run_log", "repair_log", "dropbox_seen", "faxes", "appeal_packets")
order = ["claims"] + [n for n, _q in tables if n != "claims"]
for n in order:
    if n.startswith(skip): continue
    c.execute(f"INSERT INTO main.{n} SELECT * FROM src.{n}" + (f" WHERE {by_bill[n]}" if n in by_bill else ""))
for q, in c.execute("SELECT sql FROM src.sqlite_master WHERE type='index' AND sql IS NOT NULL").fetchall(): c.execute(q)
c.execute("DELETE FROM meta WHERE key LIKE 'selfcheck:%' OR key LIKE 'archive:%'"); c.commit()
n = c.execute("SELECT COUNT(*) FROM claims").fetchone()[0], c.execute("SELECT COUNT(*) FROM lines").fetchone()[0], c.execute("SELECT COUNT(*) FROM ema_lines").fetchone()[0]
c.execute("DETACH src"); c.close(); print("bills asked", len(bills), "claims, lines, ema lines:", n, round(time.time() - t0), "s to copy")
from remitwatch.store import Store
from remitwatch.detect import Detector
import logging; logging.disable(logging.CRITICAL)
t0 = time.time(); st = Store(path); d = Detector(st, run_id="mini", today=day); d.run(); st.conn.commit()
print("analysed in", round(time.time() - t0), "s:", st.conn.execute("SELECT COUNT(*) FROM findings").fetchone()[0], "items, failed steps:", (json.loads((st.conn.execute("SELECT value FROM meta WHERE key='ema:wiring'").fetchone() or ["{}"])[0]) or {}).get("failed"))
