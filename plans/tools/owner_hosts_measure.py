"""The owner's line and lost to deadlines on both hosts, on a private store copy: what the server's pages and the weekly
email read (the store) beside what the serverless pages read (the dashboard's copy a run makes, cloud.build_serving).
Aggregates only: counts and dollars, never an id, a name, a payer, a claim or a date of one claim. Run with python3 -I -B in
a private folder (mode 700), on a copy, and delete the copies after.

  hosts <tree> <store copy> <out json> <serving path>
      The Results figures a run works out (results.refresh, as the server's cycle does), then both hosts' readings.
  sim <tree> <tree before> <store copy> <folder>
      A simulation that changes the copy: the owner's items the Results registry keeps that sit in Work now expire with
      nobody's work (200 billers' items beside them) and a run counts their losses; then the rules stop finding the owner's
      ones. At two moments (before a run works the figures out again, as a serverless run that analysed leaves them, and
      after) the dashboard's copy is made and both hosts are read with each tree, each in its own process. Its dollars are
      a simulation's, never the practice's losses.
  read <tree> <store> <serving copy> <out json>
      Read only: the scoreboard on the store and on the copy, with the code of <tree>."""
import json
import os
import sqlite3
import subprocess
import sys


def _env(tree: str, tmp: str | None = None) -> None:
    """No live connection of any kind, the server's mode, this tree's code."""
    for k in list(os.environ):
        if k.startswith(("SRFAX_", "DROPBOX_", "TRIZETTO_", "ANTHROPIC_", "SMTP_", "MODMED_", "REMITWATCH_")) or k in ("REPORT_TO", "ALERT_WEBHOOK_URL"):
            os.environ.pop(k)
    os.environ["REMITWATCH_MODE"] = "server"
    if tmp:
        os.environ["REMITWATCH_TMP"] = tmp
    sys.path.insert(0, tree)


def _reading(conn) -> dict:
    from remitwatch import results, runtime
    t = runtime.practice_today()
    sb = results.scoreboard(conn, t)
    ow = sb.get("owner_work") or {}
    lists = {k: results.list_entries(conn, k, t) for k in ("lost:since", "owner_lost:since", "owner_work", "at_risk", "given_up:since")}
    return {"lost": [sb["lost_cents"], sb["counts"]["lost"]], "at_risk": [sb["at_risk_cents"], sb["counts"]["at_risk"]],
            "given_up": [sb["given_up_cents"], sb["counts"]["given_up"]], "recovered": [sb["recovered_cents"], sb["counts"]["recovered"]],
            "owner_line": [ow.get("n"), ow.get("cents"), ow.get("lost_cents"), ow.get("lost_n")],
            "lists": {k: [len(v), sum(int(c or 0) for _f, c in v)] for k, v in lists.items()},
            "week_rows_lost": sum(int(w.get("lost_cents") or 0) for w in sb["weeks"]),
            "week_rows_now_moved": sum(1 for w in sb["weeks"] if w.get("now"))}


def read(tree: str, db: str, serving: str, out_path: str) -> None:
    _env(tree)
    out = {}
    for name, path in (("store", db), ("copy", serving)):
        c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            out[name] = _reading(c)
        finally:
            c.close()
    out["agree"] = out["store"] == out["copy"]
    json.dump(out, open(out_path, "w"), indent=1)


