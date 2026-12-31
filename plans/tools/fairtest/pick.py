"""pick.py TREE STORE CUT DAY SEED N OUT [more]: the test on new files, its second figure: which services could still bring money, picked from the raw rows before anything is judged.
TREE is a checkout (only its payer names are used), STORE a private copy of the store after a run, DAY the day of the run. CUT says which remittances are new: the store the rules were tuned on (every
remittance it does not hold is new, whatever its date), or the first day of the new ones. How the picks are read: README.md.
From the remittance lines, the claim files and ModMed's reports alone, by billing's own rules, never by the site's:
  A  answered by a new remittance, nobody paid it and nothing of it is the patient's deductible, coinsurance or copay
  B  answered by a new remittance, paid, and its newest answer took money for a reason that is not routine
  C  answered by a new remittance of one payer that allowed under 80% of what it usually allows for the code and its units (its middle over the last year; half of that for a day's second procedure, CO-59)
  D  the first payer left a share 45 to 330 days before the newest remittance, a second insurer is on file, no other payer has answered or paid and ModMed does not show the patient paid it
  E  a claim sent 45 to 330 days before the newest remittance that no remittance answers; ModMed shows no insurer's payment for the same person, day and code, and either it is still open there,
     or somebody wrote it off, or the whole charge was taken off as contractual with nobody paying a cent
  F  a payment the insurer kept back at payment level in a new remittance (an entry naming our claim, no reversal on the claim itself), of a service nobody pays any more
  H  a charge ModMed holds for an insurer, 45 to 330 days old and still open or written off, that no claim file and no remittance holds
Services the site shows (work now, waiting, "can't be checked") are set beside it by its own items; the rest is where a miss can hide: the 20 dearest are read in full, and N at random
(the seed is given beforehand). Prints counts and dollars only. OUT holds claim numbers: keep it in a private folder, never in the repository."""
import collections, datetime as dt, json, random, re, sqlite3, statistics, sys, time
TREE, STORE, CUT, DAY, SEED, N, OUT = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5]), int(sys.argv[6]), sys.argv[7]
sys.path.insert(0, TREE); sys.dont_write_bytecode = True
from remitwatch import codes
t0 = time.time()
c = sqlite3.connect(f"file:{STORE}?mode=ro", uri=True)
if re.fullmatch(r"\d{4}-\d\d-\d\d", CUT): NEW, CUT_ARG = "t.payment_date >= ?", (CUT,)
else:
    c.execute("ATTACH ? AS old", (f"file:{CUT}?mode=ro",)); NEW, CUT_ARG = "t.transaction_key NOT IN (SELECT transaction_key FROM old.transactions)", ()
    CUT = (dt.date.fromisoformat(c.execute("SELECT MAX(payment_date) FROM old.transactions WHERE payment_date <= ?", (DAY,)).fetchone()[0][:10]) + dt.timedelta(1)).isoformat()
ROUTINE = {("CO", "45"), ("CO", "253"), ("PR", "1"), ("PR", "2"), ("PR", "3"), ("OA", "23"), ("CO", "23"), ("CO", "24"), ("CO", "44"), ("CO", "237"), ("CO", "144"), ("OA", "253"), ("PI", "253"), ("PR", "253"),
           ("CO", "59"), ("OA", "94"), ("CO", "94"), ("OA", "18"), ("CO", "18"), ("PI", "45"), ("OA", "45"), ("PR", "187"), ("OA", "187")}
HIDE = {"77600", "96904"}                                       # (the owner set these aside)
Q = """SELECT l.line_key, l.claim_key, l.patient_control_number, COALESCE(NULLIF(l.service_date,''), cl.statement_from), COALESCE(NULLIF(l.original_procedure_code,''), l.procedure_code),
              t.payment_date, t.payer_name, l.paid_cents, l.charge_cents, cl.claim_status_code, cl.crossover_carrier_name, cl.claim_filing_indicator, CAST(COALESCE(NULLIF(l.paid_units,0), l.original_units, 1) AS INT), cl.patient_id
       FROM lines l JOIN claims cl ON cl.claim_key = l.claim_key JOIN transactions t ON t.transaction_key = l.transaction_key WHERE COALESCE(t.superseded,0)=0"""
