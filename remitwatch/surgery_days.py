"""The surgeries around a refused visit or procedure, and the modifiers the refusal is about (the reads of 24 Dec 2026).

A payer counts a visit in a procedure's payment on that procedure's day, on the day before a major surgery, and inside an
earlier surgery's follow-up (global) period; it counts a procedure in an earlier surgery's payment inside that period. The
modifier on the line says why it was not part of it:

  25  a problem of its own, beside a procedure with a 0- or 10-day period that day (Mohs, a biopsy, a small excision)
  57  the decision for a surgery with a 90-day period (a flap, a graft), done that day or the next
  24  a problem unrelated to an earlier surgery, inside its 10- or 90-day period
  79  a procedure unrelated to that earlier surgery; 58 one planned at it, or that goes further than it

Each answers its own surgery only. Half of the wrong steps the read found were one case: a visit that carried 57 for the day's
flap, refused because the Mohs beside it needs 25, and the page argued 57 again. So the rule is one for every refusal that
says 'part of another payment', whoever holds the answer (a remittance, or EMA's posting alone): list the surgeries around the
service (the item's own claim, the same patient's other bills, EMA's own lines), say which modifiers they call for, and ask for
the ones the claim did not carry. Only when it carried them all is the refusal argued as billed.

  facts(conn, f, fx)      the surgeries around the item's service, and the modifiers it went out with (gather: many at once)
  keep(det)               the same kept in each item's evidence by a run, for its row, its letter and the dashboard's copy
  from_evidence(f)        read back from there
  calls_for(f, ar)        the modifiers they call for, each with what the note has to show
  kind(f, fx)             'visit', 'period' or 'apart' where this module writes the step, else None
  step(f, fx, today)      the step (answer_steps.own's shape)

Rules only. Nothing here decides an item's state or its amount.
"""
from __future__ import annotations

import re
from typing import Any

from . import answer_steps as A
from . import states as S
from .codes import EM_CODES, GLOBAL_DAYS
from .states import day

VISIT_SIGNALS = frozenset({"EM_BUNDLED_MOD24", "EM_BUNDLED_MOD25", "EM_BUNDLED_MOD57_MAJOR", "EM_BUNDLED_MOD57_MINOR", "EM_BUNDLED_NO_MODIFIER"})
# a reason that says the line is part of another payment, and the remarks that say so
BUNDLE_CARCS = frozenset({"97", "234", "236", "231", "B20", "B10"})
BUNDLE_REMARKS = frozenset({"M144", "N525", "M80", "N19", "M15", "N20", "N122"})
PERIOD_REMARKS = frozenset({"M144", "N525"})
# 'not medically necessary' or 'not covered' with N130 (see the plan's rules): beside a surgery, a visit refused with it was
# refused for the surgery's follow-up period, and a medical necessity argument misses the point
RULES_CARCS = frozenset({"A1", "96"})
# the same surgery on two bills a few days apart may be one surgery billed on two days
SAME_SURGERY_DAYS = 7
PERIOD_MODIFIERS = frozenset({"79", "58", "78"})
# how far back a surgery may have been planned at an earlier visit (stakes.PREOP_DAYS reads the biopsies as far)
BEFORE_DAYS = 60


# ------------------------------------------------------------------------------------------------ the surgeries around it
def _days_of(code: Any) -> int | None:
    c = str(code or "").split(" ")[0].upper()
    return GLOBAL_DAYS.get(c) if c not in EM_CODES else None


def _add(out: dict, code: Any, svc: Any, dos: str, *, bill: str | None, here: bool, answered: bool, same: bool | None = None) -> None:
    """One procedure of the patient: on the day, the day after (a 90-day surgery only), or an earlier one whose period covers
    the day and that a payer took as done (paid or allowed: a refused surgery starts no period; it is kept apart, 'refused', for a line
    that carried a modifier of such a period itself: gather). same: whether the clinician of the refused line did it (None: not known)."""
    g, n = _days_of(code), S._days(str(svc or "")[:10], dos)
    c = str(code or "").split(" ")[0].upper()
    if g is None or n is None:
        return
    x = {"code": c, "date": str(svc)[:10], "days": g, "here": here, "bill": bill, "same": same}
    where = "day" if n == 0 else "next" if n == -1 and g == 90 else ("earlier" if answered else "refused") if g in (10, 90) and 1 <= n <= g else None
    if not where:
        return
    old = next((y for y in out.setdefault(where, []) if (y["code"], y["date"]) == (c, x["date"])), None)
    if old is None:
        out[where].append(x)
        return
    known = old.get("same") if same is None else same or old.get("same")
    if here and not old["here"]:
        old.update(x)               # the item's own bill names it best
    old["same"] = known


def _saw(out: dict, code: Any, svc: Any, dos: str) -> None:
    """The last day before this one, up to BEFORE_DAYS back, on which the practice saw or operated on the patient, with its codes:
    a surgery of this day may have been planned then."""
    n, c, d = S._days(str(svc or "")[:10], dos), str(code or "").split(" ")[0].upper(), str(svc or "")[:10]
    if n is None or not 1 <= n <= BEFORE_DAYS or not (c in EM_CODES or _days_of(c) is not None):
        return
    old = out.get("before")
    if old is None or d > old["date"]:
        out["before"] = {"date": d, "codes": [c]}
    elif d == old["date"] and c not in old["codes"]:
        old["codes"].append(c)


def _patients(conn: Any, todo: list[dict], table: str) -> dict[str, list[str]]:
    """{finding id: the keys of the patient's claims on file}: the item's own claim and every answer of its claim number under the same
    first name (a payer that answers again may hold the member under another number, and another payer always does), each with the
    patient's other claims (stakes.patient_claims: the same member number and first name). The hand read of 29 Dec 2026: a visit refused
    under a new member number, whose surgery of nine days before stood under the old one."""
    from types import SimpleNamespace

    from . import stakes
    own = {f["finding_id"]: f["claim_key"] for f in todo if f.get("claim_key")}
    if not own:
        return {}
    S._temp(conn, table + "_n", ["ck TEXT"], [(k,) for k in sorted(set(own.values()))])
    same: dict[str, list[str]] = {}
    for ck, other in conn.execute(f"""SELECT t.ck, o.claim_key FROM temp.{table}_n t JOIN claims c ON c.claim_key = t.ck
                                      JOIN claims o ON o.patient_control_number = c.patient_control_number
                                      WHERE COALESCE(c.patient_control_number, '') <> ''
                                        AND UPPER(TRIM(COALESCE(o.patient_first, ''))) = UPPER(TRIM(COALESCE(c.patient_first, '')))""").fetchall():
        same.setdefault(ck, []).append(other)
    S._drop(conn, table + "_n")
    others = stakes.patient_claims(SimpleNamespace(conn=conn), sorted({k for ck in own.values() for k in [ck, *same.get(ck, ())]}), table)
    return {fid: sorted({k for own_ in {ck, *same.get(ck, ())} for k in [own_, *(others.get(own_) or [])]}) for fid, ck in own.items()}


