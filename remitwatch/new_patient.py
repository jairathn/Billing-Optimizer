"""A new-patient visit (99202 to 99205) billed for a patient the practice saw within three years (the read of the billers' list
against its raw rows, 24 Dec 2026).

A patient is new only when no clinician of the same group and specialty gave them a service face to face in the three years before
(the CPT definition Medicare and the plans follow). A payer that finds the earlier visit pays the new visit at a lower or an
established level, and that payment is right: the higher new-patient level was never owed, and no note proves it. What can still be
owed is the established level of the same work (99204 is 99214's work): where the payer allows more for it than it allowed, the
difference is the item, and the step is a coder's check of the code, then a claim corrected to the established code.

Rules only. Every claim on file is the practice's own, one group and specialty (stakes.postop_of reads it so); a laboratory's or a
pathologist's service is no visit. The earlier service is found by patient_days, on any bill of the patient, answered or only sent."""
from __future__ import annotations

from typing import Any, Mapping

from . import patient_days
from .codes import EM_CODES, GLOBAL_DAYS

KEY = "seen_before"
YEARS = 3
# each new-patient level and the established level of the same medical decision making
ESTABLISHED = {"99202": "99212", "99203": "99213", "99204": "99214", "99205": "99215"}
# the items of a visit its payer answered at a lower or another level than the one billed. A visit allowed at a lower level's rate
# with no word of a change (DOWNCODE_RATE) is not one: nothing says the payer looked at the code
LOWERED = frozenset({"DOWNCODE_SVC06", "DOWNCODE_VS_BILLED", "DOWNCODE_CHARGE", "DOWNCODE_LEVEL_REDUCED", "DOWNCODE_LINE_SWAP", "CODE_CHANGED"})
RETIRED = "new_patient_seen_before"         # the counter of the items this rule ends (stakes.retire): nothing more is owed


def wanted(det: Any, l: Mapping) -> bool:
    """A line the look-up of the patient's other days is needed for (patient_days.Days): a new-patient visit answered under another
    code, or under a lower one than the claim or its charge says was billed, or with a reason that names its level. Never every new
    patient's visit: the look-up holds the days of the patients it is asked for."""
    from .detect import LEVEL_CARCS, LEVEL_RARCS
    code, orig = l.get("procedure_code"), l.get("original_procedure_code")
    if orig in ESTABLISHED:
        return orig != code
    if code not in ESTABLISHED:
        return False
    return bool(any(rc in LEVEL_CARCS for _g, rc, _a in det.adj.get(l["line_key"], ())) or LEVEL_RARCS & set(det.rem.get(l["line_key"], ()))
                or det.billed_higher(l, code) or det.fees.implied_original(l["year"], code, l.get("charge_cents")))


def billed_code(l: Mapping, evidence: Mapping | None) -> str | None:
    ev = evidence or {}
    return ev.get("billed_code") or l.get("original_procedure_code") or ev.get("charge_implies") or l.get("procedure_code")


def _since(day: str) -> str:
    """The day three years before (a leap day's is Feb 28)."""
    y, md = str(int(day[:4]) - YEARS), day[5:]
    return f"{y}-{'02-28' if md == '02-29' else md}"


def seen(det: Any, l: Mapping) -> dict | None:
    """The newest visit or procedure the practice billed for the patient in the three years before the line's day, on another bill:
    {'code', 'date', 'claim', 'sent' (only the claim as sent shows it)}, or None. A nurse's visit (99211), a laboratory or
    pathology service and a drug are no service of a clinician face to face."""
    from .detect import bill_of
    dos, own = patient_days._day(l.get("service_date")), bill_of(l.get("patient_control_number"))
    if not dos:
        return None
    best = None
    for x in patient_days.of(det).rows(l.get("claim_key")):
        c = x["code"]
        if x["bill"] == own or not (_since(dos) < x["date"] < dos) or "26" in x["mods"]:
            continue
        if not ((c in EM_CODES and c != "99211") or GLOBAL_DAYS.get(c) in (0, 10, 90)):
            continue
        k = (x["date"], x["status"] == "allowed", c)
        if best is None or k > best[0]:
            best = (k, x)
    if best is None:
        return None
    x = best[1]
    return {"code": x["code"], "date": x["date"], "claim": x["claim"], "sent": x["status"] == patient_days.SENT}


