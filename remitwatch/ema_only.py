"""The refusals that are not one line of a remittance, read as one: a refusal only EMA holds (signal EMA_DENIED: no remittance
on file), by the reason it was posted with, and a whole claim's (CLAIM_DENIED_UNPAID), by its main line's own reason. Each takes
the step a remittance's refusal of one line for that reason has.

The reads of 24 Dec 2026: such an item said "get the EOB from the payer's portal, then appeal with the record", whatever the
reason EMA had posted beside it. EMA's reason and, where the weekly exports hold them, its remark codes say the same as a
remittance's, so the item takes the same step: a visit refused on the day of a surgery its modifier, a diagnosis its correction,
a late claim its proof of the first filing. Only an item with no reason anywhere is told to get the EOB for the reason.

A whole claim refused said "read the reason: fix and resubmit if it names an error, appeal if the payer is wrong". Its lines say
which it is: the step is the one the same reason gets on a line, for the line the refusal is about (the visit a payer counts in a
surgery, else the dearest line whose remark names something), and the claim's other lines are named beside it.

  codes(conn, items)      the reason and remark codes the exports hold for each item's own lines
  refused_lines(f, fx)    a whole claim's refused lines with their own reasons, the one its step is about first
  keep(det)               both kept in the item's evidence by a run, for its row and the dashboard's copy
  as_answered(f, fx)      the item as a remittance's refusal of one line for that reason would be (None: no reason anywhere)
  kind(f, fx), STEPS      its kind of answer (answer_steps' own kinds first), and the steps this module writes itself

Rules only. Nothing here decides an item's state or its amount.
"""
from __future__ import annotations

import json
import re
from typing import Any

from . import answer_steps as A
from . import states as S
from .codes import EM_CODES
from .states import day, usd

SIGNAL = "EMA_DENIED"
WHOLE = "CLAIM_DENIED_UNPAID"
AS_A_LINE = frozenset({SIGNAL, WHOLE})          # the items read as the refusal of one line
_KEPT = ("code", "svc", "mods", "grp", "carc", "rarc", "charge")
_REMARK = re.compile(r"\b(?:MA?\d{1,3}|N\d{1,3})\b")


# ------------------------------------------------------------------------------------------------------ the codes on file
_SEVERAL = re.compile(r"\b(CO|PR|OA|PI|CR)\s*-\s*([A-Z]?\d{1,3}|[A-Z]\d{1,2})\b")


def _each_reason(grp: str, carc: str) -> list[tuple[str, str]]:
    """The reasons one export row holds: its own, or each of several EMA wrote into one cell ("CO-97 | CO-45 | PR-3 | CO-253"), which read as
    one unknown reason and gave a biller the step of none (the comparison of 24 Dec 2026)."""
    return (_SEVERAL.findall(carc.upper()) if "|" in carc else None) or [(grp, carc)]


def codes(conn: Any, items: list[dict]) -> dict[str, dict]:
    """{finding id: {'carc', 'grp', 'rarc': [...]}} from the weekly exports' payment lines and claim statuses of each item's own
    bill, day and codes: the reason of the newest row that names one, and every remark beside it."""
    want: dict[str, list[dict]] = {}
    for f in items:
        b = S.bill_of(f.get("patient_control_number"))
        if f.get("signal") == SIGNAL and b:
            want.setdefault(b, []).append(f)
    if not want or not S._table(conn, "ema_rows"):
        return {}
    cols = "claim_id, cpt, service_date, carc_group, carc_code, rarc, COALESCE(denial_date, posted_date, transaction_date, ''), COALESCE(payments_cents, 0)"
    base = f"SELECT {cols} FROM ema_rows WHERE family IN ('era_lines', 'claim_status') AND (carc_code IS NOT NULL OR rarc IS NOT NULL)"
    if len(want) > S.ONE_PASS and not S._indexed(conn, "ema_rows", "claim_id"):
        rows = conn.execute(base).fetchall()        # (no index on the serverless image: one pass, never one for every bill)
    else:
        rows = [r for b in sorted(want) for r in conn.execute(f"{base} AND claim_id >= ? AND claim_id < ?", (b, b + "~")).fetchall()]
    found: dict[str, list] = {}
    for cid, cpt, svc, grp, carc, rarc, on, paid in rows:
        for f in want.get(S.bill_of(cid) or "", ()):
            mine = {(str(x[0]).upper(), str(x[1])[:10]) for x in S._ev(f).get("lines") or [] if len(x) > 1} or {(A._code(f), str(f.get("service_date"))[:10])}
            if (not cpt or str(cpt).split(" ")[0].upper() in {c for c, _d in mine}) and (not svc or str(svc)[:10] in {d for _c, d in mine}) and paid <= 0:
                found.setdefault(f["finding_id"], []).extend((str(on)[:10], g, c, str(rarc or "")) for g, c in _each_reason(str(grp or ""), str(carc or "")))
    out = {}
    for f in items:
        got = sorted(found.get(f["finding_id"]) or [])
        reasons = [(g, c) for _d, g, c, _r in got if c and g != "PR" and c not in ("45", "253")] or [(g, c) for _d, g, c, _r in got if c]
        remarks = sorted({m for _d, _g, _c, r in got for m in _REMARK.findall(r.upper())})
        if reasons or remarks:
            out[f["finding_id"]] = {"carc": reasons[-1][1] if reasons else None, "grp": reasons[-1][0] if reasons else None, "rarc": remarks}
    return out


