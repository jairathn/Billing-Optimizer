"""
Work a person already did, decisions a person already made, and money the payer's processing or the patient already
settled: the rules that keep such an item off the billers' Work now (guard A; the item-by-item reviews of December 2026,
clusters K7 and K11 and wave 2a's decided, settled and patient-side clusters).

Each rule reads only the facts states.facts_of gathers for the item (the 835s, the 837s, EMA's lines with their payments
and reasons, the A/R) and returns the state it decides, with dated proof rows, or None. states._decide calls them at fixed
points, always after a person's own status (a person's decision is never overwritten by an automatic one). Rules only:
nothing here reads text it cannot classify, and nothing closes on EMA's claim status alone (a posting of money, a write-off
posting, a charge reversal, a payer's answer or a send is the proof).

The owner's switches (kept the way the skin substitute policy is kept: on or off, who, when, every change):
  staff_writeoffs        a write-off a person posted in EMA takes the item off the billers' list (on by default)
  patient_paid_settles   a patient's payment of the whole charge settles a payer's denial or missing answer (on by default)
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from typing import Any

from . import states as S

# ------------------------------------------------------------------------------------------------ the owner's switches
SWITCH_PREFIX = "policy:switch:"
SWITCHES: dict[str, dict] = {
    "staff_writeoffs": {
        "default": True,
        "title": "Write-offs staff posted in EMA",
        "on": "A write-off a person posted in EMA after the payer's last answer, on a day no remittance was posted, is that "
              "person's decision: the item leaves the billers' Work now for the list of staff write-offs on this page, counted "
              "every week with what can still be recovered. Pursue on an item, or on its pattern in the write-off policy on this page, "
              "brings it back to Work now.",
        "off": "Write-offs staff posted in EMA stay on the billers' Work now while the money can still be recovered.",
    },
    "patient_paid_settles": {
        "default": True,
        "title": "A patient's payment of the whole charge",
        "on": "When EMA shows the patient paid the whole charge of a service (the line closed at $0 with no insurance money), "
              "the payer's denial of it, or its missing answer, is settled by the patient: done, with EMA's payments as proof.",
        "off": "A service the patient paid in full stays on Work now while the payer's denial can still be appealed.",
    },
}


def switch_record(conn: sqlite3.Connection, name: str) -> dict:
    """One switch as it stands: {'name', 'on', 'by', 'at', 'default' (no change saved yet), 'history'}."""
    rec = S._meta(conn, SWITCH_PREFIX + name, None)
    if not isinstance(rec, dict) or not isinstance(rec.get("on"), bool):
        return {"name": name, "on": bool(SWITCHES[name]["default"]), "by": "", "at": "", "default": True, "history": []}
    hist = [h for h in rec.get("history") or [] if isinstance(h, dict)]
    return {"name": name, "on": rec["on"], "by": str(rec.get("by") or ""), "at": str(rec.get("at") or ""), "default": False,
            "history": hist}


def switch_view(conn: sqlite3.Connection, run_at: Any = None) -> list[dict]:
    """The owner's switches for the Write-off policy page: each record with its title and its words on and off, and whether
    the newest analysis has applied it (pending: changed after that analysis began)."""
    out = []
    for name, d in SWITCHES.items():
        rec = switch_record(conn, name)
        pending = bool(rec["history"]) and (not run_at or str(rec["at"]) > str(run_at))
        out.append(dict(rec, title=d["title"], on_words=d["on"], off_words=d["off"], pending=pending))
    return out


def switches(conn: sqlite3.Connection) -> dict[str, bool]:
    """{switch name: on} for the states' context."""
    return {n: switch_record(conn, n)["on"] for n in SWITCHES}


def switch_on(fx: dict, name: str) -> bool:
    sw = (fx.get("ctx") or {}).get("switches")
    if not isinstance(sw, dict) or name not in sw:
        return bool(SWITCHES[name]["default"])
    return bool(sw[name])


def record_switch(conn: sqlite3.Connection, a: dict) -> bool:
    """actions.apply's 'owner_switch' entry: {'name', 'on', 'actor', 'at'}. Every change is kept with who and when; the
    newest by its own time decides, so a replay, or an older entry read after a newer one, changes only the history."""
    name, on = str(a.get("name") or ""), a.get("on")
    if name not in SWITCHES or not isinstance(on, bool):
        return True             # nothing a later run could do with it either
    conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    row = conn.execute("SELECT value FROM meta WHERE key=?", (SWITCH_PREFIX + name,)).fetchone()
    try:
        rec = json.loads(row[0]) if row and row[0] else {}
    except ValueError as exc:
        from . import runlog
        runlog.caught(exc, "settled:switch", level="warning")      # a record that does not read: this change starts it again
        rec = {}
    hist = [h for h in (rec.get("history") if isinstance(rec, dict) else None) or [] if isinstance(h, dict)]
    at = str(a.get("at") or datetime.now(timezone.utc).isoformat(timespec="seconds"))[:40]
    entry = {"on": on, "by": str(a.get("actor") or "")[:80], "at": at}
    if entry not in hist:
        hist.append(entry)
    hist = sorted(hist, key=lambda h: str(h.get("at") or ""))
    top = hist[-1]
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                 (SWITCH_PREFIX + name, json.dumps({"on": bool(top.get("on")), "by": top.get("by"), "at": top.get("at"),
                                                    "history": hist})))
    return True


# ------------------------------------------------------------------------------------- bulk postings, never a decision
# A reason posted on this many patients' lines on one day with no payment posted on them is a bulk posting (the review
# found EMA days with one reason on 13 to 39 patients' claims, one of them the same $29.19 on 39): nobody's decision on
# the item. A write-off this small is a small-balance clean-up, nobody's decision either.
BATCH_PATIENTS = 10
SMALL_BALANCE_CENTS = 500
# A person's clean-up is not a bulk posting (the sweep of 2 Dec 2026: CO-16 on 27 patients' unpaid lines, CO-97 on 12 and
# on 22): on such a day at least half the rows write off the whole charge (to $1) of a line the payer paid nothing on,
# weeks after the line's first insurance posting. Late filing (CO-29) is left to its own rules: its clean-ups are not
# read as one person's decision on each item (the one item the review judged right on such a day was a CO-29 one).
WHOLE_CHARGE_SLACK_CENTS = 100
SWEEP_LEFT_OUT = frozenset({"29"})


