"""A visit refused as part of a surgery: whether that surgery's own payment holds it, read from the diagnoses the practice billed
(the read of the billers' list against its raw rows, 24 Dec 2026: 40 of its 116 newest rows were such visits, nothing to send).

A surgery's payment holds the visits that only prepare or follow it, and the strap put on its wound. The payer owes a visit beside
it for another problem, or for the decision to operate, and a strap for another site. The remittance carries no diagnosis. EMA's
weekly export does, for each charge of the last months, and the claim as sent does for every charge (its newest send that is no
void: x12_837.sent_diagnoses). EMA's word goes first, being the charge as it stands now. So:

- 'planned': the visit is on the day of a 90-day surgery a payer allowed, or the day before, and the same clinician may have planned
  it before: their biopsy and what followed it, a surgery they billed with 58, a planned stage of their earlier one (stakes.preop_of),
  or one for the diagnosis of their earlier surgery whose follow-up period covers the day, unless they billed it with 79 (unrelated).
  Another clinician's biopsy or visit plans nothing (the surgeon's first visit decides), nor does a visit billed from the surgery
  center.
- 'after': the visit is inside the follow-up period of a 10- or 90-day surgery a payer allowed.
- 'same_day': only small procedures (0 or 10 days) that day, allowed.

What the visit names, against what those surgeries treated:

- One diagnosis none of them treated: the visit stays on the list at its price, and the step names that diagnosis.
- Only theirs, or codes that name no problem (history, status, screening): that alone proves nothing. A visit and a procedure need
  no different diagnoses (NCCI Policy Manual, chapters I and III), and one code can be another spot. Of 709 visits refused so since
  2024 insurers paid 277 later, most of them with no new claim (the practice's own archive, 30 Dec 2026; until then this module
  closed them as nothing owed). The visit stays on the list at its price, and the step says what the claim names and what the note has
  to show: that the surgery was decided at this visit (57), a problem or spot it did not treat (24), or more than the decision
  to do the small procedure (25).
- Closed, with the rows that say so, where the claim's own words make the visit the surgery's (`closes`): an aftercare code inside
  the follow-up period ('care'), or under Medicare's rules the surgery's own trouble there; and 57, the decision for surgery, without
  25 beside a small procedure for the same problem ('decision': that decision is in the procedure's payment, for a new patient too).
  Aftercare says that the visit looked after a wound, not whose: where another procedure of the last 30 days left one for another
  problem (a biopsy, which has no follow-up period, or a repair whose ten days had ended: another_wound), the visit stays on the list
  and the step names that wound (`wound`). The read of 31 Dec 2026 found two such visits closed.

What the visit went out with is every modifier of the bill's line (`billed`, went_out): of the refused answer, of any other answer to
it, of a claim sent again since and of those the remittance leaves out. No page asks for a modifier the payer has already had.

Past the last day to dispute, a corrected claim is what is left of the visit, where its payer takes one longer. It helps only where it
says something new: a modifier the visit lacks, or, where the claim names only what the surgery treated, the diagnosis of a problem the
note shows (late_change). A claim that named another problem and lacked nothing has nothing to correct (nothing_to_correct): the visit
is over with its dispute.

A skin cancer of no named site is the surgery's own cancer of the same kind. Beside small procedures alone the visit must share a
diagnosis with them, and a history or screening code is a reason of its own (a full skin exam); where it shares only one the
procedure was billed for second, the note decides, as with none on file. It decides too on a growth the visit names after one was
removed as uncertain (D48.5, billed before the pathology report): it may be that very one. A 90-day surgery nobody planned before is
the visit's own decision (57, followup). No diagnosis on file leaves the item as it was: the note decides, and such items are counted
apart. A strapping or cast code (`strap`) put on as the dressing of a procedure is not billed apart from it on the same area (NCCI
Policy Manual, chapter IV, casting, splinting and strapping): it is read the same way against the surgeries of its day and the ones
whose follow-up period covers it, and closed. One for another diagnosis, or on the other side of the body, keeps the words it has.

Rules only. The note can still show a problem the claim does not name: a closed item says how a person puts it back.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Iterable, Mapping

from . import patient_days
from .codes import EM_CODES, GLOBAL_DAYS, item_payer
from .x12_837 import dotted as shown
from .x12_837 import sent_diagnoses

KEY = "package"                 # evidence: the reading of a refused visit (read)
RULE = "surgery_package"        # the state's rule: done, in the surgery's own payment
SIGNALS = ("EM_BUNDLED_MOD57_MAJOR", "EM_BUNDLED_MOD57_MINOR", "EM_BUNDLED_MOD25", "EM_BUNDLED_MOD24", "EM_BUNDLED_NO_MODIFIER")
# codes that name no problem of the day: follow-up and aftercare, screening, history, status, long-term medicines
NO_PROBLEM = ("Z00", "Z01", "Z08", "Z09", "Z12", "Z48", "Z78", "Z79", "Z80", "Z81", "Z82", "Z83", "Z84", "Z85", "Z86", "Z87", "Z88", "Z90",
              "Z91", "Z92", "Z94", "Z95", "Z96", "Z97", "Z98")
# of these, what a full skin exam is billed for: beside a small procedure the exam is a service of its own
SKIN_EXAM = ("Z00", "Z08", "Z12", "Z85")
# what a visit is billed for when it is a surgery's follow-up care, by the claim's own word
AFTERCARE = ("Z48",)
# a surgery's own trouble (infection, bleeding, a wound that opened): in its payment under Medicare's rules, not under every plan's
TROUBLE = ("T81", "L76")
MEDICARE_RULES = ("medicare", "medicare_advantage")
# what a growth is billed as before the pathology report names it (uncertain or unspecified behaviour, a lump, a lesion), and the
# names a report can give it
UNCERTAIN = ("D481", "D485", "D489", "D492", "D499", "R22", "L989")
GROWTHS = ("B07", "C43", "C44", "C4A", "D03", "D04", "D17", "D18", "D21", "D22", "D23", "D36", "D48", "D49", "L72", "L82", "L91", "L980", "Q825")
_ICD = re.compile(r"\b([A-Z][0-9][0-9A-Z])\.?([0-9A-Z]{0,4})\b")
# how long a wound may still need a visit, and the procedures that leave none: spots frozen or burnt off, tags, nails and corns, injections, straps,
# veins, light and radiation
WOUND_DAYS = 30
NO_WOUND = re.compile(r"^(1105[5-7]|1120[01]|11719|1172[01]|1190[01]|1192\d|1195\d|1700[034]|1711[01]|173[468]0|20[56]\d\d|2958\d|36\d{3}|64\d{3}|"
                      r"77\d{3}|96\d{3}|97\d{3})$")
# a piece taken for the pathology report: what is then removed for it was the same spot
BIOPSY = re.compile(r"^(1110[2-7]|40490|54100|56605|57100|67810|69100|69105)$")


# ----------------------------------------------------------------------------------------------------- the diagnoses billed
def codes_in(text: Any) -> list[str]:
    """The ICD-10 codes of a text ('L57.0, L82.1'), without their dot, each once, in its order."""
    return list(dict.fromkeys(a + b for a, b in _ICD.findall(str(text or "").upper())))


def _is(code: str, prefixes: Iterable[str]) -> bool:
    return code.startswith(tuple(prefixes))


class Diagnoses:
    """The diagnoses billed on each charge of the refused visits' patients: what EMA's weekly export holds (read in one pass, once a
    run: the compact store keeps no index on that table), else what the practice's own claim was sent with."""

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
        self.sent = sent_diagnoses(det.conn, bills)
        cols = {r[1] for r in det.conn.execute("PRAGMA table_info(ema_rows)")}
        if not bills or not {"claim_id", "service_date", "cpt", "icd10", "family"} <= cols:
            return
        for cid, day, cpt, said in det.conn.execute("SELECT claim_id, service_date, cpt, icd10 FROM ema_rows WHERE family = 'charge_lines' "
                                                    "AND icd10 IS NOT NULL AND claim_id IS NOT NULL AND cpt IS NOT NULL"):
            bill = bill_of(cid)
            if bill in bills:
                got = self.by[(bill, patient_days._day(day), cpt)]
                got += [c for c in codes_in(said) if c not in got]

    def _of(self, charge: tuple, line_key: Any) -> tuple[list[str], str]:
        """(the diagnoses, whose word they are: 'ema' or 'sent', '' for none)."""
        got = self.by.get(charge) or codes_in((self.links.get(line_key) or {}).get("icd10"))
        return (got, "ema") if got else (self.sent[charge], "sent") if charge in self.sent else ([], "")

    def of(self, x: Mapping) -> list[str]:
        """Of a line of the patient (patient_days.rows)."""
        return self._of((x["bill"], x["date"], x["code"]), x["line_key"])[0]

    def visit(self, l: Mapping) -> tuple[list[str], str]:
        from .detect import bill_of
        return self._of((bill_of(l.get("patient_control_number")), patient_days._day(l.get("service_date")), l.get("procedure_code")),
                        l.get("line_key"))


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


