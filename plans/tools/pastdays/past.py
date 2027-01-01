"""past.py TREE FROM OUTDIR T: private. The store as it stood on day T (remittances, claim files and ModMed postings up to T only), made from FROM's raw rows, and one whole analysis of TREE on it for that day. Counts only.
A line ModMed touched after T gets the status its postings up to T give it: the report keeps only the newest one."""
import json, os, sqlite3, sys, time
TREE, SRC, D, T = sys.argv[1:5]
for k in list(os.environ):
    if k == "ANTHROPIC_BASE_URL" or k.startswith(("SRFAX_", "DROPBOX_", "TRIZETTO_", "SMTP_", "MODMED_", "VERCEL", "REMITWATCH_")): del os.environ[k]
os.umask(0o077); os.makedirs(D, exist_ok=True); TMP = os.path.join(D, "tmp"); os.makedirs(TMP, exist_ok=True)
os.environ.update(REMITWATCH_MODE="server", REMITWATCH_EMA_REPORTS="all", TMPDIR=TMP, REMITWATCH_TMP=TMP, SQLITE_TMPDIR=TMP,
                  REMITWATCH_EMA_LEDGER=os.path.join(D, "ema_ledger.sqlite"), REMITWATCH_ARCHIVE_DIR=os.path.join(D, "archive"),
                  REMITWATCH_DATA_DIR=os.path.join(D, "data"), REMITWATCH_LOG_DIR=os.path.join(D, "logs"))
sys.path.insert(0, TREE); sys.dont_write_bytecode = True
from remitwatch import detect, ema_ledger, ema_reports as er, link
from remitwatch.store import Store
t0 = time.time(); say = lambda *a: print(f"{time.time() - t0:5.0f}s", *a, flush=True)
W, G = os.path.join(D, "world.sqlite"), os.path.join(D, "ema_ledger.sqlite")
for p in (W, G):
    for x in ("", "-wal", "-shm"):
        if os.path.exists(p + x): os.remove(p + x)
# the postings ledger up to T
g = sqlite3.connect(G); g.execute("PRAGMA journal_mode=OFF"); g.execute("PRAGMA synchronous=OFF"); g.execute("ATTACH ? AS s", (f"file:{SRC}/ema_ledger.sqlite?mode=ro",)) if False else g.execute(f"ATTACH '{SRC}/ema_ledger.sqlite' AS s")
for name, sql in g.execute("SELECT name, sql FROM s.sqlite_master WHERE type='table' AND sql IS NOT NULL AND name NOT LIKE 'sqlite_%'").fetchall(): g.execute(sql)
for n in ("ledger_files", "ledger_meta", "names"): g.execute(f"INSERT INTO main.{n} SELECT * FROM s.{n}")
g.execute("INSERT INTO main.postings SELECT * FROM s.postings WHERE posted <= ? AND svc <= ?", (T, T))
g.execute("CREATE TEMP TABLE touched AS SELECT DISTINCT link, svc, COALESCE(cpt,'') cpt FROM s.postings WHERE posted > ? AND link IS NOT NULL", (T,)); g.execute("CREATE INDEX temp.ix_t ON touched(link, svc, cpt)")
for (sql,) in g.execute("SELECT sql FROM s.sqlite_master WHERE type='index' AND sql IS NOT NULL").fetchall(): g.execute(sql)
g.execute("CREATE INDEX IF NOT EXISTS ix_tmp_l ON postings(link, svc, cpt)")
nid = {r[1]: r[0] for r in g.execute("SELECT id, name FROM names")}
g.execute("""CREATE TEMP TABLE st AS SELECT p.link, p.svc, COALESCE(p.cpt,'') cpt, SUM(COALESCE(ins_paid,0)) paid, SUM(p.grp IS NOT NULL OR p.check_no IS NOT NULL OR COALESCE(ins_paid,0)<>0) ans,
       SUM(COALESCE(charges,0)-COALESCE(ins_paid,0)-COALESCE(contractual,0)-COALESCE(noncontractual,0)-COALESCE(pat_paid,0)-COALESCE(pat_adj,0)) bal
       FROM postings p JOIN touched t ON t.link=p.link AND t.svc=p.svc AND t.cpt=COALESCE(p.cpt,'') GROUP BY 1,2,3""")
g.execute("CREATE INDEX temp.ix_s ON st(link, svc, cpt)")
g.execute(f"""UPDATE postings SET action=NULL, status=(SELECT CASE WHEN s.ans=0 THEN {nid['Payment Pending']} WHEN s.paid>0 THEN {nid['Resolved/Paid']} WHEN s.bal<=0 THEN {nid['Resolved/Other']} ELSE {nid['Denied']} END FROM temp.st s WHERE s.link=postings.link AND s.svc=postings.svc AND s.cpt=COALESCE(postings.cpt,''))
       WHERE EXISTS (SELECT 1 FROM temp.st s WHERE s.link=postings.link AND s.svc=postings.svc AND s.cpt=COALESCE(postings.cpt,''))""")
