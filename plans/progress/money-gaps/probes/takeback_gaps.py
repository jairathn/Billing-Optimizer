"""Private-copy probe, aggregates only: the newest self-audit's takeback lines on no list (selfcheck_audit_items,
category taken_back_in_window, list gap), each sorted into the mechanism (TB1...) that leaves it there. Prints counts
and dollars by mechanism, by how RemitWatch holds the line and by payer group: never a key, a claim id, a check
number, a name or one claim's date. Read only (the store is opened with mode=ro); run it on a copy, after the audit.

usage: python3 -I -B takeback_gaps.py TREE STORE.sqlite
"""
from __future__ import annotations

import collections
import json
import re
import sqlite3
import sys


def bill_sql(s: str) -> str:
    """selfcheck._bill_sql in Python: the id less a trailing C and up to three digits."""
    s = str(s or "")
    for n in (3, 2, 1, 0):
        if re.search(r"C\d{%d}$" % n, s):
            return s[:-(n + 1)]
    return s


def ema_shaped(s: str) -> bool:
    return bool(re.match(r"^F?[A-Z]{2}\d{2}[A-Z0-9]{5,6}$", s or ""))


def has(conn, table):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def cols(conn, table):
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def pair(pos, neg):
    """detect._build_ledger's pairing, simplified (T-I5): each reversal, oldest first, cancels an earlier payment of
    exactly its amount by the same payer id, else one with the same payer claim number. Returns [(reversal, why)] of
    the reversals nothing pairs: 'no_earlier_payment', 'second_reversal', 'another_payer_id', 'another_amount'."""
    left = {p["lk"]: p["paid"] for p in pos}
    lost = []
    for r in sorted(neg, key=lambda x: (x["day"], x["lk"])):
        amt = -r["paid"]
        before = [p for p in pos if p["day"] < r["day"] or (p["day"] == r["day"] and p["ck"] == r["ck"])]
        same = [p for p in before if left[p["lk"]] > 0 and (p["paid"] == amt or left[p["lk"]] == amt)
                and (p["pid"] == r["pid"] or (p["pccn"] and p["pccn"] == r["pccn"]))]
        if same:
            p = sorted(same, key=lambda p: p["day"], reverse=True)[0]
            left[p["lk"]] -= min(left[p["lk"]], amt)
            continue
        if not before:
            why = "no_earlier_payment"
        elif any(p["paid"] == amt and (p["pid"] == r["pid"] or (p["pccn"] and p["pccn"] == r["pccn"])) for p in before):
            why = "second_reversal"
        elif any(p["paid"] == amt for p in before):
            why = "another_payer_id"
        else:
            why = "another_amount"
        lost.append((r, why))
    return lost