def _before_it(det: Any, l: Mapping) -> dict | None:
    """What the same clinician did before the day of a 90-day surgery that may have planned it (stakes.preop_of), on every bill of the
    patient: a biopsy in the 60 days before, a Mohs session or a surgery after it. None where nothing on file says so."""
    from . import stakes
    return stakes.preop_of(det, dict(l), [
        {"procedure_code": x["code"], "service_date": x["date"], "claim_status_code": "1", "rendering_provider_npi": x["npi"],
         "line_key": x["line_key"], "modifiers_list": sorted(x["mods"] or ())} for x in patient_days.of(det).rows(l.get("claim_key"))])


def _planned(det: Any, l: Mapping, major: list[dict], after: list[dict], dx: "Diagnoses") -> dict | None:
    """What the same clinician may have planned the 90-day surgery at, before the visit's day: {'kind', 'date', 'codes',
    'days_before'}, or None. `after`: the surgeries whose follow-up periods cover the visit."""
    pre = _before_it(det, l)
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


def another_wound(code: str, days: int | None, dx: Iterable[str], held: Iterable[str], after_it: bool) -> bool:
    """A procedure `days` before a visit left a wound the visit may have been for: done in the last WOUND_DAYS, and for a problem (`dx`, what
    it was billed for) that none of the surgeries whose follow-up period covers the visit treated (`held`), or for one nobody can name. Not
    a biopsy of what one of those removed after it (`after_it`): that wound went with the growth."""
    held = set(held)
    if days is None or not 1 <= days <= WOUND_DAYS or GLOBAL_DAYS.get(code) not in (0, 10, 90) or NO_WOUND.match(code):
        return False
    of_ = [c for c in dx if not _is(c, NO_PROBLEM)]
    if BIOPSY.match(code) and after_it and of_ and all(_is(c, GROWTHS + UNCERTAIN) for c in of_) and any(_is(c, GROWTHS) for c in held):
        return False
    return not of_ or any(not (c in held or same_cancer(c, held) or any(same_cancer(h, [c]) for h in held)) for c in of_)


