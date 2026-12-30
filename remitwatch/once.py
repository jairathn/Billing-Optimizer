"""Each dollar listed once (the owner, 1 and 2 Dec 2026: "leave items saying they need to be worked only if they actually
need to be worked"; "nothing leaves the lists in secret"). Rules only; every decision carries its proof.

The review of 1,200 Work now items found the same money listed as work it was not, or listed twice:

- A takeback that is part of a correction (wave 1 K10, wave 2a C12). A payer that pays a claim again (a corrected or
  replacement claim, its own reprocessing under another code) takes the first payment back. Before a takeback is work,
  every processing of its service by that payer is netted (payments, reversals, recoupments): the service is the code
  taken back, the code it was billed as, and the code that replaced it when the payer reversed and replaced the same
  claim (replaced_by: 14301 answered again as 14021). Never the day: another code's payment on the same bill and day (a
  split claim's other payer claim number, a reprocessing that paid something else) is no payment of it. When the
  service still nets at least the payer's newest full payment of it, the takeback returned a duplicate (correction_net,
  its proof on the item's evidence as 'netted', decided done by takeback_settled). Where the 835s on file net short but
  EMA's postings of the service show the takebacks posted and the newest full payment still held with nothing open,
  EMA's books are the proof, and the difference between them is named on the item (never dropped).
- A second payer's share taken back after the first payer's final answer left nothing on the patient (C12): the second
  payer owed nothing, so the takeback was correct (second_share_correct).
- One piece of work under two signals (wave 2a C10, F): a NO_ANSWER beside the payer's own denial of the service, a
  TAKEBACK beside the denial of its reprocessing or beside the credit its posted takeback made, a denial beside the
  credit balance on its line. One item carries it; the other waits under it, named, worth $0 in the totals, and is
  decided on its own again once the item carrying it leaves the lists (listed_once). A person's status on either item
  is never overwritten. A denial the credit holds only part of stays listed, worth the services outside the credit
  (C-1, and C1-2 of the review of 7 Dec 2026).
- A credit balance sized from the payers' 835s, not from EMA's postings alone (wave 2a C03): where every insurer dollar
  EMA holds on the claim is on an 835, each payer's processings are netted against its newest answer (a payment it made
  twice and never took back is its overpayment), the patient's payments against the share the 835s left on them, and
  what is left of EMA's credit is a posting EMA made that nobody is owed (credit_by_835, credit_decided).
- The items on one unit of service never claim more than it can still be owed (wave 2a Q): two answers to one EMA line
  (the claim's and its corrected claim's, a denial and a rejection, an unanswered claim and its rejection) are one item,
  the newest answer's; two units of a code each denied once are two (listed_once, its last pass).

detect.py and states.py call these at small, commented hooks.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter, defaultdict
from typing import Any, Iterable

from . import silence
from .refunds import INSURER_ASKS

TOLERANCE_CENTS = 100           # a dollar: rounding between a payer's processings, never a payment of its own
PAYING = ("1", "19", "2", "3")
OPEN_STATUSES = ("open", "in_progress", "appealed")
UNDER_RULE = "listed_under"     # the state rule of an item that waits under the item carrying its money
NETTED_RULE = "takeback_netted"
SECOND_RULE = "second_share_taken_back_correctly"


def _usd(cents: Any) -> str:
    c = int(cents or 0)
    return f"-${abs(c) / 100:,.2f}" if c < 0 else f"${c / 100:,.2f}"


def _ev(item: dict) -> dict:
    raw = item.get("evidence")
    if isinstance(raw, dict):
        return raw
    try:
        out = json.loads(raw or "{}")
    except (TypeError, ValueError) as exc:
        from . import runlog
        runlog.caught(exc, "once.evidence", level="warning")
        return {}
    return out if isinstance(out, dict) else {}


# ------------------------------------------------------------------------------------------------ takebacks netted
def _company_of(group: Any, name: Any = None) -> str:
    """The payer company a payment belongs to, as the posting ledger joins them (detect._build_ledger's company)."""
    from .detect import LEDGER_COMPANIES, normalize_payer, payer_company
    g = group or (normalize_payer(name)[0] if name else "")
    c = payer_company(g)
    return LEDGER_COMPANIES.get(c, c)


def company_shown(name: Any) -> str:
    """_company_of for a payer as an item shows it (payer_label): a payer group's label, or a carrier's own name. A label is never
    read as a payer's name: 'Medicare KY (CGS J15)' would be the company 'Medicare (other)', and a supplement group's label
    Medicare itself."""
    from .codes import PAYER_RULES
    return _company_of(name) if str(name or "") in {g for _rx, g, _k in PAYER_RULES} else _company_of(None, name)


def _bill_lines(det) -> dict:
    """The run's 835 lines by bill, built once per run (only when a takeback needs them)."""
    idx = det.__dict__.get("_once_bill_lines")
    if idx is None:
        from .detect import bill_of
        idx = defaultdict(list)
        for l in det.lines:
            idx[bill_of(l.get("patient_control_number"))].append(l)
        det._once_bill_lines = idx
    return idx


def _when(l: dict) -> str:
    return str(l.get("payment_date") or l.get("txn_payment_date") or "")


def _day(l: dict) -> str:
    return str(l.get("service_date") or "")[:10]


def _codes(l: dict) -> set[str]:
    """A line's codes: the code paid and the code it was billed as (the payer's own recode, SVC06)."""
    return {str(c) for c in (l.get("procedure_code"), l.get("original_procedure_code")) if c}


def _second_plans(det, l: dict) -> bool:
    """Whether a line is the answer of the patient's second plan with an insurer that also holds the first one (detect._second_plan). The two plans
    are two payers: what one paid is no payment of the other's (30 Dec 2026: a share the second plan had taken back read as a duplicate returned, because
    the first plan's payment stood)."""
    of = getattr(det, "_second_plan", None)
    return bool(of and of(l.get("line_key")))


def _by_day(det, lines: Iterable[dict]) -> tuple[dict, dict]:
    """What the remittances of each day paid on these lines, and what they took back of them: ({day: cents}, {day: cents})."""
    lines = list(lines)
    keys, took, paid = {l["line_key"] for l in lines}, defaultdict(int), defaultdict(int)
    for p, day, cents, _entry in (*(getattr(det, "plb_took", None) or ()), *(getattr(det, "rev_took", None) or ())):
        if p["line_key"] in keys:
            took[str(day or "")[:10]] += int(cents or 0)
    for l in lines:
        paid[_when(l)[:10]] += int(l["paid_cents"] or 0)
    return paid, took


def _claim_numbers(det, keys: Iterable[Any]) -> dict:
    """{835 claim key: the payer's claim number (CLP07)} of the claims named, read once per run: the run's lines do not
    carry it."""
    cache = det.__dict__.setdefault("_once_claim_numbers", {})
    need = sorted({str(k) for k in keys if k and k not in cache})
    for i in range(0, len(need), 500):
        part = need[i:i + 500]
        try:
            for ck, icn in det.conn.execute(f"SELECT claim_key, payer_claim_control_number FROM claims "
                                            f"WHERE claim_key IN ({','.join('?' * len(part))})", part):
                cache[ck] = str(icn or "").strip()
        except sqlite3.Error as exc:
            from . import runlog
            runlog.caught(exc, "once.claim_numbers", level="warning")
        for k in part:
            cache.setdefault(k, "")
    return cache


def replaced_by(det, rows: list, p: dict, comp: str) -> set[str]:
    """K10: the code that replaced the code of the payment `p` taken back, when the same claim was answered again with it
    recoded. The replacement is a processing of the same claim id by the same payer company that paid on the day of service
    and either came with the payer's reversal of that claim (in the reversal's remittance, or under the reversed claim's or
    the reversal's payer claim number on or after it; the reversal is a status-22 processing of the claim id on or after
    it that reverses the taken line, its code at the negative of its payment, or carries its payer claim number: a payer
    may reverse under a new number), or answered the claim again as a whole after it (a corrected claim: it carries every
    other code the first answer had that day, and the first answer had one). Against the first answer's codes of the day,
    exactly the taken-back line's code is gone and exactly one code is new (14301 answered again as 14021: a recode).
    Empty otherwise: a split claim's other payer claim number (no reversal joins them, and a split answer carries none of
    the other's codes), a replacement that dropped or denied the code (nothing new, or the code still on it), two codes
    gone or two new (which replaced which is unknown)."""
    day, mine_key, pcn = _day(p), p.get("claim_key"), p.get("patient_control_number")
    mine = [l for l in rows if l.get("claim_key") == mine_key and _day(l) == day]
    if not day or not mine or not pcn:
        return set()
    numbers = _claim_numbers(det, {l.get("claim_key") for l in rows if l.get("patient_control_number") == pcn})
    icn, since = numbers.get(mine_key) or "", max(_when(l) for l in mine)
    code, cents = str(p.get("procedure_code") or ""), int(p.get("paid_cents") or 0)
    by_claim: dict[str, list] = defaultdict(list)
    for l in rows:
        if l.get("patient_control_number") == pcn and l.get("claim_key") != mine_key:
            by_claim[l["claim_key"]].append(l)
    revs = []
    for ck, ls in by_claim.items():
        at = max(_when(l) for l in ls)
        if ls[0].get("claim_status_code") == "22" and at >= since and (
                (icn and numbers.get(ck) == icn)
                or any(str(l.get("procedure_code") or "") == code and cents > 0 and int(l.get("paid_cents") or 0) == -cents for l in ls)):
            revs.append((ls[0].get("transaction_key"), at, numbers.get(ck) or ""))
    had = set().union(*(_codes(l) for l in mine))
    others = had - _codes(p)
    out: set[str] = set()
    for ck, ls in by_claim.items():
        ls = [l for l in ls if _day(l) == day]
        if not ls or ls[0].get("claim_status_code") not in PAYING or not any((l.get("paid_cents") or 0) > 0 for l in ls) \
                or _company_of(ls[0].get("payer_group"), ls[0].get("payer_name")) != comp:
            continue
        tk, at, number = ls[0].get("transaction_key"), max(_when(l) for l in ls), numbers.get(ck) or ""
        now = set().union(*(_codes(l) for l in ls))
        with_reversal = any(tk == t or (number and number in (icn, n) and at >= w) for t, w, n in revs)
        whole_again = bool(others) and others <= now and at > since
        if not (with_reversal or whole_again):
            continue
        gone, new = had - now, now - had
        if gone and gone <= _codes(p) and code in gone and len(new) == 1:
            out |= new
    return out


def correction_net(det, bill: str | None, takes: Iterable[dict], comp: str | None, *, pcn: str | None = None) -> dict | None:
    """K10, netted per service (the independent check of 2 Dec 2026: never per day). `takes`: the paying lines taken back.
    Each one's service is its day and its code, the code it was billed as and the code that replaced it when the payer
    reversed and replaced the same claim (replaced_by). For each service, every processing of it by the payer company on
    the bill: payments (claim status 1, 19, 2, 3) less what the posting ledger took back from them (reversals, PLB
    recoupments: detect.standing), against the payer's newest full payment of it (its newest processing that paid the
    service). The 835s prove a duplicate returned ({'kind': '835', ...}) when what stands across the takeback's own services
    is at least the sum of their newest full payments, each of them still holds a standing payment, every one of them
    short on its own was paid by at least two processings (paid again: a corrected or replacement claim, or the payer's
    own reprocessing), and at least one was (both proofs need that correction on the 835s).
    Pooling only the takeback's own services absorbs how the ledger spread one recoupment over the lines it names; another
    code's payment on the same bill and day is never a payment of the service (a split claim's other payer claim number, a
    reprocessing that paid something else). Else, where EMA's postings of every service's lines (the bill, the day, its
    codes) hold at least its newest full payment from that company with nothing open, and no takeback the 835s show of
    these payments is missing there (_not_taken_back): EMA's books are the proof ({'kind': 'ema', ...}), the difference with the 835s
    named. A takeback nobody posted leaves its payment standing in EMA while the payer has the money (Medicare's J1: the payment
    and what it withheld of it came on one $0 check, and EMA holds the payment). A recoupment naming the bill that
    the ledger could not apply (money taken beyond the payments on file) stops it: the payer took more than this netting
    can see. None otherwise: the takeback is work, or waits under the reprocessing's denial (listed_once). A patient's two plans with
    one company are two payers (_second_plans): each one's payments are netted alone."""
    if not bill or not comp:
        return None
    from .detect import bill_of
    for (name, _by), cents in (getattr(det, "plb_unapplied", None) or {}).items():
        if cents > 0 and bill_of(name) == bill:
            return None
    rows = _bill_lines(det).get(bill, ())
    svcs: list[tuple[str, set, bool]] = []       # (day, codes, by the second plan): one per service taken back
    own: set[tuple] = set()                      # (day, code) of the payments taken back themselves, without what replaced them
    replaced: dict[str, set] = defaultdict(set)
    seen: set = set()
    for p in takes:
        if p.get("line_key") in seen:
            continue
        seen.add(p.get("line_key"))
        day, code = _day(p), str(p.get("procedure_code") or "")
        if not day or not code:
            return None
        new = replaced_by(det, rows, p, comp)
        if new:
            replaced[code] |= new
        codes, second = _codes(p) | new, _second_plans(det, p)
        own |= {(day, c) for c in _codes(p)}
        for i, (d, cs, s) in enumerate(svcs):
            if d == day and s == second and cs & codes:
                svcs[i] = (d, cs | codes, s)
                break
        else:
            svcs.append((day, codes, second))
    if not svcs:
        return None
    standing = getattr(det, "standing", None) or {}
    keys: set = set()
    net = full = paid = 0
    theirs: list[dict] = []                      # the payments taken back, and every other the 835s show of those codes
    each: list[tuple[list, list]] = []           # for each service, those payments and the ones of the company's other plan
    last = ""
    fulls: list[int] = []
    again = short_once = bare = False
    for day, codes, second in svcs:
        both = [l for l in rows if _day(l) == day and _codes(l) & codes and l.get("claim_status_code") in PAYING
                and (l.get("paid_cents") or 0) > 0 and _company_of(l.get("payer_group"), l.get("payer_name")) == comp]
        pays = [l for l in both if _second_plans(det, l) == second and (pcn is None or l.get("patient_control_number") == pcn)]
        each.append((pays, [l for l in both if _second_plans(det, l) != second]))
        procs: dict[str, int] = defaultdict(int)
        when: dict[str, str] = {}
        for l in pays:
            procs[l["claim_key"]] += int(l["paid_cents"] or 0)
            when[l["claim_key"]] = max(when.get(l["claim_key"], ""), _when(l))
        if not procs:
            return None                          # nothing of the service was paid by this company: no correction of it
        k = max(procs, key=lambda c: (when[c], c))
        s_full, s_net = procs[k], sum(int(standing.get(l["line_key"], 0)) for l in pays)
        again = again or len(procs) > 1
        # each service needs a payment of its own still standing: another service's surplus (a payment it got twice) never
        # stands in for a service whose every payment was taken back, and a service paid once and taken back was never paid
        # again (the independent check of 2 Dec 2026)
        bare = bare or not (s_net >= s_full - TOLERANCE_CENTS or s_net > TOLERANCE_CENTS)
        short_once = short_once or (s_net < s_full - TOLERANCE_CENTS and len(procs) < 2)
        keys |= set(procs)
        full, net, paid = full + s_full, net + s_net, paid + sum(procs.values())
        theirs += [l for l in pays if any((day, c) in own for c in _codes(l))]
        fulls.append(s_full)
        last = max(last, when[k])
    out = {"net_cents": net, "full_cents": full, "processings": len(keys), "newest_on": last or None, "paid_cents": paid,
           "days": sorted({d for d, _c, _s in svcs}), "codes": sorted(set().union(*(c for _d, c, _s in svcs))), "services": len(svcs)}
    if replaced:
        out["replaced"] = {c: sorted(r) for c, r in sorted(replaced.items())}
    if full <= 0 or not again:
        return None                              # no service paid twice on the 835s: no correction, whatever EMA holds
    if not short_once and not bare and net >= full - TOLERANCE_CENTS:
        return dict(out, kind="835")
    held = taken = 0
    for (day, codes, _s), s_full, (pays, apart) in zip(svcs, fulls, each):
        ema = _ema_net(det, bill, day, codes, comp, pays, apart)
        if not ema or ema["held_cents"] < s_full - TOLERANCE_CENTS or ema["open_cents"] > 0:
            return None
        held, taken = held + ema["held_cents"], taken + ema["taken_cents"]
    if taken <= 0 or _not_taken_back(det, bill, own, theirs, comp, [l for _pays, apart in each for l in apart]) > TOLERANCE_CENTS:
        return None                              # a takeback EMA has not posted: its books hold money the payer has
    return dict(out, kind="ema", ema_cents=held, ema_taken_cents=taken, gap_cents=held - net)


def _not_taken_back(det, bill: str, own: set, pays: list, comp: str, apart: list) -> int:
    """What EMA's books hold of these payments (`pays`, of the (day of service, code) in `own`) that the payer has taken back, or less than
    zero: what EMA posted from the company under the remittances that paid them or took them back, beyond what those left of them. Compared as
    sums, never by counting takebacks: EMA shows none where it posted a payment and its takeback as one amount, or where a person left both
    out, and one posted under another number is a takeback all the same (the readers of 23 Dec 2026: settled money came back as work).
    Money posted again under the number of a remittance that took it back is no payment: that remittance is on file and withheld it, so a
    person took the takeback's posting off (the read of 29 Dec 2026: a visit paid three times and taken back three times was closed as
    settled on such a posting, about $890 short). Money under a number the 835s do not show for these payments (a paper check) is right as it
    is: only what was taken off there, more than was put on under the same number, is a takeback. What replaced a code that was taken back
    is no part of this: a takeback of it is on an item of its own. Nor is what the company's other plan paid and took back (`apart`)."""
    paid, took = _by_day(det, pays)
    else_paid, else_took = _by_day(det, apart)
    held, other = defaultdict(int), defaultdict(int)
    for svc, code in sorted(own):
        for cents, grp, payer, check, day in det.conn.execute("""
                SELECT COALESCE(y.ins_paid, 0), y.payer_group, y.payer, COALESCE(y.check_no, ''), substr(t.payment_date, 1, 10)
                FROM ema_lines l JOIN ema_line_payments y ON y.link = l.link AND y.svc = l.svc AND y.cpt = l.cpt
                LEFT JOIN ema_checks k ON k.check_no = y.check_no AND k.payer = y.payer
                LEFT JOIN transactions t ON t.transaction_key = COALESCE(y.trace_key, k.trace_key)
                WHERE l.bill = ? AND substr(l.svc, 1, 10) = ? AND l.cpt = ?""", (bill, svc, code)):
            if _company_of(grp, payer) != comp:
                continue
            if day in took or day in paid:
                held[day] += int(cents)
            elif day not in else_took and day not in else_paid:
                other[check] += int(cents)
    return sum(min(0, cents) for cents in other.values()) + sum(held[day] - (paid[day] - took[day]) - (else_paid[day] - else_took[day]) for day in {*took, *paid})


def _ema_net(det, bill: str, day: str, codes: set, comp: str, pays: list, apart: list) -> dict | None:
    """What EMA's postings of one service's lines (the bill, the day of service, the service's codes) hold from one payer
    company: {'held_cents' (its insurer money, every posting netted), 'taken_cents' (its negative postings: the takebacks
    EMA posted), 'open_cents' (the lines' balance)}, or None where EMA has no such line (or no postings table: the
    serverless host reads no Production). Where the company's other plan paid the service too (`apart`, beside this plan's own `pays`), EMA
    shows both under one name: only the postings of the remittances that paid or took back this plan's payments are its own."""
    cs = sorted(codes)
    (paid, took), (else_paid, else_took) = _by_day(det, pays), _by_day(det, apart)
    try:
        rows = det.conn.execute(f"""SELECT link, svc, cpt, COALESCE(balance, 0) FROM ema_lines
                                    WHERE bill = ? AND substr(svc, 1, 10) = ? AND cpt IN ({','.join('?' * len(cs))})""",
                                [bill, day, *cs]).fetchall()
        if not rows:
            return None
        held = taken = 0
        for link, svc, cpt, _bal in rows:
            for cents, grp, payer, on in det.conn.execute("""
                    SELECT COALESCE(y.ins_paid, 0), y.payer_group, y.payer, substr(t.payment_date, 1, 10) FROM ema_line_payments y
                    LEFT JOIN ema_checks k ON k.check_no = y.check_no AND k.payer = y.payer
                    LEFT JOIN transactions t ON t.transaction_key = COALESCE(y.trace_key, k.trace_key)
                    WHERE y.link = ? AND y.svc = ? AND y.cpt = ?""", (link, svc, cpt)):
                if _company_of(grp, payer) != comp or apart and on not in paid and on not in took:
                    continue
                held += int(cents)
                taken += -int(cents) if cents < 0 else 0
    except sqlite3.Error as exc:
        from . import runlog
        runlog.caught(exc, "once.ema_net", level="warning")
        return None
    for on in {*paid, *took} & {*else_paid, *else_took}:          # one check that carried both plans' answers
        held -= else_paid[on] - else_took[on]
    return {"held_cents": held, "taken_cents": taken, "open_cents": sum(int(r[3] or 0) for r in rows)}


def line_netted(det, p: dict) -> dict | None:
    """correction_net for the service of one paying line a takeback took back (detect._taken_back_items)."""
    from .detect import bill_of
    return correction_net(det, bill_of(p.get("patient_control_number")), [p], _company_of(p.get("payer_group"), p.get("payer_name")))


def _person_of(det, claim_key: Any) -> str | None:
    """The strict same-person key of an 835 claim (detect.patient_keys: the member id's core and the name), cached for the
    run. It stays in memory: never written to an item, a log or a manifest."""
    cache = det.__dict__.setdefault("_once_person", {})
    if claim_key not in cache:
        from .detect import patient_keys
        try:
            r = det.conn.execute("SELECT patient_id, patient_last, patient_first FROM claims WHERE claim_key = ?", (claim_key,)).fetchone()
        except sqlite3.Error as exc:
            from . import runlog
            runlog.caught(exc, "once.person_of", level="warning")
            r = None
        cache[claim_key] = patient_keys(*r)[0] if r else None
    return cache[claim_key]


def _service_lines(det) -> dict:
    """The run's 835 lines by (date of service, code), each line under its code and the code it was billed as; built once."""
    idx = det.__dict__.get("_once_service_lines")
    if idx is None:
        idx = defaultdict(list)
        for l in det.lines:
            for c in {l.get("procedure_code"), l.get("original_procedure_code")}:
                if c:
                    idx[(str(l.get("service_date") or "")[:10], str(c))].append(l)
        det._once_service_lines = idx
    return idx


def person_net(det, p: dict) -> dict | None:
    """C12: a takeback of one part of a service (its professional part, its technical part or the whole) netted across the
    same patient's claims of the service on other bills, by the same payer company: a service paid whole on one bill and
    again in its parts on others (a void and its replacement). Where what the service's paying lines still hold after
    every reversal and recoupment is at least one full payment (the newest whole payment, or the newest of each part
    together), the takeback returned a duplicate ({'kind': '835', 'bills': n, ...}, decided done by takeback_settled).
    The same patient means the same member id and name on the claims (detect.patient_keys). None where one bill holds it
    all (correction_net nets that), where a part is on two bills (two units of the service, not a rebill), where a
    recoupment naming one of the bills could not be applied, or where nothing of the service is left standing."""
    from .codes import component_of
    from .detect import bill_of
    day, code = str(p.get("service_date") or "")[:10], str(p.get("procedure_code") or "")
    who = _person_of(det, p.get("claim_key")) if day and code else None
    if not who:
        return None
    comp, second = _company_of(p.get("payer_group"), p.get("payer_name")), _second_plans(det, p)
    mine = [l for l in _service_lines(det).get((day, code), ()) if l.get("claim_status_code") != "22" and _second_plans(det, l) == second
            and _company_of(l.get("payer_group"), l.get("payer_name")) == comp and _person_of(det, l.get("claim_key")) == who]
    parts: dict[str, set] = defaultdict(set)
    for l in mine:
        parts[component_of(l.get("modifiers_list"))].add(bill_of(l.get("patient_control_number")))
    bills = set().union(*parts.values()) if parts else set()
    if len(bills) < 2 or any(len(b) > 1 for b in parts.values()):
        return None
    paying = [l for l in mine if l.get("claim_status_code") in PAYING and (l.get("paid_cents") or 0) > 0]
    if len({l.get("claim_key") for l in paying}) < 2:
        return None
    for (name, _by), cents in (getattr(det, "plb_unapplied", None) or {}).items():
        if cents > 0 and bill_of(name) in bills:
            return None
    newest: dict[str, int] = {}
    for part in ("", "26", "TC"):
        ps = [l for l in paying if component_of(l.get("modifiers_list")) == part]
        if ps:
            newest[part] = int(max(ps, key=lambda l: (_when(l), str(l.get("claim_key"))))["paid_cents"] or 0)
    full = max(newest.get("", 0), newest.get("26", 0) + newest.get("TC", 0))
    standing = getattr(det, "standing", None) or {}
    net = sum(int(standing.get(l["line_key"], 0)) for l in paying)
    if full <= 0 or net < full - TOLERANCE_CENTS:
        return None
    return {"kind": "835", "net_cents": net, "full_cents": full, "processings": len({l.get("claim_key") for l in paying}),
            "paid_cents": sum(int(l.get("paid_cents") or 0) for l in paying), "days": [day], "bills": len(bills),
            "newest_on": max(_when(l) for l in paying) or None}


def wo_netted(det, key: tuple, payer_name: str | None) -> dict | None:
    """correction_net for the services a PLB WO took back (run_aggregate_rules' recoupment listing): the claim id the ledger
    read in its reference (detect.plb_wo_keys). Its services are the paying lines of the processing of that claim id its
    reference names by the payer's claim number (the payer recouping that answer's payment), else the lines the ledger
    applied that recoupment to (detect.plb_took; every recoupment of the claim, where its entries were read as one), by the
    recoupment's payer company, netted against that claim id's lines. None where it names or took nothing (nothing to net)."""
    import re
    from .detect import bill_of
    name = (getattr(det, "plb_wo_keys", None) or {}).get(key)
    if not name:
        return None
    comp, bill, ref = _company_of(None, payer_name), bill_of(name), str(key[1] or "").upper()
    rows = [l for l in _bill_lines(det).get(bill, ()) if l.get("patient_control_number") == name and l.get("claim_status_code") in PAYING
            and (l.get("paid_cents") or 0) > 0 and _company_of(l.get("payer_group"), l.get("payer_name")) == comp]
    numbers = _claim_numbers(det, {l.get("claim_key") for l in rows})
    named = {ck for ck, icn in numbers.items() if icn and re.search(rf"(?<![A-Z0-9]){re.escape(icn.upper())}(?![A-Z0-9])", ref)}
    takes = [l for l in rows if l.get("claim_key") in named] or \
        [p for p, _day, _cents, entry in getattr(det, "plb_took", None) or [] if (entry or {}).get("claim") == name
         and (entry.get("key") or key) == key and _company_of(p.get("payer_group"), p.get("payer_name")) == comp]
    return correction_net(det, bill, takes, comp, pcn=name) if takes else None


def netted_words(n: dict, payer: str | None = None) -> str:
    """The proof of a takeback netted, in plain words (kept under the 300 characters a stored state basis holds): the
    service netted, or each of the services a recoupment took, and the code that replaced it when the payer recoded it."""
    who = payer or "the payer"
    recode = "; ".join(f"{c} paid again as {' or '.join(r)}" for c, r in sorted((n.get("replaced") or {}).items()))
    recode = f" ({recode})" if recode else ""
    if n.get("kind") == "ema":
        return (f"Part of a correction{recode}: EMA posted the takebacks and holds {_usd(n.get('ema_cents'))} from {who} with "
                f"nothing open, its newest full payment ({_usd(n.get('full_cents'))}); the 835s on file net {_usd(n.get('net_cents'))} "
                f"of {_usd(n.get('paid_cents'))} paid. The {_usd(n.get('gap_cents'))} gap is on checks no 835 on file explains")
    where = f" across {n['bills']} bills (the service billed whole and in its parts)" if n.get("bills") else ""
    many = int(n.get("services") or 1)
    what = (f"its {many} services still net {_usd(n.get('net_cents'))}, their newest full payments" if many > 1 else
            f"the service still nets {_usd(n.get('net_cents'))}, its newest full payment")
    return (f"Part of a correction{where}{recode}: {n.get('processings')} processings by {who} paid {_usd(n.get('paid_cents'))}; "
            f"after its takebacks {what} ({_usd(n.get('full_cents'))}). The takeback returned a duplicate payment")


def takeback_settled(fx: dict, res: dict, put) -> dict | None:
    """states._decide's hook for a TAKEBACK item: done when its evidence carries the netting that proves the takeback part
    of a correction (correction_net), with that proof as its row. None otherwise."""
    f = fx["item"]
    n = _ev(f).get("netted")
    if not isinstance(n, dict) or not int(n.get("full_cents") or 0):
        return None
    text = netted_words(n, f.get("payer_group"))
    res["appeal_block"] = "paid"
    return put("done", NETTED_RULE, text, [{"source": "production" if n.get("kind") == "ema" else "835", "kind": "proof",
                                           "date": n.get("newest_on"), "text": text}])


# --------------------------------------------------------------------------- a second payer's share taken back (C12)
def second_share_correct(fx: dict, res: dict, put) -> dict | None:
    """C12: a second payer's share taken back (a TAKEBACK item of a second payer's line) after the first payer's final
    answer of the service put nothing on the patient: the newest standing answer by another payer of the code and date,
    on or before the takeback, paid nothing and left no patient share (a denial on the practice: CO, OA or PI). The
    second payer owes only what the first leaves on the patient, so it took back what it did not owe. Done, that answer
    as proof. None otherwise (no first answer on file, or one that left a share: the patient's or the takeback's work)."""
    f = fx["item"]
    ev = _ev(f)
    tb = ev.get("taken_back") if isinstance(ev.get("taken_back"), dict) else {}
    if not ev.get("second_payer") or not tb.get("date"):
        return None
    from .states import name_words, only_asks, payer_words, standing_rows
    rows = fx["r835"]["rows"]
    me = next((x for x in rows if x.get("line_key") and x["line_key"] == f.get("line_key")), None)
    if me is None:
        return None
    svc, code, who, upto = str(me.get("svc") or "")[:10], me.get("code"), str(me.get("payer") or "").strip().upper(), str(tb["date"])[:10]
    prior = [x for x in standing_rows(rows) if x.get("line_key") and x["line_key"] != me["line_key"] and x.get("code") == code
             and str(x.get("svc") or "")[:10] == svc and (x.get("other_plan") or str(x.get("payer") or "").strip().upper() != who)
             and str(x.get("status") or "") in ("1", "19") and str(x.get("date") or "")[:10] <= upto]
    if not prior:
        return None
    x = max(prior, key=lambda r: (str(r.get("date") or ""), r.get("line_key") or ""))
    adj = x.get("adj") or []
    # what it filed under the patient's group is a share it left, unless it only asks for something: that refuses the service
    asks = only_asks({c for g, c, a in adj if g == "PR" and a > 0}, [*(x.get("rmk") or ()), *(x.get("crmk") or ())])
    if int(x.get("paid") or 0) > 0 or any(g == "PR" and a > 0 for g, _c, a in adj) and not asks \
            or not any((g in ("CO", "OA", "PI") or asks) and a > 0 for g, _c, a in adj):
        return None
    said = ", ".join(sorted({f"{g}-{c}" for g, c, a in adj if (g in ("CO", "OA", "PI") or asks) and a > 0}))
    text = (f"Taken back correctly: the first payer ({x.get('other_plan') or name_words(x.get('payer'))}) answered this service last on "
            f"{str(x.get('date') or '')[:10]} with {said}, nothing on the patient, so {payer_words(f, 'the second payer')} "
            f"owed no share of it ({_usd(tb.get('cents'))} taken back)")
    res["appeal_block"] = "paid"
    return put("done", SECOND_RULE, text, [{"source": "835", "kind": "proof", "date": str(x.get("date") or "")[:10] or None, "text": text}])


# --------------------------------------------------------------------------- one piece of work, one item (C10, F)
KEEPER_WORDS = {"CREDIT_BALANCE": "the credit balance item", "EMA_DENIED": "the denial EMA shows", "denial": "the payer's denial item",
                "CLAIM_DENIED_UNPAID": "the item of the claim's newest answer", "TAKEBACK": "the item of the payment taken back",
                "short": "the item of the short payment somebody worked before it was taken back",
                "NO_ANSWER": "the item of the claim sent since, which nobody answered",
                "REJECTED_PRE_PAYER": "the item of the claim sent since, which never reached the payer",
                "NOT_SENT": "the item of the claim made since, which was never sent",
                "SECONDARY_NOT_BILLED": "the item of the bill to this second payer, which somebody works"}
STATE_WORDS = {"expired": "expired there", "done": "settled there"}
CARRIER_DECIDED = tuple(STATE_WORDS)     # the states of a decided carrier a claim nobody answered waits under (C10)
# a person's decision on a line's denial item (by their own press, or by a rule the owner made): the never-answered item of
# the same line is no new work (NEW-1, the review of 17 Dec 2026: decided_there)
PERSON_DECIDED = {"dismissed": "let go there", "lost": "marked lost there", "resolved": "marked paid or done there"}
PERSON_WORDS = ("Listed under {what} ({keep}), {how}: that decision covers this money, so it is no new work here. It comes back on "
                "its own if that decision is taken back")
YIELD_RULES = ("credit_refund", "patient_paid_co")       # a denial whose state is the credit on its line (F)
SETTLED_CREDIT_RULE = "credit_settled_by_patient"   # a credit the patient's own payment settled (states.credit_off_claim, #677)
SETTLED_CREDIT_WORDS = ("Listed under the credit balance item ({keep}), settled there: the patient paid for this service after the "
                        "payer said another payer covers it or it is not covered, so no refund is due. Counted there once. Decided "
                        "again every run")
# a credit that is insurers' own money (remitwatch.refunds, 24 Dec 2026): done, and nothing is left to get on its lines
ASKED_CREDIT_WORDS = ("Insurance paid more on this service than it owed, and that insurer has to ask for its money back (credit balance "
                      "item {keep}), so nothing is left to get here. Counted there once. Decided again every run")


def _bill(pcn: Any) -> str | None:
    from .states import bill_of
    return bill_of(pcn)


def _svc_keys(f: dict, ev: dict | None = None) -> set[tuple]:
    """The services (bill, date, code) an item is about: its code (and the code it was billed as) on its date; a claim
    nobody answered, every code its evidence lists; a credit balance, every line its evidence lists."""
    b, d = _bill(f.get("patient_control_number")), str(f.get("service_date") or "")[:10]
    if not b:
        return set()
    if f.get("signal") == "CREDIT_BALANCE":
        return {(b, str(x[1] or "")[:10], str(x[0])) for x in (ev or {}).get("lines") or [] if isinstance(x, (list, tuple)) and len(x) >= 2 and x[0]}
    if f.get("signal") == "NO_ANSWER" or (not f.get("line_key") and (ev or {}).get("codes")):
        # a claim nobody answered, or a whole claim's denial: every code its evidence lists
        codes = [c for c in (ev or {}).get("codes") or [] if c] or [f.get("procedure_code")]
        return {(b, d, str(c)) for c in codes if c} if d else set()
    return {(b, d, str(c)) for c in (f.get("procedure_code"), f.get("original_procedure_code")) if c} if d else set()


_CLAIMS_SENT = ("NO_ANSWER", "REJECTED_PRE_PAYER", "NOT_SENT")     # a claim's own items: nobody answered it, or it never arrived
_LISTS_LINES = ("EMA_DENIED", "NO_ANSWER", "REJECTED_PRE_PAYER", "NOT_SENT")   # items whose evidence 'lines' are [code, date, ...]


def _alone(f: dict, ev: dict) -> set[tuple] | None:
    """The services a whole claim's denial lists unpaid that detect's whole-claim pass named as never pursued on their own
    (evidence 'not_pursued_alone', [code, date] each: a post-op visit, a G2211 the line rule would not list, a service
    charged $1 or less), as keys (bill, date, code); None for an item saved before the pass named them (no such list)."""
    from .detect import NOT_PURSUED_ALONE
    got = ev.get(NOT_PURSUED_ALONE)
    if not isinstance(got, (list, tuple)):
        return None
    b, d = _bill(f.get("patient_control_number")), str(f.get("service_date") or "")[:10]
    return {(b, str(x[1] or d)[:10], str(x[0])) for x in got if isinstance(x, (list, tuple)) and len(x) >= 2 and x[0]}


def _services(f: dict, ev: dict | None = None) -> list[set[tuple]]:
    """The services an item's money is on (C-1, the fix round check of 4 Dec 2026), each as the keys (bill, date, code) it is
    known by: one line's item, its one service under its code and the code it was billed as; a whole claim's denial, each
    service it lists unpaid, on its own date; an item about a claim's lines (a denial EMA alone shows, a claim nobody
    answered), each line its evidence lists; else each code _svc_keys gives it. Among several, a line the rules never pursue
    on its own is left out: for a whole claim's denial, each service detect's whole-claim pass named so (_alone: C1-1 and
    C1-3, the review of 7 Dec 2026); for any other item, and one saved before the pass named them, a post-op visit or G2211
    and a line billed under $1. A credit holds all of the item's money when each of these is one of the credit's lines."""
    whole_claim = f.get("signal") in ("NO_ANSWER", "CREDIT_BALANCE") or not f.get("line_key")
    keys = _svc_keys(f, ev if whole_claim else None)
    if not whole_claim or not keys:
        return [keys] if keys else []
    b, d, ev = _bill(f.get("patient_control_number")), str(f.get("service_date") or "")[:10], ev or {}

    def pairs_of(name: str) -> list:                # [code, date, ...] entries; anything else is skipped
        got = ev.get(name)
        return [x for x in got if isinstance(x, (list, tuple)) and len(x) >= 2 and x[0]] if isinstance(got, (list, tuple)) else []
    pairs = pairs_of("unpaid") or (pairs_of("lines") if f.get("signal") in _LISTS_LINES else [])
    if pairs:
        # (a line's third entry, where it has one, is its charge or its open balance in cents: 'lines' of a claim nobody
        # answered, of a denial EMA alone shows and of a claim never sent; a whole claim's 'unpaid' names code and date only)
        out = [((b, str(x[1] or d)[:10], str(x[0])), x[2] if len(x) > 2 else None) for x in pairs]
    elif f.get("signal") == "NO_ANSWER" or ev.get("codes"):
        out = [(k, None) for k in sorted(keys)]         # every code it lists is a service of its own
    else:
        return [keys]
    # a line the rules never pursue on its own holds none of the item's money, so no credit needs to hold it. A whole claim's
    # denial names those services itself (its 'unpaid' list names no charge, and a G2211 a payer pays once corrected is money
    # of its own: C1-1, C1-3); for any other item, and one saved before it named them: a post-op visit or G2211
    # (archive_rules.NO_CODE, as detect.py: nothing to appeal) and a line whose known charge or balance is under $1
    # (detect._no_charge: nothing is owed on it). A charge that is not known is money
    named = _alone(f, ev)
    if named is not None:
        return [{k} for k, _amount in out if k not in named]
    from .archive_rules import NO_CODE
    from .detect import _no_charge
    return [{k} for k, amount in out
            if k[2] not in NO_CODE and not (type(amount) in (int, float) and _no_charge(amount))]


def _service_worth(f: dict, ev: dict) -> dict[tuple, int | None]:
    """What each service an item lists is worth on its own, by its key (bill, date, code), from the item's own evidence: a
    whole claim's denial, the payer's own rate for each service it lists unpaid ('rate_expected', 'code date'; detect keeps
    none for a service only an estimate prices); a denial EMA alone shows, each line's expected amount ('line_expected', in
    the lines' order); a claim nobody answered, each line's price (its fourth entry). None where the evidence names no worth,
    and for a service partly paid ('units_unpaid': its rate is of every unit billed); two lines of one service add up. {} for
    any other item."""
    b, d = _bill(f.get("patient_control_number")), str(f.get("service_date") or "")[:10]
    out: dict[tuple, int | None] = {}

    def add(code: Any, day: Any, v: Any) -> None:
        k = (b, str(day or d)[:10], str(code))
        v = int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
        out[k] = None if v is None or (k in out and out[k] is None) else out.get(k, 0) + v
    unpaid = ev.get("unpaid")
    if not f.get("line_key") and isinstance(unpaid, (list, tuple)) and unpaid:
        rates = ev.get("rate_expected") if isinstance(ev.get("rate_expected"), dict) else {}
        part = ev.get("units_unpaid") if isinstance(ev.get("units_unpaid"), dict) else {}
        for x in unpaid:
            if isinstance(x, (list, tuple)) and len(x) >= 2 and x[0]:
                add(x[0], x[1], None if str(x[0]) in part else rates.get(f"{x[0]} {x[1] or ''}".strip()))
        return out
    lines = ev.get("lines")
    if f.get("signal") in ("EMA_DENIED", "NO_ANSWER") and isinstance(lines, (list, tuple)):
        per = ev.get("line_expected") if isinstance(ev.get("line_expected"), list) else None
        for i, x in enumerate(lines):
            if isinstance(x, (list, tuple)) and len(x) >= 2 and x[0]:
                if f.get("signal") == "EMA_DENIED":
                    add(x[0], x[1], per[i] if per is not None and i < len(per) else None)
                else:
                    add(x[0], x[1], x[3] if len(x) > 3 else None)
    return out


CREDIT_PART = "credit_part"     # the size_by of an item sized at the services a credit beside it does not hold (C1-2)


def _beside_credit(f: dict, ev: dict, st: dict, keep: str, need: list[set[tuple]], credit_keys: set[tuple]) -> None:
    """C1-2 (the review of 7 Dec 2026): an item decided as the credit on its line that stays listed because the listed credit
    `keep` holds only some of its services is worth the services outside that credit, never those the credit carries (worked
    and counted there once): its size (st['size_cents'], size_by CREDIT_PART, which detect's save stores as its dollars) is
    their worth (_service_worth), at most its own dollars; when a service outside has none on file, its dollars less the
    worth of those the credit holds; when neither is known, its dollars stay whole and its basis says why. A service billed
    again under another code and paid (states' recoded_part) is no longer owed: left out of the part, its money taken off
    here, so the save takes nothing more off for it ('in_size'). A size a state set (a share, never a rate) is that rule's
    own and stays; so does an item the credit holds none of, and one with nothing of its own left outside the credit. The
    basis names the part and the credit."""
    held = [s for s in need if s & credit_keys]
    rest = [s for s in need if not s & credit_keys]
    cents = f.get("shortfall_cents")
    if not held or not rest or st.get("size_cents") is not None or cents is None:
        return
    recoded = st.get("recoded_part") or {}
    skip = {str(c) for c in recoded.get("codes") or ()}
    own = [s for s in rest if not any(k[2] in skip for k in s)]         # what is left to work outside the credit
    if not own:
        return
    worth = _service_worth(f, ev)

    def value(s: set[tuple]) -> int | None:
        return next((worth[k] for k in sorted(s) if worth.get(k) is not None), None)
    own_v = [value(s) for s in own]
    held_v = [value(s) for s in held if not any(k[2] in skip for k in s)]
    size = None
    if all(v is not None for v in own_v):
        size = min(sum(own_v), max(int(cents), 0))
    elif all(v is not None for v in held_v):
        size = max(int(cents) - sum(held_v) - (int(recoded.get("cents") or 0) if skip else 0), 0)
    names = lambda ss: ", ".join(sorted({k[2] for s in ss for k in s}))      # noqa: E731
    if size is not None:
        st["size_cents"], st["size_by"] = size, CREDIT_PART
        if skip:
            st["recoded_part"] = dict(recoded, in_size=True)
        text = f"Counted here for {names(own)} only ({_usd(size)}). The credit balance item ({keep}) carries {names(held)}."
    else:
        text = (f"Listed here for {names(own)}. The credit balance item ({keep}) carries {names(held)}, but no rate on file "
                "splits the claim's dollars, so all of them are counted here.")
    st["state_basis"] = f"{text} {st.get('state_basis') or ''}".strip()


def _is_denial(f: dict) -> bool:
    return f.get("signal") == "EMA_DENIED" or (f.get("category") in ("denial", "bundling") and f.get("signal") not in ("NO_ANSWER", "REJECTED_PRE_PAYER", "NOT_SENT"))


is_denial = _is_denial          # (detect.py's never-answered lines ask the same question)


def on_ema_lines(f: dict, ev: dict | None = None) -> set[tuple]:
    """The EMA lines an item is about, as (EMA claim number, date, code): each line its evidence lists for an item about a
    claim's lines (a denial EMA alone shows, a claim nobody answered), else its own line's code and the code it was billed
    as. EMA's claim number and its lines are known where the claim id is not (Production names no claim id), so two items
    from EMA's reports are matched by them. Empty for an item with no EMA claim, and for a whole claim's own item."""
    lk, d = f.get("ema_link"), str(f.get("service_date") or "")[:10]
    if lk is None:
        return set()
    if f.get("signal") in _LISTS_LINES:
        got = (ev or {}).get("lines")
        return {(int(lk), str(x[1] or d)[:10], str(x[0])) for x in (got if isinstance(got, (list, tuple)) else ())
                if isinstance(x, (list, tuple)) and len(x) >= 2 and x[0]}
    codes = (f.get("procedure_code"), f.get("original_procedure_code")) if f.get("line_key") and d else ()
    return {(int(lk), d, str(c)) for c in codes if c}


def sent_on(ev: dict) -> str | None:
    """The newest day a claim nobody answered is known to have gone out, from its item's evidence: its 837's day, else the
    day its pass counts from, else the day EMA's charge was posted."""
    s837 = ev.get("sent_837")
    return str((s837.get("day") if isinstance(s837, dict) else None) or ev.get("sent") or ev.get("charged") or "")[:10] or None


def decided_there(f: dict, sent: str | None = None) -> str | None:
    """How a person decided an item, in words: let go, marked lost, or marked paid or done. None for one nobody decided, for
    one the run closed by itself (auto_note), and, given the day a claim went out (`sent`), for a decision made before it:
    the claim was sent again after that decision, so what the payer left open on it since is a new matter."""
    how = None if f.get("auto_note") else PERSON_DECIDED.get(str(f.get("status") or ""))
    if how and sent and f.get("status_changed_at"):
        from .runtime import practice_date
        if str(sent)[:10] > str(practice_date(str(f["status_changed_at"])))[:10]:
            return None
    return how


_LINE_REASON = re.compile(r"^[A-Z]{2}-([A-Z0-9]+)$")      # a line of a denial EMA alone shows: 'CO-16' (ema_checks._reason_text)


def _not_ours_only(f: dict, st: dict, ev: dict | None = None) -> bool:
    """Whether every reason a denial carries is one after which the patient's payment settles the service
    (states.NOT_OURS_OR_NOT_COVERED, #677): its own reason, its own standing 835 answers' (states_of's 'own_reasons') and,
    for a denial EMA alone shows, each of its lines'. Any other reason (a CO-16 to correct and send again, on the 835 or
    only in EMA), or a line with none on file (EMA's 'A/R Denied', nothing paid, taken back), is work of its own (release
    check F7b)."""
    from .states import NOT_OURS_OR_NOT_COVERED
    said = {str(c) for c in (st.get("own_reasons") or ()) if c}
    if f.get("carc"):
        said.add(str(f["carc"]))
    if f.get("signal") == "EMA_DENIED":
        for x in (ev or {}).get("lines") or ():
            if isinstance(x, (list, tuple)) and len(x) > 3:
                m = _LINE_REASON.match(str(x[3] or ""))
                if not m:
                    return False
                said.add(m.group(1))
    return bool(said) and said <= NOT_OURS_OR_NOT_COVERED


UNDER_CHECK_DAYS = 30           # an item waiting under another is decided again by every run; this day only shows it again
                                # on the Waiting list as due when no run has looked at it for a month (selfcheck: every
                                # waiting item has its follow-up day)


def _overpaid_once(rows: dict, ev, got: dict, listed, may_wait, wait) -> None:
    """Each overpaid dollar once (24 Dec 2026, remitwatch.refunds). A payment made twice (ema_checks._overpaid_proto) and a line
    paid twice (archive_rules) are items of their own, and the credit balance item of the same claim can hold the same money,
    sized from the payers' 835s (credit_by_835). The credit keeps it: what insurers have to ask for there comes off the other
    item's part of the one total, and a payment all of whose claims a listed credit holds as that payer's waits under it."""
    left: dict[tuple, int] = defaultdict(int)               # (bill, payer company) -> what credit items hold as insurers' own
    back: dict[tuple, tuple] = {}                           # (bill, payer company) -> (what a listed credit sends back, its id)
    for k, f in rows.items():
        st = got.get(k) or {}
        if f.get("signal") != "CREDIT_BALANCE" or f.get("stale"):
            continue
        b = _bill(f.get("patient_control_number"))
        for n, c in (st.get("insurer_asks") or {}).get("by") or ():
            left[(b, company_shown(n))] += int(c or 0)
        by = ev(k).get("by_835")
        if listed(k) and isinstance(by, dict):
            for n, c in (by.get("payer_over") or {}).items():
                back[(b, company_shown(n))] = (int(c or 0), k)
    for fid in sorted(rows):
        f, st = rows[fid], got.get(fid) or {}
        if f.get("signal") == "CREDIT_BALANCE" or not (st.get("insurer_asks") or ev(fid).get("overpaid")):
            continue
        comp = _company_of(f.get("payer_group"), f.get("payer_name"))
        asks = st.get("insurer_asks")
        # (an item an earlier release listed names no claims beside its own: all of its money is on that one)
        parts = [(b, int(c or 0)) for b, c in ev(fid).get("overpaid_bills") or ()] or \
            [(_bill(f.get("patient_control_number")), int((asks or {}).get("cents") or f.get("shortfall_cents") or 0))]
        if asks:
            off = 0
            for b, c in parts:
                take = min(c, left.get((b, comp), 0))
                left[(b, comp)] -= take
                off += take
            if off:
                st = got[fid] = dict(st)
                kept = max(0, int(asks.get("cents") or 0) - off)
                st["insurer_asks"] = {"cents": kept, "by": [[n, kept] for n, _c in asks.get("by") or ()][:1]} if kept else None
        elif may_wait(fid) and all((b, comp) in back and c <= back[(b, comp)][0] + TOLERANCE_CENTS for b, c in parts):
            wait(fid, back[(parts[0][0], comp)][1])


def listed_once(items: list[dict], got: dict[str, dict], today: str | None = None, conn: sqlite3.Connection | None = None) -> int:
    """C10 and F: one piece of work listed under two signals is one item. After every item's state is decided (detect's
    save, states.states_of), each item below that is listed (Work now or Waiting) beside a listed item carrying the same
    money on the same service (bill, date and code) waits under it: state waiting, rule 'listed_under', the kept item
    named, worth $0 in the totals (selfcheck.expected_value). In this order:
      F    a denial whose state is the credit on its line (credit_refund, patient_paid_co) under the credit balance item of
           that line (a credit_refund also where that credit is insurers' own money, done because each has to ask for it:
           carries): the credit item carries the refund or the appeal, when it holds all of the item's money (each service
           _services gives the item is one of its lines: C-1), and one it stays listed beside because a listed credit holds
           only some of its services is worth the services outside that credit (_beside_credit: C1-2, the review of 7 Dec
           2026), its basis naming them, as is one whose state is its other services' own work (states' beside_credit); when
           the patient's own payment settled that credit
           (credit_settled_by_patient, #677), under that verdict an item of that line decided as the credit on its line
           that is no denial, and a denial of that line whose every reason is one of NOT_OURS_OR_NOT_COVERED
           (_not_ours_only): nothing is left on the line;
      C10  a TAKEBACK under the credit balance item of its service when EMA's line no longer holds the payment taken back
           (EMA posted the takeback, which made the credit);
      C10  a TAKEBACK under the payer's denial of the same service (its code, or the code it was billed as) answered with the
           takeback or after it: the reprocessing's denial is the work;
      C10  a TAKEBACK under the item of the claim sent for its service since (nobody answered it, or it was turned back before
           it reached the payer): the money taken back can only come back once, through that claim. Where a person's own
           status keeps the takeback listed, the claim nobody answered waits under it instead. Or under the short payment of the
           same line that a person worked before the payer took it all back (detect._fold_measured folds one nobody worked); a
           payment taken back in part is short by what was taken beside what it was short by before, two sums, so neither waits;
      K15  an older whole-claim denial (CLAIM_DENIED_UNPAID) of a bill and day under the newest one, when the newest
           lists every code the older one does: one claim-level item per bill, also where the newest cannot be checked yet; the
           newest under an older one that a person works or decided about since, when that one lists every code the newest does;
      C10  a NO_ANSWER under the payer's denial of its services (EMA_DENIED or an 835 denial by the same payer company):
           every code it lists has one, or its evidence names the items that already carry its remainder
           (remainder_also_on) and nothing of its own is left. A claim to the visit's second payer (evidence
           'visit_ema_claim') waits by the first of these under that payer's own denial alone: what the first payer refused
           and the share it left are two sums, and what the two have in common has come off the claim already
           (detect._second_remainder_once). When the items it names were decided by the clock or the
           payer (expired, settled), their verdict is this money's: it waits under the first of them all the same
           (77e83f2c), never listed again for dollars counted there; a person's write-off in EMA (accepted) is no answer;
      C10  a NO_ANSWER for lines a claim's payer left open when it answered the others (evidence 'answered_in_part', NA9)
           under the denial item of the same EMA lines (on_ema_lines), when every line has one that is listed or that a
           person decided (let go, marked lost, or paid: decided_there, NEW-1 of the review of 17 Dec 2026). That
           decision covers the money, whether or not the denial item is still raised, until it is taken back or the claim
           goes out again. A denial item the clock expired carries nothing here: the never-answered item has its own date;
      S4   a SECONDARY_NOT_BILLED under the NO_ANSWER of the claim that went to that second payer for the same service of
           the visit (its evidence names EMA's claim: 'visit_ema_claim'), or under the NOT_SENT of the claim made for it that
           never left EMA: the share is one sum, and the claim says what to do about it, as does a person's decision on that
           claim. Where a person works the bill, the claim waits under that one instead, when each of its lines has one (the
           review of 22 Dec 2026: $60.00 owed by the second payer was $120.00 in Work now). The same under the
           REJECTED_PRE_PAYER of that claim, which asks for the shares (evidence 'second_rejected' on each: the read of 24 Dec
           2026);
      Q    with `conn` (the store: its EMA lines), the items still listed on one EMA line whose money together is more
           than the line can still be owed (_line_caps): the newest answer's item carries the line, the others wait under
           it as far as they go past what is left (two answers to one unit are one item; two units each denied once are
           two). Any item but a credit balance (money owed back) takes part;
      W    before both, a whole claim's refusal (CLAIM_DENIED_UNPAID) whose every code that carries money has a refusal of its
           own from the same answer (_whole_claim_once): those say what to do, line by line;
      R    before Q, the refusals of one unit, or of one share another payer left, by the same company or by the plans that
           answered for that share (_one_unit_once): one remittance that prints a service twice for two reasons, two offices of one
           second plan, two refusals of the one share still open. Two lesions one plan refused, each its own share, stay two.
      P1   before W, R and Q, the payer's newer answer of a service a person is working already (its earlier answer's item is
           Started, Sent, noted or faxed): paid short again, or refused again, also where the earlier answer refused the whole claim
           and the newer one refuses the service on a line. The person's item keeps the work, its history and the
           new answer, whose own item waits under it, unit for unit (_newer_answer_once). Refused again with nothing but a note on
           the earlier item: the newest answer is the one to work, and the item with the note waits under it;
      24 Dec 2026  a payment made twice, all of whose claims a listed credit balance item holds as that payer's to send back,
           under that credit; and what insurers have to ask for is counted on the credit alone (_overpaid_once).
    Its follow-up day is the kept item's when that one waits too, else UNDER_CHECK_DAYS from `today` (every waiting item
    has its day). A person's status on the item that would wait (In progress, Appealed, or a state a person's status
    decided) is never overwritten. The kept item is never one that waits under another in this pass, so nothing waits in a circle; when it
    leaves the lists, the next run decides the other on its own again. Returns how many items wait under another."""
    from datetime import date, timedelta
    from .states import _today
    soon = (date.fromisoformat(_today(today)) + timedelta(days=UNDER_CHECK_DAYS)).isoformat()
    rows = {f["finding_id"]: f for f in items if f.get("finding_id")}
    evs: dict[str, dict] = {}

    def ev(fid: str) -> dict:
        if fid not in evs:
            evs[fid] = _ev(rows[fid])
        return evs[fid]

    def listed(fid: str) -> bool:
        f, st = rows.get(fid), got.get(fid) or {}
        # (an item held until a newer EMA report is loaded still carries its money: nothing else lists the same dollar meanwhile)
        return bool(f) and not f.get("stale") and f.get("status") in OPEN_STATUSES and silence.live(st)

    def may_wait(fid: str) -> bool:
        f, st = rows[fid], got.get(fid) or {}
        return listed(fid) and f.get("status") == "open" and not st.get("person") and fid not in under
    under: dict[str, str] = {}
    keepers: dict[tuple, list] = defaultdict(list)          # (bill, date, code) -> [(kind, fid)]
    on_line: dict[tuple, list] = defaultdict(list)          # (EMA claim number, date, code) -> its denial items
    for fid, f in rows.items():
        sig = f.get("signal")
        if sig == "CREDIT_BALANCE":
            for k in _svc_keys(f, ev(fid)):
                keepers[k].append(("credit", fid))
        elif sig == "TAKEBACK" and f.get("line_key"):
            for k in _svc_keys(f):
                keepers[k].append(("takeback", fid))
        elif sig in _CLAIMS_SENT:
            for k in _svc_keys(f, ev(fid)):
                keepers[k].append(("claim", fid))
        elif f.get("category") in ("underpayment", "downcoding") and f.get("line_key"):
            for k in _svc_keys(f):
                keepers[k].append(("short", fid))
        elif _is_denial(f):
            for k in _svc_keys(f, None if f.get("line_key") else ev(fid)):
                keepers[k].append(("denial", fid))
            for k in on_ema_lines(f, ev(fid) if sig in _LISTS_LINES else None):
                on_line[k].append(fid)

    def wait(fid: str, keep: str, why: str | None = None) -> None:
        k = rows[keep]
        what = KEEPER_WORDS.get(k.get("signal") or "") or KEEPER_WORDS["short" if k.get("category") in ("underpayment", "downcoding") else "denial"]
        text = why or (f"Listed under {what} ({keep}): the same money on this service, worked there and counted once. It comes "
                       "back on its own if that item leaves the lists")
        st = dict(got.get(fid) or {})
        st.pop("paid_first_partial", None)
        ks = got.get(keep) or {}
        follow = ks.get("follow_up_on") if ks.get("work_state") == "waiting" and str(ks.get("follow_up_on") or "") >= _today(today) else soon
        st.update(work_state="waiting", rule=UNDER_RULE, state_basis=text, follow_up_on=follow, appeal_block="waiting",
                  listed_under=keep, evidence=[{"source": "item", "kind": "proof", "date": None, "text": text}])
        got[fid] = st
        under[fid] = keep

    def decided(fid: str) -> bool:
        f = rows.get(fid)
        return bool(f) and not f.get("stale") and (got.get(fid) or {}).get("work_state") in CARRIER_DECIDED

    def carries(fid: str) -> bool:
        """A credit that takes what it stands on with it: a listed one, or one that is insurers' own money (done: each insurer
        has to ask for its own), whose lines hold more than they were owed."""
        f = rows.get(fid)
        return listed(fid) or bool(f) and not f.get("stale") and f.get("status") in OPEN_STATUSES \
            and (got.get(fid) or {}).get("rule") == INSURER_ASKS

    def under_credit(fid: str, keep: str) -> None:
        wait(fid, keep, None if listed(keep) else ASKED_CREDIT_WORDS.format(keep=keep))

    def find(fid: str, kind: str, ok, there=listed) -> str | None:
        """A listed keeper of this kind on one of the item's services that is not itself waiting, the one with the most
        money (then the lowest id) when there are several. With `there=decided`, a keeper the rules decided instead (done
        or expired, not stale): the item waits under that verdict."""
        f = rows[fid]
        # a claim-level item (a claim nobody answered, a whole claim's denial) is about every code its evidence lists
        whole_claim = f.get("signal") in ("NO_ANSWER", "CREDIT_BALANCE") or not f.get("line_key")
        cands = {k for key in _svc_keys(f, ev(fid) if whole_claim else None)
                 for kd, k in keepers.get(key, ()) if kd == kind and k != fid and there(k) and k not in under and ok(rows[k])}
        return min(cands, key=lambda k: (-int(rows[k].get("shortfall_cents") or 0), k)) if cands else None

    from .states import _same_payer

    def one_payer(a: str, b: str) -> bool:
        """Whether two items are one payer's: the same payer, and the same one of a patient's two plans with it (states._plans_apart)."""
        plans = {(got.get(k) or {}).get("plan") for k in (a, b)}
        return _same_payer(rows[a].get("payer_group"), rows[b].get("payer_group")) and plans != {"first", "second"}
    whole: dict[tuple, list] = defaultdict(list)                       # K15: one item per bill for a whole claim's denial
    decided_whole: dict[tuple, list] = defaultdict(list)               # (and those a person let go, or marked lost or paid)
    unsure_whole: dict[tuple, list] = defaultdict(list)                # (and those that cannot be checked yet)
    for fid, f in rows.items():
        if f.get("signal") == "CLAIM_DENIED_UNPAID" and not f.get("line_key") and not f.get("stale"):
            unsure = f.get("status") in OPEN_STATUSES and (got.get(fid) or {}).get("work_state") == "cant_check"
            into = whole if listed(fid) else decided_whole if decided_there(f) else unsure_whole if unsure else None
            if into is not None:
                into[(_bill(f.get("patient_control_number")), str(f.get("service_date") or "")[:10])].append(fid)
    for key, fids in sorted(whole.items()):
        if len(fids) + len(decided_whole.get(key, ())) + len(unsure_whole.get(key, ())) < 2 or not key[0]:
            continue
        last = max([*fids, *unsure_whole.get(key, ())], key=lambda k: (str(rows[k].get("payment_date") or ""), k))
        if last not in fids:
            # the newest answer's item cannot be checked yet: an older answer of the same services is no work before that one is
            for fid in sorted(fids):
                if may_wait(fid) and _svc_keys(rows[fid], ev(fid)) <= _svc_keys(rows[last], ev(last)) \
                        and _same_payer(rows[last].get("payer_group"), rows[fid].get("payer_group")):
                    wait(fid, last, UNSURE_WORDS.format(keep=last))
            fids = [k for k in fids if k not in under]
            if len(fids) + len(decided_whole.get(key, ())) < 2:
                continue
        newest = max(fids, key=lambda k: (str(rows[k].get("payment_date") or ""), k))
        mine = _svc_keys(rows[newest], ev(newest))
        if may_wait(newest):
            # a person works the item of the same payer's older answer, which holds every code of the newest, or decided about it since:
            # the newest waits under that one, as a line's refusal does (_newer_answer_once: 25 Dec 2026)
            on = rows[newest].get("payment_date")
            same = [k for k in sorted([*fids, *decided_whole.get(key, ())], key=lambda k: (str(rows[k].get("payment_date") or ""), k), reverse=True)
                    if k != newest and mine <= _svc_keys(rows[k], ev(k)) and _same_payer(rows[k].get("payer_group"), rows[newest].get("payer_group"))]
            theirs = next((k for k in same if listed(k) and not may_wait(k)), None)
            how = next(((k, w) for k in same if not listed(k) for w in (decided_there(rows[k], on),) if w), None)
            if theirs:
                wait(newest, theirs, NEWER_ANSWER_WORDS.format(keep=theirs))
                newest, mine = theirs, _svc_keys(rows[theirs], ev(theirs))
            elif how:
                wait(newest, how[0], PERSON_WORDS.format(what="the item of the payer's earlier answer", keep=how[0], how=how[1]))
                continue
        for fid in sorted(fids):
            # an older answer of the bill whose every code the newest answer lists again is that answer's history
            if fid != newest and may_wait(fid) and _svc_keys(rows[fid], ev(fid)) <= mine:
                wait(fid, newest)
    for fid in sorted(rows):                                            # F: an item the credit on its line carries
        if rows[fid].get("signal") == "CREDIT_BALANCE" or not may_wait(fid):
            continue
        # a denial, or any other item (an underpayment) decided as the credit on its line: the refund is one piece of work,
        # when the credit holds all of the item's money: each of its services is one of the credit's lines (C-1, the fix
        # round check of 4 Dec 2026). A whole claim's denial of the visit the patient paid for and of a biopsy to correct
        # and send again holds the biopsy's money too, which the visit's credit never carries: it stays listed on its own
        yields = (got.get(fid) or {}).get("rule") in YIELD_RULES
        beside = bool((got.get(fid) or {}).get("beside_credit"))         # decided as its services outside the credit (states)
        need = _services(rows[fid], ev(fid)) if yields or beside else []
        # (what a patient paid for a service its payer put on the practice may be theirs to get back, whatever an insurer
        # overpaid beside it: only a listed credit carries that)
        there = carries if (got.get(fid) or {}).get("rule") == "credit_refund" else listed
        keep = find(fid, "credit", lambda k: all(s & _svc_keys(k, ev(k["finding_id"])) for s in need), there=there) if yields else None
        if keep:
            under_credit(fid, keep)
        elif (yields and not _is_denial(rows[fid])) or (_is_denial(rows[fid]) and _not_ours_only(rows[fid], got.get(fid) or {}, ev(fid))):
            # the credit on its line was settled by the patient's own payment after the payer said the service is another
            # payer's or not covered (#677, the owner's decision of 4 Dec 2026): nothing is left on the line, and that
            # payment is this denial's money, so no refund, appeal or bill is listed for it beside "no refund is due". Only
            # a denial whose every reason is one of those: a CO-16 on any of its lines, on the 835 or only in EMA, or a
            # line with no reason on file, is work of its own (F7b)
            keep = find(fid, "credit", lambda k: (got.get(k["finding_id"]) or {}).get("rule") == SETTLED_CREDIT_RULE, there=decided)
            if keep:
                wait(fid, keep, SETTLED_CREDIT_WORDS.format(keep=keep))
        if (yields or beside) and fid not in under:
            # kept listed because the credit holds only some of its services: worth the services outside that credit, never the
            # ones it carries (C1-2, the review of 7 Dec 2026), as the same claim processed would list them
            part = find(fid, "credit", lambda k: any(s & _svc_keys(k, ev(k["finding_id"])) for s in need), there=carries if beside else there)
            if part:
                _beside_credit(rows[fid], ev(fid), got[fid], part, need, _svc_keys(rows[part], ev(part)))
    for fid in sorted(rows):                                            # C10: a takeback EMA posted, the credit it made
        f = rows[fid]
        if f.get("signal") != "TAKEBACK" or not f.get("line_key") or not may_wait(fid):
            continue
        tb = ev(fid).get("taken_back") if isinstance(ev(fid).get("taken_back"), dict) else {}
        # what EMA holds of the payment until the takeback is posted: all of it, also where the payer took only a part
        cents = int((ev(fid).get("paid_cents") if ev(fid).get("taken_part") else None) or tb.get("cents") or f.get("shortfall_cents") or 0)
        mine = {(_bill(f.get("patient_control_number")), str(f.get("service_date") or "")[:10], str(f.get("procedure_code") or ""))}

        def posted(k: dict) -> bool:
            return any((_bill(k.get("patient_control_number")), str(x[1] or "")[:10], str(x[0])) in mine
                       and int((x[3] if len(x) > 3 else 0) or 0) < cents for x in ev(k["finding_id"]).get("lines") or [] if isinstance(x, (list, tuple)))
        keep = find(fid, "credit", posted, there=carries)
        if keep and not listed(keep):
            under_credit(fid, keep)
            continue
        if not keep:
            # the reprocessing's denial: answered with the takeback or after it (a denial of another unit, answered before
            # the payment was taken, is other money)
            taken_on = str(tb.get("date") or "")[:10]
            keep = find(fid, "denial", lambda k: one_payer(k["finding_id"], fid) and bool(taken_on) and str(k.get("payment_date") or "")[:10] >= taken_on)
        if not keep:
            # the claim sent for the service since, that nobody answered or that never reached the payer: it carries the money
            keep = find(fid, "claim", lambda k: bool(taken_on) and str(sent_on(ev(k["finding_id"])) or "")[:10] >= taken_on)
        if not keep and not ev(fid).get("taken_part"):
            # the payment is gone, and the short payment a person works carries the service. One taken back in part is short by
            # what was taken beside what it was already short by: two sums, so neither waits
            keep = find(fid, "short", lambda k: k.get("line_key") == f.get("line_key"))
        if keep:
            wait(fid, keep)
    for fid in sorted(rows):                                            # C10: a claim nobody answered, and its denial
        f = rows[fid]
        if f.get("signal") != "NO_ANSWER" or not may_wait(fid):
            continue
        # the items its evidence says already carry its remainder, when nothing of its own is left after them
        named = [x.get("finding_id") for x in ev(fid).get("remainder_also_on") or [] if isinstance(x, dict)] \
            if int(f.get("shortfall_cents") or 0) <= TOLERANCE_CENTS else []
        keep = next((k for k in sorted(named) if k in rows and listed(k) and k not in under), None)
        # the items carrying its remainder were decided by the clock or the payer (expired, settled): that verdict is this
        # money's, and nothing of the claim's own is left; it is never listed again for the dollars counted there. A
        # remainder a person wrote off in EMA (accepted, on the owner's list of staff write-offs, still recoverable) is no
        # answer from this claim's payer: the claim stays its own work (tests/test_gap_unseen.py, review gapfix r1-4)
        decided_on = None if keep is not None or not named else \
            next((k for k in sorted(named) if k in rows and not rows[k].get("stale") and k not in under
                  and (got.get(k) or {}).get("work_state") in CARRIER_DECIDED), None)
        if decided_on is not None:
            st = str((got.get(decided_on) or {}).get("work_state") or "")
            what = KEEPER_WORDS.get(rows[decided_on].get("signal") or "") or KEEPER_WORDS["denial"]
            wait(fid, decided_on, f"Listed under {what} ({decided_on}), {STATE_WORDS.get(st, 'decided there')}: it carries this "
                                  "claim's money, counted there once, and nothing of the claim's own is left. Decided again every run")
            continue
        if keep is None:
            keys = _svc_keys(f, ev(fid))
            by_key = {}
            for key in keys:
                c = [k for kd, k in keepers.get(key, ()) if kd in ("denial", "takeback") and listed(k) and k not in under
                     and (rows[k].get("signal") == "EMA_DENIED" and ev(fid).get("visit_ema_claim") is None
                          or _same_payer(rows[k].get("payer_group"), f.get("payer_group")))]
                if c:
                    by_key[key] = min(c, key=lambda k: (-int(rows[k].get("shortfall_cents") or 0), k))
            money = sum(int(rows[k].get("shortfall_cents") or 0) for k in set(by_key.values()))
            if keys and len(by_key) == len(keys) and money + TOLERANCE_CENTS >= int(f.get("shortfall_cents") or 0):
                keep = min(set(by_key.values()), key=lambda k: (-int(rows[k].get("shortfall_cents") or 0), k))
        why = None
        if keep is None and ev(fid).get("answered_in_part"):
            # NEW-1: a claim its payer answered in part is about EMA's lines, and so is the denial item of a line left unpaid
            # (its lines, not its first code alone, and with no claim id where EMA's A/R never named one): each line has a
            # denial item, one listed first, else one a person decided on
            mine, sent = on_ema_lines(f, ev(fid)), sent_on(ev(fid))
            by_line = {}
            for key in mine:
                c = [k for k in on_line.get(key, ()) if k not in under and (listed(k) or decided_there(rows[k], sent))]
                if c:
                    by_line[key] = min(c, key=lambda k: (not listed(k), -int(rows[k].get("shortfall_cents") or 0), k))
            if mine and len(by_line) == len(mine):
                keep = min(set(by_line.values()), key=lambda k: (not listed(k), -int(rows[k].get("shortfall_cents") or 0), k))
                if not listed(keep):
                    why = PERSON_WORDS.format(what=KEEPER_WORDS.get(rows[keep].get("signal") or "") or KEEPER_WORDS["denial"],
                                              keep=keep, how=decided_there(rows[keep]))
        if keep:
            wait(fid, keep, why)
    _second_bill_once(rows, ev, listed, may_wait, wait, under)
    _newer_answer_once(rows, ev, listed, may_wait, wait, under, one_payer)
    _whole_claim_once(rows, ev, listed, may_wait, wait, under, one_payer)
    _one_unit_once(rows, ev, conn, listed, may_wait, wait, under)
    _overpaid_once(rows, ev, got, listed, may_wait, wait)
    if conn is not None:
        _one_line_once(rows, got, conn, listed, may_wait, wait, under)
    return len(under)


def _second_bill_once(rows: dict, ev, listed, may_wait, wait, under: dict) -> None:
    """S4: the bill to a visit's second payer, and the claim that went to that payer and nobody answered, are one share. The
    claim keeps it: it was sent, so what is left to do is to ask the payer about it, never to bill it. So does the claim made for
    that payer that never left EMA (NOT_SENT): it is the bill to send. A person's decision on the claim (let go, lost, paid:
    decided_there) covers the share too, so the bill is no new work after it. A bill a person works is never put away: the claim
    waits under it when each of the claim's lines has such a bill."""
    from .states import _from_second

    def ema_claim(f: dict) -> Any:
        return f.get("ema_link") if f.get("signal") == "NOT_SENT" else ev(f["finding_id"]).get("visit_ema_claim") if f.get("signal") == "NO_ANSWER" else None
    bills: dict[tuple, list] = defaultdict(list)            # (EMA's claim or the bill, date, code) -> the bills to its second payer
    for fid in sorted(rows):
        f = rows[fid]
        if f.get("signal") != "SECONDARY_NOT_BILLED" or not listed(fid) or fid in under:
            continue
        for who in (f.get("ema_link"), _bill(f.get("patient_control_number"))):
            for code in {f.get("procedure_code"), f.get("original_procedure_code")} if who else ():
                bills[(str(who), str(f.get("service_date") or "")[:10], str(code or ""))].append(fid)
    for fid in sorted(rows) if bills else ():
        f = rows[fid]
        if ema_claim(f) is None or f.get("stale") or fid in under or int(f.get("shortfall_cents") or 0) <= TOLERANCE_CENTS:
            continue
        how = None if listed(fid) else decided_there(f, sent_on(ev(fid)))
        if not how and not listed(fid):
            continue
        by_line = []
        for x in ev(fid).get("lines") or ():
            if isinstance(x, (list, tuple)) and len(x) > 1:
                there = {b for who in (ema_claim(f), _bill(f.get("patient_control_number"))) if who
                         for b in bills.get((str(who), str(x[1] or "")[:10], str(x[0])), ())}
                by_line.append([b for b in sorted(there) if b not in under
                                and _from_second(rows[b], f.get("payer_group"), ev(b).get("second_payer"))])
        worked = [[b for b in bs if not may_wait(b)] for bs in by_line]
        if worked and all(worked) and may_wait(fid):
            wait(fid, worked[0][0])
            continue
        for b in sorted({b for bs in by_line for b in bs if may_wait(b)}):
            wait(b, fid, PERSON_WORDS.format(what=KEEPER_WORDS[f["signal"]], keep=fid, how=how) if how else None)
    # the claim to the second payer EMA shows rejected, with the shares it asks for (second_payer.rejected_claims): one row, the
    # claim to fix and send again. Where a person works a share, the claim waits under that one
    turned_back: dict[str, list] = defaultdict(list)
    for b in sorted({b for bs in bills.values() for b in bs if b not in under}):
        keep = (ev(b).get("second_rejected") or {}).get("item")
        if keep in rows and listed(keep) and keep not in under:
            turned_back[keep].append(b)
    for keep, shares in sorted(turned_back.items()):
        held = [b for b in shares if not may_wait(b)]
        if held and len(held) == len(shares) and may_wait(keep):
            wait(keep, held[0])
            continue
        for b in shares:
            if may_wait(b):
                wait(b, keep)


UNSURE_WORDS = ("Listed under {keep}: the payer answered this claim again since, and that answer's item is under \"Can't be checked\" for now. It is the "
                "same money, counted there once. This one comes back on its own if that item leaves the lists")
NEWER_ANSWER_WORDS = ("Listed under the item of the payer's earlier answer ({keep}), which a person is working: the same money on this "
                      "service, worked there and counted once. It comes back on its own if that item leaves the lists")


def _newer_answer_once(rows: dict, ev, listed, may_wait, wait, under: dict, one_payer=None) -> None:
    """P1 (22 Dec 2026): a payer's newer answer of a service it paid short before, still short, whose earlier answer's item
    a person holds (archive_rules.same_payer_paid_before, 'held_by'): the rest is one piece of work, so the newer answer's
    item waits under the person's while that one is listed, or under what they decided since the newer answer came (let go,
    lost, paid: decided_there). The same for a service the payer refused again (fold_repeat_denials: the person's item names the
    newer answer's in 'holds'): an appeal marked Sent and refused was listed twice, once as the answer to work and once as new.
    An item a person only wrote a note on waits under the newer answer instead ('noted').
    And for a claim refused as a whole (28 Dec 2026): the payer answers the appeal line by line and refuses a service again, on a line
    whose item says the same money as the claim's, which a person works or decided about since."""
    from .states import _same_payer
    one_payer = one_payer or (lambda a, b: _same_payer(rows[a].get("payer_group"), rows[b].get("payer_group")))
    held = {}                                   # the newer answer's item -> the person's
    for fid in sorted(rows):
        text = str(rows[fid].get("evidence") or "")
        if '"held_by"' in text and rows[fid].get("category") in ("underpayment", "downcoding"):
            held.setdefault(fid, (_ev(rows[fid]).get("archive_rule") or {}).get("held_by"))
        if '"holds"' in text:
            held.setdefault((_ev(rows[fid]).get("archive_rule") or {}).get("holds"), fid)
        if '"noted"' in text:
            rule = _ev(rows[fid]).get("archive_rule") or {}
            if rule.get("noted") and rule.get("new_item") in rows and rule["new_item"] != fid and may_wait(fid) and listed(rule["new_item"]):
                wait(fid, rule["new_item"])
    theirs: dict[tuple, list] = defaultdict(list)       # (bill, date, code) -> the whole claims' items a person holds
    for fid, f in rows.items():
        if f.get("signal") == "CLAIM_DENIED_UNPAID" and fid not in under and not may_wait(fid) and (listed(fid) or decided_there(f)):
            for code, day in _pairs(ev(fid).get("unpaid")):
                theirs[(_bill(f.get("patient_control_number")), day, code)].append(fid)
    for fid in sorted(rows) if theirs else ():
        f = rows[fid]
        if f.get("line_key") and _is_denial(f):
            on = str(f.get("payment_date") or "")[:10]
            mine = [k for s in _svc_keys(f) for k in theirs.get(s, ()) if str(rows[k].get("payment_date") or "")[:10] <= on and one_payer(k, fid)]
            if mine:
                held.setdefault(fid, max(mine, key=lambda k: (listed(k), str(rows[k].get("payment_date") or ""), k)))
    for fid, keep in sorted(held.items(), key=str):
        if fid not in rows or keep not in rows or keep == fid or not may_wait(fid):
            continue
        f = rows[fid]
        how = None if listed(keep) else decided_there(rows[keep], f.get("payment_date"))
        if listed(keep):
            wait(fid, keep, NEWER_ANSWER_WORDS.format(keep=keep))
        elif how and not rows[keep].get("stale"):
            wait(fid, keep, PERSON_WORDS.format(what="the item of the payer's earlier answer", keep=keep, how=how))


def _claimed(f: dict) -> int:
    """What an item claims on its line: its shortfall, or its charge where no amount was worked out (no rate on file)."""
    v = f.get("shortfall_cents")
    return max(0, int((v if v is not None else f.get("charge_cents")) or 0))


def _answered_on(f: dict, e: dict) -> str:
    """The day of the answer an item carries: its remittance's, or the status day of a rejection EMA shows."""
    return str(f.get("payment_date") or (e.get("status_as_of") if f.get("signal") == "REJECTED_PRE_PAYER" else "") or "")[:10]


def _one_line_once(rows: dict, got: dict, conn: sqlite3.Connection, listed, may_wait, wait, under: dict) -> None:
    """Q (wave 2a): the items still listed on one EMA line never claim more than the line can still be owed. A claim-level
    item takes part only where its claim has that one code. Newest answer first (then an answer over a claim nobody
    answered, then the larger amount, then the id): each item is kept while the line still holds its money; the rest
    wait under the first, the newest answer's."""
    groups: dict[tuple, list] = defaultdict(list)
    for fid, f in rows.items():
        if f.get("signal") == "CREDIT_BALANCE" or f.get("category") == "refund" or not listed(fid) or fid in under:
            continue
        link, day, code = f.get("ema_link"), str(f.get("service_date") or "")[:10], str(f.get("procedure_code") or "")
        if link is None or not day or not code:
            continue
        if not f.get("line_key") and {str(c) for c in (_ev(f).get("codes") or [code]) if c} != {code}:
            continue                                  # a claim of several codes is about more than this line
        groups[(link, day, code)].append(fid)
    many = {k: v for k, v in groups.items() if len(v) > 1}
    caps = _line_caps(conn, sorted(many))
    for key in sorted(many):
        cap = caps.get(key)
        fids = many[key]
        if cap is None or sum(_claimed(rows[k]) for k in fids) <= cap + TOLERANCE_CENTS:
            continue
        order = sorted(fids, key=lambda k: (_answered_on(rows[k], _ev(rows[k])), rows[k].get("signal") != "NO_ANSWER",
                                            _claimed(rows[k]), k), reverse=True)
        first, held = order[0], _claimed(rows[order[0]])
        for fid in order[1:]:
            cents = _claimed(rows[fid])
            if held + cents <= cap + TOLERANCE_CENTS or not may_wait(fid):
                held += cents                         # another unit's money the line still holds, or a person's item
                continue
            wait(fid, first, f"Listed under the item of this unit's newest answer ({first}): together they claimed more than "
                             f"the line can still be owed ({_usd(cap)}). Counted once there; it comes back on its own if that item "
                             "leaves the lists")


# a refusal that asks for something the practice can send leads one that says too late or sent before, on the same day
_CLOSES_THE_DOOR = frozenset({"29", "18"})
ONE_UNIT_WORDS = ("Listed under {keep}: the same service, refused more than once. That item is the newest answer's and carries the money, and its "
                  "step answers this refusal too. It comes back on its own if that item leaves the lists")


def _share_left(e: dict) -> int | None:
    """What another payer had left on the service when this one refused it, for a refusal that can bring back no more than that
    (archive_rules' 'other_payer_paid_first', detect's 'second_share'); None for any other refusal."""
    a = e.get("archive_rule")
    a = a if isinstance(a, dict) and a.get("rule") == "other_payer_paid_first" else {}
    b = e.get("second_share") if isinstance(e.get("second_share"), dict) else {}
    left = [int(v) for v in (a.get("patient_share_left_cents"), b.get("left_cents")) if isinstance(v, (int, float))]
    return max(left) if left else None


def _pairs(v) -> set[tuple[str, str]]:
    """The (code, day) pairs an item's evidence holds; none where it holds something else."""
    return {(str(x[0]), str(x[1] or "")[:10]) for x in (v if isinstance(v, (list, tuple)) else ())
            if isinstance(x, (list, tuple)) and len(x) > 1 and x[0]}


def _whole_claim_once(rows: dict, ev, listed, may_wait, wait, under: dict, one_payer) -> None:
    """W (the read of every item, 24 Dec 2026): one answer that refused a whole claim was on the list twice, as the claim (a visit and
    the add-on nobody pursues alone) and as the visit's own line, which the payer had answered under another code. The claim's item
    waits under its lines' items when each of its services has one from the same payer's same or newer answer, but for those the
    rules never pursue on their own (evidence NOT_PURSUED_ALONE, 'never_paid'), and theirs together hold the claim's money. A line
    answered under another code and allowed nothing (CODE_CHANGED and the lower levels) is refused as the others are."""
    from .detect import NOT_PURSUED_ALONE
    lines: dict[tuple, list] = defaultdict(list)
    for fid, f in rows.items():
        if f.get("line_key") and listed(fid) and fid not in under and (_is_denial(f) or f.get("category") == "downcoding" and not (
                int(f.get("paid_cents") or 0) or int(f.get("allowed_cents") or 0))):
            for k in _svc_keys(f):
                lines[k].append(fid)
    for fid in sorted(rows):
        f = rows[fid]
        if f.get("signal") != "CLAIM_DENIED_UNPAID" or f.get("line_key") or not may_wait(fid):
            continue
        e, bill, on = ev(fid), _bill(f.get("patient_control_number")), str(f.get("payment_date") or "")[:10]
        services, alone = _pairs(e.get("unpaid")), _pairs(e.get(NOT_PURSUED_ALONE))
        never = e.get("never_paid") if isinstance(e.get("never_paid"), (list, tuple, dict)) else ()
        alone |= {s for s in services if s[0] in never}
        need = services - alone
        if not need or not on or not bill:
            continue
        mine = {s: [x for x in lines.get((bill, s[1], s[0]), ()) if one_payer(x, fid) and str(rows[x].get("payment_date") or "")[:10] >= on] for s in need}
        if not all(mine.values()):
            continue
        carriers = {x for v in mine.values() for x in v}
        worth = e.get("rate_expected") if isinstance(e.get("rate_expected"), dict) else {}
        beside = sum(int(v) for k, v in worth.items() if isinstance(v, (int, float)) and tuple((str(k).split(" ") + [""])[:2]) in alone)
        if sum(_claimed(rows[x]) for x in carriers) + TOLERANCE_CENTS >= _claimed(f) - beside:
            keep = max(carriers, key=lambda k: (_claimed(rows[k]), k))
            wait(fid, keep, f"Listed under {keep}: the same answer refused each service of this claim, and each has an item of its own that says "
                            "what to do. The money is counted there once. It comes back on its own if they leave the lists")


def _one_unit_once(rows: dict, ev, conn: sqlite3.Connection | None, listed, may_wait, wait, under: dict) -> None:
    """R (the read of every item, 24 Dec 2026): two refusals of one unit are one piece of money, also where the usual prices of the
    two stay together under the line's charge, which is all _one_line_once can see. The refusals of one service (EMA's claim, date
    and code) by one company, or by whichever plans refused the share another payer left on it, are read newest answer first (on one
    day, the refusal that asks for something to send before one for late filing or a copy, then the larger). One waits under the first
      * when its line's charge, with those kept, is more than EMA charges for the service: each refused the whole line;
      * when it refuses the share another payer left, another plan refused that share too, and with those kept it asks for more than
        was left: the most any item's share says, or the most one plan's own items ask for (two lesions, each its own line's share);
      * when one plan refused the share twice and EMA's line still holds money, but less than its items ask for together. What EMA
        took off for a refusal counts as still there (the owner's rule 2), and a line it closed says nothing of how many there were.
    Two units each refused once stay two items, as do two lesions one plan refused, each its own share (detection tells a share it
    refused again from another lesion's), and an item a person works never waits."""
    groups: dict[tuple, list] = defaultdict(list)
    for fid, f in rows.items():
        if listed(fid) and fid not in under and f.get("line_key") and _is_denial(f):
            claim, day, code = f.get("ema_link") or _bill(f.get("patient_control_number")), str(f.get("service_date") or "")[:10], f.get("procedure_code")
            if claim and day and code:
                groups[(claim, day, str(code), "share" if _share_left(ev(fid)) is not None else
                        _company_of(f.get("payer_group"), f.get("payer_name")))].append(fid)
    many = {k: v for k, v in groups.items() if len(v) > 1}
    lines = _line_money(conn, sorted({k[:3] for k in many}, key=str)) if many and conn is not None else {}
    for key in sorted(many, key=str):
        order = sorted(many[key], key=lambda k: (_answered_on(rows[k], {}), str(rows[k].get("carc") or "") not in _CLOSES_THE_DOOR,
                                                 _claimed(rows[k]), k), reverse=True)
        line, still = lines.get(key[:3], (0, 0))
        plan, left = {k: _company_of(rows[k].get("payer_group"), rows[k].get("payer_name")) for k in order}, None
        if key[3] == "share":
            asked = Counter()
            for k in order:
                asked[plan[k]] += _claimed(rows[k])
            left = max([*asked.values(), *(_share_left(ev(k)) or 0 for k in order)])
        first, kept = order[0], [order[0]]
        for fid in order[1:]:
            unit, cents = int(rows[fid].get("charge_cents") or 0), _claimed(rows[fid])
            # (past the line's charge by more than half a unit: two units billed at a rounded price are two)
            again = bool(line) and unit > 0 and sum(int(rows[k].get("charge_cents") or 0) for k in kept) + unit > line + unit // 2
            if not again and left is not None:
                own = [k for k in kept if plan[k] == plan[fid]]
                again = sum(_claimed(rows[k]) for k in kept) + cents > left + TOLERANCE_CENTS \
                    or bool(own) and 0 < still < sum(_claimed(rows[k]) for k in own) + cents - TOLERANCE_CENTS
            if again and may_wait(fid):
                wait(fid, first, ONE_UNIT_WORDS.format(keep=first))
            else:
                kept.append(fid)


def _line_money(conn: sqlite3.Connection, keys: list[tuple]) -> dict[tuple, tuple[int, int]]:
    """(what EMA charges, what it still shows open with what it took off for a refusal) for each service (link, day, code), its voided
    and duplicate lines (flags 1 and 16) left out. 0 open where the line's balance is closed: what it took off says no more then."""
    out: dict[tuple, tuple[int, int]] = {}
    try:
        for link, day, code in keys:
            r = conn.execute("""SELECT SUM(COALESCE(charges, 0)), SUM(COALESCE(balance, 0)), SUM(COALESCE(nonroutine, 0)) FROM ema_lines
                                WHERE link = ? AND substr(svc, 1, 10) = ? AND cpt = ? AND (COALESCE(flags, 0) & 17) = 0""",
                             (link, day, code)).fetchone()
            if r and r[0]:
                balance = int(r[1] or 0)
                out[(link, day, code)] = int(r[0]), balance + max(0, int(r[2] or 0)) if balance > 0 else 0
    except sqlite3.Error as exc:
        from . import runlog
        runlog.caught(exc, "once.line_money", level="warning")
    return out


def _line_caps(conn: sqlite3.Connection, keys: list[tuple]) -> dict[tuple, int]:
    """What each EMA line (link, day, code) can still be owed: the larger of its open balance and its charges less every
    insurer's and the patient's payments. A balance EMA wrote off is still money a denial can recover (the owner's rule 2),
    so the open balance alone is never the cap. Voided and duplicate lines (flags 1 and 16) are left out, as everywhere."""
    out: dict[tuple, int] = {}
    try:
        for link, day, code in keys:
            r = conn.execute("""SELECT COUNT(*), SUM(COALESCE(balance, 0)),
                                       SUM(COALESCE(charges, 0) - COALESCE(ins_paid, 0) - COALESCE(pat_paid_joined, 0))
                                FROM ema_lines WHERE link = ? AND substr(svc, 1, 10) = ? AND cpt = ? AND (COALESCE(flags, 0) & 17) = 0""",
                             (link, day, code)).fetchone()
            if r and r[0]:
                out[(link, day, code)] = max(int(r[1] or 0), int(r[2] or 0))
    except sqlite3.Error as exc:
        from . import runlog
        runlog.caught(exc, "once.line_caps", level="warning")
    return out


# --------------------------------------------------------------------------------------- the -59 twin (wave 1 K4)
DISTINCT_MODIFIERS = frozenset({"59", "XE", "XS", "XP", "XU"})


def twin_paid(det, l: dict, e: tuple, code: str | None) -> bool:
    """The -59 twin: the practice billed the code twice on one claim, once with a distinct-service modifier (59, XE, XS,
    XP, XU), and the payer paid that line in the same answer while it changed or denied this one. The payment event `e`
    (detect.paid_events: its line key at [8]) is the twin's when it is another line of this line's own claim, billing the
    same code (as paid or as billed) with such a modifier, while this line carries none. detect.later_payment counts it
    as paying the service; its units check still needs every unit the claim billed of the code paid, so two units of one
    code (a denial and a paid -59 line both billed under it) never close on one payment."""
    if not code or e[8] == l.get("line_key") or set(l.get("modifiers_list") or ()) & DISTINCT_MODIFIERS:
        return False
    twin = next((x for x in det.lines_by_claim.get(l.get("claim_key"), ()) if x["line_key"] == e[8]), None)
    return twin is not None and bool(set(twin.get("modifiers_list") or ()) & DISTINCT_MODIFIERS) \
        and code in (twin.get("procedure_code"), twin.get("original_procedure_code"))


def refusal_repeated(det, l: dict, e: tuple, code: str | None) -> float:
    """The units the claim file billed of a service that the payer paid on one line of an answer and refused on another line of the same answer,
    for the same charge and modifiers, where that payment covers all of them: the refused line repeats the payer's earlier refusal, and
    nothing is left on it (Medicare Advantage plans answer a corrected claim so; the read of the whole list, 24 Dec 2026, $93.91). 0 where the claim
    file billed more than was paid (a second lesion), or no claim file is there to say. `e`: the payment (detect.paid_events)."""
    if not code or e[8] == l.get("line_key"):
        return 0
    paid = next((x for x in det.lines_by_claim.get(l.get("claim_key"), ()) if x["line_key"] == e[8]), None)
    if paid is None or paid.get("procedure_code") != code or paid.get("charge_cents") != l.get("charge_cents") \
            or set(paid.get("modifiers_list") or ()) != set(l.get("modifiers_list") or ()):
        return 0
    from .archive_rules import claim_file_units
    from .codes import component_of
    sent = claim_file_units(det.conn, _bill(l.get("patient_control_number")), code, l.get("service_date"), component_of(l.get("modifiers_list")),
                            cache=det.__dict__.setdefault("_billed_837", {}), lines=1)
    return sent if 0 < sent <= det.paid_units_of(paid) else 0


# ------------------------------------------------------------- the visit paid on another claim (K16), a complication
# inside a surgery's global period (K15)
NOT_PROCEDURES = frozenset({"G2211", "99024", "99211", "36415"})     # a visit's add-ons and a blood draw: no procedure
COMPLICATION_CODES = frozenset({"10140", "10180", "12020", "12021", "13160"})   # a wound's complication: drained, closed again
RETURN_MODIFIERS = frozenset({"78", "79"})


def _person_lines(conn, f: dict, lo: str, hi: str) -> list[dict]:
    """The 835 lines of the item's patient (detection's same person: the member record by its core, and the name; the
    record is matched, never shown) with dates of service from lo to hi, no reversals. 'paid' is what still stands of each
    payment (_taken_of): one the payer took back pays nothing, so it is never the proof that a visit was paid."""
    from .states import _cols, _same_patient_rows, _table
    if not f.get("claim_key") or not lo or not hi or not _table(conn, "claims") or not _table(conn, "lines"):
        return []
    lcols, ccols = _cols(conn, "lines"), _cols(conn, "claims")
    if "patient_id" not in ccols or "service_date" not in lcols:
        return []
    npi = "COALESCE(l.rendering_provider_npi, c.rendering_provider_npi)" if "rendering_provider_npi" in lcols and "rendering_provider_npi" in ccols \
        else ("c.rendering_provider_npi" if "rendering_provider_npi" in ccols else "NULL")
    alw = "l.allowed_cents" if "allowed_cents" in lcols else "NULL"
    mods = "l.modifiers" if "modifiers" in lcols else "NULL"
    rows = _same_patient_rows(
        conn, f["claim_key"],
        f"""SELECT c.patient_control_number, c.claim_status_code, l.procedure_code, {mods}, l.paid_cents, {alw}, {npi}, l.service_date,
                   l.line_key, l.payment_date, c.patient_id, c.patient_last, c.patient_first
            FROM lines l JOIN claims c ON c.claim_key = l.claim_key JOIN transactions t ON t.transaction_key = c.transaction_key
            WHERE l.service_date >= ? AND l.service_date <= ? AND COALESCE(t.superseded, 0) = 0 AND rw_member_core(c.patient_id) = ?""",
        (lo, hi))
    keys = ("pcn", "status", "code", "mods", "paid", "allowed", "npi", "svc", "line_key", "date")
    out = [dict(zip(keys, r)) for r in rows if str(r[1] or "") != "22"]
    gone = _taken_of(conn, [x["line_key"] for x in out if (x["paid"] or 0) > 0])
    return [dict(x, paid=max(0, (x["paid"] or 0) - gone[x["line_key"]])) if gone.get(x["line_key"]) else x for x in out]


def _taken_of(conn, line_keys: list) -> dict[str, int]:
    """What the payer took back of each of these payments, as the run's ledger paired it (detect._save_taken): its reversals,
    and its recoupments that no item of their own carries (a listed takeback is worked there, so the payment still answers the
    service's other items: the same money is never worked twice), less what it sent back of a reversed one."""
    from .states import _cols, _table
    out: dict[str, int] = defaultdict(int)
    back = "reversed_cents - COALESCE(back_cents, 0)" if "back_cents" in _cols(conn, "ledger_reversed") else "reversed_cents"
    for table, cents, where in (("ledger_taken", "taken_cents", " AND COALESCE(listed, 0) = 0"), ("ledger_reversed", back, "")):
        if not _table(conn, table):
            continue
        for i in range(0, len(line_keys), 500):
            part = line_keys[i:i + 500]
            for lk, n in conn.execute(f"SELECT line_key, {cents} FROM {table} WHERE line_key IN ({','.join('?' * len(part))}){where}", part):
                out[lk] += int(n or 0)
    return out


def _mods(v: Any) -> set[str]:
    try:
        got = json.loads(v) if isinstance(v, str) and v.startswith("[") else (v or [])
    except ValueError:
        got = []
    return {str(m).strip().upper() for m in (got if isinstance(got, list) else str(v).split(",")) if str(m).strip()}


def visit_paid_elsewhere(fx: dict, put) -> dict | None:
    """K16: an office visit denied as bundled or a duplicate (CO-97, CO-18) with no procedure that day on any of the
    patient's claims, while another claim of the same patient, day and rendering clinician has an office visit paid. One
    office visit per clinician per day is payable: the visit is paid. Done, the paid line as proof; where the denied code
    is the higher level, the words name the difference, owed only if the note supports the higher level (then the paid
    claim is corrected). None otherwise."""
    from .codes import EM_CODES, EM_LEVEL
    f = fx["item"]
    conn = fx.get("_conn")
    code, svc = f.get("procedure_code"), str(f.get("service_date") or "")[:10]
    if conn is None or code not in EM_CODES or str(f.get("carc") or "") not in ("97", "18") or (f.get("paid_cents") or 0) > 0 \
            or not f.get("rendering_provider_npi") or not svc:
        return None
    if {"second_share", "asked_share"} & set(_ev(f)):
        return None                     # (a payer asked for the share another one left of the visit: that one's payment is no answer to it)
    day = _person_lines(conn, f, svc, svc)
    if any(x["code"] and x["code"] not in EM_CODES and x["code"] not in NOT_PROCEDURES for x in day):
        return None                     # a procedure that day: whether the visit is separate is the modifier's question
    paid = [x for x in day if x["code"] in EM_CODES and x["pcn"] != f.get("patient_control_number") and (x["paid"] or 0) > 0
            and str(x["status"] or "") in ("1", "19") and x["npi"] == f.get("rendering_provider_npi")]
    if not paid:
        return None
    x = max(paid, key=lambda r: (EM_LEVEL.get(r["code"], 0), r["paid"] or 0, r["line_key"] or ""))
    text = (f"Paid on another claim: {x['code']} for the same patient, day and clinician was paid {_usd(x['paid'])} on "
            f"{str(x['date'] or '')[:10]}; one office visit per clinician per day is payable")
    if EM_LEVEL.get(code, 0) > EM_LEVEL.get(x["code"], 0):
        diff = max(0, int(f.get("expected_cents") or 0) - int(x["allowed"] or x["paid"] or 0))
        text += (f". The difference to {code} ({_usd(diff)}) is owed only if the note supports {code}: then correct the paid "
                 "claim")
    return put("done", "visit_paid_other_claim", text, [{"source": "835", "kind": "proof", "date": str(x["date"] or "")[:10] or None,
                                                         "text": text}])


def inside_global(fx: dict, put) -> dict | None:
    """K15: a wound complication's care (drained or closed again: COMPLICATION_CODES) denied inside the global period of a
    surgery the patient had paid (its global days, 10 or 90, from the surgery's date), by any clinician of the practice,
    with no return-to-the-operating-room modifier (78, 79) on it. That care is part of the surgery's fee: no separate
    payment is owed. Done, the surgery's payment as proof, the period named. None otherwise."""
    from datetime import date, timedelta
    from .codes import GLOBAL_DAYS
    f = fx["item"]
    conn = fx.get("_conn")
    code, svc = f.get("procedure_code"), str(f.get("service_date") or "")[:10]
    if conn is None or code not in COMPLICATION_CODES or f.get("category") not in ("denial", "bundling") or (f.get("paid_cents") or 0) > 0 \
            or _mods(f.get("modifiers")) & RETURN_MODIFIERS or not svc:
        return None
    try:
        lo = (date.fromisoformat(svc) - timedelta(days=90)).isoformat()
    except ValueError:
        return None
    best = None
    for x in _person_lines(conn, f, lo, svc):
        g = GLOBAL_DAYS.get(x["code"] or "", 0)
        if g not in (10, 90) or (x["paid"] or 0) <= 0 or str(x["status"] or "") not in ("1", "19", "2", "3") or x["code"] == code:
            continue
        try:
            start = date.fromisoformat(str(x["svc"])[:10])
        except ValueError:
            continue
        if start.isoformat() < svc <= (start + timedelta(days=g)).isoformat():
            if best is None or (str(x["svc"]), x["line_key"] or "") > (str(best["svc"]), best["line_key"] or ""):
                best = dict(x, global_days=g)
    if best is None:
        return None
    other = "another clinician" if best["npi"] and best["npi"] != f.get("rendering_provider_npi") else "the same practice"
    text = (f"Inside the {best['global_days']}-day global period of {best['code']} ({other}, done {str(best['svc'])[:10]}, paid "
            f"{_usd(best['paid'])}): a complication's care is part of that surgery's fee, payable only as a return to the "
            "operating room (modifier 78)")
    return put("done", "inside_global_period", text, [{"source": "835", "kind": "proof", "date": str(best["date"] or "")[:10] or None,
                                                       "text": text}])


# ------------------------------------------------------------------------------ C03: a credit sized from the 835s
POSTING_GAP_RULE = "credit_posting_gap"   # EMA's credit is its own postings' doing: fix the posting, nobody is owed
SECOND_PAYING = ("2", "3")


def _claim_index(det) -> dict:
    """The run's 835 lines by the bill EMA's lines carry (ema_reports.bill_of_claim), built once per run."""
    idx = det.__dict__.get("_once_claim_lines")
    if idx is None:
        from .ema_reports import bill_of_claim
        idx = defaultdict(list)
        for l in det.lines:
            idx[bill_of_claim(l.get("patient_control_number"))].append(l)
        det._once_claim_lines = idx
    return idx


def _left_on_patient(det, lines: Iterable[dict], claim: Any = None) -> int:
    """What an answer's lines put on the patient: every amount under their group (PR), whatever its reason, but where it only asks for something
    (another insurer first, the patient's own answer, a paper: Detector._asks_under_patient): that decides nothing and leaves them no share.
    `claim`: what stands beside that claim as a whole, on none of its lines, instead."""
    adj, whole = getattr(det, "adj", None) or {}, getattr(det, "claim_adj", None) or {}
    asks = getattr(det, "_asks_under_patient", None)
    lines = list(lines)
    if claim is not None:
        rows = whole.get(claim, ())
        return 0 if asks and any(asks(l, rows) for l in lines) else sum(int(a or 0) for g, _rc, a in rows if g == "PR")
    return sum(int(a or 0) for l in lines for rows in [adj.get(l.get("line_key"), ())] if not (asks and asks(l, rows))
               for g, _rc, a in rows if g == "PR")


def _standing_of(ledger: dict | None, l: dict) -> int:
    """What is left of a payment line once its payer's takebacks are applied: detect.standing leaves out a payment taken
    back in full, so a line it does not hold holds nothing (it was read as the amount it paid: M3, sweep 3, 3 Dec 2026).
    Its amount only where no ledger was built."""
    paid = int(l.get("paid_cents") or 0)
    if ledger is None:
        return paid
    return min(paid, int(ledger.get(l.get("line_key"), 0) or 0))


def credit_by_835(det, link: Any, keys: Iterable[tuple], credit: int, patient_paid: int, shared: Any = None) -> dict | None:
    """C03: the credit EMA shows on a claim (`credit`, cents above zero) sized from the payers' 835s. For each payer company
    and service (bill, day, code) of the claim's EMA lines: what its paying processings still hold after every recoupment
    (detect.standing) against what its newest processing of the service paid; more is its overpayment (the same payment
    made twice and never taken back). The patient's share is what the first payer's newest answer put on them (every
    group PR amount, whatever its reason: a deductible, coinsurance or copay, and a service not covered, PR-96, 204 or 27,
    all theirs to pay) less what second payers paid of it; the patient's payments above it are theirs to get back, never
    sized above EMA's credit (the independent check of 2 Dec 2026). What is left of EMA's credit is a posting EMA made
    that nobody is owed ('posting_gap_cents').
    None (today's sizing stands) where the 835s cannot size it: insurer money in EMA no 835 on file carries (a hand-keyed
    payment, a plan that sends no 835), or a refund EMA shows was sent, a line no first payer's 835 answered, the patient's
    payments shared with other claims, a second payer paying above the share the first payer left (the owner's question of 2 Dec 2026: Medicaid
    paying up to its own allowed is not decided here), a reversal on the services (which payment stands is the correction
    netting's question), a payer's payments of other amounts or a newest answer of $0 beside a payment (an increment, a
    repricing, a reprocessing: not the same payment twice), or money received above what the first payer's newest answer
    allowed that none of this assigns (two payers paying one share), or a second payer that paid reading the patient's share
    otherwise than the first payer's share less its payment, or the patient's payments above the share read above EMA's
    credit (the patient's payments are EMA's own numbers: EMA holds less of them than the 835s read, so a posting of its
    own still stands against them and the 835s cannot say which)."""
    keys = {(b, str(s_ or "")[:10], str(c)) for b, s_, c in keys or () if b and s_ and c}
    if credit <= TOLERANCE_CENTS or not keys or shared:
        return None
    idx = _claim_index(det)
    ledger = getattr(det, "standing", None)
    adj = getattr(det, "adj", None) or {}
    procs: dict[tuple, dict[str, list]] = defaultdict(lambda: defaultdict(list))     # (company, service) -> claim key -> lines
    names: dict[str, tuple] = {}
    sent: dict[str, set] = defaultdict(set)            # company -> the payer names its 835s carry
    for b in sorted({k[0] for k in keys}):
        for l in idx.get(b, ()):
            day = str(l.get("service_date") or "")[:10]
            k = next(((b, day, c) for c in (str(l.get("procedure_code") or ""), str(l.get("original_procedure_code") or ""))
                      if (b, day, c) in keys), None)
            if k is None:
                continue
            if l.get("claim_status_code") == "22":
                # a reversal: some payers send its lines without the amounts they take back, so which payment stands is the
                # correction netting's question (K10), never sized here
                return None
            comp = _company_of(l.get("payer_group"), l.get("payer_name"))
            procs[(comp, k)][str(l.get("claim_key") or l.get("line_key"))].append(l)
            names.setdefault(comp, (l.get("payer_group") or l.get("payer_name") or comp, l.get("payer_kind")))
            if l.get("payer_name"):
                sent[comp].add(str(l["payer_name"]))
    gross: dict[str, int] = defaultdict(int)
    over: dict[str, int] = defaultdict(int)
    share: dict[tuple, int] = {}
    second: dict[tuple, int] = defaultdict(int)
    newest_first: dict[tuple, tuple] = {}
    received = int(patient_paid or 0)                  # every payer's money still standing and the patient's
    second_pr: dict[tuple, int] = {}
    lines_of: dict[str, list] = {}
    for (comp, k), by_claim in procs.items():
        lines = [l for v in by_claim.values() for l in v]
        paying = [l for l in lines if l.get("claim_status_code") in PAYING and (l.get("paid_cents") or 0) > 0]
        gross[comp] += sum(int(l.get("paid_cents") or 0) for l in paying)
        # its newest processing of the service that is an answer: a copy's denial (CO-18 or B13 alone: the claim sent again,
        # denied as a duplicate of one it answered) leaves the answer it repeats standing
        answers = [c for c in by_claim if not _copy_denial(by_claim[c], adj)] or list(by_claim)
        paid_by = {c: sum(int(l.get("paid_cents") or 0) for l in by_claim[c] if l.get("claim_status_code") in PAYING) for c in answers}
        ck = max(answers, key=lambda c: (max(_when(l) for l in by_claim[c]), c))
        last = by_claim[ck]
        final = paid_by[ck]
        payments = [paid_by[c] for c in answers if paid_by[c] > 0]
        if payments and (final <= 0 or max(payments) - min(payments) > TOLERANCE_CENTS):
            # its newest answer paid nothing while an older payment stands, or two payments of other amounts (an increment, a
            # repricing): not the same payment twice, so not sized here
            return None
        # each payment as it still stands after a recoupment the posting ledger applied (never above what it paid; a payment
        # taken back in full holds nothing: M3, sweep 3, 3 Dec 2026)
        held = sum(_standing_of(ledger, l) for l in paying)
        over[comp] += max(0, held - final)
        received += held
        if any(l.get("claim_status_code") in ("1", "19") for l in last):
            # every PR amount is the patient's to pay: counting only the cost share (1, 2, 3, 187) read a non-covered
            # service the patient paid (PR-96, 204, 27) as their overpayment (the independent check of 2 Dec 2026)
            pr = _left_on_patient(det, last)
            # an answer that paid or left a share says what the patient owes; a refusal that leaves them nothing does not
            # take that back, whoever sent it and whenever (24 Dec 2026)
            rank = (final > 0 or pr > 0, max(_when(l) for l in last))
            if k not in newest_first or rank > newest_first[k][0]:
                newest_first[k] = (rank, pr, final, ck)
                lines_of[ck] = last
        elif any(l.get("claim_status_code") in SECOND_PAYING for l in last):
            second[k] += final
            if final > 0:
                # what a second payer that paid says is left on the patient
                second_pr[k] = second_pr.get(k, 0) + _left_on_patient(det, last)
    if any(k not in newest_first for k in keys):
        return None                                    # a line no first payer's 835 answered: its share is not known
    for k in keys:
        share[k] = newest_first[k][1]
        if second[k] > share[k] + TOLERANCE_CENTS:
            return None                                # a second payer paid above the share left (the owner's question)
        if k in second_pr and abs(share[k] - second[k] - second_pr[k]) > TOLERANCE_CENTS:
            return None                                # the second payer's own answer reads the patient's share otherwise
    try:
        ema = det.conn.execute("""SELECT payer_group, payer, SUM(COALESCE(ins_paid, 0)) FROM ema_line_payments WHERE link = ?
                                  GROUP BY payer_group, payer""", (link,)).fetchall()
        sent_back = det.conn.execute("""SELECT 1 FROM ema_line_payments WHERE link = ? AND trace_key IS NULL AND COALESCE(in_835, 0) = 0
                                        GROUP BY payer_group, payer, check_no HAVING SUM(COALESCE(ins_paid, 0)) < ?""",
                                     (link, -TOLERANCE_CENTS)).fetchone()
    except sqlite3.Error as exc:
        from . import runlog
        runlog.caught(exc, "once.credit_by_835", level="warning")
        return None
    held_ema: dict[str, int] = defaultdict(int)
    for grp, payer, cents in ema:
        held_ema[_company_of(grp, payer)] += int(cents or 0)
    if any(cents > gross.get(comp, 0) + TOLERANCE_CENTS for comp, cents in held_ema.items()):
        return None                                    # insurer money in EMA that no 835 on file carries
    if sent_back:
        return None                                    # and money that went back already, which no 835 says (25 Dec 2026: a refund
                                                       # the practice had sent and posted was asked for once more)
    payer_over = {comp: c for comp, c in over.items() if c > TOLERANCE_CENTS}
    # a share sent for the claim as a whole (a PR amount beside the claim, on no line) is theirs to pay too, once a claim
    of_claim = sum(_left_on_patient(det, lines_of[ck], ck) for ck in {newest_first[k][3] for k in keys})
    left = sum(max(0, share[k] - second[k]) for k in keys) + max(0, of_claim)
    pat_over = max(0, int(patient_paid or 0) - left)
    pat_over = pat_over if pat_over > TOLERANCE_CENTS else 0
    if pat_over > credit + TOLERANCE_CENTS:
        return None                                    # a patient's refund above EMA's credit: today's sizing (the credit)
    owed_back = sum(payer_over.values()) + pat_over
    # the first payer's newest answer: paid + share
    allowed = sum(newest_first[k][2] + newest_first[k][1] for k in keys) + max(0, of_claim)
    if received - allowed > owed_back + TOLERANCE_CENTS:
        return None                                    # money above what was owed no rule here assigns (two payers paying
                                                       # one share, a second payer's own reading of the share): not sized
    top = max(payer_over, key=lambda c: (payer_over[c], c)) if payer_over else None
    # #674 (sweep 3): the carriers of a group of many are one company here (a carrier's 835s under its old name and its new
    # one), but the payer named is a carrier, never the group's label: the one carrier of the company holding money in EMA,
    # else the one name its 835s carry; the label stays only where several carriers hold the money and the 835s cannot say
    from .detect import MANY_PAYER_GROUPS
    carriers: dict[str, dict] = defaultdict(lambda: defaultdict(int))
    for grp, payer, cents in ema:
        if grp in MANY_PAYER_GROUPS and payer:
            carriers[_company_of(grp, payer)][str(payer)] += int(cents or 0)

    def shown(comp: str) -> str:
        label = names[comp][0]
        if label not in MANY_PAYER_GROUPS:
            return label
        held = sorted(p for p, c in carriers.get(comp, {}).items() if c > TOLERANCE_CENTS)
        if len(held) == 1:
            return held[0]
        names_sent = sorted(sent.get(comp) or ())
        return names_sent[0] if len(names_sent) == 1 else label
    over_by: dict[str, int] = {}
    kinds: dict[str, list] = {}                        # each payer named -> its group and kind (refunds.claim_plans reads whose money)
    for c, v in sorted(payer_over.items()):
        over_by[shown(c)] = over_by.get(shown(c), 0) + v
        kinds.setdefault(shown(c), [names[c][0], names[c][1]])
    return {"payer_over": over_by, "payer_over_cents": sum(payer_over.values()), "payer_over_kinds": kinds,
            "payer": shown(top) if top else None, "payer_group": names[top][0] if top else None,
            "payer_kind": names[top][1] if top else None,
            "patient_over_cents": pat_over, "patient_share_cents": left, "posting_gap_cents": max(0, credit - owed_back),
            "owed_back_cents": owed_back, "processings": sum(len(v) for v in procs.values())}


def answered_here(det, key: tuple) -> bool:
    """Whether any 835 on file answers this service (bill, day, code) of a claim, under the code billed or the one sent."""
    b, day, code = key
    return any(str(l.get("service_date") or "")[:10] == str(day)[:10] and str(code) in (
        str(l.get("procedure_code") or ""), str(l.get("original_procedure_code") or "")) for l in _claim_index(det).get(b, ()))


def patient_share(det, keys: Iterable[tuple], held: Iterable[tuple]) -> tuple[int, int] | None:
    """What the patient owes of a claim by the payers' 835s, for a credit the 835s do not size (credit_by_835 gave None): (the
    share the first payer's newest answer left them on the claim's services, what is left of it after the money EMA holds of
    the other insurers), or None where it is not known. `keys`: the services (bill, day, code) of the claim's EMA lines;
    `held`: (payer group, payer, cents, the key of the 835 payment it came on or None) of the insurers' money EMA holds on it.
    EMA can name a payer otherwise than its 835s do, so an EMA name is the payer whose 835 a payment under it came on; and a
    claim has one traditional Medicare, whatever its contractor is called. Money another insurer took back pays nothing of the
    share, posted in EMA or not: of an insurer whose 835s take money back, only what still stands counts.

    Until 24 Dec 2026 the share was the largest one any answer had left, the second insurer's payment never coming off it, so
    money a patient paid beside that insurer, or above a share the payer had since made smaller, was read as an insurer's.
    A service's share is read from its newest first payer's answer (claim status 1 or 19) that still stands: a payment taken
    back in full, or an answer its payer reversed later, says nothing any more (a reversal undoes the answer whose claim number
    it carries; one that carries no answer's number, every answer before it). A refusal that leaves the patient nothing
    counts only where no answer paid or left a share. Every PR amount counts, on the line or for the claim as a whole. Not
    known: a service no first payer answered, one whose payment was taken back with no answer since, or two companies that
    each paid it as the first payer. A refusal that says only that another payer or plan has to answer (its coverage ended,
    another payer is first: _not_this_plan) sets no share where another company's answer stands: it says nothing of what the
    patient owes for the service (25 Dec 2026: a second plan's 'coverage ended' put the whole charge on the patient, and all
    they had paid was read as theirs to get back)."""
    read = _shares(det, keys, held)
    return (read["share"], read["left"]) if read else None


def _still_standing(det, lines: Iterable[dict]) -> dict:
    """What is left of each payment among these 835 lines, {line key: cents}: detect.standing, which lets the answers of a
    takeback's own day stand, since they correct what it took back. A payer that split a claim in two answers takes both back
    and pays it whole on one day: where the takeback finds nothing earlier left to take, and two answers of the service came that
    day, it undid the one of its own amount (25 Dec 2026: both were read as standing, and one was asked back)."""
    ledger, still = getattr(det, "standing", None), {}
    services: dict[tuple, tuple] = defaultdict(lambda: ([], []))        # a payer's lines of one service: its payments, its takebacks
    whole: dict[str, int] = defaultdict(int)           # an answer -> all it paid
    for l in lines:
        cents = int(l.get("paid_cents") or 0)
        k = (l.get("patient_control_number"), _day(l), str(l.get("procedure_code") or ""), _medicare_is_one(l.get("payer_group"), l.get("payer_name")))
        if l.get("claim_status_code") in PAYING and cents > 0:
            still[l.get("line_key")] = _standing_of(ledger, l)
            whole[str(l.get("claim_key"))] += cents
            services[k][0].append(l)
        elif l.get("claim_status_code") == "22" and cents < 0:
            services[k][1].append(l)
    for paid, back in services.values():
        over = -sum(int(l["paid_cents"]) for l in back) - sum(int(l["paid_cents"]) - still[l.get("line_key")] for l in paid)
        for day in sorted({_when(l) for l in back}) if over > TOLERANCE_CENTS else ():
            answers: dict[str, list] = defaultdict(list)
            for l in paid:
                if _when(l) == day and still[l.get("line_key")] > 0:
                    answers[str(l.get("claim_key"))].append(l)
            same = [ck for ck, v in answers.items() if abs(sum(still[l.get("line_key")] for l in v) - over) <= TOLERANCE_CENTS]
            if len(answers) > 1 and same:
                # (the answer that paid the whole claim is the last word: the part of it is the one undone)
                for l in answers[min(same, key=lambda ck: (whole[ck], ck))]:
                    still[l.get("line_key")] = 0
                break
    return still


def _shares(det, keys: Iterable[tuple], held: Iterable[tuple]) -> dict | None:
    """patient_share's reading: {'share', 'left', 'paid': what those newest standing first payer's answers paid, 'owed': what the
    other insurers owed beside them by the second payer's own answer, or None where it does not say, 'says': what a payer that
    answered second leaves the patient by its own answer where the two answers disagree (else 0), 'policy': what of the first
    payer's money came from a second policy with it, by its 835s, 'again': the second payer where EMA
    holds its amount once more under another insurer's name, 'firsts': the companies that gave the first answers, 'names': {EMA's
    name of a payer: the company whose 835 its payment came on}}, or None."""
    keys = {(b, str(s_ or "")[:10], str(c)) for b, s_, c in keys or () if b and s_ and c}
    if not keys:
        return None
    idx = _claim_index(det)
    still = _still_standing(det, (l for b in sorted({k[0] for k in keys}) for l in idx.get(b, ())))
    adj = getattr(det, "adj", None) or {}
    answers: dict[tuple, dict[tuple, list]] = defaultdict(lambda: defaultdict(list))     # service -> (company, claim key) -> lines
    seconds: dict[tuple, dict[tuple, list]] = defaultdict(lambda: defaultdict(list))     # the same, of the payers after the first
    undone: dict[tuple, list] = defaultdict(list)      # (service, company) -> its reversals: (day, claim key)
    sent_on: dict[str, str] = {}                       # an 835 payment's key -> the company that sent it
    stood: dict[str, int] = defaultdict(int)           # a company -> what of its 835s' payments of these services still stands
    took: dict[str, int] = defaultdict(int)            # and what it took back of them
    for b in sorted({k[0] for k in keys}):
        for l in idx.get(b, ()):
            sent_on.setdefault(str(l.get("transaction_key") or ""), _medicare_is_one(l.get("payer_group"), l.get("payer_name")))
            day = str(l.get("service_date") or "")[:10]
            k = next(((b, day, c) for c in (str(l.get("procedure_code") or ""), str(l.get("original_procedure_code") or ""))
                      if (b, day, c) in keys), None)
            if k is None:
                continue
            comp = _medicare_is_one(l.get("payer_group"), l.get("payer_name"))
            if l.get("claim_status_code") in PAYING and int(l.get("paid_cents") or 0) > 0:
                stood[comp] += still[l.get("line_key")]
                took[comp] += int(l.get("paid_cents") or 0) - still[l.get("line_key")]
            if l.get("claim_status_code") == "22":
                undone[(k, comp)].append((_when(l), str(l.get("claim_key") or "")))
            elif l.get("claim_status_code") in ("1", "19", *SECOND_PAYING):
                (seconds if l.get("claim_status_code") in SECOND_PAYING else answers)[k][
                    (comp, str(l.get("claim_key") or l.get("line_key")))].append(l)
    number = _claim_numbers(det, {ck for v in undone.values() for _d, ck in v}
                            | {ck for by in (answers, seconds) for v in by.values() for _c, ck in v}) if undone else {}

    def reversed_later(k: tuple, comp: str, ck: str, when: str) -> bool:
        known = {number.get(c) for by in (answers, seconds) for co, c in by.get(k, {}) if co == comp} - {None, ""}
        return any(day > when and (number.get(rk) not in known or number.get(rk) == number.get(ck)) for day, rk in undone.get((k, comp), ()))

    share, paid_too, firsts, claims, newest = 0, 0, set(), set(), {}
    for k in sorted(keys):
        best, paid_by, gone = None, set(), False
        for (comp, ck), lines in sorted(answers.get(k, {}).items()):
            if _copy_denial(lines, adj):
                continue                               # a copy's denial leaves the answer it repeats standing
            if _not_this_plan(lines, adj) and any(co != comp and not _not_this_plan(v, adj) for (co, _c), v in answers[k].items()):
                continue                               # another plan covers the patient: that plan's answer says the share
            paid = sum(int(l.get("paid_cents") or 0) for l in lines)
            stands = sum(still.get(l.get("line_key"), 0) for l in lines if int(l.get("paid_cents") or 0) > 0)
            when = max(_when(l) for l in lines)
            if (paid > 0 and stands <= 0) or reversed_later(k, comp, ck, when):
                gone = True
                continue
            pr = _left_on_patient(det, lines)
            of_claim = _left_on_patient(det, lines, ck)
            if paid > 0:
                paid_by.add(comp)
            rank = (paid > 0 or pr > 0 or of_claim > 0, when, ck)
            if best is None or rank > best[0]:
                best = (rank, pr, comp, ck, of_claim, paid)
        if best is None or len(paid_by) > 1 or (gone and not best[0][0]):
            return None
        share += best[1]
        paid_too += best[5]
        firsts.add(best[2])
        newest[k] = (best[0][1], best[1])
        if best[3] not in claims:
            claims.add(best[3])
            share += best[4]
    held = [(_medicare_is_one(g, p), int(c or 0), sent_on.get(str(tk or "")), str(at[0] or "")[:10] if at else "") for g, p, c, tk, *at in held or ()]
    called = {comp: by for comp, _c, by, _d in held if by in firsts}      # EMA's name -> the first payer whose 835 came under it
    beside: dict[str, list] = {}                       # another insurer, as EMA names it -> [its money, the part on no 835, its 835s' names,
    since = max((d for d, _s in newest.values()), default="")             # the part on no 835 posted since the first payer's last answer]
    for comp, c, by, posted in held:
        if called.get(comp, comp) not in firsts:
            x = beside.setdefault(comp, [0, 0, set(), 0])
            x[0], x[1], x[3] = x[0] + c, x[1] + (0 if by else c), x[3] + (c if not by and posted > since else 0)
            x[2].add(by or comp)
    money = {comp: min(c, sum(stood[b] for b in by) + max(0, paper)) if sum(took[b] for b in by) > TOLERANCE_CENTS else c
             for comp, (c, paper, by, _s) in beside.items()}
    # (a second policy with the first payer's own company pays of the share like any other insurer: its 835 says it answered second)
    policy = sum(still.get(l.get("line_key"), 0) for by in seconds.values() for (comp, _c), v in by.items() if comp in firsts
                 for l in v if int(l.get("paid_cents") or 0) > 0)
    others = max(0, sum(money.values())) + policy
    out = {"share": share, "left": max(0, share - others), "owed": None, "says": 0, "policy": policy, "paid": paid_too, "firsts": firsts,
           "names": {comp: by for comp, _c, by, _d in held if by}}

    # the second payer's own answer says what it owed and what it left the patient (25 Dec 2026: a supplement that paid its answer
    # twice made the patient's own share look paid by it, and what they rightly paid was read as theirs to get back)
    said_by: dict[str, dict[tuple, tuple]] = defaultdict(dict)     # payer -> service -> its newest answer: (day, paid, left on the patient,
    for k, by in seconds.items():                                  # lines, rank: a refusal counts only where it said nothing else)
        for (comp, ck), lines in sorted(by.items()):
            paid, pr, when = sum(int(l.get("paid_cents") or 0) for l in lines), _left_on_patient(det, lines), max(_when(l) for l in lines)
            stands = sum(still.get(l.get("line_key"), 0) for l in lines if int(l.get("paid_cents") or 0) > 0)
            if (paid > 0 and stands <= 0) or _copy_denial(lines, adj) or reversed_later(k, comp, ck, when):
                continue                               # taken back, or a copy's denial
            rank = (paid > 0 or pr > 0, when, ck)
            if k not in said_by[comp] or rank > said_by[comp][k][4]:
                said_by[comp][k] = (when, paid, pr, lines, rank)
    for by in (said_by[comp] for comp in firsts if comp in said_by):
        if sum(x[1] + x[2] for x in by.values()) - sum(newest[k][1] for k in by) > TOLERANCE_CENTS:
            out["says"] = max(out["says"], sum(x[2] for x in by.values()))      # that second policy answered as if it were the first
    paying = [comp for comp, by in said_by.items() if comp not in firsts and any(x[4][0] for x in by.values())]
    said = said_by[paying[0]] if len(paying) == 1 else {}
    shared = [k for k in keys if newest[k][1] > TOLERANCE_CENTS or k in said]
    if not said or any(k not in said for k in shared):
        return out                                     # no second payer's 835, more than one, or a share it never answered
    comp = paying[0]
    # (of the claim as a whole: a payer can spread its payment over the services otherwise than the share)
    asked, paid, pr = (sum(x) for x in zip(*((newest[k][1], said[k][1], said[k][2]) for k in shared)))
    # the first payer's older answers of each service, those taken back since included: a second payer's answer can be to one of them
    older = {k: [(when, own) for when, own in ((max(_when(l) for l in v), _left_on_patient(det, v)) for (co, _c), v in answers[k].items()
                                               if co in firsts and not _copy_denial(v, adj)) if when <= said[k][0]] for k in shared}
    replaced = [max((x for x in older[k] if x != newest[k]), default=None) for k in shared]
    if all(said[k][0] >= newest[k][0] for k in shared) and (abs(paid + pr - asked) <= TOLERANCE_CENTS or None in replaced
                                                            or abs(paid + pr - sum(x[1] for x in replaced)) > TOLERANCE_CENTS):
        if asked - paid - pr > TOLERANCE_CENTS and stood[comp] - paid > TOLERANCE_CENTS:
            return out                                 # it added to an older payment of its own: together they are its answer
        if paid + pr - asked > TOLERANCE_CENTS:
            return dict(out, says=pr)                  # it allows more than the first payer did: the two answers disagree on what the
                                                       # patient owes, and the first plan's price is what the practice agreed to
        left, due = max(0, share - paid), paid
    else:
        # it answered an answer the first payer has taken back since, and paid once more on no 835: where the newer payment alone
        # leaves the patient what the older answer left, it paid the claim again and the older payment is the one too much
        newer = sum(s for c, (_m, _p, by, s) in beside.items() if c == comp or comp in by)
        before = [max((x for x in older[k] if x != newest[k]), default=None) for k in shared]
        if newer <= TOLERANCE_CENTS or paid <= TOLERANCE_CENTS or None in before:
            return out
        left, due = share - newer, newer
        if left < 0 or abs(left - (sum(b[1] for b in before) - paid)) > TOLERANCE_CENTS:
            return out
    # money of a third insurer pays what the second left, but the second's own amount once more is its payment again under another name
    third = max(0, sum(m for c, m in money.items() if c != comp and comp not in beside[c][2]))
    again = comp if third > TOLERANCE_CENTS and abs(third - due) <= 1 else None
    third = 0 if again else min(third, left)
    return dict(out, left=left - third, owed=due + third, again=again)


def _not_this_plan(lines: list, adj: dict) -> bool:
    """A refusal that paid nothing and says only that another payer or plan has to answer (detect.OTHER_PAYER_CARCS)."""
    if any(int(l.get("paid_cents") or 0) for l in lines):
        return False
    from .detect import OTHER_PAYER_CARCS
    reasons = {str(rc) for l in lines for _g, rc, _a in adj.get(l.get("line_key"), ())}
    return bool(reasons) and reasons <= OTHER_PAYER_CARCS


def really_overpaid(det, keys: Iterable[tuple], held: Iterable[tuple], patient_paid: int, link: Any = None) -> dict | None:
    """What was paid on a claim beyond what it was owed, by the payers' own 835s and the patient's payments, never by EMA's
    balance: the most a refund can ask for (25 Dec 2026: write-offs EMA had posted twice were read as an insurer's money, and a
    payment of another claim posted on this one as a second payer's). {'insurers_cents', 'patient_cents': what each paid too
    much; 'received_cents': [the insurers' money, the patient's]; 'owed_cents': [what the first payer's newest standing answers
    paid, the share they left] or None where the 835s do not say it (then all that came in is the most that can go back);
    'to_post_cents': what the insurers took back that EMA still holds as paid; 'elsewhere': [[cents, day posted, the check's
    last digits, payer]], payments EMA holds here whose own 835 pays another claim; 'over_by': {a payer as the item shows it: its
    own part}, of the one first payer and of the one insurer that paid beside it, empty where EMA (`link`) or its money says that
    one may have been the one to pay first, with its takebacks EMA never posted; 'second': the proof where the second payer's own
    answer says what it owed ({'payer', 'held_cents', 'owed_cents', 'left_cents': what it left the patient, 'to_post_cents': what it
    took back that EMA still holds, and 'other_name' where EMA holds the same amount under another insurer's}) or None;
    'second_left': what the second payer's own answer leaves the patient where that is more than the share its money left, or
    None}. None where the claim's services are not known.
    `keys`, as in patient_share; `held`: its rows with the day posted and the check number after them. The insurers' money is
    what still stands of their 835s' payments on the claim's bill after every takeback (detect.standing), and what EMA holds
    that no 835 on file carries. Where a reading is in doubt it counts the money as received, so a doubt never makes a
    refund smaller: an 835 that names another claim of the same day may be this visit's under another number; a refund or a
    recoupment EMA posted comes off only where the payer's own 835s took none of this claim's payments back (it would count
    twice)."""
    held = [tuple(h) for h in held or ()]
    services = {(b, str(s_ or "")[:10], str(c)) for b, s_, c in keys or () if b and s_ and c}
    if not services:
        return None
    read = _shares(det, services, held)
    idx = _claim_index(det)
    bills, days = {k[0] for k in services}, {k[1] for k in services}
    still = _still_standing(det, (l for b in sorted(bills) for l in idx.get(b, ())))
    stands: dict[str, int] = defaultdict(int)          # a company -> what its 835s' payments of the claim still come to
    shown: dict[str, str] = {}                         # and the name the item shows it by
    took: dict[str, int] = defaultdict(int)            # and what it took back of them
    on: set[str] = set()                               # the 835 payments that answer the claim
    for b in sorted(bills):
        for l in idx.get(b, ()):
            on.add(str(l.get("transaction_key") or ""))
            if l.get("claim_status_code") in PAYING and int(l.get("paid_cents") or 0) > 0:
                comp, left = _medicare_is_one(l.get("payer_group"), l.get("payer_name")), still[l.get("line_key")]
                stands[comp] += left
                took[comp] += int(l["paid_cents"]) - left
    named = (read or {}).get("names") or {}
    for g, p, c, *_at in sorted(held, key=lambda h: (-int(h[2] or 0), str(h[1]))):
        comp = _medicare_is_one(g, p)
        shown.setdefault(named.get(comp, comp), payer_label(g, p)[0])
    elsewhere: list[list] = []
    ema: dict[str, int] = defaultdict(int)             # what EMA holds of each company's money, a payment of another claim left out
    for g, p, c, tk, *at in held:
        cents, tk = int(c or 0), str(tk or "")
        comp = _medicare_is_one(g, p)
        comp = named.get(comp, comp)
        ema[comp] += cents
        if tk and tk in on or not cents:
            continue                                   # the 835's own lines say what it paid
        if tk and cents > 0 and _of_another_claim(det, tk, bills, days):
            ema[comp] -= cents
            elsewhere.append([cents, str(at[0] or "")[:10] if at else "", str(at[1] or "").strip()[-4:] if len(at) > 1 else "",
                              payer_label(g, p)[0]])
        elif cents > 0 or took[comp] <= TOLERANCE_CENTS:
            stands[comp] += cents
    patient = max(0, int(patient_paid or 0))
    insurers = max(0, sum(stands.values()))
    # where EMA holds more of the insurers' money than stands, that is a takeback to post as far as they took money back, and
    # above that a payment EMA posted twice
    holds = sum(int(h[2] or 0) for h in held) - sum(x[0] for x in elsewhere)
    to_post = lambda stood: max(0, min(sum(took.values()), holds - stood))      # noqa: E731
    beside = {"received_cents": [insurers, patient], "elsewhere": elsewhere}
    if read is None:
        return dict(beside, insurers_cents=insurers, patient_cents=patient, owed_cents=None, to_post_cents=to_post(insurers))
    first = sum(c for comp, c in stands.items() if comp in read["firsts"]) - read["policy"]
    others = max(0, sum(c for comp, c in stands.items() if comp not in read["firsts"])) + read["policy"]
    # the first payer's money above what its newest standing answers paid, and the other insurers' above what they owed beside it
    # (their own answer where it says so, never more than the share otherwise)
    owed = read["owed"]
    firsts_over, others_over = max(0, first - read["paid"]), max(0, others - (read["share"] if owed is None else owed))
    over_by, second_said = {}, None
    one, two = ([x for x in stands if stands[x] > 0 and (x in read["firsts"]) == f] for f in (True, False))
    kept_back = lambda c: max(0, min(took[c], ema[c] - stands[c]))              # what it took back that EMA still holds  # noqa: E731
    negative = any(l.get("claim_status_code") in PAYING and int(l.get("paid_cents") or 0) < 0 for b in bills for l in idx.get(b, ()))
    if owed is not None and (others_over > TOLERANCE_CENTS or read["left"] - max(0, read["share"] - others) > TOLERANCE_CENTS):
        it = two[0] if len(two) == 1 else read["again"] if len(two) == 2 and read["again"] in two else None
        if shown.get(it):
            second_said = {"payer": shown[it], "held_cents": others, "owed_cents": owed, "left_cents": read["left"],
                           "to_post_cents": kept_back(it), **{"other_name": shown[x] for x in two if x != it and shown.get(x)}}
    if not negative and len(one) == len(two) == len(read["firsts"]) == 1 and shown.get(one[0]) and shown.get(two[0]):
        kinds = {named.get(_medicare_is_one(g, p), _medicare_is_one(g, p)): payer_label(g, p)[2] for g, p, *_x in held}
        # (an insurer whose own 835 says it answered second did not pay as a first payer, whatever it paid)
        second = any(l.get("claim_status_code") in SECOND_PAYING and _medicare_is_one(l.get("payer_group"), l.get("payer_name")) == two[0]
                     for b in bills for l in idx.get(b, ()))
        if not _another_paid_first(det, link, "medicare" if not second and kinds.get(one[0]) in ("medicare", "medicare_advantage") else None,
                                   [(two[0], kinds.get(two[0]), stands[two[0]])], read["share"]):
            over_by = {shown[one[0]]: firsts_over + kept_back(one[0]), shown[two[0]]: others_over + kept_back(two[0])}
    # (a later check that keeps back what a reversal took already takes nothing more of the newest answer: what it paid stood)
    left = read["left"] if owed is not None else max(0, read["share"] - others)
    return dict(beside, insurers_cents=firsts_over + others_over, patient_cents=max(0, patient - left), over_by=over_by, second=second_said,
                second_left=read["says"] if read["says"] - left > TOLERANCE_CENTS else None,
                owed_cents=[read["paid"], read["share"]], to_post_cents=to_post(insurers + max(0, read["paid"] - first)))


def _of_another_claim(det, tk: str, bills: set, days: set) -> bool:
    """Whether the 835 payment `tk` is on file and pays other claims only: none of its claims is one of these bills, and each says a
    day that is none of these (one of the same day may be this visit's, sent under another number; one with no day may be too)."""
    from .ema_reports import bill_of_claim
    try:
        rows = det.conn.execute("""SELECT c.patient_control_number, c.statement_from, l.service_date FROM claims c
                                   LEFT JOIN lines l ON l.claim_key = c.claim_key WHERE c.transaction_key = ?""", (tk,)).fetchall()
    except sqlite3.Error as exc:
        from . import runlog
        runlog.caught(exc, "once.another_claim", level="warning")
        return False
    return bool(rows) and all((f or d) and bill_of_claim(p) not in bills and str(f or "")[:10] not in days and str(d or "")[:10] not in days
                              for p, f, d in rows)


def _medicare_is_one(group: Any, payer: Any) -> str:
    """_company_of, with traditional Medicare's contractors as one payer: EMA can hold a claim's Medicare money under another
    contractor's name than the 835 carries, and no claim has two of them."""
    name, g, kind = payer_label(group, payer)
    return "=medicare" if kind == "medicare" and re.match(r"(?:Railroad )?Medicare\b", str(g or name or "")) else _company_of(group, payer)


def _group_kind(group: Any, payer: Any) -> str:
    """The kind of payer (medicare, supplement, commercial...) of EMA's payer group, from the payer table; by its name where
    the group is not one of the table's (a group's label is never read as a payer's name: 'Medicare Supplement carriers'
    would read as Medicare)."""
    from .codes import PAYER_RULES, normalize_payer
    kinds = {g: k for _rx, g, k in reversed(PAYER_RULES)}
    return kinds.get(str(group or "")) or normalize_payer(payer or group)[1]


def payer_label(group: Any, payer: Any) -> tuple:
    """#674 (sweep 3): the payer a credit names from EMA's money, with its payer group and kind (the item's fields): a
    carrier of a group of many carriers by its own name (the group's label names no one), any other payer by its group.
    (None, None, None) where EMA names neither."""
    if not (group or payer):
        return (None, None, None)
    from .detect import MANY_PAYER_GROUPS
    name = payer if (group in MANY_PAYER_GROUPS and payer) else (group or payer)
    return (str(name), str(group or payer), _group_kind(group, payer))


def credit_medicare_beside(det, link: Any, keys: Iterable[tuple], ins_over: int) -> tuple:
    """#674 (sweep 3): a credit whose most money in EMA is another payer's, where traditional Medicare holds money on the
    claim too. Medicare's 60 days never follow the look of who holds the most: Medicare is cleared by its own 835s and
    EMA's postings as credit_overpayer clears a first payer (with Medicare as the payer to clear), and then the one other
    insurer holding the excess above the share is named, or nobody ('check who overpaid'). Where Medicare is not cleared
    (its 835s and EMA differ, none of its 835s is on file, or a payer beside it cannot be named safely: credit_overpayer's
    guards), its 60 days stand and nobody is named. Returns (overpayer, kept): credit_overpayer's answer for Medicare, or
    Medicare's label, group and money in EMA kept; (None, None) where Medicare holds no money on the claim."""
    try:
        rows = det.conn.execute("""SELECT payer_group, payer, SUM(COALESCE(ins_paid, 0)) FROM ema_line_payments WHERE link = ?
                                   GROUP BY payer_group, payer ORDER BY 3 DESC, 1, 2""", (link,)).fetchall()
    except sqlite3.Error as exc:
        from . import runlog
        runlog.caught(exc, "once.credit_medicare_beside", level="warning")
        return None, None
    held = [(g, p) for g, p, c in rows if int(c or 0) > TOLERANCE_CENTS and _group_kind(g, p) == "medicare"]
    if not held:
        return None, None
    g, p = held[0]
    over = credit_overpayer(det, link, keys, (g, p), ins_over)
    if over:
        return over, None
    comp = _company_of(g, p)
    name, group, _kind = payer_label(g, p)
    cents = sum(int(c or 0) for g2, p2, c in rows if _company_of(g2, p2) == comp)
    return None, {"payer": name, "group": group, "ema_cents": cents, "payer_group": g, "payer_name": p}


SECOND_TO_MEDICARE = ("supplement", "tricare", "medicaid")     # kinds of plan that pay after Medicare by law


def _ema_primaries(det, link: Any) -> set | None:
    """The payer companies EMA registers as the claim's primary insurance (its lines' primary payer, grouped as EMA's
    payments are); None when they cannot be read."""
    from .ema_reports import payer_group_of
    try:
        names = [p for (p,) in det.conn.execute("SELECT DISTINCT primary_payer FROM ema_lines WHERE link = ?", (link,)) if p]
        return {_company_of(payer_group_of(det.conn, p)[0], p) for p in names}
    except sqlite3.Error as exc:
        from . import runlog
        runlog.caught(exc, "once.credit_overpayer", level="warning")
        return None


def credit_overpayer(det, link: Any, keys: Iterable[tuple], named: tuple, ins_over: int) -> dict | None:
    """M2 (sweep 3, the judged list of 3 Dec 2026): who paid a credit's insurer money too much, where EMA's first payer
    (`named`: the payer group and name holding the most money on the claim, today's guess) is cleared by its own 835s.

    It is cleared where, for every service of the claim's EMA lines, its newest answer is a first payer's (claim status 1
    or 19) dated on or after each of its reversals of the service, its payments still standing after every reversal and
    recoupment (detect.standing) add up to what those newest answers paid (a reversal sent without the amount it takes
    back, or an answer carrying its own negative line, leaves them apart), and EMA holds just that of its money on the
    claim: it paid what it said it owed, once, and EMA posted that. Then the overpayer is the one other insurer holding money on the claim
    in EMA (within a group of many carriers, each carrier by its name), where that money is above the share the first
    payer's newest answers left on the patient (every PR amount) by at least the insurers' part of the credit (`ins_over`,
    less a dollar). Where none or several others hold money, or the one holds less above the share, nobody is named
    ('payer' None: check who overpaid). Either way the cleared payer is never named, nor its clock run (Medicare's 60 days).
    None (today's naming stands) where the first payer is not cleared, or there is no ledger or no service to read, and
    where clearing it could drop Medicare's 60 days wrongly: no other insurer holds money (then only the first payer can
    have been paid too much); another Medicare payer holds money and is not the one named; a plan EMA registers as the
    claim's primary insurance holds money; or, beside Medicare as the first payer, a plan holds more than twice the share
    and not a whole number of shares (it paid as a primary plan would, and under the Medicare Secondary Payer rules
    Medicare's own payment is then the one owed back), unless it is a supplement, TRICARE or Medicaid, which pay after
    Medicare by law (sweep 3, 3 Dec 2026)."""
    if int(ins_over or 0) <= TOLERANCE_CENTS:
        return None
    first = _company_of(named[0], named[1])
    said = _first_payer_said(det, keys, first)
    if said is None or abs(said["stand"] - said["final"]) > TOLERANCE_CENTS:
        return None                        # its payments still standing are not what its newest answers paid
    final, share, answered = said["final"], said["share"], said["answered"]
    ema = _ema_money(det, link)
    if ema is None:
        return None
    from .detect import MANY_PAYER_GROUPS
    held_first = 0
    others: dict[tuple, int] = defaultdict(int)
    label: dict[tuple, tuple] = {}
    for grp, payer, cents in ema:
        comp = _company_of(grp, payer)
        if comp == first:
            held_first += int(cents or 0)
            continue
        many = grp in MANY_PAYER_GROUPS and payer
        key = (comp, payer if many else None)
        others[key] += int(cents or 0)
        label.setdefault(key, ((payer if many else grp or payer), grp or payer, _group_kind(grp, payer)))
    if abs(held_first - final) > TOLERANCE_CENTS:
        return None                        # EMA holds other than its 835s paid: today's naming stands
    holders = {k: c for k, c in others.items() if c > TOLERANCE_CENTS}
    if not holders:
        return None                        # no other insurer holds money: an insurer paid too much can only be the first payer
    one = next(iter(holders)) if len(holders) == 1 else None
    if one is not None and holders[one] - share < int(ins_over) - TOLERANCE_CENTS:
        one = None                         # it holds no more above the share than part of the credit: who paid it is not clear
    if any(label[k][2] == "medicare" for k in holders if k != one):
        return None                        # Medicare money that no rule here names: its 60 days are never dropped
    if _another_paid_first(det, link, _group_kind(named[0], named[1]), [(k[0], label[k][2], c) for k, c in holders.items()], share):
        return None                        # the first payer's own payment may be the one owed back
    named_label = named[0] or named[1] or "the first payer"
    return {"payer": label[one][0] if one else None, "group": label[one][1] if one else None, "kind": label[one][2] if one else None,
            "ema_cents": holders[one] if one else None, "share_cents": share, "answered_on": answered[:10] or None,
            "settled": {named_label: held_first},
            "holders": {label[k][0]: c for k, c in sorted(holders.items(), key=lambda kv: (-kv[1], kv[0][0], str(kv[0][1])))}}


def _first_payer_said(det, keys: Iterable[tuple], first: str) -> dict | None:
    """What a claim's first payer (the company `first`) says of its services (`keys`: bill, day, code) by its 835s: 'final', what its
    newest answers paid; 'stand', its payments still standing after every reversal and recoupment; 'share', what those answers
    put on the patient; 'answered', the day of the last one; 'negative', whether one of them carries a negative line of its
    own. An answer it reversed later says nothing any more, as patient_share reads it (24 Dec 2026: a second payment taken back
    under its own claim number left the first one standing, and the whole credit was read as money owed back). None where it
    never answered a service, its newest answer still standing is not a first payer's, or no answer of it stands."""
    keys = {(b, str(s_ or "")[:10], str(c)) for b, s_, c in keys or () if b and s_ and c}
    ledger = getattr(det, "standing", None)
    if not keys or ledger is None:
        return None
    idx = _claim_index(det)
    adj = getattr(det, "adj", None) or {}
    mine: dict[tuple, dict[str, list]] = defaultdict(lambda: defaultdict(list))    # service -> claim key -> the first payer's lines
    for b in sorted({k[0] for k in keys}):
        for l in idx.get(b, ()):
            day = str(l.get("service_date") or "")[:10]
            k = next(((b, day, c) for c in (str(l.get("procedure_code") or ""), str(l.get("original_procedure_code") or ""))
                      if (b, day, c) in keys), None)
            if k is not None and _company_of(l.get("payer_group"), l.get("payer_name")) == first:
                mine[k][str(l.get("claim_key") or l.get("line_key"))].append(l)
    turned = any(l.get("claim_status_code") == "22" for v in mine.values() for ls in v.values() for l in ls)
    number = _claim_numbers(det, {c for v in mine.values() for c in v}) if turned else {}
    final = stand = share = 0
    answered, negative = "", False
    for k in sorted(keys):
        by_claim = mine.get(k)
        if not by_claim:
            return None                    # a service it never answered: what it owed there is not known
        lines = [l for v in by_claim.values() for l in v]
        # an answer carrying its own negative line, or a reversal sent without the amount it takes back, leaves a payment
        # standing that its newest answer does not count: the standing check below refuses those
        paying = [l for l in lines if l.get("claim_status_code") in PAYING and int(l.get("paid_cents") or 0) > 0]
        when = {c: max(_when(l) for l in v) for c, v in by_claim.items()}
        revs = [(when[c], number.get(c)) for c, v in by_claim.items() if any(l.get("claim_status_code") == "22" for l in v)]
        answers = [c for c, v in by_claim.items() if not any(l.get("claim_status_code") == "22" for l in v) and not _copy_denial(v, adj)]
        # a reversal undoes the answer whose claim number it carries; one that carries no answer's number, every answer before it
        known = {number.get(c) for c in answers} - {None, ""}
        answers = [c for c in answers if not any(d > when[c] and (no not in known or no == number.get(c)) for d, no in revs)]
        if not answers:
            return None                    # every answer was taken back since: what it owes now is not known
        last = by_claim[max(answers, key=lambda c: (when[c], c))]
        if not all(l.get("claim_status_code") in ("1", "19") for l in last):
            return None                    # its newest answer is not a first payer's: the share it left is not read here
        final += sum(int(l.get("paid_cents") or 0) for l in last)
        share += _left_on_patient(det, last)
        answered = max(answered, max(_when(l) for l in last))
        negative = negative or any(int(l.get("paid_cents") or 0) < 0 for l in last)
        stand += sum(_standing_of(ledger, l) for l in paying)
    return {"final": final, "stand": stand, "share": share, "answered": answered, "negative": negative}


def _ema_money(det, link: Any) -> list | None:
    """Each insurer's money EMA holds on a claim, its takebacks taken off: (payer group, payer, cents); None when it cannot be read."""
    try:
        return det.conn.execute("""SELECT payer_group, payer, SUM(COALESCE(ins_paid, 0)) FROM ema_line_payments WHERE link = ?
                                   GROUP BY payer_group, payer ORDER BY payer_group, payer""", (link,)).fetchall()
    except sqlite3.Error as exc:
        from . import runlog
        runlog.caught(exc, "once.credit_overpayer", level="warning")
        return None


def _another_paid_first(det, link: Any, first_kind: Any, holders: Iterable[tuple], share: int) -> bool:
    """Whether another plan holding money on the claim may be the one that should have paid first, so that the first payer's own
    payment is the one paid too much. `holders`: (payer company, kind, cents) of the others. EMA registers it as the claim's primary
    insurance (Medicare paid as a second payer's should be), or that cannot be read; or, beside Medicare, it holds more than twice
    the share and not a whole number of shares: it paid as a first payer would (Medicare Secondary Payer)."""
    holders = list(holders)
    primaries = _ema_primaries(det, link)
    if primaries is None or any(comp in primaries for comp, _k, _c in holders):
        return True
    for _comp, kind, c in holders if first_kind == "medicare" else ():
        if kind in SECOND_TO_MEDICARE or c <= 2 * share + TOLERANCE_CENTS:
            continue
        m = round(c / share) if share > TOLERANCE_CENTS else 0
        if m < 1 or abs(c - m * share) > TOLERANCE_CENTS:
            return True
    return False


def credit_split(det, link: Any, keys: Iterable[tuple], named: tuple, ins_over: int, plans: dict[str, str],
                 cleared: dict | None = None, kept: bool = False, over_by: dict | None = None) -> tuple[list[list], dict | None] | None:
    """Whose money the insurers' part of a credit (`ins_over`, cents) is, where the payers' 835s did not size it (credit_by_835) and
    more than one insurer holds money on the claim in EMA (24 Dec 2026, remitwatch.refunds). `named`: (payer group, payer) of the
    one today's rules name, `plans`: {payer as the item shows it: its plan}, `cleared`: credit_overpayer's answer where the first
    payer is cleared, `kept`: Medicare is named because nothing clears it beside a payer that holds more
    (credit_medicare_beside). Returns ([[payer, cents, plan]], the proof or None), adding up to ins_over; None where all of it stays as
    today's rules name it.

    Until then one payer was named for all of it: Medicare for its own double payment and the supplement's beside it, or a
    commercial plan for its own and what Medicaid paid too much. In this order:
      - A program that pays after a member's other insurance (Medicaid, TRICARE) paid first, and an insurer that is no supplement
        paid too: the program's money comes first, up to what it paid.
      - The 835s say what each was paid too much (`over_by`, really_overpaid), and that explains all of it: each has its own part
        (25 Dec 2026: a copy of a claim answered in part left Medicare named for the supplement's money too). Where EMA's credit
        is less than what both were paid too much, a program's part comes first.
      - EMA holds more of the named payer's money than its newest answers paid (a payment made twice, or a takeback EMA never posted):
        that is its part, and the rest is the others', who paid above the share it left. Not where another plan may have been the
        one to pay first: then all of it may be the first payer's.
      - An insurer is named, its own answers do not show it was paid twice, and a program (or a plan not known) holds money too: that
        money first, up to what EMA holds of it. A doubt never makes a program's part smaller.
    No part is more than EMA holds of that payer's money, and none is a dollar or less."""
    from . import refunds
    held: dict[str, list] = {}                         # company -> [the payer as the item shows it, cents, kind]
    for grp, payer, cents in _ema_money(det, link) or ():
        n, _g, k = payer_label(grp, payer)
        x = held.setdefault(_company_of(grp, payer), [n, 0, k])
        x[1] += int(cents or 0)
    held = {comp: x for comp, x in held.items() if x[1] > TOLERANCE_CENTS}
    first, ins_over = _company_of(named[0], named[1]), int(ins_over or 0)
    if first not in held or len(held) < 2 or ins_over <= TOLERANCE_CENTS:
        return None
    name, mine_held, _kind = held.pop(first)
    plan_at = lambda n: plans.get(str(n), refunds.UNKNOWN)
    plan, beside, proof = plan_at(name), sum(x[1] for x in held.values()), None
    asks = lambda x: refunds.is_insurers(plan_at(x[0]))
    pays_last = plan in refunds.PAYS_LAST and all(asks(x) and x[2] != "supplement" for x in held.values())
    by = over_by or {}
    explained = str(name) in by and sum(by.values()) >= ins_over - TOLERANCE_CENTS
    if cleared and not pays_last and not (explained and not cleared["payer"]):
        return None
    said = None if cleared or kept else _first_payer_said(det, keys, first)
    if said and (said["negative"] or _another_paid_first(det, link, "medicare" if plan in (refunds.MEDICARE, refunds.MEDICARE_ADVANTAGE) else None,
                                                         [(comp, x[2], x[1]) for comp, x in held.items()], said["share"])):
        said = None
    own = mine_held - said["final"] if said else 0
    part = {"payer": name, "ema_cents": mine_held, "paid_cents": said["final"], "share_cents": said["share"]} if said else None
    if pays_last or kept:
        mine = min(ins_over, mine_held)
    elif explained:
        mine = int(by[str(name)])
        if refunds.is_insurers(plan) and not all(asks(x) for x in held.values()):
            mine = max(0, ins_over - (sum(by.values()) - mine))
        proof = part if own > TOLERANCE_CENTS and abs(own - mine) <= TOLERANCE_CENTS else None
    elif own > TOLERANCE_CENTS:
        mine, proof = own, part
    elif refunds.is_insurers(plan) and not all(asks(x) for x in held.values()):
        mine = ins_over - min(ins_over, sum(x[1] for x in held.values() if not asks(x)))
    else:
        return None
    mine = min(max(mine, ins_over - beside), mine_held, ins_over)
    if ins_over - mine <= TOLERANCE_CENTS:
        return ([[name, ins_over, plan]], None) if cleared else None
    if mine <= TOLERANCE_CENTS:
        mine = 0
    parts, rest = [[name, mine, plan]] if mine else [], ins_over - mine
    order = {p: i for i, p in enumerate((*refunds.GOVERNMENT, refunds.UNKNOWN))}
    for x in sorted((x for x in held.values() if not asks(x)), key=lambda x: (order.get(plan_at(x[0]), 99), -x[1], str(x[0]))):
        c = min(rest, x[1])
        if c > 0:
            parts.append([x[0], c, plan_at(x[0])])
        rest -= max(0, c)
    theirs = sorted({str(x[0]) for x in held.values() if asks(x)})
    if rest > TOLERANCE_CENTS and theirs:
        parts.append([" or ".join(theirs), rest, refunds.INSURER])
    elif rest > 0 and parts:
        parts[-1][1] += rest
    return parts, proof


COPY_REASONS = frozenset({"18", "B13"})       # a duplicate claim or service; paid before


def _copy_denial(lines: list, adj: dict) -> bool:
    """A processing that paid nothing and gave only a copy's reasons (archive_rules' copy denial): not an answer of its own."""
    if any(int(l.get("paid_cents") or 0) for l in lines):
        return False
    reasons = {str(rc) for l in lines for _g, rc, _a in adj.get(l.get("line_key"), ())}
    return bool(reasons) and reasons <= COPY_REASONS


def credit_decided(ev: dict, whole: int, res: dict, put, due: str = "", rows: list | None = None) -> dict | None:
    """states._decide's hook for a CREDIT_BALANCE item sized from the 835s (credit_by_835 on its evidence), after the
    takebacks EMA never posted, each part by whose money it is (evidence owed_to, remitwatch.refunds):
      nobody is owed anything       a posting to fix (credit_posting_gap, worth $0);
      insurers' own money, alone    nothing to send (refunds.asks_done), or, where EMA's credit is more than the 835s explain,
                                    that difference alone is the posting to fix, sized at it;
      a government program's, a plan nobody can name yet, or the patient's
                                    the refund to decide, each part named, worth what goes back; the insurers' part and the
                                    posting difference beside it.
    `rows`: the proof of a credit nothing is sent for."""
    from . import refunds
    b = ev.get("by_835")
    if not isinstance(b, dict):
        return None
    payer_over, pat_over = int(b.get("payer_over_cents") or 0), int(b.get("patient_over_cents") or 0)
    payer_over, pat_over = (x if x > TOLERANCE_CENTS else 0 for x in (payer_over, pat_over))
    gap = int(b.get("posting_gap_cents") or 0)
    if not payer_over and not pat_over:
        res["credit_cents"] = 0
        return put("work_now", POSTING_GAP_RULE,
                   f"EMA shows a credit of {_usd(whole)}, but the payers' 835s show no payer paid more than it owed and the patient "
                   f"paid no more than their share: EMA's postings differ from the 835s by {_usd(gap)}. Fix the posting; nobody is owed")
    asks, back = refunds.split(_owed_to(ev, b), payer_over)
    asked, returned = sum(c for _n, c in asks), sum(c for _n, c, _p in back)
    if asked:
        res["insurer_asks"] = refunds.asked_of(asks)
    if asked and not returned and not pat_over:
        if gap <= TOLERANCE_CENTS:
            return refunds.asks_done(res, put, f"EMA shows a credit of {_usd(whole)} on this claim", asks, list(rows or []))
        # EMA's own posting is wrong too: that is the work, and all of it
        refunds.no_clock(res)
        res["credit_cents"], res["size_cents"], res["size_by"] = 0, gap, "posting_to_fix"
        return put("work_now", POSTING_GAP_RULE,
                   f"EMA shows a credit of {_usd(whole)} on this claim, and {_usd(gap)} of it is EMA's own posting, which differs from the "
                   f"payers' 835s: fix it; nobody is owed that.{refunds.beside_words(asks)}", list(rows or []))
    many = len({n for n, _c, _p in back}) > 1
    parts = ([f"{refunds.names_of(back)} paid {_usd(returned)} more than {'they' if many else 'it'} owed ({'their' if many else 'its'} 835s)"]
             if returned else []) + ([f"the patient paid {_usd(pat_over)} more than their share"] if pat_over else [])
    unsure = any(n and p == refunds.UNKNOWN for n, _c, p in back)
    # #676: the patient's money is refunded to them, never recouped; only a payer's is refunded or recouped
    end = ("refund it to them (owner)." if not returned else
           "decide the payer's refund or recoupment and refund the patient (owner)." if pat_over else
           # its remittances do not say what kind of plan it is, and that decides whether anything is sent
           f"check what kind of plan it is. {refunds.KIND_DECIDES}" if unsure else
           "decide refund or recoupment (owner).")
    text = f"EMA shows a credit of {_usd(whole)} on this claim: {' and '.join(parts)}; {end}"
    also = refunds.beside_words(asks)
    fix = f" The other {_usd(gap)} is EMA's own posting: fix it; nobody is owed it." if gap > TOLERANCE_CENTS else ""
    if len(f"{text}{also}{fix}{due}") > 300:
        # the words of a state are cut at 300 characters: the parts that go back and the day stay whole
        also = f" Another {_usd(asked)} is an insurer's to ask for." if asked else ""
        fix = f" {_usd(gap)} is EMA's own posting." if fix else ""
        if len(f"{text}{also}{fix}{due}") > 300:
            text, also, fix, due = text + due, also, fix, ""
    res["credit_cents"], res["goes_back"], res["patient_back"] = returned + pat_over, back, pat_over
    if gap > TOLERANCE_CENTS:
        res["gap_cents"] = gap                              # the page's steps say what to correct (story._own_posting_steps)
    if asked:
        res["size_cents"], res["size_by"] = returned + pat_over, "credit_to_return"
    return put("work_now", "credit_refund", f"{text}{also}{fix}{due}".rstrip(), refunds.asked_rows(asks, ev.get("ema_as_of")))


def _owed_to(ev: dict, b: dict) -> list[list]:
    """The payers of a credit the 835s sized, each with its cents and whose money it is (evidence owed_to). An item saved before
    detection read the plans says who they are by the payer's name, group and kind alone."""
    from . import refunds
    if ev.get("owed_to"):
        return ev["owed_to"]
    kinds = b.get("payer_over_kinds") or {}
    one = [b.get("payer_group"), b.get("payer_kind")]
    return [[n, int(c or 0), refunds.plan_of(n, *(kinds.get(n) or one)[:2])] for n, c in (b.get("payer_over") or {}).items()] \
        or [[b.get("payer"), int(b.get("payer_over_cents") or 0), refunds.plan_of(b.get("payer"), *one) if b.get("payer") else refunds.UNKNOWN]]


# #700 (4 Dec 2026): an answer's reasons that never take money off what a claim is owed. Reason 23 is the earlier payer's own
# payment and adjustments, which a later payer's 835 only reports; 18 and B13 answer a copy of a claim, or a service the payer
# paid before. EMA posting any of them as an adjustment makes a credit nobody is owed.
POSTED_NOT_OWED = {"23": "the earlier payer's own payment and adjustments", "18": "a copy of a claim the payer already answered",
                   "B13": "a service the payer paid before"}


def credit_posted_off(det, link: Any, credit: int, money_in: int, charge: int, pat: int = 0, share: int | None = None) -> dict | None:
    """#700: a credit (cents above zero) the payers' 835s could not size that EMA's own postings explain. The adjustments EMA
    posted on the claim with a reason of POSTED_NOT_OWED (each code netted across the claim's lines, so a posting moved or
    taken back on another line nets out) hold the whole credit; insurance and the patient paid no more than the charge
    between them; and the patient no more than the share the 835s set, where they set it on every line. None otherwise."""
    if credit <= TOLERANCE_CENTS or money_in > charge + TOLERANCE_CENTS:
        return None
    if share is not None and pat > share + TOLERANCE_CENTS:
        return None
    try:
        rows = det.conn.execute("""SELECT svc, cpt, grp, code, payer, SUM(COALESCE(contractual,0) + COALESCE(noncontractual,0)),
                                          MIN(first_posted) FROM ema_line_reasons WHERE link = ? GROUP BY svc, cpt, grp, code, payer""",
                                (link,)).fetchall()
    except sqlite3.Error as exc:
        from . import runlog
        runlog.caught(exc, "once.credit_posted_off", level="warning")
        return None
    net: dict = defaultdict(int)
    posted: dict = defaultdict(int)
    for _s, _c, _g, code, _p, cents, _f in rows:
        net[str(code or "")] += int(cents or 0)
        posted[str(code or "")] += max(0, int(cents or 0))
    held = sum(max(0, net[c]) for c in POSTED_NOT_OWED)
    if not held or credit > held + TOLERANCE_CENTS:
        return None
    # the independent check of 4 Dec 2026: an 18 or a B13 rightly takes a copy's charge off the claim (the service was
    # answered on another claim, or paid before), so it explains a credit only when the claim was settled without it (the
    # credit is the whole of it). A credit smaller than it is money paid on the copy (the patient's, or the payer's paid
    # twice): a refund to decide as before, never nobody's money
    dup = sum(max(0, net[c]) for c in ("18", "B13"))
    if dup and credit + TOLERANCE_CENTS < dup:
        return None
    # every posting of a code still standing, its takebacks too (negative), the largest code first and its largest posting
    # at the head: what is still posted is the code's net, the part to reverse, never a posting already taken back
    out = [{"svc": s, "cpt": c, "grp": g, "code": str(code), "payer": p, "cents": int(cents or 0), "first": f}
           for s, c, g, code, p, cents, f in rows if str(code or "") in POSTED_NOT_OWED and int(cents or 0) and net[str(code or "")] > 0]
    out.sort(key=lambda r: (-net[r["code"]], r["cents"] <= 0, -abs(r["cents"]), str(r["first"] or ""), str(r["cpt"] or "")))
    stand = [c for c in POSTED_NOT_OWED if net[c] > 0]
    return {"cents": held, "rows": out[:8], "money_in_cents": money_in, "charge_cents": charge,
            "net": {c: net[c] for c in stand}, "posted": {c: posted[c] for c in stand}}


def posted_off_taken(p: dict) -> tuple[int, int]:
    """What EMA posted of credit_posted_off's reasons (before any takeback) and how much of that it took back since, in
    cents: (posted, taken back). Taken back is 0 within the tolerance."""
    held = int(p.get("cents") or 0)
    gross = sum(int(v or 0) for v in (p.get("posted") or {}).values()) or held
    back = gross - held
    return gross, back if back > TOLERANCE_CENTS else 0


def credit_posted_decided(ev: dict, whole: int, res: dict, put) -> dict | None:
    """states._decide's hook for a CREDIT_BALANCE item whose credit EMA's own postings explain (credit_posted_off on its
    evidence): a posting to fix in EMA (credit_posting_gap), nothing owed back, so no clock and no last day."""
    p = ev.get("posted_off")
    if not isinstance(p, dict) or not p.get("rows"):
        return None
    pos = [r for r in p["rows"] if int(r.get("cents") or 0) > 0]
    if not pos:
        return None
    top = pos[0]
    more = len(pos) - 1
    held = int(p.get("cents") or 0)
    gross, back = posted_off_taken(p)

    def what(r: dict) -> str:
        return "-".join(x for x in (str(r.get("grp") or ""), r["code"]) if x)

    res["credit_cents"] = 0
    res["deadline"] = res["deadline_basis"] = res["last_window"] = res["late_window"] = res["legal_deadline"] = None
    # the independent check of 4 Dec 2026: part of it taken back since, only what is still posted is reversed (reversing
    # the whole would leave the claim owing what was taken back)
    extra = ([f"and {more} more such adjustment{'s' if more > 1 else ''}, {_usd(gross)} in all"] if more else []) \
        + ([f"{_usd(back)} of it since taken back"] if back else [])
    paren = f" ({', '.join(extra)})" if extra else ""
    posting = f"{what(top)} of {_usd(top['cents'])} as an adjustment{paren}"
    why = f"that reason reports {POSTED_NOT_OWED[top['code']]}, never money off the claim"
    fix = (f"Reverse the {_usd(held)} still posted in EMA" if back else "Reverse it in EMA") + "; nobody is owed the credit"
    # the fullest words that fit the state's 300 characters (states._fit), the shortest last
    said = [f"EMA shows a credit of {_usd(whole)} on this claim only because it posted {top.get('payer') or 'a payer'}'s {posting}: {why}. {fix}",
            f"EMA shows a credit of {_usd(whole)} only because it posted {top.get('payer') or 'a payer'}'s {posting}: {why}. {fix}",
            f"EMA shows a credit of {_usd(whole)} only because it posted the payer's {posting}: {why}. {fix}",
            f"EMA's credit of {_usd(whole)} is only a payer's {what(top)} of {_usd(top['cents'])} posted as an adjustment{paren}; that "
            f"reason never takes money off a claim. {fix}"]
    text = next((x for x in said if len(x) <= 300), said[-1][:300].rsplit(" ", 1)[0])
    rows = [{"source": "production", "kind": "adjustment", "date": r.get("first"), "cents": r["cents"],
             "text": (f"EMA posted {r.get('payer') or 'a payer'}'s {what(r)} of {_usd(r['cents'])} as an adjustment" if r["cents"] > 0 else
                      f"EMA took back {_usd(-r['cents'])} of {r.get('payer') or 'a payer'}'s {what(r)} adjustment")
                     + (f" on {r['cpt']}" if r.get("cpt") else "")} for r in p["rows"]]
    rows.append({"source": "production", "kind": "money_in", "date": None, "cents": int(p.get("money_in_cents") or 0),
                 "text": f"Insurance and the patient paid {_usd(p.get('money_in_cents'))} in all, no more than the charge of "
                         f"{_usd(p.get('charge_cents'))}"})
    rows.append({"source": "production", "kind": "credit", "date": ev.get("ema_as_of"), "cents": whole,
                 "text": f"EMA shows a credit of {_usd(whole)}"})
    return put("work_now", POSTING_GAP_RULE, text, rows)
