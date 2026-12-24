"""A visit or a procedure refused for another surgery of the patient: which surgery, and the modifier that answers it (the read of
the billers' list against its raw rows, 24 Dec 2026).

The refused claim alone does not say. The 90-day surgery a visit with modifier 57 decided is often on another bill, or done the
next day: 57 is then right, and calling it wrong costs the visit. The surgery whose follow-up period a procedure fell in was done
days or weeks before, on a claim a payer answered or on one only sent. patient_days finds them; this module names them, says
which modifier the line lacks (24, 25 or 57 on a visit; 79, 58 or 78 on a procedure), and words the title, the step, the label
and the letter alike.

Rules only. The note decides whether the service was separate: the step always says when to let it go."""
from __future__ import annotations

from typing import Any, Mapping

from . import patient_days, surgery_package
from .codes import ADD_ON_CODES, EM_CODES

VISIT = "visit_days"            # evidence: the surgeries around a refused visit (visit)
KEY = "follow_up"               # evidence: a procedure refused as part of a surgery's follow-up period (refusal)
REMARKS = frozenset({"M144", "N525"})       # the payer's words for a follow-up period
HELD = ("79", "58", "78")       # what a procedure's own modifier says of an earlier surgery
SURGERY_57 = "EM_BUNDLED_MOD57_MAJOR"
VISIT_SIGNALS = ("EM_BUNDLED_MOD25", "EM_BUNDLED_MOD24", SURGERY_57, "EM_BUNDLED_NO_MODIFIER", "DENIED_MISSING_MODIFIER")


def _ev(f: Mapping | None) -> dict:
    from .states import _ev as ev
    return ev(f or {})


def _marks(f: Mapping) -> list[str]:
    return [m.strip().upper() for m in str(f.get("modifiers") or "").split(",") if m.strip()]


def _and(words: list[str]) -> str:
    return " and ".join([", ".join(words[:-1]), words[-1]]) if len(words) > 1 else "".join(words)


# --------------------------------------------------------------------------------------------------------- a refused visit
def visit(det: Any, l: Mapping, mods: Any, own: bool = False) -> dict | None:
    """The surgeries around a refused visit, on every bill of the patient, answered or only sent: {'major': [its 90-day procedures
    of that day or the next: {'code', 'date', 'next_day', 'claim', 'own' (on the visit's claim), 'sent'}], 'minor': [the day's codes
    with a 0- or 10-day period], 'earlier': the surgery whose follow-up period covers the day (patient_days.surgery_before),
    'planned': the day the same clinician had planned that surgery at (planned_before), 'lacks': the modifiers of 24, 25 and 57
    these ask for and the visit does not carry}. None where the claim alone says it all: no earlier surgery, and no 90-day one but
    on the claim itself of a visit billed with 57 (with `own`, that one counts: a refusal of the modifier 57 itself is answered by
    it)."""
    days = patient_days.procedures(det, l, 0, 1)
    major = [{"code": x["code"], "date": x["date"], "next_day": bool(x["days_after"]), "claim": x["claim"],
              "own": x["claim_key"] == l.get("claim_key"), "sent": x["status"] == patient_days.SENT} for x in days if x["global_days"] == 90]
    minor = sorted({x["code"] for x in days if x["global_days"] in (0, 10) and not x["days_after"]})
    earlier = patient_days.surgery_before(det, l)
    if not earlier and not any(own or "57" not in set(mods or ()) or not x["own"] or x["next_day"] for x in major):
        return None
    planned = planned_before(det, l) if major and "57" not in set(mods or ()) else None
    # the visit's own claim first: a payer reads the claim before the patient's other bills
    major.sort(key=lambda x: (x["next_day"], not x["own"], x["code"]))
    needs = (["24"] if earlier else []) + (["25"] if minor or planned else []) + (["57"] if major and not planned else [])
    return {"major": major[:3], "minor": minor[:6], "earlier": earlier, "lacks": [m for m in needs if m not in set(mods or ())],
            **({"planned": planned} if planned else {})}