g.execute("DROP INDEX ix_tmp_l"); g.execute("DELETE FROM ledger_files WHERE svc_lo > ?", (T,))
g.execute("UPDATE ledger_files SET as_of=?, svc_hi=MIN(svc_hi, ?), posted_hi=MIN(posted_hi, ?), rows=(SELECT COUNT(*) FROM postings p WHERE p.src=ledger_files.src), live_rows=(SELECT COUNT(*) FROM postings p WHERE p.src=ledger_files.src)", (T, T, T))
g.commit(); say("ledger", g.execute("SELECT COUNT(*) FROM postings").fetchone()[0], "postings; lines touched later", g.execute("SELECT COUNT(*) FROM temp.st").fetchone()[0]); g.close()
# the store: its own empty schema, and the raw rows up to T
st = Store(W); c = st.conn; er.ensure_schema(c); c.commit()
c.execute(f"ATTACH '{SRC}/world.sqlite' AS s"); c.execute("PRAGMA synchronous=OFF")
have = {r[0] for r in c.execute("SELECT name FROM main.sqlite_master WHERE type='table'")}
def copy(n, where="1", args=()):
    if n not in have:
        c.execute(c.execute("SELECT sql FROM s.sqlite_master WHERE name=?", (n,)).fetchone()[0]); have.add(n)
    m = [r[1] for r in c.execute(f"PRAGMA main.table_info({n})")]; o = {r[1] for r in c.execute(f"PRAGMA s.table_info({n})")}; cols = ", ".join(x for x in m if x in o)
    return c.execute(f"INSERT OR IGNORE INTO main.{n} ({cols}) SELECT {cols} FROM s.{n} WHERE {where}", args).rowcount
got = {"transactions": copy("transactions", "payment_date <= ?", (T,))}
c.execute("CREATE TEMP TABLE kt AS SELECT transaction_key k FROM main.transactions"); c.execute("CREATE UNIQUE INDEX temp.ix_kt ON kt(k)")
for n in ("claims", "lines", "adjustments", "remarks", "plb"): got[n] = copy(n, "transaction_key IN (SELECT k FROM temp.kt)")
got["claims_837"] = copy("claims_837", "bht_created <= ?", (T,)); got["lines_837"] = copy("lines_837", "claim_837_key IN (SELECT claim_837_key FROM main.claims_837)")
got["files"] = copy("files", "(kind='835' AND sha256 IN (SELECT file_sha256 FROM main.transactions)) OR (kind='837' AND sha256 IN (SELECT file_sha256 FROM main.claims_837))")
c.execute("CREATE TEMP TABLE fd AS SELECT file_sha256 k, MAX(payment_date) d FROM transactions GROUP BY 1 UNION ALL SELECT file_sha256, MAX(bht_created) FROM claims_837 GROUP BY 1"); c.execute("CREATE INDEX temp.ix_fd ON fd(k)")
c.execute("UPDATE files SET ingested_at=COALESCE((SELECT d FROM temp.fd WHERE k=files.sha256), ingested_at) || 'T00:00:00+00:00'"); c.execute("DROP TABLE temp.fd"); say("rows copied")
got["ema_sources"] = copy("ema_sources", "family<>'production' AND family<>'ar_report' AND substr(created_at,1,10) <= ? AND created_at<>''", (T,)); got["ema_rows"] = copy("ema_rows", "source_sha256 IN (SELECT sha256 FROM main.ema_sources)")
got["ema_report_files"] = copy("ema_report_files", "(report='production' AND svc_lo <= ?) OR (report<>'production' AND as_of <= ?)", (T, T))
c.execute("UPDATE ema_report_files SET as_of=?, svc_hi=MIN(svc_hi, ?), posted_hi=MIN(posted_hi, ?), received_at=?, applied_at=? WHERE report='production'", (T, T, T, T + "T00:00:00+00:00", T + "T00:00:00+00:00"))
for n in ("ema_ar", "ema_ar_items"): got[n] = copy(n, "?>='2026-11-20'", (T,))
for n in ("hide_rules", "contract_schedules", "contract_fees", "payer_fax", "providers", "provider_roster", "provider_tiers"): got[n] = copy(n)
for (k, v) in c.execute("SELECT key, value FROM s.meta WHERE key IN ('ema:key_salt','ema:claim_url_prefix','ema:payer_aliases_learned','supersede:rule','pipeline:servers')").fetchall(): c.execute("INSERT OR REPLACE INTO main.meta (key, value) VALUES (?,?)", (k, v))
# the indexes the live store made when it read its claim files (without them every look at the claims sent reads them all)
have = {r[0] for r in c.execute("SELECT name FROM main.sqlite_master WHERE type='table'")}; mine = {r[0] for r in c.execute("SELECT name FROM main.sqlite_master WHERE type='index'")}
for n, t, sql in c.execute("SELECT name, tbl_name, sql FROM s.sqlite_master WHERE type='index' AND sql IS NOT NULL").fetchall():
    if n not in mine and t in have: c.execute(sql)
c.commit(); c.execute("DROP TABLE temp.kt"); c.execute("DETACH s"); say("store", got)
if hasattr(st, "recheck_supersession"): st.recheck_supersession(); c.commit()
with ema_ledger.open_for_store(W) as lg: r = ema_ledger.refresh(st, lg, log=lambda *a: None)
say("summaries", {k: (r[k] if k in ("seconds", "published") else bool(r[k])) for k in ("part_a", "part_b", "seconds", "published") if k in r})
if got["ema_rows"]:
    link.build_links(st, log=lambda *a: None); say("links")
if "--build-only" in sys.argv: st.close(); sys.exit(0)
det = detect.Detector(st, run_id="T-PAST", today=T); det.run()
say("ended; steps that failed:", [e["step"] for e in det.ema_errors], "| items by state", c.execute("SELECT group_concat(w) FROM (SELECT work_state || ' ' || COUNT(*) w FROM findings WHERE stale=0 GROUP BY work_state)").fetchone()[0])
st.close()