def bulk_days(conn: sqlite3.Connection) -> tuple[set, dict]:
    """The days EMA shows one reason posted on BATCH_PATIENTS or more patients' lines with no payment on them that day,
    split in two: ({(day, group, code)}: bulk postings, nobody's decision on the item; {(day, group, code): {'lines',
    'patients'}}: a person's clean-up of unpaid denied lines, read line by line as that person's decision). A day is a
    clean-up when at least half of its rows write off at least the line's charge less $1, on a line with no insurance
    money, posted after the line's first insurance posting (the payer's answer), for a reason other than late filing."""
    if not (S._table(conn, "ema_line_reasons") and S._table(conn, "ema_lines")):
        return set(), {}
    no_pay = ("AND NOT EXISTS (SELECT 1 FROM ema_line_payments y WHERE y.link = z.link AND y.svc = z.svc AND y.cpt = z.cpt "
              "AND y.posted = z.first_posted)") if S._table(conn, "ema_line_payments") else ""
    lcols = S._cols(conn, "ema_lines")
    # a store whose lines carry no first insurance posting cannot tell a clean-up from a bulk posting: every such day stays bulk
    whole = (f"""CASE WHEN COALESCE(l.charges, 0) > 0
                       AND COALESCE(z.contractual, 0) + COALESCE(z.noncontractual, 0) >= COALESCE(l.charges, 0) - {WHOLE_CHARGE_SLACK_CENTS}
                       AND COALESCE(l.ins_paid, 0) <= 0 AND l.first_ins_posting IS NOT NULL
                       AND z.first_posted > l.first_ins_posting THEN 1 ELSE 0 END"""
             if {"charges", "ins_paid", "first_ins_posting"} <= lcols else "0")
    q = f"""SELECT z.first_posted, z.grp, z.code, COUNT(*), COUNT(DISTINCT COALESCE(l.person, -l.link)), SUM({whole})
            FROM ema_line_reasons z
            JOIN ema_lines l ON l.link = z.link AND l.svc = z.svc AND l.cpt = z.cpt
            WHERE z.first_posted IS NOT NULL AND COALESCE(z.grp, '') NOT IN ('', 'PR')
              AND COALESCE(z.contractual, 0) + COALESCE(z.noncontractual, 0) > 0 {no_pay}
            GROUP BY z.first_posted, z.grp, z.code HAVING COUNT(DISTINCT COALESCE(l.person, -l.link)) >= ?"""
    batch: set = set()
    sweeps: dict = {}
    try:
        for day, grp, code, rows, people, wholes in conn.execute(q, (BATCH_PATIENTS,)):
            if str(code or "").strip().upper() not in SWEEP_LEFT_OUT and int(wholes or 0) * 2 >= int(rows or 0) > 0:
                sweeps[(day, grp, code)] = {"lines": int(rows), "patients": int(people or 0)}
            else:
                batch.add((day, grp, code))
    except sqlite3.Error as exc:
        from . import runlog
        runlog.caught(exc, "settled:batch_days", level="warning")   # without it every late write-off is read one by one
        return set(), {}
    return batch, sweeps


def batch_days(conn: sqlite3.Connection) -> set:
    """{(day, group, code)}: the reasons EMA posted in bulk on a day with no payment on the lines (BATCH_PATIENTS), less a
    person's clean-ups of unpaid denied lines (bulk_days)."""
    return bulk_days(conn)[0]


# ------------------------------------------------------------------------------------------------------------ helpers
COST_SHARE = frozenset({"1", "2", "3"})
SHARE_WORDS = {"1": "deductible", "2": "coinsurance", "3": "copay"}
STAFF_RULES = ("staff_writeoff", "patient_share_written_off", "charge_removed")


def _usd(c: Any) -> str:
    return "$0" if not c else S.usd(c)


def _day(d: Any) -> str:
    return S.day(d)


def _keys(f: dict) -> set:
    return {(str(s or "")[:10], c) for s, c in S._service_keys(f)}


def _of_service(x: dict, keys: set) -> bool:
    return bool(x.get("line_key")) and (not keys or (str(x.get("svc") or "")[:10], x.get("code")) in keys)


def _reconcile(tot: dict, what: str = "") -> dict:
    """EMA's line reconciled to the cent (its balance is the charge less every posting, so it does)."""
    adj = tot["contractual"] + tot["noncontractual"] + tot["pat_adj"]
    return {"source": "production", "kind": "reconcile", "text": (
        f"EMA's line: charge {_usd(tot['charges'])} = insurance {_usd(tot['ins_paid'])} + patient {_usd(tot['pat_paid'])} + adjustments "
        f"{_usd(adj)}{what} + open {_usd(tot['balance'])}")}


def _company(group: Any) -> str:
    from .detect import payer_company
    return payer_company(group) if group else ""


def same_company(a: Any, b: Any) -> bool:
    """The same payer, or the same company under another of its groups (an Anthem Medicare Advantage bill answered under
    Anthem's own group)."""
    if S._same_payer(a, b):
        return True
    ca, cb = _company(a), _company(b)
    return bool(ca) and ca == cb


def _manual_since(fx: dict, day: str) -> bool:
    """A person set the item's status on or after `day` (the owner's Pursue sets it back to To do): that decision wins."""
    return any(e.get("kind") == "manual" and S._pday(e.get("at")) >= day for e in fx["rw"]["events"])


# ----------------------------------------------------------------------- the payer's processing put it on the patient
def share_processing(fx: dict) -> list[dict] | None:
    """For each of the item's services, a standing processing as the payer that pays first (status 1 or 19) by any payer,
    not the item's own answer, that allowed it and put all of the allowed amount on the patient's deductible, coinsurance
    or copay, paying nothing (K11, D1, D2): [row, ...] in the services' order, or None when a service has none. A line the
    processing denied (nothing allowed) is never settled by its neighbours' share (K13's check)."""
    f = fx["item"]
    keys = sorted(_keys(f))
    if not keys:
        return None
    rows = S.standing_rows(fx["r835"]["rows"])
    out = []
    for svc, code in keys:
        hit = None
        for x in rows:
            if not x.get("line_key") or x["line_key"] == f.get("line_key") or x.get("code") != code or str(x.get("svc") or "")[:10] != svc:
                continue
            if x.get("status") not in ("1", "19") or (x.get("paid") or 0) > 0:
                continue
            alw = x.get("allowed") or 0
            share = sum(a for g, c, a in x["adj"] if g == "PR" and c in COST_SHARE)
            other = any(a and g == "PR" and c not in COST_SHARE for g, c, a in x["adj"])
            if alw > 0 and not other and abs(share - alw) <= 100:
                if hit is None or (x.get("date") or "") > (hit.get("date") or ""):
                    hit = x
        if hit is None:
            return None
        out.append(hit)
    return out


def _share_words(x: dict) -> str:
    codes = sorted({c for g, c, a in x["adj"] if g == "PR" and c in COST_SHARE and a})
    return ", ".join(f"PR-{c} ({SHARE_WORDS[c]})" for c in codes)


def _share_row(x: dict) -> dict:
    share = sum(a for g, c, a in x["adj"] if g == "PR" and c in COST_SHARE)
    contr = sum(a for g, c, a in x["adj"] if g in ("CO", "OA", "PI"))
    grp = S.row_group(x)[0]
    return {"source": "835", "kind": "proof", "date": x.get("date"),
            "text": f"{grp} processed {x.get('code')} on {_day(x.get('date'))}: charge {_usd(x.get('charge'))} = allowed "
                    f"{_usd(x.get('allowed'))} + contractual {_usd(contr)}; all {_usd(share)} allowed on the patient ({_share_words(x)}), paid $0.00"}


OTHER_PAYER_WORDS = ("26", "27", "200", "22", "109", "31", "177", "B9", "B11", "A1")


