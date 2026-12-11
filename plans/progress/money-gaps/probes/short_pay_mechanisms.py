"""Aggregate probe (a draft, never run yet: review it first): why each line of the weekly self-audit's short_vs_payer_rate gap list is on
no list, by mechanism (SP1..), in counts and dollars only. Run after plans/tools/probes/audit_probe.py has run the audit
on a private world copy (it writes selfcheck_audit_items there):

    python3 -I -B short_pay_mechanisms.py TREE STORE TODAY > out.json

TREE: the repository checkout whose rules to read; STORE: the measured copy's store (never the live one); TODAY: the day
the audit ran (YYYY-MM-DD). Prints counts, dollars, signals, states, rules and payer groups only: never a key, a claim id,
a name or a date of one claim. It builds detection's yardstick on the copy (Detector.load and build_baselines: reads only,
nothing is saved) to ask, line by line, what detection holds each gap line to, then counts the lines by the first reason
in a fixed order (pattern items first, then the states, then detection's own checks in the order run_line_rules runs
them).
"""
import json
import sys
from collections import Counter, defaultdict

TREE, STORE, TODAY = sys.argv[1], sys.argv[2], sys.argv[3][:10]
sys.path.insert(0, TREE)

from remitwatch import codes, detect, selfcheck as sc  # noqa: E402
from remitwatch.store import Store  # noqa: E402

store = Store(STORE)
conn = store.conn
aid = conn.execute("SELECT audit_id FROM selfcheck_audits ORDER BY today DESC, at DESC LIMIT 1").fetchone()[0]
gap = {}
for key, cents in conn.execute("""SELECT key, cents FROM selfcheck_audit_items
                                  WHERE audit_id = ? AND list = 'gap' AND category = 'short_vs_payer_rate'""", (aid,)):
    gap[tuple(str(key).split("|")[:3])] = int(cents or 0)

# the audit's own lines behind each gap key (SHORT_PAY_SQL, one pass), beside the tables it reads: the allowed amounts, the
# places of service and the later procedures, built as the rule builds them (_short_pay_tables) and dropped after
rows = defaultdict(list)
sc._short_pay_tables(conn, codes.MPPR_CODES)
try:
    read = conn.execute(sc.SHORT_PAY_SQL, (sc.SERVICE_FROM,))
    for lk, pcn, svc, code, paid_on, name, cfi, allowed, paid, mods, plan, pid, *_rest in read:
        k = (sc.bill_of(pcn), str(svc)[:10], code)
        if k in gap and not (mods and mods not in ("[]", "")) and allowed > 0:
            rows[k].append({"line_key": lk, "allowed": allowed, "paid": paid, "payer": name, "cfi": cfi, "plan": plan,
                            "paid_on": paid_on})
finally:
    for tb in sc.SHORT_PAY_TABLES:
        conn.execute(f"DROP TABLE IF EXISTS temp.{tb}")

# the lines the claim-standing items name (their evidence's line_keys): the owner's work and the repricing requests
held_by_pattern = {}
for sig, ws, st, ev in conn.execute(f"""SELECT signal, work_state, status, evidence FROM findings
                                        WHERE COALESCE(stale, 0) = 0 AND signal IN {detect.OWNER_WORK_SQL}"""):
    try:
        lks = (json.loads(ev) if ev else {}).get("line_keys") or []
    except ValueError:
        lks = []
    for lk in lks:
        held_by_pattern.setdefault(lk, (sig, ws, st))

idx = sc._item_index(conn)
rule_of = {fid: (sig, ws, rule) for fid, sig, ws, rule in conn.execute(
    "SELECT finding_id, signal, work_state, state_rule FROM findings")}

# detection's view of each line (no save: load and baselines only)
det = detect.Detector(store, run_id="probe", today=TODAY)
det.load()
det.build_baselines()
det._tier_from_837()
by_lk = {l["line_key"]: l for l in det.lines}

out = defaultdict(lambda: [0, 0])
by_payer = defaultdict(lambda: [0, 0])


def put(mech: str, cents: int, payer: str | None) -> None:
    out[mech][0] += 1
    out[mech][1] += cents
    by_payer[(mech, payer or "")][0] += 1
    by_payer[(mech, payer or "")][1] += cents