def planned_before(det: Any, l: Mapping) -> dict | None:
    """The day the same clinician had already decided the 90-day surgery at, for a visit billed without 57 (stakes.preop_of: their
    biopsy of the patient in the 60 days before, or their Mohs session or surgery after it): the visit is then the surgery's own
    pre-op care, and 57 is not its modifier. None where nothing on file says so."""
    from . import stakes
    return stakes.preop_of(det, dict(l), [
        {"procedure_code": x["code"], "service_date": x["date"], "claim_status_code": "1", "rendering_provider_npi": x["npi"],
         "line_key": x["line_key"], "modifiers_list": sorted(x["mods"] or ())} for x in patient_days.of(det).rows(l.get("claim_key"))])


def postop(l: Mapping, rec: Mapping | None) -> dict | None:
    """A visit with no modifier and no procedure that day, inside the follow-up period of a surgery only the claims as sent show:
    the record stakes.postop_of gives for an answered one (24, and only for an unrelated problem), else None."""
    g = (rec or {}).get("earlier")
    if not g or rec.get("minor") or any(not x["next_day"] for x in rec.get("major") or ()):
        return None
    return {"procedure": g["code"], "procedure_date": g["date"], "global_days": g["global_days"], "procedure_line": None,
            "procedure_paid_cents": 0, "same_clinician": False}


def visit_of(f: Mapping | None) -> dict:
    """The record of an item's evidence ({} for any other item)."""
    got = _ev(f).get(VISIT) if (f or {}).get("signal") in VISIT_SIGNALS else None
    return got if isinstance(got, dict) else {}


def _on(x: Mapping) -> str:
    """', on claim X' for a surgery of another claim, with what is not on file."""
    if x.get("own") or not x.get("claim"):
        return ""
    return f", on claim {x['claim']}" + (" as it was sent (its answer is not on file)" if x.get("sent") else "")


def _major_words(rec: Mapping) -> str:
    """'the 90-day 14040 done the next day (Apr 2, 2026, on claim X)'."""
    from .states import day
    x = rec["major"][0]
    where = _on(x).lstrip(", ")
    if x["next_day"]:
        return f"the 90-day {x['code']} done the next day ({day(x['date'])}{', ' + where if where else ''})"
    return f"the 90-day {x['code']} of that day" + (f" ({where})" if where else "")


def surgery_words(of: Mapping) -> str:
    """'the 17110 of Mar 28, 2026 (10-day follow-up period, on claim X)'."""
    from .states import day
    where = "" if of.get("same_bill") and not of.get("sent") else _on(dict(of, own=False))
    return f"the {of.get('code')} of {day(of.get('date'))} ({of.get('global_days')}-day follow-up period{where})"


def right_57(rec: Mapping | None, mods: Any) -> bool:
    """The visit was billed with 57 and a 90-day surgery was done that day or the next: 57 is right and stays."""
    return bool(rec and rec.get("major")) and "57" in set(mods or ())


def visit_title(code: str, mods: Any, rec: Mapping, said: str) -> str:
    """The title of a visit whose 57 is right: what to add to it, or that it goes as billed."""
    x = rec["major"][0]
    when = "the next day" if x["next_day"] else "that day"
    if "25" in rec["lacks"]:
        return (f"{code}-{','.join(mods)} denied ({said}): keep 57 for the 90-day {x['code']} done {when}, and add 25 for the same-day "
                f"{', '.join(rec['minor'])}")
    return f"{code}-{','.join(mods)} denied ({said}): modifier 57 is right, the 90-day {x['code']} was done {when}"


