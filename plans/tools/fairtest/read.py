"""read.py PICK KEY [SKIPPICK SKIPKEY]: the services pick.py chose, a few lines each: every answer, when it was sent, what ModMed holds and the site's own rows, without those another pick file already held.
KEY is "top" (the 20 dearest) or "pick" (the random ones). It prints patient data (amounts and days after the visit): always through mask.sh, in a private folder."""
import sqlite3, json, sys, datetime as dt
P = json.load(open(sys.argv[1])); L = P[sys.argv[2]]
skip = {tuple(r[:3]) for r in json.load(open(sys.argv[3]))[sys.argv[4]]} if len(sys.argv) > 4 else set()
c = sqlite3.connect(f"file:{P['store']}?mode=ro", uri=True); c.row_factory = sqlite3.Row
off = lambda d, s: (dt.date.fromisoformat(d[:10]) - dt.date.fromisoformat(s)).days if d and s else None
iso = lambda q: q[:10] if "-" in q else f"{q[:4]}-{q[4:6]}-{q[6:8]}"
for i, (b, s, x, k) in enumerate(L):
    if (b, s, x) in skip: continue
    print(f"== {i} {x} {s[:7]} {k}")
    for q in list(c.execute("""SELECT t.payer_name, t.payment_date, cl.claim_status_code sc, l.modifiers m, l.charge_cents ch, l.paid_cents p, l.line_key lk FROM lines l JOIN claims cl ON cl.claim_key=l.claim_key JOIN transactions t ON t.transaction_key=l.transaction_key
              WHERE substr(l.patient_control_number,1,9)=? AND COALESCE(NULLIF(l.service_date,''), cl.statement_from)=? AND COALESCE(NULLIF(l.original_procedure_code,''), l.procedure_code)=? AND COALESCE(t.superseded,0)=0 ORDER BY t.payment_date""", (b, s, x)))[:6]:
        rs = " ".join(f"{a[0]}{a[1]}:{a[2]/100:.2f}" for a in c.execute("SELECT group_code, reason_code, amount_cents FROM adjustments WHERE line_key=?", (q["lk"],)))
        rk = ",".join(r[0] for r in c.execute("SELECT DISTINCT code FROM remarks WHERE line_key=?", (q["lk"],)))
        print(f"   {off(q['payment_date'], s):+d}d {q['payer_name'][:22]} st{q['sc']} {q['m'] or ''} ch{q['ch']/100:.2f} paid {q['p']/100:.2f} {rs} {rk}"[:170])
    sends = [f"{off(iso(q[0]), s):+d}d {q[1]} {q[2][:18]}" for q in c.execute("SELECT bht_created, payer_resp, payer_name FROM claims_837 WHERE substr(patient_control_number,1,9)=? ORDER BY 1", (b,))]
    e = c.execute(f"SELECT status, balance, ins_paid, contractual, nonroutine, pat_paid_joined, primary_payer, secondary_payer, link, person FROM ema_lines WHERE {'link' if b.startswith('~') else 'bill'}=? AND svc=? AND cpt=? LIMIT 1", (b.lstrip("~"), s, x)).fetchone()
    if not e:
        p = c.execute("SELECT person_key FROM claims_837 WHERE substr(patient_control_number,1,9)=? AND person_key IS NOT NULL LIMIT 1", (b,)).fetchone()
        e = c.execute("SELECT status, balance, ins_paid, contractual, nonroutine, pat_paid_joined, primary_payer, secondary_payer, link, person FROM ema_lines WHERE person=? AND svc=? AND cpt=? LIMIT 1", (p[0], s, x)).fetchone() if p else None
    print("   sent", sends[:5])
    if e:
        sec = [(off(q[0], s), q[1][:3], (q[2] or 0) / 100) for q in c.execute("SELECT posted, role, ins_paid FROM ema_line_payments WHERE link=? AND cpt=? AND svc=? ORDER BY posted", (e["link"], x, s))]
        rs = [f"{q[0]}{q[1]}:{((q[2] or 0) + (q[3] or 0)) / 100:.2f}" for q in c.execute("SELECT grp, code, contractual, noncontractual FROM ema_line_reasons WHERE link=? AND cpt=? AND svc=?", (e["link"], x, s))]
        print(f"   EMA {e['status']} open {(e['balance'] or 0)/100:.2f} ins {(e['ins_paid'] or 0)/100:.2f} contr {(e['contractual'] or 0)/100:.2f} other {(e['nonroutine'] or 0)/100:.2f} pat {(e['pat_paid_joined'] or 0)/100:.2f} | {(e['primary_payer'] or '')[:26]} / {(e['secondary_payer'] or '')[:26]} | posted {sec[:4]} {rs[:4]}")
    for f in list(c.execute("SELECT finding_id, signal, procedure_code, work_state, state_rule, shortfall_cents, state_basis FROM findings WHERE stale=0 AND (substr(patient_control_number,1,9)=? OR ema_link=?)", (b, e["link"] if e else "-")))[:3]: print("   site:", f[0][:8], f[1], f[2], f[3], f[4], (f[5] or 0) / 100, "|", (f[6] or "")[:110])