def _remitted(conn: Any, todo: list[dict], out: dict[str, dict]) -> dict[str, set[str]]:
    """The procedures on the payers' remittances: each item's own claim and the same patient's other claims (_patients).
    Returns the modifiers every answered send of the item's own line carried: a claim corrected since may have added the one
    asked for."""
    if not any(f.get("claim_key") for f in todo) or not S._table(conn, "claims") or not S._table(conn, "lines") or not (
            {"patient_id", "patient_first"} <= S._cols(conn, "claims")):
        return {}
    others = _patients(conn, todo, "sd_pc")
    by = {f["finding_id"]: f for f in todo}
    span = {fid: str(f["service_date"])[:10] for fid, f in by.items()}
    S._temp(conn, "sd_cl", ["fid TEXT", "ck TEXT", "lo TEXT", "hi TEXT"],
            [(fid, ck, S._add(span[fid], -90), S._add(span[fid], 1) + "~") for fid in by for ck in others.get(fid) or ()])
    sent: dict[str, set[str]] = {}
    npi = "COALESCE(l.rendering_provider_npi, c.rendering_provider_npi)" if "rendering_provider_npi" in S._cols(conn, "claims") & S._cols(conn, "lines") else "NULL"
    rows = conn.execute(
        f"""SELECT t.fid, c.patient_control_number, c.claim_status_code, l.procedure_code, l.service_date, l.modifiers,
                   COALESCE(l.paid_cents, 0), COALESCE(l.allowed_cents, 0), {npi}, l.line_key
            FROM temp.sd_cl t JOIN claims c ON c.claim_key = t.ck JOIN lines l ON l.claim_key = t.ck
            WHERE l.service_date BETWEEN t.lo AND t.hi""").fetchall()
    # who did the refused line itself: 79 is a modifier of the same clinician, or of one of the same group and specialty
    did = {r[0]: r[8] for r in rows if r[8] and r[9] == by[r[0]].get("line_key")}
    for fid, pcn, status, code, svc, mods, paid, allowed, who, _lk in rows:
        f, b, got = by[fid], S.bill_of(pcn), A._set(mods)
        here = bool(b) and b == S.bill_of(f.get("patient_control_number"))
        if here and status != "22" and str(svc or "")[:10] == span[fid] and str(code or "").upper() == A._code(f):
            sent.setdefault(fid, set()).update(got)
        if "26" not in got:             # (the reading of a study: no surgery of the practice's)
            _add(out[fid], code, svc, span[fid], bill=b, here=here, answered=paid > 0 or allowed > 0,
                 same=who == did[fid] if who and did.get(fid) else None)
            if status != "22":
                _saw(out[fid], code, svc, span[fid])
    S._drop(conn, "sd_cl")
    return sent


def _in_ema(conn: Any, todo: list[dict], fxs: dict, out: dict[str, dict]) -> None:
    """The procedures EMA holds for the same person (its keyed person, else the keyed name): a surgery whose remittance is not
    on file still made the period. The dashboard's copy keeps no key: there only the item's own claim is read."""
    if not S._table(conn, "ema_lines"):
        return
    by, links = {f["finding_id"]: f for f in todo}, {}
    for fid, f in by.items():
        fx = fxs.get(fid) or {}
        links[fid] = {int(x["link"]) for x in (fx.get("ema") or {}).get("lines") or [] if x.get("link") is not None} | set(S._links_of(f, fx.get("outcome")))
    span = {fid: (S._add(str(f["service_date"])[:10], -90), S._add(str(f["service_date"])[:10], 1)) for fid, f in by.items()}
    S._temp(conn, "sd_lk", ["fid TEXT", "link INTEGER", "lo TEXT", "hi TEXT"], [(fid, lk, *span[fid]) for fid, xs in links.items() for lk in sorted(xs)])
    asks = [("t.link = e.link", "sd_lk")]
    if {"person", "name_key"} <= S._cols(conn, "ema_lines"):
        who: dict[str, tuple] = {}
        for fid, person, nk in conn.execute("SELECT DISTINCT t.fid, e.person, e.name_key FROM temp.sd_lk t JOIN ema_lines e ON e.link = t.link").fetchall():
            if fid not in who or who[fid][0] is None and person is not None:
                who[fid] = (person, nk)
        S._temp(conn, "sd_pe", ["fid TEXT", "k INTEGER", "lo TEXT", "hi TEXT"], [(fid, p, *span[fid]) for fid, (p, _n) in who.items() if p is not None])
        S._temp(conn, "sd_nk", ["fid TEXT", "k INTEGER", "lo TEXT", "hi TEXT"],
                [(fid, n, *span[fid]) for fid, (p, n) in who.items() if p is None and n is not None])
        asks += [("t.k = e.person", "sd_pe"), ("t.k = e.name_key", "sd_nk")]
    for on, table in asks:
        for fid, lk, cid, bill, cpt, svc, paid, allowed in conn.execute(
                f"""SELECT t.fid, e.link, e.claim_id, e.bill, e.cpt, e.svc, COALESCE(e.ins_paid, 0), COALESCE(e.allowed, 0)
                    FROM temp.{table} t JOIN ema_lines e ON {on}
                    WHERE e.svc BETWEEN t.lo AND t.hi AND COALESCE(e.facility, 0) = 0 AND COALESCE(e.charges, 0) > 0""").fetchall():
            _add(out[fid], cpt, svc, str(by[fid]["service_date"])[:10], bill=S.bill_of(cid) or bill, here=lk in links[fid], answered=paid > 0 or allowed > 0)
            _saw(out[fid], cpt, svc, str(by[fid]["service_date"])[:10])
    S._drop(conn, "sd_lk", "sd_pe", "sd_nk")


def _sends(f: dict, sends: list[dict]) -> list[tuple[str, set[str]]]:
    """(day, modifiers) of each send of the item's own line in the claim files (837s), oldest first."""
    code, svc = A._code(f), str(f.get("service_date") or "")[:10]
    return sorted((s["date"], A._set(ln[2])) for s in sends if s.get("date") and s.get("freq") != "8"
                  for ln in s.get("lines") or [] if ln[0] == svc and str(ln[1]).split(" ")[0].upper() == code)


def _modifiers(f: dict, sends: list[dict], answered: set[str] | None, kept: set[str] | None) -> set[str] | None:
    """The modifiers the refused line has gone out with: on its own remittance line, on every answered send of it, on the claims
    sent since, and those its remittance leaves out (_left_out). For a refusal EMA alone shows, the newest claim sent before it.
    None: not on file, so the step says to look at the claim first."""
    answer, lines = str(f.get("payment_date") or "9999")[:10], _sends(f, sends)
    if f.get("signal") == "EMA_DENIED":
        before = [m for d, m in lines if d <= answer]
        return before[-1] if before else kept
    # (the signal is detection's own reading of the modifier the visit carried)
    named = {m for m in ("24", "25", "57") if f"_MOD{m}" in str(f.get("signal") or "")}
    return A._mods(f).union(named, _left_out(A._mods(f), lines, answer), answered or set(), kept or set(), *(m for d, m in lines if d > answer))


def _left_out(own: set[str], lines: list[tuple[str, set[str]]], answer: str) -> set[str]:
    """What the newest claim sent by the day of the answer carried beside the modifiers the remittance shows (`own`): some payers
    repeat one modifier of a line, or none (29 Dec 2026: six pages told a biller to add the 25 or the 57 the claim went out with).
    Of a code billed on several lines, only what each of them had. Nothing where that claim lacks one the remittance shows: the
    modifier was changed since, on another way than a claim file."""
    last = max((d for d, _m in lines if d <= answer), default=None)
    went = [m for d, m in lines if d == last]
    return set.intersection(*went) if went and all(own <= m for m in went) else set()


