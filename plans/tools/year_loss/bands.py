"""Dollar bands: how often each size is worked, and what comes back when it is (private copy, aggregates only).
Billers' items only (no owner's signals), skin substitutes and radiation left out (owner, 5 Dec, analysis only)."""
import sys, json, collections, sqlite3
S = sys.argv[1]
sys.path.insert(0, S + "/acc10"); sys.path.insert(0, S + "/an")
from remitwatch import detect, codes
import fam
items = json.load(open(S + "/an/rr_items.json"))
con = sqlite3.connect("file:%s?mode=ro" % (S + "/an/pw/world.sqlite"), uri=True)
F = fam.families(con, [x["fid"] for x in items], codes)
OWNER = set(detect.OWNER_WORK_SIGNALS)
BANDS = [(0, 2500), (2500, 5000), (5000, 10000), (10000, 15000), (15000, 20000), (20000, 30000), (30000, 40000), (40000, 10**12)]
lab = lambda lo, hi: f"${lo//100}-{hi//100}" if hi < 10**11 else f"${lo//100}+"
def band(c):
    for lo, hi in BANDS:
        if lo <= c < hi: return lab(lo, hi)
def table(sel, title):
    print(title)
    print("band | items | flagged $ | worked % (n) | back when worked ($ share) | back without work ($ share) | lost unworked $ | lost unworked n | pending n")
    agg = collections.defaultdict(collections.Counter)
    for x in sel:
        b = band(x["short"]); c = x["cls"].split(":")[0]; a = agg[b]
        a["n"] += 1; a["d"] += x["short"]
        if c == "pending": a["pend"] += 1; continue
        a["fin_n"] += 1
        back = x["rec"] if c in ("recovered", "recovered_corr") else 0
        if x["worked"]:
            a["w_n"] += 1; a["w_d"] += x["short"]; a["w_back"] += back
        else:
            a["u_d"] += x["short"]; a["u_back"] += back
            if c == "lost": a["u_lost_d"] += x["short"]; a["u_lost_n"] += 1
    tot = collections.Counter()
    for lo, hi in BANDS:
        b = lab(lo, hi); a = agg[b]; tot.update(a)
        print(f"{b:9s} | {a['n']:5d} | {a['d']/100:9,.0f} | {a['w_n']/max(a['fin_n'],1):4.0%} ({a['w_n']}) | {a['w_back']/max(a['w_d'],1):4.0%} | {a['u_back']/max(a['u_d'],1):4.0%} | {a['u_lost_d']/100:8,.0f} | {a['u_lost_n']} | {a['pend']}")
    a = tot
    print(f"{'all':9s} | {a['n']:5d} | {a['d']/100:9,.0f} | {a['w_n']/max(a['fin_n'],1):4.0%} ({a['w_n']}) | {a['w_back']/max(a['w_d'],1):4.0%} | {a['u_back']/max(a['u_d'],1):4.0%} | {a['u_lost_d']/100:8,.0f} | {a['u_lost_n']} | {a['pend']}")
base = [x for x in items if x["sig"] not in OWNER and F.get(x["fid"]) == "other" and x["short"] > 0]
y25 = [x for x in base if x["svc"] >= "2025"]
coh = [x for x in y25 if "2025-02" <= (x["deny"] or "")[:7] <= "2025-09"]
table(coh, "A. Services 2025+, payer answers Feb-Sep 2025 (windows closed or nearly so)")
table(y25, "B. All services 2025+ (outcomes so far; pending left out of the shares)")
table([x for x in base if x["svc"] < "2025"], "C. Services before 2025 (no EMA notes or postings: 'worked' is undercounted)")
fam_c = collections.Counter(F.get(x["fid"]) for x in items if x["sig"] not in OWNER)
print("families among billers' items:", dict(fam_c))