key = lambda pcn, day, code: (str(pcn or "")[:9], str(day or "")[:10], str(code or ""))
newest = {key(r[2], r[3], r[4]) for r in c.execute(Q + " AND " + NEW, CUT_ARG)}
FEED = c.execute("SELECT MAX(payment_date) FROM transactions WHERE payment_date <= ? AND COALESCE(superseded,0)=0", (DAY,)).fetchone()[0]
back = lambda n: (dt.date.fromisoformat(FEED[:10]) - dt.timedelta(n)).isoformat()
FROM, TO = back(330), back(45)
second = {(b, s, x) for b, s, x in c.execute("SELECT bill, svc, cpt FROM ema_lines WHERE COALESCE(secondary_payer,'')<>''")}
fresh = set(newest)
newest |= {k for k in (key(r[2], r[3], r[4]) for r in c.execute(Q + " AND t.payment_date BETWEEN ? AND ? AND l.paid_cents > 0", (FROM, TO))) if k in second}
paid_ema = collections.defaultdict(set)
bill_of = {}
for link, b in c.execute("SELECT link, bill FROM ema_lines"): bill_of.setdefault(link, b)
for link, s, x, g in c.execute("SELECT link, svc, cpt, payer_group FROM ema_line_payments WHERE ins_paid > 0"):
    if bill_of.get(link): paid_ema[(str(bill_of[link])[:9], s, x)].add(g)
# EMA's books on each service: what insurers paid without a remittance of ours, what is still open, the center's own claims (a set of books of its own)
books = {}
for b, s, x, ip, no835, bal, fac, wo, pat in c.execute("SELECT bill, svc, cpt, ins_paid, ins_paid_no835, balance, facility, nonroutine, pat_paid_joined FROM ema_lines"):
    k = (str(b or "")[:9], s, x); o = books.setdefault(k, [0, 0, 0, 0, 0, 0])
    for i, v in enumerate((ip, no835, bal, 1 if fac else 0, wo, pat)): o[i] += v or 0
rows = collections.defaultdict(list)
bills = sorted({k[0] for k in newest})
c.execute("ATTACH ':memory:' AS m"); c.execute("CREATE TABLE m.p (p TEXT PRIMARY KEY)"); c.execute("CREATE TABLE m.b (b TEXT PRIMARY KEY)"); c.executemany("INSERT OR IGNORE INTO m.b VALUES (?)", [(b,) for b in bills])
for r in c.execute(Q + " AND substr(l.patient_control_number,1,9) IN (SELECT b FROM m.b)"):
    k = key(r[2], r[3], r[4])
    if k in newest: rows[k].append(r)
for k in [k for k in rows if not k[1]]:
    dated = {str(r[3] or "")[:10] for r in c.execute(Q + " AND substr(l.patient_control_number,1,9)=? AND COALESCE(NULLIF(l.original_procedure_code,''), l.procedure_code)=?", (k[0], k[2]))} - {""}
    if len(dated) == 1:
        k2 = (k[0], dated.pop(), k[2]); had = {r[0] for r in rows.get(k2, ())}
        rows[k2] += [r for r in rows[k] if r[0] not in had]
        if k in fresh: fresh.add(k2)
        if not had:
            for r in c.execute(Q + " AND substr(l.patient_control_number,1,9)=?", (k[0],)):
                if key(r[2], r[3], r[4]) == k2: rows[k2].append(r)
    del rows[k]
# a payer's answer to a whole claim, with no service lines, answers every service of the bill
whole = collections.defaultdict(list)
for b, d, who_, paid, st in c.execute("""SELECT substr(cl.patient_control_number,1,9), t.payment_date, t.payer_name, cl.paid_cents, cl.claim_status_code FROM claims cl JOIN transactions t ON t.transaction_key=cl.transaction_key
        WHERE COALESCE(t.superseded,0)=0 AND NOT EXISTS (SELECT 1 FROM lines l WHERE l.claim_key=cl.claim_key)"""): whole[b].append((d or "", who_, paid or 0, st))