def _line(code: Any, svc: Any, mods: Any, adj: list, rem: Any, charge: Any, top: str) -> dict:
    """One refused line with the reason it was refused for: the claim's own top reason where the line gives it, else its dearest
    one that says something (45, the contract's reduction, only where nothing else stands)."""
    from .detect import IGNORE_CARCS
    adj = [(str(g or ""), str(c or ""), int(a or 0)) for g, c, a in adj if c]
    said = [x for x in adj if x[1] not in IGNORE_CARCS] or adj
    own = next((x for x in said if x[1] == top), None) or max(said, key=lambda x: abs(x[2]), default=("", "", 0))
    return {"code": str(code).split(" ")[0].upper(), "svc": str(svc or "")[:10] or None, "mods": ",".join(sorted(A._set(mods))), "grp": own[0],
            "carc": own[1], "rarc": sorted(set(rem)), "charge": int(charge or 0)}


def _telling(rem: set[str]) -> bool:
    """A remark that names a thing to put right or to answer, so that its line is the one the step is about."""
    named = set(A.DIAGNOSIS_WORDS) | set(A.POLICY_RARCS) | set(A.MODIFIER_WORDS) | A.DOCUMENT_RARCS | {"M97", "N362", "M86", "N130"}
    return bool(rem & named.union(*(x[1] for x in A._ASKS)))


def refused_lines(f: dict, fx: dict | None = None) -> list[dict]:
    """The refused lines of a whole claim, each with its own reason (_KEPT), from its remittance, else as a run kept them. First the
    line its step is about: one refused for the claim's own reason; of those the visit, where the reason says it is part of a
    surgery's payment; then one whose remark names something; then the dearest."""
    from . import surgery_days
    from .detect import AUTH_CARCS
    top, got = A._carc(f), []
    for x in S.own_rows(fx) if fx is not None else []:
        if x.get("line_key") and x.get("code") and x.get("status") != "22" and not (x.get("paid") or 0):
            got.append(_line(x["code"], x.get("svc"), x.get("modifiers"), list(x.get("adj") or []) or list(x.get("cadj") or []),
                             [*(x.get("rmk") or []), *(x.get("crmk") or [])], x.get("charge"), top))
    got = got or [dict(zip(_KEPT, x)) for x in S._ev(f).get("refused_lines") or []]

    def rank(x: dict) -> tuple:
        rem = set(x["rarc"])
        part = x["carc"] in surgery_days.BUNDLE_CARCS or rem & surgery_days.BUNDLE_REMARKS or (x["carc"] in surgery_days.RULES_CARCS and "N130" in rem)
        needs_number = x["carc"] in AUTH_CARCS and bool(surgery_days.course(x["code"]))        # (the drug, never the visit beside it)
        return (bool(top) and x["carc"] != top, not (part and x["code"] in EM_CODES), not needs_number, not _telling(rem), -x["charge"], x["code"])
    return sorted(got, key=rank)


def _as_line(f: dict, x: dict, rest: list[dict]) -> dict:
    """The whole claim's item as the refusal of its line `x`, beside the claim's other lines. `_item`: the item itself, whose
    windows still count (answer_steps.dispute_day)."""
    from .detect import CODING_CARCS, INFO_CARCS
    ev, rem = S._ev(f), set(x["rarc"])
    if x["carc"] in INFO_CARCS or x["carc"] in CODING_CARCS:
        # one corrected claim puts right what every line of it was refused for
        rem = rem.union(*(y["rarc"] for y in rest if y["carc"] == x["carc"]))
    beside = sorted(({y["code"] for y in rest} | {str(c) for c in ev.get("codes_paid_on_the_bill") or []}) - {x["code"]})
    return dict(f, procedure_code=x["code"], service_date=x["svc"] or f.get("service_date"), modifiers=x["mods"] or None, carc=x["carc"] or f.get("carc"),
                carc_group=x["grp"] or f.get("carc_group"), rarc=",".join(sorted(rem)) or None, _item=f,
                evidence=dict(ev, same_day_codes=beside, unpaid=[[x["code"], x["svc"]]], codes=[x["code"]]))


def place_of(conn: Any, claim_key: Any) -> str | None:
    """The place of service of the claim, as its remittance gives it (24: the surgery center, 11: the office)."""
    if not claim_key or "facility_type_code" not in S._cols(conn, "claims"):
        return None
    got = conn.execute("SELECT facility_type_code FROM claims WHERE claim_key = ?", (claim_key,)).fetchone()
    return str(got[0]).strip() if got and got[0] else None


def _keep_place(det: Any) -> None:
    """The place of service beside a refusal over the level of care (186), whose step asks where the service was done."""
    for f in det.findings.values():
        if A._carc(f) == "186" and f.get("signal") in A.REFUSED and f.get("claim_key"):
            place = place_of(det.conn, f["claim_key"])
            if place:
                f["evidence"] = json.dumps(dict(S._ev(f), place=place), default=str)


def _keep_sisters(det: Any) -> None:
    """The patient's other days at a payer whose remittances name no member number (answer_steps.sister_days), for the item's row."""
    items = [f for f in det.findings.values() if f.get("finding_id") and f.get("claim_key") and f.get("signal") != WHOLE]
    got = A.sister_days(det.conn, items) if items else {}
    for f in items:
        ev = S._ev(f)
        had = ev.pop("sister_days", None)
        new = got.get(f["finding_id"])
        if new or had is not None:
            f["evidence"] = json.dumps(dict(ev, **({"sister_days": new} if new else {})), default=str)