for k, cents in gap.items():
    ents = idx["service"].get(k) or []
    lines = rows.get(k) or []
    grp = sc._group_kind(lines[0]["payer"], lines[0]["cfi"])[0] if lines else None
    pat = next((held_by_pattern[x["line_key"]] for x in lines if x["line_key"] in held_by_pattern), None)
    if pat:
        put(f"SP_pattern_item:{pat[0]}:{pat[1]}", cents, grp)
        continue
    if ents:
        held, fid = sc._held_as(ents)
        sig, ws, rule = rule_of.get(fid, (None, None, None))
        put(f"SP_state:{held}:{sig}:{rule}", cents, grp)
        continue
    if not lines:
        put("SP_no_line_found", cents, grp)
        continue
    x = min(lines, key=lambda y: y["allowed"])
    l = by_lk.get(x["line_key"])
    if l is None:
        put("SP_not_loaded_by_detection", cents, grp)
        continue
    code = l["procedure_code"]
    allowed = l.get("allowed_cents") or 0
    audit_rate = x["allowed"] + cents
    if allowed != x["allowed"]:
        put("SP_b6_repeats_paid" if allowed > x["allowed"] else "SP_allowed_differs", cents, grp)
        continue
    if l.get("pos_class") == "facility":
        put(f"SP_facility_pos:{l.get('pos')}", cents, grp)
        continue
    if l.get("original_procedure_code") or l.get("pricing_mod"):
        put("SP_recoded_or_pricing_modifier", cents, grp)
        continue
    carcs = {rc for _g, rc, _a in det.adj.get(l["line_key"], ())}
    if carcs & {"B10", "97", "236", "234"}:
        put("SP_partial_bundling_carc", cents, grp)
        continue
    if allowed == (l.get("charge_cents") or 0):
        put("SP_allowed_is_charge", cents, grp)
        continue
    if det.paid_units_of(l) != 1:
        put("SP_units_from_bill", cents, grp)
        continue
    rate, basis, r = det.usual_rate(l, code)
    if not rate or not r:
        put("SP_no_rate_of_its_own", cents, grp)
        continue
    if rate != audit_rate and rate - allowed < max(200, 0.05 * rate):
        # detection holds the line to another rate than the audit's group mode, and by that rate it is not short: the
        # line's own rate base (a line of business its contract class names), its plan read apart, its tier or office state
        why = ("base" if det._base(l) != grp else "plan" if det._rate_group(l) != det._base(l)
               else f"tier_{r.get('tier')}" if r.get("tier") != "full" else "same_group_other_mode")
        put(f"SP_own_schedule:{why}", cents, grp)
        continue
    if r["share"] < detect.FULL_SHARE:
        put("SP_no_clear_rate", cents, grp)
        continue
    if r.get("plan_unknown"):
        put("SP_own_schedule:plan_unknown", cents, grp)
        continue
    if not det._backed(r):
        put("SP_thin_rate_under_20", cents, grp)
        continue
    if det._own_plan_amount(l, code, allowed):
        put("SP_own_schedule:own_plan_amount", cents, grp)
        continue
    if r.get("later_year"):
        put("SP_later_year_rate", cents, grp)
        continue
    if l.get("surg_rank", 0) >= 2 and detect.is_surgical(code) and code not in codes.ADD_ON_CODES:
        put("SP_multiple_procedure_rank", cents, grp)
        continue
    if 0 < (l.get("charge_cents") or 0) < rate:
        rate = l["charge_cents"]          # the payer allows the lesser of the charge and its rate
        if rate - allowed < max(200, 0.05 * rate):
            put("SP_charge_below_rate_cap", cents, grp)
            continue
    short = rate - allowed
    if short < 200 or short < 0.05 * rate:
        if rate != audit_rate:
            label = str((r.get("key") or ("", "", "", ""))[3])
            put(f"SP_own_schedule:rate_differs:{label.split(' ')[0] if label else 'full'}:{l.get('provider_tier')}", cents, grp)
        else:
            put("SP_band_3_to_5_percent", cents, grp)
        continue
    if det._own_product_amount(l, code, allowed, rate):
        put("SP_own_schedule:own_product_amount", cents, grp)
        continue
    if det._paid_np_rate_by_837(l, rate, allowed, r):
        put("SP_np_rate_by_837", cents, grp)
        continue
    # detection would call it short here: a rate item past its target date (T-N4, counted in meta detect:rate_past_due), a
    # routine amount (SECOND_RATE) or a clinician's level (PROVIDER_RATE_GAP) not on file, or an unexplained one
    try:
        rule = codes.appeal_rule(l.get("payer_group"), l.get("payer_kind"), **codes.rule_facts(l))
        target = codes.window_end(l.get("payment_date") or l.get("txn_payment_date"), rule)
    except Exception:          # noqa: BLE001  (a probe: a rule that cannot date the line is counted apart)
        target = None
    if target and target < TODAY:
        put("SP_past_target_inside_last_day_T_N4", cents, grp)
    elif det.yard_obs.get(r.get("payer_key"), {}).get(allowed, 0) >= detect.SECOND_RATE_MIN_LINES:
        put("SP_routine_amount_no_review_on_file", cents, grp)
    else:
        put("SP_detection_would_list_unexplained", cents, grp)

late = conn.execute("SELECT value FROM meta WHERE key = ?", (detect.RATE_PAST_DUE_META,)).fetchone()
wiring = conn.execute("SELECT value FROM meta WHERE key = ?", (detect.EMA_WIRING_KEY,)).fetchone()
counts = (json.loads(wiring[0]).get("counts") or {}) if wiring and wiring[0] else {}
keep = ("paid_product_own_amount", "paid_np_rate_by_837", "pa_np_85_rate_unknown", "later_year_rate", "em25_thin_unlisted",
        "em25_thin_unlisted_cents", "mppr_own_product_rate", "mppr_own_product_rate_cents", "on_patient_plan_amount")
print(json.dumps({
    "audit_id": aid, "gap_lines": len(gap), "gap_cents": sum(gap.values()),
    "by_mechanism": {m: {"n": v[0], "cents": v[1]} for m, v in sorted(out.items(), key=lambda kv: -kv[1][1])},
    "by_mechanism_payer_top": [{"mechanism": m, "payer_group": p, "n": v[0], "cents": v[1]}
                               for (m, p), v in sorted(by_payer.items(), key=lambda kv: -kv[1][1])[:40]],
    "rate_past_due_meta": json.loads(late[0]) if late and late[0] else {},
    "detection_counters": {k: counts.get(k) for k in keep if k in counts},
}, indent=1, sort_keys=False))
