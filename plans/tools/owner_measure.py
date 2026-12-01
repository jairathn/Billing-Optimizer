"""The owner's work on a private store copy, with the code of TREE: what a biller sees first and every money figure the change
touches, before and after (run it once with the base tree, once with the new one). Aggregates only: signals, counts and
dollars, never an id, a name, a payer, a claim or a date of one claim. Reads the copy and writes nothing to it.

argv: <tree> <store copy> <out json> <label>. Run with python3 -I -B in a private folder (mode 700)."""
import inspect
import json
import os
import sqlite3
import sys
from collections import Counter

tree, db, out_path, label = sys.argv[1:5]
for k in list(os.environ):
    if k.startswith(("SRFAX_", "DROPBOX_", "TRIZETTO_", "ANTHROPIC_", "SMTP_", "MODMED_", "REMITWATCH_")) or k in ("REPORT_TO", "ALERT_WEBHOOK_URL"):
        os.environ.pop(k)
os.environ["REMITWATCH_DB"] = db
os.environ["REMITWATCH_MODE"] = "server"
sys.path.insert(0, tree)

from starlette.requests import Request  # noqa: E402

from remitwatch import api, api_ema, results, runtime  # noqa: E402
from remitwatch.alerts import AlertEngine  # noqa: E402
from remitwatch.report import build_report  # noqa: E402
from remitwatch.store import Store  # noqa: E402

CLAIMS = "denial,bundling,downcoding,underpayment"
NEW = hasattr(api, "WORKLIST_CATEGORIES")
WORKLIST = api.WORKLIST_CATEGORIES if NEW else CLAIMS
CONTRACTS = "underpayment,owner" if NEW else "underpayment"
TODAY = runtime.practice_today()


def call(fn, **kw):
    """A route function called directly: each parameter not given takes its declared default (a Query's own default)."""
    args = {}
    for name, p in inspect.signature(fn).parameters.items():
        if name in kw:
            args[name] = kw[name]
        elif name == "request":
            args[name] = Request({"type": "http", "query_string": b"", "headers": []})
        elif p.default is not inspect.Parameter.empty:
            d = p.default
            kind = type(d).__name__
            args[name] = "measure" if kind == "Depends" else getattr(d, "default", d) if kind in ("Query", "Body", "Form") else d
    return fn(**args)


def first(res, n=25):
    sigs = [r["signal"] for r in res["items"][:n]]
    return {"total": res["total"], "dollars": round((res["shortfall_cents"] or 0) / 100, 2),
            "work": res.get("work"), "owner_work": res.get("owner_work"),
            "first_25": dict(Counter(sigs).most_common()), "order": sigs}


def lst(**kw):
    kw = dict({"live": 1, "status": "all", "state": "todo", "limit": 25, "owner_last": 1}, **kw)
    if not NEW:
        kw.pop("owner", None)
    return first(call(api.findings, **kw))


res = {"label": label, "today": TODAY, "new_code": NEW}
# --- what a biller sees first
res["worklist"] = {s: lst(category=WORKLIST, sort=s) for s in ("value", "shortfall", "deadline", "payer_money")}
# as each version's page asks: the Contracts page put nothing last before (desk.js sent owner_last on the Worklist only)
res["contracts_page"] = lst(category=CONTRACTS, sort="value", owner_last=1 if NEW else 0)
# every category in Work now, the ranking the trial and the Results list of Work now read (no page asked for it as one list)
res["every_category_work_now"] = lst(category=None, sort="value", owner_last=1 if NEW else 0)
conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
res["results_work_now_list"] = dict(Counter(
    s for (s,) in conn.execute("SELECT signal FROM findings WHERE finding_id IN ({})".format(",".join("?" * 25)),
                               [e[0] for e in results.list_entries(conn, "state:work_now", TODAY)[:25]])).most_common())