def shares_first(mine: Iterable[str], treated: Iterable[list[str]]) -> bool:
    """The visit shares a diagnosis a procedure of the day was done for: the first one billed on it."""
    mine, first = set(mine), {got[0] for got in treated if got}
    return bool(first & mine) or any(same_cancer(c, first) for c in mine)


def read(det: Any, l: Mapping, mods: Any, strap: bool = False) -> dict | None:
    """The reading of one refused visit: {'why' ('planned', 'after' or 'same_day'), 'own' (True: every diagnosis is the surgeries'
    own), 'closes' (whose word makes the visit theirs: 'care', 'decision', 'dressing'; no key where the note decides), 'visit' (its
    diagnoses), 'sent' (True: as the claim went out, EMA's export holding none), 'other' (the ones none of the surgeries treated), 'of'
    (the surgeries: {'code', 'date', 'global_days', 'claim', 'dx'}, and with 'also' another one around the visit that treated what those
    did not), 'before' (what may have planned it), 'during' (the earlier surgery whose follow-up period covers the day of a planned
    one), 'wound' (a procedure of the last weeks whose wound the visit's aftercare may have been for, and no follow-up period covers:
    {'code', 'date'}), 'needs' (the modifiers that what the note has to show asks for)}, or {'why', 'unknown' ('visit' or 'surgery': whose
    diagnoses are not on file; 'second': the ones it shares were not what the small procedure was done for; 'report': the growth it names
    may be the one removed before, billed without its name), 'of', 'before'}. None where no surgery could hold the visit, where a 90-day one of that day or the next was planned by
    nothing before (the visit may be its decision: 57), and where no payer allowed that one yet. A strap (`strap`) decides no surgery:
    the ones of its day hold it whatever planned them; its reading is given only where it is theirs."""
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
    (mine, word), held = dx.visit(l), {c for x in around for c in dx.of(x)}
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
    told = told[:3]
    # (one of another kind that treated a problem those did not is named beside them: the claim names only what all of these treated)
    left = {c for c in mine if not _is(c, NO_PROBLEM)} - {c for x in told for c in dx.of(x)} if not strap else set()
    also = [x for x in around if x not in told and left & set(dx.of(x))][:2]
    rec: dict = {"why": why, "of": [{"code": x["code"], "date": x["date"], "global_days": x["global_days"], "claim": x["claim"],
                                     "dx": [shown(c) for c in dx.of(x)][:6], **({"also": True} if x in also else {})} for x in told + also],
                 **({"before": before} if before else {}), **({"sent": True} if word == "sent" else {})}
    unread = any(not dx.of(x) for x in around)
    if strap:
        side = _sides(mods)
        if side and all(_sides(x["mods"]) and not side & _sides(x["mods"]) for x in around):
            return None         # the left leg's strap is not the dressing of a surgery on the right one
        return (dict(rec, own=True, closes="dressing", visit=[shown(c) for c in mine], other=[], needs=["79" if why == "after" else "XS"],
                     strap=True) if shares and not other else None)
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
    if why == "planned" and not other:
        # what the note can show is that this visit decided the surgery: 57. The day's small procedures ask for 25 beside it only
        # where the claim does not hold the surgery that 57 answers (followup.visit)
        on_claim = any(x["claim_key"] == l.get("claim_key") for x in major.values())
        needs = (["24"] if after else []) + (["25"] if minor and not on_claim else []) + ["57"]
        if after:
            x = max(after.values(), key=lambda x: (x["date"], x["global_days"], x["code"]))
            rec["during"] = {k: x[k] for k in ("code", "date", "global_days")}
    closes = "" if other else _closes(why, mine, _marks(mods), kind)
    if closes == "care":
        # (aftercare speaks for what the surgery it follows treated, never for what the day's own small procedure did)
        its = {c for x in after.values() for c in dx.of(x)}
        closes = "" if any(not (c in its or same_cancer(c, its) or _is(c, TROUBLE)) for c in left) else closes
        # (nor for the wound of another procedure of the last weeks, whatever its payer said of it: the claim says the visit was a surgery's
        # care, not which one's)
        newest = max(x["date"] for x in after.values())
        wounds = [x for x in rows if another_wound(x["code"], patient_days.days_between(x["date"], day), dx.of(x), its, x["date"] < newest)]
        if closes and wounds:
            x = max(wounds, key=lambda x: (x["date"], GLOBAL_DAYS[x["code"]], x["code"]))
            closes, rec["wound"] = "", {k: x[k] for k in ("code", "date")}
    return dict(rec, own=not other, visit=[shown(c) for c in mine], other=[shown(c) for c in other], needs=needs,
                **({"closes": closes} if closes else {}))


