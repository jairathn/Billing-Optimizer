"""mark_now.py TREE DIR: run ema_ledger.mark_facility on a throwaway world; counts."""
import os, sys, time
TREE, D = sys.argv[1:3]
for k in list(os.environ):
    if k.startswith(("DROPBOX_", "TRIZETTO_", "REMITWATCH_", "SMTP_", "SRFAX_")): del os.environ[k]
TMP = os.path.join(D, "tmp"); os.makedirs(TMP, exist_ok=True)
os.environ.update(REMITWATCH_MODE="server", TMPDIR=TMP, REMITWATCH_TMP=TMP, SQLITE_TMPDIR=TMP, REMITWATCH_EMA_LEDGER=os.path.join(D, "ema_ledger.sqlite"), REMITWATCH_LOG_DIR=os.path.join(D, "logs"), REMITWATCH_DATA_DIR=os.path.join(D, "data"))
sys.path.insert(0, TREE); sys.dont_write_bytecode = True
from remitwatch import ema_ledger
from remitwatch.store import Store
st = Store(os.path.join(D, "world.sqlite")); c = st.conn
q = "SELECT COUNT(DISTINCT link), COUNT(*), SUM(charges)/100, SUM(ins_paid)/100, SUM(balance)/100 FROM ema_lines WHERE facility=1"
print("before", tuple(c.execute(q).fetchone())); t = time.time(); n = ema_ledger.mark_facility(c); print("marked", n, f"{time.time()-t:.1f}s"); print("after", tuple(c.execute(q).fetchone())); st.close()