def applied_to_share(fx: dict, put) -> dict | None:
    """K11 and D1: the payer itself (a copy's denial: OA-18, CO-151, CO-16) or the payer that covered the day (a wrong
    payer's coverage denial) processed the service and put all of it on the patient's share: settled, done. D2: another
    payer's denial of a service the first payer put on the patient: done when EMA shows the patient paid that share, else
    the patient's side in rule 8's words (never for a Medicaid plan's denial, whose member owes nothing)."""
    f = fx["item"]
    if f.get("category") not in ("denial", "bundling") or f.get("signal") in S.OWN_RULES:
        return None
    hits = share_processing(fx)
    if not hits:
        return None
    rows = [_share_row(x) for x in hits]
    first = hits[0]
    grp = S.row_group(first)[0]
    mine = f.get("payer_group")
    carc = str(f.get("carc") or "")
    same = all(same_company(S.row_group(x)[0], mine) for x in hits)
    share = sum(a for x in hits for g, c, a in x["adj"] if g == "PR" and c in COST_SHARE)
    if same or carc in OTHER_PAYER_WORDS or carc in S.OTHER_PAYER_CARCS:
        who = "The payer" if same else grp
        text = (f"{who} processed the service on {_day(first.get('date'))} and put all {_usd(share)} it allowed on the patient "
                f"({_share_words(first)}), paying nothing: " + (
                    f"this answer ({S._carcs_text(fx)}) is of a copy of the claim, so nothing is owed by the payer" if same else
                    f"{mine or 'this payer'}'s denial ({S._carcs_text(fx)}) asks nothing more of anyone"))
        return put("done", "applied_to_patient_share", text, rows)
    # D2: a second payer's denial of what the first payer left on the patient
    tot = S._ema_line_totals(fx)
    if tot["n"] and not tot["several"] and tot["pat_paid"] > 0 and tot["pat_paid"] + tot["pat_adj"] + 100 >= share > 0 \
            and tot["balance"] <= 0:
        off = f" and {_usd(tot['pat_adj'])} taken off the patient's balance" if tot["pat_adj"] > 0 else ""
        text = (f"{grp} allowed the service and put all {_usd(share)} on the patient ({_share_words(first)}); {mine or 'this payer'} "
                f"then denied it ({S._carcs_text(fx)}), and EMA shows {_usd(tot['pat_paid'])} paid by the patient{off} and the line "
                "closed: settled by the patient")
        return put("done", "paid_by_patient_after_first_payer", text, rows + [_reconcile(tot)])
    if f.get("payer_kind") == "medicaid" or S.medicaid_member(fx) == "yes":
        return None             # a Medicaid plan's member owes nothing: the denial stays the plan's to work
    if not tot["n"] or tot["several"]:
        return None             # the patient's side shows only on EMA's line of the service: never a bill on a guess
    left = max(share - max(tot["pat_paid"], 0) - max(tot["pat_adj"], 0), 0)
    if left <= 100:
        return None
    paid = f" (EMA shows {_usd(tot['pat_paid'])} paid by the patient)" if tot["n"] and tot["pat_paid"] > 0 else ""
    text = (f"{grp} allowed the service and put {_usd(share)} on the patient ({_share_words(first)}); {mine or 'this payer'} "
            f"then denied it ({S._carcs_text(fx)}): bill the patient {_usd(left)}{paid}")
    return put("work_now", "bill_patient_denial", text, rows)


# ---------------------------------------------------------------------------------- a charge EMA reversed to $0 (H)
MOVED_CARCS = frozenset(S.OTHER_PAYER_CARCS | {"24", "B15", "26", "27", "31", "200"})

def _rebill(fx: dict, conn: sqlite3.Connection | None, lines: list[dict]) -> dict | None:
    """A new bill of a service EMA took off this claim: the same patient's line of the same day and code on another EMA
    claim, or an 837 of the bill under another claim id carrying it."""
    f = fx["item"]
    if conn is not None and S._table(conn, "ema_lines"):
        for ln in lines:
            try:
                r = conn.execute("SELECT person FROM ema_lines WHERE link=? AND svc=? AND cpt=?", (ln["link"], ln["svc"], ln["cpt"])).fetchone()
                if not r or r[0] is None:
                    continue
                o = conn.execute("""SELECT link, payer_group, charges, ins_paid, balance, first_charge_posted FROM ema_lines
                                    WHERE person=? AND svc=? AND cpt=? AND link<>? AND COALESCE(charges, 0) > 0
                                    ORDER BY first_charge_posted DESC LIMIT 1""", (r[0], ln["svc"], ln["cpt"], ln["link"])).fetchone()
            except sqlite3.Error as exc:
                from . import runlog
                runlog.caught(exc, "settled:rebill", level="warning")     # the search is a read: no rebill found
                return None
            if o:
                paid = f", insurance paid {_usd(o[3])}" if o[3] else ""
                return {"source": "production", "kind": "rebill", "date": o[5],
                        "text": f"The service is charged on another EMA claim ({o[1] or 'payer not named'}, {_usd(o[2])} charged{paid}, "
                                f"{_usd(o[4])} open)"}
    pcn = f.get("patient_control_number")
    keys = _keys(f)
    for s in sorted(fx.get("s837") or [], key=lambda s: s["date"], reverse=True):
        if s["claim_id"] != pcn and s.get("freq") != "8" and (not keys or keys & {(str(a)[:10], b) for a, b in s["services"]}):
            return {"source": "837", "kind": "rebill", "date": s["date"],
                    "text": f"Billed again on {_day(s['date'])} under another claim id (837 claim file to {s.get('payer') or 'a payer'})"}
    return None