# --- the money figures
td = call(api_ema.today)
res["today_strip"] = {k: {"n": v["n"], "cents": v["cents"]} for k, v in td["states"].items() if isinstance(v, dict) and "n" in v}
res["today_strip"]["todo_due7"] = {"n": td["states"]["todo"]["due7"]["n"], "cents": td["states"]["todo"]["due7"]["cents"]}
res["today_owner_line"] = {k: td["owner"][k] for k in ("n", "cents")} if "owner" in td else None
b = call(api.brief)
w = b["work"]["total"]
res["today_plan"] = {k: w.get(k) for k in ("n", "cents", "due7_n", "due7_cents", "due30_n", "due30_cents")}
res["today_plan_kinds"] = {t["key"]: {"n": t["n"], "cents": t["cents"]} for t in b["work"]["types"]}
res["today_badges"] = b.get("badges")
res["today_batches_top5_cents"] = [x["cents"] for x in b["batches"][:5]]
res["today_missed"] = b.get("missed")
res["today_follow_ups"] = {k: (b.get("follow_ups") or {}).get(k) for k in ("n", "cents")}
res["brief_owner_line"] = {k: b["owner_work"][k] for k in ("n", "cents")} if "owner_work" in b else None
desk = call(api.desk, category=WORKLIST, status="all", state="todo", tileset="state")
res["worklist_tiles"] = {k: {"n": v["n"], "cents": v["cents"]} for k, v in desk["tiles"].items()}
# the Overview, Progress and the payers' table
sm = call(api.summary)
dl = {d["bucket"]: {"n": d["n"], "cents": d["shortfall_cents"]} for d in sm["deadlines"]}
res["overview"] = {"due_30d": dl.get("due_30d"), "expired": dl.get("expired"), "owner_work": {k: (sm.get("owner_work") or {}).get(k) for k in ("n", "cents")},
                   "appealable": next(({"n": r["n"], "cents": r["shortfall_cents"]} for r in sm["by_actionable"] if r["actionable"] == "appeal"), None)}
pg = call(api.progress)
res["progress"] = {"pipeline": {r["status"]: {"n": r["n"], "cents": r["cents"]} for r in pg["pipeline"]},
                   "live": {k: pg["live"][k] for k in ("n", "cents")}, "expired": {k: pg["expired"][k] for k in ("n", "cents")},
                   "owner_work": {k: (pg.get("owner_work") or {}).get(k) for k in ("n", "cents")}}
py = call(api.payers)
res["payers"] = {"open_cents": sum(r["open_cents"] or 0 for r in py), "owner_cents": sum(r.get("owner_cents") or 0 for r in py)}
lv = results.live_figures(conn, TODAY)
res["results_live"] = {"states": lv["states"], "at_risk": {k: lv["at_risk"].get(k) for k in ("n", "cents")}, "owner_work": lv.get("owner_work")}
sb = results.scoreboard(conn, TODAY)
res["scoreboard"] = {k: sb.get(k) for k in ("recovered_cents", "lost_cents", "at_risk_cents", "given_up_cents")}
res["scoreboard_counts"] = sb.get("counts")
res["scoreboard_owner"] = {k: (sb.get("owner_work") or {}).get(k) for k in ("n", "cents", "lost_cents", "lost_n")} if sb.get("owner_work") else None
conn.close()
# the alert engine checks its own tables at start (no change on a store that has them); it is never committed here
conn = sqlite3.connect(db)
eng = AlertEngine(conn, None, TODAY)
eng.deadline_rule()
conn.rollback()
dl = [a for a in eng.active.values() if a.get("kind") == "DEADLINE"]
res["deadline_alert"] = {k: json.loads(dl[0]["detail"]).get(k) if isinstance(dl[0]["detail"], str) else dl[0]["detail"].get(k)
                         for k in ("count", "cents", "owner_work")} if dl else None
conn.close()
# the work nobody touched, as the next analysis stores it (ema_checks.unworked, the run's own step, on this copy)
from remitwatch import ema_checks as ec  # noqa: E402
conn = sqlite3.connect(db)
conn.row_factory = sqlite3.Row
got = conn.execute("SELECT value FROM meta WHERE key=?", (ec.UNWORKED_KEY,)).fetchone()
through = json.loads(got[0])["data_through"] if got else None
if through:
    u = ec.unworked(conn, [dict(r) for r in conn.execute("SELECT * FROM findings")], data_through=through)
    res["untouched_next_run"] = {"n": u["n"], "cents": u["cents"]}
conn.close()
st = Store(db)
try:
    text = build_report(st)
finally:
    st.close()
keep = ("| To do |", "| Started |", "| Sent |", "| Paid |", "| Lost |", "| Let go |")
res["email"] = {"by_status": [x for x in text.splitlines() if x.startswith(keep)],
                "due": [x for x in text.splitlines() if " due; open Work" in x or x.startswith("Nothing due")],
                "appealable_by_payer_total_cents": None,
                "year": [x for x in text.splitlines() if x.startswith("- Since Jan 1")],
                "owner": [x for x in text.splitlines() if "Contract questions for the owner" in x],
                "ema": [x for x in text.splitlines() if x.startswith(("- Untouched work", "- Written off automatically"))]}
rows = [x for x in text.split("## Open, still appealable, by payer")[1].split("\n## ")[0].splitlines() if x.startswith("| ") and "---" not in x][1:]
res["email"]["appealable_by_payer_total_cents"] = sum(int(float(x.split("|")[3].strip().replace("$", "").replace(",", "")) * 100) for x in rows)
res["email"]["appealable_by_payer_items"] = sum(int(x.split("|")[2].strip().replace(",", "")) for x in rows)
json.dump(res, open(out_path, "w"), indent=1, default=str)
print(label, "done")
