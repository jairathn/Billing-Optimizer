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

from . import on_patient
from . import states as S
from . import twin_lines
from .codes import whose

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
    """_bulk_days, remembered between page openings (ema_checks.remembered): EMA's summaries change with the ledger's own count."""
    if not (S._table(conn, "ema_line_reasons") and S._table(conn, "ema_lines")):
        return set(), {}
    from .ema_checks import remembered
    marks = ["SELECT COUNT(*) FROM ema_line_reasons"]
    if S._table(conn, "meta"):
        marks.append("SELECT value FROM meta WHERE key = 'ema:ledger_seq'")
    return remembered(conn, "bulk_days", marks, _bulk_days)


def _bulk_days(conn: sqlite3.Connection) -> tuple[set, dict]:
    """The days EMA shows one reason posted on BATCH_PATIENTS or more patients' lines with no payment on them that day,
    split in two: ({(day, group, code)}: bulk postings, nobody's decision on the item; {(day, group, code): {'lines',
    'patients'}}: a person's clean-up of unpaid denied lines, read line by line as that person's decision). A day is a
    clean-up when at least half of its rows write off at least the line's charge less $1, on a line with no insurance
    money, posted after the line's first insurance posting (the payer's answer), for a reason other than late filing. Each
    reason counts on the day its money was posted, as staff_writeoff dates it (_money_day): a reason EMA kept with no money
    on a remittance's posting counts on the later day it was written off, never on the remittance's day."""
    if not (S._table(conn, "ema_line_reasons") and S._table(conn, "ema_lines")):
        return set(), {}
    pays = S._table(conn, "ema_line_payments")
    lcols = S._cols(conn, "ema_lines")
    zcols = S._cols(conn, "ema_line_reasons")
    # the day a reason's money was posted (_money_day, as staff_writeoff dates a write-off): its first posting, unless EMA
    # kept the reason with no money on a remittance's posting that day and posted its money later. The line's first denial
    # money then dates it, when it falls after that posting and by the reason's last, no remittance was posted on the line in
    # between, and the reason is the line's only non-routine one with money (the review of 11 Dec 2026, H3: a bulk posting
    # on the money day was never seen here, and each of its lines read as a person's write-off)
    from .ema_ledger import _ignore_sql
    ign = _ignore_sql()

    def paid_on(cond: str) -> str:
        return (f"EXISTS (SELECT 1 FROM ema_line_payments y WHERE y.link = z.link AND y.svc = z.svc AND y.cpt = z.cpt AND {cond} "
                "AND (COALESCE(y.ins_paid, 0) <> 0 OR COALESCE(y.check_no, '') <> ''))")
    kept = (f"""z.grp <> 'PR' AND COALESCE(z.code, '') NOT IN ({ign}) AND {paid_on('y.posted = z.first_posted')}
               AND l.denial_first_posted > z.first_posted AND l.denial_first_posted <= z.last_posted
               AND NOT {paid_on('y.posted > z.first_posted AND y.posted <= z.last_posted')}
               AND NOT EXISTS (SELECT 1 FROM ema_line_reasons o WHERE o.link = z.link AND o.svc = z.svc AND o.cpt = z.cpt
                               AND COALESCE(o.grp, '') NOT IN ('', 'PR') AND COALESCE(o.code, '') NOT IN ({ign})
                               AND (o.grp <> z.grp OR COALESCE(o.code, '') <> COALESCE(z.code, ''))
                               AND COALESCE(o.contractual, 0) + COALESCE(o.noncontractual, 0) <> 0)"""
            if pays and "denial_first_posted" in lcols and "last_posted" in zcols else "0")
    no_pay = ("AND NOT EXISTS (SELECT 1 FROM ema_line_payments y WHERE y.link = r.link AND y.svc = r.svc AND y.cpt = r.cpt "
              "AND y.posted = r.day)") if pays else ""
    # a store whose lines carry no first insurance posting cannot tell a clean-up from a bulk posting: every such day stays bulk
    whole = (f"""CASE WHEN COALESCE(r.charges, 0) > 0
                       AND r.money >= COALESCE(r.charges, 0) - {WHOLE_CHARGE_SLACK_CENTS}
                       AND COALESCE(r.ins_paid, 0) <= 0 AND r.first_ins_posting IS NOT NULL
                       AND r.day > r.first_ins_posting THEN 1 ELSE 0 END"""
             if {"charges", "ins_paid", "first_ins_posting"} <= lcols else "0")
    first_ins = "l.first_ins_posting" if "first_ins_posting" in lcols else "NULL"
    charges = "l.charges" if "charges" in lcols else "NULL"
    ins_paid = "l.ins_paid" if "ins_paid" in lcols else "NULL"
    q = f"""WITH r AS (
                SELECT z.link AS link, z.svc AS svc, z.cpt AS cpt, z.grp AS grp, z.code AS code, l.person AS person,
                       COALESCE(z.contractual, 0) + COALESCE(z.noncontractual, 0) AS money, {charges} AS charges,
                       {ins_paid} AS ins_paid, {first_ins} AS first_ins_posting,
                       CASE WHEN {kept} THEN l.denial_first_posted ELSE z.first_posted END AS day
                FROM ema_line_reasons z
                JOIN ema_lines l ON l.link = z.link AND l.svc = z.svc AND l.cpt = z.cpt
                WHERE z.first_posted IS NOT NULL AND COALESCE(z.grp, '') <> ''
                  AND COALESCE(z.contractual, 0) + COALESCE(z.noncontractual, 0) > 0)
            SELECT r.day, r.grp, r.code, COUNT(*), COUNT(DISTINCT COALESCE(r.person, -r.link)), SUM({whole})
            FROM r WHERE 1 {no_pay}
            GROUP BY r.day, r.grp, r.code HAVING COUNT(DISTINCT COALESCE(r.person, -r.link)) >= ?"""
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
# a decision a person recorded in EMA's billing note (no appeal, a write-off: states._decided, P2 of the sweep): the staff's
# decision too, counted with them while it is accepted (a note that also records work stays on Work now, never counted here)
DECIDED_RULES = ("decided_no_appeal",)


def staff_sql(prefix: str = "", work_state: bool = True) -> str:
    """The SQL condition, over the findings table (`prefix` before its columns), of the items the staff's decisions took
    off the billers' list: STAFF_RULES in any state, and DECIDED_RULES while accepted (work_state False: a table with no
    work_state column, where only STAFF_RULES can be told)."""
    p = prefix
    staff = f"COALESCE({p}state_rule, '') IN ({', '.join(repr(r) for r in STAFF_RULES)})"
    if not work_state:
        return staff
    return (f"({staff} OR (COALESCE({p}state_rule, '') IN ({', '.join(repr(r) for r in DECIDED_RULES)}) "
            f"AND COALESCE({p}work_state, '') = 'accepted'))")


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
    if twin_lines.another_lines(f):
        return None             # the claim billed two lesions and the payer answered one: that answer is the other's, on whichever remittance it came
    rows = [x for x in S.standing_rows(fx["r835"]["rows"]) if x.get("line_key")]
    own = next((x for x in rows if x["line_key"] == f.get("line_key")), None)
    # (a line refused as a copy: the one it copies answers it, on its own claim too; not where the claim billed two lesions, whose other one it is)
    copy = str(f.get("carc") or "") in S.DUP_CARCS and not twin_lines.of(f)
    out = []
    for svc, code in keys:
        hit = None
        of_service = [x for x in rows if x.get("code") == code and str(x.get("svc") or "")[:10] == svc]
        for x in of_service:
            if x["line_key"] != f.get("line_key") and _all_on_share(x) and (copy or _of_line(own, x, of_service)) \
                    and (hit is None or (x.get("date") or "") > (hit.get("date") or "")):
                hit = x
        if hit is None:
            return None
        out.append(hit)
    return out


def _all_on_share(x: dict) -> bool:
    """Whether a payer that pays first (status 1 or 19) allowed this line and put all of it on the patient's cost share, paying nothing."""
    share = sum(a for g, c, a in x["adj"] if g == "PR" and c in COST_SHARE)
    return x.get("status") in ("1", "19") and not (x.get("paid") or 0) > 0 and (x.get("allowed") or 0) > 0 \
        and not any(a and g == "PR" and c not in COST_SHARE for g, c, a in x["adj"]) and abs(share - x["allowed"]) <= 100


def _of_line(own: dict | None, x: dict, rows: list[dict]) -> bool:
    """Whether the answer `x` is of the item's own line `own`, and not of another lesion billed under the same code that day: where its
    claim answers the code on several lines (among `rows`), the one with the item's line control number, else with its modifiers, else
    the one in its place on the claim (28 Dec 2026: two lesions left $120.00 and $60.00 on the patient, and two bills of $120.00).
    Another line of the item's own claim is always another lesion."""
    beside = sorted((y for y in rows if y.get("claim_key") == x.get("claim_key")), key=_place)
    if own is None or len(beside) < 2:
        return True
    for same in (lambda y: y.get("lcn") and y["lcn"] == own.get("lcn"), lambda y: _mods(y) == _mods(own)):
        got = [y for y in beside if same(y)]
        if len(got) == 1:
            return got[0] is x
    mine = sorted((y for y in rows if y.get("claim_key") == own.get("claim_key")), key=_place)
    at = next((i for i, y in enumerate(mine) if y is own), 0)
    return at < len(beside) and beside[at] is x


def _place(x: dict) -> tuple:
    """A line's place on its claim: the number its key ends in."""
    tail = str(x["line_key"]).rsplit("-", 1)[-1]
    return (0, int(tail), "") if tail.isdigit() else (1, 0, str(x["line_key"]))


def _mods(x: dict) -> frozenset:
    """A remittance row's modifiers."""
    return frozenset(re.findall(r"[A-Z0-9]{2}", str(x.get("modifiers") or "").upper()))


def _share_words(x: dict) -> str:
    codes = sorted({c for g, c, a in x["adj"] if g == "PR" and c in COST_SHARE and a})
    return ", ".join(f"PR-{c} ({SHARE_WORDS[c]})" for c in codes)


def _share_row(x: dict) -> dict:
    share = sum(a for g, c, a in x["adj"] if g == "PR" and c in COST_SHARE)
    contr = sum(a for g, c, a in x["adj"] if g in ("CO", "OA", "PI"))
    grp = S.row_words(x, "The payer")
    return {"source": "835", "kind": "proof", "date": x.get("date"),
            "text": f"{grp} processed {x.get('code')} on {_day(x.get('date'))}: charge {_usd(x.get('charge'))} = allowed "
                    f"{_usd(x.get('allowed'))} + contractual {_usd(contr)}; all {_usd(share)} allowed on the patient ({_share_words(x)}), paid $0.00"}


OTHER_PAYER_WORDS = ("26", "27", "200", "22", "109", "31", "177", "B9", "B11", "A1")
# a plan that comes second says that what the payer before it left is not among its benefits: not covered (96, 204), that payer's cost share not covered (275)
NOT_A_BENEFIT = frozenset({"96", "204", "275"})


def deductible_left_out(fx: dict, hits: list[dict] | None) -> bool:
    """A plan that comes second refused, as outside its benefits, what the payer before it left (`hits`, share_processing), and all of that is a deductible. The
    answer stands, and the deductible is the patient's: most supplements never pay Medicare's yearly one (medicare.gov, "Choosing a Medigap Policy": only plans C
    and F do). In the practice's files none of 714 such refusals was ever changed, and the patients paid the deductible themselves; of a coinsurance refused so,
    more than half was paid later, so a share with any coinsurance in it stays that plan's to answer. Until 1 Jan 2027 the page said to dispute the refusal, and
    275 of them ended as money lost to a deadline.
    A1 says only that a remark says why: N130, the plan's own papers. Under CO only a supplement's, with which the practice has no contract: another plan's may forbid
    the bill. Never where the answer asks for a paper, nor for a patient nobody may bill (a Medicaid plan's member, a Qualified Medicare Beneficiary)."""
    from .answer_steps import DOCUMENT_RARCS, EOB_RARCS, remarks
    from .second_payer import never_the_patients
    f = fx["item"]
    carc, said = str(f.get("carc") or ""), remarks(f)
    if not hits or not (carc in NOT_A_BENEFIT or carc == "A1" and "N130" in said) or said & (DOCUMENT_RARCS | EOB_RARCS):
        return False
    if any({c for g, c, a in x["adj"] if g == "PR" and c in COST_SHARE and a} != {"1"} or same_company(S.row_group(x)[0], f.get("payer_group")) for x in hits):
        return False
    if f.get("payer_kind") != "supplement" and any(g == "CO" and c == carc and a for x in S.own_rows(fx) for g, c, a in x["adj"]):
        return False
    return S.medicaid_member(fx) != "yes" and not never_the_patients(fx)


def _two_answers(fx: dict, hit: dict, amount: str) -> str:
    """The two payers' answers to one service in the order of their dates: the one that allowed it and put `amount` on the patient (`hit`),
    and the item's own, which refused it or was never given (25 Dec 2026: a refusal was said to come after an answer given later)."""
    f, grp = fx["item"], S.row_words(hit, "another payer")
    mine, refused, on = S.payer_words(f, "this payer"), str(f.get("payment_date") or "")[:10], str(hit.get("date") or "")[:10]
    on_patient, why = f"put {amount} on the patient ({_share_words(hit)})", S._carcs_text(fx)
    if f.get("signal") in S.CLAIM_SIGNALS:
        return f"{grp} allowed the service and {on_patient}; {mine} has not answered it"
    if refused and on and refused < on:
        return f"{mine} denied the service ({why}); {grp} then allowed it and {on_patient}"
    return f"{grp} allowed the service and {on_patient}; {mine} " + (f"denied it the same day ({why})" if refused == on else f"then denied it ({why})")


def applied_to_share(fx: dict, put) -> dict | None:
    """K11 and D1: the payer itself (a copy's denial: OA-18, CO-151, CO-16) or the payer that covered the day (a wrong
    payer's coverage denial) processed the service and put all of it on the patient's share: settled, done. D2: another
    payer's denial of a service the first payer put on the patient: done when EMA shows the patient paid that share, else
    the patient's side in rule 8's words (never for a Medicaid plan's denial, whose member owes nothing). A second payer's
    denial of the share the first payer left (detect DN7, claim status 2 or 3) is neither: the share is that payer's to
    answer first, worked with it at what is left of it, as where the first payer paid part of the service."""
    f = fx["item"]
    if f.get("category") not in ("denial", "bundling") or f.get("signal") in S.OWN_RULES:
        return None
    hits = share_processing(fx)
    if not hits:
        return None
    rows = [_share_row(x) for x in hits]
    first = hits[0]
    mine = f.get("payer_group")
    carc = str(f.get("carc") or "")
    same = all(same_company(S.row_group(x)[0], mine) for x in hits)
    benefit = deductible_left_out(fx, hits)
    if not same and isinstance(S._ev(f).get("second_share"), dict) and not benefit:
        return None
    share = sum(a for x in hits for g, c, a in x["adj"] if g == "PR" and c in COST_SHARE)
    # (it decided nothing: it waited for the patient's answer or for word of another insurer, and that insurer has answered the claim since. A second
    # payer that waited for the first one's answer is still to be asked for the share: only where that share is listed by itself)
    asked = {tuple(x) for x in S._ev(f).get("share_asked") or []}
    relisted = bool(asked) and _keys(f) <= asked
    waited = (relisted or (carc == "227" or S._names_another_payer(f)) and not S.as_second_payer(fx)) \
        and all(str(x.get("date") or "")[:10] > str(f.get("payment_date") or S.LAST_DAY)[:10] for x in hits)
    # ("another plan pays first", said after that plan had answered: it asks for that answer, and what the plan left is its own to pay as second)
    from . import second_payer          # (at call time: it reads this module too)
    points = (carc == "22" or bool(second_payer.sent_back(fx))) and not same \
        and all(str(x.get("date") or "")[:10] < str(f.get("payment_date") or "")[:10] for x in hits)
    if same or waited or not points and not benefit and (carc in OTHER_PAYER_WORDS or carc in S.OTHER_PAYER_CARCS):
        who = "The payer" if same else S.row_words(first, "Another payer")
        text = (f"{who} processed the service on {_day(first.get('date'))} and put all {_usd(share)} it allowed on the patient "
                f"({_share_words(first)}), paying nothing: " + (
                    f"this answer ({S._carcs_text(fx)}) is of a copy of the claim, so nothing is owed by the payer" if same else
                    f"{S.payer_words(f, 'this payer')}'s denial ({S._carcs_text(fx)}) came before that answer, and it is asked for that share on an item of its own"
                    if relisted and waited else
                    f"{S.payer_words(f, 'this payer')}'s denial ({S._carcs_text(fx)}) asks nothing more of anyone"))
        return put("done", "applied_to_patient_share", text, rows)
    # D2: a second payer's denial of what the first payer left on the patient
    tot = S._ema_line_totals(fx)
    if tot["n"] and not tot["several"] and tot["pat_paid"] > 0 and tot["pat_paid"] + tot["pat_adj"] + 100 >= share > 0 \
            and tot["balance"] <= 0:
        off = f" and {_usd(tot['pat_adj'])} taken off the patient's balance" if tot["pat_adj"] > 0 else ""
        text = (f"{_two_answers(fx, first, f'all {_usd(share)}')}, and EMA shows {_usd(tot['pat_paid'])} paid by the patient{off} and the line "
                "closed: settled by the patient")
        return put("done", "paid_by_patient_after_first_payer", text, rows + [_reconcile(tot)])
    after = [answered_after(fx, x) for x in hits] if f.get("payer_kind") != "medicaid" else []
    if after and all(y and not _owed_after(x, y) for x, y in zip(hits, after)):
        # the patient's supplement paid what the first payer left on them, or their Medicaid plan answered for it: nobody owes more
        text = f"{_two_answers(fx, first, f'all {_usd(share)}')}; {'; '.join(sorted({_next_words(y) for y in after}))}: nothing is left to ask of anyone"
        return put("done", "applied_to_patient_share", text, rows + [
            {"source": "835", "kind": "proof", "date": y.get("date"), "text": f"{y.get('code')}: {_next_words(y)}"} for y in after])
    bill = share_to_bill(fx) if not points else None
    not_covered = f"; {whose(S.payer_words(f, 'this payer'))} plan does not cover a deductible" if benefit else ""
    if benefit and not tot["several"] and (bill is None or bill["left"] <= 100):
        # nobody has to answer for it any more: the patient's side is closed in EMA, or no report shows it
        seen = ("no EMA report shows whether the patient paid it" if not tot["n"] else "EMA shows " + " and ".join(
            [f"{_usd(tot['pat_paid'])} paid by the patient"] * (tot["pat_paid"] > 0) + [f"{_usd(tot['pat_adj'])} taken off the patient's balance"] * (tot["pat_adj"] > 0)))
        return put("done", "applied_to_patient_share", f"{_two_answers(fx, first, f'all {_usd(share)}')}{not_covered}, so it is the patient's; {seen}", rows)
    if bill is None or bill["left"] <= 100:
        return None
    paid = f" (EMA shows {_usd(tot['pat_paid'])} paid by the patient)" if tot["n"] and tot["pat_paid"] > 0 else ""
    then = f"{not_covered}; {'; '.join(sorted({_next_words(y) for y in after if y}))}" if any(after) else not_covered
    text = f"{_two_answers(fx, first, _usd(share))}{then}: bill the patient {_usd(bill['left'])}{paid}"
    # worth what the bill asks, never the second payer's denial at its whole dollars (states._size, story.SIZE_BASIS), sized
    # before EMA's reading of the patient's side weighs it (states.patient_side_in_ema)
    got = put("work_now", "bill_patient_denial", text, rows, size=bill["left"])
    if got.get("rule") == "bill_patient_denial":
        got["patient_share"] = bill
    return got


