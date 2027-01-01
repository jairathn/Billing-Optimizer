"""past_eval.py PAST FULL T OUT [all|train|test]: private. What insurers paid after T on services that at T stood refused, short-paid, taken back, with a second insurer's share open or unanswered for 45 days, beside what the site said of
each on T. Counts and dollars; OUT holds the services (private). Left out of the score, and counted apart: what was paid in full on T (an insurer paid twice), what was not due yet, what was sent after T."""
import os, collections, datetime as dt, hashlib, json, sqlite3, sys, time
P, F, T, OUT = sys.argv[1:5]; HALF = sys.argv[5] if len(sys.argv) > 5 else "all"; t0 = time.time()
half = lambda b: "train" if hashlib.sha256(("half|" + b).encode()).digest()[0] % 2 == 0 else "test"      # by claim: what I read while fixing, and what I only measure
sys.path.insert(0, os.environ.get("RW_MAIN", "/root/rw-main")); sys.dont_write_bytecode = True
from remitwatch import codes
f = sqlite3.connect(f"file:{F}/world.sqlite?mode=ro", uri=True); f.row_factory = sqlite3.Row
p = sqlite3.connect(f"file:{P}/world.sqlite?mode=ro", uri=True); p.row_factory = sqlite3.Row
D45 = (dt.date.fromisoformat(T) - dt.timedelta(45)).isoformat()
grp = {}
def G(n):
    if n not in grp: grp[n] = codes.normalize_payer(n or "")
    return grp[n]
fam = lambda g: (g or "").split(" ")[0].split("/")[0].upper()         # the company, for "the same payer": Humana and Humana Medicare Advantage are two plans, kept apart below by the order they answered in
iso = lambda q: None if not q else q[:10] if "-" in q else f"{q[:4]}-{q[4:6]}-{q[6:8]}"
S = collections.defaultdict(list); adj = collections.defaultdict(list)
for lk, g, r, a in f.execute("SELECT line_key, group_code, reason_code, amount_cents FROM adjustments WHERE line_key IS NOT NULL"): adj[lk].append((g, r, a))
for l in f.execute("""SELECT l.line_key lk, l.claim_key ck, substr(l.patient_control_number,1,9) b, COALESCE(NULLIF(l.service_date,''), cl.statement_from) s, COALESCE(NULLIF(l.original_procedure_code,''), l.procedure_code) x, l.charge_cents ch,
        l.paid_cents pd, cl.claim_status_code st, t.payment_date d, t.payer_name n FROM lines l JOIN claims cl ON cl.claim_key=l.claim_key JOIN transactions t ON t.transaction_key=l.transaction_key
        WHERE COALESCE(t.superseded,0)=0 AND COALESCE(l.charge_cents,0)<>0"""):
    if l["x"] and l["s"]: S[(l["b"], l["s"][:10], l["x"])].append(l)
sent, sends = {}, collections.defaultdict(list)
for b, z, resp in f.execute("SELECT substr(patient_control_number,1,9), bht_created, payer_resp FROM claims_837"):
    z = iso(z); sends[b].append(z)
    if z and z < sent.setdefault(b, {}).get(resp, "9999"): sent[b][resp] = z
posted = {}
for b, sv, cp, fc in f.execute("SELECT bill, svc, cpt, first_charge_posted FROM ema_lines WHERE bill IS NOT NULL AND first_charge_posted IS NOT NULL"):
    for kk in ((b, sv, cp), (b, sv)):
        if fc[:10] < posted.get(kk, "9999"): posted[kk] = fc[:10]
