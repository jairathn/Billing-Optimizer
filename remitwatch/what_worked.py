"""What came of sending a refused claim again: the practice's own record, counted from its files.

Insurers work by rules, and three years of the practice's own claims and remittances show which of them hold (the owner's message of 31 Dec 2026).
After a refusal the claim goes out again with another modifier, with another diagnosis, with another place of service, with an authorization number,
with none of these changed, or not at all. Which of these an insurer paid stands in the files: the claims sent (837) and the answers that came after them (835). This module counts
it by insurer, by the reason of the refusal and by the kind of service. Two things rest on the count:

  - the page of a refusal says what worked before (words);
  - a refusal of Original Medicare is not given up the day its last window closes, where claims sent again after such a refusal were paid (due).
    Medicare takes a claim for a year from the visit (42 CFR 424.44), months longer than its appeal. The reruns on past dates of 2 Jan 2027: Medicare
    had paid nearly every radiation treatment it refused as too frequent once it was sent again, and RemitWatch called such a refusal lost to the
    deadline 125 days after the remittance.

Every figure is a count of claims on file: fewer than FEW tries say nothing. No person, claim or day stands in it.

  keep(det)                   the record, put on each refusal of the last KEEP_DAYS as evidence (KEY)
  worked(f, way)              (tries, paid) of a way worth sending the claim again by
  words(f, fx, payer)         the record in a sentence
  due(f, fx, today)           {'until', 'way', 'tries', 'paid'}: the claim Medicare can still get once every other window of the item has closed
"""
from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Iterable, Mapping

KEY = "what_worked"                                  # (the evidence an item carries)
SAME, MODIFIERS, DIAGNOSES, PLACE, AUTHORIZED, LEFT = "same", "modifiers", "diagnoses", "place", "authorized", "left"
WAYS = (AUTHORIZED, MODIFIERS, DIAGNOSES, PLACE, SAME)
FEW = 3                 # fewer tries than this say nothing
OFTEN = 0.6             # paid this often, a claim sent again that way is worth sending
LEAD = 3                # an answer reaches the office up to this many days before the payment date it carries
SETTLED = 90            # a refusal nobody sent again has had this long to be paid another way before it counts
KEEP_DAYS = 550         # refusals older than this are past every window: they carry no record
# the kinds of service a record is counted by, in the words a page uses
KINDS = {"em": "visits", "pathology": "pathology services", "radiation": "radiation treatments", "drug": "drugs", "skin_substitute": "skin substitutes",
         "phototherapy": "light treatments", "g2211": None, "postop": None,
         **dict.fromkeys(("mohs", "biopsy", "destruction", "excision", "repair", "injection"), "procedures")}
OTHER = "other services"
# the reasons another diagnosis answers: not necessary, not covered under its policy, the wrong diagnosis
ABOUT_THE_DIAGNOSIS = frozenset({"50", "11", "167"})
# the reasons that say nothing without their remark ("the claim lacks information"): each remark is a refusal of its own
SAID_BY_THE_REMARK = frozenset({"16", "96", "125", "129", "148", "226", "227", "234", "250", "251", "252", "A1"})


def kind_of(code: str | None) -> str | None:
    """The kind of service a code is counted under; None for a code no payer pays by itself (G2211, 99024)."""
    from .codes import code_category
    return KINDS.get(code_category(code), OTHER)


def _day(v: Any) -> str:
    """'2026-03-05' of a stored day, written 20260305 or 2026-03-05 (with or without a time)."""
    s = str(v or "")
    return s[:10] if "-" in s[:10] else f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) >= 8 and s[:8].isdigit() else ""


def _add(day: str, n: int) -> str:
    return (date.fromisoformat(day) + timedelta(days=n)).isoformat()


def _reason(adj: Iterable) -> str | None:
    """The reason a line was refused for: of its adjustments that are no ordinary write-down and no share of the patient's, the largest."""
    from .detect import COST_SHARE, IGNORE_CARCS
    said: dict[str, int] = defaultdict(int)
    for _group, code, cents in adj:
        if (cents or 0) > 0 and str(code) not in IGNORE_CARCS and str(code) not in COST_SHARE:
            said[str(code)] += cents
    return max(sorted(said), key=lambda c: said[c]) if said else None