def charge_reversed(fx: dict, put) -> dict | None:
    """H: EMA reversed the item's charge to $0 (no units left, no money posted): the practice moved or removed the charge,
    a person's decision. Done, with the reversal as proof and the new bill linked when one is on file (charge_moved); a
    charge removed with no new bill found is done too and is listed on the owner's report of staff write-offs
    (charge_removed)."""
    lines = fx["ema"]["lines"]
    f = fx["item"]
    if not lines or (f.get("charge_cents") or 0) <= 0:
        return None
    # a line that never carried the charge on this claim (only the payer's $0 posting is on it) shows a move only when the
    # payer's answer named another payer: the visit was billed on another claim to the right one. Otherwise its charge may
    # sit on a line EMA keys another way, so nothing is read from it
    moved = str(f.get("carc") or "") in MOVED_CARCS or f.get("signal") in ("DENIED_MISSING_PRIMARY", "DENIED_COVERAGE_DATES")
    for ln in lines:
        # no charge and no units left on EMA's line of a service the payer was billed for, and no money or adjustment on
        # it (EMA reversed the charge, or the visit was re-created on another claim and only the payer's $0 posting is left)
        if (ln.get("charges") or 0) != 0 or (ln.get("units") or 0) != 0 or not (ln.get("first_charge_posted") or moved):
            return None
        if any(ln.get(k) for k in ("ins_paid", "pat_paid_joined", "pat_adj_joined", "contractual", "noncontractual")) or (ln.get("balance") or 0) != 0:
            return None
    when = max(str(ln.get("last_posted") or "") for ln in lines) or None
    codes = ", ".join(sorted({str(ln.get("cpt") or "") for ln in lines}))
    first = min((str(ln["first_charge_posted"]) for ln in lines if ln.get("first_charge_posted")), default="")
    # a reversal only where every line carried the charge first: a line that never did holds no posting of a person's
    # (the payer's $0 posting is its only row), so nothing on it proves the charge was taken off
    reversed_ = all(ln.get("first_charge_posted") for ln in lines)
    rev = {"source": "production", "kind": "reversal" if reversed_ else "ema_line", "date": when,
           "text": f"EMA's line of {codes} carries no charge and no units" + (f" (first charged {_day(first)})" if first else "")
                   + f", newest posting {_day(when)}: the {_usd(f.get('charge_cents'))} billed is off the claim and nothing is open on it"}
    new = _rebill(fx, fx.get("_conn"), lines)
    if new:
        took = (f"EMA took this charge off the claim ($0 left by {_day(when)})" if reversed_ else
                f"EMA's line of this claim never carried the charge (only the payer's answer is posted on it, {_day(when)})")
        return put("done", "charge_moved", f"{took} and the service was billed again: {new['text'][0].lower()}{new['text'][1:]}. "
                   "Its money is followed on that bill", [rev, new])
    if not reversed_:
        # H pre-empted J here: with no reversal and no new bill on file, the later rules decide (a coverage denial while
        # EMA holds another company's plan is sent to that plan, rebill_covering_payer)
        return None
    return put("done", "charge_removed", f"EMA took this charge off the claim ($0 left by {_day(when)}) and no new bill of the "
               f"service is on file: a person removed the charge ({_usd(f.get('charge_cents'))}). It is on the owner's report of "
               "staff write-offs", [rev])


# --------------------------------------------------------------------------- a write-off a person posted in EMA (K1)
def _owner_pursues(fx: dict, late: list[dict]) -> bool:
    """The owner chose Pursue on the Write-off policy page for the item's write-off pattern (the 'ema_policy' action, kept
    in ema:writeoff_policy): the pattern EMA's outcome names, or one of the write-offs a person posted. That page promises
    'the items stay in the work queue', and the owner's decision outranks a biller's write-off."""
    pol = (fx.get("ctx") or {}).get("policy") or {}
    if not pol:
        return False
    from .ema_checks import _pattern
    f = fx["item"]
    pats = {(fx.get("outcome") or {}).get("pattern")} | {_pattern(f, f"{z['grp']}-{z['code']}") for z in late}
    return any((pol.get(p) or {}).get("decision") == "pursue" for p in pats if p)


def staff_writeoff(fx: dict, work_ev: list, today: str, put, lastw: str | None = None) -> dict | None:
    """K1, L1, M, C19, K2: a write-off a person posted in EMA after the payer's last answer, on a day no remittance was
    posted on the line, that closed the line: that person's decision. The item leaves the billers' Work now (accepted)
    for the owner's list of staff write-offs, counted every week with what can still be recovered (rule 2: a person
    decided it). Not for a bulk posting (batch_days; a person's clean-up of unpaid denied lines on many patients is read
    line by line, with the day's count as proof), a small-balance clean-up (never the whole charge of a line the payer
    and the patient paid nothing on: that is a person's decision at any size), a write-off older than the newest work on
    the item (the work reopened it), one a person set the item back to To do after (the owner's Pursue on the item), or
    one of a pattern the owner chose Pursue for on the Write-off policy page. The owner's switch staff_writeoffs turns the
    rule off."""
    if not switch_on(fx, "staff_writeoffs"):
        return None
    f = fx["item"]
    tot = S._ema_line_totals(fx)
    if not tot["n"] or tot["several"] or tot["balance"] > 0:
        return None
    ema = fx["ema"]
    remit = {p["posted"] for p in ema["pays"] if p.get("posted") and (p.get("cents") or p.get("check"))}
    keys = _keys(f)
    answers = [str(x["date"])[:10] for x in fx["r835"]["rows"] if x.get("date") and _of_service(x, keys)]
    if not answers and not remit:
        return None             # no payer answer on file: nothing to have decided after
    last = max(answers + sorted(remit))
    batch = (fx.get("ctx") or {}).get("batch_days") or set()
    late = [z for z in ema["reasons"] if z.get("grp") not in ("", "PR", None) and (z.get("contr") or 0) + (z.get("nonc") or 0) > 0
            and z.get("first") and z["first"] not in remit and z["first"] > last and (z["first"], z["grp"], z["code"]) not in batch]
    cents = sum((z.get("contr") or 0) + (z.get("nonc") or 0) for z in late)
    # the write-off is what closed the line: at least half of what the line carried after the insurance and patient money
    # (the item's own size when smaller), never a clean-up of cents beside an automatic write-off
    owed = S._owed(f, fx)
    rest = max(tot["charges"] - tot["ins_paid"] - tot["pat_paid"], 0)
    base = min(x for x in (owed, rest) if x > 0) if (owed > 0 or rest > 0) else 0
    # the small-balance exit is for cents cleaned up beside the payer's or the patient's money; the whole charge of a line
    # nobody paid anything on, written off weeks after the answer, is a person's decision at any size (the sweep's J3301 at
    # $1.57). The owner's no-floor decision stands: the item is decided, and still counted on the staff write-off list
    whole_line = (tot["charges"] > 0 and tot["ins_paid"] <= 0 and tot["pat_paid"] <= 0
                  and cents >= tot["charges"] - WHOLE_CHARGE_SLACK_CENTS)
    if (cents < SMALL_BALANCE_CENTS and not whole_line) or (base and cents * 2 < base):
        return None
    when = max(z["first"] for z in late)
    work = [e for e in work_ev if e.get("dated_by") != "first_report" and not e.get("crossover") and e.get("date")]
    if any(e["date"] > when for e in work) or _manual_since(fx, when) or _owner_pursues(fx, late):
        return None
    codes = ", ".join(sorted({f"{z['grp']}-{z['code']}" for z in late}))
    rows = [{"source": "production", "kind": "write_off", "date": when,
             "text": f"Written off in EMA on {_day(when)}: {_usd(cents)} ({codes}), on a day no remittance was posted on this line"},
            {"source": "835" if last in answers else "production", "kind": "answer", "date": last,
             "text": f"The payer's last answer on file: {_day(last)}"}]
    # a person's clean-up of many patients' unpaid lines that day (bulk_days): the day's count is part of the proof
    sweeps = (fx.get("ctx") or {}).get("sweep_days") or {}
    swept = sorted({(z["first"], z["grp"], z["code"]) for z in late if (z["first"], z["grp"], z["code"]) in sweeps})
    for day_, grp_, code_ in swept:
        n = sweeps[(day_, grp_, code_)]
        rows.insert(1, {"source": "production", "kind": "sweep", "date": day_,
                        "text": f"On {_day(day_)} the same write-off ({grp_}-{code_}) was posted on {n['lines']} lines of {n['patients']} "
                                "patients, with no payment posted on them that day; at least half of them the whole charge of a line "
                                "the payer paid nothing on: a clean-up a person made, not EMA's posting rule"})
    newest = max(work, key=lambda e: e["date"]) if work else None
    if newest:
        rows.insert(0, newest)
    rows.append(_reconcile(tot, f" (this write-off {_usd(cents)})"))
    still = f"; recoverable until {_day(lastw)} if the owner says Pursue" if lastw and lastw >= today else ""
    mine = [k for k in swept if k[0] == when]
    if mine:
        n = sweeps[mine[0]]
        return put("accepted", "staff_writeoff", f"A person wrote this off in EMA on {_day(when)} ({codes}, {_usd(cents)}) in a clean-up "
                   f"of {n['patients']} patients' lines the same day, after the payer's answer of {_day(last)}: that person's decision, "
                   f"on the owner's list of staff write-offs{still}", rows)
    # the story's own words for a write-off a person made later (a person reads the same sentence in the drawer and here)
    after = ("while the payer had paid nothing" if tot["ins_paid"] <= 0 else f"after the payer's answer of {_day(last)}") + (
        " and after the work on file was answered" if newest else "")
    return put("accepted", "staff_writeoff", f"A person wrote this off in EMA on {_day(when)} ({codes}, {_usd(cents)}), on a day with "
               f"no remittance posted, {after}: that person's decision, on the owner's list of staff write-offs{still}", rows)