def share_to_bill(fx: dict) -> dict | None:
    """What the patient owes of a service the item's payer refused and another company's answer allowed, all of it on the patient (D2 of
    applied_to_share), as states.patient_share gives it. The bill is that other answer's, never the refusal's: its payer, its amount and
    which part of the cost share it is are what the step says, and what a person's "Billed the patient" waits for (25 Dec 2026: "bill the
    patient $0" for the refusal's own reason). 'by' has the day of that answer only where EMA's line still holds more than the patient
    owes: it is posted first then. None for any other item, and where no such bill goes out."""
    f, carc = fx["item"], str(fx["item"].get("carc") or "")
    if f.get("category") not in ("denial", "bundling") or f.get("signal") in S.OWN_RULES:
        return None
    if f.get("signal") in S.CLAIM_SIGNALS:
        return None             # the second payer never saw the claim, or has not answered it: it denied nothing (24 Dec 2026)
    hits = share_processing(fx)
    if not hits or all(same_company(S.row_group(x)[0], f.get("payer_group")) for x in hits):
        return None
    if (isinstance(S._ev(f).get("second_share"), dict) or carc in OTHER_PAYER_WORDS or carc in S.OTHER_PAYER_CARCS) and not deductible_left_out(fx, hits):
        return None
    if f.get("payer_kind") == "medicaid" or S.medicaid_member(fx) == "yes":
        return None             # a Medicaid plan's member owes nothing: the denial stays the plan's to work
    tot = S._ema_line_totals(fx)
    if not tot["n"] or tot["several"]:
        return None             # the patient's side shows only on EMA's line of the service: never a bill on a guess
    parts: dict[str, int] = {}
    after = [answered_after(fx, x) for x in hits]
    last = [y or x for x, y in zip(hits, after)]
    if any(S.row_group(x)[1] == "medicaid" for x in last):
        return None             # (the patient's Medicaid plan answered after it: the same, whatever it paid)
    for x, y in zip(hits, after):
        for c, a in _owed_after(x, y).items():
            parts[c] = parts.get(c, 0) + a
    share, paid = sum(parts.values()), max(tot["pat_paid"], 0)
    left = max(share - paid - max(tot["pat_adj"], 0), 0)
    return {"cents": share, "pr": [("PR", c, a) for c, a in sorted(parts.items())], "charge": int(f.get("charge_cents") or 0),
            "paid": sum(x.get("paid") or 0 for x in last), "patient_paid": paid, "left": left,
            "by": {"payer": S.row_group(last[0])[0], "name": last[0].get("payer"), "carc": min(parts, default=carc),
                   "on": last[0].get("date") if tot["balance"] > left + 100 else None}}


def _next_words(y: dict) -> str:
    """What the payer that comes after answered, in a few words."""
    said = f"paid {_usd(y['paid'])}" if (y.get("paid") or 0) > 0 else "paid nothing more"
    return f"{S.row_words(y)} then {said} on {_day(y.get('date'))}"


def _on_patient(x: dict) -> dict[str, int]:
    """What an answer puts on the patient, by reason."""
    out: dict[str, int] = {}
    for c, a in S.put_on_patient(x):
        out[c] = out.get(c, 0) + a
    return out


def _owed_after(x: dict, y: dict | None) -> dict[str, int]:
    """What the patient owes of a service, by reason: what `x` put on them, or what a later payer's answer (`y`, answered_after) left of
    it. Never more than `x` left less what `y` paid: a supplement that refuses the whole charge under PR-96 puts nothing more on anyone
    (28 Dec 2026: "bill the patient $210.00" where Medicare had allowed $58.20). Nothing where the later one is a Medicaid plan."""
    share = _on_patient(x)
    if y is None or S.row_group(y)[1] == "medicaid":
        return {} if y else share
    theirs = _on_patient(y)
    left = min(sum(theirs.values()), max(sum(share.values()) - max(y.get("paid") or 0, 0), 0))
    if left == sum(theirs.values()) and all(c in COST_SHARE for c in theirs):
        return theirs
    out = {}
    for c, a in sorted(share.items()):          # (still the part of the cost share that `x` named: a refusal's own reason is none)
        if min(a, left) > 0:
            out[c] = min(a, left)
            left -= out[c]
    return out


def answered_after(fx: dict, x: dict) -> dict | None:
    """The newest standing answer of the service by the payer that comes after the one that left it on the patient (`x`: Medicare, say): a
    supplement or a Medicaid plan, which sets what the patient owes in the end (_owed_after). Only one that paid, that put a part on the
    patient, or a Medicaid plan's: a supplement that refused and put nothing on them changes nothing of the share. Never the answer the
    item is about. None where none answered."""
    f = fx["item"]
    rows = [y for y in S.still_paid(fx, fx["r835"]["rows"]) if y.get("line_key") and (f.get("line_key") or y.get("claim_key") != f.get("claim_key"))]
    own = next((y for y in rows if y["line_key"] == f.get("line_key")), None)
    of_service = [y for y in rows if y.get("code") == x.get("code") and str(y.get("svc") or "")[:10] == str(x.get("svc") or "")[:10]]
    got = [y for y in of_service if y["line_key"] != x["line_key"] and y is not own and str(y.get("date") or "") >= str(x.get("date") or "")
           and not same_company(S.row_group(y)[0], S.row_group(x)[0])
           and ((y.get("paid") or 0) > 0 or S.row_group(y)[1] == "medicaid" or sum(_on_patient(y).values()) > 0)
           and _of_line(own, y, of_service)]
    return max(got, key=lambda y: str(y.get("date") or "")) if got else None


# ---------------------------------------------------------------------------------- a charge EMA reversed to $0 (H)
MOVED_CARCS = frozenset(S.OTHER_PAYER_CARCS | {"24", "B15", "26", "27", "31", "200"})


def _reversed_since(x: dict, rows: list) -> bool:
    """A reversal (claim status 22) of this 835 line's claim id, code and date by its payer (its id, else its name), dated
    after it: run_claim_rules' reversed_at, which keys a reversal by payer id, never by group. The states' own pairing
    (reversed_by) reads the payer group; a reversal filed under another payer id of the group leaves the line denied for
    detection, which folds the resend's denial into this line's item, so the item must carry it."""
    who = lambda r: r.get("payer_id") or r.get("payer")      # noqa: E731
    d = str(x.get("date") or "")
    return any(r.get("status") == "22" and r.get("pcn") == x.get("pcn") and r.get("code") == x.get("code")
               and r.get("svc") == x.get("svc") and who(r) == who(x) and str(r.get("date") or "") > d for r in rows)


def _denied_as_line(x: dict, rows: list) -> bool:
    """The payer denied this 835 line outright as primary and stands by it: claim status 1 or 19, nothing paid or allowed,
    nothing on the patient's share, not reversed since (_reversed_since). Detection reads a later whole-claim denial of its
    service, whoever sent it, as this line denied again (run_claim_rules' settled() names no payer) and lists it on the
    line's item."""
    return x.get("status") in ("1", "19") and not _reversed_since(x, rows) and not (x.get("paid") or 0) \
        and not (x.get("allowed") or 0) > 0 and (S.asks_only(x) or not any(g == "PR" for g, _c, _a in x.get("adj") or []))


def _dup_of_processed(me: dict, x: dict, fx: dict) -> bool:
    """Detection's settled(), 'processed to the patient' with a duplicate's denial: the payer that allowed this line or put
    it on the patient's share and paid nothing for it, as primary and not reversed since (_reversed_since), denied the
    claim sent again (x, a whole-claim denial of the line's service) under the same payer id, else name, and that claim's
    top reason (its own and every one of its lines', of any date, the reasons detection ignores left out) is a
    duplicate's (CO-18, B13). Detection reads that denial as settled by this line and makes it no item of its own, so
    this line's item carries it."""
    from collections import Counter
    from .detect import IGNORE_CARCS, top_of
    who = lambda r: r.get("payer_id") or r.get("payer")      # noqa: E731
    r835 = fx.get("r835") or {}
    if me.get("status") not in ("1", "19") or _reversed_since(me, r835.get("rows") or []) or (me.get("paid") or 0) \
            or who(me) != who(x):
        return False
    # every line of that claim, of every date, as detection counts its top reason (states._r835's 'bill_rows'): read on the
    # item's own dates only, a duplicate's reason on the visit outnumbered by another on the claim's lines of another date
    # was carried here beside that claim's own item, and one removal was on the owner's report twice (gate review 2, LDUP)
    lines = [r for r in (r835.get("bill_rows") or (r835.get("rows") or []) + (r835.get("day_rows") or []))
             if r.get("line_key") and r.get("claim_key") == x.get("claim_key")]
    carcs = Counter(rc for _g, rc, _a in list(x.get("cadj") or []) + [a for r in lines for a in r.get("adj") or []]
                    if rc not in IGNORE_CARCS)
    return bool(carcs) and top_of(carcs)[0] in S.DUP_CARCS


def _paid_standing(x: dict, rows: list) -> bool:
    """The payer paid this 835 line as primary (claim status 1 or 19) and the payment still stands, as detection's ledger
    reads it: something is left once its reversals ('rev_taken', ledger_reversed) and recoupments ('taken', ledger_taken)
    are taken off. Detection's paid_cover counts such a payment for the service, so a later whole-claim denial of it, by
    any payer, is settled there for the units this line paid (run_claim_rules lists no item of them). The ledger pairs a
    reversal by the payer's ids and names seen together on the claim, of the reversal's own amount: a payer that reversed
    under another of its payer ids, by the same name, cancelled the payment (gate review GD1-N1: read by payer id only,
    the item carried the resend's denial beside that denial's own item, and one removal was on the owner's report twice);
    one of another amount cancels nothing (T-I5). Where no detection run of this build made the ledger's table, the states'
    own pairing (reversed_by) and detection's reversed_at (_reversed_since) read it."""
    return x.get("status") in ("1", "19") and _stands(x, rows)


def _stands(x: dict, rows: list) -> bool:
    """Detection's ledger (self.standing) still holds money of this 835 payment line: paid as a processed claim (claim
    status 1, 19, 2 or 3, the only payments its ledger keeps), and something left once its reversals and recoupments are
    taken off (_paid_standing's reading)."""
    paid = x.get("paid") or 0
    if paid <= 0 or not x.get("line_key") or x.get("status") not in ("1", "19", "2", "3"):
        return False
    if x.get("rev_taken") is None:
        return paid > (x.get("taken") or 0) and not x.get("reversed_by") and not _reversed_since(x, rows)
    return paid > (x.get("taken") or 0) + x["rev_taken"]


def _bare_settled(fx: dict, day: str) -> str:
    """The day of the newest whole-claim denial sent with no service lines (claim status 4, no line of its own) of the
    item's bill, dated after `day`, whose claim id's own claim file (837) carried the item's service, that detection
    settles with no item of its own (run_claim_rules, a claim with no service lines): another payer's payment still
    standing on that claim id, a primary payment of the bill still standing dated after it, or its top reason a
    duplicate's (CO-18, B13) while a primary payment of the bill stands. '' when none. The item carries it, a line's or
    a whole claim's, whoever gave it: nothing else follows the resend that answer denied (gate review GD1-N3: the
    resend's claim file read as a new bill, the item was done as charge_moved and a charge a person took off was on no
    report; gate review 2, W: the same for a whole claim's item and another payer's answer). Read, as detection reads it, from every
    answer of the bill (states._r835's 'bill_rows'): a primary payment of another date of the bill settles a duplicate's
    denial there too (with only the item's own dates read, a biopsy paid a week after the visit left the visit's removal
    on no report); from the item's own answers and the bill's lines of its dates where the bill's are not given."""
    from collections import Counter
    from .detect import IGNORE_CARCS, top_of
    f = fx["item"]
    keys = _keys(f)
    r835 = fx.get("r835") or {}
    every = r835.get("bill_rows") or (r835.get("rows") or []) + (r835.get("day_rows") or [])
    who = lambda x: x.get("payer_id") or x.get("payer")      # noqa: E731  (run_claim_rules' payer: its id, else its name)
    primary = [str(x.get("date") or "")[:10] for x in every if x.get("status") in ("1", "19") and _stands(x, every)]
    # a payment sent without service lines, as primary, that its payer did not reverse since (detection's bill_primary:
    # a reversal of the claim id by that payer, with service lines or without)
    primary += [str(x.get("date") or "")[:10] for x in every if not x.get("line_key") and x.get("status") in ("1", "19")
                and (x.get("claim_paid") or 0) > 0
                and not any(r.get("status") == "22" and r.get("pcn") == x.get("pcn")
                            and who(r) == who(x) and str(r.get("date") or "") > str(x.get("date") or "") for r in every)]
    out = ""
    for x in every:
        d = str(x.get("date") or "")[:10]
        if x.get("status") != "4" or x.get("line_key") or d <= max(day, out):
            continue
        if not keys or not any(keys & {(str(a)[:10], b) for a, b in s.get("services") or ()}
                               for s in fx.get("s837") or [] if s.get("claim_id") == x.get("pcn")):
            continue
        crossed = any(y.get("pcn") == x.get("pcn") and who(y) != who(x) and _stands(y, every) for y in every)
        carcs = Counter(rc for _g, rc, _a in x.get("cadj") or [] if rc not in IGNORE_CARCS)
        dup = bool(carcs) and top_of(carcs)[0] in S.DUP_CARCS and bool(primary)
        if crossed or dup or any(p > d for p in primary):
            out = d
    return out


def _carried_answer(fx: dict) -> str:
    """The day of the newest answer of the item's services that the item carries (DN9): its own answer, or a later denial
    of the whole claim sent again (claim status 4) that detection lists on this item instead of an item of its own
    (run_claim_rules). A line's item whose own line the payer denied outright as primary (_denied_as_line) carries a
    whole-claim denial of its service by any payer: the visit billed to the right payer after a coordination denial
    (CO-22, CO-27) and denied there as a whole claim is that line denied again. A line the payer allowed or put on the
    patient and paid nothing for, as primary and not reversed since, carries only the same payer's (its id, else its
    name) later whole-claim denial whose top reason is a duplicate's (CO-18, B13): detection reads that one as the
    service processed to the patient on this line and lists it nowhere else (_dup_of_processed). A line the payer paid as
    primary, its payment standing (_paid_standing), carries a later whole-claim denial of its service by any payer:
    detection's paid_cover settles that denial for the units the line paid (more units denied are an item of their own,
    worth those units only). So does any line's item whose service a standing primary payment on another line pays (a
    payment reversed and made again the same day, the item left on the reversed line: gate review L2). A line answered as secondary, or paid and reversed or taken back in full since, carries none,
    nor does an allowed line carry any other later denial: detection never reads it as that line denied again, and lists
    it apart. Any item, a line's or a whole claim's, also carries a later whole-claim denial sent with no service lines
    that detection settles with no item of its own, by any payer (_bare_settled: a duplicate's while a primary payment of
    the bill stands, or one a payment since settles), where the claim file of that claim id carried the item's service. A whole claim's item carries the same payer's repeated denials as detection groups a bill's whole-claim
    denials: by the remittance's payer id, else its name, as its own claim's answers give them (one payer id's answer as
    another of its products too, never another payer id of its group). Where none of the item's own answers is on file,
    it carries its payer group's. A reversal and a claim processed since carry nothing (a line the payer denied there is an item of its own), nor does a denial
    dated after a person's last change of the status of a whole claim's item they worked (a note or an appeal date on
    it): detection lists that one on an item of its own too. states.answered_again reads the payer's own answers only:
    another payer's never opens the payer's window. A person's own status (Started, Sent, Lost, Let go, Paid) decides
    the item's state before guard A reads it."""
    f = fx["item"]
    day = str(f.get("payment_date") or "")[:10]
    line = bool(f.get("line_key"))
    rows = (fx.get("r835") or {}).get("rows") or []
    who = lambda x: x.get("payer_id") or x.get("payer")      # noqa: E731  (run_claim_rules' payer: its id, else its name)
    me = next((x for x in rows if line and x.get("line_key") == f["line_key"]), None)
    # any item, a line's or a whole claim's, also carries a whole-claim denial sent with no service lines that detection
    # settles with no item of its own (_bare_settled), whoever gave it: nothing else follows the resend it denied (gate
    # review 2, W: a whole claim's item read only its own payer's, so another payer's left the resend's claim file read as
    # a new bill, the item done as charge_moved and a charge a person took off on no report)
    bare = _bare_settled(fx, day)
    keys = _keys(f)
    if me is not None and (_paid_standing(me, rows) or bool(keys) and any(_of_service(x, keys) and _paid_standing(x, rows) for x in rows)):
        # a line paid and still paid (or its service paid on another line, a payment reversed and made again): detection's
        # paid_cover settles the claim sent again and denied as a whole, whoever denied it, so that answer has no item of its
        # own and this line's item carries it (a short payment's item)
        return max(bare, max((str(x.get("date") or "")[:10] for x in rows if x.get("status") == "4" and x.get("line_key")
                              and str(x.get("date") or "")[:10] > day), default=day))
    if me is not None and not _denied_as_line(me, rows):
        # a line the payer allowed or put on the patient's share and paid nothing for carries only that payer's later denial
        # of the claim sent again as a duplicate (detection's settled(): 'processed to the patient')
        return max(bare, max((str(x.get("date") or "")[:10] for x in rows if x.get("status") == "4" and x.get("line_key")
                              and str(x.get("date") or "")[:10] > day and _dup_of_processed(me, x, fx)), default=day))
    own = {who(x) for x in rows if not line and f.get("claim_key") and x.get("claim_key") == f["claim_key"] and who(x)}
    apart = ""
    if not line and (f.get("notes") or f.get("appealed_at")):
        # a person worked this whole claim's item: a denial after their newest change of its status is listed apart
        apart = max((S._pday(e.get("at")) for e in (fx.get("rw") or {}).get("events") or [] if e.get("kind") == "manual"),
                    default="")
    for x in rows:
        d = str(x.get("date") or "")[:10]
        if x.get("status") == "4" and d > day and (x.get("line_key") or not line) and not (apart and d > apart) \
                and (me is not None or (who(x) in own if own else S._same_payer(S.row_group(x)[0], f.get("payer_group")))):
            day = d
    return max(day, bare)