PRS = ("1", "2", "3", "187", "204", "96", "49")
R = []
for k, L in S.items():
    b, s, x = k
    if HALF != "all" and half(b) != HALF: continue
    if x in ("77600", "96904", "99024", "BONUS") or s > T: continue
    before, after = [l for l in L if l["d"] <= T], [l for l in L if l["d"] > T]
    a = sum(l["pd"] or 0 for l in after)
    if a <= 100: continue
    q = {"a": a, "b": sum(l["pd"] or 0 for l in before), "lk": [l["lk"] for l in before], "ck": {l["ck"] for l in before}, "ch": max([l["ch"] or 0 for l in before], default=0), "co": collections.Counter(), "grp": None,
         "d_a": min((l["d"] for l in after if (l["pd"] or 0) > 0), default=None)}
    if before:
        last = max(l["d"] for l in before); q["grp"] = G(next(l["n"] for l in before if l["d"] == last))[0]
        for l in before:
            if l["d"] == last:
                for g, r, c in adj.get(l["lk"], ()): q["co"][f"{g}{r}"] += c
        pr = lambda ls: sum(c for l in ls for g, r, c in adj.get(l["lk"], ()) if g == "PR" and r in PRS)
        payers = [G(l["n"])[0] for l in sorted(before, key=lambda l: (l["d"], l["lk"])) if (l["pd"] or 0) > 0 or l["st"] in ("1", "19")] or [G(before[0]["n"])[0]]
        net = collections.Counter()
        for l in before: net[G(l["n"])[0]] += l["pd"] or 0
        first = next((g for g in payers if net[g] > 0), payers[0]); q["first"] = first
        due = net[first] + pr([l for l in before if G(l["n"])[0] == first])
        q["open"] = due - q["b"]
        later = collections.Counter()
        for l in after: later[G(l["n"])[0]] += l["pd"] or 0
        who = max(later, key=lambda g: later[g]); q["by"] = who
        share0 = pr([l for l in before if l["d"] == last])
        if q["b"] <= 0 and share0 > 0 and not any(g in ("CO", "OA", "PI") and r not in ("45", "253", "144", "23", "59", "237") and c > 0 for l in before if l["d"] == last for g, r, c in adj.get(l["lk"], ())):
            q["a"] = min(a, share0); kind = "second share under 45 days" if last > D45 else "second insurer paid later" if any(l["st"] in ("2", "20", "3", "21") for l in after if (l["pd"] or 0) > 0) else "refused or $0, paid later"
        elif q["b"] <= 0: kind = "refused or $0, paid later"
        elif who != first:
            fd = max(l["d"] for l in before if G(l["n"])[0] == first and (l["pd"] or 0) > 0)
            kind = "paid in full by then (paid twice later)" if q["open"] <= 100 else "second share under 45 days" if fd > D45 else "second insurer paid later"
            if kind == "second insurer paid later": q["a"] = min(a, q["open"])        # (what came above the share left then was paid twice)
        else:
            back = any(l["st"] == "22" for l in after)
            if not back and a <= q["b"] + 100: kind = "paid in full by then (paid twice later)"
            else:
                if not back: q["a"] = a - q["b"]
                kind = "a small repricing" if q["a"] < 0.03 * q["b"] else "paid more later"
                if kind == "paid more later" and not any(z and last < z <= q["d_a"] for z in sends.get(b, ())): kind = "paid more later, by itself"
    else:
        z = sent.get(b, {}).get("P") or sent.get(b, {}).get("S"); q["open"] = None
        if not z: z = posted.get((b, s, x)) or posted.get((b, s))       # (its claim file never came: the day ModMed posted the charge)
        kind = "sent after T" if z and z > T else "answer due" if z and z > D45 else "unanswered 45 days, paid later" if z else "no claim on file, paid later"
    R.append((k, q, kind))
by_lk, by_ck, by_b = {}, {}, collections.defaultdict(list)
O = {"work_now": 0, "waiting": 1, "cant_check": 2, "done": 4, "accepted": 5, "expired": 3}
for r in p.execute("SELECT finding_id, signal, category, work_state w, state_rule sr, line_key, claim_key, substr(patient_control_number,1,9) b, procedure_code x, original_procedure_code ox, shortfall_cents, evidence FROM findings WHERE stale=0"):
    i = dict(r)
    if i["line_key"]: by_lk.setdefault(i["line_key"], []).append(i)
    if i["claim_key"] and not i["line_key"]: by_ck.setdefault(i["claim_key"], []).append(i)
    if i["b"]: by_b[i["b"]].append(i)
# an item that hangs on ModMed's claim: its bill number there may be missing, so it is found by the person, the day and the code (1 Jan 2027: a listed visit was counted as missed)
by_ema = collections.defaultdict(list); pd_b = collections.defaultdict(set)
if p.execute("SELECT 1 FROM sqlite_master WHERE name='ema_lines'").fetchone():
    for pk, d_, b_ in p.execute("SELECT DISTINCT person_key, service_date, substr(patient_control_number,1,9) FROM claims_837 WHERE person_key IS NOT NULL"): pd_b[(pk, d_)].add(b_)
    for r in p.execute("SELECT f.finding_id, f.signal, f.category, f.work_state w, f.state_rule sr, f.line_key, f.claim_key, NULL b, f.procedure_code x, f.original_procedure_code ox, f.shortfall_cents, f.evidence, e.person, e.svc, e.cpt "
                       "FROM findings f JOIN (SELECT DISTINCT link, person, svc, cpt FROM ema_lines) e ON e.link=f.ema_link WHERE f.stale=0 AND f.ema_link IS NOT NULL"):
        if r["x"] in (None, r["cpt"]):
            for b_ in pd_b.get((r["person"], r["svc"]), ()): by_ema[(b_, r["svc"], r["cpt"])].append(dict(r))
