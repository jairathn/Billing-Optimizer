"""Private: the weekly self-audit of one code tree on a copy of a cycled world; prints aggregates only (counts, dollars,
categories, payer-group counts never). usage: python3 -I -B audit_probe.py TREE DB LEDGER TODAY TMPDIR"""
import json, os, sys, time, resource
TREE, DB, LEDGER, TODAY, TMP = sys.argv[1:6]
for k in list(os.environ):
    if k == "ANTHROPIC_BASE_URL" or k.startswith(("SRFAX_", "DROPBOX_", "TRIZETTO_", "SMTP_", "MODMED_", "VERCEL", "REMITWATCH_")):
        del os.environ[k]
os.makedirs(TMP, exist_ok=True)
os.environ.update(REMITWATCH_MODE="server", REMITWATCH_EMA_REPORTS="all", TMPDIR=TMP, REMITWATCH_TMP=TMP, SQLITE_TMPDIR=TMP,
                  REMITWATCH_EMA_LEDGER=LEDGER, REMITWATCH_DATA_DIR=os.path.join(TMP, "data"),
                  REMITWATCH_ARCHIVE_DIR=os.path.join(TMP, "archive"))
sys.path.insert(0, TREE)
import sqlite3
from remitwatch import selfcheck
conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row
t0 = time.time()
try:
    s = selfcheck.self_audit(conn, today=TODAY, force=True, why="measure")
except Exception as exc:          # the type only: a message can quote a value
    print("AUDIT FAILED:", type(exc).__name__); raise SystemExit(1)
secs = round(time.time() - t0, 1)
peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
def d(c): return round((c or 0) / 100, 2)
out = {"seconds": secs, "peak_mb": peak, "audit_version": s.get("audit_version"),
       "coverage": {k: s["coverage"].get(k) for k in ("lines", "listed", "held_by_reason", "missed", "share")},
       "coverage_missed_dollars": d(s["coverage"].get("missed_cents")),
       "precision": s.get("precision"), "gaps_n": s.get("gaps_n"), "gaps_dollars": d(s.get("gaps_cents")),
       "gaps_by_category": [(x[0], x[1], d(x[2])) if isinstance(x, (list, tuple)) else x for x in (s.get("gaps_by_category") or [])],
       "wasted_n": s.get("wasted_n"), "wasted_dollars": d(s.get("wasted_cents"))}
for k in ("gaps_unsized_n", "gaps_unsized_charge_cents", "gaps_owed_back_n", "gaps_owed_back_cents", "gaps_withheld_n", "gaps_withheld_cents"):
    if k in s:
        out[k.replace("_cents", "_dollars")] = d(s[k]) if k.endswith("_cents") else s[k]
if "matrix" in s:
    out["matrix"] = {k: {kk: (d(vv) if kk.endswith("cents") else vv) for kk, vv in v.items()} for k, v in s["matrix"].items()}
if hasattr(selfcheck, "money_table"):
    mt = selfcheck.money_table(conn, TODAY)
    la = mt.get("latest") or {}
    out["table_totals"] = {k: (d(v) if k.endswith("cents") else v) for k, v in (la.get("totals") or {}).items() if not isinstance(v, (dict, list))}
    out["table_rows"] = [{k: (d(v) if k.endswith("cents") else v) for k, v in r.items() if not isinstance(v, (dict, list))} for r in la.get("rows") or []]
    out["table_words_head"] = (mt.get("words") or {}).get("head")
    out["plb"] = {k: (d(v) if k.endswith("cents") else v) for k, v in (la.get("plb") or {}).items() if not isinstance(v, dict)}
    out["past_window"] = s.get("past_window") if isinstance(s.get("past_window"), (int, float)) else (
        {k: (d(v) if str(k).endswith("cents") else v) for k, v in s.get("past_window").items() if not isinstance(v, (dict, list))}
        if isinstance(s.get("past_window"), dict) else None)
conn.rollback(); conn.close()
print(json.dumps(out, indent=1, default=str))
