"""
What each run decided on every claim no payer answered: one row a decision (table claim_verdicts), written whole each run.

Detection's never-answered passes (the weekly exports', the 837s' and the reports') judge every claim sent. A claim they
listed, held on the waiting view or counted unseen could be read afterwards. One they left for any other reason (answered in
EMA, paid under another bill, carried by a newer one) left no trace, so nobody could tell a claim judged settled from one
nothing had judged. This is that trace: each pass says what it decided at the place it decides it (note), collect adds the
items, the waiting view and the unseen count, and save writes the table after the run's save.

It decides nothing itself. The check that accounts for every dollar (every_dollar) reads it: a claim with no row is one
nothing judged. The rows hold claim ids, as the store's other tables do: never in a log.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Iterable, NamedTuple

TABLE = "claim_verdicts"
META = "ema:claim_verdicts"             # meta: {"run", "n"}: the run the rows are of

# what a claim (or some of its services) was found to be, in the order one is read before another where a bill has several
VERDICTS: dict[str, str] = {
    "listed": "On the worklist",
    "waiting": "Its payer's answer is not due yet",
    "unseen": "Nothing on file can show its answer",
    "answered": "A payer answered it on a remittance",
    "answered_in_ema": "Answered in EMA, with no remittance on file",
    "newer_bill": "A newer bill of the same visit carries it",
    "another_bill": "Paid or answered under another bill",
    "cancelled": "The practice cancelled the claim",
    "nothing_owed": "Nothing is owed on it",
    "policy": "A code its payer never pays",
    "status_only": "EMA calls it denied or closed, and nothing on file shows an answer",
}
ORDER = {v: i for i, v in enumerate(VERDICTS)}
ITEMS = ("NO_ANSWER", "REJECTED_PRE_PAYER", "NOT_SENT")         # the items about a claim no payer answered

DDL = (f"""CREATE TABLE IF NOT EXISTS {TABLE} (
    claim TEXT, bill TEXT, link INTEGER, verdict TEXT, why TEXT, payer_group TEXT, sent TEXT, due TEXT, billed_cents INTEGER,
    paid_cents INTEGER, services TEXT, finding_id TEXT)""",
       f"CREATE INDEX IF NOT EXISTS ix_cv_bill ON {TABLE}(bill)")
COLS = ("claim", "bill", "link", "verdict", "why", "payer_group", "sent", "due", "billed_cents", "paid_cents", "services", "finding_id")


class Said(NamedTuple):
    """One decision, as a reader needs it: `services` {(day, code)} where it is about some of the claim's alone, else None."""
    verdict: str
    why: str
    due: str | None
    services: frozenset | None
    paid: int
    finding: str | None


def note(det: Any, claim: str | None, verdict: str, why: str, items: Iterable | None = None, **known: Any) -> None:
    """A pass's decision on a claim (its id, or 'link:<EMA claim number>'), or on some of its services (`items`: detection's
    own (code, day, charge, ...) lines). known: payer_group, sent, due, billed_cents, link, paid_cents where the pass knows
    them. Kept until save."""
    if claim:
        det.__dict__.setdefault("_verdicts", []).append((str(claim), verdict, why, None if items is None else _services(items), known))


def unsay(det: Any, claim: str, why: str) -> None:
    """Takes back the newest decision noted on a claim for this reason: it stood only while nothing more was known."""
    said = det.__dict__.get("_verdicts") or []
    for i in range(len(said) - 1, -1, -1):
        if said[i][0] == str(claim) and said[i][2] == why:
            del said[i]
            return


def bills_judged(det: Any) -> set[str]:
    """The bills some pass has decided on so far this run: a decision noted, a claim waiting or counted unseen, one left to
    EMA's own never-sent check, or an item of the weekly exports' pass."""
    from .detect import bill_of
    d = det.__dict__
    claims = {v[0] for v in d.get("_verdicts") or ()} | set(d.get("_waiting") or ()) | set(d.get("_in_part_waits") or ())
    claims |= {r["pcn"] for r in d.get("_unseen_rows") or ()} | {cd["pcn"] for cd, _i, _n in d.get("_left_to_not_sent") or ()}
    return {bill_of(str(c)) for c in claims | set(d.get("_export_claims") or ())}