def keep(det: Any) -> int:
    """After a run's rules: the reason and remark codes the exports hold, kept in each EMA-only refusal's evidence, and each refused
    line of a whole claim with its own reason."""
    _keep_place(det)
    _keep_sisters(det)
    for f in det.findings.values():
        if f.get("signal") == WHOLE and f.get("claim_key"):
            ev = S._ev(f)
            listed = {(str(p[0]), str(p[1] or "")[:10]) for p in ev.get("unpaid") or [] if len(p) == 2}
            got = [_line(x["procedure_code"], x.get("service_date"), x.get("modifiers"), list(det.adj.get(x["line_key"], [])) or list(det.claim_adj.get(f["claim_key"], [])),
                         [*det.rem.get(x["line_key"], []), *det.claim_rem.get(f["claim_key"], [])], x.get("charge_cents"), A._carc(f))
                   for x in det.lines_by_claim.get(f["claim_key"], [])
                   if (str(x.get("procedure_code")), str(x.get("service_date") or "")[:10]) in listed and not (x.get("paid_cents") or 0)]
            had = ev.pop("refused_lines", None)
            if got or had is not None:
                f["evidence"] = json.dumps(dict(ev, **({"refused_lines": [[x[k] for k in _KEPT] for x in got[:12]]} if got else {})), default=str)
    items = [f for f in det.findings.values() if f.get("signal") == SIGNAL and f.get("finding_id")]
    got = codes(det.conn, items) if items else {}
    for f in items:
        ev = S._ev(f)
        had = ev.pop("ema_codes", None)
        new = got.get(f["finding_id"])
        if new or had is not None:
            f["evidence"] = json.dumps(dict(ev, **({"ema_codes": new} if new else {})), default=str)
    _keep_whole_back(det)
    return len(got)


def _keep_whole_back(det: Any) -> None:
    """The day the payer took back the full code it had counted this part of it in (answer_steps.whole_taken_back), for the item's row."""
    items = [f for f in det.findings.values() if f.get("finding_id") and f.get("claim_key")]
    got = A.whole_taken_back(det.conn, [reading(f) if f.get("signal") in AS_A_LINE else f for f in items]) if items else {}
    for f in items:
        ev = S._ev(f)
        had = ev.pop("whole_back", None)
        new = got.get(f["finding_id"])
        if new or had is not None:
            f["evidence"] = json.dumps(dict(ev, **({"whole_back": new} if new else {})), default=str)


def the_refusal_in(text: Any) -> tuple[str, str] | None:
    """(group, code) of the refusal in a reason EMA wrote with every reduction beside it ('CO-97 | CO-253 | CO-45'): the one that is no
    contract reduction, no sequestration and not the patient's share. None for a single reason, and where none is left or more than
    one: those have to be read. (24 Dec 2026: such a line said "read the reason", whatever it was.)"""
    from .ema_ledger import reason_class
    said = set(re.findall(r"\b([A-Z]{2})-?([A-Z]?\d{1,3})\b", str(text or "").upper()))
    left = {x for x in said if reason_class(*x) not in ("routine", "patient")}
    return left.pop() if len(left) == 1 and len(said) > 1 else None


def reading(f: dict, fx: dict | None = None) -> dict:
    """The item with its code, its reason, its remarks, its group and the modifiers it went out with. A whole claim: by its main
    line (refused_lines). A refusal only EMA holds: from wherever EMA holds them, its own posting first, then the exports."""
    if f.get("signal") == WHOLE:
        lines = refused_lines(f, fx)
        return _as_line(f, lines[0], lines[1:]) if lines else f
    got = (fx or {}).get("ema_codes") or S._ev(f).get("ema_codes") or {}
    posted = [z for z in ((fx or {}).get("ema") or {}).get("reasons") or [] if z.get("code") and z.get("grp") not in ("", "PR", None) and z.get("cls") != "routine"]
    last = max(posted, key=lambda z: str(z.get("last") or z.get("first") or ""), default={})
    one = the_refusal_in(got.get("carc"))
    got = dict(got, grp=one[0], carc=one[1]) if one else got
    carc = A._carc(f) or got.get("carc") or str(last.get("code") or "")
    grp = A._group(f, fx) or (got.get("grp") if carc == (got.get("carc") or "") else None) or (last.get("grp") if carc == str(last.get("code") or "") else None)
    from . import surgery_days
    mods = surgery_days._around(f, fx).get("mods")
    code = f.get("procedure_code")
    if not code:
        # several lines under one posting: the visit, where the reason counts it in a surgery, else the first of them
        lines = [str(x[0]).split(" ")[0].upper() for x in S._ev(f).get("lines") or [] if x and x[0]]
        code = next((c for c in lines if carc in surgery_days.BUNDLE_CARCS and c in EM_CODES), None) or (lines or [None])[0]
    # (`_ema_only`: dated by the payer's dispute window whatever puts the refusal right: answer_steps.dispute_day)
    return dict(f, procedure_code=code, carc=carc or None, carc_group=grp or None, rarc=f.get("rarc") or ",".join(got.get("rarc") or []) or None,
                modifiers=f.get("modifiers") or (",".join(sorted(mods)) if mods else None), _ema_only=f.get("signal") == SIGNAL)


def as_answered(f: dict, fx: dict | None = None) -> dict | None:
    """The item under the signal, the category and the kind of work detection gives a remittance's refusal of one line for the
    same reason, so that every rule of those speaks for it too. None: no reason is on file anywhere."""
    r = reading(f, fx)
    return under_its_reason(r) if A._carc(r) or A.remarks(r) else None