def _rebill(fx: dict, conn: sqlite3.Connection | None, lines: list[dict]) -> dict | None:
    """A new bill of a service EMA took off this claim: the same patient's line of the same day and code on another EMA
    claim, or an 837 of the bill under another claim id carrying it, sent on or after the newest answer the item carries
    (_carried_answer: its own, or a later whole-claim denial of the claim sent again that detection folds into it, the
    same payer's or, for a line denied outright or paid, any payer's). One sent before that answer is an earlier
    submission of the claim, the resend that answer denied among them: never a new bill."""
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
    # EMA gives each submission of a bill its own claim id (C001, C002...): an 837 sent before the payer's answer is an
    # earlier submission of the claim (its first one, before a resend the payer denied again), never the service billed
    # again after the answer. Read as a move, a charge a person removed would leave the owner's report of staff write-offs.
    # The answer is the newest one the item carries: the first submission's item carries the payer's denial of the claim
    # sent again (DN3), so that resend's claim file is no new bill. A denial with an item of its own is not carried: the
    # first item's money is followed on that item, which puts the person's write-off on the report once
    after = _carried_answer(fx)
    for s in sorted(fx.get("s837") or [], key=lambda s: s["date"], reverse=True):
        if s["claim_id"] != pcn and s.get("freq") != "8" and s["date"] >= after \
                and (not keys or keys & {(str(a)[:10], b) for a, b in s["services"]}):
            return {"source": "837", "kind": "rebill", "date": s["date"],
                    "text": f"Billed again on {_day(s['date'])} under another claim id (837 claim file to {s.get('payer') or 'a payer'})"}
    return None


def _cut_to_a_cent(f: dict, lines: list[dict]) -> dict | None:
    """The practice's charge of the item's service now a cent, or a cent a unit, on every one of EMA's lines of it, with no
    money and nothing open, where the payer was billed a real amount: how a drug the practice turns out not to have bought
    is corrected (the read of 24 Dec 2026)."""
    if (f.get("charge_cents") or 0) < 100:
        return None
    for ln in lines:
        charge = ln.get("charges") or 0
        if not 0 < charge <= max(float(ln.get("units") or 1), 1) or charge * 100 > f["charge_cents"]:
            return None
        if any(ln.get(k) for k in ("ins_paid", "pat_paid_joined")) or (ln.get("balance") or 0) != 0:
            return None
    when = max(str(ln.get("last_posted") or "")[:10] for ln in lines)
    return {"cents": sum(ln.get("charges") or 0 for ln in lines), "when": when or None,
            "codes": ", ".join(sorted({str(ln.get("cpt") or "") for ln in lines}))}


def service_left_off(fx: dict, put) -> dict | None:
    """A payment taken back for a service the practice took off the claim itself: the bill's newest claim is a corrected one (frequency 7) without
    it, an earlier claim had it, and EMA's line of it holds no charge and no units. The payer answered that claim by taking back what it had paid on
    the first one, so nothing is owed. Done, with both as proof. (The hand read of 29 Dec 2026: a visit of $51.00 left off that way was listed as money
    to dispute, and two more, $83.21, were counted as lost to a deadline.)"""
    f = fx["item"]
    key, lines = (str(f.get("service_date") or "")[:10], f.get("procedure_code")), fx["ema"]["lines"]
    if not lines or any((ln.get("charges") or 0) or (ln.get("units") or 0) or not ln.get("first_charge_posted") for ln in lines):
        return None
    sends = [(str(s.get("date") or "")[:10], str(s.get("freq") or ""), {(str(a)[:10], b) for a, b in s.get("services") or ()})
             for s in fx.get("s837") or [] if str(s.get("resp") or "P") == "P"]
    newest = max((d for d, _fr, _sv in sends), default="")
    last = [s for s in sends if s[0] == newest]
    if not newest or any(fr != "7" or not sv or key in sv for _d, fr, sv in last) or not any(key in sv for d, _fr, sv in sends if d < newest):
        return None
    when, moved = max(str(ln.get("last_posted") or "") for ln in lines) or None, _rebill(fx, fx.get("_conn"), lines)
    rows = [{"source": "837", "kind": "resend", "date": newest, "text": f"The corrected claim sent on {_day(newest)} does not list {key[1]}; the claim before it did"},
            {"source": "production", "kind": "reversal", "date": when, "text": f"EMA's line of {key[1]} carries no charge and no units, newest posting {_day(when)}"}]
    left = f"The practice's corrected claim of {_day(newest)} left {key[1]} off, and EMA carries no charge for it on this claim"
    if moved:
        return put("done", "service_left_off", f"{left}; the service was billed again: {moved['text'][0].lower()}{moved['text'][1:]}. Its money is followed there",
                   rows + [moved])
    return put("done", "service_left_off", f"{left}. {f.get('payer_group') or 'The payer'} then took back the {_usd(f.get('shortfall_cents'))} it had paid on the "
               "first claim: nothing is owed", rows)


def charge_reversed(fx: dict, put) -> dict | None:
    """H: EMA reversed the item's charge to $0 (no units left, no money posted): the practice moved or removed the charge,
    a person's decision. Done, with the reversal as proof and the new bill linked when one is on file (charge_moved); a
    charge removed with no new bill found is done too and is listed on the owner's report of staff write-offs
    (charge_removed). A whole claim the payer denied with no service lines (a claim the practice sent again, denied with a
    claim-level reason only) is read by EMA's lines of its own claim id (states._ema's 'bare_lines'): it names no service
    to match them by, so without them the charge a person took off was never read, the item stayed in Work now and the
    write-off was on no report. Of those, only the lines of the services the claim id's own claim files (837) sent are
    read, every line where none of its files is on file: a resend keeps EMA's claim and its link, which holds every
    service of the bill, so a biopsy paid on the first submission beside the visit sent again alone kept the item in Work
    now after the visit's charge was taken off (gate review GD1-N2)."""
    f = fx["item"]
    lines = fx["ema"]["lines"]
    if not lines and fx["ema"].get("bare_lines"):
        sent = {(str(a)[:10], b) for s in fx.get("s837") or [] if s.get("claim_id") == f.get("patient_control_number")
                for a, b in s.get("services") or ()}
        lines = [ln for ln in fx["ema"]["bare_lines"] if not sent or (str(ln.get("svc") or "")[:10], ln.get("cpt")) in sent]
    if not lines or (f.get("charge_cents") or 0) <= 0:
        return None
    # a line that never carried the charge on this claim (only the payer's $0 posting is on it) shows a move only when the
    # payer's answer named another payer: the visit was billed on another claim to the right one. Otherwise its charge may
    # sit on a line EMA keys another way, so nothing is read from it
    moved = str(f.get("carc") or "") in MOVED_CARCS or f.get("signal") in ("DENIED_MISSING_PRIMARY", "DENIED_COVERAGE_DATES")
    cut = _cut_to_a_cent(f, lines)
    if cut:
        return put("done", "charge_removed", f"The practice took this charge down to {_usd(cut['cents'])} in EMA ({_day(cut['when'])}), from the "
                   f"{_usd(f.get('charge_cents'))} the payer was billed: a person removed the charge, and nothing is open. It is on the "
                   "owner's report of staff write-offs",
                   [{"source": "production", "kind": "reversal", "date": cut["when"],
                     "text": f"EMA's line of {cut['codes']} now carries {_usd(cut['cents'])}, newest posting {_day(cut['when'])}: the "
                             f"{_usd(f.get('charge_cents'))} billed is off the claim and nothing is open on it"}])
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


def _early_answer(fx: dict, answers: list, keys: set) -> dict | None:
    """C-3's reading for a write-off (the fix round check of 4 Dec 2026): an ERA reaches the practice a day or three before
    the payment date it carries (SEND_LEAD_DAYS), so a person can write a line off on the payer's last answer before that
    date (one reviewed item: a bundled visit written off three days before the bundling answer's date). Such a write-off
    is made on that answer when it is of the kind of reason the answer gave the line (bundling for bundling; a contractual
    write-down is the payer's price, never its reason) and every payment EMA posted on the line from those days on is EMA's
    posting of an 835 on file, dated that day or later: no other answer came between."""
    if not answers:
        return None
    from .ema_ledger import reason_class
    ans = max(answers)
    lead = S._add(ans, -SEND_LEAD_DAYS)
    if not lead:
        return None
    kinds = {reason_class(g, c) for x in fx["r835"]["rows"] if str(x.get("date") or "")[:10] == ans and _of_service(x, keys)
             for g, c, a in list(x.get("adj") or []) + list(x.get("cadj") or []) if (a or 0) > 0 and g in ("CO", "OA", "PI")}
    kinds.discard("routine")
    if not kinds:
        return None
    for p in fx["ema"]["pays"]:
        if p.get("posted") and (p.get("cents") or p.get("check")) and p["posted"] >= lead and (p["posted"] < ans or not p.get("in_835")):
            return None
    return {"from": lead, "answer": ans, "kinds": kinds}


def _money_day(z: dict, fx: dict, remit: set) -> str | None:
    """The day a reason's money was posted on its EMA line (ema_line_reasons keeps only the reason's first and last
    postings, money or not): its first posting, unless that was a remittance's posting that carried no money for it. EMA
    keeps the payer's reason on the posting of its remittance with no money when its rule leaves the line open (the
    judge's reads of 11 Dec 2026: Medicare's CO-97 kept so, written off months later). The line's first denial money
    (ema_lines.denial_first_posted, the first day a non-routine reason was posted with money) then dates it, when it falls
    after that posting and on or before the reason's last, on a day no remittance was posted, no remittance was posted on
    the line in between, and the reason is the line's only non-routine one with money (that day is then its own)."""
    first = str(z.get("first") or "")[:10]
    if not first or first not in remit:
        return z.get("first")
    from .detect import IGNORE_CARCS

    def nonroutine(y: dict) -> bool:
        return y.get("grp") not in ("", "PR", None) and str(y.get("code") or "") not in IGNORE_CARCS

    where = (z.get("link"), z.get("svc"), z.get("cpt"))
    if not nonroutine(z):
        return z.get("first")
    ln = next((x for x in fx["ema"]["lines"] if (x.get("link"), x.get("svc"), x.get("cpt")) == where), None)
    dfp, last = str((ln or {}).get("denial_first_posted") or "")[:10], str(z.get("last") or "")[:10]
    if not dfp or not first < dfp <= last or dfp in remit or any(first < str(d)[:10] <= last for d in remit):
        return z.get("first")
    if any(y is not z and (y.get("link"), y.get("svc"), y.get("cpt")) == where and nonroutine(y)
           and (y.get("contr") or 0) + (y.get("nonc") or 0) != 0 for y in fx["ema"]["reasons"]):
        return z.get("first")
    return dfp


def _refuses(adjs) -> bool:
    """Whether an answer's reasons refuse the service: one above zero that is neither routine (a contractual cut, what the
    payer before it did: OA-23) nor the patient's share."""
    from .ema_ledger import reason_class
    return any((a or 0) > 0 and reason_class(g, c) not in ("routine", "patient", "ema_kind", "none") for g, c, a in adjs)


def _news_after(fx: dict, keys: set) -> tuple[set, set]:
    """The days of the payers' answers and of EMA's postings of the item's service: (those that say something about its
    refusal, those that do not). The item's own payer's always do; another payer's when it paid the line or refused it for a
    reason of its own. A second payer that answers $0, all of it what the payer before it did (OA-23), a contractual cut or
    the patient's share, changes nothing a person had decided (the read of 24 Dec 2026: Medicare refused a visit, a person
    wrote it off three months later, and the supplement's empty answer to the forwarded claim brought the item back). A $0
    posting EMA alone shows from another payer counts when a refusal was posted on the line that day. When nothing on file is
    the item's own payer's, every answer counts."""
    from .ema_ledger import reason_class
    f = fx["item"]
    denier = f.get("payer_group") or S._grp_kind(f.get("payer_name"))[0]

    def mine(group) -> bool:
        return not denier or S._same_payer(group, denier) or same_company(group, denier)
    news: set[str] = set()
    empty: set[str] = set()
    on_file: dict[str, bool] = {}               # each remittance that answered the service, and whether it says something
    own = False
    for x in fx["r835"]["rows"]:
        if not x.get("date") or not _of_service(x, keys):
            continue
        theirs = mine(S.row_group(x)[0])
        own = own or theirs
        says = theirs or bool(x.get("paid")) or _refuses(list(x.get("adj") or []) + list(x.get("cadj") or []))
        (news if says else empty).add(str(x["date"])[:10])
        if x.get("tk"):
            on_file[x["tk"]] = on_file.get(x["tk"], False) or says
    refused_on = {str(z.get(k) or "")[:10] for z in fx["ema"]["reasons"] for k in ("first", "last")
                  if reason_class(z.get("grp"), z.get("code")) not in ("routine", "patient", "ema_kind", "none")}
    for p in fx["ema"]["pays"]:
        if not p.get("posted") or not (p.get("cents") or p.get("check")):
            continue
        day = str(p["posted"])[:10]
        theirs = mine(p.get("group") or S._grp_kind(p.get("payer"))[0])
        own = own or theirs
        says = theirs or bool(p.get("cents")) or on_file.get(p.get("trace_key") or "", day in refused_on)
        (news if says else empty).add(day)
    return (news, empty - news) if own else (news | empty, set())


def _whole_line_given_up(fx: dict, keys: set, tot: dict, days: dict, remit: set, batch: set, news: set) -> dict | None:
    """The whole charge a person wrote off after the payer's refusal, when every answer since only says no again: {'late': the
    write-offs, 'last': the newest answer before them, 'again': {a later answer's day: whether a remittance on file gave it},
    'other': whether one of them is another payer's first word}, else None. The line was given up for good: the payer that refuses it once more for a reason it had
    already given (or as a duplicate), or the next payer that pays nothing either and puts nothing on the patient, brings
    back no work (the read of 24 Dec 2026: a visit written off after two refusals came back to the list on the third). A
    new reason of the same payer does, and so does a payment, a share put on the patient or a claim sent since."""
    from .ema_ledger import reason_class
    if tot["charges"] <= 0 or tot["ins_paid"] > 0 or tot["pat_paid"] > 0 or not news:
        return None
    late = [dict(z, first=days[id(z)]) for z in fx["ema"]["reasons"]
            if z.get("grp") not in ("", "PR", None) and (z.get("contr") or 0) + (z.get("nonc") or 0) > 0 and days[id(z)]
            and days[id(z)] not in remit and (days[id(z)], z["grp"], z["code"]) not in batch and days[id(z)] > min(news)]
    if not late or sum((z.get("contr") or 0) + (z.get("nonc") or 0) for z in late) < tot["charges"] - WHOLE_CHARGE_SLACK_CENTS:
        return None
    when = max(z["first"] for z in late)
    before = [d for d in news if d < when]
    if not before:
        return None

    def refusing(adjs) -> set[str]:
        return {str(c) for g, c, _a in adjs if reason_class(g, c) not in ("routine", "patient", "ema_kind", "none")}

    def repeat(why: set[str]) -> bool:
        return bool(why) and all(reason_class("CO", c) == "duplicate" for c in why)     # "we have this claim": it says nothing new

    # every answer in the order of its days: the remittances', and EMA's postings of a check no remittance on file is. The
    # same company's second plan speaks for itself, so who said something is the payer and its turn (first, or after another)
    answers: list[tuple] = []
    for x in fx["r835"]["rows"]:
        if not x.get("date") or not _of_service(x, keys) or (str(x.get("status") or "") == "22" and not x.get("paid")):
            continue                    # (the undoing of an answer that paid nothing is no answer)
        asks = S.asks_only(x)               # (a question filed under the patient's group is a refusal, as the same one under CO is)
        adjs = [("CO" if asks and g == "PR" else g, c, a) for g, c, a in list(x.get("adj") or []) + list(x.get("cadj") or [])]
        answers.append((str(x["date"])[:10], S.row_group(x)[0], str(x.get("status") or "") in S.SECOND_STATUS, refusing(adjs),
                        bool(x.get("paid")) or any(g == "PR" and (a or 0) > 0 for g, _c, a in adjs), True))
    held = {x.get("tk") for x in fx["r835"]["rows"] if x.get("tk")}
    for p in fx["ema"]["pays"]:
        day = str(p.get("posted") or "")[:10]
        if day and (p.get("cents") or p.get("check")) and (p.get("cents") or p.get("trace_key") not in held):
            on_day = [(z.get("grp"), z.get("code"), None) for z in fx["ema"]["reasons"] if day in (str(z.get("first") or "")[:10],
                                                                                                   str(z.get("last") or "")[:10])]
            answers.append((day, p.get("group") or S._grp_kind(p.get("payer"))[0], (p.get("role") or "primary") != "primary",
                            refusing(on_day), bool(p.get("cents")), False))
    said: dict[tuple, set] = {}
    again: dict[str, bool] = {}
    other = False
    for day, who, second, why, pays, on_835 in sorted(answers, key=lambda a: (a[0], not a[5])):
        known = [cs for (g, turn), cs in said.items() if turn == second and (S._same_payer(g, who) or same_company(g, who))]
        if day <= when:
            said.setdefault((who, second), set()).update(why)
            continue
        if pays:
            return None                 # money, or a share of the patient's
        if known and not second and not repeat(why) and (why - set().union(*known) or (on_835 and not why)):
            return None                 # the payer that refused it says something new
        other = other or second or not known
        again[day] = again.get(day) or on_835
    return {"late": late, "last": max(before), "again": again, "other": other} if again else None


def _another_line_open(fx: dict) -> bool:
    """Whether EMA holds a balance on another service of the item's claim: a follow-up date EMA keeps for the claim is then
    that line's, not this closed one's."""
    conn, f = fx.get("_conn"), fx["item"]
    links = sorted({ln["link"] for ln in fx["ema"]["lines"] if ln.get("link") is not None})
    if conn is None or not links or not S._table(conn, "ema_lines"):
        return False
    keys = {(str(a or "")[:10], str(b or "")) for a, b in _keys(f)}
    for svc, cpt, bal in conn.execute(f"SELECT svc, cpt, balance FROM ema_lines WHERE link IN ({','.join('?' * len(links))})", links):
        if (bal or 0) > 0 and (str(svc or "")[:10], str(cpt or "")) not in keys:
            return True
    return False


def _split_posted_on(fx: dict, keys: set) -> set:
    """The days EMA posted an answer on file and kept no row of its check: every reason the answer gave the service, two or
    more, each to the cent, first posted on one day. A person writes off what is left under one reason; only the posting of
    the answer follows the payer's own split (the read of 24 Dec 2026: a first payer's refusal in two parts, posted a week
    after its remittance)."""
    first_on: dict[tuple, set] = {}
    for z in fx["ema"]["reasons"]:
        cents = (z.get("contr") or 0) + (z.get("nonc") or 0)
        if cents > 0 and z.get("first") and z.get("grp") not in ("", "PR", None):
            first_on.setdefault((str(z.get("code") or ""), cents), set()).add(str(z["first"])[:10])
    out: set[str] = set()
    for x in fx["r835"]["rows"]:
        parts = {(str(c), a) for g, c, a in x.get("adj") or [] if (a or 0) > 0 and g != "PR"}
        if x["status"] == "22" or not x.get("date") or len(parts) < 2 or not _of_service(x, keys):
            continue
        from_ = S._add(str(x["date"])[:10], -SEND_LEAD_DAYS) or str(x["date"])[:10]
        out |= {d for d in set.intersection(*(first_on.get(k, set()) for k in parts)) if d >= from_}
    return out