adj = collections.defaultdict(list)
c.execute("CREATE TABLE m.k (k TEXT PRIMARY KEY)"); c.executemany("INSERT OR IGNORE INTO m.k VALUES (?)", [(r[0],) for v in rows.values() for r in v])
for lk, g, x, a in c.execute("SELECT line_key, group_code, reason_code, amount_cents FROM adjustments WHERE line_key IN (SELECT k FROM m.k)"): adj[lk].append((g, str(x), a or 0))
clm = collections.defaultdict(list)
c.execute("CREATE TABLE m.ck (k TEXT PRIMARY KEY)"); c.executemany("INSERT OR IGNORE INTO m.ck VALUES (?)", [(r[1],) for v in rows.values() for r in v])
for ck, g, x, a in c.execute("SELECT claim_key, group_code, reason_code, amount_cents FROM adjustments WHERE line_key IS NULL AND claim_key IN (SELECT k FROM m.ck)"): clm[ck].append((g, str(x), a or 0))
print("services answered since the cut", len(rows), round(time.time() - t0), "s")
grp = {}
def g_of(p):
    if p not in grp:
        try: x = codes.normalize_payer(p); grp[p] = x if isinstance(x, str) else str(x[0] if isinstance(x, (tuple, list)) else x)
        except Exception: grp[p] = str(p)
    return grp[p]
# what each payer usually allows for a code, from its own paid lines of the last year (raw)
usual = collections.defaultdict(list); wanted = {k[2] for k in rows}
pr = collections.Counter(); acct = {r[0] for r in c.execute("SELECT line_key FROM adjustments WHERE group_code='PR' AND reason_code='187' AND amount_cents<>0 AND line_key IS NOT NULL")}
for lk, a in c.execute("SELECT line_key, SUM(amount_cents) FROM adjustments WHERE group_code='PR' AND reason_code IN ('1','2','3') AND line_key IS NOT NULL GROUP BY line_key"): pr[lk] = a or 0
for lk, code, payer, paid, cfi, un in c.execute("""SELECT l.line_key, l.procedure_code, t.payer_name, l.paid_cents, cl.claim_filing_indicator, CAST(COALESCE(NULLIF(l.paid_units,0), l.original_units, 1) AS INT) FROM lines l JOIN claims cl ON cl.claim_key=l.claim_key JOIN transactions t ON t.transaction_key=l.transaction_key
        WHERE COALESCE(t.superseded,0)=0 AND l.paid_cents > 0 AND l.claim_status_code IN ('1','19') AND t.payment_date >= date(?, '-365 days')""", (CUT,)):
    if code in wanted: usual[(f"{g_of(payer)}|{cfi}|{un}", code)].append(paid + pr[lk])
prices = {k: [a for a, n in collections.Counter(v).items() if n >= 2] for k, v in usual.items()}
usual = {k: int(statistics.median(v)) for k, v in usual.items() if len(v) >= 5}
surgery = lambda x: x[:2] not in ("99", "88") and x[:1].isdigit() and x not in ("17003", "17312", "17314", "17315", "G2211")
ema_day = collections.defaultdict(dict)                         # the person's surgeries of a day in EMA, with the charge
for p_, s_, x, chg in c.execute("SELECT person, svc, cpt, charges FROM ema_lines WHERE person IS NOT NULL"):
    if surgery(x or ""): ema_day[(p_, s_)][x] = max(ema_day[(p_, s_)].get(x, 0), chg or 0)
person_b = {}
for b, p_ in c.execute("SELECT bill, person FROM ema_lines WHERE person IS NOT NULL AND bill IS NOT NULL"): person_b.setdefault(str(b)[:9], p_)
for b, p_ in c.execute("SELECT substr(patient_control_number,1,9), person_key FROM claims_837 WHERE person_key IS NOT NULL"): person_b.setdefault(b, p_)
def halved(k, r, g, al):
    """Half of a price this payer pays for the code, on a day with another surgery at least as dear (the remittances' or EMA's)."""
    if not any(abs(2 * al - p) <= 0.02 * p for p in prices.get((f"{g}|{r[11]}|{r[12]}", k[2]), ())): return False
    return any(surgery(x) and x != k[2] and a >= al for x, a in same_day[(r[13], k[1])].items()) or any(x != k[2] and a >= (r[8] or 0) for x, a in ema_day.get((person_b.get(k[0]), k[1]), {}).items())