def _closes(why: str, mine: Iterable[str], marks: Iterable[str], kind: Any) -> str:
    """Whose word makes a visit that names only what the surgeries treated their own: 'care', its aftercare code (or, under Medicare's
    rules, the surgery's own trouble) inside a follow-up period; 'decision', its 57 without a 25 beside small procedures alone. '' where
    the note decides: the diagnosis by itself says nothing, whatever planned the surgery before."""
    if why == "after" and any(_is(c, AFTERCARE) or kind in MEDICARE_RULES and _is(c, TROUBLE) for c in mine):
        return "care"
    return "decision" if why == "same_day" and "57" in marks and "25" not in marks else ""


def planned(rec: Mapping | None) -> bool:
    """The reading says the 90-day surgery was planned before the visit, and what the visit was for."""
    return bool(rec) and rec["why"] == "planned" and not rec.get("unknown")


def went_out(det: Any, l: Mapping, mods: Any) -> list[str]:
    """Every modifier the refused line has gone out with (surgery_days._modifiers): its own, those of any other answer to it, of the claims
    sent since, and those its remittance leaves out. The read of 31 Dec 2026: a page asked for the 24 the claim was sent again with."""
    from . import surgery_days
    from .detect import bill_of
    from .states import _table
    own, bill = _marks(mods), bill_of(l.get("patient_control_number"))
    line = {"procedure_code": l.get("procedure_code"), "service_date": patient_days._day(l.get("service_date")), "modifiers": ",".join(own),
            "payment_date": l.get("payment_date") or l.get("txn_payment_date")}
    here = (bill, line["service_date"], line["procedure_code"])
    answered = {m for x in patient_days.of(det).rows(l.get("claim_key")) if (x["bill"], x["date"], x["code"]) == here for m in x["mods"]}
    sends = [] if not bill or not _table(det.conn, "lines_837") else [
        {"date": patient_days._day(made), "freq": freq, "lines": [(patient_days._day(on), code, marks)]} for made, freq, on, code, marks in
        det.conn.execute("SELECT c.bht_created, c.frequency_code, l.service_date, l.procedure_code, l.modifiers FROM lines_837 l "
                         "JOIN claims_837 c ON c.claim_837_key = l.claim_837_key WHERE l.patient_control_number >= ? "
                         "AND l.patient_control_number < ? AND l.procedure_code = ?", (bill, bill + "~", line["procedure_code"]))]
    return own + [m for m in _marks(surgery_days._modifiers(line, sends, answered, None)) if m not in own]


def attach(det: Any, l: Mapping, mods: Any, code: str, act: str, title_: str, ev: dict) -> tuple[str, str]:
    """The reading put on a refused visit about to be listed (`ev`, its evidence), and what it changes: (the request, the title)."""
    from . import followup
    billed = went_out(det, l, mods)
    rec = read(det, l, billed, strap=is_strap(code))
    if not rec:
        return act, title_
    if set(billed) - set(_marks(mods)):
        rec["billed"] = billed
    ev[KEY] = rec
    det.ema_counts["package_" + ("no_diagnosis" if rec.get("unknown") else "own" if rec["own"] else "other_problem")] += 1
    if rec.get("unknown"):
        return act, title_
    if rec["why"] == "planned" and not rec["own"]:
        ev.pop(followup.VISIT, None)
    return "correct_and_resubmit" if set(rec["needs"]) - set(billed) else "appeal", title(code, mods, rec)


def nothing_to_correct(f: Mapping | None) -> bool:
    """A corrected claim of this refused visit would change nothing: it names another problem already and has gone out with every modifier
    that problem asks for. Past the payer's window to dispute, its later limit for a corrected claim is no way left (31 Dec 2026)."""
    rec = of(f)
    return bool(rec) and not rec["own"] and not _lacks(f or {}, rec)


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