def asks_modifier(f: dict) -> bool:
    """A refusal a modifier may answer though it never says the line is part of a surgery: a modifier missing or wrong (N822, N823, ...), 79
    or 58 refused as not going with the code (4), a main service the payer does not see (B15), and a visit priced at nothing (45). The
    surgeries around the service are read for it too (the read of 24 Dec 2026: 'the usual ones: 25, 24, 57' beside a flap on file)."""
    if f.get("signal") not in A.REFUSED:
        return False
    c, r = A._carc(f), A.remarks(f)
    return (f["signal"] == "DENIED_MISSING_MODIFIER" or (c == "4" and bool(A._mods(f) & PERIOD_MODIFIERS)) or bool(r & set(A.MODIFIER_WORDS))
            or c == "B15" or (c == "45" and _is_visit(f)))


def _speaks_of(f: dict) -> bool:
    # (a refusal EMA holds no reason for: what was done around it is the likely one, ema_only._likely)
    unsaid = f.get("signal") == "EMA_DENIED" and not A._carc(f) and not A.remarks(f)
    return S._d(str(f.get("service_date") or "")[:10]) is not None and (unsaid or _says_part_of(f) or asks_modifier(f))


def gather(conn: Any, items: list[dict], fxs: dict | None = None, sends: dict | None = None) -> dict[str, dict]:
    """{finding id: {'day', 'next', 'earlier': [{'code', 'date', 'days', 'here', 'bill'}], 'mods'}} for the items this module may
    speak of (_says_part_of), read together: every procedure of the same patient on the service's day, a 90-day surgery the day
    after, and the earlier surgeries whose follow-up period covers it, newest first."""
    todo, fxs = [f for f in items if _speaks_of(f)], fxs or {}
    out = {f["finding_id"]: from_evidence(f) for f in todo}
    if not todo:
        return out
    # (what a run kept is as new as the analysis, and holds the patient's other bills, which the dashboard's copy does not)
    fresh = [f for f in todo if not S._ev(f).get("around")]
    answered = _remitted(conn, fresh, out) if fresh else {}
    if fresh:
        _in_ema(conn, fresh, fxs, out)
    for f in todo:
        ar, fid, code = out[f["finding_id"]], f["finding_id"], A._code(f)
        mine = (sends or {}).get(fid) or (fxs.get(fid) or {}).get("s837") or []
        ar["mods"] = _modifiers(f, mine, answered.get(fid), ar["mods"])
        late = ar.pop("refused", None)
        if late and not ar["earlier"] and (ar["mods"] or set()) & ({"24"} | PERIOD_MODIFIERS):
            ar["earlier"] = late        # the claim itself says an earlier surgery's period runs, and this is the one on file
        ar["day"] = sorted((x for x in ar["day"] if x["code"] != code), key=lambda x: (not x["here"], -x["days"], x["code"]))
        ar["next"].sort(key=lambda x: x["code"])
        ar["earlier"].sort(key=lambda x: (x["date"], x["days"], x["code"]), reverse=True)
    return out


def facts(conn: Any, f: dict, fx: dict | None) -> dict | None:
    """gather() for one item, None for an item no surgery explains."""
    f = as_line(f, fx)
    return gather(conn, [f], {f["finding_id"]: fx} if fx else None).get(f["finding_id"])


# what a run keeps with an item: the surgeries around it, so that its row, its letter and the dashboard's copy say what its page
# says. A place in the evidence: {'day': [[code, days, on this bill, bill]], 'next': ..., 'earlier': [[..., date]], 'mods'}
def keep(det: Any) -> int:
    """After a run's rules: the surgeries around each refused visit or procedure, kept in its evidence, and what the payer did with the
    same treatment on the patient's other days (_keep_days)."""
    import json
    _keep_days(det)
    items = [f for f in det.findings.values() if f.get("finding_id") and _speaks_of(as_line(f))]
    for f in items:
        ev = S._ev(f)
        if ev.pop("around", None) is not None:
            f["evidence"] = json.dumps(ev, default=str)
    read = [as_line(f) for f in items]
    got = gather(det.conn, read, None, S._s837(det.conn, read)) if items else {}
    n = 0
    for f in items:
        ar = got.get(f["finding_id"])
        if not ar or not (ar["day"] or ar["next"] or ar["earlier"] or f.get("signal") == "EMA_DENIED"):
            continue
        f["evidence"] = json.dumps(dict(S._ev(f), around=kept(ar)), default=str)
        n += 1
        # detection titled it from its own claim alone: the 57 is right while a 90-day surgery of the day or the next calls for it
        want = {x["mod"]: x for x in calls_for(f, ar)} if f.get("signal") == "EM_BUNDLED_MOD57_MINOR" else {}
        if "57" in want:
            left = [m for m in ("24", "25") if m in want and m not in (ar["mods"] or set())]
            f["title"] = (f"{A._code(f)} refused beside the day's surgeries: 57 stays for {want['57']['for']}"
                          + (f", {_and(left)} {'is' if len(left) == 1 else 'are'} missing" if left else ""))
    return n


# ----------------------------------------------------------------------------- the same treatment on the patient's other days
# A treatment given over many days (radiation, light, a drug) is approved, covered and cut as one course: what the payer did with
# the same code on the other days is the argument, and the lines it refused alike go in one letter (the read of 24 Dec 2026: 60
# rows said "get an authorization after the fact" or "check the diagnosis", line by line, beside payments of the same course)
NEAR_DAYS, COURSE_DAYS = 30, 90         # a payment this near was for the same course; a refusal this near goes in the same letter
LIGHT = re.compile(r"^(9691[0-3]|9692[0-2]|9656[78])$")
ONE_TOO_MANY = frozenset({"151", "119", "222"})
# the most sessions of one course a page counts and its letter lists. It was twelve beside the item's own, and 44 of 108 pages said 13 where the
# remittances held 14 to 17 (the reading of the letters, 31 Dec 2026): a course of radiation runs to 25 or 30 days
COURSE_LINES = 60


def course(code: Any) -> str | None:
    """The course of treatment a code belongs to: 'radiation', 'light', 'product' (a skin substitute), 'drug' (or giving one)."""
    from .codes import is_radiation_code, is_skin_substitute_product
    c = str(code or "").split(" ")[0].upper()
    return ("radiation" if is_radiation_code(c) else "light" if LIGHT.match(c) else "product" if is_skin_substitute_product(c) else
            "drug" if A.DRUG.match(c) or A.INJECTION.match(c) else None)


def _wants_days(f: dict) -> bool:
    """A refusal the payer's answers on the patient's other days speak to: no authorization, a coverage policy, too many."""
    from .detect import AUTH_CARCS
    c, of = A._carc(f), course(A._code(f))
    if f.get("signal") not in A.REFUSED | {"DENIED_AUTH", *VISIT_SIGNALS} or S._d(str(f.get("service_date") or "")[:10]) is None:
        return False
    return bool(of and (c in AUTH_CARCS or c in ("50", "96", "16") or of == "radiation" and c in BUNDLE_CARCS)
                or A.coverage_policy(f) or "N362" in A.remarks(f) or c in ONE_TOO_MANY)