def under_its_reason(r: dict) -> dict:
    """A refusal of one line under the signal, the category and the kind of work its reason and remarks have in detection."""
    from . import detect as D
    from .codes import ADD_ON_CODES, GLOBAL_DAYS
    c, rem, mods, visit = A._carc(r), A.remarks(r), A._mods(r), A._code(r) in EM_CODES
    if c in D.BUNDLING_CARCS and visit:
        # as detection reads a refused visit: by the modifier it went out with
        major = any(GLOBAL_DAYS.get(str(x)) == 90 for x in S._ev(r).get("same_day_codes") or [])
        sig = (("EM_BUNDLED_MOD24", "appeal") if "24" in mods and (c == "B20" or "M86" in rem or not mods & {"25", "57"}) else
               ("EM_BUNDLED_MOD25", "appeal") if "25" in mods else
               ("EM_BUNDLED_MOD57_MAJOR", "appeal") if "57" in mods and major else
               ("EM_BUNDLED_MOD57_MINOR", "correct_and_resubmit") if "57" in mods else ("EM_BUNDLED_NO_MODIFIER", "correct_and_resubmit"))
    elif c in D.BUNDLING_CARCS:
        sig = ("ADDON_BUNDLED" if A._code(r) in ADD_ON_CODES else "PROCEDURE_BUNDLED", "appeal")
    elif c in D.INFO_CARCS or not c:
        sig = (("DENIED_MISSING_MODIFIER" if rem & set(D.MODIFIER_RARCS) else "DENIED_CODING" if rem & set(D.CODING_RARCS) else "DENIED_MISSING_INFO"),
               "correct_and_resubmit")
    else:
        sig = next((s for group, s in ((D.CODING_CARCS, ("DENIED_CODING", "correct_and_resubmit")), (D.PRIMARY_CARCS, ("DENIED_MISSING_PRIMARY", "review")),
                                       (D.AUTH_CARCS, ("DENIED_AUTH", "appeal")), (D.LEVEL_CARCS, ("DENIED_LEVEL_OF_SERVICE", "appeal")),
                                       (D.MEDNEC_CARCS, ("DENIED_MEDICAL_NECESSITY", "appeal")), (D.FREQ_CARCS, ("DENIED_FREQUENCY", "appeal")),
                                       (D.TIMELY_CARCS, ("DENIED_TIMELY_FILING", "review")), (D.PROVIDER_CARCS, ("DENIED_PROVIDER", "review")),
                                       (D.DUP_CARCS, ("DENIED_DUPLICATE_UNPAID", "review")), (D.NONCOV_CARCS, ("DENIED_NONCOVERED", "review")))
                    if c in group), ("DENIED_OTHER", "review"))
    return dict(r, signal=sig[0], actionable=sig[1], category="bundling" if c in D.BUNDLING_CARCS else "denial")


def line_read(f: dict, fx: dict | None, k: str | None) -> dict:
    """The item as its step reads it: a refusal only EMA holds or a whole claim as the refusal of one line, any other as it is."""
    if f.get("signal") not in AS_A_LINE:
        return f
    if f.get("signal") == SIGNAL and k in A.AROUND:
        return reading(f, fx)
    return as_answered(f, fx) or reading(f, fx)


# --------------------------------------------------------------------------------------------------- its kind, and the steps
def kind(f: dict, fx: dict | None = None) -> str | None:
    """The kind of answer the reason is: the surgeries around the service (surgery_days), then answer_steps' own kinds as a
    remittance's refusal has them, then the ones here. None: a reason whose signal's own step stands (story._own_work)."""
    from . import surgery_days
    from .detect import DUP_CARCS, INFO_CARCS, NONCOV_CARCS, TIMELY_CARCS
    g = as_answered(f, fx)
    if not g:
        return "no_reason"
    if f.get("signal") == WHOLE:
        k, c = A.kind(g, fx), A._carc(g)
        return k or ("no_remark" if c in INFO_CARCS and not A.remarks(g) else "duplicate" if c in DUP_CARCS else
                     None if not g["signal"].startswith("EM_BUNDLED") else
                     # (a visit whose claim carried the one modifier the day calls for: argued as billed, against that surgery by name)
                     "visit" if surgery_days.calls_for(g, surgery_days._around(g, fx)) else "counted_in")
    k = surgery_days.kind(reading(f, fx), fx)
    # (a facility's payment and another provider's service say more than 'part of another service')
    k = k if k and k != "apart" else A.kind(g, fx) or k
    if k == "apart" and surgery_days.course(A._code(g)) == "radiation":
        return "session"
    if k:
        return k
    c = A._carc(g)
    return ("no_remark" if c in INFO_CARCS and not A.remarks(g) else "duplicate" if c in DUP_CARCS else "other_first" if c in S.COB_CARCS else
            "late" if c in TIMELY_CARCS else "not_covered" if c in NONCOV_CARCS else
            "counted_in" if g["signal"].startswith("EM_BUNDLED") else None)


def visit_beside(f: dict, fx: dict | None, t: str) -> str | None:
    """A visit refused with the claim for an authorization it does not need: only the drug, or the procedure, needs the number (the
    read of 24 Dec 2026)."""
    from .detect import AUTH_CARCS
    lines = refused_lines(f, fx) if f.get("signal") == WHOLE else []
    visit = next((x for x in lines if x["code"] in EM_CODES and x["carc"] in AUTH_CARCS), None)
    rest = list(dict.fromkeys(x["code"] for x in lines if x["code"] not in EM_CODES))
    if not visit or not rest:
        return None
    dis = A.dispute_day(f, fx, t)
    ask = f"{A.dispute_words(f)} for it" + (f" by {day(dis)}" if dis else "")
    return (f"The visit {visit['code']} needs no authorization: {ask} as a service of its own"
            + (" (25 is on it)." if "25" in A._set(visit["mods"]) else ", with 25 on it if the note shows one.")
            + f" Only {' and '.join(rest[:4])} need{'s' if len(rest) == 1 else ''} the number.")