def _or(words: Iterable[str]) -> str:
    words = list(words)
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} or {words[-1]}"


def _mods(marks: Iterable[str]) -> str:
    from .followup import _mods as named
    return named(marks)


def _day(v: Any) -> str:
    from .states import day
    return day(v)


def _surgery(rec: Mapping, dos: Any = None, also: bool = False) -> str:
    """'the 90-day 14040 of Apr 1, 2026', 'the 17110 of that day': the surgeries whose payment the visit was put in, or with `also` the
    others that treated what it names."""
    days: dict[str, list] = {}
    for x in rec["of"]:
        if bool(x.get("also")) == also:
            days.setdefault(x["date"], []).append(x)
    said = []
    for d, xs in days.items():
        when = "that day" if dos and patient_days._day(dos) == d else _day(d)
        said.append(f"the {'90-day ' if rec['why'] == 'planned' and not also else ''}{_and(dict.fromkeys(x['code'] for x in xs))} of {when}")
    return _and(said)


def _those(rec: Mapping, dos: Any = None, first: str | None = None) -> str:
    """Who treated what the visit names, once the surgery was named: 'that surgery', 'those surgeries', 'that surgery and the 17000 of
    that day' (or `first`, the surgery's own name, in place of 'that surgery')."""
    more = _surgery(rec, dos, also=True)
    main = first or ("that surgery" if len({x["date"] for x in rec["of"] if not x.get("also")}) == 1 else "those surgeries")
    return f"{main} and {more}" if more else main


def _before(rec: Mapping) -> str:
    """'the same clinician's biopsy of Mar 12, 2026 (11102) came 20 days before' ('' where nothing did)."""
    b = rec.get("before") or {}
    if not b:
        return ""
    what = {"mohs": "Mohs surgery", "biopsy": "biopsy"}.get(b.get("kind") or "", "surgery")
    n = b.get("days_before")
    return (f"the same clinician's {what} of {_day(b.get('date'))}" + (f" ({', '.join(b['codes'][:2])})" if b.get("codes") else "")
            + (f" came {n} day{'' if n == 1 else 's'} before" if n else " came before"))


def _names_only(rec: Mapping, surgery: str) -> str:
    """'the claim names only what the 17110 of that day treated (B07.9)': the problems it names, without its history and status codes. A
    wound's trouble (T81) that no surgery was done for is named as that."""
    treated = {c for x in rec["of"] for c in x.get("dx") or ()}
    problems = [c for c in rec["visit"] if not _is(c, NO_PROBLEM)]
    trouble = [c for c in problems if _is(c, TROUBLE) and c not in treated]
    problems = [c for c in problems if c not in trouble]
    said = ([f"what {surgery} treated ({_and(problems[:3])})"] if problems else []) + ([f"a wound's trouble ({_and(trouble[:3])})"] if trouble else [])
    return f"the claim names only {_and(said)}" if said else f"the claim names no problem of its own ({_and(rec['visit'][:3])})"


def _shows(rec: Mapping) -> str:
    """What the note of a visit that names only what the surgery treated has to show for it to be paid."""
    if rec["why"] == "planned":
        x = rec.get("during")
        return "that the surgery was decided at this visit" + (f", for a problem the {x['code']} of {_day(x['date'])} did not treat" if x else "")
    if rec["why"] == "after":
        w = rec.get("wound")
        return (f"a problem or spot {'those surgeries' if len({x['date'] for x in rec['of']}) > 1 else 'that surgery'} did not treat"
                + (f", such as the wound of the {w['code']} of {_day(w['date'])}, which no follow-up period covers" if w else ""))
    return f"more than the decision to do the {_and(dict.fromkeys(x['code'] for x in rec['of']))}"


def _facts(f: Mapping, rec: Mapping) -> str:
    """What is on file beside that question: what the claim names, and what came before it."""
    dos = f.get("service_date")
    if rec["why"] == "after":
        return (f"it falls in the {rec['of'][0]['global_days']}-day follow-up period of {_surgery(rec, dos)}, and {_names_only(rec, _those(rec, dos))}")
    came = _before(rec)
    return _names_only(rec, _those(rec, dos, _surgery(rec, dos))) + (f", and {came}" if came else "")


def _instead(f: Mapping, rec: Mapping) -> str:
    """The modifier a visit on the day of a 90-day surgery takes where its note shows a separate problem and no decision for that surgery:
    'modifier 25 in place of 57', 'as billed' where it carries 25. '' for any other visit."""
    if rec["why"] != "planned":
        return ""
    marks = _carried(f, rec)
    return "as billed" if "25" in marks else "modifier 25 in place of 57" if "57" in marks else "modifier 25"