def hosts(tree: str, db: str, out_path: str, serving: str) -> None:
    import time
    _env(tree, os.path.join(os.path.dirname(os.path.abspath(out_path)), "tmp"))
    from remitwatch import cloud, results, runtime
    t = runtime.practice_today()
    res: dict = {"today": t}
    conn = sqlite3.connect(db)
    t0 = time.time()
    got = results.refresh(conn, today=t, host="server", force=True)
    res["refresh_seconds"], res["refresh_errors"] = round(time.time() - t0, 1), len(got.get("errors") or [])
    yp = (results.dashboard(conn) or {}).get("year_parts") or {}
    res["registry_losses_since_jan1_items"] = len({f for rows in (yp.get("lost") or {}).values() for f, _c in rows})
    res["lost_signals_items"] = len(yp.get("lost_signals") or {})
    res["registry_items"] = conn.execute("SELECT COUNT(*) FROM results_items").fetchone()[0]
    res["registry_gone"] = conn.execute("SELECT COUNT(*) FROM results_items WHERE gone_on IS NOT NULL").fetchone()[0]
    res["store"] = _reading(conn)
    res["email_owner_lines"] = sum("Contract questions for the owner" in x for x in results.email_lines(conn, t))
    cloud.build_serving(conn, serving)
    conn.close()
    copy = sqlite3.connect(serving)
    res["copy_has_registry"] = bool(copy.execute("SELECT 1 FROM sqlite_master WHERE name='results_items'").fetchone())
    res["copy"] = _reading(copy)
    copy.close()
    res["hosts_agree"] = res["store"] == res["copy"]
    json.dump(res, open(out_path, "w"), indent=1, default=str)


def sim(fix: str, pre: str, db: str, folder: str) -> None:
    _env(fix, os.path.join(folder, "tmp"))
    from remitwatch import cloud, detect, results, runtime
    t = runtime.practice_today()
    res: dict = {"today": t}
    conn = sqlite3.connect(db)
    own = ",".join(f"'{s}'" for s in detect.OWNER_WORK_SIGNALS)
    scope = ",".join(f"'{c}'" for c in results.REGISTER_CATEGORIES)
    sigs = ",".join(f"'{s}'" for s in results.REGISTER_SIGNALS)
    where = f"work_state='work_now' AND COALESCE(stale,0)=0 AND (category IN ({scope}) OR signal IN ({sigs}))"
    owners = [r[0] for r in conn.execute(f"SELECT finding_id FROM findings WHERE {where} AND signal IN ({own})")]
    billers = [r[0] for r in conn.execute(f"SELECT finding_id FROM findings WHERE {where} AND signal NOT IN ({own}) "
                                          "ORDER BY finding_id LIMIT 200")]
    res["owner_items_expired"], res["biller_items_expired"] = len(owners), len(billers)
    conn.executemany("UPDATE findings SET work_state='expired' WHERE finding_id=?", [(f,) for f in owners + billers])
    conn.commit()
    results.refresh(conn, today=t, host="server", force=True)
    res["registry_losses_after_expiry"] = list(conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(lost_cents),0) FROM results_items WHERE expired_on IS NOT NULL").fetchone())
    conn.executemany("DELETE FROM findings WHERE finding_id=?", [(f,) for f in owners])
    conn.commit()

    def both(stage: str) -> dict:
        serving = os.path.join(folder, f"serving_{stage}.sqlite")
        if os.path.exists(serving):
            os.remove(serving)
        cloud.build_serving(conn, serving)
        out = {}
        for name, tree in (("fix", fix), ("pre", pre)):
            path = os.path.join(folder, f"read_{stage}_{name}.json")
            subprocess.run([sys.executable, "-I", "-B", os.path.abspath(__file__), "read", tree, db, serving, path], check=True)
            out[name] = json.load(open(path))
        os.remove(serving)
        return out

    res["no_refresh_since"] = both("norefresh")
    results.refresh(conn, today=t, host="server", force=True)
    res["registry_gone_after_refresh"] = conn.execute("SELECT COUNT(*) FROM results_items WHERE gone_on IS NOT NULL").fetchone()[0]
    res["lost_signals_items"] = len(((results.dashboard(conn) or {}).get("year_parts") or {}).get("lost_signals") or {})
    res["refreshed"] = both("refreshed")
    conn.close()
    json.dump(res, open(os.path.join(folder, "sim.json"), "w"), indent=1, default=str)


if __name__ == "__main__":
    mode, args = sys.argv[1], sys.argv[2:]
    {"hosts": hosts, "sim": sim, "read": read}[mode](*args)
    print(mode, "done")