def gather_days(conn: Any, items: list[dict]) -> dict[str, dict]:
    """{finding id: {'paid': [[day, modifiers, paid on]], 'refused': [[day, code]], 'lines': [line key], 'kx': [[day, code]]}}: what
    the payer that refused the line did with the same code on the same patient's other days (paid, nearest first), the other lines
    of the course it refused for the same reason and has not paid since (each with its newest refused line, which the letter names),
    and those that went out with KX. A code the owner set aside (actions.owner_codes) is no line to ask for."""
    from .actions import owner_codes
    from .settled import same_company
    todo = [f for f in items if f.get("claim_key") and _wants_days(f)]
    if not todo or not all(S._table(conn, t) for t in ("claims", "lines", "transactions", "adjustments")) or not (
            {"patient_id", "patient_first", "payer_name", "claim_filing_indicator"} <= S._cols(conn, "claims")):
        return {}
    others = _patients(conn, todo, "od_pc")
    S._temp(conn, "od_cl", ["fid TEXT", "ck TEXT", "lo TEXT", "hi TEXT"],
            [(f["finding_id"], ck, S._add(str(f["service_date"])[:10], -COURSE_DAYS), S._add(str(f["service_date"])[:10], COURSE_DAYS) + "~")
             for f in todo for ck in others.get(f["finding_id"]) or ()])
    live = "AND COALESCE(t.superseded, 0) = 0" if "superseded" in S._cols(conn, "transactions") else ""
    rows: dict[str, dict] = {}
    for fid, lk, status, payer, cfi, on, code, svc, mods, paid, allowed in conn.execute(
            f"""SELECT o.fid, l.line_key, c.claim_status_code, c.payer_name, c.claim_filing_indicator, t.payment_date, l.procedure_code, l.service_date,
                       l.modifiers, COALESCE(l.paid_cents, 0), COALESCE(l.allowed_cents, 0)
                FROM temp.od_cl o JOIN claims c ON c.claim_key = o.ck JOIN transactions t ON t.transaction_key = c.transaction_key
                JOIN lines l ON l.claim_key = o.ck WHERE l.service_date BETWEEN o.lo AND o.hi {live}""").fetchall():
        key = (str(svc)[:10], str(code or "").split(" ")[0].upper())
        rows.setdefault(fid, {}).setdefault(key, []).append((str(on or "")[:10], status != "22", lk, S.row_group({"payer": payer, "cfi": cfi})[0],
                                                             A._set(mods), paid, allowed))
    S._drop(conn, "od_cl")
    zero = sorted({x[2] for by in rows.values() for xs in by.values() for x in xs if x[1] and x[5] <= 0 and x[6] <= 0 and x[2]})
    why: dict[str, set] = {}
    S._temp(conn, "od_lk", ["k TEXT"], [(k,) for k in zero])
    for lk, carc in conn.execute("SELECT a.line_key, a.reason_code FROM temp.od_lk z JOIN adjustments a ON a.line_key = z.k").fetchall():
        why.setdefault(lk, set()).add(str(carc or ""))
    S._drop(conn, "od_lk")
    out, aside = {}, owner_codes(conn)
    for f in todo:
        code, svc, carc, of = A._code(f), str(f["service_date"])[:10], A._carc(f), course(A._code(f))
        paid, refused, kx = [], [], []
        for (d, c), xs in (rows.get(f["finding_id"]) or {}).items():
            xs = [x for x in xs if same_company(x[3], f.get("payer_group"))]
            if not xs or (d, c) == (svc, code):
                continue
            far, mods = abs(S._days(d, svc) or 0), set().union(*(x[4] for x in xs))
            last = max(xs, key=lambda x: (x[0], x[1]))
            if c == code and far <= NEAR_DAYS and sum(x[5] for x in xs) > 0:
                paid.append((far, [d, sorted(mods), max(x[0] for x in xs if x[5] > 0)]))
            if of and course(c) == of and c not in aside and last[1] and sum(x[5] for x in xs) <= 0 and last[6] <= 0 and carc in why.get(last[2], ()):
                refused.append((d, c, last[2]))
            if of == "radiation" and course(c) == of and "KX" in mods:
                kx.append((far, [d, c]))
        got = {"paid": [x for _n, x in sorted(paid)[:3]], **course_lines(refused), "kx": [x for _n, x in sorted(kx)[:2]]}
        if any(got.values()):
            out[f["finding_id"]] = got
    return out


def course_lines(refused: list[tuple]) -> dict:
    """The refused sessions of a course as a run keeps them: 'refused' ([[day, code]], in order) and beside it 'lines', the line key of each."""
    rows = sorted(refused)[:COURSE_LINES]
    return {"refused": [[d, c] for d, c, _k in rows], "lines": [k for _d, _c, k in rows]}


def days(conn: Any, f: dict, fx: dict | None) -> dict:
    """gather_days for one item, as its page reads it: what a run kept with it, else read now."""
    held = S._ev(f).get("other_days")
    return held if isinstance(held, dict) else gather_days(conn, [as_line(f, fx)]).get(f["finding_id"]) or {}


def _keep_days(det: Any) -> None:
    import json
    items = [f for f in det.findings.values() if f.get("finding_id") and f.get("claim_key")]
    for f in items:
        ev = S._ev(f)
        if ev.pop("other_days", None) is not None:
            f["evidence"] = json.dumps(ev, default=str)
    got = gather_days(det.conn, [as_line(f) for f in items])
    for f in items:
        if f["finding_id"] in got:
            f["evidence"] = json.dumps(dict(S._ev(f), other_days=got[f["finding_id"]]), default=str)


def as_line(f: dict, fx: dict | None = None) -> dict:
    """The item as the refusal of one line: a refusal only EMA holds and a whole claim are read so (ema_only.reading)."""
    from . import ema_only
    return ema_only.reading(f, fx) if f.get("signal") in ema_only.AS_A_LINE else f


def kept(ar: dict) -> dict:
    """gather()'s answer in the form the evidence keeps."""
    out = {k: [[x["code"], x["days"], int(x["here"]), x["bill"], x["date"]] + ([int(x["same"])] if x.get("same") is not None else [])
               for x in ar[k]] for k in ("day", "next", "earlier") if ar[k]}
    if ar.get("before"):
        out["before"] = [ar["before"]["date"], sorted(ar["before"]["codes"])]
    return dict(out, mods=sorted(ar["mods"]) if ar["mods"] is not None else None)


def from_evidence(f: dict) -> dict:
    """The surgeries around the service that detection kept with the item (keep), and before a run kept them the day's codes of
    its claim and the earlier surgery whose period covers it (postop for a visit, global_of for a procedure)."""
    ev, dos = S._ev(f), str(f.get("service_date") or "")[:10]
    out: dict = {"day": [], "next": [], "earlier": [], "mods": None if f.get("signal") == "EMA_DENIED" else A._mods(f)}
    if not dos:
        return out
    held = ev.get("around")
    if isinstance(held, dict):
        for k in ("day", "next", "earlier"):
            out[k] = [{"code": x[0], "days": x[1], "here": bool(x[2]), "bill": x[3], "date": x[4], "same": bool(x[5]) if len(x) > 5 else None}
                      for x in held.get(k) or []]
        if held.get("before"):
            out["before"] = {"date": held["before"][0], "codes": list(held["before"][1])}
        if held.get("mods") is not None:
            out["mods"] = set(held["mods"]) | (out["mods"] or set())
        return out
    for c in ev.get("same_day_codes") or []:
        _add(out, c, dos, dos, bill=None, here=True, answered=False)
    post, glob = ev.get("postop"), ev.get("global_of")
    if isinstance(post, dict):
        _add(out, post.get("procedure"), post.get("procedure_date"), dos, bill=None, here=False, answered=True)
    if isinstance(glob, dict):
        _add(out, glob.get("code"), glob.get("date"), dos, bill=None, here=False, answered=True)
    # what the visit's own record holds of the patient's other claims (followup.visit): a surgery whose claim only went out so far
    # too, which no remittance names yet
    from . import followup
    rec = followup.visit_of(f)
    for x in rec.get("major") or []:
        _add(out, x.get("code"), x.get("date"), dos, bill=x.get("claim"), here=bool(x.get("own")), answered=True)
    for c in rec.get("minor") or []:
        _add(out, c, dos, dos, bill=None, here=False, answered=False)
    if isinstance(rec.get("earlier"), dict):
        _add(out, rec["earlier"].get("code"), rec["earlier"].get("date"), dos, bill=rec["earlier"].get("claim"), here=False, answered=True)
    return out