def _adds(rec: Mapping) -> list[tuple[str, str]]:
    """Each modifier the visit lacks and what it answers."""
    out = []
    for m in rec.get("lacks") or []:
        if m == "57":
            out.append((m, f"57 for {_major_words(rec)}, if the note shows this visit made the decision for it"))
        elif m == "24":
            out.append((m, f"24 for {surgery_words(rec['earlier'])}, if the note shows a problem unrelated to it"))
        elif rec.get("minor"):
            out.append((m, f"25 for the same-day {_and(list(rec['minor']))}, if the note shows a separate evaluation"))
        else:
            out.append((m, "25 for a problem separate from the planned surgery, if the note shows one"))
    return out


def planned(f: Mapping | None) -> dict:
    """The day the same clinician had already decided a refused visit's 90-day surgery at (planned_before); {} for any other item."""
    got = visit_of(f).get("planned")
    return got if isinstance(got, dict) else {}


def planned_words(f: Mapping) -> str:
    """'the same clinician's biopsy of Mar 12, 2026 (11102, 20 days before) had planned the 90-day 14040 of that day, so the visit is
    that surgery's own pre-op care, in its payment' ('' for any other item)."""
    from .states import day
    pre = planned(f)
    if not pre:
        return ""
    what = {"mohs": "Mohs surgery", "surgery": "surgery"}.get(pre.get("kind") or "", "biopsy")
    return (f"the same clinician's {what} of {day(pre.get('date'))} ({', '.join(pre.get('codes') or [])}, {pre.get('days_before')} days "
            f"before) had planned {_major_words(visit_of(f))}, so the visit is that surgery's own pre-op care, in its payment")


def visit_fix(f: Mapping) -> str:
    """What the corrected claim (or Medicare's reopening) of a visit changes: the modifiers its surgeries ask for beside the ones
    it has. '' for an item of any other kind."""
    if surgery_package.leads(f):
        return surgery_package.fix_words(f)         # by the diagnoses billed: the surgery's own visit, or another problem's
    rec = visit_of(f)
    if not rec or f.get("actionable") != "correct_and_resubmit":
        return ""
    code, marks = f.get("procedure_code") or "the visit", _marks(f)
    if not rec.get("lacks"):
        # a claim Medicare returned unprocessed (MA130): a new claim is the only way, and 57 is not what is wrong with it
        return (f"Keep modifier 57 on {code}: it is right for {_major_words(rec)}. Correct what else the remark names"
                if right_57(rec, marks) else "")
    keep = f", and keep {_and(marks)}" if marks else ""
    if planned(f):
        return (f"Only if the note shows a problem separate from the planned surgery, add modifier {_and(rec['lacks'])} to {code}{keep}: "
                + planned_words(f))
    if right_57(rec, marks):
        # 57 stands for the surgery the claim does not show: what the claim lacks goes beside it, never in its place
        return (f"Add modifier {_and(rec['lacks'])} beside 57 on {code}, and keep 57: it is right for {_major_words(rec)}. Add "
                + _and([w for _m, w in _adds(rec)]))
    return f"Add modifier {_and(rec['lacks'])} to {code}{keep}: " + _and([w for _m, w in _adds(rec)])


def visit_lines(f: Mapping) -> list[str]:
    """What the patient's other surgeries ask of a visit disputed with its note: the modifiers it lacks, as steps of their own."""
    if surgery_package.leads(f):
        return []
    rec = visit_of(f)
    if not rec:
        return []
    out = []
    if planned(f):
        said = planned_words(f)
        return [f"Read the note first: {said}. Let it go unless the note shows a problem separate from the planned surgery that day."]
    if rec.get("lacks"):
        fix = "A reopening" if f.get("payer_kind") == "medicare" else "A corrected claim"
        out.append(f"The visit lacks modifier {_and(rec['lacks'])}: " + _and([w for _m, w in _adds(rec)]) + f". {fix} can add "
                   f"{'it' if len(rec['lacks']) == 1 else 'them'}; the note has to show the same.")
    if rec.get("earlier") and "24" in _marks(f):
        out.append(f"The earlier surgery on file is {surgery_words(rec['earlier'])}: the note has to show a problem unrelated to it.")
    return out