def _names(carc: str, remarks: Iterable | None) -> tuple[str, ...]:
    """What the record counts a refusal under: its reason with the line's remarks ('97 and M144'), and the reason alone ('97') where that says something
    by itself. One insurer's 97 is a surgery's follow-up period under one remark and a procedure of the day under another, and each is answered its own way."""
    full = " and ".join([carc, *sorted({str(r) for r in remarks or () if r})])
    return (full,) if full == carc or carc in SAID_BY_THE_REMARK else (full, carc)


def _answers(det: Any) -> tuple[dict, str]:
    """({(bill, day, code): the answers to it in order, each (day, payer, +1 paid or left to the patient, 0 refused, -1 such an answer taken back, the
    names of a first payer's refusal (_names), the line)}, of the services refused at least once, and the newest payment date on file."""
    from .detect import bill_of
    why: dict[str, tuple] = {}
    refused, newest = set(), ""

    def service(l: Any) -> tuple:
        return bill_of(l.get("patient_control_number")), _day(l.get("service_date")), l.get("original_procedure_code") or l.get("procedure_code")
    for l in det.lines:
        if l.get("claim_status_code") in ("1", "19", "4") and (l.get("paid_cents") or 0) <= 0 and (l.get("allowed_cents") or 0) <= 0 \
                and (l.get("charge_cents") or 0) > 100 and l.get("service_date"):
            key = service(l)
            said = _reason(det.adj.get(l["line_key"]) or ()) if key[2] and kind_of(key[2]) else None
            if said:
                why[l["line_key"]] = _names(said, det.rem.get(l["line_key"]))
                refused.add(key)
    out: dict[tuple, list] = defaultdict(list)
    for l in det.lines if refused else ():
        on = _day(l.get("payment_date") or l.get("txn_payment_date"))
        newest = max(newest, on)
        key = service(l) if on else None
        if key not in refused:
            continue
        paid = l.get("paid_cents") or 0
        if l.get("claim_status_code") == "22":
            if paid < 0 or any(g == "PR" and (c or 0) < 0 for g, _r, c in det.adj.get(l["line_key"]) or ()):
                out[key].append((on, l.get("payer_group"), -1, None, l["line_key"]))
        else:
            out[key].append((on, l.get("payer_group"), int(paid > 0 or (l.get("allowed_cents") or 0) > 0), why.get(l["line_key"]), l["line_key"]))
    # (on one day the takeback comes before the answer that follows it)
    return {k: sorted(v, key=lambda a: (a[0], a[2] >= 0, a[4])) for k, v in out.items()}, newest


def _sends(conn: sqlite3.Connection, services: set) -> tuple[dict, dict]:
    """({(bill, day, code): the practice's claims for it in order, each (day sent, payer, modifiers, diagnoses in their order, authorization number, its
    key, place of service)}, {(bill, day): every day a claim for that visit was sent}). Claims to the first payer alone, and no cancellation."""
    from .codes import payer_group_kind
    from .detect import bill_of
    from .x12_837 import line_diagnoses
    have = lambda t: {r[1] for r in conn.execute(f"PRAGMA table_info({t})")}        # noqa: E731
    claims, lines = have("claims_837"), have("lines_837")
    if not {"bht_created", "payer_name"} <= claims or "modifiers" not in lines:
        return {}, {}
    cols = ", ".join(f"c.{c}" if c in claims else "NULL" for c in ("payer_resp", "filing_indicator", "diagnoses", "prior_auth", "place_of_service"))
    points = "l.diagnosis_pointers" if "diagnosis_pointers" in lines else "NULL"
    visits, bills = {k[:2] for k in services}, {k[0] for k in services}
    of_: dict[tuple, dict] = defaultdict(dict)
    days: dict[tuple, set] = defaultdict(set)
    groups: dict[tuple, str] = {}
    for pcn, key, made, freq, name, resp, cfi, listed, auth, place, code, mods, pts, svc in conn.execute(
            f"""SELECT c.patient_control_number, c.claim_837_key, c.bht_created, TRIM(COALESCE(c.frequency_code, '')), c.payer_name, {cols},
                       l.procedure_code, l.modifiers, {points}, COALESCE(l.service_date, c.service_date)
                FROM lines_837 l JOIN claims_837 c ON c.claim_837_key = l.claim_837_key WHERE l.procedure_code IS NOT NULL"""):
        bill = bill_of(pcn)
        if bill not in bills or freq == "8" or resp not in (None, "", "P"):
            continue
        sent, on = _day(made), _day(svc)
        if not sent or (bill, on) not in visits:
            continue
        days[bill, on].add(sent)
        if (bill, on, code) in services:
            who = groups.get((name, cfi)) or groups.setdefault((name, cfi), payer_group_kind(name, cfi)[0])
            got = of_[bill, on, code].setdefault(key, (sent, who, set(), [], str(auth or "").strip(), str(place or "").strip()))
            got[2].update(m.strip() for m in str(mods or "").split(",") if m.strip())
            got[3].extend(d for d in line_diagnoses(listed, pts) if d not in got[3])
    return {k: sorted(((s, w, frozenset(m), tuple(dx), a, key, at) for key, (s, w, m, dx, a, at) in v.items()), key=lambda c: (c[0], c[5]))
            for k, v in of_.items()}, days