def staff_writeoff(fx: dict, work_ev: list, today: str, put, lastw: str | None = None) -> dict | None:
    """K1, L1, M, C19, K2: a write-off a person posted in EMA after the payer's last answer, on a day no remittance was
    posted on the line, that closed the line: that person's decision. The item leaves the billers' Work now (accepted)
    for the owner's list of staff write-offs, counted every week with what can still be recovered (rule 2: a person
    decided it). The last answer is the last that says something about the refusal (_news_after): another payer's empty
    answer, later, changes nothing. Not for a bulk posting (batch_days; a person's clean-up of unpaid denied lines on many
    patients is read line by line, with the day's count as proof), a small-balance clean-up (never the whole charge of a
    line the payer and the patient paid nothing on, nor the item's own amount to the cent with a payer's reason on it:
    those are a person's decision at any size), a write-off older than the newest work on
    the item (the work reopened it), one a person set the item back to To do after (the owner's Pursue on the item), or
    one of a pattern the owner chose Pursue for on the Write-off policy page. The owner's switch staff_writeoffs turns the
    rule off. A write-off is dated by the day its money was posted (_money_day): a reason EMA kept with no money on the
    remittance's posting and wrote off later is the later day's."""
    if not switch_on(fx, "staff_writeoffs"):
        return None
    f = fx["item"]
    tot = S._ema_line_totals(fx)
    if not tot["n"] or tot["several"] or tot["balance"] > 0:
        return None
    ema = fx["ema"]
    keys = _keys(f)
    remit = {p["posted"] for p in ema["pays"] if p.get("posted") and (p.get("cents") or p.get("check"))} | _split_posted_on(fx, keys)
    news, empty = _news_after(fx, keys)
    if not news:
        return None             # no payer answer on file: nothing to have decided after
    answers = sorted({str(x["date"])[:10] for x in fx["r835"]["rows"] if x.get("date") and _of_service(x, keys)} & news)
    last = max(news)
    batch = (fx.get("ctx") or {}).get("batch_days") or set()
    early = _early_answer(fx, answers, keys)
    days = {id(z): _money_day(z, fx, remit) for z in ema["reasons"]}
    late = [dict(z, first=days[id(z)]) for z in ema["reasons"]
            if z.get("grp") not in ("", "PR", None) and (z.get("contr") or 0) + (z.get("nonc") or 0) > 0
            and days[id(z)] and days[id(z)] not in remit and (days[id(z)], z["grp"], z["code"]) not in batch
            and (days[id(z)] > last or (early and early["from"] <= days[id(z)] < early["answer"] and z.get("cls") in early["kinds"]))]
    gone = _whole_line_given_up(fx, keys, tot, days, remit, batch, news) if not late else None
    if gone:
        late, last, early = gone["late"], gone["last"], None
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
    # and the item's own amount to the cent, with a payer's reason on it: the last dollars of a line two payers had paid,
    # refused and then written off as such (EMA's own small-balance adjustment carries no payer's reason, CO-45 no refusal)
    whole_item = cents > 0 and cents == owed and all(z.get("cls") not in ("routine", "patient") for z in late)
    if (cents < SMALL_BALANCE_CENTS and not whole_line and not whole_item) or (base and cents * 2 < base):
        return None
    when = max(z["first"] for z in late)
    work = [e for e in work_ev if e.get("dated_by") != "first_report" and not e.get("crossover") and e.get("date")]
    # a follow-up date EMA keeps for the claim, with nothing else worked on it: another line's, where that line is the one open
    if (whole_line and any(e["kind"] == "follow_up" and e["date"] > when for e in work)
            and not any(e.get("dated_by") == "first_report" and e["kind"] != "follow_up" for e in work_ev) and _another_line_open(fx)):
        work = [e for e in work if not (e["kind"] == "follow_up" and e["date"] > when)]
    if any(e["date"] > when for e in work) or _manual_since(fx, when) or _owner_pursues(fx, late):
        return None
    codes = ", ".join(sorted({f"{z['grp']}-{z['code']}" for z in late}))
    before = early if early and when < last else None
    rows = [{"source": "production", "kind": "write_off", "date": when,
             "text": f"Written off in EMA on {_day(when)}: {_usd(cents)} ({codes}), on a day no remittance was posted on this line"},
            {"source": "835", "kind": "answer", "date": before["answer"],
             "text": f"The payer's last answer on file, dated {_day(before['answer'])}, gave this line the same kind of reason "
                     f"({', '.join(sorted(before['kinds']))}); an ERA reaches the practice up to {SEND_LEAD_DAYS} days before the "
                     f"payment date it carries, and EMA posted this one on {_day(last)}"} if before else
            {"source": "835" if last in answers else "production", "kind": "answer", "date": last,
             "text": f"The payer's last answer on file: {_day(last)}"}]
    if gone:
        said = max((d for d, on_835 in gone["again"].items() if on_835), default=None) or max(gone["again"])
        rows.append({"source": "835" if gone["again"][said] else "production", "kind": "answer", "date": said,
                     "text": (f"The answer of {_day(said)} paid nothing either and put nothing on the patient: "
                              + ("the next payer gave nothing for it" if gone["other"] else "the same refusal again")
                              + ", so it changes nothing about this write-off")})
    since = {d for d in empty if d > when} if not gone else set()
    on_835 = since & {str(x.get("date") or "")[:10] for x in fx["r835"]["rows"]}
    later = max(on_835 or since, default=None)          # the remittance's own day where it is on file, not EMA's posting of it
    if later:
        rows.append({"source": "835" if on_835 else "production", "kind": "answer", "date": later,
                     "text": f"Another payer's answer of {_day(later)} paid nothing and gave no reason of its own, so it changes "
                             "nothing about this write-off"})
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
    after = (f"in the days before the payment date of the payer's answer of {_day(before['answer'])}, which gave the same kind of "
             "reason" if before else
             "while the payer had paid nothing" if tot["ins_paid"] <= 0 else f"after the payer's answer of {_day(last)}") + (
        " and after the work on file was answered" if newest else "")
    return put("accepted", "staff_writeoff", f"A person wrote this off in EMA on {_day(when)} ({codes}, {_usd(cents)}), on a day with "
               f"no remittance posted, {after}: that person's decision, on the owner's list of staff write-offs{still}", rows)


def _moved_by_an_answer(fx: dict, work: list) -> tuple[dict, dict] | None:
    """The newest work on file that got an answer from the payer it went to, and that answer, when it paid nothing and put the
    service on the patient (every reason of it group PR, beyond a share of theirs). Else None."""
    f = fx["item"]
    for e in sorted(work, key=lambda e: str(e["date"]), reverse=True):
        elsewhere = e.get("other_payer") or (e.get("kind") == "secondary" and f.get("signal") == "SECONDARY_NOT_BILLED")
        got = S._payer_answers_after(fx, str(e["date"])[:10], [(e.get("payer_group") if elsewhere else None) or f.get("payer_group")], only=True)
        if got:
            codes = got[-1].get("codes") or []
            return (e, got[-1]) if codes and all(c.startswith("PR-") for c in codes) and (got[-1].get("paid") or 0) <= 0 else None
    return None


POSTED_BEFORE_DAYS = 5          # EMA posts a remittance up to this many days before the payment date it carries (one in 25 of them)


def _posted_early(fx: dict, answer: str) -> bool:
    """EMA holds the payer's answer on the item's line already, posted just before that remittance's own payment date."""
    first = S._add(answer, -POSTED_BEFORE_DAYS) or answer
    return any(first <= str(ln.get("first_ins_posting") or "")[:10] <= answer for ln in fx["ema"]["lines"])


def patient_side_write_off(fx: dict, work_ev: list, today: str, put, lastw: str | None = None) -> dict | None:
    """The read of 24 Dec 2026: a refused service moved to the patient's side in EMA and taken off there, so the line closed
    with no insurance payment and none of the patient's for it. EMA's reports date no adjustment of the patient's side, and
    its posting of a remittance makes none, so a person entered it: that person's decision, accepted, on the owner's list
    of staff write-offs (rule 2). For a refusal, and for a share a second payer was to pay; never for a short payment (what
    comes off beside one is the patient's own share), a line that closed below zero (posted twice) or one the patient paid.
    Where the claim was sent again, or to the plan that covers the day, and that answer put the service on the patient
    (PR-26), a payer moved it and no person: the answer is the proof, and the person decided only not to bill the patient
    (patient_answer). Guard A's exits hold as in staff_writeoff: the owner's switch, a person's status or work on file since,
    the owner's Pursue for its pattern."""
    f = fx["item"]
    on_patient = S._carc_group(fx) == "PR"
    if not switch_on(fx, "staff_writeoffs") or f.get("category") not in ("denial", "bundling") \
            or (on_patient and (S.patient_denial(f) or str(f.get("carc") or "") in COST_SHARE)):
        return None             # (a refusal the patient is billed for has its own reading: states.patient_side_in_ema)
    tot = S._ema_line_totals(fx)
    owed = S._owed(f, fx)
    # what EMA's lines had left to close: a line the payer answered under another code is worth something on the item and stands on
    # none of these lines, so where EMA holds every service of the item, taking all of that off closed it. Beside a payment of the
    # patient's, what came off is the rest of the patient's own settlement (settled_by_patient, the claim's own proof)
    carried = tot["charges"] - tot["ins_paid"] if tot["pat_paid"] <= 0 else 0
    held = {(str(x.get("svc") or "")[:10], x.get("cpt")) for x in fx["ema"]["lines"]}
    need = min(owed, carried) if carried > 0 and _keys(f) <= held else owed
    if not tot["n"] or tot["several"] or tot["balance"] != 0 or owed <= 0 or tot["pat_adj"] * 2 < need or tot["pat_adj"] + 100 < need:
        return None
    if tot["ins_paid"] > 0 and f.get("signal") != "SECONDARY_NOT_BILLED":
        return None
    if f.get("signal") == "NO_ANSWER" and (S.settled_in_ema(fx) or {}).get("why") == "zero_posted":
        return None             # the plan's own answer in EMA put its price on the patient: settled with the patient, nothing to give up
    when = max((str(ln.get("last_posted") or "")[:10] for ln in fx["ema"]["lines"]), default="")
    answer = str(f.get("payment_date") or "")[:10]
    if not when or (answer and when < answer and not _posted_early(fx, answer)):
        return None             # EMA's line has not moved since the answer: what came off its patient side was not about it
    work = [e for e in work_ev if e.get("dated_by") != "first_report" and not e.get("crossover") and e.get("date")]
    reason = [{"grp": S._carc_group(fx) or "CO", "code": str(f.get("carc") or "")}] if f.get("carc") else []
    if any(str(e["date"])[:10] > when for e in work) or _manual_since(fx, when) or _owner_pursues(fx, reason):
        return None
    moved = _moved_by_an_answer(fx, work) if tot["ins_paid"] <= 0 and tot["pat_paid"] <= 0 else None
    if moved:
        return patient_answer(fx, moved[1], moved[0]["text"], [moved[0]], put)
    rows = [{"source": "production", "kind": "write_off", "date": when,
             "text": f"Taken off the patient's balance in EMA by {_day(when)} (the newest posting on the line; EMA's report does not date "
                     f"the adjustment itself): {_usd(tot['pat_adj'])}"}]
    if answer:
        rows.append({"source": "835", "kind": "answer", "date": answer, "text": f"The payer's answer: {_day(answer)}"})
    rows.append(_reconcile(tot, f" (taken off the patient's balance {_usd(tot['pat_adj'])})"))
    still = f"; recoverable until {_day(lastw)} if the owner says Pursue" if lastw and lastw >= today else ""
    lead = (f"{S.payer_words(f, 'The payer')} put this on the patient ({S._carcs_text(fx)}), and a person took it off the patient's balance in EMA "
            if on_patient else "A person moved this to the patient's side in EMA and took it off there ")
    return put("accepted", "staff_writeoff", f"{lead}({_usd(tot['pat_adj'])}), "
               f"and the line closed with nothing paid for it: that person's decision, on the owner's list of staff write-offs{still}", rows)


# ---------------------------------------------------------------------------------------------- the patient's side
# reasons that leave the service on the practice whatever the patient paid: medical necessity (no notice to the patient on
# file), no authorization or referral, late filing; what the patient paid for it may be owed back
PRACTICE_LIABLE = frozenset(S.AUTH_CARCS | {"50", "210", "29"})

def settled_by_patient(fx: dict, put) -> dict | None:
    """E and C05: EMA shows the patient paid the whole charge of the service (or paid most of it and the rest was taken
    off the patient's balance), no insurance money, the line closed at $0, after a payer's denial or with no answer from
    the payer: settled by the patient, done, with EMA's line as proof. Never for a Medicaid plan's member (payment in
    full: what the member paid is a refund question), nor where the payer counted the service into another one (CO-97 and its
    kin: no patient owes that). The owner's switch patient_paid_settles turns it off."""
    if not switch_on(fx, "patient_paid_settles"):
        return None
    f = fx["item"]
    if f.get("signal") in S.OWN_RULES or f.get("category") not in ("denial", "bundling"):
        return None
    if f.get("payer_kind") == "medicaid" or S.medicaid_member(fx) == "yes":
        return None
    from .ema_ledger import reason_class
    if str(f.get("carc") or "") in PRACTICE_LIABLE or reason_class("CO", str(f.get("carc") or "")) == "bundling":
        return None             # the patient's payment may be owed back (patient_paid_co, on the refunds list)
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


def patient_share_written_off(fx: dict, share: int, put, work_ev: list | tuple = ()) -> dict | None:
    """S2: a patient-group denial whose whole patient amount a person took off the patient's balance in EMA (no patient
    payment, the line closed): a person's decision, done, on the owner's report of staff write-offs. A person may post it
    as a patient-group write-off instead (_hand_share_write_off). `work_ev`: the work on file (states._work_seen)."""
    tot = S._ema_line_totals(fx)
    if not tot["n"] or tot["several"] or tot["balance"] > 0 or tot["ins_paid"] > 0 or share <= 0:
        return None
    if tot["pat_paid"] + tot["pat_adj"] + 100 < share or tot["pat_adj"] <= 0:
        return _hand_share_write_off(fx, share, tot, put, work_ev)
    if tot["pat_paid"] > 0:
        # the patient paid part and the rest was taken off the patient's balance: the patient's side closed
        text = (f"Paid by the patient: EMA shows {_usd(tot['pat_paid'])} paid by the patient and {_usd(tot['pat_adj'])} taken off the "
                "patient's balance, and the line closed")
        return put("done", "patient_paid", text, [{"source": "production", "kind": "proof", "text": text}, _reconcile(tot)])
    text = (f"A person took the patient's {_usd(tot['pat_adj'])} off the patient's balance in EMA and the line closed: a person's "
            "decision not to bill the patient, on the owner's report of staff write-offs")
    return put("done", "patient_share_written_off", text, [{"source": "production", "kind": "write_off", "text": text}, _reconcile(tot)])


def _hand_share_write_off(fx: dict, share: int, tot: dict, put, work_ev: list | tuple) -> dict | None:
    """Sweep 3's judges (99213 PR-49 posted in EMA as a non-contractual write-off 22 to 121 days after the answer): a person
    took the patient's share off in EMA under a patient-group reason, after the payer's last answer, on a day no
    remittance was posted on the line, and the line closed with no insurance money: that person's decision not to bill the
    patient, done, on the owner's report of staff write-offs (rule 2: the write-off has an owner). Guard A's exits hold as
    in staff_writeoff: the owner's switch staff_writeoffs, a bulk posting that day (bulk_days counts patient-group reasons
    too), a person's status since it, the owner's Pursue for its pattern, work on file after it. A share EMA's posting rule
    wrote off with the answer is nobody's decision and stays the patient's bill; a patient who paid it all is patient_paid."""
    if not switch_on(fx, "staff_writeoffs") or tot["pat_paid"] + 100 >= share:
        return None
    f = fx["item"]
    ema = fx["ema"]
    remit = {p["posted"] for p in ema["pays"] if p.get("posted") and (p.get("cents") or p.get("check"))}
    keys = _keys(f)
    answers = [str(x["date"])[:10] for x in fx["r835"]["rows"] if x.get("date") and _of_service(x, keys)]
    if not answers and not remit:
        return None             # no payer answer on file: nothing to have decided after
    last = max(answers + sorted(remit))
    batch = (fx.get("ctx") or {}).get("batch_days") or set()
    late = [z for z in ema["reasons"] if z.get("grp") == "PR" and (z.get("contr") or 0) + (z.get("nonc") or 0) > 0
            and z.get("first") and z["first"] not in remit and z["first"] > last and (z["first"], z["grp"], z["code"]) not in batch]
    cents = sum((z.get("contr") or 0) + (z.get("nonc") or 0) for z in late)
    if not late or tot["pat_paid"] + tot["pat_adj"] + cents + 100 < share:
        return None
    when = max(z["first"] for z in late)
    work = [e for e in work_ev if e.get("dated_by") != "first_report" and not e.get("crossover") and e.get("date")]
    if any(str(e["date"])[:10] > when for e in work) or _manual_since(fx, when) or _owner_pursues(fx, late):
        return None
    codes = ", ".join(sorted({f"{z['grp']}-{z['code']}" for z in late}))
    rows = [{"source": "production", "kind": "write_off", "date": when,
             "text": f"Written off in EMA on {_day(when)}: {_usd(cents)} ({codes}), the patient's share, on a day no remittance was "
                     "posted on this line"},
            {"source": "835" if last in answers else "production", "kind": "answer", "date": last,
             "text": f"The payer's last answer on file: {_day(last)}"}]
    sweeps = (fx.get("ctx") or {}).get("sweep_days") or {}
    for day_, grp_, code_ in sorted({(z["first"], z["grp"], z["code"]) for z in late if (z["first"], z["grp"], z["code"]) in sweeps}):
        n = sweeps[(day_, grp_, code_)]
        rows.insert(1, {"source": "production", "kind": "sweep", "date": day_,
                        "text": f"On {_day(day_)} the same write-off ({grp_}-{code_}) was posted on {n['lines']} lines of {n['patients']} "
                                "patients, with no payment posted on them that day: a clean-up a person made, not EMA's posting rule"})
    rows.append(_reconcile(tot, f" (this write-off {_usd(cents)})"))
    paid = (f"; the patient paid {_usd(tot['pat_paid'])}" if tot["pat_paid"] > 0 else "") + (
        f"; {_usd(tot['pat_adj'])} more was taken off the patient's balance" if tot["pat_adj"] > 0 else "")
    return put("done", "patient_share_written_off", f"A person wrote the patient's share off in EMA on {_day(when)} ({codes}, "
               f"{_usd(cents)}), on a day with no remittance posted, after the payer's last answer on file ({_day(last)}){paid}, and "
               "the line closed: a person's decision not to bill the patient, on the owner's report of staff write-offs", rows)