def whole_claim(f: dict, fx: dict | None, out: dict, t: str) -> None:
    """What a whole claim's step says beside its main line's: every line refused with it, and each line refused for a reason of its
    own, with that reason's step in a sentence."""
    from . import surgery_days
    lines = refused_lines(f, fx)
    if len({x["code"] for x in lines}) < 2:
        return
    first, more, seen = lines[0], [], set()
    ar = surgery_days._around(_as_line(f, first, lines[1:]), fx)
    for i, x in enumerate(lines[1:], 1):
        # (a visit and a procedure refused as part of another payment are two questions; any other reason said twice is one)
        same = x["carc"] == first["carc"] and (x["carc"] not in surgery_days.BUNDLE_CARCS or (first["code"] in EM_CODES) == (x["code"] in EM_CODES))
        said = (x["code"], x["carc"], tuple(x["rarc"]))
        if same or said in seen:
            continue
        seen.add(said)
        kept = dict(ar, mods=A._set(x["mods"]), day=[y for y in ar["day"] if y["code"] != x["code"]])
        r = _as_line(f, x, lines[:i] + lines[i + 1:])
        r = dict(r, signal=WHOLE, evidence=dict(r["evidence"], around=surgery_days.kept(kept), refused_lines=[[x[k] for k in _KEPT]]), _item=None)
        got = A.own(r, None, t)
        why = A._named(r, None, *x["rarc"][:3])
        more.append(f"{x['code']} was refused for a reason of its own {why}: " + (got["line"] if got else
                    f"{A._low(S._code_meaning(x['carc']) or 'see the remittance')}."))
    out["steps"].insert(0, f"{A._payer(f)} refused the whole claim ({', '.join(dict.fromkeys(x['code'] for x in lines))}): what goes out covers every line of it.")
    visit = visit_beside(f, fx, t)
    if visit:
        out["steps"].insert(1, visit)
    out["steps"] += more[:4]


def posted_words(f: dict) -> str:
    """The first thing to know about the step: where its reason comes from, and what the EOB still adds."""
    return (f"No remittance reached RemitWatch for this answer: the reason is the one EMA posted. Download the EOB from {A._poss(A._payer(f))} portal: "
            "the request needs its claim number, and a remark code on it says more.")


def _code_said(f: dict, fx: dict | None) -> str:
    """'CO-16': the reason by its code alone, as the subject of a sentence."""
    return A._named(f, fx).strip("()") or "the reason"


def _dispute(f: dict, fx: dict | None, t: str, how: str) -> str:
    dis = A.dispute_day(f, fx, t)
    return f"{A.dispute_words(f)} {how} by {day(dis)}" if dis else f"let it go: {A._no_dispute(f)}"


def _likely(f: dict, fx: dict | None, t: str) -> tuple[str, list[str]] | None:
    """The likely reason of a refusal EMA holds no reason for, from the patient's own services around it (surgery_days): counted in a
    procedure of the same day, or in an earlier surgery's follow-up period. (what it was counted in, the steps for when the EOB says
    so), else None (the comparison of 24 Dec 2026: "get the EOB" and nothing on what to look for in it)."""
    from . import surgery_days as D
    g = dict(reading(f, fx), carc="97", carc_group="CO")
    ar, k, code = D._around(g, fx), D.kind(g, fx), A._code(f)
    e = ar["earlier"][0] if ar["earlier"] else None
    beside = list(dict.fromkeys(x["code"] for x in ar["day"]))[:4]
    period = f"the follow-up period of the {e['code']} of {day(e['date'])} ({e['days']} days)" if e else ""
    lim, dis = A.corrected_limit(g, t), A.dispute_day(f, fx, t)
    by = f"by {'about ' if lim['state'] != 'open' else ''}{day(lim['date'])}" if lim["state"] in ("open", "about", "common") else ""
    had = sorted((ar["mods"] or set()) & D.PERIOD_MODIFIERS)
    if e and not k and had:
        # it went out as a service of that period already: whether the modifier is the right one is the question
        what, do = period, (f"{code} went out with {had[0]} already. Have the coder check it: 79 is for a service that had nothing to do with that "
                            "surgery, 58 for a step planned at it. It fits: " + (f"dispute the denial with both notes by {day(dis)}" if dis else "let it go")
                            + f". It does not: send a corrected claim{' ' + by if by else ''}.")
    elif k in ("visit", "apart") and beside:
        what, do = f"the payment of {D._and(beside)}, done the same day" + (f", or in {period}" if e else ""), A._cap(D.step(g, fx, t)["line"])
    elif k and e:
        what, do = period, A._cap(D.step(g, fx, t)["line"])
    else:
        return None
    last = [] if not k else ([f"a corrected claim {by}"] if by else []) + ([f"a dispute by {day(dis)}"] if dis else [])
    return what, [f"The EOB says it is part of another service, or of a surgery's follow-up (97 or a bundling remark): {A._low(do)}",
                  *([f"The last days: {', '.join(last)}."] if last else [])]


def _priced(f: dict) -> dict | None:
    """What EMA shows the payer priced and left unpaid (ema_checks.ema_denials): {'whole': the item is nothing else, 'left': its cents,
    'lines': 'CODE priced at $X' of the lines beside the refused ones}."""
    ev = S._ev(f)
    if ev.get("priced"):
        return {"whole": True, "left": int(ev["priced"]), "lines": []}
    beside = [x for x in ev.get("priced_beside") or [] if isinstance(x, (list, tuple)) and len(x) == 2]
    return {"whole": False, "left": 0, "lines": [f"{c} priced at {usd(left)}" for c, left in beside]} if beside else None


def _and_all(words: list[str]) -> str:
    return " and ".join([", ".join(words[:-1]), words[-1]] if len(words) > 2 else words)