def _around(f: dict, fx: dict | None) -> dict:
    got = (fx or {}).get("around")
    return got if got else from_evidence(f)


# --------------------------------------------------------------------------------------------------- what the refusal says
def _is_visit(f: dict) -> bool:
    return A._code(f) in EM_CODES


def _says_part_of(f: dict) -> bool:
    """Whether the refusal says the line is part of another payment: a visit's own signals, a bundling reason or remark, and for
    a visit the reasons that only point to the plan's rules (RULES_CARCS with N130; from EMA alone A1, with no remark to read)."""
    sig, c, r = f.get("signal") or "", A._carc(f), A.remarks(f)
    if sig in VISIT_SIGNALS:
        return True
    if sig == "EMA_DENIED":
        return c in BUNDLE_CARCS or (c == "A1" and _is_visit(f))
    if sig not in A.REFUSED or f.get("category") not in ("denial", "bundling"):
        return False
    if _is_visit(f):
        return c in BUNDLE_CARCS or bool(r & BUNDLE_REMARKS) or (c in RULES_CARCS and "N130" in r)
    return c == "97" and bool(r & PERIOD_REMARKS)


# ------------------------------------------------------------------------------------------------------ what they call for
def _at(x: dict, f: dict) -> str:
    """'17311 (on this bill)', '14060 (on the day's other bill, 12345)': which bill holds the procedure."""
    if x["here"]:
        return f"{x['code']} (on this bill)"
    return f"{x['code']} (on the day's other bill{', ' + x['bill'] if x.get('bill') else ''})"


def for_payer(text: str) -> str:
    """A page's words as a letter says them: which of the practice's bills holds a procedure is a note for the biller, and the payer knows the other
    one as a claim (the reading of 31 Dec 2026)."""
    text = text.replace(" (on this bill)", "")
    return re.sub(r" \(on the day's other bill(?:, ([^)]*))?\)", lambda m: f" (on our claim {m.group(1)})" if m.group(1) else "", text)


def _names(xs: list[dict], f: dict) -> str:
    got = [_at(x, f) for x in xs[:4]]
    return got[0] if len(got) == 1 else ", ".join(got[:-1]) + " and " + got[-1]


def _earlier_names(xs: list[dict]) -> str:
    """'the 14040 of Jan 21, 2026 and the 15120 and 14021 of Dec 3, 2025': the earlier surgeries, newest first, one day once."""
    days: dict[str, list[str]] = {}
    for x in xs[:6]:
        got = days.setdefault(x["date"], [])
        if x["code"] not in got:
            got.append(x["code"])
    return _and(f"the {_and(codes)} of {day(d)}" for d, codes in days.items())


def _not_before(ar: dict) -> str:
    """', not already on Jan 14, 2026 (99213, 11102)': the last day the practice saw the patient in the weeks before a 90-day surgery
    (the read of 24 Dec 2026: a surgery planned then makes this visit its care before surgery, which is in its payment)."""
    b = ar.get("before") or {}
    return f", not already on {day(b['date'])} ({', '.join(b['codes'][:4])})" if b.get("date") and b.get("codes") else ""


def _tests(want: list[dict]) -> str:
    """What the visit's note has to show, every modifier's part in one sentence, the decision for the surgery first."""
    order = {"57": 0, "24": 1, "25": 2}
    said = [x.get("test") or x["shows"] for x in sorted(want, key=lambda x: order.get(x["mod"], 3))]
    return said[0] if len(said) == 1 else ", and ".join([", ".join(said[:-1]), said[-1]])


def calls_for(f: dict, ar: dict) -> list[dict]:
    """The modifiers the surgeries around a visit call for, each {'mod', 'for': the codes, 'shows': what its note has to show},
    in the order a claim carries them: 24 for an earlier surgery's period, 57 for a 90-day surgery that day or the next, 25 for
    a procedure with a 0- or 10-day period that day."""
    out = []
    if ar["earlier"]:
        # (each of them: the note has to show a problem unrelated to all, and "24 for 14040" beside "57 for 14040" said nothing of days)
        what, one = _earlier_names(ar["earlier"]), len({x["days"] for x in ar["earlier"]}) == 1 and len(ar["earlier"]) == 1
        out.append({"mod": "24", "for": what, "because": f"24 because the visit had nothing to do with {what}",
                    "shows": f"a problem unrelated to {what}, whose " + (f"{ar['earlier'][0]['days']}-day follow-up period this day falls in" if one else
                                                                         "follow-up periods this day falls in")})
    major = [x for x in ar["day"] if x["days"] == 90]
    nxt = [x for x in ar["next"] if x["code"] not in {y["code"] for y in major}]
    small = [x for x in ar["day"] if x["days"] in (0, 10)]
    if major or nxt:
        what = " and ".join([_names(major, f)] if major else []) or ""
        if nxt:
            what += (" and " if what else "") + ", ".join(x["code"] for x in nxt) + " of the next day"
        said = f"that the decision for {what} was made at this visit"
        out.append({"mod": "57", "for": ", ".join(x["code"] for x in major + nxt), "because": f"57 for the decision for {what}", "shows": said,
                    # (for the page alone: a letter to the payer does not raise it)
                    "test": said + _not_before(ar)})
    if small:
        out.append({"mod": "25", "for": ", ".join(x["code"] for x in small), "because": f"25 for {_names(small, f)}, done the same day",
                    "shows": f"a problem of its own, beside {_names(small, f)}"})
    return out


def lacking(f: dict, ar: dict) -> list[dict]:
    """The modifiers the day calls for that the visit did not carry (all of them where what it carried is not on file)."""
    have = ar["mods"] or set()
    return [x for x in calls_for(f, ar) if x["mod"] not in have]


def modifier_for(f: dict, fx: dict | None) -> dict | None:
    """What the surgeries on file say of a refused service's modifier, where its refusal asks for one (asks_modifier): {'change': the change
    in words, 'mods': the modifiers it adds, 'for': the surgeries, 'else': when nothing is owed}, else None."""
    if not asks_modifier(f):
        return None
    ar, code = _around(f, fx), A._code(f)
    if _is_visit(f):
        want, lack = calls_for(f, ar), lacking(f, ar)
        if not lack or ar["mods"] is None and not A._mods(f):
            return None
        return {"mods": [x["mod"] for x in lack], "for": _and(x["for"] for x in lack), "want": want,
                "change": f"add {lack[0]['mod']} to {code} if the note shows {lack[0].get('test') or lack[0]['shows']}" if len(lack) == 1 else
                f"add to {code} what the note supports: {_each(lack)}",
                "else": "The note shows none of it (only the surgery's own work): let it go."}
    if _days_of(code) is None or not ar["earlier"]:
        return None
    what = _earlier_names(ar["earlier"])
    had = sorted(((ar["mods"] or set()) | A._mods(f)) & PERIOD_MODIFIERS)
    period = f"{what}, whose follow-up period{'' if len(ar['earlier']) == 1 else 's'} this day falls in"
    if had:
        to = "79" if had[0] == "58" else "58"
        return {"mods": [], "for": what, "want": [], "had": had[0],
                "change": f"change {had[0]} on {code} to {to} if the note shows it " + (
                    f"was planned at {period} (79 is right for another lesion or site)" if to == "58" else
                    f"had nothing to do with {period} (58 is right for a step planned at that surgery)"),
                "else": "Care of the earlier surgery's own wound is in its payment: let it go."}
    return {"mods": ["79"], "for": what, "want": [],
            "change": f"add 79 to {code} if the note shows it had nothing to do with {period}, or 58 if it was planned at that surgery",
            "else": "Care of the earlier surgery's own wound is in its payment: let it go."}