def patient_answer(fx: dict, a: dict, text: str, rows: list, put) -> dict | None:
    """The answer to a person's work put the service on the patient (every reason of it group PR, none the patient's
    deductible, coinsurance or copay): rule 8, the patient's side, never a payer's denial to work again. Done when EMA shows
    the patient paid or a person took the share off the patient's balance; else 'bill the patient'."""
    codes = [str(c) for c in a.get("codes") or []]
    if not codes or not all(c.startswith("PR-") for c in codes) or (a.get("paid") or 0) > 0:
        return None
    f = fx["item"]
    keys = _keys(f)
    remarks = {r for x in fx["r835"]["rows"] if x.get("date") == a.get("date") and _of_service(x, keys)
               and (not a.get("claim_key") or x.get("claim_key") == a["claim_key"]) for r in list(x.get("rmk") or []) + list(x.get("crmk") or [])}
    share = sum(x_a for x in S.standing_rows(fx["r835"]["rows"]) if x.get("date") == a.get("date") and _of_service(x, keys)
                for g, _c, x_a in x["adj"] if g == "PR" and x_a > 0)
    said = ", ".join(sorted(set(codes)))
    lead = f"{text}; the payer answered on {_day(a['date'])} and put the service on the patient ({said})"
    answer = {"source": a.get("source") or "835", "kind": "answer", "date": a.get("date"), "text": f"answer of {_day(a.get('date'))}: {said}"}
    tot = S._ema_line_totals(fx)
    lapse = {str(f.get("carc") or "")} | {c.split("-")[-1] for c in codes}
    took_back = any(x.get("status") == "22" and (x.get("paid") or 0) < 0 and _of_service(x, keys) for x in fx["r835"]["rows"])
    if lapse <= S.COVERAGE_LAPSE_CODES and not took_back and not (tot["n"] and tot["balance"] <= 0) and not covering_payer(fx) \
            and f.get("payer_kind") != "medicaid" and S.medicaid_member(fx) != "yes" and tot["pat_paid"] + tot["pat_adj"] <= 0:
        # the read of the whole list (24 Dec 2026): the claim was sent again and the payer said again that there was no
        # coverage on the date. It is the patient's, as its first answer was (the owner's decision of 7 Dec 2026). Not where
        # the payer had paid and took its payment back (another plan covered the day: find it and bill it), nor where EMA
        # no longer holds the money to bill the patient for (written off)
        return put("done", "patient_no_coverage", f"{lead}: the payer says again that the patient had no coverage on the date of "
                   "service. The patient owes it, and EMA bills it as any patient balance; nothing to recover from a payer",
                   rows + [answer])
    if tot["n"] and not tot["several"] and tot["balance"] <= 0 and tot["ins_paid"] <= 0 and tot["pat_paid"] + tot["pat_adj"] > 0:
        if tot["pat_paid"] > 0:
            return put("done", "patient_paid", f"{lead}: EMA shows {_usd(tot['pat_paid'])} paid by the patient and the line closed",
                       rows + [answer, _reconcile(tot)])
        return put("done", "patient_share_written_off", f"{lead}: a person took {_usd(tot['pat_adj'])} off the patient's balance in EMA "
                   "and closed the line, a person's decision on the owner's report of staff write-offs", rows + [answer, _reconcile(tot)])
    if S.only_asks(codes, remarks):
        return None             # the payer asks for a paper, for another insurer's answer or for the patient's: that is worked, and nobody is billed yet
    if f.get("payer_kind") == "medicaid" or S.medicaid_member(fx) == "yes" or not tot["n"] or tot["several"]:
        return None             # a Medicaid member owes nothing; with no EMA line the patient's side cannot be seen
    left = max((share or int(f.get("charge_cents") or 0)) - max(tot["pat_paid"], 0), 0)
    # the bill is this answer's, not the item's own: its payer, its reason and its amount are what the step says (the comparison of
    # 24 Dec 2026: "bill the patient $0 for" the reason of the payer that had sent the claim elsewhere)
    bill = {"cents": share, "pr": [("PR", c.split("-")[-1], share) for c in sorted(set(codes))[:1]], "charge": int(f.get("charge_cents") or 0),
            "paid": 0, "patient_paid": max(tot["pat_paid"], 0), "left": left,
            "by": {"payer": a.get("group") or a.get("payer"), "name": a.get("payer"), "carc": sorted(set(codes))[0].split("-")[-1], "on": a.get("date")}}
    got = put("work_now", "bill_patient_denial", f"{lead}: {S.bill_words(S.ask_before_bill(fx, bill), _usd(left))}", rows + [answer], size=left)
    if got.get("rule") == "bill_patient_denial" and share:
        got["patient_share"] = bill
    return got


COPY_CARCS = frozenset({"18", "129"})        # said of a copy: a duplicate, or "prior processing information appears incorrect"


def share_already_answered(fx: dict, put) -> dict | None:
    """The read of the whole list (24 Dec 2026): the second payer answered the claim in full, paid nothing and left the first
    payer's share on the patient (PR). Later the first payer repriced the claim, the practice sent the second payer a copy
    with the new figures, and the copy was refused (a duplicate, CO/OA-18, or "prior processing information appears
    incorrect", CO-129). That is no denial to work: the plan's answer of the share is on file, and what the repricing added
    to it is the patient's too. The same where that answer applied the first payer's result (OA-23) and paid nothing with no
    reason of its own: it owes nothing, and the copy says nothing new. The answer can stand beside the refused copy on one
    remittance: the payer turned its older one round and gave it again that day. Or it came after the copy's refusal: the payer's last
    word (1 Jan 2027). Done, with that answer and the refusal of the copy as proof. Not when any answer of that payer since paid something or gave another reason, nor for a Medicaid
    plan or its member (never billed)."""
    f = fx["item"]
    if f.get("category") not in ("denial", "bundling") or f.get("signal") in S.OWN_RULES or f.get("payer_kind") == "medicaid":
        return None
    told = S._ev(f).get("second_share")
    told = told.get("answered_before") if isinstance(told, dict) else None
    if told and told["whole"] and not told["back"]:
        # (whatever this refusal says: a payer that answered the whole share refuses only a second copy of the claim)
        who, own = S.payer_words(f, "The second payer"), str(f.get("payment_date") or "")[:10]
        did = " and ".join([f"paid {_usd(told['paid'])}"] * (told["paid"] > 0) + [f"left {_usd(told['patient'])} on the patient"] * (told["patient"] > 0))
        return put("done", "share_already_answered",
                   f"Answered before: {who} processed this service as the second payer on {_day(told['on'])}: it {did}. What it refused on {_day(own)} is a second "
                   "copy of that claim: nothing more is owed by it" + (", and the rest is the patient's" if told["patient"] > 0 else ""), [
                       {"source": "835", "kind": "proof", "date": told["on"], "text": f"{who} {did}"},
                       {"source": "835", "kind": "answer", "date": own, "text": f"the second copy refused ({f.get('carc_group') or 'CO'}-{f.get('carc')})"}])
    if str(f.get("carc") or "") not in COPY_CARCS or not f.get("payment_date"):
        return None
    from .ema_ledger import reason_class
    keys = _keys(f)
    # (an answer it has reversed since answers nothing: the share is open again)
    mine = [x for x in S.standing_rows(fx["r835"]["rows"]) if x.get("date") and x.get("status") in S.SECOND_STATUS and _of_service(x, keys)
            and same_company(S.row_group(x)[0], f.get("payer_group"))]
    own = str(f["payment_date"])[:10]
    others = [x for x in mine if x.get("line_key") != f.get("line_key")]

    def why(x: dict) -> set:
        """The reasons that decide: not the first payer's own part (OA-23) nor a contractual cut."""
        return {(g, c) for g, c, a in list(x.get("adj") or []) + list(x.get("cadj") or [])
                if a and reason_class(g, c) != "routine"}
    # its own first answer, of the share: deductible, coinsurance or copay. "Not covered under the patient's plan" (PR-204) or
    # "the patient has not answered us" (PR-227) answered no share, and the first payer's new answer is news to it
    # ... or the claim answered at nothing: the first payer's result applied (OA-23) and no reason of its own, whatever its contract cuts
    # (never one given before the payer that pays first had left anything: "nothing left" was said of its refusal, and the share it left since is unasked.
    # 1 Jan 2027: a plan paid its part of five services of a visit and had only its old $0 for the sixth, which Medicare paid three months later)
    theirs = [x for x in fx["r835"]["rows"] if x.get("date") and str(x.get("status")) in S.FIRST_PAYER_STATUS and _of_service(x, keys)
              and not same_company(S.row_group(x)[0], f.get("payer_group")) and sum(_on_patient(x).values()) > 0]
    shares = {str(x["date"])[:10] for x in theirs}
    applied = [x for x in others if (x.get("paid") or 0) == 0 and not why(x)
               and any(g == "OA" and c == "23" and a for g, c, a in list(x.get("adj") or []) + list(x.get("cadj") or []))
               and (not shares or min(shares) <= str(x["date"])[:10])]
    first = applied + [x for x in others if (x.get("paid") or 0) == 0 and why(x)
                       and all(g == "PR" and c in COST_SHARE for g, c in why(x))]
    since = [x for x in mine if x not in first]
    if not first or any((x.get("paid") or 0) != 0 or {(g, c) for g, c in why(x) if g != "PR" and c not in COPY_CARCS} for x in since):
        return None
    if S.medicaid_member(fx) == "yes":
        return None
    ans = max(first, key=lambda x: str(x["date"]))
    said = ", ".join(sorted({f"{g}-{c}" for g, c in why(ans)}))
    share = sum(a for g, _c, a in list(ans.get("adj") or []) + list(ans.get("cadj") or []) if g == "PR" and a > 0)
    grp = S.payer_words(f, "The second payer")
    did = "applied the first payer's result and paid nothing (OA-23)" if ans in applied else f"paid nothing and left {_usd(share)} on the patient ({said})"
    on = str(ans["date"])[:10]
    text = (f"Answered {'before' if on < own else 'since' if on > own else 'the same day'}: {grp} processed this service as the second payer on {_day(on)}, {did}. "
            f"What it refused on {_day(own)} is only a copy of that claim "
            f"({f.get('carc_group') or 'CO'}-{f.get('carc')}): nothing to recover from it"
            + ("" if ans in applied else ". Any share the first payer's later answer added is the patient's as well"))
    return put("done", "share_already_answered", text, [
        {"source": "835", "kind": "proof", "date": ans["date"], "text": f"{grp} {did}"},
        {"source": "835", "kind": "answer", "date": own, "text": f"the copy refused ({f.get('carc_group') or 'CO'}-{f.get('carc')})"}])


def copy_on_another_claim(fx: dict, put) -> dict | None:
    """A duplicate's refusal whose service the same payer had processed on another claim of the same patient (evidence 'copy_of', found by
    Detector._copy_of_answered, or in EMA's postings by ema_checks.ema_denials): the refusal is right, and nothing is owed on the copy. Done,
    with that answer and the refusal as proof; whatever the first claim still brings is that claim's own item."""
    f = fx["item"]
    c = S._ev(f).get("copy_of")
    if not isinstance(c, dict) or not (c.get("claim") or c.get("by") == "ema") or not c.get("date") or str(f.get("carc") or "") not in ("18", "B13"):
        return None
    source, theirs = ("ema" if c.get("by") == "ema" else "835"), f"claim {c['claim']}" if c.get("claim") else "another claim in EMA"
    grp = S.payer_words(f, "The payer")
    codes = " and ".join(str(x) for x in c.get("codes") or []) or f.get("procedure_code") or "the service"
    share = int(c.get("share_cents") or 0)
    did = (f"paid {_usd(c.get('paid_cents'))}" + (f" (EMA has {_usd(share)} left beside it)" if share else "") if c.get("how") == "paid" else
           f"put all {_usd(share)} it allowed on the patient, paying nothing" if c.get("how") == "to_patient" else
           "took its whole price off for what the other plan had paid (CO-22), paying nothing" if c.get("how") == "other_plan_paid" else
           "applied the first payer's result and paid nothing (OA-23)")
    text = (f"Answered on another claim: {grp} processed {codes} of this day on {theirs} on {_day(c['date'])} and {did}. This refusal "
            f"({S._carcs_text(fx)}) is of a copy of it: nothing is owed on the copy")
    return put("done", "copy_of_an_answered_claim", text, [
        {"source": source, "kind": "proof", "date": c["date"],
         "text": f"{grp} processed {codes} on {theirs} on {_day(c['date'])}: charge {_usd(c.get('charge_cents'))}"
                 + (f", allowed {_usd(c['allowed_cents'])}" if c.get("allowed_cents") is not None else "") + f"; it {did}"},
        {"source": source, "kind": "answer", "date": str(f.get("payment_date") or "")[:10], "text": f"the copy refused ({S._carcs_text(fx)})"}])


def _every_lesion_answered(fx: dict, paid: list, standing: list, ours) -> bool:
    """Whether a code the claim bills on several lines (several lesions) was answered on all of them by the payer of these payments (`paid`): as many
    units paid, or put on the patient, as the claim billed when that payer answered. The claim is its newest send by then (the practice may have taken a
    line off), or with no claim file the newest paying answer's own lines. A payment of one lesion is no answer to the work on another (1 Jan 2027: a
    reopening paid three of four destructions and refused the fourth again as a copy, and that one closed as paid)."""
    from .codes import DRUG_RE, SKIN_SUBSTITUTE_RE, component_of
    f = fx["item"]
    x = max(paid, key=lambda r: str(r.get("date") or ""))
    svc, code, part = str(x.get("svc") or "")[:10], x.get("ocode") or x.get("code"), component_of(x.get("modifiers"))
    if S.code_once(fx) or DRUG_RE.match(code or "") or SKIN_SUBSTITUTE_RE.match(code or ""):
        return True

    def of_it(r: dict) -> bool:
        return bool(r.get("line_key")) and str(r.get("svc") or "")[:10] == svc and code in (r.get("code"), r.get("ocode")) \
            and component_of(r.get("modifiers")) == part
    sent = [s for s in fx.get("s837") or [] if s.get("resp") in ("", "P") and s.get("freq") != "8" and str(s["date"]) <= str(x.get("date") or "")]
    units = lambda u: float(u) if re.fullmatch(r"\d+(\.\d+)?", u) else 1.0        # noqa: E731
    billed = {id(s): sum(units(u) for d, c, m, u in s["lines"] if c == code and d in ("", svc) and component_of(m) == part) for s in sent}
    sent = [s for s in sent if billed[id(s)]]
    need = billed[id(max(sent, key=lambda s: str(s["date"])))] if sent else \
        sum(abs(r.get("ounits") or r.get("units") or 1) for r in fx["r835"]["rows"] if r.get("claim_key") == x.get("claim_key") and of_it(r)
            and (r.get("charge") or 0) != 0)
    on_patient_ = [r for r in S.standing_rows(fx["r835"]["rows"]) if (r.get("paid") or 0) <= 0 and r.get("line_key") != f.get("line_key")
                   and sum(_on_patient(r).values()) > 0]
    got = [r for r in standing if (r.get("paid") or 0) > 0] + on_patient_
    return S._units_of_one([r for r in got if of_it(r) and ours(r)]) >= need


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
    standing = S.still_paid(fx, rows835)

    # a second payer refused what the first one left: what that one pays, the same claim sent to it again, is its own part and never the share
    first = S._left_the_share(fx)

    def of_payer(x: dict) -> bool:
        return same_company(S.row_group(x)[0], f.get("payer_group")) or (
            x.get("status") in ("1", "19") and not any(same_company(S.row_group(x)[0], g) for g in first))

    def ours(x: dict) -> bool:
        return (str(x.get("date") or "") > anchor and x.get("line_key") != f.get("line_key") and (x.get("paid") or 0) > 0
                and (x.get("paid") or 0) >= floor and of_payer(x))
    paid = [x for x in standing if _of_service(x, keys) and ours(x)]
    if paid and not _every_lesion_answered(fx, paid, standing, of_payer):
        return None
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
                paid += [x for x in S.still_paid(fx, lines) if code_family(x.get("code")) == code_family(code)
                         and x.get("code") != code and ours(x)]
            if paid:
                recode = f" in place of {code}: the corrected claim billed the service again under the new code"
    if not paid:
        return None
    x = max(paid, key=lambda r: (r.get("date") or "", r.get("paid") or 0))
    units = f" for {x['units']:g} units" if x.get("units") else ""
    said = (f"{S.row_words(x)} paid {x.get('code')}{units} {_usd(x.get('paid'))} on {_day(x.get('date'))}{recode}")
    return put("done", "paid_on_correction", f"{text}; {said}: the work was answered with a payment",
               rows + [{"source": "835", "kind": "proof", "date": x.get("date"), "text": said}])


# ------------------------------------------------------------------------------- a paper answer EMA posted (C07, K11)
ADJUSTMENT_NOTICE = ("129", "N770")      # prior processing information incorrect; the adjustment request was processed


def adjustment_notice(fx: dict) -> dict | None:
    """The list fix of 11 Dec 2026: the item's own standing 835 answers are only the payer's note that it processed the
    practice's adjustment request on the original claim: each pays nothing, gives reason 129 alone (on the line or the
    claim) and carries remark N770 ("the adjustment request received from the provider has been processed; the original
    claim has been adjusted"). That note answers no service: the original claim's processing does (the archive rules read it
    so: archive_rules.Archive.adj_requests), and the item works from it. {'date', 'codes'} of the newest note, else None."""
    rows = [x for x in S.own_rows(fx) if x.get("status") != "22" and not x.get("reversed_by")]
    if not rows:
        return None
    for x in rows:
        said = {(g, c) for g, c, a in list(x.get("adj") or []) + list(x.get("cadj") or []) if a}
        if (x.get("paid") or 0) != 0 or not said or {c for _g, c in said} != {ADJUSTMENT_NOTICE[0]}:
            return None
        if ADJUSTMENT_NOTICE[1] not in set(x.get("rmk") or []) | set(x.get("crmk") or []):
            return None
    return {"date": max(str(x.get("date") or "")[:10] for x in rows),
            "codes": sorted({f"{g}-{c}" for x in rows for g, c, a in list(x.get("adj") or []) + list(x.get("cadj") or []) if a})}