def lowered(det: Any, signal: str, l: Mapping | None, evidence: Mapping | None, expected: Any, shortfall: Any) -> dict | None:
    """What a lowered new-patient visit is worth where the patient was seen before: {'billed', 'code' (the established level of the
    same work), 'price' (what the payer allows for it), 'allowed', 'owed' (what that is above what it allowed, 0 for none), 'basis',
    **seen}. None where the rule says nothing: another kind of item or code, a patient with no earlier service on file, or no price of
    the payer's for the established level (the item then stays as it was, never dropped on a guess)."""
    billed = billed_code(l or {}, evidence)
    if signal not in LOWERED or billed not in ESTABLISHED or not l or not l.get("line_key"):
        return None
    before = seen(det, l)
    if not before:
        return None
    code = ESTABLISHED[billed]
    allowed = l.get("allowed_cents") or 0
    if signal == "DOWNCODE_LINE_SWAP":
        allowed = (evidence or {}).get("paid_line_allowed_cents") or 0      # (the lower level paid on a line of its own)
    price, basis = det.downcode_expected(l, code, l.get("procedure_code") or billed, allowed)
    if not price:
        return None
    charge = l.get("charge_cents") or 0
    price = min(price, charge) if charge > 0 else price
    return dict(before, billed=billed, established=code, price=price, allowed=allowed, owed=max(0, price - allowed), basis=basis)


def of(f: Mapping | None) -> dict:
    """The record of an item's evidence ({} for any other item)."""
    if (f or {}).get("signal") != "CODE_CHANGED":
        return {}
    from .states import _ev
    got = _ev(f).get(KEY)
    return got if isinstance(got, dict) and got.get("established") else {}


def title(rec: Mapping, payer: Any) -> str:
    from .states import day
    return (f"Billed {rec['billed']} (a new patient), but the patient was seen on {day(rec['date'])}: the visit is "
            f"{rec['established']}, which pays more than {payer or 'the payer'} allowed")


def _seen_words(rec: Mapping) -> str:
    from .states import day
    return (f"the practice saw the patient on {day(rec['date'])} ({rec['code']}, on claim {rec['claim']}"
            f"{', as it was sent' if rec.get('sent') else ''}), within three years")


def step(f: Mapping, late: bool = False) -> tuple[str, list[str]] | None:
    """(the action, its steps) for a coder: which code the visit is, and what goes out when the note supports it (`late`: the payer's
    corrected-claim limit has passed and its window to dispute has not)."""
    rec = of(f)
    if not rec:
        return None
    grp, est, billed = f.get("payer_group") or "the payer", rec["established"], rec["billed"]
    send = (f"dispute the answer with the note and ask {grp} to reprocess the visit as {est}, for its limit for a corrected claim has passed"
            if late else f"ask {grp} for a reopening that changes {billed} to {est}" if f.get("payer_kind") == "medicare" else
            f"send {grp} a corrected claim with {est} in place of {billed} (frequency 7, with the payer's original claim number)")
    return (f"Have the coder check the code: {billed} is for a new patient, and {_seen_words(rec)}. The new-patient price is not owed.",
            [f"If the note supports {est} (the same work as {billed}), {send}: {grp} allows {_usd(rec['price'])} for it, "
             f"{_usd(rec['owed'])} more than it allowed.",
             "If the note supports no more than the level paid, let it go: the payment is right."])


def next_step(f: Mapping, late: bool = False) -> str | None:
    """The Worklist's "What to do" for such an item, or None."""
    said = step(f, late)
    return " ".join([said[0]] + said[1]) if said else None


def argument(f: Mapping) -> tuple[list[str], str] | None:
    """(what a dispute needs, what it asks) past the payer's corrected-claim limit, or None."""
    rec = of(f)
    if not rec:
        return None
    from .states import day
    grp = f.get("payer_group") or "the payer"
    return ([f"the visit note of {day(f.get('service_date'))}"],
            f"ask {grp} to reprocess the visit as {rec['established']}, the established-patient code of the same work: {_seen_words(rec)}, so "
            f"{rec['billed']} is not owed. If the note supports no more than the level paid, or {grp} takes no change past its "
            "corrected-claim limit, let it go.")


def fix_words(f: Mapping) -> str:
    rec = of(f)
    return (f"If the note supports it, change {rec['billed']} (a new patient) to {rec['established']}, the established-patient code of the same "
            f"work: {_seen_words(rec)}. Submit a corrected claim") if rec else ""


def _usd(cents: Any) -> str:
    return f"${(cents or 0) / 100:,.2f}"


def letter(f: Mapping) -> tuple[str, str, str] | None:
    """(subject, body, request) of the letter that goes with the corrected claim, or None. It never argues for the new-patient code."""
    rec = of(f)
    if not rec:
        return None
    est, billed = rec["established"], rec["billed"]
    return (f"Corrected code for an office visit: {est} in place of {billed}",
            f"The office visit on the date of service above was billed as CPT {billed}, a new-patient code. The patient had been seen in the "
            f"practice within three years, so the visit is an established patient's. The attached note documents the medical decision "
            f"making (or time) of CPT {est}.",
            f"Requested action: process the visit as CPT {est} and pay the difference of {_usd(rec['owed'])}.")
