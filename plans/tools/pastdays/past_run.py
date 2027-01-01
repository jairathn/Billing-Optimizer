"""past_run.py TREE DIR T: private. One more whole analysis of TREE on a past world past.py has built, for the same day T. Counts only."""
import json, os, sys, time
TREE, D, T = sys.argv[1:4]
for k in list(os.environ):
    if k == "ANTHROPIC_BASE_URL" or k.startswith(("SRFAX_", "DROPBOX_", "TRIZETTO_", "SMTP_", "MODMED_", "VERCEL", "REMITWATCH_")): del os.environ[k]
os.umask(0o077); TMP = os.path.join(D, "tmp"); os.makedirs(TMP, exist_ok=True)
os.environ.update(REMITWATCH_MODE="server", REMITWATCH_EMA_REPORTS="all", TMPDIR=TMP, REMITWATCH_TMP=TMP, SQLITE_TMPDIR=TMP,
                  REMITWATCH_EMA_LEDGER=os.path.join(D, "ema_ledger.sqlite"), REMITWATCH_ARCHIVE_DIR=os.path.join(D, "archive"),
                  REMITWATCH_DATA_DIR=os.path.join(D, "data"), REMITWATCH_LOG_DIR=os.path.join(D, "logs"))
sys.path.insert(0, TREE); sys.dont_write_bytecode = True
from remitwatch import detect
from remitwatch.store import Store
t0 = time.time(); say = lambda *a: print(f"{time.time() - t0:5.0f}s", *a, flush=True)
st = Store(os.path.join(D, "world.sqlite")); c = st.conn
det = detect.Detector(st, run_id="T-PAST2", today=T); det.run()
say("ended; rules", detect.DETECT_RULES, "| steps that failed:", [e["step"] for e in det.ema_errors], "| items by state",
    c.execute("SELECT group_concat(w) FROM (SELECT work_state || ' ' || COUNT(*) w FROM findings WHERE stale=0 GROUP BY work_state)").fetchone()[0])
st.close()