def _wrong_57(ar: dict, want: list[dict]) -> bool:
    """The claim carried 57, and no 90-day surgery of that day or the next is on file for it to answer."""
    return "57" in (ar["mods"] or set()) and not any(x["mod"] == "57" for x in want)


def kind(f: dict, fx: dict | None = None) -> str | None:
    """'visit': a refused visit with a surgery around it; 'period': a procedure inside an earlier surgery's follow-up period;
    'apart': a procedure EMA alone shows refused as part of another one. None: the item keeps the step it has.

    A visit whose claim carried every modifier the day calls for keeps the argument of its signal (25, 57 or 24, as billed),
    and so does one whose signal already names the one missing modifier the way this payer takes it."""
    if not _says_part_of(f) or S.unprocessable(f) or S._ev(f).get("global_79") or A.led_elsewhere(f):
        return None         # (global_79: the payer paid a line of the same claim with 79 on it, the stronger ground: story's own words)
    ar, sig, medicare = _around(f, fx), f.get("signal") or "", A._medicare(f)
    if _is_visit(f):
        want = calls_for(f, ar)
        if not want:
            return None
        lack = [x["mod"] for x in lacking(f, ar)]
        if sig not in VISIT_SIGNALS:
            return "visit"
        if not lack:
            # everything was on the claim: argued as billed, by the signal's own argument where that one modifier is all the day
            # calls for (a day that calls for more has each of them argued: 24, 57 and 25 answer three different surgeries)
            named = {"EM_BUNDLED_MOD25": "25", "EM_BUNDLED_MOD24": "24", "EM_BUNDLED_MOD57_MAJOR": "57"}.get(sig)
            alone = [x["mod"] for x in want] == [named]
            return None if alone and (ar["mods"] or set()) <= A._mods(f) | {named} else "visit"
        if not medicare and ((sig == "EM_BUNDLED_NO_MODIFIER" and (lack == ["25"] or (lack == ["24"] and S._ev(f).get("postop"))))
                             or (sig == "EM_BUNDLED_MOD57_MINOR" and [x["mod"] for x in want] == ["25"] and "N525" not in A.remarks(f))):
            # 'add 25', 'add 24' and '57 to 25' are the signal's own corrected claims already. The last holds only while no
            # 90-day surgery calls for the 57 (a flap on the day's other bill does): there the claim needs both
            return None
        return "visit"
    if A._mods(f) & PERIOD_MODIFIERS or (ar["mods"] or set()) & PERIOD_MODIFIERS:
        return None                     # it said so already: argued as billed
    if ar["earlier"] and _days_of(A._code(f)) is not None or (ar["earlier"] and sig == "EMA_DENIED"):
        # (another payer than Original Medicare: the words of modifier 79 are the story's own, _global_period_remarks)
        return "period" if medicare or sig == "EMA_DENIED" else None
    # (a row knows only the item: which surgery it was takes the facts)
    return "apart" if sig == "EMA_DENIED" and ((fx or {}).get("around") or S._ev(f).get("around")) else None


# ---------------------------------------------------------------------------------------------------------------- the steps
def _each(want: list[dict]) -> str:
    """'25 for a problem of its own beside the 17311 (on this bill)', for each modifier asked for."""
    said = [f"{x['mod']} if the note shows {x.get('test') or x['shows']}" for x in want]
    return said[0] if len(said) == 1 else "; ".join(said[:-1]) + "; and " + said[-1]


def _why(f: dict, fx: dict | None) -> str:
    """What the payer said, in plain words with its codes."""
    c, r, payer = A._carc(f), A.remarks(f), A._payer(f)
    said = A._named(f, fx, *sorted(r & (BUNDLE_REMARKS | {"N130"})))
    if c == "45":
        # (no reason but the contract's reduction: the payer did not say it counted the visit in, its $0 does)
        return f"{payer} took the whole charge as the contract's reduction {said}, allowed nothing and gave no other reason, as where it counts a visit in the day's surgery"
    if c in RULES_CARCS:
        return f"{payer} points to its rules for care around a surgery {said}: that is the question, not whether the visit was needed"
    if r & PERIOD_REMARKS:
        return f"{payer} counts the {'visit' if _is_visit(f) else 'line'} in a surgery's payment, which covers the care around it {said}"
    return f"{payer} counts the {'visit' if _is_visit(f) else 'line'} in another service's payment {said}"


def _and(xs: Any) -> str:
    """'24', '24 and 25', '24, 25 and 57'."""
    xs = [str(x) for x in xs]
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1] if xs else ""


def _for_each(want: list[dict]) -> str:
    """'57 for 14060 and 25 for 17311': which modifier answers which procedure."""
    return _and(f"{x['mod']} for {x['for']}" for x in want)


def _because(want: list[dict]) -> str:
    """'57 for the decision for 14060 (on this bill), 24 because the visit had nothing to do with the 14040 of Jan 21, 2026, and 25
    for 17311 (on this bill), done the same day': every modifier that applies, each with its own reason."""
    said = [x["because"] for x in want]
    return said[0] if len(said) == 1 else " and ".join(said) if len(said) == 2 else ", ".join(said[:-1]) + ", and " + said[-1]


def argument(f: dict, fx: dict | None) -> tuple[list[str], str] | None:
    """(the papers, the argument) of a dispute of a refused visit that lacked a modifier the day calls for, naming each
    modifier with its procedure (the read of 24 Dec 2026: the letter argued 57 for the flap again, and the Mohs beside it was
    what the payer had counted the visit in). None: the signal's own argument stands."""
    if kind(f, fx) != "visit":
        return None
    ar = _around(f, fx)
    want, lack = calls_for(f, ar), lacking(f, ar)
    code, payer = A._code(f), A._payer(f)
    left = f" The claim did not carry {_and(x['mod'] for x in lack)}." if lack and ar["mods"] is not None else ""
    each = "; ".join(f"{x['mod']} for {x['for']}, where the note shows {x['shows']}" for x in want)
    return ([f"the visit note of {day(f.get('service_date'))} showing each of these"],
            f"ask {payer} to reprocess {code} with {_for_each(want)}.{left} What the note has to show: {each}. If it shows none of it, let it go.")