cand = {}; same_day = collections.defaultdict(dict)
c.executemany("INSERT OR IGNORE INTO m.p VALUES (?)", [(r[13],) for v in rows.values() for r in v if r[13]])
for b, d, x, a in c.execute("""SELECT cl.patient_id, COALESCE(NULLIF(l.service_date,''), cl.statement_from), l.procedure_code, l.paid_cents + COALESCE((SELECT SUM(amount_cents) FROM adjustments a WHERE a.line_key=l.line_key
        AND a.group_code='PR' AND a.reason_code IN ('1','2','3')),0) FROM lines l JOIN claims cl ON cl.claim_key=l.claim_key WHERE cl.patient_id IN (SELECT p FROM m.p) AND cl.claim_status_code IN ('1','19')"""):
    o = same_day[(b, str(d or "")[:10])]; o[x] = max(o.get(x, 0), a or 0)
for k, v in rows.items():
    if k[2] in HIDE: continue
    v.sort(key=lambda r: (r[5] or "", r[0]))
    paid = sum(r[7] or 0 for r in v); charge = max((r[8] or 0) for r in v)
    if charge <= 100: continue
    last = {}
    for r in v:
        if r[9] != "22": last[g_of(r[6])] = r                   # the newest answer of each payer that is not a reversal
    us_of = lambda g, r: usual.get((f"{g}|{r[11]}|{r[12]}", k[2]), 0)
    price = max((us_of(g, r) for g, r in last.items()), default=0)
    kinds = {}; share = max((pr[r[0]] for r in last.values()), default=0); on_day = max((r[5] or "" for r in v), default="")
    mine = {f"{g}{x}" for r in last.values() for g, x, a in adj[r[0]] + clm[r[1]] if a > 100}
    full = max(((r[7] or 0) + pr[r[0]] for r in v if (r[7] or 0) > 0 and r[9] != "22"), default=0)
    half = max(((r[7] or 0) + pr[r[0]] for r in last.values() if (r[7] or 0) > 0), default=0)
    other = max((a for r in last.values() for g, x, a in adj[r[0]] if (g, x) in (("OA", "23"), ("OA", "22"), ("CO", "23"))), default=0)
    by_whole = [w for w in whole.get(k[0], ()) if w[3] not in ("22",)]
    done = any(w[2] > 0 for w in by_whole) and paid > 0 or half > 0 and (paid >= 0.98 * half or (paid + other >= 0.98 * price > 0) or (paid > 0 and other > 0 and len(last) > 1 and paid + other >= 0.95 * charge))
    young = share >= 100 and on_day > TO and paid > 0 and paid + share >= 0.98 * half
    if k in fresh:
        if paid <= 0 and share < 100 and not any(r[0] in acct for r in v) and not any(w[2] > 0 for w in by_whole): kinds["A"] = price or int(charge * 0.4)
        odd = sum(a for r in last.values() for g, x, a in adj[r[0]] + clm[r[1]] if (g, x) not in ROUTINE and a > 100)
        if odd and paid > 0 and not done and not young: kinds["B"] = min(odd, price or odd)
        for g, r in last.items():
            al, us = (r[7] or 0) + pr[r[0]], us_of(g, r) * (0.5 if "CO59" in mine else 1)
            if len(last) == 1 and (r[7] or 0) > 0 and "OA23" not in mine and al < 0.8 * us and us - al >= 100 \
                    and not halved(k, r, g, al) and not (abs(al - us / 2) <= 0.03 * us and any(a >= al for x, a in same_day[(r[13], k[1])].items() if x != k[2] and x[:2] not in ("99", "88"))): kinds["C"] = int(us - al)
    if share >= 100 and len(last) == 1 and not any(g_of(w[1]) not in last for w in by_whole) and paid > 0 and not done and k in second and FROM <= on_day <= TO and len(paid_ema.get(k, ())) < 2 and not (books.get(k) or [0] * 6)[3] \
            and (books.get(k) or [0] * 6)[5] < 0.9 * share: kinds["D"] = share
    if kinds: cand[k] = kinds