V = {}
if p.execute("SELECT 1 FROM sqlite_master WHERE name='claim_verdicts'").fetchone():
    for v in p.execute("SELECT bill, verdict, why FROM claim_verdicts WHERE bill IS NOT NULL"): V.setdefault(v["bill"], (v["verdict"], v["why"]))
def seen(k, q):
    got = [i for lk in q["lk"] for i in by_lk.get(lk, ())] + [i for ck in q["ck"] for i in by_ck.get(ck, ())]
    got += [i for i in by_b.get(k[0], ()) if (i["x"] == k[2] or i["ox"] == k[2] or not i["x"] or k[2] in (i["evidence"] or ""))]
    got += by_ema.get((k[0], k[1], k[2]), [])
    return min(got, key=lambda i: O.get(i["w"], 6)) if got else None
T_ = collections.defaultdict(lambda: [0, 0]); out = []
for k, q, kind in R:
    i = seen(k, q); v = V.get(k[0]); w = i["w"] if i else ("verdict " + v[0] if v else "nothing")
    T_[(kind, w)][0] += 1; T_[(kind, w)][1] += q["a"]
    out.append({"k": k, "kind": kind, "w": w, "sig": i["signal"] if i else None, "sr": i["sr"] if i else (v[1] if v else None), "fid": i["finding_id"] if i else None, "after": q["a"], "before": q["b"], "open": q["open"],
                "co": dict(q["co"]), "grp": q["grp"], "by": q.get("by")})
json.dump({"T": T, "past": P, "rows": out}, open(OUT, "w"))
SCORE = ("refused or $0, paid later", "paid more later", "paid more later, by itself", "second insurer paid later", "unanswered 45 days, paid later", "no claim on file, paid later")
FOUND = ("work_now", "waiting", "cant_check", "verdict waiting")
for kd in sorted({a for a, _ in T_}, key=lambda a: (a not in SCORE, SCORE.index(a) if a in SCORE else 0, a)):
    n = sum(v[0] for (a, _), v in T_.items() if a == kd); c = sum(v[1] for (a, _), v in T_.items() if a == kd)
    ok = sum(v[0] for (a, w), v in T_.items() if a == kd and w in FOUND), sum(v[1] for (a, w), v in T_.items() if a == kd and w in FOUND)
    print(("" if kd in SCORE else "   (left out) ") + f"{kd}: {n} services, ${c/100:,.0f} later" + (f"; shown {ok[0]/n:.1%}, {ok[1]/max(1, c):.1%} of dollars" if kd in SCORE else "") + " |",
          "; ".join(f"{w} {v[0]} ${v[1]/100:,.0f}" for (a, w), v in sorted(T_.items(), key=lambda z: -z[1][1]) if a == kd))
L = [r for r in out if r["kind"] in SCORE]; ok = [r for r in L if r["w"] in FOUND]
print(f"IN ALL {HALF} {T}: {len(L)} services, ${sum(r['after'] for r in L)/100:,.0f} came later; shown on that day {len(ok)} (${sum(r['after'] for r in ok)/100:,.0f}) = {len(ok)/max(1,len(L)):.1%} by services, "
      f"{sum(r['after'] for r in ok)/max(1,sum(r['after'] for r in L)):.1%} by dollars | {time.time()-t0:.0f} s")
if HALF == "test": sys.exit(0)
M = collections.defaultdict(lambda: [0, 0])
for r in L:
    if r["w"] in FOUND: continue
    top = max(((c, a) for c, a in r["co"].items() if c not in ("CO45", "CO253", "PR1", "PR2", "PR3", "OA23")), key=lambda z: abs(z[1]), default=("-", 0))[0]
    z = M[(r["kind"], r["w"], r["sig"] or "-", r["sr"] or "-", top, r["grp"] or "-")]; z[0] += 1; z[1] += r["after"]
print("NOT SHOWN, by what the site said:")
for k, v in sorted(M.items(), key=lambda z: -z[1][1])[:45]: print(f"  {v[0]:4d} ${v[1]/100:9,.2f}", " | ".join(k))