def letter(f: dict, clinical: list[str] | None, amount: str) -> dict | None:
    """The letter of a dispute of a refused visit whose day calls for more than its signal's one modifier, or for one the claim
    did not carry: every modifier with the procedure it answers. {'subject', 'body', 'ask', 'attachments'}, else None."""
    f = as_line(f) if f.get("signal") == "CLAIM_DENIED_UNPAID" else f
    if not _is_visit(f) or not _says_part_of(f) or S.unprocessable(f) or A.led_elsewhere(f):
        return None
    ar = from_evidence(f)
    want, lack = calls_for(f, ar), lacking(f, ar)
    if not want or (len(want) < 2 and kind(f) != "visit"):
        return None
    code, r = A._code(f), sorted(A.remarks(f) & (BUNDLE_REMARKS | {"N130"}))
    rule = {"24": "a surgery's payment does not cover care for another problem", "25": "NCCI Policy Manual, chapter I",
            "57": "CMS Claims Processing Manual, chapter 12, section 40.2"}
    said = f"reason code {f.get('carc')}" + (f", remark{'s' if len(r) > 1 else ''} {' and '.join(r)}" if r else "")
    # (A1 or 96 with N130 names no reason but the plan's own rules: the plan did not say that it counted the visit in)
    rules = A._carc(f) in RULES_CARCS and not A.remarks(f) & BUNDLE_REMARKS
    body = [f"The visit, CPT {code}, on the date of service above was denied " + (
        f"with {said}, which names no reason but the plan's own rules. If the plan counted the visit as part of a procedure's payment, it was not part of one:" if rules else
        f"as part of a procedure's payment ({said}). It was not part of one:"), ""]
    for x in want:
        body.append(f"  Modifier {x['mod']}, for {x['for']}: the note shows {x['shows']} ({rule[x['mod']]}).")
    if lack and ar["mods"] is not None:
        body += ["", f"The claim went out with {_mods_said(ar['mods'])}; {_and(x['mod'] for x in lack)} {'was' if len(lack) == 1 else 'were'} left off."
                 + (" No surgery with a 90-day period was done that day or the next, so 57 is not the visit's modifier." if _wrong_57(ar, want) else "")]
    body += ["", "The attached note documents the following:" if clinical else "", *("  " + p for p in clinical or []),
             *([] if clinical else ["[For each modifier above, quote what the note of the visit records.]"]), "",
             f"We ask that CPT {code} be reprocessed with {_for_each(want)}{', in place of 57' if _wrong_57(ar, want) else ''}, and paid."]
    named = "" if rules else " as part of a procedure's payment"
    return {"subject": f"Request for reconsideration: visit {code} denied{named} ({f.get('carc')})",
            "body": for_payer("\n".join(x for i, x in enumerate(body) if x or i and body[i - 1])),
            "ask": f"Requested action: reprocess CPT {code} with modifiers {' and '.join(x['mod'] for x in want)} and pay {amount}."
            .replace("modifiers " + want[0]["mod"] + " and pay", "modifier " + want[0]["mod"] + " and pay"),
            "attachments": ["Complete progress note for the date of service, signed", "Operative or procedure note for each procedure named"]}


def _let_go(want: list[dict], ar: dict) -> str:
    """When the visit is not owed: nothing of its own in the note, or a surgery already planned at an earlier visit."""
    planned = any(x["mod"] == "57" for x in want) and (ar.get("before") or {}).get("date")
    return ("The note shows none of it (only the surgery's own work): let it go." + (
        f" The same where the surgery was already planned on {day(planned)} and the note shows no other problem: the visit is then care before surgery, "
        "which the surgery's payment covers." if planned else ""))


def _mods_said(mods: set[str] | None) -> str:
    return _and(sorted(mods)) if mods else "no modifier"


def _decided_only(f: dict, ar: dict, want: list[dict], lack: list[dict], dis: str | None, cor: dict | None = None) -> str | None:
    """What a visit is owed where the note shows only that a major surgery was decided at it, and no problem of its own beside the day's smaller
    procedures: the same visit without the 25. A dispute argues what went out on the claim. A 57 the claim did not carry is added first, and a
    visit inside an earlier surgery's period needs its 24 as well (the third comparison with the hand read, 25 Dec 2026: 29 pages disputed
    on a 57 the claim did not carry, and 67 left the 24 out). None where the day calls for no 25, or nothing can go."""
    mods = {x["mod"]: x for x in want}
    if "57" not in mods or "25" not in mods:
        return None
    left = sorted({x["mod"] for x in lack} - {"25"})
    name, period = str(mods["57"]["for"]).split(" (")[0], mods.get("24")
    says = (f"The note shows only that {name} was decided at this visit, and no problem of its own"
            + (f" ({name} itself has nothing to do with {period['for']})" if period else ""))
    ask = f"{A.dispute_words(f)} with the note, on {'57 and 24' if period else '57 alone'}, by {day(dis)}" if dis else None
    if left and cor and cor["way"] in ("reopening", "corrected"):
        first = "ask for the reopening" if cor["way"] == "reopening" else "send the corrected claim"
        way = f"{first} to add {_and(left)}" + (", and not 25" if any(x["mod"] == "25" for x in lack) else " all the same")
        if ar["mods"] is None and ask:
            way += f". If EMA shows {_and(left)} went out on the claim, {ask}"
    elif ask:
        way = ask
    else:
        return None
    return f"{says}: {way}. The visit at which a surgery with a 90-day period is decided is paid beside it."


def _visit(f: dict, fx: dict | None, t: str) -> dict:
    ar, payer, code, svc = _around(f, fx), A._payer(f), A._code(f), day(f.get("service_date"))
    want, lack = calls_for(f, ar), lacking(f, ar)
    known = ar["mods"] is not None
    dis = A.dispute_day(f, fx, t)
    note = f"the visit note of {svc}"
    proof = "; ".join(f"{x['mod']} for {x['for']}: {x.get('test') or x['shows']}" for x in want)
    if not lack:
        # every modifier the day calls for was on the claim: argued as billed, never as medical necessity
        have = _mods_said({x["mod"] for x in want})
        # (what the note has to show comes first: nobody has read it yet. 51 open items of 29 Dec 2026 said "24 because the visit had
        # nothing to do with the 14040 of Jan 21", as a fact, and the condition stood last)
        gone = f"Let it go: {A._no_dispute(f)}."
        return {"do": f"If {note} shows {_tests(want)}, {A.dispute_words(f)} with it by {day(dis)}. {code} went out with {have}, so the note is what "
                      f"answers it. {_why(f, fx)}." if dis else gone,
                "line": f"If the visit note shows {_tests(want)}, {A.dispute_words(f)} with it. {have} {'was' if len(want) == 1 else 'were'} on the claim." if dis else gone,
                "steps": [f"What the note has to show, by modifier: {proof}.", _decided_only(f, ar, want, lack, dis), _let_go(want, ar)],
                "needs": [note] + (["the operative note"] if any(x["mod"] == "57" for x in want) else []), "who": "Coder, then the biller", "until": dis,
                "packet": bool(dis)}
    cor = A.correction(f, fx, t)
    add = _and(x["mod"] for x in lack)
    # 57 is for a 90-day surgery of that day or the next: with none on file it is no modifier of this visit, and what the day calls
    # for goes in its place, never beside it
    swap = _wrong_57(ar, want)
    on = f"{code} went out with {_mods_said(ar['mods'])}" if known else f"What {code} went out with is not on file here"
    if swap:
        on += ", and no surgery with a 90-day period was done that day or the next, which is what 57 is for"
    one = len(lack) == 1
    if cor["way"] == "reopening":
        how = (f"ask {payer} for a reopening to change 57 to {add} on {code}" if one and swap else f"ask {payer} for a reopening to add {add} to {code}" if one
               else f"ask {payer} for a reopening to {'take 57 off and ' if swap else ''}add to {code} what the note supports")
        how += (f", by {day(cor['until'])}" if cor["until"] else "") + " (it takes no corrected claims)"
    elif cor["way"] == "corrected":
        # every modifier the day calls for goes on the corrected claim, the ones it carried too
        keep = [x for x in sorted(ar["mods"] or set()) if x not in {y["mod"] for y in lack} and not (swap and x == "57")]
        how = (f"send a corrected claim with {_and(keep + [lack[0]['mod']])}{' in place of 57' if swap else ''} on {code}" if one else
               f"send a corrected claim with {code} carrying {'its ' + _and(keep) + ' and ' if keep else ''}what the note supports")
    elif dis:
        # past the corrected claim's own limit: the dispute asks for the line with every modifier the day calls for
        # (what EMA's own refusals went out with is on no file here: the claim in EMA says it)
        how = (f"{A.dispute_words(f)} by {day(dis)}: {_because(want)}. {'The' if known else 'If EMA shows the'} claim did not carry {add}"
               f"{':' if known else ','} ask for {code} with {'it' if one else 'them'}" + (" in place of 57" if swap else ""))
    else:
        how = f"let it go: {A._no_dispute(f)}"
    if one:
        do = f"If {note} shows {_tests(want)}, {how}. {on}. {_why(f, fx)}."
    else:
        do = f"Read {note}, then {how}: {_each(lack)}. {on}. {_why(f, fx)}."
    carried = [x for x in want if x not in lack]
    steps = []
    if not known:
        steps.append(f"Look at the claim in EMA first. If {code} already carried {add}, do not send it again: {A.dispute_words(f)} with the note"
                     + (f" by {day(dis)}." if dis else "."))
    if carried:
        steps.append("; ".join(f"{x['mod']} was on the claim and answers {x['for']}" for x in carried)
                     + f". It says nothing of {' or '.join(x['for'] for x in lack)}: that is what {add} {'is' if one else 'are'} for."
                     + ("" if one else f" What was on it needs its own proof in the note too: {_tests(carried)}."))
    steps += cor["steps"]
    if cor["way"] in ("reopening", "corrected") and dis:
        again = ("it is refused, or no answer comes in time" if cor["way"] == "reopening" else "it is refused again, or no answer comes in time"
                 if cor["until"] == dis else "it is refused again, or a corrected claim is no longer taken")
        steps.append(f"If {again}: {A.dispute_words(f)} with the note by {day(dis)}, naming {_for_each(want)}.")
    steps += [_decided_only(f, ar, want, lack, dis, cor), _let_go(want, ar)]
    row = (f"If the visit note shows {_tests(want)}, {how}." if one else f"Read the visit note, then {how}: {_each(lack)}.")
    return {"do": do, "line": row, "steps": steps, "needs": [note], "who": "Coder, then the biller", "until": cor["until"] or dis,
            "packet": cor["way"] == "dispute"}


