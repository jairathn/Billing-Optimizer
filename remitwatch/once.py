"""Each dollar listed once (the owner, 1 and 2 Dec 2026: "leave items saying they need to be worked only if they actually
need to be worked"; "nothing leaves the lists in secret"). Rules only; every decision carries its proof.

The review of 1,200 Work now items found the same money listed as work it was not, or listed twice:

- A takeback that is part of a correction (wave 1 K10, wave 2a C12). A payer that pays a claim again (a corrected or
  replacement claim, its own reprocessing under another code) takes the first payment back. Before a takeback is work,
  every processing of the service day by that payer is netted (payments, reversals, recoupments): when the day still
  nets at least the payer's newest full payment, the takeback returned a duplicate (correction_net, its proof on the
  item's evidence as 'netted', decided done by takeback_settled). Where the 835s on file net short but EMA's postings
  show the takebacks posted and the newest full payment still held with nothing open, EMA's books are the proof, and
  the difference between them is named on the item (never dropped).
- A second payer's share taken back after the first payer's final answer left nothing on the patient (C12): the second
  payer owed nothing, so the takeback was correct (second_share_correct).
- One piece of work under two signals (wave 2a C10, F): a NO_ANSWER beside the payer's own denial of the service, a
  TAKEBACK beside the denial of its reprocessing or beside the credit its posted takeback made, a denial beside the
  credit balance on its line. One item carries it; the other waits under it, named, worth $0 in the totals, and is
  decided on its own again once the item carrying it leaves the lists (listed_once). A person's status on either item
  is never overwritten.

detect.py and states.py call these at small, commented hooks.
"""
from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from typing import Any, Iterable

TOLERANCE_CENTS = 100           # a dollar: rounding between a payer's processings, never a payment of its own
PAYING = ("1", "19", "2", "3")
LISTED_STATES = ("work_now", "waiting")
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


def correction_net(det, bill: str | None, days: Iterable[str | None], comp: str | None, *, pcn: str | None = None) -> dict | None:
    """K10: every processing of the service days by one payer company, netted. Payments (claim status 1, 19, 2, 3) less
    what the posting ledger took back from them (reversals, PLB recoupments: detect.standing), against the payer's newest
    full payment of each day (its newest processing that paid). At least two processings must have paid (a correction:
    an original and a corrected or replacement claim, or the payer's own reprocessing). The day nets at least that newest
    payment: the takeback returned a duplicate ({'kind': '835', ...}). Else, where EMA's postings of the bill's lines of
    those days show at least one takeback posted (a negative insurer posting from that company), hold at least the newest
    full payment from it, and leave nothing open: EMA's books are the proof ({'kind': 'ema', ...}), the difference with the
    835s named. A recoupment naming the bill that the ledger could not apply (money taken beyond the payments on file)
    stops it: the payer took more than this netting can see. None when nothing nets."""
    days = sorted({str(d)[:10] for d in days if d})
    if not bill or not days or not comp:
        return None
    from .detect import bill_of
    idx = _bill_lines(det)
    pays = [l for l in idx.get(bill, ()) if str(l.get("service_date") or "")[:10] in days and l.get("claim_status_code") in PAYING
            and (l.get("paid_cents") or 0) > 0 and (pcn is None or l.get("patient_control_number") == pcn)
            and _company_of(l.get("payer_group"), l.get("payer_name")) == comp]
    procs: dict[tuple, int] = defaultdict(int)
    when: dict[tuple, str] = {}
    for l in pays:
        k = (str(l["service_date"])[:10], l["claim_key"])
        procs[k] += int(l["paid_cents"] or 0)
        when[k] = max(when.get(k, ""), _when(l))
    if len({k[1] for k in procs}) < 2:
        return None
    for (name, _by), cents in (getattr(det, "plb_unapplied", None) or {}).items():
        if cents > 0 and bill_of(name) == bill:
            return None
    full, newest, last = 0, [], ""
    for d in days:
        mine = [k for k in procs if k[0] == d]
        if not mine:
            continue
        k = max(mine, key=lambda k: (when[k], k[1]))
        full += procs[k]
        newest.append(k)
        last = max(last, when[k])
    if full <= 0:
        return None
    standing = getattr(det, "standing", None) or {}
    net = sum(int(standing.get(l["line_key"], 0)) for l in pays)
    out = {"net_cents": net, "full_cents": full, "processings": len({k[1] for k in procs}), "newest_on": last or None,
           "paid_cents": sum(procs.values()), "days": days}
    if net >= full - TOLERANCE_CENTS:
        return dict(out, kind="835")
    ema = _ema_net(det, bill, days, comp)
    if ema and ema["held_cents"] >= full - TOLERANCE_CENTS and ema["open_cents"] <= 0 and ema["taken_cents"] > 0:
        return dict(out, kind="ema", ema_cents=ema["held_cents"], ema_taken_cents=ema["taken_cents"], gap_cents=ema["held_cents"] - net)
    return None


