"""Private: the self-audit's never-posted gap lines (selfcheck_audit_items, era_payment_not_posted) judged by whole checks: EMA's insurance postings under the check's number
against the 835's claims under that check. Aggregates only."""
import collections, sqlite3, sys
sys.path.insert(0, sys.argv[1])
from remitwatch.ema_ledger import check_key
W = sqlite3.connect(f"file:{sys.argv[2]}?mode=ro", uri=True)
L = sqlite3.connect(f"file:{sys.argv[3]}?mode=ro", uri=True)
raw = W.execute("""SELECT key, reason, cents FROM selfcheck_audit_items WHERE category='era_payment_not_posted' AND list='gap'""").fetchall()
gap = []
for key, reason, cents in raw:
    bill, day, code = (key.split("|") + ["", "", ""])[:3]
    tks = [r[0] for r in W.execute("""SELECT DISTINCT transaction_key FROM lines WHERE substr(patient_control_number,1,9)=? AND service_date=?
                                       AND procedure_code=? AND COALESCE(paid_cents,0)>0""", (bill, day, code))]
    gap.append((key, reason, cents, tks[-1] if tks else None))
print("gap lines", len(gap), "joined to a paying 835 line:", sum(1 for g in gap if g[3]))
tks = sorted({g[3] for g in gap if g[3]})
tx = {}
for i in range(0, len(tks), 500):
    part = tks[i:i+500]
    for tk, trace, amt, sup in W.execute(f"SELECT transaction_key, trace_number, payment_amount_cents, 0 FROM transactions WHERE transaction_key IN ({','.join('?'*len(part))})", part):
        tx[tk] = (check_key(trace) if trace else None, amt or 0)
# what the 835 claims under each check paid (every standing copy of the check counted once: by trace)
claims_paid = collections.defaultdict(int)
seen_tk = collections.defaultdict(set)
for tk, (ck, amt) in tx.items():
    seen_tk[ck].add(tk)
for ck, tset in seen_tk.items():
    # the largest single transaction's claims total (copies of one remittance are not added up)
    best = 0
    for tk in tset:
        s = W.execute("SELECT COALESCE(SUM(paid_cents),0) FROM claims WHERE transaction_key=?", (tk,)).fetchone()[0]
        best = max(best, s or 0)
    claims_paid[ck] = best
ema = collections.defaultdict(int)
for chk, paid in L.execute("SELECT check_no, COALESCE(ins_paid,0) FROM postings WHERE COALESCE(check_no,'')<>''"):
    k = check_key(chk)
    if k in claims_paid:
        ema[k] += int(round((paid or 0) * 100)) if isinstance(paid, float) else int(paid or 0)
cls = collections.Counter(); money = collections.Counter(); checks = collections.defaultdict(set)
for key, reason, cents, tk in gap:
    ck = tx.get(tk, (None, 0))[0] if tk else None
    if not ck:
        c = "no check number on file"
    else:
        e, p = ema.get(ck, 0), claims_paid.get(ck, 0)
        if e == 0:
            c = "EMA has nothing under the check"
        elif e >= p - 100:
            c = "EMA posted the whole check (within $1): spread over other lines"
        else:
            c = "EMA posted the check short overall"
    cls[c] += 1; money[c] += cents or 0; checks[c].add(ck)
for c, n in cls.most_common():
    print(f"  {n:4} lines  ${money[c]/100:>10,.2f}  {len(checks[c]):4} checks  {c}")
# usage (after audit_probe.py has run the audit on the copy): python3 -I -B unposted_by_check.py TREE WORLD.sqlite EMA_LEDGER.sqlite