answered = {str(r[0] or "")[:9] for r in c.execute("SELECT patient_control_number FROM claims")}
# EMA's own line for the same person, day and code (EMA holds no bill number: a claim nobody answered can only be found there by who, when and what)
who = {}
for p, s_, x, ip, bal, fac, wo, con, pat, chg, ans, sc in c.execute("SELECT person, svc, cpt, ins_paid, balance, facility, nonroutine, contractual, pat_paid_joined, charges, ins_answer_rows, status_class FROM ema_lines WHERE person IS NOT NULL"):
    o = who.setdefault((p, s_, x), [0, 0, 0, 0, 0, 0, 0, 0])
    for i, v in enumerate((ip, bal, 1 if fac else 0, wo, con, pat, chg, 1 if (ans or 0) > 0 and (con or 0) > 0 and sc in ("paid", "settled") else 0)): o[i] += v or 0
paid835 = set()                                                  # the same person, day and code answered under another bill of ours
pk = {}
for b, p in c.execute("SELECT substr(patient_control_number,1,9), person_key FROM claims_837 WHERE person_key IS NOT NULL"): pk.setdefault(b, p)
for b, d, x in c.execute("SELECT DISTINCT substr(l.patient_control_number,1,9), COALESCE(NULLIF(l.service_date,''), cl.statement_from), l.procedure_code FROM lines l JOIN claims cl ON cl.claim_key=l.claim_key"):
    if b in pk: paid835.add((pk[b], str(d or "")[:10], x))
E_SIDE = collections.Counter(); person_of = {}
for b, day, code, ch, sent, p in c.execute("""SELECT substr(l.patient_control_number,1,9), COALESCE(NULLIF(l.service_date,''), cl.service_date), l.procedure_code, l.charge_cents, substr(cl.bht_created,1,10), cl.person_key
        FROM claims_837 cl JOIN lines_837 l ON l.claim_837_key = cl.claim_837_key"""):
    day, sent = (d if "-" in (d or "") else f"{d[:4]}-{d[4:6]}-{d[6:8]}" if d and len(d) >= 8 else "" for d in (day, sent))
    k = (b, day, str(code))
    if b in answered or not FROM <= sent <= TO or (ch or 0) <= 100 or code in HIDE: continue
    e = who.get((p, day, str(code)))
    w = "answered under another bill" if (p, day, str(code)) in paid835 else "EMA shows an insurer's payment" if e and e[0] > 0 else "the center's books" if e and e[2] else "EMA has no such line" if not e else "EMA: answered, the rest is the patient's" if e[7] and e[3] <= 100 and e[1] > 100 else "EMA: still open" if e[1] > 100 else "EMA: written off" if e[3] > 100 \
        else "EMA: all of it contractual" if e[5] <= 0 and e[4] >= 0.98 * e[6] > 0 else "EMA: settled with the patient"
    if k not in person_of: E_SIDE[w] += 1
    person_of[k] = p
    if w in ("EMA: still open", "EMA: written off", "EMA: all of it contractual", "EMA has no such line"): cand.setdefault(k, {"E": int((ch or 0) * 0.4)})
print("sent, no remittance:", dict(E_SIDE))
# F: the insurer's own number of a claim, what the payment level kept of it, and what still stands for the service from anybody
icn = collections.defaultdict(list)
for i, st, p, d, who_, pid, b, ck in c.execute("""SELECT cl.payer_claim_control_number, cl.claim_status_code, cl.paid_cents, t.payment_date, t.payer_name, cl.patient_id, substr(cl.patient_control_number,1,9), cl.claim_key
        FROM claims cl JOIN transactions t ON t.transaction_key=cl.transaction_key WHERE COALESCE(t.superseded,0)=0 AND COALESCE(cl.payer_claim_control_number,'')<>''"""): icn[str(i).strip()].append((st, p or 0, d or "", who_, pid, b, ck))