def _if_not(f: Mapping, rec: Mapping) -> str:
    """What to do where the note does not show it."""
    other = _instead(f, rec)
    if other:
        from .states import unprocessable
        way = ("dispute the refusal as billed" if other == "as billed" else f"ask for {other} (" + (
            "on a new claim" if unprocessable(dict(f)) else "a reopening" if f.get("payer_kind") == "medicare" else
            "on a corrected claim, or in the dispute where its limit has passed") + ")")
        return f"If it shows a separate problem instead, {way}. If neither, let it go."
    return ("If not, let it go: follow-up care is in that surgery's payment." if rec["why"] == "after" else
            "If not, let it go: that decision is in the procedure's payment.")


def let_go(f: Mapping) -> str:
    """The end of a corrected claim's change for an item the reading leads: what to do where the note does not show it ('' for any other)."""
    rec = of(f)
    if not rec:
        return ""
    said = _if_not(f, rec) if rec["own"] and not rec.get("closes") else f"If {'it shows none' if rec['own'] else 'it does not'}, let it go."
    return "; ".join(x[:1].lower() + x[1:] for x in said.rstrip(".").split(". "))


def title(code: str, mods: Any, rec: Mapping) -> str:
    billed = "-".join([code, ",".join(_marks(mods))]) if _marks(mods) else code
    if rec.get("closes"):
        return (f"{billed} is in the payment of {_surgery(rec)}: it "
                + (f"dresses what that surgery treated ({_and(rec['visit'][:3])})" if rec.get("strap") else
                   f"names no other problem ({_and(rec['visit'][:3])})"))
    if rec["own"]:
        return f"{billed} refused as part of {_surgery(rec)}: {_names_only(rec, _those(rec))}"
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
    elif rec["why"] == "after":
        g = rec["of"][0]["global_days"]
        long = f"{code} of {_day(dos)} is follow-up care of {s}, inside its {g}-day period, and names no other problem ({dx})"
        short = f"{code} is follow-up care of {s}, inside its {g}-day period, and names no other problem"
    else:
        long = (f"{code} of {_day(dos)} was billed with 57, the decision for surgery, and names only what {_surgery(rec, dos)} treated ({dx}): "
                "the decision to do it is in its payment")
        short = f"{code} with 57 names only what {_surgery(rec, dos)} treated: the decision to do it is in its payment"
    return f"{long}. {back}" if len(long) + len(back) + 2 <= 300 else f"{short}. {back}"[:300]


def rows(f: Mapping, rec: Mapping) -> list[dict]:
    """The rows the state rests on: each surgery's line, and the diagnoses billed."""
    out = [{"source": "835", "kind": "proof", "date": x["date"],
            "text": f"{x['code']} on {_day(x['date'])}, allowed" + (f", {x['global_days']}-day follow-up period" if x.get("global_days") else "")
                    + (f" (claim {x['claim']})" if x.get("claim") else "") + (f", for {_and(x['dx'][:3])}" if x.get("dx") else "")} for x in rec["of"]]
    code = f.get("procedure_code") or "the visit"
    out.append({"source": "837" if rec.get("sent") else "weekly", "kind": "diagnosis", "date": str(f.get("service_date") or "")[:10] or None,
                "text": (f"Diagnoses the claim was sent with for {code}" if rec.get("sent") else f"Diagnoses EMA billed on {code}")
                        + f": {_and(rec['visit'][:6])}"})
    return out


def done_step(f: Mapping) -> str:
    """The step of a closed item."""
    rec = of(f)
    strap = rec.get("strap")
    what = ("a strap or cast put on as the dressing of a surgery" if strap else "the decision to do a small procedure" if rec.get("closes") ==
            "decision" else "a surgery's own follow-up care")
    why = ("the note shows it was put on another site" if strap else "the visit note shows a separate problem evaluated and managed that day")
    return (f"Nothing to send: {what} is part of the surgery's payment{' (NCCI Policy Manual, chapter IV)' if strap else ''}. Keep the write-off as contractual and do not bill the patient. If "
            f"{why}, press Started: the item goes back to Work now and says what to send. Otherwise press Done.")


def _carried(f: Mapping, rec: Mapping) -> list[str]:
    """The modifiers the visit has gone out with, on whichever claim of it (went_out)."""
    return rec.get("billed") or _marks(f.get("modifiers"))


def _lacks(f: Mapping, rec: Mapping) -> list[str]:
    return [m for m in rec["needs"] if m not in _carried(f, rec)]


def _since(f: Mapping, rec: Mapping) -> list[str]:
    """The modifiers asked for that the refused line does not show and another claim of the visit carried."""
    return [m for m in rec["needs"] if m not in _marks(f.get("modifiers")) and m not in _lacks(f, rec)]


def _where(f: Mapping, rec: Mapping) -> str:
    """'in place of 57' or 'beside 57', where the modifiers asked for stand to the ones the visit was billed with ('' for neither)."""
    marks = _carried(f, rec)
    if "57" in marks:
        return "beside 57" if "57" in rec["needs"] else "in place of 57"
    return "in place of 25" if "25" in marks and "57" in rec["needs"] and "25" not in rec["needs"] else ""


