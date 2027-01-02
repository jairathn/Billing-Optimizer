"""closed_list.py PASTWORLDDIR T OUT: private. Every item the site called finished on a past day, by its rule: for the rate at which such closed services were paid afterwards."""
import json, sqlite3, sys
P, T, OUT = sys.argv[1:4]
c = sqlite3.connect(f"file:{P}/world.sqlite?mode=ro", uri=True)
rows = [list(r) for r in c.execute("""SELECT f.finding_id, f.signal, f.category, f.work_state, f.state_rule, substr(f.patient_control_number,1,9), COALESCE(NULLIF(l.service_date,''), f.service_date), f.procedure_code,
        f.original_procedure_code, f.payment_date, f.shortfall_cents, f.charge_cents, f.carc, f.rarc, f.payer_group, f.payer_kind, f.claim_key, f.line_key
        FROM findings f LEFT JOIN lines l ON l.line_key=f.line_key WHERE COALESCE(f.stale,0)=0""")]
json.dump({"T": T, "rows": rows}, open(OUT, "w")); print("items", len(rows))