kept = collections.Counter(); new_wo = set()
for ref, a, fresh_, rc in c.execute(f"SELECT p.reference, p.amount_cents, {NEW}, p.reason_code FROM plb p JOIN transactions t ON t.transaction_key=p.transaction_key WHERE p.reason_code IN ('WO','72','CS','FB') AND COALESCE(t.superseded,0)=0 AND p.reference IS NOT NULL", CUT_ARG):
    i = next((x for x in re.split(r"[\s/:]+", str(ref)) if len(x) > 7 and x in icn), None)
    if i:
        kept[i] += a or 0
        if rc == "WO" and (a or 0) > 0 and fresh_: new_wo.add(i)
other_paid = collections.Counter()                               # what a claim of another insurer holds for the person, day and code (remittances, and EMA where none came)
F_SIDE = collections.Counter()
for i in new_wo:
    left = kept[i] + sum(p for st, p, *_ in icn[i] if st == "22")
    if left < 100: F_SIDE["given back or reversed on the claim"] += 1; continue
    pays = [x for x in icn[i] if x[0] != "22" and x[1] > 0]
    if not pays: F_SIDE["the claim never paid"] += 1; continue
    st_, p_, d_, who_, pid, b, ck = max(pays, key=lambda x: x[2]); own = g_of(who_)
    lines = {}
    for lk, s_, x, paid_ in c.execute("SELECT l.line_key, COALESCE(NULLIF(l.service_date,''), cl.statement_from), COALESCE(NULLIF(l.original_procedure_code,''), l.procedure_code), l.paid_cents FROM lines l JOIN claims cl ON cl.claim_key=l.claim_key WHERE l.claim_key=?", (ck,)):
        if (paid_ or 0) <= 0: continue
        if not s_:                                              # a line without its day takes the day of the bill's dated service of the same code
            dated = {str(z[0])[:10] for z in c.execute("SELECT COALESCE(NULLIF(l.service_date,''), cl.statement_from) FROM lines l JOIN claims cl ON cl.claim_key=l.claim_key WHERE substr(cl.patient_control_number,1,9)=? AND COALESCE(NULLIF(l.original_procedure_code,''), l.procedure_code)=?", (b, x)) if z[0]}
            s_ = dated.pop() if len(dated) == 1 else ""
        lines[(b, str(s_ or "")[:10], x)] = lines.get((b, str(s_ or "")[:10], x), 0) + paid_
    if not lines: F_SIDE["no service lines"] += 1; continue
    one = [k for k, v in lines.items() if min(abs(left - v), abs(left * 0.98 - v)) <= 0.03 * v]
    for k, v in lines.items():
        took = (left if k == one[0] else 0) if len(one) == 1 else left * v / sum(lines.values())
        if took < 100 or k[2] in HIDE: continue
        stands = -took
        for paid_, who2 in c.execute("""SELECT l.paid_cents, t.payer_name FROM lines l JOIN claims cl ON cl.claim_key=l.claim_key JOIN transactions t ON t.transaction_key=l.transaction_key WHERE COALESCE(t.superseded,0)=0 AND (cl.patient_id=?
                AND COALESCE(NULLIF(l.service_date,''), cl.statement_from)=? OR substr(cl.patient_control_number,1,9) IN (SELECT bill FROM ema_lines WHERE person=? AND svc=? UNION SELECT ?)) AND COALESCE(NULLIF(l.original_procedure_code,''), l.procedure_code)=?""", (pid, k[1], person_b.get(b), k[1], b, k[2])): stands += paid_ or 0
        for paid_, pp in c.execute("SELECT ins_paid, primary_payer FROM ema_lines WHERE person=? AND svc=? AND cpt=?", (person_b.get(b), k[1], k[2])):
            if pp and g_of(pp) != own: stands += paid_ or 0
        w_ = "still paid once" if stands >= 0.5 * v else "nobody pays it any more"; F_SIDE[w_] += 1
        if stands < 0.5 * v: cand.setdefault(k, {})["F"] = int(min(took, v)); person_of.setdefault(k, person_b.get(b))
print("kept back at payment level since the cut:", dict(F_SIDE))
# H: charges ModMed holds that never went out
sent_ = set(); ans_ = set()
for p, d, x in c.execute("SELECT cl.person_key, COALESCE(NULLIF(l.service_date,''), cl.service_date), l.procedure_code FROM claims_837 cl JOIN lines_837 l ON l.claim_837_key=cl.claim_837_key WHERE cl.person_key IS NOT NULL"):
    sent_.add((p, d if "-" in (d or "") else f"{d[:4]}-{d[4:6]}-{d[6:8]}" if d else "", str(x)))
