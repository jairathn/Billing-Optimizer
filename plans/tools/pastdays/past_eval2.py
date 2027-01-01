"""past_eval2.py FULL OUTNAME OLD.json NEW.json …: private. The services of past_eval.py's outputs, sorted once more by what the files could show on the day: the same yardstick for the rules before and after.
Left out of the score, each counted: not sent yet or no trace in any file; the patient's own part that day (the insurer moved it later by itself); an insurer that raised its usual price by itself; a service staff had written off;
the visit add-on G2211 (one question for the owner). Shown: on a list that day, or the same insurer's question on the claim's other row; or on the list until the last day the insurer's confirmed limit gives (told apart)."""
import os, collections, json, sqlite3, sys
PRIV = os.environ.get("RW_PRIV", "/root/rw-priv")       # the private folder the worlds stand in
FULL, NAME = sys.argv[1:3]; FILES = sys.argv[3:]
sys.path.insert(0, os.environ.get("RW_MAIN", "/root/rw-main")); sys.dont_write_bytecode = True
from remitwatch import codes
f = sqlite3.connect(f"file:{FULL}/world.sqlite?mode=ro", uri=True); f.row_factory = sqlite3.Row
iso = lambda q: None if not q else q[:10] if "-" in q else f"{q[:4]}-{q[4:6]}-{q[6:8]}"
grp = {}
def G(n):
    if n not in grp: grp[n] = codes.normalize_payer(n or "")
    return grp[n][0]
adj = collections.defaultdict(list)
for lk, g, r, a in f.execute("SELECT line_key, group_code, reason_code, amount_cents FROM adjustments WHERE line_key IS NOT NULL"): adj[lk].append((g, r, a))
S = collections.defaultdict(list); price = collections.defaultdict(list)
for l in f.execute("""SELECT l.line_key lk, substr(l.patient_control_number,1,9) b, COALESCE(NULLIF(l.service_date,''), cl.statement_from) s, COALESCE(NULLIF(l.original_procedure_code,''), l.procedure_code) x, l.allowed_cents al, l.paid_units u,
        l.paid_cents pd, cl.claim_status_code st, t.payment_date d, t.payer_name n FROM lines l JOIN claims cl ON cl.claim_key=l.claim_key JOIN transactions t ON t.transaction_key=l.transaction_key
        WHERE COALESCE(t.superseded,0)=0 AND COALESCE(l.charge_cents,0)<>0"""):
    if not (l["x"] and l["s"]): continue
    S[(l["b"], l["s"][:10], l["x"])].append(l)
    if (l["al"] or 0) > 0 and l["st"] in ("1", "19"): price[(G(l["n"]), l["x"], l["s"][:4])].append((l["d"], round(l["al"] / max(1, l["u"] or 1))))
trace = {}
for b, sv, x, z in f.execute("""SELECT substr(c.patient_control_number,1,9), COALESCE(NULLIF(l.service_date,''), c.service_date), l.procedure_code, c.bht_created FROM lines_837 l JOIN claims_837 c ON c.claim_837_key=l.claim_837_key"""):
    z = iso(z); k = (b, (iso(sv) or "")[:10], x)
    if z and z < trace.get(k, "9999"): trace[k] = z
for b, sv, x, z in f.execute("SELECT bill, svc, cpt, first_charge_posted FROM ema_lines WHERE bill IS NOT NULL AND first_charge_posted IS NOT NULL"):
    k = (b, sv, x)
    if z[:10] < trace.get(k, "9999"): trace[k] = z[:10]
SCORE = ("refused or $0, paid later", "paid more later", "paid more later, by itself", "second insurer paid later", "unanswered 45 days, paid later", "no claim on file, paid later")
FOUND = ("work_now", "waiting", "cant_check", "verdict waiting"); SHARE = ("1", "2", "3", "187")
def why(k, r, T):
    """Why nobody could have asked on that day, or None."""
    b, s, x = k; L = S.get(tuple(k), ()); before = [l for l in L if l["d"] <= T]
    if x == "G2211": return "the add-on G2211"
    if not before:
        z = trace.get(tuple(k))
        if z is None: return "no trace in any file"
        if z > T: return "not sent yet"
        return None
    if r["kind"] == "paid more later, by itself" or (r["kind"] == "refused or $0, paid later" and r["before"] <= 0):
        last = max(l["d"] for l in before if l["st"] != "22") if any(l["st"] != "22" for l in before) else None
        now = [l for l in before if l["d"] == last and l["st"] != "22"]
        pr = sum(c for l in now for g, rr, c in adj.get(l["lk"], ()) if g == "PR" and rr in SHARE)
        other = [(g, rr) for l in now for g, rr, c in adj.get(l["lk"], ()) if c > 0 and not (g == "PR" and rr in SHARE) and rr not in ("45", "253", "144", "59", "237")]
        if now and not other:
            same = codes.normalize_payer(now[0]["n"] or "")[0] == r.get("by") or r["kind"] == "paid more later, by itself"
            if pr >= 0.9 * r["after"]: return "the patient's own part that day" if same else None
            l = now[0]; per = round((l["al"] or 0) / max(1, l["u"] or 1))
            seen = [a for d, a in price.get((G(l["n"]), x, s[:4]), ()) if d <= T]
            if per and len(seen) >= 3:
                top, n = collections.Counter(seen).most_common(1)[0]
                if n >= 0.5 * len(seen) and per >= 0.97 * top: return "at its usual price that day"
    return None