def appeal_lines(f: Mapping) -> list[str]:
    """visit_lines as an appeal's own steps: [] where its argument already says them (visit_argument)."""
    return [] if planned(f) or right_57(visit_of(f), _marks(f)) else visit_lines(f)


def visit_argument(f: Mapping) -> tuple[list[str], str] | None:
    """(what a dispute of the visit needs, its argument) where the patient's other bills hold the surgery that decides it: 57 right
    for a surgery the claim does not show. None for any other item, whose own words stay (visit_lines adds to them)."""
    if surgery_package.leads(f):
        return surgery_package.argument(f)
    rec = visit_of(f)
    marks = _marks(f)
    from .states import day
    if planned(f):
        return ([f"the visit note of {day(f.get('service_date'))} showing a problem separate from the planned surgery"],
                f"only if the note shows a problem separate from the planned surgery, evaluated and managed that day (modifier 25): "
                f"{planned_words(f)}. If it shows none, let it go: the payer owes nothing for the visit.")
    if not right_57(rec, marks):
        return None
    grp, code = f.get("payer_group") or "the payer", f.get("procedure_code") or "the visit"
    note = f"the visit note of {day(f.get('service_date'))} showing the decision for surgery was made at this visit"
    billed = f"{code}-{','.join(marks)}"
    lacks = [m for m in rec["lacks"] if m != "57"]
    if f.get("actionable") == "correct_and_resubmit":
        # past the corrected-claim limit: the dispute asks for the change the corrected claim would have made
        return ([note], f"ask {grp} to reprocess {code} with modifier {_and(lacks)} added beside 57: 57 is right for {_major_words(rec)}"
                        + (f", and the visit lacks {_and([w for m, w in _adds(rec) if m != '57'])}" if lacks else "")
                        + f". If the note shows no decision for surgery at this visit, or {grp} takes no change past its corrected-claim "
                          "limit, let it go.")
    return ([note, "the operative note"],
            f"modifier 57 is right on {billed}: the decision for {_major_words(rec)} was made at this visit, so the visit is not in that "
            "surgery's global package (CMS Claims Processing Manual ch. 12 sec. 40.2). Do not take 57 off."
            + (f" The visit lacks {_and([w for m, w in _adds(rec) if m != '57'])}." if lacks else "")
            + " If a biopsy visit before it made the decision, let it go.")


def _late_lead(late: str | None, note: str) -> str:
    """The first words of the Worklist's "What to do" past the payer's corrected-claim limit (appeals' late disputes begin so): never a
    change read as a corrected claim to send. '' while one can go."""
    return (f"Do not send a corrected claim: the payer's limit for one has passed. Dispute its answer with the {note} before its window to "
            "dispute closes, and ask it to make this change. ") if late == "appeal" else ""


def _way(f: Mapping, late: str | None, note: str) -> str:
    """How a change to the line reaches its payer, for the Worklist's "What to do" ('' for a dispute, whose first words say it:
    _late_lead)."""
    from .states import unprocessable
    if late == "appeal":
        return ""
    if unprocessable(dict(f)):
        return "Medicare returned the claim unprocessed (MA130), so there is nothing to appeal or reopen: send it as a new claim."
    if f.get("payer_kind") == "medicare":
        return "Ask the Medicare contractor for a reopening: Medicare Part B takes no corrected claims."
    return "Send a corrected claim."


