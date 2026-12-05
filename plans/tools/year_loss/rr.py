# Recovery when worked: the practice's own record, from the current rules' items (private copy, aggregates only)
import sqlite3, sys, json, collections
db = sys.argv[1]
con = sqlite3.connect("file:%s?mode=ro" % db, uri=True)
con.row_factory = sqlite3.Row
NOT_OWED = {"paid_first_other_payer", "paid_before_other_payer", "paid_before_duplicate", "moved_to_patient",
            "applied_to_patient_share", "settled_by_patient", "paid_by_patient_after_first_payer", "patient_paid_no_answer",
            "patient_share_written_off", "paper_answer", "recoded", "paid_other_contractor", "settled_off_claim"}
rows = con.execute("""SELECT finding_id, signal, category, payer_group, payer_kind, carc, procedure_code, service_date, payment_date,
    shortfall_cents, recovered_cents, recovered_date, work_state, status, COALESCE(state_rule,'') rule, work_days, closes_on,
    appeal_deadline, legal_deadline, auto_note FROM findings WHERE COALESCE(stale,0)=0 AND category IN ('denial','bundling','downcoding','underpayment')""").fetchall()
def last_day(r):
    ds = [str(r[k] or "")[:10] for k in ("closes_on", "appeal_deadline", "legal_deadline")]
    ds = [d for d in ds if len(d) == 10]
    return max(ds) if ds else None
out = collections.Counter(); money = collections.Counter()
recs = []
for r in rows:
    ws, st, rule = r["work_state"], r["status"], r["rule"]
    short = int(r["shortfall_cents"] or 0)
    if short <= 0: continue
    if ws in ("work_now", "waiting", "cant_check"): cls = "pending"
    elif rule.startswith("paid_by_patient") or rule in NOT_OWED: cls = "not_owed"
    elif ws == "done" and rule == "auto_closed": cls = "recovered" if int(r["recovered_cents"] or 0) > 0 else "auto_no_money"
    elif rule == "paid_on_correction": cls = "recovered_corr"
    elif ws == "expired": cls = "lost"
    elif ws == "accepted" or st in ("dismissed", "lost"): cls = "decided"
    elif ws == "done": cls = "done_other:" + rule
    else: cls = "other:" + str(ws)
    deny = str(r["payment_date"] or "")[:10]; end = last_day(r)
    try: days = json.loads(r["work_days"] or "[]")
    except Exception: days = []
    days = [d for d in days if isinstance(d, str)]
    in_time = [d for d in days if (not deny or d >= deny) and (not end or d <= end)]
    worked = bool(in_time)
    rec = min(int(r["recovered_cents"] or 0), short) if cls == "recovered" else (short if cls == "recovered_corr" else 0)
    recs.append(dict(fid=r["finding_id"], sig=r["signal"], cat=r["category"], grp=r["payer_group"], kind=r["payer_kind"], carc=r["carc"],
                     code=r["procedure_code"], short=short, rec=rec, cls=cls, worked=worked, any_days=bool(days), deny=deny, end=end,
                     svc=str(r["service_date"] or "")[:4]))
    out[(cls, worked)] += 1; money[(cls, worked)] += short
print("class, worked_in_time: n, shortfall$")
for k in sorted(out, key=lambda k: -money[k]): print(k, out[k], round(money[k] / 100))
json.dump(recs, open(sys.argv[2], "w"))