def _way(was: tuple, now: tuple, why: str) -> tuple[str, tuple | None] | None:
    """(how a claim differs from the one before it, the modifiers it added and took off), refused for `why`. None where it went to another insurer."""
    from .states import AUTH_CARCS
    if was[1] != now[1]:
        return None
    if why in AUTH_CARCS and now[4] and now[4] != was[4]:
        return AUTHORIZED, None
    if was[2] != now[2]:
        return MODIFIERS, (tuple(sorted(now[2] - was[2])), tuple(sorted(was[2] - now[2])))
    return (DIAGNOSES if was[3] and now[3] and was[3] != now[3] else PLACE if was[6] and now[6] and was[6] != now[6] else SAME), None


def _stands(said: Iterable, payer: str | None) -> bool:
    """Whether a payment of this payer's stands at the end of these answers."""
    n = 0
    for a in said:
        if a[1] == payer and a[2]:
            n = max(0, n + a[2])
    return n > 0


def count(answers: Mapping, sends: Mapping, days: Mapping, newest: str) -> dict[tuple, dict]:
    """{(payer, name of the refusal, kind of service): {way: [tries, paid, latest], 'changes': {(added, taken off): [tries, paid, latest]}}}, latest: how many days
    after the visit the last one of the paid claims went out (LEFT, where none did: [tries, paid]). One try: a claim that went out after a
    refusal and was answered before the next one went; paid, where the insurer's payment stood then. A refusal after which no claim for the visit went
    out (the last one of a service sent again in vain too) counts as LEFT once it is SETTLED days old. A refusal beside a payment of the same insurer
    that still stands is another question."""
    out: dict[tuple, dict] = {}

    def add(no: tuple, kind: str, way: str, paid: bool, change: tuple | None = None, after: int = 0) -> None:
        for why in no[3]:
            rec = out.setdefault((no[1], why, kind), {"changes": {}})
            for t in [rec.setdefault(way, [0, 0] if way == LEFT else [0, 0, 0])] + ([rec["changes"].setdefault(change, [0, 0, 0])] if change else []):
                t[0], t[1] = t[0] + 1, t[1] + paid
                if paid and way != LEFT:
                    t[2] = max(t[2], after)
    for key, said in answers.items():
        mine, kind = sends.get(key) or [], kind_of(key[2])
        for i, now in enumerate(mine[1:], 1):
            was, ends = mine[i - 1], _add(mine[i + 1][0], LEAD) if i + 1 < len(mine) else "9999"
            no = next((a for a in reversed(said) if was[0] < a[0] <= _add(now[0], LEAD)), None)
            way = _way(was, now, no[3][-1]) if no and not no[2] and no[3] else None
            if not way or _stands([a for a in said if a[0] <= no[0]], no[1]):
                continue
            after = [a for a in said if a[1] == no[1] and a[0] > no[0] and now[0] <= a[0] <= ends]
            if after:
                add(no, kind, way[0], _stands(after, no[1]), way[1], (date.fromisoformat(now[0]) - date.fromisoformat(key[1])).days)
        last = max(days.get(key[:2]) or (), default="")
        no = next((a for a in said if not a[2] and a[3] and a[0] > last), None) if last else None
        before = [a for a in said if no and a[0] <= no[0]]
        # (a claim that had gone out before the refusal came and is not answered yet is still under way: what is paid then is paid on that one)
        if no and newest and _add(no[0], SETTLED) <= newest and not _stands(before, no[1]) and sum(a[2] >= 0 for a in before) >= len(mine):
            add(no, kind, LEFT, _stands([a for a in said if a[0] > no[0]], no[1]))
    return out