def _next_insurer(fx: dict | None) -> str | None:
    """The second insurer EMA lists on the claim, by its name; None where it lists none, or a stand-in ('CONFIRM W/PATIENT')."""
    names = [str(ln.get("secondary_payer") or "").strip() for ln in ((fx or {}).get("ema") or {}).get("lines") or []]
    return next((S.name_words(n, n) for n in names if n.lower() not in ("", "none", "-") and not A.NO_PLAN.search(n)), None)


def _priced_whole(f: dict, fx: dict | None, left: int) -> dict:
    """An answer EMA posted with a price and no payment: what it left is most likely the patient's, and only the EOB says so."""
    payer, code, nxt = A._payer(f), A._code(f), _next_insurer(fx)
    return {"do": f"Get the EOB: EMA shows that {payer} priced {code} at {usd(left)} and paid nothing, with no reason posted. That is usually the "
                  "patient's copay or deductible.",
            "line": f"Get the EOB: EMA shows the payer priced it at {usd(left)} and paid nothing, usually the patient's copay or deductible.",
            "steps": [f"Download the EOB from {A._poss(payer)} portal for the check of that answer (EMA shows the posting day).",
                      f"The EOB puts the {usd(left)} on the patient: " + (f"send {nxt} the claim with that EOB." if nxt else
                                                                         "bill the patient's second insurance with that EOB, or the patient if there is none.")
                      + " Never bill a patient whom Medicaid or a Medicare Savings Program covers for it.",
                      "The EOB shows a payment: post it. It gives a reason for paying nothing: work that reason."],
            "needs": [], "who": "Biller", "until": None, "packet": False}


def unpaid_how(f: dict) -> str | None:
    """How an answer EMA alone holds, with no reason beside it, left every line of the item unpaid (ema_checks._left_unpaid): 'taken_off' (the
    whole charge as the contract's reduction, nothing allowed), 'taken_back' (paid, and the payment taken back), 'nothing' (it answered the
    visit and paid nothing), else None."""
    from .ema_checks import NOTHING_PAID, TAKEN_BACK, TAKEN_OFF
    said = {str(x[3]) for x in S._ev(f).get("lines") or [] if isinstance(x, (list, tuple)) and len(x) > 3} if f.get("signal") == SIGNAL else set()
    return {TAKEN_OFF: "taken_off", TAKEN_BACK: "taken_back", NOTHING_PAID: "nothing"}.get(said.pop()) if len(said) == 1 else None


def taken_back(f: dict, fx: dict | None) -> dict | None:
    """The payment EMA shows the payer took back: {'cents', 'on' (the day it was posted), 'back_on'}; None where EMA's postings don't show both."""
    pays = [p for p in ((fx or {}).get("ema") or {}).get("pays") or [] if p.get("posted") and int(p.get("cents") or 0)]
    came, back = [p for p in pays if p["cents"] > 0], [p for p in pays if p["cents"] < 0]
    if not came or not back:
        return None
    return {"cents": sum(p["cents"] for p in came), "on": min(str(p["posted"])[:10] for p in came), "back_on": max(str(p["posted"])[:10] for p in back)}


BASIS = {"taken_off": "EMA shows the whole charge taken off as the contract's reduction, no remittance on file",
         "taken_back": "EMA shows it paid and then taken back, no remittance on file", "nothing": "Not paid in EMA, no remittance on file"}


def verdict_words(f: dict, fx: dict | None) -> str | None:
    """What EMA alone shows of such an answer, as the verdict's sentence; None for any other item, and for a plain $0 (story's own words)."""
    how, payer, back = unpaid_how(f), A._payer(f), taken_back(f, fx)
    if how == "taken_off":
        charge = int(S._ev(f).get("charge_cents") or 0) or sum(int(x[2] or 0) for x in S._ev(f).get("lines") or [])
        return f"Unpaid: {payer} took the whole charge ({usd(charge)}) off as the contract's reduction and allowed nothing, by EMA's posting"
    if how == "taken_back":
        return (f"Paid, then taken back: EMA shows {usd(back['cents'])} from {payer} on {day(back['on'])}, taken off again on {day(back['back_on'])}, "
                "and nothing paid since" if back else f"Paid, then taken back: EMA shows {payer} paid it and took the payment back, and nothing paid since")
    return None


def _the_answer(f: dict) -> str:
    return f"Download the EOB from {A._poss(A._payer(f))} portal for the check that carried the answer (EMA shows the posting day)."


def _taken_off(f: dict, fx: dict | None, t: str) -> dict:
    """The whole charge written down as the contract's reduction, nothing allowed (1 Jan 2027): the EOB often names a reason EMA does not
    hold; where it names none, the payer has no price for the code, and is asked for one (answer_steps._unpriced)."""
    payer, dis, guess = A._payer(f), A.dispute_day(f, fx, t), _likely(f, fx, t)
    every = _and_all(list(dict.fromkeys(str(x[0]) for x in S._ev(f).get("lines") or [])) or [A._code(f)])
    ask = ("file a redetermination" if A._medicare(f) else "send a payment reconsideration") + (f" by {day(dis)}" if dis else "")
    usual = int(f.get("expected_cents") or 0) if any(str(b).startswith("the payer's usual rate") for b in S._ev(f).get("expected_basis") or []) else 0
    return {"do": f"Get the EOB: EMA shows that {payer} took the whole charge of {every} off as the contract's reduction (CO-45), allowed nothing and gave "
                  "no other reason.",
            "line": "Get the EOB: EMA shows the payer took the whole charge off as the contract's reduction (CO-45) and allowed nothing.",
            "steps": [_the_answer(f), *(guess[1] if guess else []),
                      f"It gives {'another' if guess else 'a'} reason: work that one.",
                      f"It shows CO-45 alone: {payer} has no price on file for {every}, for this clinician or this place. Ask it for the price of its fee schedule"
                      + (f" (about {usd(usual)} by what it allows elsewhere)" if usual else "") + f". No price follows: {ask}.",
                      "It shows a price or a payment: EMA's posting is wrong. Post what the EOB says.",
                      "Do not bill the patient: the payer put the amount on the practice (CO)."],
            "needs": [], "who": "Biller", "until": dis, "packet": False}


