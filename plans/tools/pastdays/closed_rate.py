"""closed_rate.py NAME…: private. For each rule that calls a service finished: on past days, how many recent services it had finished, and how many of them an insurer paid afterwards (more than it had by then). Each service once per rule. Counts and dollars."""
import os
PRIV = os.environ.get("RW_PRIV", "/root/rw-priv")
import json, sqlite3, sys, glob, hashlib
from collections import defaultdict, Counter
import datetime as dt
SHOW = None; names = []
for a in sys.argv[1:]:
    if a.startswith("show="): SHOW = a[5:]
    else: names.append(a)
c = sqlite3.connect(f"file:{PRIV}/m_u7/world.sqlite?mode=ro", uri=True)
P = defaultdict(list)
for b, s, x, ox, pd, on, st in c.execute("""SELECT substr(l.patient_control_number,1,9), COALESCE(NULLIF(l.service_date,''), cl.statement_from), l.procedure_code, l.original_procedure_code, l.paid_cents, COALESCE(cl.payment_date, t.payment_date), cl.claim_status_code
      FROM lines l JOIN claims cl ON cl.claim_key=l.claim_key JOIN transactions t ON t.transaction_key=cl.transaction_key WHERE COALESCE(t.superseded,0)=0 AND COALESCE(l.paid_cents,0)<>0"""):
    P[b, (s or "")[:10], x].append((on or "", pd, st))
    if ox and ox != x: P[b, (s or "")[:10], ox].append((on or "", pd, st))
h = lambda b: hashlib.sha256((b or "").encode()).hexdigest()[:6]
N, M, D = defaultdict(set), defaultdict(dict), Counter()
rank = {"work_now": 0, "waiting": 1, "cant_check": 2}
for n in names:
    j = json.load(open(f"{PRIV}/o0101/cl_{n}.json")); T = j["T"]; lo = (dt.date.fromisoformat(T) - dt.timedelta(365)).isoformat()
    best = {}
    for fid, sig, cat, ws, sr, b, s, x, ox, pd_, sh, ch, carc, rarc, g, kind, ck, lk in j["rows"]:
        k = (b, (s or "")[:10], ox or x)
        if k not in best or rank.get(ws, 5) < rank.get(best[k][0], 5): best[k] = (ws, sr, sig, pd_, sh, x, g, kind, carc)
    for k, (ws, sr, sig, pd_, sh, x, g, kind, carc) in best.items():
        if ws not in ("done", "expired", "accepted") or (pd_ or "") < lo or not k[2]: continue
        r = (ws, sr); N[r].add(k)
        after = [q for q in P.get(k, ()) if q[0] > T]; a = sum(q[1] for q in after); before = sum(q[1] for q in P.get(k, ()) if q[0] <= T)
        if not any(q[2] == "22" for q in after) and before > 0: a -= before       # (the whole answer printed again)
        if a > 100: M[r][k] = max(a, M[r].get(k, (0,))[0] if k in M[r] else 0), sig, g, carc, n
for r in sorted(N, key=lambda r: -len(M[r]) / max(1, len(N[r]))):
    if len(N[r]) < 3: continue
    print(f"{r[0]:9s} {str(r[1]):34s} finished {len(N[r]):5d}, paid later {len(M[r]):4d} = {len(M[r])/len(N[r]):.1%}  ${sum(v[0] for v in M[r].values())/100:,.2f}")
if SHOW:
    for r in N:
        if r[1] in SHOW.split(","):
            for k, v in sorted(M[r].items(), key=lambda kv: -kv[1][0]): print("  ", r[1], h(k[0]), k[1][:7], k[2], f"${v[0]/100:.2f}", *v[1:])