def paper_answer(fx: dict, put) -> dict | None:
    """C07, K11: a claim no 835 answered (NO_ANSWER) whose EMA lines carry the payer's posting of an answer: an allowed
    amount and the contract's reduction taken off as contractual, under a check or EOB of the payer (any spelling of it).
    That is the payer's answer on paper: done; what is open is the patient's share of the allowed amount. So is a denial
    whose own answers are only the payer's note that it processed the practice's adjustment request on the original claim
    (adjustment_notice, the list fix of 11 Dec 2026), when EMA posted that processing after the note, under a check or EOB
    no 835 on file carries, and every reduction on the lines came with it: the processing is the answer the note names."""
    f = fx["item"]
    notice = adjustment_notice(fx) if f.get("signal") != "NO_ANSWER" and f.get("category") in ("denial", "bundling") else None
    if f.get("signal") != "NO_ANSWER" and notice is None:
        return None
    lines = fx["ema"]["lines"]
    if not lines or not all((ln.get("contractual") or 0) > 0 for ln in lines):
        return None
    mine = f.get("payer_group")
    since = notice["date"] if notice else ""
    if notice and any(a.get("source") == "835" for a in S._payer_answers_after(fx, since)):
        return None             # the processing's own 835 came after the note: the rules read it, never a paper copy

    def theirs(name: Any, group: Any = None) -> bool:
        return not mine or same_company(group or (S._grp_kind(name)[0] if name else ""), mine)

    def after(d: Any) -> bool:
        # after the note, the processing it names (any day for a claim no 835 answered)
        return not notice or str(d or "")[:10] > since
    # the payer's posting: a check or EOB row of its own, or the contract's routine reduction it set (CO-45 and the like).
    # After a note, only a posting no 835 on file carries is the paper answer (EMA's posting of an 835 repeats that 835), an
    # 835's as the check match reads it (states.posting_of_835), not only by its exact number: EMA keys a number with dashes
    # (the release review's states-1)
    posts = [(p["posted"], p.get("payer")) for p in fx["ema"]["pays"] if p.get("posted") and (p.get("check") or p.get("cents"))
             and theirs(p.get("payer"), p.get("group")) and after(p["posted"]) and not (notice and S.posting_of_835(p))]
    if notice and not posts:
        return None
    posts += [(z["first"], z.get("payer")) for z in fx["ema"]["reasons"] if z.get("first") and z.get("grp") == "CO"
              and z.get("cls") == "routine" and (z.get("contr") or 0) > 0 and theirs(z.get("payer")) and after(z["first"])]
    if not posts:
        return None
    tot = S._ema_line_totals(fx)
    if tot["several"] or tot["contractual"] <= 0 or tot["noncontractual"] > 0:
        return None
    if notice and sum(int(z.get("contr") or 0) for z in fx["ema"]["reasons"] if after(z.get("first"))) != tot["contractual"]:
        return None             # a reduction posted before the note belongs to an earlier answer
    allowed = tot["charges"] - tot["contractual"]
    if notice and (allowed <= 0 or any(z.get("cls") != "routine" for z in fx["ema"]["reasons"] if after(z.get("first"))
                                       and (z.get("contr") or 0) + (z.get("nonc") or 0) > 0)):
        # the review of 11 Dec 2026 (F2): the processing the note names allows something and takes off only the contract's
        # routine reduction (CO-45, CO-253). EMA posts some denials as contractual (a medical-necessity denial of the whole
        # charge, a bundling denial beside the reduction): such a posting, or one that allows nothing, is a denial to work,
        # never the answer that settles the item
        return None
    p0 = min(posts, key=lambda p: p[0])
    p0 = {"posted": p0[0], "payer": p0[1]}
    who = p0.get("payer") or mine or "the payer"
    paid = f", paid {_usd(tot['ins_paid'])}" if tot["ins_paid"] > 0 else ", paid nothing"
    rest = (f"; {_usd(tot['balance'])} of the allowed amount is the patient's share, open in EMA" if tot["balance"] > 0 else
            "; nothing is open")
    pat = f" (the patient has paid {_usd(tot['pat_paid'])})" if tot["pat_paid"] > 0 else ""
    rows = []
    if notice:
        codes = ", ".join(notice["codes"]) or "CO-129"
        text = (f"Answered on paper: the payer's note of {_day(notice['date'])} ({codes}, N770) says it processed the adjustment request on "
                f"the original claim; EMA posted that answer on {_day(p0['posted'])} (no 835 carries it): allowed {_usd(allowed)}, "
                f"{_usd(tot['contractual'])} taken off{paid}{rest}{pat}")
        rows.append({"source": "835", "kind": "answer", "date": notice["date"],
                     "text": f"{whose(S.payer_words(f, 'The payer'))} answer of {_day(notice['date'])} paid nothing and said {codes} with "
                             "remark N770: the adjustment request was processed on the original claim"})
    else:
        text = (f"Answered on paper: EMA posted {whose(who)} answer on {_day(p0['posted'])} (no 835 carries it): allowed {_usd(allowed)}, "
                f"{_usd(tot['contractual'])} taken off as contractual{paid}{rest}{pat}")
    return put("done", "paper_answer", text, rows + [{"source": "production", "kind": "answer", "date": p0["posted"], "text": text},
                                                     _reconcile(tot)] + S.tied_rows(fx))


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
    asked = False
    for x in rows:
        adj = [(g, c) for g, c, a in x["adj"] if a]
        if (x.get("paid") or 0) > 0 or not adj or any(g != "PR" for g, _c in adj):
            return False
        # (a line whose reasons only ask for something is on nobody yet: states.patient_denial leaves it out too)
        # (nor is a fault of the claim the patient's, whatever its group: on_patient.claims_fault)
        why = [c for _g, c in adj if c not in COST_SHARE]
        asked = asked or on_patient.claims_fault(why) or S.only_asks(why, list(x.get("rmk") or []) + list(x.get("crmk") or []))
    reasons = {c for x in rows for _g, c, a in x["adj"] if a}
    return not asked and any(c not in COST_SHARE for c in reasons)


# ---------------------------------------------------------------- the payer covered by another plan that day (J)
def covering_payer(fx: dict) -> str | None:
    """J: a denial from a payer that did not cover the patient that day, or does not know them (on_patient.NOT_ITS_MEMBER), while EMA holds
    another payer, of another company, as the claim's primary: that payer, whom the claim is sent to, or None."""
    f = fx["item"]
    if str(f.get("carc") or "") not in on_patient.NOT_ITS_MEMBER:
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
SEND_LEAD_DAYS = 3          # an ERA is often posted a day or three before the payment date its 835 carries (the EFT's)


def _share(x: dict) -> int:
    """What a processing left on the patient: its deductible, coinsurance and copay (PR 1, 2, 3)."""
    return sum(a for g, c, a in x.get("adj") or [] if g == "PR" and c in COST_SHARE)


def secondary_sends(fx: dict) -> list[dict]:
    """C06: the bill sent to the second payer (a payer of another company than the first), under any claim id of the bill,
    carrying the service and not a void, built from the first payer's answer: dated no earlier than SEND_LEAD_DAYS before
    the first payer company's first answer of the service (its earliest processing as the payer that pays first: an ERA is
    posted before the payment date, and a later reprocessing moves the item's own date past the send), or naming the first
    payer's company in its COB loop with what it paid ($0 included) whatever its date (P4 of the sweep). The second payer's
    bill is on file, and the item waits for its answer (its own answer time after a send, where the 837s measure it, else
    the second payer's answer time from the archive). A first-payer processing after the send that changed the patient's
    share by more than $1 is marked ('new_answer'): the second payer holds the old answer (states: second_needs_new_answer)."""
    f = fx["item"]
    if f.get("signal") != "SECONDARY_NOT_BILLED" or not f.get("payment_date"):
        return []
    after = str(f["payment_date"])[:10]
    keys = _keys(f)
    first = f.get("payer_group")
    proc = sorted((x for x in fx["r835"]["rows"] if x.get("line_key") and x.get("date") and str(x.get("status") or "") in ("1", "19")
                   and _of_service(x, keys) and same_company(S.row_group(x)[0], first)), key=lambda x: (str(x["date"]), x.get("line_key") or ""))
    earliest = str(proc[0]["date"])[:10] if proc else after
    floor = S._add(earliest, -SEND_LEAD_DAYS) or earliest
    standing = S.standing_rows(proc)
    now = standing[-1] if standing else (proc[-1] if proc else None)
    conn = fx.get("_conn")
    out = []
    for s in fx.get("s837") or []:
        if s.get("freq") == "8":
            continue
        if keys and s["services"] and not (keys & {(str(a)[:10], b) for a, b in s["services"]}):
            continue
        grp, company = S._837_payer(s)
        if not grp or same_company(grp, first) or (company and company == _company(first)):
            continue
        cob = bool(s.get("other_payer")) and s.get("other_paid") is not None and same_company(S._grp_kind(s["other_payer"])[0], first)
        if s["date"] < floor and not cob:
            continue
        row = {"date": s["date"], "kind": "secondary", "source": "837", "dated_by": "event", "confirmed": True, "payer_group": grp,
               **({"before_answer": True} if s["date"] < after else {}),     # work on the item though dated before its answer
               "text": f"Billed to {S.answer_words({'group': grp, 'payer': s.get('payer')})} as the second payer on {_day(s['date'])} (837 claim file)"
                       + (f"; it carries {whose(first or 'the first payer')} answer" if cob else "")}
        wait = S._answer_wait(fx.get("ctx") or {}, grp)
        if not wait and conn is not None:
            wait = S.response_days(conn, grp, "secondary")      # the second payer's own answer time, never the first's
        if wait:
            row["wait_days"] = wait
        # the first payer's answer the bill carried: its newest processing of the service on or before the send (and the
        # days an ERA comes before its date); the first one when the bill went before any (its COB loop names it)
        sent = [x for x in proc if str(x["date"])[:10] <= (S._add(s["date"], SEND_LEAD_DAYS) or s["date"])]
        carried = sent[-1] if sent else (proc[0] if proc else None)
        if now is not None and carried is not None and now is not carried and str(now["date"])[:10] > (S._add(s["date"], SEND_LEAD_DAYS) or "") \
                and abs(_share(now) - _share(carried)) > 100:
            row["new_answer"] = {"date": str(now["date"])[:10], "share_cents": _share(now), "was_cents": _share(carried)}
        out.append(row)
    return out


# ------------------------------------------------------------- the second payer's claim pending in EMA (P3 of the sweep)
def _secondary_rows(fx: dict, rows: list[dict]) -> list[dict]:
    """The A/R rows (or history rows) of the item's line on the second payer's own claim: the line's date and code, the
    insurance's Secondary coverage, under another submission of the item's bill than the first payer's claim (EMA's claim
    for the second payer, never the first payer's claim showing the next bucket), naming the item's second payer."""
    f = fx["item"]
    second = S._ev(f).get("second_payer")
    pcn = f.get("patient_control_number")
    bill = S.bill_of(pcn)
    svc, code = str(f.get("service_date") or "")[:10], f.get("procedure_code")
    if not second or not bill or not code:
        return []
    out = []
    for a in rows:
        cid = a.get("claim_id")
        named = a.get("ar_payer_group") if "ar_payer_group" in a else None
        if (a.get("cpt") == code and str(a.get("svc") or "")[:10] == svc and str(a.get("party") or "").lower().startswith("insur")
                and str(a.get("coverage") or "").lower().startswith("secondary") and cid and cid != pcn and S.bill_of(cid) == bill
                and (named is None or (named and same_company(named, second)))):
            out.append(a)
    return out


def second_pending_in_ema(fx: dict, work_ev: list, today: str, put, lost=None) -> dict | None:
    """P3 (the sweep of 2 Dec 2026): EMA's A/R shows the share on the second payer's own claim (_secondary_rows), Payment
    Pending with a balance, on an A/R of the first payer's answer or later, and nothing from the second payer since: the
    second payer was billed (EMA holds its claim even where no 837 is on file), never 'never billed'. It waits from the
    first A/R that showed that claim for the second payer's usual answer time (a claim's week to reach it added; a later
    follow-up date a person set in EMA wins), then it is a follow-up with that payer (work now, follow_up_due), never 'bill
    it'. A newer A/R that shows the claim rejected, denied or invalid is work now (second_rejected_in_ema), and a claim the
    newest A/R no longer lists, with nothing paid, is a follow-up at once. Done only as before: the second payer's payment
    or the patient's. None when the A/R shows no such claim: the usual states decide (a row EMA showed rejected or invalid
    from the start, or on the first payer's own claim, is 'never billed' as before).
    lost(work row): the day every window closed and its words once today is past it (states._past_every_window: the item's
    windows and the second payer's own limit for the claim), else None. The follow-up, the rejected claim and the claim that
    left the A/R are then lost to the deadline (work_unanswered_expired), as any follow-up is: never work now for years (the
    mend of 3 Dec 2026). The wait itself is never cut short."""
    from .ema_reports import status_class
    f = fx["item"]
    if f.get("signal") != "SECONDARY_NOT_BILLED" or not f.get("payment_date"):
        return None
    second = S._ev(f).get("second_payer")
    pay_day = str(f["payment_date"])[:10]
    rows = [a for a in _secondary_rows(fx, fx.get("ar") or []) if str(a.get("as_of") or "")[:10] >= pay_day]
    gone = [a for a in _secondary_rows(fx, fx.get("ar_gone") or [])
            if str(a.get("last_seen") or "")[:10] >= pay_day and status_class(a.get("last_status")) == "pending"]
    if not rows and not gone:
        return None
    if S._payer_answers_after(fx, pay_day, [second], only=True):
        return None             # the second payer answered: its answer decides, as before
    owed = int(f.get("shortfall_cents") or 0)
    share = f" ({S.usd(owed)})" if owed else ""
    notes = [e for e in work_ev if e.get("kind") == "note"]
    read = "; EMA also has a billing note on this line: read it then" if notes else ""

    def done(state: str, rule: str, text: str, rows_: list, work: dict, follow: str | None = None) -> dict:
        shut = lost(work) if lost is not None and state == "work_now" else None
        if shut:
            what = f"send {second} its claim again" if rule == "second_rejected_in_ema" else f"follow up {_poss(second)} claim"
            res = put("expired", "work_unanswered_expired", f"Too late to {what}: the last window closed on {_day(shut[0])}, lost to the "
                      f"deadline; {work['text']}, and nothing came from {second}{share}", rows_ + [S._window_row(*shut)], follow=follow)
            res["work"], res["appeal_block"] = work, None
            res["closed_on"], res["closed_basis"] = shut
            return res
        res = put(state, rule, text, rows_, follow=follow)
        res["work"] = work
        res["appeal_block"] = "waiting" if state == "waiting" else "call"
        return res
    if rows:
        newest = max(str(a.get("as_of") or "") for a in rows)
        now = [a for a in rows if str(a.get("as_of") or "") == newest]
        pending = [a for a in now if a.get("status_class") == "pending" and int(a.get("balance") or 0) > 0]
        if not pending:
            was = [a for a in now if status_class(a.get("hist_first_status")) == "pending"
                   and a.get("status_class") in ("rejected", "denied", "not_sent")]
            if not was:
                return None     # never pending on the second payer's claim: 'never billed', as before
            a = was[0]
            said = a.get("status") or "rejected"
            work = {"date": newest, "kind": "secondary", "source": "ar", "dated_by": "first_seen", "confirmed": False, "payer_group": second,
                    "text": f"EMA's A/R of {_day(newest)} shows {_poss(second)} claim for the share {said}"}
            row = dict(work, kind="secondary_rejected", text=f"A/R of {_day(newest)}: {_poss(second)} claim {said}, "
                       f"{_usd(a.get('balance') or 0)} open on the Secondary coverage; it was Payment Pending before")
            return done("work_now", "second_rejected_in_ema", f"{_poss(second)} claim was rejected: EMA showed it Payment Pending, and its "
                        f"A/R of {_day(newest)} shows it {said}{share}; find why, correct it and send it to {second} again{read}",
                        [row] + notes[-1:], work)
        a = pending[0]
        seen = min(str(x.get("hist_first_seen") or x.get("as_of") or "")[:10] for x in pending) or newest
        first_ar = str((fx.get("ctx") or {}).get("first_ar") or "")[:10]
        unknown = bool(first_ar) and seen <= first_ar
        conn = fx.get("_conn")
        from .codes import normalize_payer
        wait = (S.response_days(conn, normalize_payer(second)[0], "secondary") if conn is not None
                else S.DEFAULT_RESPONSE_DAYS + S.CLAIM_TRANSIT_DAYS)
        follow = S._add(seen, wait)
        fus = [e for e in work_ev if e.get("kind") == "follow_up" and str(e.get("follow_up") or "") > str(follow or "")]
        if fus:
            follow = max(str(e["follow_up"]) for e in fus)     # a later follow-up date a person set in EMA
        work = {"date": seen, "kind": "secondary", "source": "ar", "dated_by": "first_report" if unknown else "first_seen",
                "confirmed": False, "payer_group": second,
                "text": f"EMA's A/R shows {_poss(second)} claim for the share, Payment Pending" + (
                    f", already on the first A/R ({_day(seen)}): its own date is unknown" if unknown else f", first on the A/R of {_day(seen)}")}
        row = dict(work, kind="secondary_pending", text=f"A/R of {_day(newest)}: {_usd(a.get('balance') or 0)} on {_poss(second)} claim "
                   "(Secondary coverage), Payment Pending" + (f"; first on the A/R of {_day(seen)}" if seen != newest else ""))
        rows_ = [row] + notes[-1:] + fus[-1:]
        if follow and follow >= today:
            return done("waiting", "second_pending_in_ema", f"Billed to {second} in EMA: its claim for the share is Payment Pending (A/R of "
                        f"{_day(newest)}); waiting for its answer until {_day(follow)}{share}{read}", rows_, work, follow)
        got = done("work_now", "follow_up_due", f"Nothing came from {second}: EMA shows its claim for the share Payment Pending since the "
                   f"A/R of {_day(seen)}, and nothing came by {_day(follow)}{share}; ask {second} about its claim{read}",
                   rows_, work, follow)
        return S.silence.mark(got, "follow_up_due", follow,
                              f"{second} was billed in EMA (its claim Payment Pending since the A/R of {_day(seen)})")
    # the second payer's claim the newest A/R no longer lists, last seen Payment Pending, with nothing paid by it since
    a = max(gone, key=lambda x: str(x.get("last_seen") or ""))
    f_code, f_svc, bill = f.get("procedure_code"), str(f.get("service_date") or "")[:10], S.bill_of(f.get("patient_control_number"))
    if any(r.get("cpt") == f_code and str(r.get("svc") or "")[:10] == f_svc and S.bill_of(r.get("claim_id")) == bill
           and str(r.get("as_of") or "")[:10] >= str(a.get("absent_since") or "")[:10] for r in fx.get("ar") or []):
        return None             # the newest A/R shows the line back on another coverage: no claim of its own is pending
    work = {"date": str(a.get("first_seen") or "")[:10] or None, "kind": "secondary", "source": "ar", "dated_by": "first_seen",
            "confirmed": False, "payer_group": second,
            "text": f"EMA's A/R showed {_poss(second)} claim for the share Payment Pending until {_day(a.get('last_seen'))}"}
    row = dict(work, kind="secondary_gone", date=str(a.get("absent_since") or "")[:10] or None,
               text=f"{_poss(second)} claim, Payment Pending on the A/R of {_day(a.get('last_seen'))}, is not on the A/R of "
                    f"{_day(a.get('absent_since'))}, and nothing from {second} is on file")
    return done("work_now", "follow_up_due", f"{_poss(second)} claim left EMA's A/R: it was Payment Pending on the A/R of "
                f"{_day(a.get('last_seen'))}, EMA no longer lists it, and nothing came from {second}{share}; ask {second} about its "
                f"claim{read}", [row] + notes[-1:], work)