def visit_next(f: Mapping, late: str | None = None) -> str | None:
    """The Worklist's "What to do" for a visit whose surgeries are on the patient's other bills, or None."""
    said = surgery_package.next_step(f, late)
    if said:
        return said
    rec = visit_of(f)
    if not rec:
        return None
    if planned(f):
        change = "25" in rec["lacks"] and f.get("actionable") == "correct_and_resubmit"
        way = ("dispute the answer with the note and ask for modifier 25: the payer's limit for a corrected claim has passed" if change and
               late == "appeal" else f"add 25 ({_way(f, late, 'visit note')[:-1]})" if change else "appeal with the note")
        return (f"Read the note first: {planned_words(f)}. Let it go unless the note shows a problem separate from the planned surgery; "
                f"then {way}.")
    fix = visit_fix(f)
    if fix:
        let = f"Let it go if the note shows {'neither' if len(rec['lacks']) > 1 else 'none'}." if rec["lacks"] else ""
        return _late_lead(late, "visit note") + " ".join(x for x in (f"{fix}.", _way(f, late, "visit note"), let) if x)
    if right_57(rec, _marks(f)):
        return (f"Dispute it as billed, with the visit note: modifier 57 is right for {_major_words(rec)}. Do not take 57 off."
                + (" " + " ".join(visit_lines(f)) if rec["lacks"] else ""))
    if rec["lacks"] and f.get("signal") in ("EM_BUNDLED_MOD25", "EM_BUNDLED_MOD24", SURGERY_57):
        return "Appeal with the visit note. " + " ".join(visit_lines(f))
    return None


def visit_letter(f: Mapping) -> str:
    """A paragraph for the visit's letter: the surgeries of the patient's other bills and the modifiers they ask for ('' for none)."""
    if surgery_package.leads(f):
        return surgery_package.letter(f)
    rec = visit_of(f)
    if not rec:
        return ""
    said = []
    if rec.get("major") and not rec.get("planned"):
        x = rec["major"][0]
        said.append(f"CPT {x['code']}, a procedure with a 90-day global period, was done on {x['date']}. The decision for it was made at this "
                    "visit, which modifier 57 says: the visit is outside that surgery's global package (CMS Claims Processing Manual, "
                    "chapter 12, section 40.2).")
    g = rec.get("earlier")
    if g:
        said.append(f"The visit also fell in the {g['global_days']}-day global period of CPT {g['code']} of {g['date']}. It treated a problem "
                    "unrelated to that surgery, which modifier 24 says.")
    lacks = rec.get("lacks") or []
    if "25" in lacks and rec.get("minor"):
        said.append(f"It was also a significant, separately identifiable evaluation beyond the same-day CPT {_and(list(rec['minor']))}, which "
                    "modifier 25 says.")
    if said and lacks:
        said.append(f"The claim went out without modifier {_and(list(lacks))}: we ask that the visit be reprocessed with it.")
    return " ".join(said)


def dispute(f: Mapping) -> tuple[str, str, list[str]] | None:
    """(the paragraph, how the line should be reprocessed, what to attach) of a dispute past the payer's corrected-claim limit that
    asks for the change the corrected claim would have made: the modifiers a visit lacks for the patient's surgeries, or the 58 or 78
    a paid line of the claim carries. None for any other item."""
    code, g, rec = f.get("procedure_code") or "the line", sister(f), visit_of(f)
    if g:
        from .appeals import HELD_WORDS
        m = g["mod"]
        return (f"CPT {code} was {HELD_WORDS[m]}, as the attached operative note documents. CPT {g['code']}-{m} on the same claim, for the "
                f"same date of service, says the same, and the plan paid it. Modifier {m} was left off CPT {code}.", f"with modifier {m}",
                ["Operative note for the date of service, signed"])
    if surgery_package.leads(f):
        return surgery_package.dispute(f)
    if not visit_fix(f) or not rec.get("lacks"):
        return None
    marks = _marks(f)
    return (visit_letter(f), f"with modifier {_and(list(rec['lacks']))} added" + (f" beside {_and(marks)}" if marks else ""),
            ["Complete progress note for the date of service, signed"])


# ------------------------------------------------------------------- a procedure beside a paid line billed with 58 or 78
def sister(f: Mapping | None) -> dict:
    """The paid line of the same claim and day billed with 58 or 78 (Detector.global_79_twin), for a line refused without it; {} for
    any other item. (A paid line with 79 keeps the words it has.)"""
    g = _ev(f).get("global_79")
    return g if isinstance(g, dict) and g.get("code") and g.get("mod") in ("58", "78") else {}