def answered(det: Any, cds: list[dict], answers: dict, left: dict) -> None:
    """The one answered rule's result (Detector._answered_rule) for each claim it judged: the services EMA's postings answer
    ({claim id: the services left} against the claim's own). A claim of the reports' check is named by its EMA claim."""
    for cd in cds:
        a = answers.get(cd["pcn"]) or {}
        still = {id(x) for x in left.get(cd["pcn"], cd["items"])}
        gone = [x for x in cd["items"] if id(x) not in still]
        if gone:
            note(det, f"link:{a.get('link')}" if a.get("bridge") == "report" else cd["pcn"], "answered_in_ema", "answered_in_ema",
                 gone if len(gone) < len(cd["items"]) else None, link=a.get("link"), paid_cents=a.get("paid_cents"), sent=cd.get("sent"),
                 due=cd.get("due"), payer_group=cd.get("grp"), billed_cents=_billed(gone))


def _services(items: Iterable) -> list[list[str]]:
    return [list(k) for k in sorted({(str(x[1] or "")[:10], str(x[0] or "")) for x in items})]


def _billed(items: Iterable) -> int:
    return sum(int(x[2] or 0) for x in items if len(x) > 2)


def collect(det: Any) -> list[dict]:
    """The run's rows: what the passes noted, the waiting view, the unseen count and the items about such claims."""
    from .detect import bill_of
    rows: list[dict] = []

    def add(claim: str, verdict: str, why: str, services: list | None = None, finding_id: str | None = None, **known: Any) -> None:
        link = known.get("link")
        if link is None and claim.startswith("link:"):
            link = claim[5:]
        rows.append({"claim": claim, "bill": claim if claim.startswith("link:") else bill_of(claim) or claim,
                     "link": int(link) if str(link or "").isdigit() else None, "verdict": verdict, "why": why,
                     "payer_group": known.get("payer_group"), "sent": str(known.get("sent") or "")[:10] or None,
                     "due": str(known.get("due") or "")[:10] or None, "billed_cents": known.get("billed_cents"),
                     "paid_cents": known.get("paid_cents"), "services": json.dumps(services) if services is not None else None,
                     "finding_id": finding_id})
    for claim, verdict, why, services, known in det.__dict__.get("_verdicts") or ():
        add(claim, verdict, why, services, **known)
    for pcn, grp, sent, due, billed, *more in (det.__dict__.get("_waiting") or {}).values():
        add(str(pcn), "waiting", (more[0].get("check") if more and isinstance(more[0], dict) else None) or "not_due",
            payer_group=grp, sent=sent, due=due, billed_cents=billed)
    for pcn, until in (det.__dict__.get("_in_part_waits") or {}).items():
        claim = str(pcn)
        add(f"link:{claim.rsplit(':', 1)[1]}" if ":" in claim and not claim.startswith("link:") else claim, "waiting",
            "answered_in_part", due=until)
    for r in det.__dict__.get("_unseen_rows") or ():
        # (_finish_unseen gives each its reason; one it left without was a send to a later payer with nothing left to pay)
        add(str(r["pcn"]), "unseen" if r.get("reason") else "nothing_owed", r.get("reason") or "unseen_second_send_nothing_left",
            [list(k) for k in sorted((str(d)[:10], str(c)) for c, d in r["lines"])] or None,
            payer_group=r["grp"], sent=r["sent"], due=r["due"], billed_cents=r["billed"])
    for fid, pcn, link, grp, ev, charge, svc in det.conn.execute(
            f"""SELECT finding_id, patient_control_number, ema_link, payer_group, evidence, charge_cents, service_date FROM findings
                WHERE signal IN ({','.join('?' * len(ITEMS))}) AND COALESCE(stale, 0) = 0""", ITEMS):
        if not pcn and link is None:
            continue
        got = _json(ev)
        lines = [ln for ln in got.get("lines") or [] if isinstance(ln, list) and len(ln) > 1]
        add(str(pcn) if pcn else f"link:{link}", "listed", "listed", _services(lines) if lines else None, fid, link=link, payer_group=grp,
            sent=got.get("sent") or got.get("charged"), due=got.get("answer_due"), billed_cents=charge)
    return rows