# ---------------------------------------------------------------------------------------------- the patient's side
# reasons that leave the service on the practice whatever the patient paid: medical necessity (no notice to the patient on
# file), no authorization or referral, late filing; what the patient paid for it may be owed back
PRACTICE_LIABLE = frozenset(S.AUTH_CARCS | {"50", "210", "29"})

def settled_by_patient(fx: dict, put) -> dict | None:
    """E and C05: EMA shows the patient paid the whole charge of the service (or paid most of it and the rest was taken
    off the patient's balance), no insurance money, the line closed at $0, after a payer's denial or with no answer from
    the payer: settled by the patient, done, with EMA's line as proof. Never for a Medicaid plan's member (payment in
    full: what the member paid is a refund question). The owner's switch patient_paid_settles turns it off."""
    if not switch_on(fx, "patient_paid_settles"):
        return None
    f = fx["item"]
    if f.get("signal") in S.OWN_RULES or f.get("category") not in ("denial", "bundling"):
        return None
    if f.get("payer_kind") == "medicaid" or S.medicaid_member(fx) == "yes":
        return None
    if str(f.get("carc") or "") in PRACTICE_LIABLE:
        return None             # the patient's payment may be owed back: appeal it, or refund the patient (patient_paid_co)
    se = S.settled_in_ema(fx)
    if se and se.get("kind") != "patient_co":
        return None             # the payer's answer put nothing on the practice: settled_in_ema's own words (moved_to_patient)
    tot = S._ema_line_totals(fx)
    if not tot["n"] or tot["several"] or tot["balance"] > 0 or tot["ins_paid"] > 0 or tot["charges"] <= 0 or tot["pat_paid"] <= 0:
        return None
    full = tot["pat_paid"] + 100 >= tot["charges"]
    mostly = tot["pat_paid"] + tot["pat_adj"] + 100 >= tot["charges"]
    if not (full or mostly):
        return None
    what = "a missing answer" if f.get("signal") in S.CLAIM_SIGNALS or not f.get("payment_date") else f"the payer's denial ({S._carcs_text(fx)})"
    adj = (f"; {_usd(tot['pat_adj'])} of it was taken off the patient's balance in EMA, a write-off with no reason on file"
           if not full and tot["pat_adj"] > 0 else "")
    text = (f"Settled by the patient: EMA shows the patient paid {_usd(tot['pat_paid'])} of the {_usd(tot['charges'])} charge and the "
            f"line closed, with no insurance money; {what} leaves nothing to collect{adj}")
    return put("done", "settled_by_patient", text, [{"source": "production", "kind": "proof", "text": text}, _reconcile(tot)])


def patient_share_written_off(fx: dict, share: int, put) -> dict | None:
    """S2: a patient-group denial whose whole patient amount a person took off the patient's balance in EMA (no patient
    payment, the line closed): a person's decision, done, on the owner's report of staff write-offs."""
    tot = S._ema_line_totals(fx)
    if not tot["n"] or tot["several"] or tot["balance"] > 0 or tot["ins_paid"] > 0:
        return None
    if share <= 0 or tot["pat_paid"] + tot["pat_adj"] + 100 < share or tot["pat_adj"] <= 0:
        return None
    if tot["pat_paid"] > 0:
        # the patient paid part and the rest was taken off the patient's balance: the patient's side closed
        text = (f"Paid by the patient: EMA shows {_usd(tot['pat_paid'])} paid by the patient and {_usd(tot['pat_adj'])} taken off the "
                "patient's balance, and the line closed")
        return put("done", "patient_paid", text, [{"source": "production", "kind": "proof", "text": text}, _reconcile(tot)])
    text = (f"A person took the patient's {_usd(tot['pat_adj'])} off the patient's balance in EMA and the line closed: a person's "
            "decision not to bill the patient, on the owner's report of staff write-offs")
    return put("done", "patient_share_written_off", text, [{"source": "production", "kind": "write_off", "text": text}, _reconcile(tot)])


def patient_answer(fx: dict, a: dict, text: str, rows: list, put) -> dict | None:
    """The answer to a person's work put the service on the patient (every reason of it group PR, none the patient's
    deductible, coinsurance or copay): rule 8, the patient's side, never a payer's denial to work again. Done when EMA shows
    the patient paid or a person took the share off the patient's balance; else 'bill the patient'."""
    codes = [str(c) for c in a.get("codes") or []]
    if not codes or not all(c.startswith("PR-") for c in codes) or (a.get("paid") or 0) > 0:
        return None
    f = fx["item"]
    keys = _keys(f)
    share = sum(x_a for x in S.standing_rows(fx["r835"]["rows"]) if x.get("date") == a.get("date") and _of_service(x, keys)
                for g, _c, x_a in x["adj"] if g == "PR" and x_a > 0)
    said = ", ".join(sorted(set(codes)))
    lead = f"{text}; the payer answered on {_day(a['date'])} and put the service on the patient ({said})"
    answer = {"source": a.get("source") or "835", "kind": "answer", "date": a.get("date"), "text": f"answer of {_day(a.get('date'))}: {said}"}
    tot = S._ema_line_totals(fx)
    if tot["n"] and not tot["several"] and tot["balance"] <= 0 and tot["ins_paid"] <= 0 and tot["pat_paid"] + tot["pat_adj"] > 0:
        if tot["pat_paid"] > 0:
            return put("done", "patient_paid", f"{lead}: EMA shows {_usd(tot['pat_paid'])} paid by the patient and the line closed",
                       rows + [answer, _reconcile(tot)])
        return put("done", "patient_share_written_off", f"{lead}: a person took {_usd(tot['pat_adj'])} off the patient's balance in EMA "
                   "and closed the line, a person's decision on the owner's report of staff write-offs", rows + [answer, _reconcile(tot)])
    if f.get("payer_kind") == "medicaid" or S.medicaid_member(fx) == "yes" or not tot["n"] or tot["several"]:
        return None             # a Medicaid member owes nothing; with no EMA line the patient's side cannot be seen
    left = max((share or int(f.get("charge_cents") or 0)) - max(tot["pat_paid"], 0), 0)
    return put("work_now", "bill_patient_denial", f"{lead}: bill the patient {_usd(left)}", rows + [answer])