def _change(f: Mapping, rec: Mapping) -> str:
    """'modifier 25 on 99204, in place of 57'."""
    where = _where(f, rec)
    return f"{_mods(_lacks(f, rec))} on {f.get('procedure_code') or 'the visit'}" + (f", {where}" if where else "")


def _way(f: Mapping, rec: Mapping, late: str | None) -> str:
    """How the visit is asked for, once the note shows what it has to."""
    from .states import unprocessable
    medicare = f.get("payer_kind") == "medicare"
    if unprocessable(dict(f)):
        return f"send a new claim {f'with {_change(f, rec)}' if _lacks(f, rec) else 'as billed'} (Medicare returned this one unprocessed)"
    if not _lacks(f, rec):
        since = _since(f, rec)
        return (("ask the Medicare contractor for a redetermination, with the note" if medicare else "dispute the refusal with the note")
                + (f": the visit already went out with {_mods(since)}" if since else "" if medicare else ", as billed"))
    if late == "appeal":
        return f"dispute the refusal with the note and ask for {_change(f, rec)} (the limit for a corrected claim has passed)"
    if medicare:
        return f"ask the Medicare contractor for a reopening that puts {_change(f, rec)} (Medicare Part B takes no corrected claims)"
    return f"send a corrected claim with {_change(f, rec)}"


def _else(rec: Mapping) -> str:
    """What the note has to show for anything to be owed on an item closed as the surgery's own, once a person put it back."""
    return "it was put on another site" if rec.get("strap") else "a separate problem evaluated and managed that day"


def _one(rec: Mapping) -> str:
    """'it', or 'one of them' where the visit names several other problems: any one of them is a reason to pay it (31 Dec 2026: the words
    asked the note for all of them)."""
    return "one of them" if len(rec["other"]) > 1 else "it"


def next_step(f: Mapping, late: str | None = None) -> str | None:
    """The Worklist's "What to do" of a visit whose diagnoses are on file, or None."""
    rec = of(f)
    if not rec:
        return None
    dos, s = f.get("service_date"), _surgery(rec, f.get("service_date"))
    if late == "corrected":
        change = late_change(f)
        return change and (f"Do not appeal: the payer's window to appeal has passed. Read the visit note of {_day(dos)} first. {change} (a corrected "
                           "claim, before its own limit). If not, a corrected claim changes nothing: let it go.") or None
    if rec["own"] and not rec.get("closes"):
        return f"Read the visit note of {_day(dos)} first: {_facts(f, rec)}. If it shows {_shows(rec)}, {_way(f, rec, late)}. {_if_not(f, rec)}"
    if rec["own"]:
        return (f"Read the {'operative' if rec.get('strap') else 'visit'} note of {_day(dos)} first: every diagnosis billed on "
                f"{f.get('procedure_code') or 'the visit'} ({_and(rec['visit'][:4])}) is what {s} treated, so nothing is owed on what the "
                f"claim says. Let it go unless the note shows {_else(rec)}; then {_way(f, rec, late)}.")
    return (f"Read the visit note of {_day(dos)} for {_or(rec['other'][:4])}, which {s} did not treat. If {_one(rec)} was evaluated and managed "
            f"that day, {_way(f, rec, late)}. If not, let it go: the rest of the visit is in that surgery's payment.")


def fix_words(f: Mapping) -> str:
    """What the corrected claim (or Medicare's reopening) changes, for an item the reading leads ('' for any other)."""
    from .states import unprocessable
    rec = of(f)
    if not leads(f) or f.get("actionable") != "correct_and_resubmit" or not (_lacks(f, rec) or unprocessable(dict(f))):
        return ""
    s = _surgery(rec, f.get("service_date"))
    put = f"put {_change(f, rec)}" if _lacks(f, rec) else "bill the visit again as it was"     # (a claim Medicare returned unprocessed)
    if rec["own"] and not rec.get("closes"):
        return f"Only if the note shows {_shows(rec)}, {put}: {_facts(f, rec)}"
    if rec["own"]:
        return (f"Only if the note shows {_else(rec)}, {put}: every diagnosis billed on it ({_and(rec['visit'][:4])}) is "
                f"what {s} treated")
    return (f"{put[:1].upper()}{put[1:]}, for {_or(rec['other'][:4])}, which {s} did not treat, if the note shows {_one(rec)} was evaluated and "
            "managed that day")


def late_change(f: Mapping) -> str:
    """What a corrected claim can still change once the payer's window to dispute has closed, for a visit whose claim names only what the
    surgery treated and lacks no modifier: the problem its note shows, which the claim does not name ('' for any other item). Its end is
    how the claim goes and what to do otherwise (story, next_step). The words asked whether the claim had named that problem, which the
    claim itself says (31 Dec 2026)."""
    rec = of(f)
    if not rec or rec.get("strap") or not rec["own"] or _lacks(f, rec):
        return ""
    dos, code, marks = f.get("service_date"), f.get("procedure_code") or "the visit", _carried(f, rec)
    says = _names_only(rec, _those(rec, dos, _surgery(rec, dos)))
    swap = "57" in marks and "25" not in marks          # (the decision for surgery says nothing of another problem)
    return (f"{says[:1].upper()}{says[1:]}. If the note shows a separate problem evaluated and managed that day, put that problem's diagnosis "
            + (f"on the claim, point it to {code} and put modifier 25 in place of 57" if swap else f"on the claim and point it to {code}"))