def _took_back(f: dict, fx: dict | None, t: str) -> dict:
    """Paid, taken back, and nothing since, by EMA's postings alone."""
    payer, code, dis, back = A._payer(f), A._code(f), A.dispute_day(f, fx, t), taken_back(f, fx)
    when = f": EMA shows {usd(back['cents'])} posted on {day(back['on'])} and taken off again on {day(back['back_on'])}, and nothing paid since" if back else ""
    return {"do": f"Find out why {payer} took its payment of {code} back{when}.",
            "line": "Find out why the payer took its payment back: EMA shows nothing paid since.",
            "steps": [f"Download the EOB of the takeback from {A._poss(payer)} portal: it gives the reason.",
                      f"{payer} paid it again on another check: post that payment, and the item closes.",
                      "Another plan pays first, or the patient had no cover that day: find that plan and send it the claim.",
                      "Any other reason: " + (f"send a corrected claim for something missing or wrong, or {_dispute(f, fx, t, 'with the note')}." if dis else
                                              "work that reason.")],
            "needs": [], "who": "Biller", "until": dis, "packet": False}


def _no_reason(f: dict, fx: dict | None, t: str) -> dict:
    payer = A._payer(f)
    if f.get("signal") == WHOLE:
        return {"do": f"Ask {payer} why it refused the claim: its remittance gives no reason code.",
                "line": "Ask the payer why it refused the claim: its remittance gives no reason code.",
                "steps": [f"Look the claim up on {A._poss(payer)} portal, or call, and write down the reason and the reference number.",
                          "Then work that reason: a corrected claim for something missing or wrong, a dispute with the note for a decision, let it go "
                          "where the payer is right."],
                "needs": [], "who": "Biller", "until": A.dispute_day(f, fx, t), "packet": False}
    priced = _priced(f)
    if priced and priced["whole"]:
        return _priced_whole(f, fx, priced["left"])
    how = unpaid_how(f)
    if how in ("taken_off", "taken_back"):
        return (_taken_off if how == "taken_off" else _took_back)(f, fx, t)
    guess = _likely(f, fx, t)
    likely = f" The likely one: {payer} counted it in {guess[0]}." if guess else ""
    said, short = ((f"{payer} paid nothing for {A._code(f)} and holds no reason for it", "the payer paid nothing for it and holds no reason") if how else
                   (f"{payer} refused {A._code(f)} and holds no reason code for it", "the refusal and holds no reason code for it"))
    return {"do": f"Get the EOB for the reason: EMA shows that {said}.{likely}",
            "line": f"Get the EOB for the reason: EMA shows {short}.{likely}",
            "steps": [_the_answer(f) if how else f"Download the EOB from {A._poss(payer)} portal for the check that carried the refusal (EMA shows the posting day).",
                      *(guess[1] if guess else []),
                      *([f"EMA shows {_and_all(priced['lines'])} with nothing paid on it: usually the patient's copay or deductible, which the same "
                         "EOB shows. Bill it then; it is no part of this refusal."] if priced else []),
                      *(["Do not bill the patient: a Medicaid member owes nothing for it."] if how and f.get("payer_kind") == "medicaid" else []),
                      ("It gives another reason: a corrected claim for something missing or wrong, a dispute with the note for a decision, let it go "
                       "where the payer is right." if guess else
                       "Then work the reason and remark codes on it: a corrected claim for something missing or wrong, a dispute with the note for a "
                       "decision, let it go where the payer is right.")],
            "needs": [], "who": "Biller", "until": None, "packet": False}


def _no_remark(f: dict, fx: dict | None, t: str) -> dict:
    payer, code, cor = A._payer(f), A._code(f), A.correction(f, fx, t)
    said = f"{_code_said(f, fx)} says only that something on the claim of {code} was missing or wrong"
    if f.get("_item"):
        # a remittance that names nothing: only the payer can say what it missed
        return {"do": f"Ask {payer} what was missing or wrong on the claim, put it right and {cor['clause']}: {said}, and its remittance has no remark code.",
                "line": f"Ask the payer what was missing on the claim, put it right and {cor['clause']}.",
                "steps": [f"Its portal often shows more than the remittance; else call with claim number {A._claim_number(fx)}." if A._claim_number(fx) else
                          "Its portal often shows more than the remittance; else call."] + cor["steps"],
                "needs": [], "who": "Biller", "until": cor["until"], "packet": False}
    steps = [f"The remark code is on {A._poss(payer)} EOB (its portal), beside the reason: it names what was missing."]
    if A._medicare(f):
        new = A.new_claim_day(f)
        steps.append("The remark MA130 on it: Medicare returned the claim. Send a new claim with it put right"
                     + (f" by {day(new)}, one year from the service" if new else "") + ", never an appeal or a reopening.")
    return {"do": f"Get the remark code from {A._poss(payer)} EOB, put right what it names and {cor['clause']}: {said}.",
            "line": f"Get the remark code from the EOB, put right what it names and {cor['clause']}.", "steps": steps + cor["steps"],
            "needs": [], "who": "Biller", "until": cor["until"], "packet": False}