def _poss(name: Any) -> str:
    return whose(name, "the second payer")


# ------------------------------------------------ a new claim to the payer the denial points to, pending in EMA (#706 a)
def _own_says_other_payer(fx: dict) -> bool:
    """_says_other_payer read on the item's own answer alone (its reasons, remarks and remittance rows)."""
    f = fx["item"]
    carcs = {c for c in re.split(r"[^A-Z0-9]+", str(f.get("carc") or "").upper()) if c}
    rarcs = {c for c in re.split(r"[^A-Z0-9]+", str(f.get("rarc") or "").upper()) if c}
    from .detect import COB_RARCS
    return bool(carcs & S.OTHER_PAYER_CARCS or rarcs & (S.WRONG_PAYER_RARCS | frozenset(COB_RARCS))) or S.names_other_payer(fx)


def _says_other_payer(fx: dict) -> bool:
    """The denial's answer says the claim is another payer's to pay: its own answer (_own_says_other_payer: a reason of
    states.OTHER_PAYER_CARCS, CO-109, the coordination-of-benefits 22, the coverage dates; the reasons and remark
    states.names_other_payer reads on its remittance; a remark that another payer's answer is missing, detect.COB_RARCS:
    the reasons after which the 837 rule takes a bill to another payer as the denial's work, states._resends_837), or the
    same payer's later answer of the service (later_other_payer_answer: another Medicare contractor's PR-22)."""
    return _own_says_other_payer(fx) or later_other_payer_answer(fx) is not None


def later_other_payer_answer(fx: dict) -> dict | None:
    """The same payer's later answer of the item's service that says another payer pays first, else None: a standing
    answer paying nothing, dated after the item's own, from the item's payer (_is_the_payer: its company, or traditional
    Medicare beside traditional Medicare, so another Medicare contractor's), with a reason of states.OTHER_PAYER_CARCS (the
    coordination-of-benefits 22, CO-109 ...) on the line or its claim. The judge's reads of 11 Dec 2026: one Medicare
    contractor returned the lines as unprocessable (MA130), the practice sent them as a new claim to the contractor whose
    jurisdiction it was, and that one answered PR-22, processed as secondary: the denial's work then went to the payer
    that pays first. {'date', 'group', 'codes'}: the newest."""
    f = fx["item"]
    pay_day = str(f.get("payment_date") or "")[:10]
    if not pay_day:
        return None
    keys = _keys(f)
    best = None
    for x in S.standing_rows(fx["r835"]["rows"]):
        day = str(x.get("date") or "")[:10]
        if not _of_service(x, keys) or day <= pay_day or (x.get("paid") or 0) > 0:
            continue
        grp = S.row_group(x)[0]
        if not _is_the_payer(grp, f):
            continue
        said = sorted({f"{g}-{c}" for g, c, _a in list(x.get("adj") or []) + list(x.get("cadj") or []) if str(c) in S.OTHER_PAYER_CARCS})
        if said and (best is None or day > best["date"]):
            best = {"date": day, "group": grp, "payer": x.get("payer"), "codes": said}
    return best


def answer_naming_other_payer(fx: dict) -> dict | None:
    """The same payer's later answer that said another payer pays first (later_other_payer_answer), when the item's own
    answer did not already say so: the answer the words name, else None."""
    return None if _own_says_other_payer(fx) else later_other_payer_answer(fx)


def _new_claim_item(fx: dict) -> bool:
    """An item #706 (a) reads: a denial the payer answered on a remittance (never an item with rules of its own, nor one
    only EMA shows) whose answer says another payer is the one to bill, or a claim Medicare returned without a decision (MA130), whose
    one remedy is a new claim (as states._resends_837 reads the claim files)."""
    f = fx["item"]
    return (f.get("category") in ("denial", "bundling") and f.get("signal") not in S.OWN_RULES + S.EMA_ONLY
            and bool(f.get("payment_date")) and (S.unprocessable(f) or _says_other_payer(fx)))


def _is_the_payer(group: Any, f: dict) -> bool:
    """A payer group EMA names that is the item's own payer: the same company (same_company), or traditional Medicare
    beside traditional Medicare. EMA's own name for Medicare falls in another of Medicare's groups than the 835's
    contractor (Medicare (other) beside Medicare KY (CGS J15)): both are Medicare. A Medicare Advantage plan is never
    traditional Medicare."""
    own = f.get("payer_group")
    if not group or not own:
        return False
    if same_company(group, own):
        return True
    from .codes import normalize_payer
    return {normalize_payer(group)[1], f.get("payer_kind") or normalize_payer(own)[1]} == {"medicare"}


def _another_contractor(group: Any, f: dict) -> bool:
    """Another of traditional Medicare's contractors than the one that answered, both known by name: each takes only its own claims (by where
    the service was done; Railroad Medicare those of railroad retirees), so a claim to it is a claim to another payer. EMA's plain "Medicare"
    names no contractor and stays the one that answered. Once a biller had made the claim Medicare KY said was Railroad Medicare's, the page
    still said that none was on file and asked for it again (29 Dec 2026, found by playing every step through before the new reports came)."""
    from .codes import normalize_payer, shared_group
    own = f.get("payer_group")
    return (normalize_payer(group)[1] == (f.get("payer_kind") or normalize_payer(own)[1]) == "medicare" and not shared_group(group)
            and not shared_group(own) and not S._same_payer(group, own))


def _not_the_denier(group: Any, f: dict) -> bool:
    """A payer group EMA names that is not the payer that denied (_is_the_payer): a new claim to Medicare after Medicare's
    denial is no claim to another payer, unless it goes to another contractor by name (_another_contractor). A row that names
    no payer is none either."""
    return bool(group) and bool(f.get("payer_group")) and (not _is_the_payer(group, f) or _another_contractor(group, f))


def only_returned(fx: dict) -> bool:
    """Medicare returned the claim without a decision, and no answer of its own says another payer pays first: a new claim to another insurer
    is the remedy all the same, but no page may say that Medicare sent it there."""
    return S.unprocessable(fx["item"]) and not _says_other_payer(fx)


def _new_claim_rows(fx: dict, rows: list[dict]) -> list[dict]:
    """The A/R rows of a new claim for the item's service to another payer as the one that pays first: the item's bill
    under a later submission than the claim the denial answered (EMA's new claim, never the denied claim itself), the
    service's date and code, an insurance line on the Primary coverage, naming a payer that is not the denying payer. A
    row without the payer EMA names is none: nothing shows where the claim went. A row on the Secondary coverage is the
    second payer's claim (P3's second_pending_in_ema), never this."""
    f = fx["item"]
    pcn = f.get("patient_control_number")
    bill = S.bill_of(pcn)
    keys = _keys(f)
    if not bill or not keys:
        return []
    out = []
    for a in rows:
        cid = a.get("claim_id")
        if (cid and S.bill_of(cid) == bill and S.submission_no(cid) > S.submission_no(pcn)
                and (str(a.get("svc") or "")[:10], a.get("cpt")) in keys and str(a.get("party") or "").lower().startswith("insur")
                and str(a.get("coverage") or "").lower().startswith("primary") and _not_the_denier(a.get("ar_payer_group"), f)):
            out.append(a)
    return out


def _new_claims_after(fx: dict) -> list[dict]:
    """_new_claim_rows of the item's A/R rows pulled on or after the denial's payment date, whose claim no A/R before that
    day showed (first seen on or after it): a claim made in answer to the denial, never one already out before it."""
    f = fx["item"]
    pay_day = str(f.get("payment_date") or "")[:10]
    return [a for a in _new_claim_rows(fx, fx.get("ar") or []) if str(a.get("as_of") or "")[:10] >= pay_day
            and str(a.get("hist_first_seen") or a.get("as_of") or "")[:10] >= pay_day]


def _new_claim_work(fx: dict, rows: list[dict]) -> dict:
    """The work a new claim's A/R rows show (all on one claim to one payer): dated by the first A/R that showed the claim,
    which is unknown ('first_report') when that was the very first A/R on file. other_payer: its payer's own limit for
    the claim closes it too (other_payer_window)."""
    a = rows[0]
    to = a.get("ar_payer_group")
    seen = min(str(x.get("hist_first_seen") or x.get("as_of") or "")[:10] for x in rows) or str(a.get("as_of") or "")[:10]
    first_ar = str((fx.get("ctx") or {}).get("first_ar") or "")[:10]
    unknown = bool(first_ar) and seen <= first_ar
    return {"date": seen, "kind": "new_claim", "source": "ar", "dated_by": "first_report" if unknown else "first_seen",
            "confirmed": False, "payer_group": to, "other_payer": True,
            "text": f"EMA's A/R shows the service on a new claim to {to}" + (
                f", already on the first A/R ({_day(seen)}): its own date is unknown" if unknown else f", first on the A/R of {_day(seen)}")}


def new_claim_work(fx: dict) -> list[dict]:
    """#706 (a): the work rows of the new claims to another payer EMA's A/R shows for an item whose answer says the claim
    is another payer's (_new_claims_after), one per claim, whatever the claim's status since: a person made the claim, so
    the A/R that first showed it gives the item a day of work (states._work_rows, states.work_days; none when it was
    already on the very first A/R). Kind 'new_claim', which holds no item by itself (states.WORK_KINDS leaves it out):
    new_claim_pending_in_ema decides what it holds."""
    if not _new_claim_item(fx):
        return []
    by_claim: dict = {}
    for a in _new_claims_after(fx):
        by_claim.setdefault(a.get("claim_id"), []).append(a)
    return [_new_claim_work(fx, rows) for _cid, rows in sorted(by_claim.items(), key=lambda kv: str(kv[0]))]


def _claim_order(a: dict) -> tuple:
    """A new claim's place among the bill's claims: its submission, then its id (the newest is the largest)."""
    return S.submission_no(a.get("claim_id")), str(a.get("claim_id"))


def _pending_whole(f: dict, pending: list[dict]) -> list[dict]:
    """The review of 7 Dec 2026 (K706-2): the Payment Pending rows that hold the item on one payer, the payer of the
    newest claim among them. A line item is one service under its codes: every row of that claim holds it. A claim-level
    item (no line of its own: its services from evidence.unpaid) is held only when each of its services is pending on a
    claim to that payer (the rows of the newest such claim for each service); one service on a new claim says nothing of
    the others. [] when nothing holds the item."""
    if not pending:
        return []
    top = max(pending, key=_claim_order)
    if f.get("line_key"):
        return [a for a in pending if a.get("claim_id") == top.get("claim_id")]
    to = top.get("ar_payer_group")
    theirs = [a for a in pending if same_company(a.get("ar_payer_group"), to)]
    best: dict = {}
    for a in theirs:
        k = (str(a.get("svc") or "")[:10], a.get("cpt"))
        best[k] = max(best.get(k, _claim_order(a)), _claim_order(a))
    if not _keys(f) <= set(best):
        return []
    return [a for a in theirs if _claim_order(a) == best[(str(a.get("svc") or "")[:10], a.get("cpt"))]]


def new_claim_pending_in_ema(fx: dict, work_ev: list, today: str, put, lost=None, deadline: str | None = None) -> dict | None:
    """#706 (a), the judge's reads of 5 Dec 2026: a denial whose answer says another payer is the one to bill (CO-109, the
    coordination-of-benefits 22: _says_other_payer), answered by a new claim of the bill for the same service to another
    payer as the one that pays first, which EMA's newest A/R, pulled on or after the denial's payment date, shows Payment
    Pending with a balance, and nothing from that payer since: the denial's work is on file. It waits on that payer from
    the first A/R that showed the claim, for that payer's usual answer time (a claim's week added; a later follow-up date
    a person set in EMA wins), then it is a follow-up with that payer (work now, follow_up_due), never an appeal to the
    payer that denied it. The claim on EMA's A/R is work nobody can confirm, so the follow-up falls due at least two weeks
    before the item's deadline (states.margin_cap, as _follow's: the review of 7 Dec 2026, K706-1). A claim-level item
    waits only when each of its services is pending on a claim to that payer (_pending_whole, K706-2). A newer A/R that
    shows the claim denied, rejected or invalid after it was Payment Pending is work now (new_claim_denied_in_ema). None
    when the A/R shows no such claim, when the claim was never Payment Pending, when a claim-level item has a service no
    such claim holds pending, or when the newest A/R no longer lists it: the usual rules decide, as before (the history
    of a line that left the A/R keeps no payer, so a claim gone from it is never known to be the new payer's). The mirror
    of P3 (second_pending_in_ema) for the claim to the payer that pays first.
    lost(work row): the day every window closed and its words once today is past it (states._past_every_window: the item's
    windows and the new payer's own limit for the claim), else None. The follow-up and the denied claim are then lost to
    the deadline (work_unanswered_expired)."""
    from .ema_reports import status_class
    f = fx["item"]
    if not _new_claim_item(fx):
        return None
    rows = _new_claims_after(fx)
    if not rows:
        return None
    pay_day = str(f["payment_date"])[:10]
    newest = max(str(a.get("as_of") or "") for a in rows)
    now = [a for a in rows if str(a.get("as_of") or "") == newest]
    pending = [a for a in now if a.get("status_class") == "pending" and int(a.get("balance") or 0) > 0]
    held = _pending_whole(f, pending)
    pick = held or [a for a in now if status_class(a.get("hist_first_status")) == "pending"
                    and a.get("status_class") in ("rejected", "denied", "not_sent")]
    if not pick:
        # never Payment Pending (paid, or denied from the start), or a claim-level item with a service still denied or on
        # no new claim: the usual rules decide
        return None
    # the newest claim of them, and every row of it (a duplicate row of the line counts once)
    cid = max((a.get("claim_id") for a in pick), key=lambda c: (S.submission_no(c), str(c)))
    mine = [a for a in pick if a.get("claim_id") == cid]
    to = mine[0].get("ar_payer_group")
    if S._payer_answers_after(fx, pay_day, [to], only=True):
        return None             # the new payer answered: its answer decides, as before
    denier = S.payer_words(f)
    said = S._carcs_text(fx)
    later = answer_naming_other_payer(fx)
    # who said another payer is the one to bill: the denial's own answer, or the same payer's later one (another Medicare
    # contractor's answer of the claim sent again), named with its reasons, never the first answer's as if they had said so
    named = (f"{S.answer_words(later)} answered on {_day(later['date'])} that another payer pays first ({', '.join(later['codes'])})" if later
             else f"{denier} returned the claim without deciding it ({said})" if only_returned(fx)
             else f"{denier} said another payer is the one to bill ({said})")
    notes = [e for e in work_ev if e.get("kind") == "note"]
    read = "; EMA also has a billing note on this line: read it then" if notes else ""
    work = _new_claim_work(fx, mine)
    seen = work["date"]
    owed = sum(int(a.get("balance") or 0) for a in {(a.get("item_key"), a.get("cpt"), a.get("svc")): a for a in held or mine}.values())

    def done(state: str, rule: str, text: str, rows_: list, follow: str | None = None) -> dict:
        shut = lost(work) if lost is not None and state == "work_now" else None
        if shut:
            what = f"work {_poss(to)} denial of the new claim" if rule == "new_claim_denied_in_ema" else f"follow up the new claim to {to}"
            first = (f"already on the first A/R ({_day(work['date'])})" if work["dated_by"] == "first_report" else
                     f"first on the A/R of {_day(work['date'])}")
            res = put("expired", "work_unanswered_expired", f"Too late to {what}: the last window closed on {_day(shut[0])}, lost to the "
                      f"deadline; nothing came from {to} on the new claim, {first}", rows_ + [S._window_row(*shut)], follow=follow)
            res["work"], res["appeal_block"] = work, None
            res["closed_on"], res["closed_basis"] = shut
            return res
        res = put(state, rule, text, rows_, follow=follow)
        res["work"] = work
        res["appeal_block"] = "waiting" if state == "waiting" else "call"
        return res
    if not held:
        a = mine[0]
        now_said = a.get("status") or "denied"
        row = dict(work, kind="new_claim_denied", date=newest, text=f"A/R of {_day(newest)}: the new claim to {to} {now_said}, "
                   f"{_usd(a.get('balance') or 0)} open on the Primary coverage; it was Payment Pending before")
        why = f"{denier} returned the first one ({said})" if only_returned(fx) else f"{_poss(denier)} denial ({said})"
        return done("work_now", "new_claim_denied_in_ema", f"The new claim to {to} after {why} came back "
                    f"{now_said}: EMA showed it Payment Pending, and its A/R of {_day(newest)} shows it {now_said}; find out why and "
                    f"work it with {to}{read}", [row] + notes[-1:])
    conn = fx.get("_conn")
    wait = S.response_days(conn, to, "resubmitted") if conn is not None else S.DEFAULT_RESPONSE_DAYS + S.CLAIM_TRANSIT_DAYS
    follow = S._add(seen, wait)
    fus = [e for e in work_ev if e.get("kind") == "follow_up" and str(e.get("follow_up") or "") > str(follow or "")]
    if fus:
        follow = max(str(e["follow_up"]) for e in fus)     # a later follow-up date a person set in EMA
    # the claim on EMA's A/R is work nobody can confirm: due two weeks before the last day at the latest (K706-1), unless
    # that later follow-up date set the day. The last day is the payer's the claim went to: the refusing payer's appeal is no window of it
    from .answer_steps import plan_ends
    ends = plan_ends(f, to)[0]
    unknown = work["dated_by"] == "first_report"
    follow = S.margin_cap(follow, seen, ends if ends and ends >= seen else deadline,
                          max((str(e.get("follow_up") or "") for e in work_ev if e.get("kind") == "follow_up"), default="") or None,
                          filed=True, dated=not unknown)
    # the A/R that first showed the claim, said once: never when it is the newest A/R the words already name
    since = ("" if not unknown and seen == newest[:10] else
             ("already on the first A/R" if unknown else "first on the A/R") + f" of {_day(seen)}")
    on = "new claims" if len({a.get("claim_id") for a in held}) > 1 else "a new claim"
    row = dict(work, kind="new_claim_pending", text=f"A/R of {_day(newest)}: {_usd(owed)} on {on} to {to} (Primary coverage), "
               "Payment Pending" + (f"; {since}" if since else ""))
    rows_ = [row] + notes[-1:] + fus[-1:]
    # short words: a basis is cut at 300 characters (states._decide's put); the row above and the next step say since when
    if follow and follow >= today:
        return done("waiting", "new_claim_pending_in_ema", f"Sent to {to}: {named}; "
                    f"EMA's A/R of {_day(newest)} shows a new claim to {to}, Payment Pending; waiting for its answer until "
                    f"{_day(follow)}{read}", rows_, follow)
    got = done("work_now", "follow_up_due", f"Nothing came from {to}: EMA shows the new claim to {to} Payment Pending since the "
               + (f"first A/R ({_day(seen)})" if unknown else f"A/R of {_day(seen)}") + f", and nothing came by {_day(follow)}; ask "
               f"{to} about the claim{read}", rows_, follow)
    return S.silence.mark(got, "follow_up_due", follow, f"a new claim went to {to} (Payment Pending in EMA since {_day(seen)})")