# who a bill's patient is, and the services of each patient by day and code: a payment on another claim number, taken back once this one is paid, is no new money
who = {}
for b, la, fi in f.execute("SELECT substr(patient_control_number,1,9), UPPER(TRIM(patient_last)), UPPER(TRIM(patient_first)) FROM claims WHERE patient_last IS NOT NULL"): who.setdefault(b, (la, fi))
P = collections.defaultdict(set)
for (b, sv, x) in S: P[(who.get(b), sv, x)].add(b)
def elsewhere(k, r, T):
    """The same company had paid the service on another claim number that day, and took that back later."""
    b, sv, x = k
    for o in P.get((who.get(b), sv, x), ()) if who.get(b) else ():
        if o == b: continue
        L = [l for l in S[(o, sv, x)] if G(l["n"]) == r.get("by")]
        if sum((l["pd"] or 0) for l in L if l["d"] <= T) > 100 and sum((l["pd"] or 0) for l in L if l["d"] > T) < -100: return True
    return False
def worlds(path):
    """What ModMed showed of a service on the day, by the day's own world."""
    w = sqlite3.connect(f"file:{PRIV}/p_{path.split('/')[-1].split('_')[1]}/world.sqlite?mode=ro", uri=True)
    return {(b, sv, x): (pat or 0, bal or 0) for b, sv, x, pat, bal in w.execute("SELECT bill, svc, cpt, SUM(COALESCE(pat_paid_joined,0)), SUM(COALESCE(balance,0)) FROM ema_lines WHERE bill IS NOT NULL GROUP BY 1,2,3")}
new_state = {}
for p in FILES:
    if "_new_" in p:
        d = json.load(open(p))
        for r in d["rows"]: new_state[(d["T"], tuple(r["k"]))] = (r["w"], r["sr"])
out = {}
for p in FILES:
    d = json.load(open(p)); T = d["T"]; C = collections.defaultdict(lambda: [0, 0]); miss = []
    M = worlds(p); rows_by = collections.defaultdict(set)
    for r in d["rows"]:
        if r["w"] in FOUND: rows_by[(r["k"][0], r.get("by"))].add(tuple(r["k"]))
    asked = {r["k"][0] for r in d["rows"] if r["w"] in FOUND and r["sig"] == "SECONDARY_NOT_BILLED"}
    for r in d["rows"]:
        if r["kind"] not in SCORE: continue
        k = tuple(r["k"]); w = why(k, r, T)
        if not w:
            n = new_state.get((T, k), (r["w"], r["sr"]))
            if r["w"] in FOUND: w = "SHOWN"
            elif r["kind"] == "second insurer paid later" and k[0] in asked: w = "SHOWN on the claim's other row"
            elif r["kind"].startswith("paid more later") and rows_by.get((k[0], r.get("by")), set()) - {k}: w = "SHOWN on the claim's other row"
            elif r["w"] == "expired" and n[0] == "expired": w = "SHOWN until the insurer's last day"
            elif M.get(k, (0, 1))[0] >= 0.9 * r["after"] and M.get(k, (0, 1))[1] <= 100: w = "the patient had paid it"
            elif elsewhere(k, r, T): w = "paid that day on another claim number"
            elif r["w"] == "accepted" and str(r["sr"] or "").startswith("staff"): w = "written off by staff"
            else: w = "MISSED"; miss.append(r)
        C[w][0] += 1; C[w][1] += r["after"]
    sh = [C[x] for x in C if x.startswith("SHOWN")]; n = sum(x[0] for x in sh); c = sum(x[1] for x in sh); m = C["MISSED"]
    print(f"{p.split('/')[-1][3:-5]:16} {T}: shown {n} of {n + m[0]} = {n / max(1, n + m[0]):.1%}; ${c/100:,.0f} of ${(c + m[1])/100:,.0f} = {c / max(1, c + m[1]):.1%} | " + "; ".join(f"{x} {v[0]} ${v[1]/100:,.0f}" for x, v in sorted(C.items())))
    out[p.split("/")[-1]] = miss
json.dump(out, open(NAME, "w"))