for b, d, x in c.execute("SELECT l.patient_control_number, COALESCE(NULLIF(l.service_date,''), cl.statement_from), l.procedure_code FROM lines l JOIN claims cl ON cl.claim_key=l.claim_key"): ans_.add((str(b or "")[:9], str(d or "")[:10], str(x)))
for link, b, p, s_, x, ch, bal, wo, ip, pp, fac in c.execute("SELECT link, bill, person, svc, cpt, charges, balance, nonroutine, ins_paid, primary_payer, facility FROM ema_lines WHERE person IS NOT NULL AND svc BETWEEN ? AND ?", (FROM, TO)):
    if (ch or 0) <= 100 or x in HIDE or fac or not (pp or "").strip() or (ip or 0) > 0 or ((bal or 0) <= 100 and (wo or 0) <= 100) or (p, s_, x) in sent_ or (str(b or "")[:9], s_, x) in ans_: continue
    k = (str(b)[:9] if b else "~" + str(link), s_, x); cand.setdefault(k, {}).setdefault("H", int(ch * 0.4)); person_of[k] = p
print("candidates by the raw rows alone", len(cand), {x: sum(x in v for v in cand.values()) for x in "ABCDEFH"}, "at stake $", round(sum(max(v.values()) for v in cand.values()) / 100))
# the site's own items on each service (a payment nobody posted is one row for the whole remittance)
tk_of = collections.defaultdict(set)
for k, v in rows.items():
    for r in v: tk_of[r[1].rsplit(":", 1)[0]].add(k)
items = collections.defaultdict(list); lk_of = {r[0]: k for k, v in rows.items() for r in v}
bills_of = collections.defaultdict(set)
for k in cand: bills_of[k[0]].add(k)
of_fid = collections.defaultdict(set)
by_link = collections.defaultdict(set); who_of = {k: person_of.get(k) or pk.get(k[0]) for k in cand}
want = collections.defaultdict(set)
tkey = {f: t for f, t in c.execute("SELECT finding_id, transaction_key FROM findings WHERE signal='REMIT_NOT_POSTED' AND transaction_key IS NOT NULL")}
by_tk = {f: tk_of.get(t, set()) for f, t in tkey.items()}
for k in cand: want[(k[0], k[1], k[2])].add(k); want[(who_of[k], k[1], k[2])].add(k)
for link, b, p, s_, x in c.execute("SELECT link, bill, person, svc, cpt FROM ema_lines"):
    for h in ((str(b or "")[:9], s_, x), (p, s_, x)):
        if h[0]: by_link[link] |= want.get(h, set())
for b, f in c.execute("SELECT bill, finding_id FROM claim_verdicts WHERE finding_id IS NOT NULL"): of_fid[f].add(str(b or "")[:9])
for fid, sig, st, ru, ws, pcn, svc, code, ocode, lk, link, stale, cents, cat, evi in c.execute("""SELECT finding_id, signal, status, state_rule, work_state, patient_control_number, service_date, procedure_code,
        original_procedure_code, line_key, ema_link, stale, shortfall_cents, category, CASE WHEN signal IN ('EMA_DENIED','CLAIM_DENIED_UNPAID','DENIED_ENROLLMENT') THEN evidence END FROM findings"""):
    hit = {lk_of[lk]} if lk in lk_of else set()
    b = str(pcn or link or "")[:9]
    for x in {code, ocode} - {None, ""}:
        k = (b, str(svc or "")[:10], x)
        if k in cand: hit.add(k)
    if not code or sig in ("NO_ANSWER", "REJECTED_PRE_PAYER", "NOT_SENT"): hit |= bills_of.get(b, set())
    if link: hit |= {k for k in by_link.get(link, ()) if (code in (None, "", k[2]) or ocode == k[2] or sig in ("NO_ANSWER", "REJECTED_PRE_PAYER", "NOT_SENT")) and (not svc or str(svc)[:10] == k[1])}
    for x in of_fid.get(fid, ()): hit |= {k for k in bills_of.get(x, ()) if "E" in cand[k]}
    if evi:                                                     # one row for a refused claim: the services its own evidence lists are on it
        named = {str(z[0]) for z in (json.loads(evi).get("lines") or []) if isinstance(z, (list, tuple)) and z} | {str(z.get("procedure_code") or z.get("code") or "") for z in (json.loads(evi).get("lines") or []) if isinstance(z, dict)}
        hit |= {k for k in (by_link.get(link, set()) | bills_of.get(b, set())) if k[2] in named}
    if sig == "REMIT_NOT_POSTED": hit |= {k for k in by_tk.get(fid, ()) if k in cand}
    for k in hit: items[k].append((fid, sig, ws, ru, stale, cents, cat))