def argument(f: Mapping) -> tuple[list[str], str] | None:
    """(what a dispute needs, its argument) for an item the reading leads, or None."""
    rec = of(f)
    if not leads(f):
        return None
    grp, s = item_payer(f), _surgery(rec, f.get("service_date"))
    note = f"the {'operative' if rec.get('strap') else 'visit'} note of {_day(f.get('service_date'))}"
    if rec["own"] and not rec.get("closes"):
        other = _instead(f, rec)
        return ([f"{note} showing {_shows(rec)}"],
                f"only if the note shows {_shows(rec)} ({_mods(rec['needs'])})" + (f", or a separate problem instead ({other})" if other else "")
                + f": {_facts(f, rec)}. {_if_not(f, rec)}")
    if rec["own"]:
        return ([f"{note} showing {_else(rec)}"],
                f"only if the note shows {_else(rec)}: every diagnosis billed on {f.get('procedure_code') or 'it'} "
                f"({_and(rec['visit'][:4])}) is what {s} treated. If it shows none, let it go: the payer owes nothing for it.")
    ask = (f"ask {grp} to reprocess the visit with {_change(f, rec)}" if _lacks(f, rec) else
           f"{f.get('procedure_code') or 'the visit'} was billed with {_mods(rec['needs'])}, so ask {grp} to pay it as billed")
    rule = ("CMS Claims Processing Manual ch. 12 sec. 40.1" if rec["why"] == "after" else "NCCI Policy Manual, chapter I")
    return ([f"{note} showing {_or(rec['other'][:4])} evaluated and managed that day"],
            f"{ask}: it evaluated {_or(rec['other'][:4])}, a problem {s} did not treat ({rule}). If the note does not show it, let it go: "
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
    if asks(f) and _since(f, rec) and not _lacks(f, rec):
        return f" with {_mods(_since(f, rec))}, which the visit already went out with,"
    if not asks(f) or not _lacks(f, rec):
        return ""
    where = _where(f, rec)
    return f" with {_mods(_lacks(f, rec))}" + (f" {where}" if where else "")


def letter(f: Mapping) -> str:
    """The paragraph of the letter for an item the reading leads ('' for any other)."""
    rec = of(f)
    if not leads(f):
        return ""
    if rec.get("strap"):
        return ""
    of_ = rec["of"][0]
    cpt = f"CPT {of_['code']} of {of_['date']}"
    if rec["own"] and not rec.get("closes") and rec["why"] == "planned":
        said = (f"CPT {of_['code']}, a procedure with a 90-day global period, was done on {of_['date']}. The decision for it was made at this "
                "visit, which modifier 57 says: the visit is outside that surgery's global package (CMS Claims Processing Manual, chapter "
                "12, section 40.2).")
        x = rec.get("during")
        if x:
            said += (f" The visit also fell in the {x['global_days']}-day global period of CPT {x['code']} of {x['date']}. It treated a problem "
                     "unrelated to that surgery, which modifier 24 says.")
    elif rec["own"] and not rec.get("closes") and rec["why"] == "same_day":
        said = f"The visit was more than the decision to perform {cpt}: [describe the evaluation beyond that decision], which modifier 25 says."
    else:
        # (of several problems the letter names what the note shows, which only its reader knows: a prompt, so no letter goes with all of them)
        several = not rec["own"] and len(rec["other"]) > 1
        what = (f"[keep only what the note shows: {', '.join(rec['other'][:4])}]" if several else rec["other"][0] if not rec["own"] else
                "[describe the separate problem]")
        said = (f"The visit evaluated and managed {what}, {'' if several else 'a problem '}apart from {cpt}, which {_mods(rec['needs'])} "
                f"say{'s' if len(rec['needs']) == 1 else ''}.")
    lacks = _lacks(f, rec)
    return said + (f" The claim went out without {_mods(lacks)}: we ask that the visit be reprocessed with {'them' if len(lacks) > 1 else 'it'}."
                   if lacks else "")


def dispute(f: Mapping) -> tuple[str, str, list[str]] | None:
    """(the paragraph, how the line should be reprocessed, what to attach) past the payer's corrected-claim limit (followup.dispute)."""
    rec = of(f)
    if not fix_words(f) or not _lacks(f, rec):
        return None
    return (letter(f), f"with {_mods(_lacks(f, rec))} {_where(f, rec) or 'added'}",
            ["Complete progress note for the date of service, signed"])
