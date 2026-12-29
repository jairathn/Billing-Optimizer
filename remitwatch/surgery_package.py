"""A visit refused as part of a surgery: whether that surgery's own payment holds it, read from the diagnoses the practice billed
(the read of the billers' list against its raw rows, 24 Dec 2026: 40 of its 116 newest rows were such visits, nothing to send).

A surgery's payment holds the visits that only prepare or follow it, and the strap put on its wound. The payer owes a visit beside
it for another problem, or for the decision to operate, and a strap for another site. The remittance and the claim as sent carry no
diagnosis; EMA's weekly export does, for each charge. So:

- 'planned': the visit is on the day of a 90-day surgery a payer allowed, or the day before, and the same clinician had planned it:
  their biopsy and what followed it, a surgery they billed with 58, a planned stage of their earlier one (stakes.preop_of), or one
  for the diagnosis of their earlier surgery whose follow-up period covers the day, unless they billed it with 79 (unrelated).
  Another clinician's biopsy or visit plans nothing (the surgeon's first visit decides), nor does a visit billed from the surgery
  center: the read of every claim of 24 Dec 2026 held 78 of 84 such visits right to be worked.
- 'after': the visit is inside the follow-up period of a 10- or 90-day surgery a payer allowed.
- 'same_day': only small procedures (0 or 10 days) that day, allowed: the decision to do one is in its payment (NCCI Policy Manual,
  chapter I), for a new patient too.

When every diagnosis of the visit is one those surgeries treated, or names no problem (history, status, screening, aftercare), the
visit is theirs: done, with the rows that say so. A skin cancer of no named site is the surgery's own cancer of the same kind. Beside
small procedures alone it must share a diagnosis with them, and a history or screening code is a reason of its own (a full skin
exam); where it shares only one the procedure was billed for second, the note decides, as with none on file. It decides too on a
growth the visit names after one was removed as uncertain (D48.5, billed before the pathology report): it may be that very one. One
diagnosis none of them treated keeps the visit on the list at its price, and the step names it. A 90-day surgery nobody planned
before is the visit's own decision (57, followup). No diagnosis on file leaves the item as it was: the note decides, and such items
are counted apart. A strapping or cast code (`strap`) put on as the dressing of
a procedure is not billed apart from it on the same area (NCCI Policy Manual, chapter IV, casting, splinting and strapping): it is
read the same way against the surgeries of its day and the ones whose follow-up period covers it. One for another diagnosis, or on
the other side of the body, keeps the words it has.

Rules only. The note can still show a problem the claim does not name: a closed item says how a person puts it back.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Iterable, Mapping

from . import patient_days
from .codes import EM_CODES, GLOBAL_DAYS, item_payer

KEY = "package"                 # evidence: the reading of a refused visit (read)
RULE = "surgery_package"        # the state's rule: done, in the surgery's own payment
SIGNALS = ("EM_BUNDLED_MOD57_MAJOR", "EM_BUNDLED_MOD57_MINOR", "EM_BUNDLED_MOD25", "EM_BUNDLED_MOD24", "EM_BUNDLED_NO_MODIFIER")
# codes that name no problem of the day: follow-up and aftercare, screening, history, status, long-term medicines
NO_PROBLEM = ("Z00", "Z01", "Z08", "Z09", "Z12", "Z48", "Z78", "Z79", "Z80", "Z81", "Z82", "Z83", "Z84", "Z85", "Z86", "Z87", "Z88", "Z90",
              "Z91", "Z92", "Z94", "Z95", "Z96", "Z97", "Z98")
# of these, what a full skin exam is billed for: beside a small procedure the exam is a service of its own
SKIN_EXAM = ("Z00", "Z08", "Z12", "Z85")
# a surgery's own trouble (infection, bleeding, a wound that opened): in its payment under Medicare's rules, not under every plan's
TROUBLE = ("T81", "L76")
MEDICARE_RULES = ("medicare", "medicare_advantage")
# what a growth is billed as before the pathology report names it (uncertain or unspecified behaviour, a lump, a lesion), and the
# names a report can give it
UNCERTAIN = ("D481", "D485", "D489", "D492", "D499", "R22", "L989")
GROWTHS = ("B07", "C43", "C44", "C4A", "D03", "D04", "D17", "D18", "D21", "D22", "D23", "D36", "D48", "D49", "L72", "L82", "L91", "L980", "Q825")
_ICD = re.compile(r"\b([A-Z][0-9][0-9A-Z])\.?([0-9A-Z]{0,4})\b")


# ----------------------------------------------------------------------------------------------------- the diagnoses billed
def codes_in(text: Any) -> list[str]:
    """The ICD-10 codes of a text ('L57.0, L82.1'), without their dot, each once, in its order."""
    return list(dict.fromkeys(a + b for a, b in _ICD.findall(str(text or "").upper())))


def shown(code: str) -> str:
    return code[:3] + ("." + code[3:] if len(code) > 3 else "")


def _is(code: str, prefixes: Iterable[str]) -> bool:
    return code.startswith(tuple(prefixes))


class Diagnoses:
    """The diagnoses EMA's weekly export holds for each charge of the refused visits' patients: read in one pass, once a run (the
    compact store keeps no index on that table)."""

    def __init__(self, det: Any) -> None:
        from .detect import bill_of
        self.by: dict[tuple, list] = defaultdict(list)      # (bill, day, code) -> diagnoses
        self.links = det.links
        bills = set()
        for l in det.lines:
            if _refused_visit(det, l):
                bills.add(bill_of(l.get("patient_control_number")))
                bills |= {x["bill"] for x in patient_days.of(det).rows(l.get("claim_key"))}
        bills.discard("")
        cols = {r[1] for r in det.conn.execute("PRAGMA table_info(ema_rows)")}
        if not bills or not {"claim_id", "service_date", "cpt", "icd10", "family"} <= cols:
            return
        for cid, day, cpt, said in det.conn.execute("SELECT claim_id, service_date, cpt, icd10 FROM ema_rows WHERE family = 'charge_lines' "
                                                    "AND icd10 IS NOT NULL AND claim_id IS NOT NULL AND cpt IS NOT NULL"):
            bill = bill_of(cid)
            if bill in bills:
                got = self.by[(bill, patient_days._day(day), cpt)]
                got += [c for c in codes_in(said) if c not in got]

    def of(self, x: Mapping) -> list[str]:
        """Of a line of the patient (patient_days.rows)."""
        return self.by.get((x["bill"], x["date"], x["code"])) or codes_in((self.links.get(x["line_key"]) or {}).get("icd10"))

    def visit(self, l: Mapping) -> list[str]:
        from .detect import bill_of
        return (self.by.get((bill_of(l.get("patient_control_number")), patient_days._day(l.get("service_date")), l.get("procedure_code")))
                or codes_in((self.links.get(l.get("line_key")) or {}).get("icd10")))


def _refused_visit(det: Any, l: Mapping) -> bool:
    """A visit (or a strap) no payer paid, refused for a reason a surgery answers (patient_days reads the same refusals)."""
    if (l.get("paid_cents") or 0) or (l.get("allowed_cents") or 0) or l.get("claim_status_code") == "22":
        return False
    if not {l.get("procedure_code"), l.get("original_procedure_code")} & set(EM_CODES) and not is_strap(l.get("procedure_code")):
        return False
    return (any(rc in patient_days.CARCS and a for g, rc, a in det.adj.get(l["line_key"], ()) if g != "PR")
            or bool({"M144", "N525", "N19", "M15", "M80", "N20"} & set(det.rem.get(l["line_key"], ()))))


def _diagnoses(det: Any) -> Diagnoses:
    got = det.__dict__.get("_package_dx")
    if got is None:
        got = det._package_dx = Diagnoses(det)
    return got


# ------------------------------------------------------------------------------------------------------------- the reading
def is_strap(code: Any) -> bool:
    from .detect import STRAP_RE
    return bool(STRAP_RE.match(str(code or "")))


def _sides(mods: Any) -> set[str]:
    """{'LT'}, {'RT'}, both for 50, or none where the line names no side."""
    marks = set(mods or ())
    return {"LT", "RT"} if "50" in marks else marks & {"LT", "RT"}


def _planned(det: Any, l: Mapping, major: list[dict], after: list[dict], dx: "Diagnoses") -> dict | None:
    """What the same clinician had planned the 90-day surgery at, before the visit's day: {'kind', 'date', 'codes', 'days_before'}, or
    None. `after`: the surgeries whose follow-up periods cover the visit."""
    from . import followup
    pre = followup.planned_before(det, l)
    if pre:
        return {k: pre.get(k) for k in ("kind", "date", "codes", "days_before", "staged", "closes") if pre.get(k) is not None}
    cancer = {c for x in major if "79" not in x["mods"] for c in dx.of(x) if not _is(c, NO_PROBLEM)}
    mine = [x for x in after if x["npi"] and x["npi"] == l.get("rendering_provider_npi") and cancer & set(dx.of(x))]
    if not mine:
        return None
    x = max(mine, key=lambda x: (x["date"], x["global_days"], x["code"]))
    return {"kind": "surgery", "date": x["date"], "codes": [x["code"]],
            "days_before": patient_days.days_between(x["date"], patient_days._day(l.get("service_date")))}


def same_cancer(code: str, held: Iterable[str]) -> bool:
    """A skin cancer billed with no site (C44.91, C43.9, D04.9) is the one the surgery treated when that is of the same kind: C44.311
    and C44.91 are both a basal cell cancer (the kind is C44's fifth character)."""
    if code[:3] in ("C43", "C4A", "D03", "D04") and code[3:] == "9":
        return any(h[:3] == code[:3] for h in held)
    return code[:4] == "C449" and any(h[:3] == "C44" and (code[4:5] in ("", "0") or h[4:5] == code[4:5]) for h in held)


def shares_first(mine: Iterable[str], treated: Iterable[list[str]]) -> bool:
    """The visit shares a diagnosis a procedure of the day was done for: the first one billed on it."""
    mine, first = set(mine), {got[0] for got in treated if got}
    return bool(first & mine) or any(same_cancer(c, first) for c in mine)


def read(det: Any, l: Mapping, mods: Any, strap: bool = False) -> dict | None:
    """The reading of one refused visit: {'why' ('planned', 'after' or 'same_day'), 'own' (True: every diagnosis is the surgeries'
    own), 'visit' (its diagnoses), 'other' (the ones none of the surgeries treated), 'of' (the surgeries: {'code', 'date',
    'global_days', 'claim', 'dx'}), 'before' (what planned it), 'needs' (the modifiers another problem asks for)}, or
    {'why', 'unknown' ('visit' or 'surgery': whose diagnoses are not on file; 'second': the ones it shares were not what the small
    procedure was done for; 'report': the growth it names may be the one removed before, billed without its name), 'of', 'before'}. None where no surgery could hold
    the visit, where a 90-day one of that day or the next was planned by nothing before (the visit may be its decision: 57), and
    where no payer allowed that one yet. A strap (`strap`) decides no surgery: the ones of its day hold it whatever planned them;
    its reading is given only where it is theirs."""
    day = patient_days._day(l.get("service_date"))
    if not day:
        return None
    rows = [x for x in patient_days.of(det).rows(l.get("claim_key")) if x["line_key"] is None or x["line_key"] != l.get("line_key")]
    major, minor, after, open_ = {}, {}, {}, set()
    for x in rows:
        g, n = GLOBAL_DAYS.get(x["code"]), patient_days.days_between(day, x["date"])
        if g not in (0, 10, 90) or x["code"] in EM_CODES or "26" in x["mods"] or n is None:
            continue
        k, allowed = (x["code"], x["date"]), x["status"] == "allowed"
        if g == 90 and 0 <= n <= (0 if strap else 1):
            if allowed:
                major[k] = dict(x, global_days=g)
            else:
                open_.add(k)
        elif allowed and n == 0:
            minor[k] = dict(x, global_days=g)
        elif allowed and g in (10, 90) and -g <= n <= -1:
            after[k] = dict(x, global_days=g)
    if open_ - set(major) and not strap:
        return None             # a surgery of that day or the next no payer allowed yet: it pays for nothing so far
    dx = _diagnoses(det)
    before = _planned(det, l, list(major.values()), list(after.values()), dx) if major and not strap else None
    if (major and not before and not strap) or not (major or minor or after):
        return None
    why = ("same_day" if major or minor else "after") if strap else "planned" if major else "after" if after else "same_day"
    around = [*major.values(), *after.values(), *minor.values()]
    mine, held = dx.visit(l), {c for x in around for c in dx.of(x)}
    kind = l.get("payer_kind")

    shares = bool(held & set(mine))

    def theirs(c: str) -> bool:
        if c in held or same_cancer(c, held) or (after and kind in MEDICARE_RULES and _is(c, TROUBLE)):
            return True
        return _is(c, NO_PROBLEM) and (why != "same_day" or strap or (shares and not _is(c, SKIN_EXAM)))
    other = [c for c in mine if not theirs(c)]
    # the surgeries to name: the ones that treated what the visit names, else the first of its kind
    kind_of = list((major or after or minor if not strap else major or minor or after).values())
    told = [x for x in kind_of if set(dx.of(x)) & set(mine)] or kind_of
    told.sort(key=lambda x: (x["date"], x["global_days"], x["code"]), reverse=True)
    rec: dict = {"why": why, "of": [{"code": x["code"], "date": x["date"], "global_days": x["global_days"], "claim": x["claim"],
                                     "dx": [shown(c) for c in dx.of(x)][:6]} for x in told[:3]],
                 **({"before": before} if before else {})}
    unread = any(not dx.of(x) for x in around)
    if strap:
        side = _sides(mods)
        if side and all(_sides(x["mods"]) and not side & _sides(x["mods"]) for x in around):
            return None         # the left leg's strap is not the dressing of a surgery on the right one
        return (dict(rec, own=True, visit=[shown(c) for c in mine], other=[], needs=["79" if why == "after" else "XS"], strap=True)
                if shares and not other else None)
    if not mine or (other and unread) or (why == "same_day" and not held):
        return dict(rec, unknown="surgery" if mine else "visit")
    if why == "same_day" and not other and not shares_first(mine, (dx.of(x) for x in around)):
        return dict(rec, unknown="second")      # (sun damage beside a keratosis destroyed for the keratosis: the note decides)
    if why == "after" and other and any(_is(c, UNCERTAIN) for x in after.values() for c in dx.of(x)):
        # the growth removed went out before its pathology report: one the visit names may be that very one, by the report's name
        # (the read of 29 Dec 2026: a mole named six days after an excision billed as uncertain). Another problem still stands
        other = [c for c in other if not _is(c, GROWTHS)]
        if not other:
            return dict(rec, unknown="report")
    needs = (["24"] if after else []) + (["25"] if major or minor else [])
    return dict(rec, own=not other, visit=[shown(c) for c in mine], other=[shown(c) for c in other], needs=needs)


def planned(rec: Mapping | None) -> bool:
    """The reading says the 90-day surgery was planned before the visit, and what the visit was for."""
    return bool(rec) and rec["why"] == "planned" and not rec.get("unknown")


def attach(det: Any, l: Mapping, mods: Any, code: str, act: str, title_: str, ev: dict) -> tuple[str, str]:
    """The reading put on a refused visit about to be listed (`ev`, its evidence), and what it changes: (the request, the title). A
    visit of a planned surgery that names another problem is never sized at nothing: it asks for 25 for that problem."""
    from . import followup
    rec = read(det, l, mods, strap=is_strap(code))
    if not rec:
        return act, title_
    ev[KEY] = rec
    det.ema_counts["package_" + ("no_diagnosis" if rec.get("unknown") else "own" if rec["own"] else "other_problem")] += 1
    if rec.get("unknown"):
        return act, title_
    if rec["why"] == "planned" and not rec["own"]:
        ev.pop("preop", None)
        ev.pop(followup.VISIT, None)
        act = "correct_and_resubmit" if set(rec["needs"]) - set(mods or ()) else "appeal"
    return act, title(code, mods, rec)


# --------------------------------------------------------------------------------------------------------------- the words
def of(f: Mapping | None) -> dict:
    """The reading an item's evidence holds, where the diagnoses are on file ({} for any other item)."""
    from .states import _ev
    got = _ev(f or {}).get(KEY)
    return (got if isinstance(got, dict) and not got.get("unknown") and got.get("of")
            and ((f or {}).get("signal") in SIGNALS or got.get("strap")) else {})


def leads(f: Mapping | None) -> bool:
    """The reading says the item's whole step, in the list, the drawer, the packet and the letter."""
    return bool(of(f))


def _marks(mods: Any) -> list[str]:
    """The modifiers in the order billed; of a set, which has none, by their letters, so a title stays the same from run to run."""
    given = mods.split(",") if isinstance(mods, str) else sorted(mods) if isinstance(mods, (set, frozenset)) else mods or ()
    return [m.strip().upper() for m in given if m.strip()]


def _and(words: Iterable[str]) -> str:
    from .followup import _and as joined
    return joined(list(words))


def _day(v: Any) -> str:
    from .states import day
    return day(v)


def _surgery(rec: Mapping, dos: Any = None) -> str:
    """'the 90-day 14040 of Apr 1, 2026', 'the 17110 of that day'."""
    days: dict[str, list] = {}
    for x in rec["of"]:
        days.setdefault(x["date"], []).append(x)
    said = []
    for d, xs in days.items():
        when = "that day" if dos and patient_days._day(dos) == d else _day(d)
        said.append(f"the {'90-day ' if rec['why'] == 'planned' else ''}{_and(dict.fromkeys(x['code'] for x in xs))} of {when}")
    return _and(said)


def _before(rec: Mapping) -> str:
    """'planned at the same clinician's biopsy of Mar 12, 2026 (11102)' ('' where nothing planned it)."""
    b = rec.get("before") or {}
    if not b:
        return ""
    what = {"mohs": "Mohs surgery", "biopsy": "biopsy"}.get(b.get("kind") or "", "surgery")
    return (f"planned at the same clinician's {what} of {_day(b.get('date'))}"
            + (f" ({', '.join(b['codes'][:2])})" if b.get("codes") else ""))


def title(code: str, mods: Any, rec: Mapping) -> str:
    billed = "-".join([code, ",".join(_marks(mods))]) if _marks(mods) else code
    if rec["own"]:
        return (f"{billed} is in the payment of {_surgery(rec)}: it "
                + (f"dresses what that surgery treated ({_and(rec['visit'][:3])})" if rec.get("strap") else
                   f"names no other problem ({_and(rec['visit'][:3])})"))
    return f"{billed} refused as part of {_surgery(rec)}: it also names {_and(rec['other'][:3])}, which that surgery did not treat"


def basis(f: Mapping, rec: Mapping) -> str:
    """Why nothing is owed, in at most 300 characters."""
    code, dos = f.get("procedure_code") or "The visit", f.get("service_date")
    dx, s = _and(rec["visit"][:3]), _surgery(rec)
    back = (f"Nothing is owed. If the note shows {'another site' if rec.get('strap') else 'a separate problem'}, press Started: it goes "
            "back on the list")
    if rec.get("strap"):
        when = _surgery(rec, dos)
        long = f"{code} of {_day(dos)} dresses the wound of {when} ({dx}): a strap or cast put on for a surgery is in its payment"
        short = f"{code} dresses the wound of {when}, in its payment"
    elif rec["why"] == "planned":
        long = f"{code} of {_day(dos)} is the pre-op visit of {_surgery(rec, dos)}, {_before(rec)}, and names no other problem ({dx})"
        short = f"{code} is the pre-op visit of {_surgery(rec, dos)}, planned before, and names no other problem"
    elif rec["why"] == "after":
        g = rec["of"][0]["global_days"]
        long = f"{code} of {_day(dos)} is follow-up care of {s}, inside its {g}-day period, and names no other problem ({dx})"
        short = f"{code} is follow-up care of {s}, inside its {g}-day period, and names no other problem"
    else:
        long = f"{code} of {_day(dos)} names only what {_surgery(rec, dos)} treated ({dx}): deciding on a small procedure is in its payment"
        short = f"{code} names only what {_surgery(rec, dos)} treated"
    return f"{long}. {back}" if len(long) + len(back) + 2 <= 300 else f"{short}. {back}"[:300]


def rows(f: Mapping, rec: Mapping) -> list[dict]:
    """The rows the state rests on: each surgery's line, what planned it, and the diagnoses EMA billed."""
    from . import stakes
    out = [{"source": "835", "kind": "proof", "date": x["date"],
            "text": f"{x['code']} on {_day(x['date'])}, allowed" + (f", {x['global_days']}-day follow-up period" if x.get("global_days") else "")
                    + (f" (claim {x['claim']})" if x.get("claim") else "") + (f", for {_and(x['dx'][:3])}" if x.get("dx") else "")} for x in rec["of"]]
    b = rec.get("before") or {}
    if b.get("codes"):
        out.append({"source": "835", "kind": "proof", "date": b.get("date"),
                    "text": f"{', '.join(b['codes'])} by the same clinician on {_day(b.get('date'))}, {b.get('days_before')} days before "
                            "this visit" + stakes.stage_words(b)})
    out.append({"source": "weekly", "kind": "diagnosis", "date": str(f.get("service_date") or "")[:10] or None,
                "text": f"Diagnoses EMA billed on {f.get('procedure_code') or 'the visit'}: {_and(rec['visit'][:6])}"})
    return out


def done_step(f: Mapping) -> str:
    """The step of a closed item."""
    strap = of(f).get("strap")
    what = ("a strap or cast put on as the dressing of a surgery" if strap else "a visit for what the surgery treated")
    why = ("the note shows it was put on another site" if strap else "the visit note shows a separate problem evaluated and managed that day")
    return (f"Nothing to send: {what} is part of the surgery's payment{' (NCCI Policy Manual, chapter IV)' if strap else ''}. Keep the write-off as contractual and do not bill the patient. If "
            f"{why}, press Started: the item goes back to Work now and says what to send. Otherwise press Done.")


def _lacks(f: Mapping, rec: Mapping) -> list[str]:
    return [m for m in rec["needs"] if m not in _marks(f.get("modifiers"))]


def _change(f: Mapping, rec: Mapping) -> str:
    """'modifier 25 on 99204, in place of 57'."""
    marks = _marks(f.get("modifiers"))
    return (f"modifier {_and(_lacks(f, rec))} on {f.get('procedure_code') or 'the visit'}" + (", in place of 57" if "57" in marks else ""))


def _way(f: Mapping, rec: Mapping, late: str | None) -> str:
    """How the visit is asked for, once the note shows the other problem."""
    from .states import unprocessable
    medicare = f.get("payer_kind") == "medicare"
    if not _lacks(f, rec):
        return ("ask the Medicare contractor for a redetermination, with the note" if medicare else "dispute the refusal with the note, as billed")
    if late == "appeal":
        return f"dispute the refusal with the note and ask for {_change(f, rec)} (the limit for a corrected claim has passed)"
    if unprocessable(dict(f)):
        return f"send a new claim with {_change(f, rec)} (Medicare returned this one unprocessed)"
    if medicare:
        return f"ask the Medicare contractor for a reopening that puts {_change(f, rec)} (Medicare Part B takes no corrected claims)"
    return f"send a corrected claim with {_change(f, rec)}"


def _else(rec: Mapping) -> str:
    """What the note has to show for anything to be owed on an item the surgery's payment holds."""
    return "it was put on another site" if rec.get("strap") else "a separate problem evaluated and managed that day"


def next_step(f: Mapping, late: str | None = None) -> str | None:
    """The Worklist's "What to do" of a visit whose diagnoses are on file, or None."""
    rec = of(f)
    if not rec:
        return None
    dos, s = f.get("service_date"), _surgery(rec, f.get("service_date"))
    if rec["own"]:
        return (f"Read the {'operative' if rec.get('strap') else 'visit'} note of {_day(dos)} first: every diagnosis billed on "
                f"{f.get('procedure_code') or 'the visit'} ({_and(rec['visit'][:4])}) is what {s} treated, so nothing is owed on what the "
                f"claim says. Let it go unless the note shows {_else(rec)}; then {_way(f, rec, late)}.")
    return (f"Read the visit note of {_day(dos)} for {_and(rec['other'][:4])}, which {s} did not treat. If it was evaluated and managed that "
            f"day, {_way(f, rec, late)}. If not, let it go: the rest of the visit is in that surgery's payment.")


def fix_words(f: Mapping) -> str:
    """What the corrected claim (or Medicare's reopening) changes, for an item the reading leads ('' for any other)."""
    rec = of(f)
    if not leads(f) or f.get("actionable") != "correct_and_resubmit" or not _lacks(f, rec):
        return ""
    s = _surgery(rec, f.get("service_date"))
    if rec["own"]:
        return (f"Only if the note shows {_else(rec)}, put {_change(f, rec)}: every diagnosis billed on it ({_and(rec['visit'][:4])}) is "
                f"what {s} treated")
    return f"Put {_change(f, rec)}, for {_and(rec['other'][:4])}, which {s} did not treat, if the note shows it was evaluated and managed that day"


def argument(f: Mapping) -> tuple[list[str], str] | None:
    """(what a dispute needs, its argument) for an item the reading leads, or None."""
    rec = of(f)
    if not leads(f):
        return None
    grp, s = item_payer(f), _surgery(rec, f.get("service_date"))
    note = f"the {'operative' if rec.get('strap') else 'visit'} note of {_day(f.get('service_date'))}"
    if rec["own"]:
        return ([f"{note} showing {_else(rec)}"],
                f"only if the note shows {_else(rec)}: every diagnosis billed on {f.get('procedure_code') or 'it'} "
                f"({_and(rec['visit'][:4])}) is what {s} treated. If it shows none, let it go: the payer owes nothing for it.")
    ask = (f"ask {grp} to reprocess the visit with {_change(f, rec)}" if _lacks(f, rec) else
           f"{f.get('procedure_code') or 'the visit'} was billed with modifier {_and(rec['needs'])}, so ask {grp} to pay it as billed")
    rule = ("CMS Claims Processing Manual ch. 12 sec. 40.1" if rec["why"] == "after" else "NCCI Policy Manual, chapter I")
    return ([f"{note} showing {_and(rec['other'][:4])} evaluated and managed that day"],
            f"{ask}: it evaluated {_and(rec['other'][:4])}, a problem {s} did not treat ({rule}). If the note does not show it, let it go: "
            "the rest of the visit is in that surgery's payment.")


def asks(f: Mapping) -> list[str]:
    """The modifiers a letter argues for a visit the reading leads ([] for any other item, and for a strap)."""
    rec = of(f)
    return [] if not rec or rec.get("strap") else list(rec["needs"])


def surgery_words(f: Mapping) -> str:
    """'CPT 14040 of 2026-03-25', as a letter says it."""
    return _and(f"CPT {x['code']} of {x['date']}" for x in of(f)["of"])


def how(f: Mapping) -> str:
    """' with modifier 25 in place of 57': how a letter asks the visit to be processed ('' as billed)."""
    rec = of(f)
    if not asks(f) or not _lacks(f, rec):
        return ""
    return f" with modifier {_and(_lacks(f, rec))}" + (" in place of 57" if "57" in _marks(f.get("modifiers")) else "")


def letter(f: Mapping) -> str:
    """The paragraph of the letter for an item the reading leads ('' for any other)."""
    rec = of(f)
    if not leads(f):
        return ""
    if rec.get("strap"):
        return ""
    of_ = rec["of"][0]
    what = _and(rec["other"][:4]) if not rec["own"] else "[describe the separate problem]"
    said = (f"The visit evaluated and managed {what}, a problem apart from CPT {of_['code']} of {of_['date']}, which modifier "
            f"{_and(rec['needs'])} says.")
    return said + (f" The claim went out without modifier {_and(_lacks(f, rec))}: we ask that the visit be reprocessed with it."
                   if _lacks(f, rec) else "")


def dispute(f: Mapping) -> tuple[str, str, list[str]] | None:
    """(the paragraph, how the line should be reprocessed, what to attach) past the payer's corrected-claim limit (followup.dispute)."""
    rec = of(f)
    if not fix_words(f):
        return None
    return (letter(f), f"with modifier {_and(_lacks(f, rec))}" + (" in place of 57" if "57" in _marks(f.get("modifiers")) else " added"),
            ["Complete progress note for the date of service, signed"])