SHOWN = ("work_now", "waiting", "cant_check")
on = {k for k in cand if any(i[2] in SHOWN and not i[4] for i in items[k])}
off = sorted(set(cand) - on)
gv = [k for k in off if k[2] == "G2211"]; off = [k for k in off if k[2] != "G2211"]
print("G2211 on no list (a question of its own)", len(gv), "$", round(sum(max(cand[k].values()) for k in gv) / 100), {x: sum(x in cand[k] for k in gv) for x in "ABCDEFH"})
val = lambda k: max(cand[k].values())
verdict = {}
for b, link, vd, wy in c.execute("SELECT bill, link, verdict, why FROM claim_verdicts"):
    for h in (str(b or "")[:9], "~" + str(link or "")):
        if len(h) > 1: verdict.setdefault(h, (vd, wy))
link_of = {}
for link, p_, s_, x in c.execute("SELECT link, person, svc, cpt FROM ema_lines WHERE person IS NOT NULL"): link_of.setdefault((p_, s_, x), link)
def said(k):
    v = verdict.get(k[0]) or verdict.get("~" + str(link_of.get((who_of.get(k), k[1], k[2])))); return v if v and not items[k] and set(cand[k]) <= {"E", "H"} else None
print("shown on a list", len(on), "$", round(sum(map(val, on)) / 100), {s: sum(any(i[2] == s and not i[4] for i in items[k]) for k in on) for s in SHOWN})
print("on no list", len(off), "$", round(sum(map(val, off)) / 100))
why = collections.Counter(); wd = collections.Counter()
for k in off:
    i = next((x for x in items[k] if not x[4]), None); w = (i[2], i[3]) if i else ("no item", ",".join(sorted(cand[k])), *(said(k) or ()))
    why[w] += 1; wd[w] += val(k)
for w, n in why.most_common(25): print("   ", n, "$", round(wd[w] / 100), w)
top = sorted(off, key=lambda k: -val(k))[:20]; rest = [k for k in off if k not in set(top)]
pick = random.Random(SEED).sample(rest, min(N, len(rest)))
json.dump({"store": STORE, "cut": CUT, "day": DAY, "feed": FEED, "seed": SEED, "off": len(off), "off_cents": sum(map(val, off)), "rest": len(rest), "rest_cents": sum(map(val, rest)),
           "on_cents": sum(map(val, on)), "off_all": [[*k, cand[k]] for k in off], "top": [[*k, cand[k]] for k in top], "pick": [[*k, cand[k]] for k in pick]}, open(OUT, "w"))
print("picked", len(top), "+", len(pick), round(time.time() - t0), "s")
if len(sys.argv) > 8:
    for kind in "ABCDFH":
        n = collections.Counter(); d = collections.Counter()
        for k in off:
            if items[k] or kind not in cand[k]: continue
            last = {}
            for r in rows.get(k, ()):
                if r[9] != "22": last[g_of(r[6])] = r
            why = tuple(sorted({f"{g}{x}" for r in last.values() for g, x, a in adj[r[0]] + clm[r[1]] if abs(a) > 100}))
            w = (why, len(last), "2nd" if k in second else "", "share" if any(pr[r[0]] for r in last.values()) else "")
            n[w] += 1; d[w] += cand[k][kind]
        print("== no item,", kind)
        for w, x in sorted(n.items(), key=lambda t: -d[t[0]])[:22]: print("   ", x, "$", round(d[w] / 100), w)