def _period(f: dict, fx: dict | None, t: str) -> dict:
    ar, payer, code, svc = _around(f, fx), A._payer(f), A._code(f), day(f.get("service_date"))
    e = ar["earlier"][0]
    cor, dis = A.correction(f, fx, t), A.dispute_day(f, fx, t)
    gap = S._days(e["date"], str(f.get("service_date"))[:10]) or 0
    twice = e["code"] == code and gap <= SAME_SURGERY_DAYS
    how = (f"ask {payer} for a reopening" + (f" by {day(cor['until'])}" if cor["until"] else "") + " that adds" if cor["way"] == "reopening" else
           "send a corrected claim that adds" if cor["way"] == "corrected" else f"{cor['clause']}, asking for")
    # the claim's other lines refused the same way go in the same request (followup.refusal's 'lines')
    from . import followup
    more = [c for c in followup.of(f).get("lines") or [] if c != code]
    it, was = ("they", "were") if more else ("it", "was")
    choose = f"79 to {_and([code] + more)} if {it} had nothing to do with that surgery, or 58 if {it} {was} planned at it or went further than it"
    lead = f"First check that the {code} of {day(e['date'])} and of {svc} are not one surgery billed on two days. If they are two, compare" if twice else "Compare"
    where = f" (bill {e['bill']})" if e.get("bill") and not e["here"] else ""
    do = (f"{lead} the note of {svc} with the note of the {e['code']} of {day(e['date'])}{where}, then {how} {choose}. That surgery's payment covers the "
          f"{e['days']} days after it. {_why(f, fx)}.")
    steps = []
    if twice:
        steps.append("One surgery on two bills: let this line go, and correct the charge in EMA.")
    if ar["mods"] is None:
        steps.append(f"Look at the claim in EMA first. If {code} already carried 79 or 58, do not send it again: {A.dispute_words(f)} with both notes"
                     + (f" by {day(dis)}." if dis else "."))
    if more:
        steps.append(f"One request settles this line and {_and(more)} of the same claim, refused the same way.")
    steps += cor["steps"]
    steps.append("79 (not 59 or XS) is the modifier for a surgery unrelated to the earlier one. A return to the operating or procedure room for a "
                 "complication takes 78. Care after that surgery is in its payment: let it go.")
    if cor["way"] in ("reopening", "corrected") and dis:
        steps.append(f"If that is refused: {A.dispute_words(f)} with both notes by {day(dis)}.")
    return {"do": do, "line": f"{lead} the two notes, then {how} {choose}.", "steps": steps,
            "needs": [f"the note of {code} of {svc}", f"the note of the {e['code']} of {day(e['date'])}"], "who": "Coder, then the biller",
            "until": cor["until"] or dis, "packet": cor["way"] == "dispute"}


def _apart(f: dict, fx: dict | None, t: str) -> dict:
    """A procedure EMA alone shows refused as part of another one, with no earlier surgery on file: the step a remittance's
    refusal of that kind has. 59 or XS where the note shows another lesion, site or specimen; as billed where it was on."""
    ar, payer, code = _around(f, fx), A._payer(f), A._code(f)
    cor, dis = A.correction(f, fx, t), A.dispute_day(f, fx, t)
    note, beside = A.record_words(f), sorted({x["code"] for x in ar["day"]} | set(A._other_codes(f, fx)) - {code})
    others = f" than the day's {', '.join(beside)}" if beside else " than the day's other services"
    shows = f"another lesion, site or specimen{others}"
    had = sorted((ar["mods"] or set()) & A.SEPARATE_MODIFIERS)
    if had and dis:
        return {"do": f"{A._cap(A.dispute_words(f))} by {day(dis)} with {note}, which has to show {shows}: {code} went out with {had[0]} already. "
                      f"{_why(f, fx)}.", "line": f"{A._cap(A.dispute_words(f))} with the note: {had[0]} was already on the claim.",
                "steps": ["Same lesion or specimen: let it go."], "needs": [note], "who": "Coder, then the biller", "until": dis, "packet": True}
    how = (f"ask {payer} for a reopening to add 59 or XS to {code}" + (f", by {day(cor['until'])}" if cor["until"] else "") if cor["way"] == "reopening" else
           f"send a corrected claim with 59 or XS on {code}" if cor["way"] == "corrected" else f"add 59 or XS to {code} and {cor['clause']}")
    steps = []
    if ar["mods"] is None:
        steps.append(f"Look at the claim in EMA first. If {code} already carried 59 or an X modifier, do not send it again: {A.dispute_words(f)} with "
                     "the note" + (f" by {day(dis)}." if dis else "."))
    steps += cor["steps"]
    if cor["way"] in ("reopening", "corrected") and dis:
        steps.append(f"If that is refused: {A.dispute_words(f)} with the note by {day(dis)}.")
    steps.append("Same lesion or specimen: let it go.")
    return {"do": f"If the note shows {shows}, {how}. {_why(f, fx)}.", "line": f"If the note shows {shows}, {how}.", "steps": steps,
            "needs": [note], "who": "Coder, then the biller", "until": cor["until"] or dis, "packet": cor["way"] == "dispute"}


def step(f: dict, fx: dict | None, t: str) -> dict:
    # (a whole claim's visit is argued here too where its signal's own words would stand: ema_only.kind)
    out = {"visit": _visit, "period": _period, "apart": _apart}[kind(f, fx) or ("visit" if _is_visit(f) else "period")](f, fx, t)
    before = A.paid_first(f, fx)
    return dict(out, steps=[before] + list(out.get("steps") or [])) if before else out