def _json(text: Any) -> dict:
    if isinstance(text, dict):
        return text
    try:
        got = json.loads(text) if text else {}
    except (TypeError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def save(det: Any) -> int:
    """Writes the run's rows in place of the last run's (the caller commits). A claim's day sent, payer and charges come from
    its newest claim file where the pass that judged it did not say them."""
    conn = det.conn
    rows = collect(det)
    want = sorted({r["claim"] for r in rows if (r["sent"] is None or r["billed_cents"] is None) and not r["claim"].startswith("link:")})
    if want and conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'claims_837'").fetchone():
        from .detect import normalize_payer
        sent: dict[str, tuple] = {}
        for i in range(0, len(want), 500):
            part = want[i:i + 500]
            for pcn, on, charge, payer in conn.execute(
                    f"""SELECT patient_control_number, substr(COALESCE(bht_created, ''), 1, 10), COALESCE(total_charge_cents, 0), payer_name
                        FROM claims_837 WHERE patient_control_number IN ({','.join('?' * len(part))})""", part):
                if (on, charge) >= sent.get(pcn, ("", -1))[:2]:
                    sent[pcn] = (on, charge, payer)
        for r in rows:
            on, charge, payer = sent.get(r["claim"]) or ("", None, None)
            r["sent"] = r["sent"] or on or None
            r["billed_cents"] = charge if r["billed_cents"] is None else r["billed_cents"]
            r["payer_group"] = r["payer_group"] or (normalize_payer(payer)[0] if payer else None)
    for sql in DDL:
        conn.execute(sql)
    conn.execute(f"DELETE FROM {TABLE}")
    conn.executemany(f"INSERT INTO {TABLE} ({', '.join(COLS)}) VALUES ({', '.join('?' * len(COLS))})",
                     [tuple(r[k] for k in COLS) for r in rows])
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (META, json.dumps({"run": det.run_id, "n": len(rows)})))
    return len(rows)


class Book:
    """The last run's decisions, by bill and by EMA claim (every_dollar reads one service at a time)."""

    def __init__(self, conn: sqlite3.Connection):
        self.by_bill: dict[str, list[Said]] = {}
        self.by_link: dict[int, list[Said]] = {}
        self.run = None
        self.n = 0
        have = conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (TABLE,)).fetchone()
        self.on = have is not None
        if not self.on:
            return
        self.run = _json((conn.execute("SELECT value FROM meta WHERE key = ?", (META,)).fetchone() or (None,))[0]).get("run")
        for bill, link, verdict, why, due, services, paid, fid in conn.execute(
                f"SELECT bill, link, verdict, why, due, services, paid_cents, finding_id FROM {TABLE}"):
            on = None if services is None else frozenset((str(d), str(c)) for d, c in json.loads(services))
            said = Said(verdict, why, due, on, int(paid or 0), fid)
            self.n += 1
            self.by_bill.setdefault(bill, []).append(said)
            if link is not None:
                self.by_link.setdefault(link, []).append(said)

    def of(self, bill: str, link: int | None, key: tuple) -> Said | None:
        """The decision on one service (day, code) of a bill, or of an EMA claim: the first by ORDER where there are several."""
        best = None
        for s in (*self.by_bill.get(bill, ()), *(self.by_link.get(link, ()) if link is not None else ())):
            if (s.services is None or key in s.services) and (best is None or ORDER.get(s.verdict, 99) < ORDER.get(best.verdict, 99)):
                best = s
        return best