def _duplicate(f: dict, fx: dict | None, t: str) -> dict:
    payer, code, svc = A._payer(f), A._code(f), day(f.get("service_date"))
    taken = A.copy_of_taken(f, fx)
    if taken:
        return A.pay_it_again(f, fx, taken, A.dispute_day(f, fx, t), "The takeback has to be posted in EMA too, so the line shows open.")
    return {"do": f"Find the claim {payer} says this one repeats, and work that claim's answer: it took {code} of {svc} for a second copy {A._named(f, fx)}.",
            "line": "Find the claim the payer says this one repeats, and work that claim's answer.",
            "steps": [f"Look in EMA for another claim with {code} for {svc}, and on {A._poss(payer)} portal for the claim number it counted first.",
                      "That claim was paid: post the payment, and the item closes.",
                      "It was refused: work that refusal by its own reason and its own last day. This answer opens no new window.",
                      f"No other claim is there: {_dispute(f, fx, t, 'as never paid')}, asking for the claim number and check it counted."],
            "needs": [], "who": "Biller", "until": A.dispute_day(f, fx, t), "packet": False}


def _other_first(f: dict, fx: dict | None, t: str) -> dict:
    payer, svc = A._payer(f), day(f.get("service_date"))
    return {"do": f"Find out which insurer pays first for {svc}: {payer} says another one does {A._named(f, fx)}.",
            "line": "Find out which insurer pays first for that day, and bill it before this one.",
            "steps": [f"Run an eligibility check for {svc} and ask the patient which plans they had.",
                      f"Another plan pays first: send it the claim now, then send its EOB to {payer}.",
                      f"{payer} pays first: the patient has to tell it so. Then ask it to reprocess the claim."],
            "needs": [], "who": "Biller", "until": None, "packet": False}


def _not_covered(f: dict, fx: dict | None, t: str) -> dict:
    payer, code, cor = A._payer(f), A._code(f), A.correction(f, fx, t)
    patients = A._group(f, fx) == "PR"
    return {"do": f"Get the remark code from {A._poss(payer)} EOB: {_code_said(f, fx)} says {code} is not covered and not why.",
            "line": "Get the remark code from the EOB: the reason says the service is not covered and not why.",
            "steps": [f"A coverage policy (N115 or N386): compare the diagnosis billed with it. Wrong or missing on the claim: put it right and {cor['clause']}. "
                      f"Right, and the note meets the policy: {_dispute(f, fx, t, 'with the note')}.",
                      "A service the plan leaves out: let it go. " + ("The amount is the patient's (PR): bill the patient." if patients else
                                                                    "Do not bill the patient: the payer put the amount on the practice (CO).")],
            "needs": [], "who": "Biller", "until": A.dispute_day(f, fx, t), "packet": False}


def _session(f: dict, fx: dict | None, t: str) -> dict:
    """A radiation service (its guidance, its planning) counted in the day's treatment: it is no lesion and no specimen, so no 59 or XS
    says it was one. The treatment record argues it, and the payer's own payments of it on other days (the read of 24 Dec 2026)."""
    from . import surgery_days
    payer, code, dis = A._payer(f), A._code(f), A.dispute_day(f, fx, t)
    beside = sorted({x["code"] for x in surgery_days._around(f, fx)["day"]} | set(A._other_codes(f, fx)) - {code})
    beside = [c for c in beside if c != code]
    day_s = f"the day's {', '.join(beside)}" if beside else "the day's other services"
    how = f"{A._cap(A.dispute_words(f))} by {day(dis)}" if dis else f"{A._cap(A.dispute_words(f))} if {A._poss(payer)} window is still open"
    return {"do": f"{how} with the treatment record, which has to show {code} as a service of its own beside {day_s}: {payer} counts it in another service's payment "
                  f"{A._named(f, fx)}.",
            "line": f"{A._cap(A.dispute_words(f))} with the treatment record, which has to show {code} as a service of its own that day.",
            "steps": [f"Look in EMA for other days of the same course on which {payer} paid {code}, and name them in the letter: it paid the same service beside the "
                      "same treatment.",
                      f"It paid those days with a modifier on {code} (59, say) and this one went out without: send this one with it, and say so.",
                      "The record shows no work of its own that day: let it go."],
            "needs": ["the treatment record of the day", f"a day of the course on which {payer} paid {code}"], "who": "Biller", "until": dis, "packet": True}


def _counted_in(f: dict, fx: dict | None, t: str) -> dict:
    payer, code, svc, cor = A._payer(f), A._code(f), day(f.get("service_date")), A.correction(f, fx, t)
    return {"do": f"Find the procedure {payer} counts {code} in {A._named(f, fx)}: none of that day, or of the 90 days before it, is on file here.",
            "line": "Find the procedure the payer counts the visit in: none is on file for that day or the 90 days before it.",
            "steps": [f"{A._cap(A._poss(payer))} EOB or portal names it; so does the patient's chart around {svc}.",
                      f"The note shows a problem of its own: add the modifier that says so and {cor['clause']}: 25 beside a procedure of the same day, 24 "
                      "inside an earlier surgery's follow-up period, 57 for the decision for a major surgery.", *cor["steps"],
                      "The visit was that procedure's own care: let it go."],
            "needs": [f"the visit note of {svc}"], "who": "Coder, then the biller", "until": cor["until"] or A.dispute_day(f, fx, t), "packet": False}


STEPS = {"no_reason": _no_reason, "no_remark": _no_remark, "duplicate": _duplicate, "other_first": _other_first, "late": A._late, "not_covered": _not_covered,
         "counted_in": _counted_in, "session": _session}