def main(tree: str, store: str, out=print) -> dict:
    sys.path.insert(0, tree)
    from remitwatch import selfcheck as sc
    conn = sqlite3.connect(f"file:{store}?mode=ro", uri=True)
    aid = sc._newest_audit_id(conn)
    gaps = conn.execute("""SELECT key, COALESCE(cents,0), payer_group FROM selfcheck_audit_items
                           WHERE audit_id=? AND list='gap' AND category='taken_back_in_window'""", (aid,)).fetchall()
    idx = sc._item_index(conn)
    fcols = cols(conn, "findings")
    rule_col = "state_rule" if "state_rule" in fcols else "NULL"
    has837, hasema = has(conn, "claims_837"), has(conn, "ema_lines")
    pay_cols = cols(conn, "ema_line_payments") if has(conn, "ema_line_payments") else set()
    per = collections.defaultdict(lambda: [0, 0])
    per_held = collections.defaultdict(lambda: [0, 0])
    per_grp = collections.defaultdict(lambda: [0, 0])
    usual = sc._usual_rates(conn)
    for key, cents, grp in gaps:
        bill, svc, code = (str(key).split("|") + ["", "", ""])[:3]
        rows = []
        for (lk, ck, st, paid, day, pc, opc, charge, pname, pid, cfi, pccn, patient) in conn.execute(
                """SELECT l.line_key, l.claim_key, l.claim_status_code, COALESCE(l.paid_cents,0), l.payment_date, l.procedure_code,
                          l.original_procedure_code, COALESCE(l.charge_cents,0), c.payer_name, c.payer_id, c.claim_filing_indicator,
                          c.payer_claim_control_number, COALESCE(NULLIF(c.patient_id,''), c.patient_last || '/' || c.patient_first)
                   FROM lines l JOIN claims c ON c.claim_key = l.claim_key JOIN transactions t ON t.transaction_key = l.transaction_key
                   WHERE COALESCE(t.superseded,0) = 0 AND l.patient_control_number >= ? AND l.patient_control_number < ?
                     AND substr(l.service_date,1,10) = ?""", (bill, bill + "~", svc)):
            pcn_bill = None
            rows.append(dict(lk=lk, ck=ck, st=str(st or ""), paid=int(paid), day=str(day or "")[:10], pc=pc, opc=opc, charge=int(charge),
                             grp=sc._group_kind(pname, cfi)[0], pid=pid or pname, pccn=pccn, patient=patient, pcn_bill=pcn_bill))
        # keep the bill's own lines (the audit's bill of each claim id)
        cks = {r["ck"] for r in rows}
        pcn_of = {}
        for i in range(0, len(cks), 500):
            part = sorted(cks)[i:i + 500]
            pcn_of.update(conn.execute(f"SELECT claim_key, patient_control_number FROM claims WHERE claim_key IN ({','.join('?' * len(part))})", part))
        rows = [r for r in rows if bill_sql(pcn_of.get(r["ck"])) == bill]
        mine = [r for r in rows if (r["opc"] or r["pc"]) == code]
        pos = [r for r in mine if r["paid"] > 0]
        neg = [r for r in mine if r["paid"] < 0]
        taken = -sum(r["paid"] for r in neg)
        day = max((r["day"] for r in neg), default="")
        who = max(neg, key=lambda r: r["day"])["grp"] if neg else grp
        top = max((r["paid"] for r in pos), default=0)
        after = [r for r in mine if r["paid"] >= 0 and r["day"] >= day and r["st"] != "22"]
        adj = collections.defaultdict(list)
        lks = [r["lk"] for r in after]
        for i in range(0, len(lks), 500):
            part = lks[i:i + 500]
            for lk, g, rc, a in conn.execute(f"SELECT line_key, group_code, reason_code, amount_cents FROM adjustments WHERE line_key IN ({','.join('?' * len(part))})", part):
                adj[lk].append((g, str(rc), int(a or 0)))
        ents = sc._line_entries(idx, {"key": key, "category": "taken_back_in_window"})
        held, fid = sc._held_as(ents)
        rule = None
        if fid:
            got = conn.execute(f"SELECT {rule_col}, signal FROM findings WHERE finding_id=?", (fid,)).fetchone()
            rule = f"{got[1]}:{got[0]}" if got else None
        whole = [e for e in (idx.get("whole") or {}).get(bill, []) if e[1] in sc.LISTED and e[2] in sc.OPEN_STATUSES]
        # the bill's claims processed as a whole denial (status 4) on or after the takeback, by the payer that took it
        st4 = [r for r in rows if r["st"] == "4" and r["day"] >= day] or [1 for (s4,) in conn.execute(
            """SELECT 1 FROM claims c JOIN transactions t ON t.transaction_key=c.transaction_key WHERE c.patient_control_number >= ?
               AND c.patient_control_number < ? AND c.claim_status_code='4' AND COALESCE(t.superseded,0)=0 AND COALESCE(t.payment_date,'') >= ?""",
            (bill, bill + "~", day)) if s4]
        lost = pair(pos, neg)
        same_after = [r for r in after if r["grp"] == who and r["st"] in ("1", "2", "3", "19")]
        pr = sum(a for r in same_after for g, rc, a in adj[r["lk"]] if g == "PR" and a > 0)
        co45 = any(r["paid"] == 0 and sum(a for g, rc, a in adj[r["lk"]] if rc == "45" and g in ("CO", "OA", "PI")) >= max(r["charge"], 1)
                   for r in same_after)
        # the same payer's $0 answer since, with no patient share: its reasons (the routine CO-45 aside)
        zero_other = {f"{g}-{rc}" for r in same_after if r["paid"] == 0 for g, rc, a in adj[r["lk"]] if a > 0 and g != "PR"
                      and not (rc == "45" and not co45)} if not pr else set()
        other_primary = [r for r in after if r["paid"] > 0 and r["grp"] != who and r["st"] in ("1", "19")]
        same_paid = [r for r in same_after if r["paid"] > 0]
        recode = [r for r in rows if (r["opc"] or r["pc"]) != code and r["paid"] > 0 and r["day"] >= day]
        # the payer's SVC06 (the code as billed) on some processings of the service and not on others: the audit keys each
        # line by COALESCE(SVC06, SVC01), so one service's payment and its reversal or repayment fall under two keys
        adjud = {r["pc"] for r in mine if r["opc"] and r["opc"] != r["pc"]}
        split06 = bool(adjud) and any(r["pc"] in adjud and not r["opc"] for r in rows)
        # the same patient's answers of the service on another bill since the first payment (detect's 'rebilled'): paid
        # there, or answered there without payment (that bill's own item is the work, under that bill's key)
        rebilled = rebilled_paid = 0
        pats = {r["patient"] for r in pos + neg if r["patient"]}
        first_paid = min((r["day"] for r in pos), default="")
        if pats:
            for n, n_paid in conn.execute(f"""SELECT COUNT(*), SUM(CASE WHEN COALESCE(l.paid_cents,0) > 0 THEN 1 ELSE 0 END)
                                         FROM lines l JOIN claims c ON c.claim_key=l.claim_key
                                         WHERE substr(l.service_date,1,10)=? AND COALESCE(l.original_procedure_code, l.procedure_code)=?
                                           AND COALESCE(l.paid_cents,0) >= 0 AND l.patient_control_number NOT LIKE ? AND l.payment_date > ?
                                           AND COALESCE(NULLIF(c.patient_id,''), c.patient_last || '/' || c.patient_first) IN ({','.join('?' * len(pats))})""",
                                     [svc, code, bill + "%", first_paid] + sorted(pats)):
                rebilled, rebilled_paid = n or 0, n_paid or 0
        void = False
        if has837:
            sends = conn.execute("""SELECT bht_created, TRIM(COALESCE(frequency_code,'')) FROM claims_837 WHERE patient_control_number >= ?
                                    AND patient_control_number < ?""", (bill, bill + "~")).fetchall()
            paid_on = max((r["day"] for r in pos if r["day"] <= day), default="")
            voids = [str(d)[:10] for d, f in sends if f == "8" and d and str(d)[:10] >= paid_on]
            if voids and not any(f != "8" and str(d)[:10] >= max(voids) for d, f in sends if d):
                void = True
        ema_again = ema_all = ema_neg = 0
        if hasema and pay_cols:
            links = [lk for (lk,) in conn.execute("SELECT link FROM ema_lines WHERE bill=? AND svc=? AND cpt=?", (bill, svc, code))]
            if hasema and not void:
                st = conn.execute("SELECT COUNT(*), SUM(CASE WHEN status_class='void' THEN 1 ELSE 0 END), SUM(COALESCE(charges,0)) FROM ema_lines "
                                  "WHERE bill=? AND svc=? AND cpt=?", (bill, svc, code)).fetchone()
                void = bool(st[0]) and st[0] == st[1] and (st[2] or 0) <= 0
            for lk in links:
                for posted, c, in835 in conn.execute("SELECT posted, COALESCE(ins_paid,0), COALESCE(in_835,0) FROM ema_line_payments WHERE link=? AND svc=? AND cpt=?",
                                                     (lk, svc, code)):
                    ema_all += c
                    if c < 0:
                        ema_neg += -c
                    if c > 0 and str(posted or "") > day and not in835:
                        ema_again += c
        # the mechanism, first match (TB numbers as in the diagnosis)
        # a reversal of a payment not on file proves that payment was made (off the feed): count it as paid; a second
        # reversal of an amount already reversed may be a second delivery: leave it out. Is the service paid then?
        phantom = sum(-r["paid"] for r, why in lost if why == "no_earlier_payment")
        dup = sum(-r["paid"] for r, why in lost if why == "second_reversal")
        left_eff = sum(r["paid"] for r in pos) + phantom - (taken - dup)
        top_eff = max([top] + [-r["paid"] for r, why in lost if why == "no_earlier_payment"])
        lost_paid = bool(lost) and all(why in ("no_earlier_payment", "second_reversal") for _r, why in lost) \
            and left_eff >= 0.5 * max(top_eff, 1)
        usual_same = usual.get((who, code))
        nolist = held in ("no_item", "closed_by_remitwatch")
        if held == "no_item" and split06:
            m = "TB14 the payer's SVC06 splits the service across two codes"
        elif held == "no_item" and whole and st4:
            m = "TB1 whole-claim re-denial held by a claim item the takeback kind does not read"
        elif held == "no_item" and lost and not lost_paid:
            m = "TB2 a reversal the ledger pairs with nothing, nothing paid since: " + lost[0][1]
        elif held == "no_item" and lost_paid:
            m = "TB3 a reversal the ledger pairs with nothing, the service paid on file after it: " + lost[0][1]
        elif held == "no_item" and void:
            m = "TB12 the practice voided the charge"
        elif held == "no_item" and same_after and not same_paid and pr >= 0.5 * max(top, 1):
            m = "TB4 reprocessed to the patient's share"
        elif nolist and other_primary:
            o = max(other_primary, key=lambda r: r["paid"])
            u = usual.get((o["grp"], code))
            m = "TB5 paid since by another payer as primary: " + ("no usual on file" if not u else
                                                                  "at or above that payer's usual" if o["paid"] >= 0.95 * u else "below that payer's usual")
        elif nolist and same_paid:
            p_ = max(r["paid"] for r in same_paid)
            m = "TB6 paid again by the same payer, under half the first payment: " + (
                "no usual on file" if not usual_same else "at or above its usual" if p_ >= 0.95 * usual_same else "below its usual")
        elif held == "no_item" and (co45 or zero_other):
            m = "TB7 reprocessed to $0 with no item: " + ("whole-charge CO-45" if co45 else "reasons " + ",".join(sorted(zero_other)))
        elif held == "no_item" and (recode or rebilled_paid):
            m = "TB9 paid again under another code or on another bill"
        elif held == "no_item" and rebilled:
            m = "TB9 billed again on another bill, answered there without payment (that bill's item)"
        elif held == "no_item" and code in ("G2211", "99024"):
            m = "TB16 G2211 or 99024 (detection lists none)"
        elif held == "no_item" and not ema_shaped(bill):
            m = "TB17 a claim id outside EMA's shape (bill keys differ)"
        elif rule and rule.endswith("repaid_after_takeback"):
            m = ("TB8 paid again off-feed (EMA): repaid_after_takeback" if ema_again >= 0.95 * taken
                 else "TB13 repaid_after_takeback on EMA's untaken posting")
        elif rule and rule.endswith("takeback_netted"):
            m = "TB9 paid again under another code or on another bill (netted)"
        elif rule and rule.endswith("second_share_taken_back_correctly"):
            m = "TB15 a second payer's share taken back after the first payer's CO denial"
        elif held == "expired" and who == "Medicaid KY":
            m = "TB11 Kentucky Medicaid: the audit's 12-month corrected-claim window"
        elif held != "no_item" and ema_again >= 0.5 * max(taken, 1):
            m = f"TB8 paid again off-feed (EMA): the new answer's item is {held} ({rule})"
        elif held != "no_item":
            m = f"TB10 the new answer's own item is {held} ({rule})"
        else:
            m = "unclassified"
        per[m][0] += 1
        per[m][1] += cents
        per_held[(m, held)][0] += 1
        per_held[(m, held)][1] += cents
        per_grp[(m.split(" ")[0], who or "?")][0] += 1
        per_grp[(m.split(" ")[0], who or "?")][1] += cents
    out(f"takeback lines on no list: {len(gaps)}, ${sum(c for _k, c, _g in gaps) / 100:,.2f}")
    for m, (n, c) in sorted(per.items(), key=lambda x: -x[1][1]):
        out(f"  {n:4} lines ${c / 100:>11,.2f}  {m}")
    out("by mechanism and holding:")
    for (m, h), (n, c) in sorted(per_held.items(), key=lambda x: -x[1][1]):
        out(f"  {n:4} lines ${c / 100:>11,.2f}  {m.split(' ')[0]:<5} {h}")
    out("by mechanism and payer group:")
    for (m, g), (n, c) in sorted(per_grp.items(), key=lambda x: -x[1][1]):
        out(f"  {n:4} lines ${c / 100:>11,.2f}  {m:<5} {g}")
    conn.close()
    return {m: tuple(v) for m, v in per.items()}


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