def paid_on_work(fx: dict, anchor: str | None, text: str, rows: list, put) -> dict | None:
    """K7: a payer paid the item's own service (its code and date) since the work, as the payer that pays first or as the
    item's own payer (a corrected claim with fewer units, a rebill to the right payer): the work was answered with money.
    Done, that payment as proof (what it paid against what was expected is the underpayment rules' to judge)."""
    f = fx["item"]
    keys = _keys(f)
    if not anchor or not keys or f.get("category") not in ("denial", "bundling"):
        return None             # a short payment's own answer is the underpayment rules' (a payment does not settle it)
    floor = S._threshold(f)     # what closes a denial as paid (the detection run's own rule): never a payment below it
    rows835 = fx["r835"]["rows"]
    standing = S.standing_rows(rows835)

    def ours(x: dict) -> bool:
        return (str(x.get("date") or "") > anchor and x.get("line_key") != f.get("line_key") and (x.get("paid") or 0) > 0
                and (x.get("paid") or 0) >= floor
                and (x.get("status") in ("1", "19") or same_company(S.row_group(x)[0], f.get("payer_group"))))
    paid = [x for x in standing if _of_service(x, keys) and ours(x)]
    recode = ""
    if not paid:
        # G: the practice's corrected claim (frequency 7) left the item's code off its date and billed a code of the same
        # family, which was paid: the line was billed again under that code
        day_rows = rows835 + list(fx["r835"].get("day_rows") or [])
        for svc, code in keys:
            fixes = {x["claim_key"] for x in day_rows if x.get("freq") == "7" and x.get("status") != "22"}
            for ck in fixes:
                lines = [x for x in day_rows if x["claim_key"] == ck and str(x.get("svc") or "")[:10] == svc]
                if any(x.get("code") == code for x in lines):
                    continue
                paid += [x for x in S.standing_rows(lines) if code_family(x.get("code")) == code_family(code)
                         and x.get("code") != code and ours(x)]
            if paid:
                recode = f" in place of {code}: the corrected claim billed the service again under the new code"
    if not paid:
        return None
    x = max(paid, key=lambda r: (r.get("date") or "", r.get("paid") or 0))
    units = f" for {x['units']:g} units" if x.get("units") else ""
    said = (f"{S.row_group(x)[0]} paid {x.get('code')}{units} {_usd(x.get('paid'))} on {_day(x.get('date'))}{recode}")
    return put("done", "paid_on_correction", f"{text}; {said}: the work was answered with a payment",
               rows + [{"source": "835", "kind": "proof", "date": x.get("date"), "text": said}])


# ------------------------------------------------------------------------------- a paper answer EMA posted (C07, K11)
def paper_answer(fx: dict, put) -> dict | None:
    """C07, K11: a claim no 835 answered (NO_ANSWER) whose EMA lines carry the payer's posting of an answer: an allowed
    amount and the contract's reduction taken off as contractual, under a check or EOB of the payer (any spelling of it).
    That is the payer's answer on paper: done; what is open is the patient's share of the allowed amount."""
    f = fx["item"]
    if f.get("signal") != "NO_ANSWER":
        return None
    lines = fx["ema"]["lines"]
    if not lines or not all((ln.get("contractual") or 0) > 0 for ln in lines):
        return None
    mine = f.get("payer_group")

    def theirs(name: Any, group: Any = None) -> bool:
        return not mine or same_company(group or (S._grp_kind(name)[0] if name else ""), mine)
    # the payer's posting: a check or EOB row of its own, or the contract's routine reduction it set (CO-45 and the like)
    posts = [(p["posted"], p.get("payer")) for p in fx["ema"]["pays"] if p.get("posted") and (p.get("check") or p.get("cents"))
             and theirs(p.get("payer"), p.get("group"))]
    posts += [(z["first"], z.get("payer")) for z in fx["ema"]["reasons"] if z.get("first") and z.get("grp") == "CO"
              and z.get("cls") == "routine" and (z.get("contr") or 0) > 0 and theirs(z.get("payer"))]
    if not posts:
        return None
    tot = S._ema_line_totals(fx)
    if tot["several"] or tot["contractual"] <= 0 or tot["noncontractual"] > 0:
        return None
    allowed = tot["charges"] - tot["contractual"]
    p0 = min(posts, key=lambda p: p[0])
    p0 = {"posted": p0[0], "payer": p0[1]}
    who = p0.get("payer") or mine or "the payer"
    paid = f", paid {_usd(tot['ins_paid'])}" if tot["ins_paid"] > 0 else ", paid nothing"
    rest = (f"; {_usd(tot['balance'])} of the allowed amount is the patient's share, open in EMA" if tot["balance"] > 0 else
            "; nothing is open")
    pat = f" (the patient has paid {_usd(tot['pat_paid'])})" if tot["pat_paid"] > 0 else ""
    text = (f"Answered on paper: EMA posted {who}'s answer on {_day(p0['posted'])} (no 835 carries it): allowed {_usd(allowed)}, "
            f"{_usd(tot['contractual'])} taken off as contractual{paid}{rest}{pat}")
    return put("done", "paper_answer", text, [{"source": "production", "kind": "answer", "date": p0["posted"], "text": text},
                                              _reconcile(tot)])


def claim_on_patient(fx: dict) -> bool:
    """K11, S1: a claim-level denial whose every standing line of its claim the payer put on the patient, under reasons that
    are not the patient's deductible, coinsurance or copay (PR-200 a lapse in coverage, PR-242, PR-27), paying nothing: the
    owner's rule 8 bills the patient for it, as a patient-group denial of a line."""
    f = fx["item"]
    if (f.get("signal") or "") != "CLAIM_DENIED_UNPAID" or not f.get("claim_key"):
        return False
    rows = [x for x in S.standing_rows(fx["r835"]["rows"]) if x.get("line_key") and x["claim_key"] == f["claim_key"]]
    if not rows:
        return False
    for x in rows:
        adj = [(g, c) for g, c, a in x["adj"] if a]
        if (x.get("paid") or 0) > 0 or not adj or any(g != "PR" for g, _c in adj):
            return False
    return any(c not in COST_SHARE for x in rows for g, c, a in x["adj"] if a)


# ---------------------------------------------------------------- the payer covered by another plan that day (J)
def covering_payer(fx: dict) -> str | None:
    """J: a coverage denial (PR-26, PR-27) from a payer the claim went to while EMA holds another payer, of another
    company, as the claim's primary: that payer, whom the claim is sent to, or None."""
    f = fx["item"]
    if str(f.get("carc") or "") not in ("26", "27"):
        return None
    mine = f.get("payer_group")
    groups = {ln.get("payer_group") for ln in fx["ema"]["lines"] if ln.get("payer_group")}
    if len(groups) != 1:
        return None
    g = next(iter(groups))
    if not g or g in ("Patient", "Self Pay", "Unknown") or same_company(g, mine):
        return None
    return g