def record(det: Any) -> dict[tuple, dict]:
    """The run's record (count), worked out once."""
    got = det.__dict__.get("_what_worked")
    if got is None:
        answers, newest = _answers(det)
        sends, days = _sends(det.conn, set(answers)) if answers else ({}, {})
        got = det._what_worked = count(answers, sends, days, newest) if sends else {}
    return got


def _tried(ways: Mapping | None) -> int:
    return max((int((ways or {}).get(w, (0, 0))[0]) for w in WAYS), default=0)


def _first_payers(det: Any, f: Mapping) -> bool:
    """Whether the item rests on an answer the payer gave in first place: the record is of those."""
    from . import states as S
    if {"second_share", "asked_share", "second_before"} & set(S._ev(f)):
        return False
    rows = (getattr(det, "lines_by_claim", None) or {}).get(f.get("claim_key")) or []
    own = [l for l in rows if not f.get("line_key") or l.get("line_key") == f.get("line_key")]
    return all(l.get("claim_status_code") in ("1", "19", "4") for l in own)


def keep(det: Any) -> int:
    """Each refusal's record on its item: that of its insurer, its reason with its remarks (the reason alone where fewer than FEW claims were sent again
    after just that one) and its kind of service. Nothing where no way was tried FEW times. 'changes': the modifiers added and taken off FEW times or
    more, where this line can be changed the same way."""
    from . import states as S
    from .answer_steps import _mods
    rec, n = record(det), 0
    since = _add(str(det.today)[:10], -KEEP_DAYS)
    for f in det.findings.values():
        why, code = str(f.get("carc") or ""), f.get("original_procedure_code") or f.get("procedure_code")
        if not why or not code or f.get("category") not in ("denial", "bundling") or str(f.get("payment_date") or "") < since:
            continue
        kind = kind_of(code)
        why = next((w for w in _names(why, det.rem.get(f.get("line_key"))) if _tried(rec.get((f.get("payer_group"), w, kind))) >= FEW), None)
        if not why or not _first_payers(det, f):
            continue
        ways = rec[f.get("payer_group"), why, kind]
        mods = _mods(f)
        fits = sorted(((list(a), list(b), *t) for (a, b), t in ways["changes"].items() if t[0] >= FEW and not set(a) & mods and set(b) <= mods),
                      key=lambda x: (-x[2], x[0], x[1]))[:3]
        got = {"reason": why, "kind": kind, **{w: list(ways[w]) for w in (*WAYS, LEFT) if w in ways}, **({"changes": fits} if fits else {})}
        f["evidence"] = json.dumps(dict(S._ev(f), **{KEY: got}), default=str)
        n += 1
    return n


def of(f: Mapping) -> dict:
    from . import states as S
    got = S._ev(f).get(KEY)
    return got if isinstance(got, dict) else {}


def worked(f: Mapping, way: str) -> tuple[int, int] | None:
    """(tries, paid) of a way of sending such a refusal again that was tried FEW times and paid OFTEN enough, else None."""
    n, paid = (of(f).get(way) or (0, 0))[:2]
    return (int(n), int(paid)) if n >= FEW and paid >= OFTEN * n else None


