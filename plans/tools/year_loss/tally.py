"""Tally the read of closed money (private; prints aggregates only, never an id).

Usage: python3 -I -B tally.py <scratch an dir> <world.sqlite> <run id> [<run id> ...]
The pilot's run is read too (its items keep their verdicts). A verifier's verdict replaces the first one when it did
not uphold it; an UNSURE the verifier decided takes the verifier's verdict."""
import collections
import json
import os
import sqlite3
import sys

AN, WORLD, RUNS = sys.argv[1], sys.argv[2], sys.argv[3:]
WF = os.path.join(AN, "workflows")   # the session's subagents/workflows folder (one journal.jsonl per run), copied or linked here
PILOT = "wf_97998674-5ac"
full = os.path.join(AN, "full")
read = json.load(open(os.path.join(full, "read_set.json")))["read"]
sc = json.load(open(os.path.join(full, "scope_2025.json")))
lost = json.load(open(os.path.join(full, "lost.json")))
pilot_smp = json.load(open(os.path.join(AN, "verify", "sample.json")))

first, second = {}, {}
for run in [PILOT] + RUNS:
    p = os.path.join(WF, run, "journal.jsonl")
    if not os.path.exists(p):
        continue
    for line in open(p):
        d = json.loads(line)
        if d.get("type") != "result" or not isinstance(d.get("result"), dict):
            continue
        for x in d["result"].get("items") or []:
            (second if "upheld" in x else first)[x["id"]] = x


def final(fid):
    a = first.get(fid)
    if a is None:
        return None
    b = second.get(fid)
    if b is None:
        return dict(a, verified=False)
    if b.get("upheld") and a["verdict"] != "UNSURE":
        return dict(a, verified=True)
    out = dict(a)
    out.update({k: b[k] for k in ("verdict", "cause", "amount_cents", "evidence", "confidence") if k in b})
    if b.get("recoverable_if_worked"):
        out["recoverable_if_worked"] = b["recoverable_if_worked"]
    out["verified"] = True
    out["overturned"] = not b.get("upheld")
    return out


def lost_cents(v, counted):
    if v is None or v["verdict"] in ("NOT_LOST",):
        return 0
    if v["verdict"] == "AMOUNT":
        return int(v.get("amount_cents") or 0)
    return counted            # LOST (UNSURE counted apart)


# population of each stratum (read set v2, 5 Dec: skin substitutes and radiation left out, the owner's call for this
# analysis; the same selection the read set was drawn from)
m = {f: (s, mon, k) for f, s, mon, k in sc}
fam = json.load(open(os.path.join(full, "fam.json")))
pop = collections.defaultdict(list)
for f, (s, mon, k) in m.items():
    if fam.get(f) != "other":
        continue
    if k == "in_lost_list":
        pop["A_2025_yearlist"].append((f, lost[f]))
    elif k == "in_given_up":
        pop["B_2025_givenup_closed"].append((f, s))
    else:
        pop["C_2025_closed_earlier_or_written_off"].append((f, s))
for f, c in lost.items():
    if f in m or fam.get(f) != "other":
        continue
    pop["G_pre2025_big" if c >= 50000 else "H_pre2025_sample"].append((f, c))
size = {f: s for f, (s, mon, k) in m.items()}        # the shortfall, for the size bands (pre-2025: the counted amount)
CUTS = (15000, 20000, 30000, 40000)

print("stratum | population n, $ | read n, $ | LOST $ | AMOUNT $ | NOT_LOST $ | UNSURE $ | lost share of read $ | est. lost $ in population")
tot_pop = tot_est = 0
by_cause = collections.Counter()
by_cause_d = collections.Counter()
rec = collections.Counter()
for st in sorted(pop):
    P = pop[st]
    pn, pd = len(P), sum(c for _, c in P)
    got = [(f, c, final(f)) for f, c in P if final(f) is not None]
    rn, rd = len(got), sum(c for f, c, v in got)
    agg = collections.Counter()
    for f, c, v in got:
        agg[v["verdict"]] += c if v["verdict"] != "AMOUNT" else c
        if v["verdict"] in ("NOT_LOST", "AMOUNT"):
            by_cause[(st[0], v["cause"])] += 1
            by_cause_d[(st[0], v["cause"])] += c - lost_cents(v, c)
        if v["verdict"] in ("LOST", "AMOUNT"):
            rec[(st[0], v.get("recoverable_if_worked"))] += lost_cents(v, c)
    confirmed = sum(lost_cents(v, c) for f, c, v in got if v["verdict"] != "UNSURE")
    unsure = sum(c for f, c, v in got if v["verdict"] == "UNSURE")
    decided = rd - unsure
    share = confirmed / decided if decided else 0
    est = (sum(c for f, c, v in got if v["verdict"] != "UNSURE" and False) +
           (confirmed if rn == pn else share * pd))
    tot_pop += pd
    tot_est += est
    print(f"{st} | {pn}, {pd/100:,.0f} | {rn}, {rd/100:,.0f} | {agg['LOST']/100:,.0f} | {agg['AMOUNT']/100:,.0f} | "
          f"{agg['NOT_LOST']/100:,.0f} | {unsure/100:,.0f} | {share:.0%} | {est/100:,.0f}")
print(f"all | {tot_pop/100:,.0f} | est. lost {tot_est/100:,.0f}")
print("not lost or another amount, by stratum letter and cause (n, $ not lost):")
for k, v in sorted(by_cause_d.items(), key=lambda kv: -kv[1]):
    print("  ", k, by_cause[k], f"{v/100:,.0f}")
print("confirmed lost by recoverable_if_worked ($):")
for k, v in sorted(rec.items()):
    print("  ", k, f"{v/100:,.0f}")
print("confirmed lost under each size cutoff, 2025+ strata read in full (A, B, C) and pre-2025 (G + H read):")
for era, sts in (("2025+", ("A", "B", "C")), ("pre-2025 read", ("G", "H"))):
    rows = [(f, c, final(f)) for st in pop if st[0] in sts for f, c in pop[st] if final(f) is not None]
    for cut in CUTS + (10 ** 12,):
        sel = [(f, c, v) for f, c, v in rows if size.get(f, c) < cut and v["verdict"] != "UNSURE"]
        conf = [(f, c, v) for f, c, v in sel if lost_cents(v, c) > 0]
        print(f"   {era} under {'all' if cut >= 10 ** 12 else '$' + str(cut // 100)}: counted {len(sel)} items "
              f"${sum(c for _, c, _ in sel)/100:,.0f}; confirmed lost {len(conf)} items ${sum(lost_cents(v, c) for _, c, v in conf)/100:,.0f}")
print("verdicts so far:", len([f for f in read if final(f)]), "of", len(read), "| verified:", sum(1 for f in read if (final(f) or {}).get("verified")),
      "| overturned:", sum(1 for f in read if (final(f) or {}).get("overturned")))