# ------------------------------------------------------------------- the payer re-decided on the practice's request
def redecision_rows(fx: dict) -> list[dict]:
    """K10: the item's own answer is the payer's second decision of the service: it reversed its first answer and answered
    again, received after that first answer and after every 837 the practice sent for the bill (a request by phone or
    portal). That request is the practice's work, and the new answer is its answer: a 'reprocess' row dated the day the
    payer received it. [] when the payer reviewed the claim on its own (received on or before its first answer)."""
    f = fx["item"]
    rows = fx["r835"]["rows"]
    own = [x for x in rows if x.get("line_key") and x["line_key"] == f.get("line_key") and x.get("status") != "22"]
    if not own:
        return []
    me = own[0]
    rcv, code, svc = str(me.get("received") or "")[:10], me.get("code"), str(me.get("svc") or "")[:10]
    if not rcv:
        return []
    earlier = [x for x in rows if x.get("line_key") and x["line_key"] != me["line_key"] and x.get("code") == code
               and str(x.get("svc") or "")[:10] == svc and x.get("status") != "22" and (x.get("date") or "") < rcv
               and S._same_payer(S.row_group(x)[0], f.get("payer_group"))]
    reversed_ = [x for x in rows if x.get("status") == "22" and x.get("code") == code and str(x.get("svc") or "")[:10] == svc
                 and (x.get("date") or "") >= rcv]
    if not earlier or not reversed_:
        return []
    if any(s["date"] >= rcv for s in fx.get("s837") or []):
        return []
    first = min(earlier, key=lambda x: x.get("date") or "")
    if (first.get("paid") or 0) > 0:
        return []               # the payer's own review of a line it first paid (a post-payment review): nobody's request
    return [{"date": rcv, "kind": "reprocess", "source": "835", "dated_by": "payer", "confirmed": True, "before_answer": True,
             "payer_group": f.get("payer_group"),
             "text": f"The payer reviewed its answer of {_day(first.get('date'))} again at the practice's request (it received the request "
                     f"on {_day(rcv)}, after its first answer and after every claim the practice sent)"}]


# ---------------------------------------------------------------------------- the second payer billed (C06, C11)
def secondary_sends(fx: dict) -> list[dict]:
    """C06: the bill sent to the second payer (a payer of another company than the first), on or after the first payer's
    answer, under any claim id of the bill, carrying the service: the second payer's bill is on file, and the item waits
    for its answer (its own answer time after a send, where the 837s measure it)."""
    f = fx["item"]
    if f.get("signal") != "SECONDARY_NOT_BILLED" or not f.get("payment_date"):
        return []
    after = str(f["payment_date"])[:10]
    keys = _keys(f)
    first = f.get("payer_group")
    out = []
    for s in fx.get("s837") or []:
        if s.get("freq") == "8" or s["date"] < after:
            continue
        if keys and s["services"] and not (keys & {(str(a)[:10], b) for a, b in s["services"]}):
            continue
        grp, company = S._837_payer(s)
        if not grp or same_company(grp, first) or (company and company == _company(first)):
            continue
        row = {"date": s["date"], "kind": "secondary", "source": "837", "dated_by": "event", "confirmed": True, "payer_group": grp,
               "text": f"Billed to {grp} as the second payer on {_day(s['date'])} (837 claim file)"}
        wait = S._answer_wait(fx.get("ctx") or {}, grp)
        if wait:
            row["wait_days"] = wait
        out.append(row)
    return out


def other_payer_window(fx: dict, row: dict | None) -> tuple[str | None, str]:
    """P: the claim a bill to another payer left pending is that payer's (a rebill after a reason that names it, K7-d; the
    second payer's bill, C06), so its own limit for the claim closes it, not only the denying payer's windows: (the last
    day, its words), the later of the payer's safe date and its own last day (codes.second_claim_window, so a guess never
    makes the claim a loss early). (None, '') for work at the item's own payer."""
    to = (row or {}).get("payer_group")
    f = fx["item"]
    if not to or not (row.get("other_payer") or (row.get("kind") == "secondary" and not same_company(to, f.get("payer_group")))):
        return None, ""
    end, basis, _stated = payer_limit(fx, to)
    return end, basis


def payer_limit(fx: dict, to: str) -> tuple[str | None, str, bool]:
    """The last day a claim of the item's service can reach payer `to` (its first-filing rule counted from the date of
    service, or from the first payer's answer where the rule says or does not say: the later), with the rule's words and
    whether the payer's own rule states it (False for the common limit the filing table guesses for a payer it does not
    know, which sets 'earliest': a guess never makes a claim a loss)."""
    f = fx["item"]
    from .codes import filing_rule, normalize_payer, second_claim_window
    rule = filing_rule(to, normalize_payer(to)[1])
    safe, last, _how = second_claim_window(rule, str(f.get("service_date") or "")[:10] or None,
                                           str(f.get("payment_date") or "")[:10] or None, f.get("payer_group"))
    end = max((x for x in (safe, last) if x), default=None)
    return end, rule.get("label") or f"{to}'s filing limit", not rule.get("earliest")


# ---------------------------------------------------------------------------------- fees the payer stopped taking
FEE_QUIET_DAYS = 60


def fees_stopped(fx: dict, today: str, put) -> dict | None:
    """K7: a payer's vendor fees are done when its payments of the FEE_QUIET_DAYS before the run carried no fee (the
    practice's opt-out to standard EFT took hold): the payer has paid since its newest fee, and that fee is that old."""
    f = fx["item"]
    conn = fx.get("_conn")
    payer = f.get("payer_name")
    if conn is None or not payer or not S._table(conn, "plb") or not S._table(conn, "transactions"):
        return None
    try:
        newest = conn.execute("""SELECT MAX(payment_date) FROM plb WHERE payer_name=? AND COALESCE(amount_cents, 0) > 0
                                 AND (reason_code='AH' OR (reason_code IN ('CS','72','J1') AND UPPER(COALESCE(reference,'')) LIKE '%FEE%'))""",
                              (payer,)).fetchone()[0]
        if not newest:
            return None
        paid = conn.execute("""SELECT COUNT(*), MAX(payment_date) FROM transactions WHERE payer_name=? AND payment_date > ?
                               AND COALESCE(superseded, 0) = 0""", (payer, newest)).fetchone()
    except sqlite3.Error as exc:
        from . import runlog
        runlog.caught(exc, "settled:fees", level="warning")      # a read: the fee item stays as it was
        return None
    quiet = S._days(newest, today)
    if not paid or not paid[0] or quiet is None or quiet < FEE_QUIET_DAYS:
        return None
    text = (f"{f.get('payer_group') or payer}'s newest payment fee was taken on {_day(newest)}; its {paid[0]} payment"
            f"{'s' if paid[0] != 1 else ''} since (the newest on {_day(paid[1])}) carried none: the fees stopped")
    return put("done", "fees_stopped", text, [{"source": "835", "kind": "proof", "date": paid[1], "text": text}])