def sister_words(f: Mapping) -> str:
    """What the change of such a line is and why, and what else the note may show ('' for any other item)."""
    g = sister(f)
    if not g:
        return ""
    from .appeals import HELD_WORDS
    code, m, grp = f.get("procedure_code") or "the line", g["mod"], f.get("payer_group") or "the payer"
    other = "78" if m == "58" else "58"
    return (f"modifier {m} to {code}, as {g['code']}-{m} on the same claim, which {grp} paid: {code} was refused as part of an earlier "
            f"surgery's follow-up period (CO-{f.get('carc') or '97'}{' with ' + str(g['remark']) if g.get('remark') else ''}), and {m} says it "
            f"was {HELD_WORDS[m]}. If the note shows {code} was unrelated to that surgery, add 79 instead; if it was {HELD_WORDS[other]}, add "
            f"{other}")


def sister_argument(f: Mapping) -> tuple[list[str], str] | None:
    """(what a dispute past the corrected-claim limit needs, its argument) for such a line, or None."""
    said = sister_words(f)
    if not said:
        return None
    grp = f.get("payer_group") or "the payer"
    return (["the operative note"], f"ask {grp} to reprocess the line with {said}. If it was part of that surgery's own care, or {grp} takes "
                                    "no change past its corrected-claim limit, let it go.")


def sister_next(f: Mapping, late: str | None = None) -> str | None:
    said = sister_words(f)
    if not said:
        return None
    return _late_lead(late, "operative note") + " ".join(x for x in (
        f"Add {said}.", _way(f, late, "operative note"), "Let it go if the note shows the line was part of the earlier surgery's own care.") if x)


def next_step(f: Mapping, late: str | None = None) -> str | None:
    """The Worklist's "What to do" where the patient's other surgeries decide it; None leaves the item's own words. `late`: the later
    window the item is open under. Past the window to appeal only a corrected claim can go, which keeps its own words."""
    if late == "corrected":
        return None
    return sister_next(f, late) or visit_next(f, late)


# ----------------------------------------------------------------------------------------------------- a refused procedure
def _claim_lines(det: Any, l: Mapping) -> list[dict]:
    return [o for o in det.lines_by_claim.get(l.get("claim_key"), ()) if o["line_key"] != l.get("line_key")
            and o.get("service_date") == l.get("service_date") and o.get("procedure_code")]


def _paid(det: Any, o: Mapping) -> bool:
    return ((o.get("allowed_cents") or 0) > 0 or (o.get("paid_cents") or 0) > 0) and bool(det.standing.get(o["line_key"]))


def _paid_that_day(det: Any, l: Mapping) -> bool:
    """A procedure of the day the payer paid: on the claim, or one with a global period on another bill of the patient. M144 can then
    mean a bundle into it, for payers use the remark for both."""
    if any(_paid(det, o) and o["procedure_code"] not in EM_CODES for o in _claim_lines(det, l)):
        return True
    return any(x["status"] == "allowed" and x["claim_key"] != l.get("claim_key") for x in patient_days.procedures(det, l, 0, 0))


def refusal(det: Any, l: Mapping, code: str, top: str | None, rarcs: Any) -> dict | None:
    """A procedure refused as part of a surgery's follow-up period, never a bundle of the same day: CO-97 with N525 (its own words),
    with M144 where an earlier surgery's period covers the day or the payer paid no procedure that day, and B15 on a code that is
    no add-on beside a line of its claim refused with M144 or N525 (the same refusal). {'remarks', 'of' (the surgery:
    patient_days.surgery_before, or None), 'lines': the claim's other codes of that day refused the same way and billed, as it may
    be, without 79, 58 or 78}, or None."""
    said = sorted(set(rarcs or ()) & REMARKS)
    same = []
    for o in _claim_lines(det, l):
        got = set(det.rem.get(o["line_key"]) or ()) & REMARKS
        if got and not _paid(det, o):
            if not set(HELD) & set(o.get("modifiers_list") or ()):
                same.append(o["procedure_code"])
            if top == "B15" and not said:
                said = sorted(got)
    if not said or not (top == "97" or (top == "B15" and code not in ADD_ON_CODES)):
        return None
    of = patient_days.surgery_before(det, l)
    if not of and "N525" not in said and _paid_that_day(det, l):
        return None
    return {"remarks": said, "of": of, "lines": sorted({c for c in same if c not in EM_CODES})}