def _ema_net(det, bill: str, days: list[str], comp: str) -> dict | None:
    """What EMA's postings of the bill's lines of these days hold from one payer company: {'held_cents' (its insurer money,
    every posting netted), 'taken_cents' (its negative postings: the takebacks EMA posted), 'open_cents' (the lines'
    balance)}, or None where EMA has no such line (or no postings table: the serverless host reads no Production)."""
    try:
        rows = det.conn.execute(f"""SELECT link, svc, cpt, COALESCE(balance, 0) FROM ema_lines
                                    WHERE bill = ? AND substr(svc, 1, 10) IN ({','.join('?' * len(days))})""", [bill, *days]).fetchall()
        if not rows:
            return None
        held = taken = 0
        for link, svc, cpt, _bal in rows:
            for cents, grp, payer in det.conn.execute(
                    "SELECT COALESCE(ins_paid, 0), payer_group, payer FROM ema_line_payments WHERE link = ? AND svc = ? AND cpt = ?",
                    (link, svc, cpt)):
                if _company_of(grp, payer) != comp:
                    continue
                held += int(cents or 0)
                taken += -int(cents or 0) if (cents or 0) < 0 else 0
    except sqlite3.Error as exc:
        from . import runlog
        runlog.caught(exc, "once.ema_net", level="warning")
        return None
    return {"held_cents": held, "taken_cents": taken, "open_cents": sum(int(r[3] or 0) for r in rows)}


def line_netted(det, p: dict) -> dict | None:
    """correction_net for the service day of one paying line a takeback took back (detect._taken_back_items)."""
    from .detect import bill_of
    return correction_net(det, bill_of(p.get("patient_control_number")), [p.get("service_date")],
                          _company_of(p.get("payer_group"), p.get("payer_name")))


def wo_netted(det, key: tuple, payer_name: str | None) -> dict | None:
    """correction_net for every day of the claim a PLB WO names (run_aggregate_rules' recoupment listing): the claim id
    the ledger read in its reference (detect.plb_wo_keys), its bill's lines of that claim id, by the recoupment's payer."""
    from .detect import bill_of
    name = (getattr(det, "plb_wo_keys", None) or {}).get(key)
    if not name:
        return None
    bill = bill_of(name)
    comp = _company_of(None, payer_name)
    days = {l.get("service_date") for l in _bill_lines(det).get(bill, ()) if l.get("patient_control_number") == name}
    return correction_net(det, bill, days, comp, pcn=name) if days else None


def netted_words(n: dict, payer: str | None = None) -> str:
    """The proof of a takeback netted, in plain words (kept under the 300 characters a stored state basis holds)."""
    who = payer or "the payer"
    if n.get("kind") == "ema":
        return (f"Part of a correction: EMA posted the takebacks and holds {_usd(n.get('ema_cents'))} from {who} with nothing open, "
                f"its newest full payment ({_usd(n.get('full_cents'))}); the 835s on file net {_usd(n.get('net_cents'))} of "
                f"{_usd(n.get('paid_cents'))} paid. The {_usd(n.get('gap_cents'))} gap is on checks no 835 on file explains")
    return (f"Part of a correction: {n.get('processings')} processings by {who} paid {_usd(n.get('paid_cents'))}; after its "
            f"takebacks the service still nets {_usd(n.get('net_cents'))}, its newest full payment ({_usd(n.get('full_cents'))}). "
            "The takeback returned a duplicate payment")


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
    from .states import _grp_kind, standing_rows
    rows = fx["r835"]["rows"]
    me = next((x for x in rows if x.get("line_key") and x["line_key"] == f.get("line_key")), None)
    if me is None:
        return None
    svc, code, who, upto = str(me.get("svc") or "")[:10], me.get("code"), str(me.get("payer") or "").strip().upper(), str(tb["date"])[:10]
    prior = [x for x in standing_rows(rows) if x.get("line_key") and x["line_key"] != me["line_key"] and x.get("code") == code
             and str(x.get("svc") or "")[:10] == svc and str(x.get("payer") or "").strip().upper() != who
             and str(x.get("status") or "") in ("1", "19") and str(x.get("date") or "")[:10] <= upto]
    if not prior:
        return None
    x = max(prior, key=lambda r: (str(r.get("date") or ""), r.get("line_key") or ""))
    adj = x.get("adj") or []
    if int(x.get("paid") or 0) > 0 or any(g == "PR" and a > 0 for g, _c, a in adj) \
            or not any(g in ("CO", "OA", "PI") and a > 0 for g, _c, a in adj):
        return None
    said = ", ".join(sorted({f"{g}-{c}" for g, c, a in adj if g in ("CO", "OA", "PI") and a > 0}))
    text = (f"Taken back correctly: the first payer ({_grp_kind(x.get('payer'))[0]}) answered this service last on "
            f"{str(x.get('date') or '')[:10]} with {said}, nothing on the patient, so {f.get('payer_group') or 'the second payer'} "
            f"owed no share of it ({_usd(tb.get('cents'))} taken back)")
    res["appeal_block"] = "paid"
    return put("done", SECOND_RULE, text, [{"source": "835", "kind": "proof", "date": str(x.get("date") or "")[:10] or None, "text": text}])