# a new claim's status classes (ema_reports.status_class) that carry the payer's answer, to work
ANSWERED_CLASSES = ("denied", "rejected", "answered", "paid", "settled", "gave_up")


def new_claim_words(fx: dict) -> str | None:
    """The review of 7 Dec 2026 (K706-3): the new claim to another payer that gives the item a day of work
    (new_claim_work), in words for an item no rule holds (an open item's basis, states._open_basis, and its story): the
    claim's payer and its status on EMA's newest A/R, then what it asks for. The claim named is the newest one with an
    answer to work or nothing open on it, else the newest. A claim with the payer's answer: work its answer. A claim
    Payment Pending: the services of a claim-level item that no pending claim to that payer holds, or the payer's answer
    on file. Never 'nobody has worked it'. None when EMA's A/R shows no such claim."""
    if not _new_claim_item(fx):
        return None
    rows = _new_claims_after(fx)
    if not rows:
        return None
    f = fx["item"]
    newest = max(str(a.get("as_of") or "") for a in rows)
    now = [a for a in rows if str(a.get("as_of") or "") == newest]
    pending = [a for a in now if a.get("status_class") == "pending" and int(a.get("balance") or 0) > 0]
    a = max([x for x in now if x not in pending] or now, key=_claim_order)
    to = a.get("ar_payer_group")
    head = f"EMA shows a new claim to {to}, {' '.join(str(a.get('status') or '').split()) or 'on its A/R'}"
    if a.get("status_class") in ANSWERED_CLASSES:
        return f"{head}: work its answer"
    if a.get("status_class") != "pending":
        return head
    if int(a.get("balance") or 0) <= 0:
        return f"{head}, $0 open on it"
    held = {(str(x.get("svc") or "")[:10], x.get("cpt")) for x in pending if same_company(x.get("ar_payer_group"), to)}
    left = [] if f.get("line_key") else sorted({c for s_, c in _keys(f) if (s_, c) not in held})
    if left:
        return f"{head}, without {', '.join(left)}"
    answers = S._payer_answers_after(fx, str(f.get("payment_date") or "")[:10], [to], only=True)
    return f"{head}; {to} answered it on {_day(answers[-1]['date'])}: work its answer" if answers else head


# ------------------------------------------------------------------- a takeback being worked with the payer (#706 b)
def takeback_call_pending(fx: dict, today: str, put, lost=None, deadline: str | None = None) -> dict | None:
    """#706 (b), the judge's reads of 5 Dec 2026: a takeback whose line EMA's A/R, pulled on or after the takeback, shows
    Payment Pending with a balance, under a billing note the note reader read as a call or portal check dated on or after
    the takeback (its own date, else the A/R that first showed it, as every billing note is dated: states.note_when;
    never a note already on the very first A/R, whose date is unknown), and nothing from the payer since the call: the
    takeback's work is on file. It waits on the payer from the call for the time the note allows, else a call's usual
    answer time (a later follow-up date a person set in EMA wins), then it is a follow-up with the payer (work now,
    follow_up_due). The note is work nobody can confirm, so the follow-up falls due at least two weeks before the item's
    deadline (states.margin_cap, as _follow's: the review of 7 Dec 2026, K706-1). Only the line's rows on the claim of
    the payer that took the money back (the payer EMA names on the row, where it names one; EMA's own name for Medicare
    beside the 835's Medicare contractor is that payer: _is_the_payer, K706-4). None otherwise: the takeback's usual rules
    decide, as before.
    lost(work row): the day every window closed and its words once today is past it (states._past_every_window), else
    None: the follow-up is then lost to the deadline (work_unanswered_expired)."""
    f = fx["item"]
    tb = S._ev(f).get("taken_back")
    if f.get("signal") != "TAKEBACK" or not isinstance(tb, dict) or not tb.get("date"):
        return None
    took = str(tb["date"])[:10]
    grp = f.get("payer_group")
    keys = _keys(f)
    first_ar = str((fx.get("ctx") or {}).get("first_ar") or "")[:10] or None
    line, calls = [], []
    for a in fx.get("ar") or []:
        named = a.get("ar_payer_group") if "ar_payer_group" in a else None
        if (not str(a.get("party") or "").lower().startswith("insur") or (keys and (str(a.get("svc") or "")[:10], a.get("cpt")) not in keys)
                or str(a.get("as_of") or "")[:10] < took or (named is not None and not _is_the_payer(named, f))):
            continue
        line.append(a)
        if not a.get("has_note") or "call" not in str(a.get("note_kind") or "").split(","):
            continue
        when, by = S.note_when(a, first_ar)
        when = str(when or "")[:10]
        if by != "first_report" and when and when >= took:
            calls.append((a, when, by))
    calls = [c for c in calls if c[0].get("status_class") == "pending" and int(c[0].get("balance") or 0) > 0]
    if not calls:
        return None
    a, when, by = max(calls, key=lambda c: (c[1], str(c[0].get("as_of") or "")))
    # the payer's answer since the call (an 835 of the line, or money EMA posted from it): its answer decides. EMA's
    # posting of the takeback itself is no answer
    if [x for x in S._payer_answers_after(fx, when) if x["source"] == "835" or (x.get("paid") or 0) > 0]:
        return None
    conn = fx.get("_conn")
    wait = int(a.get("note_wait") or 0) or (S.response_days(conn, grp, "call") if conn is not None
                                            else max(S.DEFAULT_RESPONSE_DAYS, S.CALL_WAIT_DAYS))
    follow = S._add(when, wait)
    fus = sorted(str(x.get("follow_up"))[:10] for x in line if x.get("follow_up"))
    if fus and fus[-1] > str(follow or ""):
        follow = fus[-1]        # a later follow-up date a person set in EMA
    # the note is work nobody can confirm: due two weeks before the deadline at the latest (K706-1), unless that later
    # follow-up date set the day
    follow = S.margin_cap(follow, when, deadline, fus[-1] if fus else None, dated=True)
    dated = (f"dated {_day(when)} in the note" if by == "note_date" else f"first on the A/R of {_day(when)}")
    work = {"date": when, "kind": "call", "source": "ar", "dated_by": by, "confirmed": False, "payer_group": grp,
            "wait_days": a.get("note_wait"), "text": f"A/R billing note about the call or portal check, {dated}"}
    cents = int(tb.get("cents") or 0)
    rows_ = [{"source": "835", "kind": "takeback", "date": took, "text": f"{grp or 'The payer'} took back {_usd(cents)} on {_day(took)}"},
             dict(work, text=f"A/R of {_day(a.get('as_of'))}: {_usd(a.get('balance') or 0)} open on the line, Payment Pending; a billing "
                             f"note about a call or portal check, {dated}")]
    # short words: a basis is cut at 300 characters (states._decide's put), and payer names can be long
    call = (f"a call or portal check about its takeback of {_day(took)} ({dated}), the line Payment Pending on EMA's A/R of "
            f"{_day(a.get('as_of'))}")
    who = grp or "the payer"
    if follow and follow >= today:
        res = put("waiting", "takeback_call_pending", f"Being worked with {who}: {call}; waiting for its answer until {_day(follow)}",
                  rows_, follow=follow)
        res["work"], res["appeal_block"] = work, "waiting"
        return res
    shut = lost(work) if lost is not None else None
    if shut:
        res = put("expired", "work_unanswered_expired", f"Too late to follow up the takeback with {who}: the last window closed on "
                  f"{_day(shut[0])}, lost to the deadline; the call or portal check about it ({dated}) had no answer",
                  rows_ + [S._window_row(*shut)], follow=follow)
        res["work"], res["appeal_block"] = work, None
        res["closed_on"], res["closed_basis"] = shut
        return res
    res = put("work_now", "follow_up_due", f"Nothing came from {who} by {_day(follow)}: {call}; ask {who} where the takeback stands",
              rows_, follow=follow)
    S.silence.mark(res, "follow_up_due", follow, call, S.silence.CHECK)
    res["work"], res["appeal_block"] = work, "call"
    return res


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
    know, by its kind or with 'earliest': a guess never makes a claim a loss). Where nobody has confirmed the rule, the day is a year
    from the service, the longest limit in common use (usual_limit)."""
    f = fx["item"]
    from .codes import filing_rule, normalize_payer, own_filing_rule, second_claim_window, unconfirmed_until
    from .usual_limit import BASIS
    kind = normalize_payer(to)[1]
    rule = filing_rule(to, kind)
    safe, last, _how = second_claim_window(rule, str(f.get("service_date") or "")[:10] or None,
                                           str(f.get("payment_date") or "")[:10] or None, f.get("payer_group"))
    end, guess = max((x for x in (safe, last) if x), default=None), unconfirmed_until(str(f.get("service_date") or "")[:10], rule)
    if guess and guess > (end or ""):
        return guess, BASIS, False
    return end, rule.get("label") or f"{whose(to)} filing limit", bool(own_filing_rule(to, kind)) and not rule.get("earliest")


# ---------------------------------------------------------------------------------- fees the payer stopped taking
FEE_QUIET_DAYS = 60


def fees_stopped(fx: dict, today: str, put) -> dict | None:
    """K7: a payer's vendor fees are done when its payments of the FEE_QUIET_DAYS before the run carried no fee (the
    practice's opt-out to standard EFT took hold): the payer has paid since its newest fee, and that fee is that old."""
    f = fx["item"]
    conn = fx.get("_conn")
    payer = f.get("payer_name")
    if conn is None or not payer:
        return None
    ctx = fx.get("ctx")
    seen = ctx.setdefault("vendor_fees", {}) if ctx is not None else {}     # {payer: its newest fee and its payments since}, once a run
    if payer not in seen:
        if not S._table(conn, "plb") or not S._table(conn, "transactions"):
            return None
        try:
            newest = conn.execute("""SELECT MAX(payment_date) FROM plb WHERE payer_name=? AND COALESCE(amount_cents, 0) > 0
                                     AND (reason_code='AH' OR (reason_code IN ('CS','72','J1') AND UPPER(COALESCE(reference,'')) LIKE '%FEE%'))""",
                                  (payer,)).fetchone()[0]
            paid = tuple(conn.execute("""SELECT COUNT(*), MAX(payment_date) FROM transactions WHERE payer_name=? AND payment_date > ?
                                         AND COALESCE(superseded, 0) = 0""", (payer, newest)).fetchone()) if newest else None
        except sqlite3.Error as exc:
            from . import runlog
            runlog.caught(exc, "settled:fees", level="warning")      # a read: the fee item stays as it was
            return None
        seen[payer] = (newest, paid)
    newest, paid = seen[payer]
    if not newest:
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


def _recode_of(fx: dict, code: str, svc: str) -> dict | None:
    """One service's recode (G): the newest later bill of the date (a corrected claim, or a bill to the item's own company
    under any claim id of the bill, sent after the payer first answered the code) that left the code off and billed a code
    of its family no claim had carried beside it, which that payer paid on an 835 dated on or after the send, and that no
    send after it billed the old code again (the practice wants the old code paid: work again). The payer's reversal of
    that payment leaves nothing standing: no recode. {'send', 'on_day', 'new', 'paid'} or None."""
    f = fx["item"]
    mine = f.get("payer_group")
    fam = code_family(code)
    beside = _beside(fx, code, svc)
    sends = [s for s in fx.get("s837") or [] if s.get("freq") != "8"]
    # the payer's first answer of the code: a recode answers it, whenever the payer's own reprocessing came
    first = min((str(x["date"])[:10] for x in fx["r835"]["rows"] if x.get("date") and str(x.get("svc") or "")[:10] == svc
                 and code in (x.get("code"), x.get("ocode"))), default=str(f.get("payment_date") or "")[:10])

    def ours(s: dict) -> bool:
        return s.get("freq") == "7" or same_company(S._837_payer(s)[0], mine)

    for s in sorted(sends, key=lambda s: s["date"], reverse=True):
        if s["date"] <= first or not ours(s):
            continue
        on_day = {b for a, b in s["services"] if str(a)[:10] == svc}
        if not on_day or code in on_day:
            continue
        new = sorted(c for c in on_day if c != code and c not in beside and code_family(c) == fam)
        if not new:
            continue
        grp = S._837_payer(s)[0]
        paid = [x for x in S.still_paid(fx, fx["r835"]["rows"] + list(fx["r835"].get("day_rows") or [])) if x.get("line_key") and x.get("code") in new
                and str(x.get("svc") or "")[:10] == svc and (x.get("paid") or 0) > 0 and (x.get("date") or "") >= s["date"]
                and (same_company(S.row_group(x)[0], grp) or same_company(S.row_group(x)[0], mine))]
        if not paid:
            continue
        if any(t["date"] > s["date"] and ours(t) and code in {b for a, b in t["services"] if str(a)[:10] == svc} for t in sends):
            return None         # the old code billed again since the recode: worked as that send's work
        return {"send": s, "on_day": on_day, "new": new, "paid": max(paid, key=lambda r: r.get("date") or "")}
    return None


def _recode_rows(code: str, g: dict) -> list[dict]:
    s, x = g["send"], g["paid"]
    return [{"source": "837", "kind": "rebill", "date": s["date"], "text": f"837 of {_day(s['date'])}: {', '.join(sorted(g['on_day']))} on this date, no {code}"},
            {"source": "835", "kind": "proof", "date": x.get("date"), "text": f"{x.get('code')} paid {_usd(x.get('paid'))} on {_day(x.get('date'))}"}]


def recoded_on_837(fx: dict, put) -> dict | None:
    """G: the practice's own later bill of the date (its corrected claim, or a bill to the item's own company under any
    claim id of the bill, sent after the payer first answered the item's code) left that code off and billed a code of
    its family that no claim had carried beside it, which that payer paid: the line was billed again under that code.
    Done, with the 837 and the payment as proof. The new bill may go out before the item's own answer (the payer's
    reprocessing that took the old code to $0). A bill to another company is that payer's claim (a second payer, a
    covering plan), and a code billed beside the item's is another service of the visit: never a recode. A whole-claim
    denial carries its services only in its evidence ('unpaid'): each is checked so (P5 of the sweep), and the item is done
    only when every one was recoded; with only some, it stays to work for the rest, the recoded ones named on it and their
    money off its size (res 'recoded_part', detect._set_states) through settled.recoded_note."""
    f = fx["item"]
    svc, after = str(f.get("service_date") or "")[:10], str(f.get("payment_date") or "")[:10]
    if not svc or not after or f.get("category") not in ("denial", "bundling"):
        return None
    code = f.get("procedure_code")
    if code:
        g = _recode_of(fx, code, svc)
        if not g:
            return None
        x = g["paid"]
        text = (f"The practice billed this date again on {_day(g['send']['date'])} without {code} and with {', '.join(g['new'])}, which "
                f"{S.row_words(x)} paid {_usd(x.get('paid'))} on {_day(x.get('date'))}: the service was billed again under the "
                "new code, so nothing is left on this one")
        return put("done", "recoded", text, _recode_rows(code, g))
    services = claim_services(f)
    if not services:
        return None
    got = [(c, d, _recode_of(fx, c, d)) for c, d in services]
    if not all(g for _c, _d, g in got):
        return None
    x = got[0][2]["paid"]
    each = "; ".join(f"{c} as {', '.join(g['new'])} (837 of {_day(g['send']['date'])}, paid {_usd(g['paid'].get('paid'))} on "
                     f"{_day(g['paid'].get('date'))})" for c, _d, g in got)
    text = (f"Billed again under other codes, which {S.row_words(x)} paid: {each}; nothing is left on this claim's denial")
    return put("done", "recoded", text, [r for c, _d, g in got for r in _recode_rows(c, g)])


def claim_services(f: dict) -> list[tuple]:
    """A whole-claim item's unpaid services, (code, date) in its evidence's order ('unpaid'; the item's date of service
    where a service has none); [] for an item about one line."""
    if f.get("procedure_code") or f.get("line_key"):
        return []
    svc = str(f.get("service_date") or "")[:10]
    out = []
    for p in S._list(S._ev(f).get("unpaid")):
        if isinstance(p, (list, tuple)) and len(p) == 2 and p[0] and str(p[0]) != "*":
            k = (str(p[0]), str(p[1] or svc)[:10])
            if k[1] and k not in out:
                out.append(k)
    return out


def recoded_note(fx: dict) -> dict | None:
    """P5: a whole-claim denial some of whose unpaid services (not all) were billed again under another code that the
    payer paid: the words that name them, their proof rows, and the money they took off the item (the claim's own rate
    for each, its evidence's 'rate_expected'; 0 where none is kept). None when no service, or every one, was so recoded
    (recoded_on_837 decides that)."""
    f = fx["item"]
    if f.get("category") not in ("denial", "bundling") or not f.get("payment_date"):
        return None
    services = claim_services(f)
    if len(services) < 2:
        return None
    got = [(c, d, _recode_of(fx, c, d)) for c, d in services]
    done = [(c, d, g) for c, d, g in got if g]
    if not done or len(done) == len(got):
        return None
    rates = S._ev(f).get("rate_expected") or {}
    cents = sum(int(rates.get(f"{c} {d}") or 0) for c, d, _g in done if isinstance(rates, dict))
    text = ("Billed again under another code and paid, so no longer owed here: "
            + "; ".join(f"{c} as {', '.join(g['new'])} ({_usd(g['paid'].get('paid'))} on {_day(g['paid'].get('date'))})" for c, _d, g in done))
    return {"text": text, "rows": [r for c, _d, g in done for r in _recode_rows(c, g)], "cents": cents,
            "codes": [c for c, _d, _g in done]}


# ---------------------------------------------------------------------- the owner's report of staff write-offs
def staff_figure(conn: sqlite3.Connection, today: str) -> dict:
    """The items a person settled by a write-off in EMA (STAFF_RULES: written off by staff, the patient's share taken off,
    a charge removed with no new bill) or decided in EMA's billing note (DECIDED_RULES: no appeal, a write-off), by payer
    group and reason, with the part still inside its window (recoverable) and the part already lost. Rule 2: a person
    decided each one, so none is 'given up without a decision'."""
    cols = set(S._cols(conn, "findings")) if S._table(conn, "findings") else set()
    if not {"state_rule", "work_state", "closes_on"} <= cols:
        return {"items": 0, "cents": 0, "recoverable_cents": 0, "lost_cents": 0, "rows": []}
    by: dict[tuple, dict] = {}
    tot = {"items": 0, "cents": 0, "recoverable_cents": 0, "lost_cents": 0}
    q = f"""SELECT payer_group, carc, state_rule, COALESCE(shortfall_cents, 0), COALESCE(closes_on, '')
            FROM findings WHERE COALESCE(stale, 0) = 0 AND {staff_sql()}
              AND status NOT IN ('dismissed', 'lost', 'resolved')"""
    for grp, carc, rule, cents, closes in conn.execute(q):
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