def of(f: Mapping | None) -> dict:
    """The record of an item's evidence ({} for any other item)."""
    got = _ev(f).get(KEY)
    return got if isinstance(got, dict) else {}


def title(code: str, top: str | None, rec: Mapping) -> str:
    g = rec.get("of")
    from .states import day
    return (f"{code} refused as part of an earlier surgery's follow-up period ({' '.join([str(top or '')] + list(rec.get('remarks') or []))})"
            + (f": the {g['code']} of {day(g['date'])}" if g else ""))


def _which(f: Mapping) -> str:
    """Which surgery the payer means, or where to look for it."""
    g = of(f).get("of")
    if g:
        return surgery_words(g)
    return "no earlier surgery whose period covers this date is on file, so look in the chart for one in the 90 days before"


def _all_lines(f: Mapping) -> str:
    """The claim's refused lines one request can settle together, '' for a line refused alone."""
    more = [c for c in of(f).get("lines") or [] if c != f.get("procedure_code")]
    return f" One request settles this line and {_and(more)} of the same claim, refused the same way." if more else ""


def argument(f: Mapping, staged: str, back: str) -> tuple[list[str], str] | None:
    """(what the request needs, its words) for a procedure refused as part of a follow-up period and billed without 79, 58 or 78:
    the modifier first, the appeal only where that is refused. None for any other item. `staged`, `back`: the shared words for 58
    and 78 (story._staged_words)."""
    if not of(f) or set(HELD) & set(_marks(f)):
        return None
    code = f.get("procedure_code") or "the line"
    medicare = f.get("payer_kind") == "medicare"
    said = f"CO-{f.get('carc') or '97'} with {_and(list(of(f)['remarks']))}"
    how = ("ask for a reopening that adds 79; only if it is refused, ask in the redetermination for 79, with the operative note" if medicare else
           "send a corrected claim with 79; only if it is refused, appeal with the operative note")
    swap = [m for m in _marks(f) if m in ("59", "XE", "XP", "XS", "XU")]
    return (["the operative note showing the procedure was unrelated to the earlier surgery"],
            f"{said} puts {code} inside another surgery's global period: {_which(f)}. When it was unrelated to that surgery, the right "
            f"modifier is 79 (not 59 or XS{', which goes off' if swap else ''}): {how}. When it was {staged}, the modifier is 58 instead, or "
            f"{back}. If it was part of that surgery's own care, let it go.{_all_lines(f)}")


def lead(f: Mapping) -> str:
    """The first words of the step for such a line: the change of modifier comes before any appeal ('' for any other item)."""
    if not of(f) or set(HELD) & set(_marks(f)):
        return ""
    code, grp = f.get("procedure_code") or "the line", f.get("payer_group") or "the payer"
    more = [c for c in of(f).get("lines") or [] if c != code]
    what = _and([code] + more)
    if f.get("payer_kind") == "medicare":
        return f"Ask {grp} for a reopening that adds modifier 79 to {what}, and appeal only if it is refused"
    return f"Send {grp} a corrected claim that adds modifier 79 to {what}, and appeal only if it is refused"


def lead_steps(f: Mapping, portal: str) -> list[str]:
    """How that change is sent, before the appeal's own steps ([] for any other item)."""
    if not lead(f):
        return []
    how = (f"Ask for the reopening on {portal} or by phone; write its reference number in Mark sent." if f.get("payer_kind") == "medicare" else
           "Send the corrected claim (frequency 7, with the payer's original claim number); then Mark sent.")
    return [how, "Only if it is refused, appeal:"]