def _changed(f: dict, fx: dict | None) -> tuple[str, int, int] | None:
    """(what was changed, tries, paid) of the change of modifiers this line can take that was tried most. A visit's only where the day calls for the
    modifier it added; None where a change says nothing about this line."""
    from . import surgery_days
    from .answer_steps import OFFICE_VISIT
    visit = OFFICE_VISIT.match(str(f.get("original_procedure_code") or f.get("procedure_code") or ""))
    for added, off, n, paid, *late in of(f).get("changes") or []:
        if visit and not (added and set(added) <= {x["mod"] for x in surgery_days.lacking(f, surgery_days._around(f, fx))}):
            continue
        said = " and ".join(x for x in (f"{surgery_days._and(added)} added" if added else "", f"{surgery_days._and(off)} taken off" if off else "") if x)
        return f"with {said}", n, paid, *late
    if not visit and (of(f).get(MODIFIERS) or [0])[0] >= FEW and not of(f).get("changes"):
        return "with another modifier", *of(f)[MODIFIERS]
    return None


def _out_of(n: int, paid: int, latest: int = 0) -> str:
    """'14 of 15 paid, sent up to 46 days after the visit'."""
    return (f"all {n} paid" if paid == n else f"{paid or 'none'} of {n} paid") + (f", sent up to {latest} days after the service" if paid and latest else "")


def words(f: dict, fx: dict | None, payer: str) -> str | None:
    """'What worked before (visits Medicare KY refused with 97): sent again with 24 added, 11 of 12 paid, sent up to 90 days after the service; sent
    again with the same modifiers and diagnoses, 1 of 3 paid, sent up to 41 days after the service; no new claim sent, 232 of 283 paid (the files do not
    show which of these somebody appealed).' None where no way of sending this line again was tried FEW times."""
    rec = of(f)
    change = _changed(f, fx) if rec else None
    said = [f"sent again {change[0]}, {_out_of(*change[1:])}"] if change else []
    for w, how in ((AUTHORIZED, "with an authorization number"), (DIAGNOSES, "with its diagnoses changed or in another order"),
                   (PLACE, "with another place of service"), (SAME, "with the same modifiers and diagnoses")):
        if (rec.get(w) or [0])[0] >= FEW:
            said.append(f"sent again {how}, {_out_of(*rec[w])}")
    if not said:
        return None
    if (rec.get(LEFT) or [0])[0] >= FEW:
        n, paid = rec[LEFT][:2]
        said.append(f"no new claim sent, {_out_of(n, paid)}" + (" (the files do not show which of these somebody appealed)" if paid else ""))
    return f"What worked before ({rec['kind']} {payer} refused with {rec['reason']}): {'; '.join(said)}."


def due(f: dict, fx: dict | None = None, today: str | None = None) -> dict | None:
    """A claim Original Medicare refused and can still get again as a new one, a year from the visit, where the practice's record shows that such a claim
    is paid: {'until', 'way': SAME or DIAGNOSES, 'tries', 'paid'}. None while an appeal or a reopening can still go: the page asks for that one, and what
    the claim lacked is a reopening's for longer than a new claim can go (states.windows)."""
    from . import states as S
    from .answer_steps import new_claim_day, refusers_day
    rec = of(f)
    if not rec or f.get("payer_kind") != "medicare" or f.get("category") not in ("denial", "bundling") or (f.get("paid_cents") or 0) > 0 or S.unprocessable(f):
        return None
    ways = [(w, *worked(f, w)) for w in (SAME, DIAGNOSES) if worked(f, w) and (w == SAME or str(f.get("carc") or "") in ABOUT_THE_DIAGNOSIS)]
    until, t = new_claim_day(f), S._today(today)
    if not ways or not until or until < t:
        return None
    own, said = refusers_day(f)
    at = dict(f, appeal_deadline=own, deadline_basis=said, legal_deadline=None, another_plans=None)
    if max((w["date"] for w in S.windows(at, own, said, fx)), default="9999") >= t:
        return None
    way, n, paid = max(ways, key=lambda g: (g[2] / g[1], g[1]))
    return {"until": until, "way": way, "tries": n, "paid": paid}