# ------------------------------------------------------------------------------- the line dropped or recoded (G)
_EM = re.compile(r"^(99[2-4]\d\d|980(0\d|1[0-6]))$")
# radiation's treatment delivery: superficial (77401), electronic brachytherapy (0394T, 0395T) and the 2015 delivery codes;
# the guidance (G6001, G6002), the planning and the management codes billed beside them are other services
_RAD = re.compile(r"^(7740[1-9]|7741[0-2]|039[45]T|G60(0[3-9]|1[0-6]))$")
# the skin's surgery by what is done: a recode keeps the procedure and changes its size, site or the pathology's answer
_SKIN = (("biopsy", 11102, 11107), ("shave", 11300, 11313), ("excision", 11400, 11646), ("repair", 12001, 14350),
         ("destruction", 17000, 17286), ("mohs", 17311, 17315))


def code_family(code: Any) -> str:
    """The family a recode stays in: E/M visits (98000 to 98016 and 99202 to 99499), radiation treatment delivery, the
    skin's surgery by procedure (biopsy, shave, excision benign or malignant, repair and tissue transfer, destruction,
    Mohs), else the code's first three characters (a skin substitute's Q4 codes). A biopsy is never a destruction's recode."""
    c = str(code or "").upper()
    if _EM.match(c):
        return "em"
    if _RAD.match(c):
        return "radiation"
    if c.isdigit() and len(c) == 5:
        n = int(c)
        for name, lo, hi in _SKIN:
            if lo <= n <= hi:
                return name
    return c[:3]


def _beside(fx: dict, code: str, svc: str) -> set:
    """The codes billed on the date on a claim that carried the item's code too (an 837 of the bill, or a claim an 835
    answered, the payer's own change of the code included): services of the same visit billed beside it, never its
    replacement."""
    out = set()
    for s in fx.get("s837") or []:
        on = {b for a, b in s["services"] if str(a)[:10] == svc}
        if code in on:
            out |= on
    rows = fx["r835"]["rows"] + list(fx["r835"].get("day_rows") or [])
    claims = {x.get("claim_key") for x in rows if str(x.get("svc") or "")[:10] == svc and code in (x.get("code"), x.get("ocode"))}
    for x in rows:
        if x.get("claim_key") in claims and str(x.get("svc") or "")[:10] == svc:
            out |= {c for c in (x.get("code"), x.get("ocode")) if c}
    return out - {code}


def recoded_on_837(fx: dict, put) -> dict | None:
    """G: the practice's own later bill of the date (its corrected claim, or a bill to the item's own company under any
    claim id of the bill, sent after the payer first answered the item's code) left that code off and billed a code of
    its family that no claim had carried beside it, which that payer paid: the line was billed again under that code.
    Done, with the 837 and the payment as proof. The new bill may go out before the item's own answer (the payer's
    reprocessing that took the old code to $0). A bill to another company is that payer's claim (a second payer, a
    covering plan), and a code billed beside the item's is another service of the visit: never a recode."""
    f = fx["item"]
    code, svc, after = f.get("procedure_code"), str(f.get("service_date") or "")[:10], str(f.get("payment_date") or "")[:10]
    if not code or not svc or not after or f.get("category") not in ("denial", "bundling"):
        return None
    fam = code_family(code)
    mine = f.get("payer_group")
    beside = _beside(fx, code, svc)
    # the payer's first answer of the item's code: a recode answers it, whenever the payer's own reprocessing came
    first = min((str(x["date"])[:10] for x in fx["r835"]["rows"] if x.get("date") and str(x.get("svc") or "")[:10] == svc
                 and code in (x.get("code"), x.get("ocode"))), default=after)
    for s in sorted(fx.get("s837") or [], key=lambda s: s["date"], reverse=True):
        if s["date"] <= first or s.get("freq") == "8":
            continue
        grp, _company_of = S._837_payer(s)
        if s.get("freq") != "7" and not same_company(grp, mine):
            continue
        on_day = {b for a, b in s["services"] if str(a)[:10] == svc}
        if not on_day or code in on_day:
            continue
        new = sorted(c for c in on_day if c != code and c not in beside and code_family(c) == fam)
        if not new:
            continue
        paid = [x for x in S.standing_rows(fx["r835"]["rows"] + list(fx["r835"].get("day_rows") or [])) if x.get("line_key") and x.get("code") in new
                and str(x.get("svc") or "")[:10] == svc and (x.get("paid") or 0) > 0 and (x.get("date") or "") >= s["date"]
                and (same_company(S.row_group(x)[0], grp) or same_company(S.row_group(x)[0], mine))]
        if not paid:
            continue
        x = max(paid, key=lambda r: r.get("date") or "")
        text = (f"The practice billed this date again on {_day(s['date'])} without {code} and with {', '.join(new)}, which "
                f"{S.row_group(x)[0]} paid {_usd(x.get('paid'))} on {_day(x.get('date'))}: the service was billed again under the "
                "new code, so nothing is left on this one")
        return put("done", "recoded", text, [{"source": "837", "kind": "rebill", "date": s["date"],
                                              "text": f"837 of {_day(s['date'])}: {', '.join(sorted(on_day))} on this date, no {code}"},
                                             {"source": "835", "kind": "proof", "date": x.get("date"),
                                              "text": f"{x.get('code')} paid {_usd(x.get('paid'))} on {_day(x.get('date'))}"}])
    return None


# ---------------------------------------------------------------------- the owner's report of staff write-offs
def staff_figure(conn: sqlite3.Connection, today: str) -> dict:
    """The items a person settled by a write-off in EMA (STAFF_RULES: written off by staff, the patient's share taken off,
    a charge removed with no new bill), by payer group and reason, with the part still inside its window (recoverable)
    and the part already lost. Rule 2: a person decided each one, so none is 'given up without a decision'."""
    cols = set(S._cols(conn, "findings")) if S._table(conn, "findings") else set()
    if not {"state_rule", "work_state", "closes_on"} <= cols:
        return {"items": 0, "cents": 0, "recoverable_cents": 0, "lost_cents": 0, "rows": []}
    by: dict[tuple, dict] = {}
    tot = {"items": 0, "cents": 0, "recoverable_cents": 0, "lost_cents": 0}
    q = f"""SELECT payer_group, carc, state_rule, COALESCE(shortfall_cents, 0), COALESCE(closes_on, '')
            FROM findings WHERE COALESCE(stale, 0) = 0 AND state_rule IN ({','.join('?' * len(STAFF_RULES))})
              AND status NOT IN ('dismissed', 'lost', 'resolved')"""
    for grp, carc, rule, cents, closes in conn.execute(q, STAFF_RULES):
        part = "recoverable_cents" if closes and closes >= today else "lost_cents"
        k = (grp or "Unknown", str(carc or "?"), rule)
        r = by.setdefault(k, {"payer_group": k[0], "reason": k[1], "rule": rule, "items": 0, "recoverable_cents": 0, "lost_cents": 0})
        r["items"] += 1
        r[part] += int(cents)
        tot["items"] += 1
        tot["cents"] += int(cents)
        tot[part] += int(cents)
    rows = sorted(by.values(), key=lambda r: -(r["recoverable_cents"] + r["lost_cents"]))
    return dict(tot, rows=rows)
