"""
What a refusal asks of a biller: one instruction in plain words, worked out from the payer's reason and remark codes, the
line and the claim (rules only).

The read of 24 Dec 2026 (the first 200 items of the list, each against its own rows) found items that did need work under a
step that was wrong for the answer: a refusal under a coverage policy told to check benefits, a claim Medicare returned told
to send a corrected claim, a claim sent to the wrong payer dated by that payer's appeal day. This module holds those answers,
one kind each, and what each one asks for:

  under_review  the payer had not decided: the service was pending further review (133). Ask for its decision; nothing to correct or dispute yet
  taken_back    the payer paid the line, took the payment back and refused it: ask why, then dispute the takeback
  returned      Medicare returned the claim as unprocessable (MA130): a new claim, never an appeal, a reopening or a correction
  wrong_payer   the claim went to a payer it does not belong to (CO-109; N418, N104)
  no_coverage   the plan was not in effect on the day of service (26, 27, 200)
  not_member    the payer does not find the patient as its member (31)
  hospice       the patient was in hospice (B9)
  diagnosis     the diagnosis is missing, not valid, or does not go with the procedure (M76, M81, M64, MA63, MA65; 11)
  policy        a coverage policy decided it (96 or 50 with N115 or N386)
  place         the payer pays the facility, not the practice, for the place of service (M97)
  document      the payer asked for a document (252, 226; M127, N29, N706 and the like; N4)
  missing       the claim went out without something the remarks name, or with something wrong (asked)
  modifier      a modifier is missing or wrong (N822, N823, M78, N519; CO-4)
  units         more units than the payer accepts for one day (N362)
  unrelated     79 refused (CO-4) on a code that repairs or closes nothing: ask which modifier, then dispute it as billed
  left_off      a modifier left off the line (59 on an add-on whose main code carries it; 59 or XS on a line Medicare bundled)
  cancelled     the practice cancelled the claim, and nothing took its place (remitwatch.cancelled): bill the service again

  own(f, fx, st, today)  {'kind', 'do', 'steps', 'needs', 'who', 'until', 'basis', 'packet', 'line'} or None: the item's own step.
                         `do` is the one instruction, `line` the same in one sentence for a row, the export and Ask
  asked(f)               what the remarks ask for, each in plain words ({'says', 'fix', 'codes'})
  to_fix(f, fx)          everything the answer says is missing or wrong: the diagnosis, the modifier, and what asked() gives
  label(f), short_label(f), title(f, old)  what the refusal is, for the rows, the item and its stored title

Nothing here decides an item's state, an outcome or a closure, or whether an item is listed: states.py does. story.py, appeals.py
and insights.py read these words.
"""
from __future__ import annotations

import re
from typing import Any

from . import cancelled, states as S, what_worked
from .codes import INJURY_CARCS, NEW_CLAIM_ONLY, PAPER_CARCS, WAITS_FOR_PATIENT, whose
from .states import day, usd
from .x12_837 import dotted, sent_diagnoses

# --------------------------------------------------------------------------------------------------------- small helpers
# a refusal of a service: the signals whose step this module may write. A missing authorization or referral, an enrollment
# question, a timely-filing refusal and a duplicate have steps of their own (story._decide_choices)
REFUSED = frozenset({"DENIED_NONCOVERED", "DENIED_MEDICAL_NECESSITY", "DENIED_MISSING_INFO", "DENIED_CODING", "DENIED_MISSING_MODIFIER",
                     "DENIED_FREQUENCY", "DENIED_LEVEL_OF_SERVICE", "DENIED_OTHER", "CLAIM_DENIED_UNPAID", "PROCEDURE_BUNDLED",
                     "ADDON_BUNDLED", "DENIED_MISSING_PRIMARY", "DENIED_COVERAGE_DATES"})
SEPARATE_MODIFIERS = frozenset({"59", "XE", "XP", "XS", "XU"})
# 'part of another payment' or 'already paid' with no surgery of this patient on file: which provider's service the payer counted
COUNTED_REMARKS = frozenset({"M86"})
POLICY_RARCS = {"N386": "a National Coverage Determination", "N115": "the Local Coverage Determination"}
WRONG_PAYER_REMARKS = frozenset({"N418", "N104", "N536"})
# 109: not this payer's claim; 24: the charges belong to a managed care plan (a Medicare Advantage plan had the patient that day)
WRONG_PAYER_CARCS = frozenset({"109", "24"})
ANOTHER_PLAN = frozenset({"wrong_payer", "no_coverage", "not_member"})      # the kinds whose claim goes to another plan than the one that refused it
LAPSE_CARCS = S.COVERAGE_LAPSE_CODES
NO_COVER_WORDS = {"26": "its coverage had not started yet that day", "27": "its coverage had ended that day", "200": "the coverage had lapsed that day",
                  "32": "it does not cover this dependent", "33": "it covers no dependents", "177": "the patient was not eligible under its rules"}
UNDER_REVIEW_CARCS = frozenset({"133"})         # (detect.UNDER_REVIEW_CARCS: the service is pending further review, so nothing is refused yet)
DIAGNOSIS_WORDS = {
    "M76": "the diagnosis on the claim is missing, incomplete or not valid",
    "MA63": "the first diagnosis on the claim is missing, incomplete or not valid",
    "M64": "one of the further diagnoses on the claim is missing, incomplete or not valid",
    "M81": "the diagnosis is not specific enough: it has to be coded in full detail",
    "MA65": "the admitting diagnosis on the claim is missing, incomplete or not valid",
}
# the remarks that say a paper is missing, and what each one names (codes.RARC holds the official meanings)
DOCUMENT_WORDS = {"M127": "the medical record", "N29": "the note, the order or the report", "N706": "the record of the service",
                  "N393": "the progress note", "N395": "the laboratory report", "N457": "the test's report", "N461": "the nursing notes",
                  "N791": "the history and physical", "N463": "the papers behind the claim", "M29": "the operative note",
                  "M30": "the pathology report", "M31": "the radiology report", "N465": "the physical therapy notes", "N705": "the complete papers",
                  "N709": "the complete notes", "N710": "the notes", "N929": "the photos", "N237": "the complete medical record",
                  "N26": "the itemized bill", "M23": "the invoice", "N354": "the complete invoice"}
DOCUMENT_RARCS = frozenset(DOCUMENT_WORDS)
NO_PAPER_NAMED = frozenset({"N705", "N706"})        # (they say that papers are missing or cannot be used, never which)
SEVERAL = re.compile(r"\b(notes|papers|photos)\b")
# the papers of the claim, not of the service: what is sent is the paper itself, never the note
CLAIM_PAPERS = {"M23": "the supplier's invoice", "N354": "the supplier's complete invoice", "N26": "an itemized bill"}
# what a payer says of the paper it has not got, where its reason says more than that it wants one
PAPER_SAID = {"163": "the paper this claim names never reached it", "250": "it got the wrong paper", "251": "the paper it got was incomplete"}
# the remarks that ask for what another insurer said of the service: its EOB is missing or cannot be read (N4, N479, N480), or the payer does
# not know which insurer pays first or what it paid (MA04)
EOB_RARCS = frozenset({"MA04", "N4", "N479", "N480"})
FOOT_CARE = re.compile(r"^(1105[567]|1171[9]|1172[01]|G0127)$")
ALLERGY_TESTS = re.compile(r"^950[0-7]\d$")
VEIN_STUDIES = frozenset({"93970", "93971"})
VEIN_TREATMENT = re.compile(r"^(364[678]\d|3751|377[0-8]\d)")
WOUND_PREPARATION = frozenset({"15002", "15003", "15004", "15005"})
KERATOSES = frozenset({"17000", "17003", "17004"})
BENIGN_REMOVAL = re.compile(r"^(113\d\d|114[0-4]\d|1711[01])$")
DRUG = re.compile(r"^[JQ]\d{4}$")
# the Q codes that stand for no drug: the giving of chemotherapy, a smear, the setting up of an X-ray, the slides read in the practice (a KOH
# slide), a telehealth room, casts and splints
NO_DRUG = re.compile(r"^Q(0035|008[1345]|009[12]|011[1-5]|3014|3031|40[0-4]\d|405[01])$")
# from this day Medicare pays most skin substitutes as supplies and takes neither JZ nor JW on them (its 2026 fee schedule rule, CMS-1832-F, and
# its questions and answers on the two modifiers)
SKIN_A_SUPPLY = "2026-01-01"
# the giving of a drug (an injection, an infusion, a lesion injected): the drug itself is a code of its own
INJECTION = re.compile(r"^(963[67]\d|964[0-4]\d|1190[01]|2055[0-3]|206[01]\d|9047[1-4])$")
# an add-on (global days ZZZ) with no main code in codes.ADD_ON_PRIMARIES, and the codes of its own family it is done with
GOES_WITH = {"77439": frozenset({"77436", "77437", "77438"})}
# an unlisted drug left unpaid with no word of what is missing: nothing allowed, or counted in another service
DRUG_UNNAMED = frozenset({"45", "97", "234", "236"})
PROBLEM_VISIT = re.compile(r"^(9920[2-5]|9921[1-5])$")
# refusals over the clinician's or the practice's enrollment with the payer: nothing on the claim itself is wrong
ENROLLMENT_CARCS = frozenset({"B7", "208", "185"})
# ... those that say so whatever reason they stand beside: not eligible that day, not in the program, not linked to the group
NOT_LINKED_REMARKS = frozenset({"N570", "N767", "N198"})
# the price agreed with the clinician has ended or is not on the payer's file: the clinician is enrolled, the rate is what is missing
UNLOADED_CARC = "147"
ENROLLMENT_REMARKS = frozenset({"N570", "N767", "N198", "N255", "N288"})
PATHOLOGY = re.compile(r"^88[1-3]\d\d$")
MOHS = re.compile(r"^1731[1-5]$")
MOHS_STAGES = frozenset({"17312", "17314"})     # each unit: one more stage of the same tumor
BIOPSY_ADD_ONS = frozenset({"11103", "11105", "11107"})        # each unit: one more biopsy after the day's first
BIOPSY = re.compile(r"^(1110[2-7]|69100|69105|67810|40490|40808|41100|30100|54100|56605)$")
OFFICE_VISIT = re.compile(r"^992(0[2-5]|1[1-5])$")
# modifiers that speak of a surgery's follow-up period (a step planned at it, an unplanned return for it, another problem inside it), and the
# services no such period ever covers, with what each is
AFTER_SURGERY = frozenset({"58", "78", "79"})
NO_PERIOD = ((re.compile(r"^8\d{4}$"), "a pathology or laboratory service"), (re.compile(r"^(7\d{4}|G60\d\d)$"), "an x-ray or radiation service"),
             (re.compile(r"^[AJQ]\d{4}$"), "a drug or a supply"), (re.compile(r"^9637[2-5]$"), "the giving of a drug"),
             (re.compile(r"^939\d\d$"), "a study of the blood vessels"))
REPAIRS = re.compile(r"^(12[0-1]\d\d|13[01]\d\d|14\d\d\d|15[0-7]\d\d)$")


# what many participation agreements give a corrected claim, from the day of service, where the payer's own number is not on file
# (the UnitedHealthcare guide's example: codes.CORRECTED_RULES 'agreement')
USUAL_LIMIT_DAYS = 90
# the answers whose work is not the refusing payer's to date: a new claim to Medicare, or the claim of another plan
OTHER_CLOCK = frozenset({"returned", "wrong_payer", "no_coverage", "not_member", "hospice", "cancelled", "anew"})
# the kinds a corrected claim fixes: past that claim's limit, or past the window to appeal, their later request has words of
# its own already (appeals.next_step: late_dispute, late_fix), with the change it asks for
CORRECTED_KINDS = frozenset({"diagnosis", "missing", "modifier", "units"})
# ... and those a call does not move: a claim Medicare returned is on file nowhere, another plan's claim is not this payer's to
# pay, and a document, a diagnosis or a member ID still has to be sent (points 4 and 9 of the read of 24 Dec 2026)
NOT_BY_PHONE = frozenset({"returned", "wrong_payer", "no_coverage", "not_member", "diagnosis", "document", "whole_back", "visit_auth", "cancelled"})
# the kinds surgery_days.py writes: a visit or a procedure refused as part of a surgery's payment
AROUND = frozenset({"visit", "period", "apart"})
# the refusals whose own reason leads though the payer had paid the service before it (kind): the step names that payment first
REFUSED_SINCE = frozenset({"visit_auth", "course", "enrollment", "this_service", "unloaded", "network"})


def _set(v: Any) -> set[str]:
    """The codes of a list kept as text: '57, 24' on an item, '["57", "24"]' on a remittance's line in the store."""
    return set(re.findall(r"[A-Z0-9]+", str(v or "").upper()))


def remarks(f: dict) -> set[str]:
    return _set(f.get("rarc"))


def _mods(f: dict) -> set[str]:
    return _set(f.get("modifiers"))


def _payer(f: dict) -> str:
    return str(S.payer_words(f))


def _poss(name: Any) -> str:
    return whose(name, "")


def _code(f: dict) -> str:
    return str(f.get("procedure_code") or "the service")


def _billed(f: dict) -> str:
    """The code as billed, with its modifiers: 88305-26, 99213-25."""
    mods = [m.strip() for m in str(f.get("modifiers") or "").split(",") if m.strip()]
    return "-".join([_code(f)] + ([",".join(mods)] if mods else []))


def _medicare(f: dict) -> bool:
    return f.get("payer_kind") == "medicare"


def _carc(f: dict) -> str:
    return str(f.get("carc") or "")


def _group(f: dict, fx: dict | None = None) -> str:
    """The group of the item's reason (CO: the practice's, PR: the patient's), by its own remittance line."""
    for x in S.own_rows(fx) if fx is not None else []:
        for g, c, _a in list(x.get("adj") or []) + list(x.get("cadj") or []):
            if c == _carc(f) and g:
                return str(g).upper()
    if f.get("signal") == "EMA_DENIED":
        # no remittance: the reason as EMA posted it, kept with each line of the item ('CO-97')
        said = {str(x[3]).split("-", 1)[0] for x in S._ev(f).get("lines") or [] if len(x) > 3 and re.match(rf"^[A-Z]{{2}}-{re.escape(_carc(f))}\b", str(x[3]))}
        said |= {str(z.get("grp") or "").upper() for z in ((fx or {}).get("ema") or {}).get("reasons") or [] if str(z.get("code") or "") == _carc(f)} - {""}
        # (nothing said there: the group the exports gave with the reason, ema_only.reading)
        return said.pop() if len(said) == 1 else "" if said else str(f.get("carc_group") or "").upper()
    return str(f.get("carc_group") or S._ev(f).get("carc_group") or "").upper()


def _named(f: dict, fx: dict | None, *codes: str) -> str:
    """The answer's own codes, in brackets after its plain words: '(CO-96 with N115 and N386)'."""
    g = _group(f, fx)
    top = f"{g}-{_carc(f)}" if g and _carc(f) else _carc(f)
    rest = [c for c in codes if c]
    words = " and ".join(rest) if len(rest) < 3 else ", ".join(rest[:-1]) + " and " + rest[-1]
    return f"({top} with {words})" if top and words else f"({top or words})" if top or words else ""


def _low(text: str) -> str:
    return text[:1].lower() + text[1:] if text[1:2].islower() else text


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _portal(f: dict) -> str:
    from .story import _mac_portal
    return _mac_portal(f)


def _claim_number(fx: dict | None) -> str:
    if fx is None:
        return ""
    from .story import _payer_claim_number
    return str(_payer_claim_number(fx) or "")


def _other_codes(f: dict, fx: dict | None) -> list[str]:
    """The other codes on the item's bill for its day, whoever answered them."""
    if fx is None:
        return [str(c) for c in S._ev(f).get("same_day_codes") or [] if c]
    from .story import _beside_codes
    return _beside_codes(f, fx)


# ----------------------------------------------------------------------------------------- words that fit the code (11, 3)
# the excisions of a growth under the skin or in the muscle of an arm, a hand, a hip, a leg or a foot: the code asks which side
LIMB_EXCISION = re.compile(r"^(2307[1356]|2407[1356]|2507[1356]|2611[1356]|2704[3578]|2732[78]|2733[79]|2761[89]|2763[24]|2803[9]|2804[135])$")
MODIFIER_WORDS = {"N822": "a modifier is missing", "N823": "a modifier is incomplete or not valid", "M78": "a modifier is missing or not valid",
                  "N519": "the modifiers on it do not go together", "N793": "it has to be billed with the right modifier"}


def lacks_jz(f: dict) -> bool:
    """A drug billed with neither JZ (nothing of a single-dose vial was thrown away) nor JW (the part that was)."""
    return bool(DRUG.match(_code(f))) and not NO_DRUG.match(_code(f)) and not _mods(f) & {"JZ", "JW"}


def keep_waste(det: Any) -> int:
    """After a run's rules: a refused line of a drug whose claim bills the part thrown away on a line of its own (JW) keeps that in its
    evidence ('waste_line'), so that its row and its page say the same: this line then carries the units given, with no JZ."""
    import json
    n = 0
    for f in det.findings.values():
        if f.get("category") not in ("denial", "bundling") or not f.get("line_key") or not DRUG.match(_code(f)) or "JW" in _mods(f):
            continue
        beside = any(x["line_key"] != f["line_key"] and x.get("procedure_code") == f.get("procedure_code")
                     and x.get("service_date") == f.get("service_date") and "JW" in (x.get("modifiers_list") or ())
                     for x in det.lines_by_claim.get(f.get("claim_key"), ()))
        ev = S._ev(f)
        if beside != bool(ev.get("waste_line")):
            f["evidence"] = json.dumps(dict({k: v for k, v in ev.items() if k != "waste_line"}, **({"waste_line": True} if beside else {})), default=str)
        n += beside
    return n


def _unsaid(f: dict, usual: str) -> str:
    return f"{_cap(_payer(f))} does not say which modifier. Compare the line with one of the same code it paid. The usual ones: {usual}."


def _drug_modifier(f: dict) -> tuple[str, list[str]]:
    """(the change, what to know about it) for a drug's line. Original Medicare wants one of the two on every drug from a single-dose vial or
    package: JZ where nothing was thrown away (since July 1, 2023), JW on a line of its own for the part that was. A vial used for several
    patients takes neither, another payer may ask for something else, and a skin substitute is a supply since 2026: there the step says to check."""
    from .codes import is_skin_substitute_product
    code, mods, payer = _code(f), _mods(f), _payer(f)
    on = f" (billed with {', '.join(sorted(mods))})" if mods else ""
    piece = is_skin_substitute_product(code)
    if piece and str(f.get("service_date") or "")[:10] >= SKIN_A_SUPPLY:
        return (f"add or correct the modifier on {code}{on}",
                [_unsaid(f, "JC for a skin substitute used as a graft, JD for one that was not. Since January 1, 2026 Medicare pays most of them as "
                            "supplies and takes neither JZ nor JW on those")])
    if S._ev(f).get("waste_line") and "JW" not in mods:
        # the claim bills the part thrown away already: this line is the units given, and says nothing of waste
        why = f"the claim bills the part thrown away on its own line, {code}-JW, so this one, for the units given, carries neither JZ nor JW"
        if "JZ" in mods:
            return (f"take JZ off {code}: {why}", ["JZ says that nothing was thrown away, and JW that something was: a claim cannot say both. The "
                                                    "note has to show both amounts."])
        return (f"check the modifier on {code}: {why}",
                [_unsaid(f, "JA for a drug given into a vein, JB under the skin, where the payer asks how it was given")])
    if not lacks_jz(f):
        return (f"add or correct the modifier on {code}{on}",
                [_unsaid(f, "JZ where nothing of a single-dose vial was thrown away; JW on the line of the part that was, never both on one line; JA "
                            "for a drug given into a vein, JB under the skin, where the payer asks how it was given")])
    whole = "all of the piece was used" if piece else "the drug came from a single-dose vial"
    check = "compare the line with one of the same code it paid, or ask it, before the claim goes again."
    know = [("" if piece else "A prefilled syringe or a single-use package counts as a single-dose vial. ")
            + "With a JW line, the first line carries only the units given, with no JZ, and the note has to show both amounts."
            + ("" if piece else " A vial used for several patients takes neither JZ nor JW"
               + (f": then {payer} misses another modifier, so {check}" if _medicare(f) else "."))]
    if not _medicare(f):
        know.append(f"Medicare asks for JZ or JW on these drugs. Another plan may ask for something else, and {payer} does not say which one it wants: {check}")
    return f"add JZ to {code} if {whole} and none of it was thrown away, or bill the part thrown away on a line of its own as {code}-JW", know


def _named_by_item(f: dict) -> tuple[str, list[str]] | None:
    """(the change, what to know about it) where the item's own facts name the modifier, whatever the payer's remark says: a cut a modifier
    undoes, two lines of one code on a claim, the patient's other surgeries, the one a paid line of the claim carries, and 25 in place of 57
    beside small procedures only. story._corrected_change has the same reading of them. None where they name none."""
    from . import appeals, followup, part_cut, twin_lines
    off = wrong_period(f)
    if off:
        m, what = off
        rest = sorted(_mods(f) - {m})
        know = [f"Leave {' and '.join(rest)} as {'it is' if len(rest) == 1 else 'they are'}."] if rest else []
        if lacks_jz(f):
            change, more = _drug_modifier(f)
            know += [f"The line also went out with neither JZ nor JW: {change}.", *more]
        return f"take modifier {m} off {_code(f)} ({m} is for a procedure in a surgery's follow-up period, and {what} is never in one)", know
    own = (part_cut.fix_words(f) or (twin_lines.fix_words(f) if twin_lines.of(f) else "") or followup.visit_fix(f)
           or (f"add {followup.sister_words(f)}" if followup.sister(f) else ""))
    if own:
        return _low(own), []
    code, payer, named = _code(f), _payer(f), appeals.named_change(f) or {}
    if named.get("replaces") == "57":
        return (f"change modifier 57 to 25 on {code} when the note shows a separate evaluation: the same-day procedures "
                f"({', '.join(named['same'])}) have a 0- or 10-day global period, so 57 does not apply", [])
    if named.get("twin"):
        return (f"add modifier 79 to {code}, as {named['twin']}-79 on the same claim, which {payer} paid, if the note shows it was unrelated to the "
                "earlier surgery", [f"{appeals.OTHER_GLOBAL_NEXT} Part of that surgery's own care: let it go."])
    paid = S.paid_as_billed(f)
    if paid:
        return (f"check the modifier on {code} against the note, and change it only if it was wrong",
                [f"{_cap(payer)} paid {paid['n']} other line{'s' if paid['n'] != 1 else ''} refused this way as they were billed, the modifiers unchanged: "
                 "the claim may have been right as it went out."])
    return None


def likely_modifier(f: dict, fx: dict | None) -> tuple[str, list[str]]:
    """(the change, what to know about it) for a line refused for a missing or wrong modifier: the likely modifier named where
    the item's own facts or the code itself say it (25 in place of 57 beside small procedures, JZ or JW on a drug, Q7 to Q9 on foot
    care, 25 on a visit beside a procedure, 59 or XS on a procedure beside another), and where they do not, the ones such a code takes
    and when."""
    from . import surgery_days
    from .codes import EM_CODES, GLOBAL_DAYS
    code, mods = _code(f), _mods(f)
    beside = [c for c in _other_codes(f, fx) if c in GLOBAL_DAYS and c not in EM_CODES]
    named = _named_by_item(f)
    if named:
        return named
    called = surgery_days.modifier_for(f, fx)
    if called:
        # the day's own surgeries and the earlier ones whose follow-up period covers it, on this bill or another one
        return called["change"], [called["else"]]
    if DRUG.match(code) and not NO_DRUG.match(code):
        return _drug_modifier(f)
    if REPAIRS.match(code) and "79" in mods and f.get("signal") == "DENIED_CODING":
        return (f"check modifier 79 on {code}: a repair or closure of the same wound in the post-op period takes 58, an unrelated one keeps 79",
                ["A complication of the same surgery is in its payment: let it go."])
    if LIMB_EXCISION.match(code) and not mods & {"LT", "RT", "50"}:
        # (the read of 24 Dec 2026: 59 was asked for on three excisions that went out with no side)
        return (f"add RT or LT to {code}, for the side the note records",
                [f"Every line of {code} on the claim needs its own side. The same code twice that day: 59 or XS too, on the second line, for its separate "
                 "site. Send all the claim's lines on the one claim."])
    if FOOT_CARE.match(code) and not mods & {"Q7", "Q8", "Q9"}:
        return (f"add Q7, Q8 or Q9 to {code}, for the findings on the feet the note records",
                ["Q7 is one major finding (an amputation), Q8 two of the next class (no pulse, skin changes), Q9 one of those and two lesser ones; the "
                 "disease that makes foot care risky goes on the line as its diagnosis."])
    if code in EM_CODES and beside and not mods & {"24", "25", "57"}:
        major = [c for c in beside if GLOBAL_DAYS.get(c) == 90]
        return ((f"add 57 to {code} if the note shows the decision for the surgery ({', '.join(major)}) was made at this visit" if major else
                 f"add 25 to {code} if the note shows a problem of its own beside the day's {', '.join(beside)}"), [])
    if code in GLOBAL_DAYS and code not in EM_CODES and beside and not mods & (SEPARATE_MODIFIERS | {"79", "58", "78"}):
        return f"add 59 or XS to {code} if the note shows another lesion or site than the day's {', '.join(beside)}", []
    on = f" (billed with {', '.join(sorted(mods))})" if mods else ""
    usual = ("25 for a visit on the day of a procedure, 24 for another problem in a surgery's post-op period, 57 for the visit that decided a major "
             "surgery, 95 for a video visit" if code in EM_CODES else
             "26 for the reading alone, TC for the slide alone, 59 for a second specimen" if PATHOLOGY.match(code) else
             "59 or XS for another lesion or site the same day; 79 for a problem unrelated to an earlier surgery, 58 for a step planned at it; LT, RT or the "
             "finger or toe where the code asks for a side")
    return f"{CHECK_THE_MODIFIER}{code}{on}", [_unsaid(f, usual)]


CHECK_THE_MODIFIER = "add or correct the modifier on "       # (likely_modifier: nothing on file says which one the payer misses)


def times_refused(f: dict, fx: dict | None) -> int:
    """How many times the item's payer gave this very refusal of the service, with the modifiers the item's line carries."""
    if fx is None:
        return 1
    from .settled import same_company
    keys, mods = set(S._service_keys(f)), _mods(f)
    same = [x for x in fx["r835"]["rows"] if x.get("status") != "22" and (x.get("svc"), x.get("code")) in keys and not (x.get("paid") or 0)
            and same_company(S.row_group(x)[0], f.get("payer_group")) and any(str(c) == _carc(f) for _g, c, _a in x.get("adj") or [])
            and {*(x.get("rmk") or []), *(x.get("crmk") or [])} >= remarks(f) and _set(x.get("modifiers")) == mods]
    return max(1, len({(x.get("date"), x.get("claim_key")) for x in same}))


def wants_its_own(f: dict) -> bool:
    """A code that takes a modifier of its own and went out without it: JZ or JW on a drug, the side of an arm's or a leg's excision, Q7 to Q9
    on foot care. Where the payer says one is missing, it is that one, before 59 or XS for a separate service."""
    code, mods = _code(f), _mods(f)
    return lacks_jz(f) or bool(LIMB_EXCISION.match(code) and not mods & {"LT", "RT", "50"} or FOOT_CARE.match(code) and not mods & {"Q7", "Q8", "Q9"})


def wrong_period(f: dict) -> tuple[str, str] | None:
    """(58, 78 or 79, what the service is) where the payer says that the line's code or its modifier is wrong, and the line carries a modifier of
    a surgery's follow-up period on a service no such period covers: it has to come off. Medicare returned every slide, injection, planning
    code, vessel study and drug billed with 79, some of them four times, and paid the same line once it went without (the read of 29 Dec 2026)."""
    if _carc(f) != "4" and not remarks(f) & {*MODIFIER_WORDS, NOT_VALID_CODE}:
        return None
    on, what = sorted(_mods(f) & AFTER_SURGERY), next((w for at, w in NO_PERIOD if at.match(_code(f))), None)
    return (on[0], what) if on and what else None


NOT_VALID_CODE = "M20"          # (the code is missing, incomplete or not valid: a modifier that does not go with it says so too)


def names_a_modifier(f: dict) -> bool:
    """The payer's answer says a modifier is missing or wrong: by a remark of MODIFIER_WORDS, by reason 4 (the code does not go with the
    modifier) on a drug that carries neither JZ nor JW, or by either on a line whose modifier can never go with its code (wrong_period)."""
    return bool(remarks(f) & set(MODIFIER_WORDS)) or _carc(f) == "4" and lacks_jz(f) or wrong_period(f) is not None


def _modifier_asked(f: dict, fx: dict | None) -> dict | None:
    """The modifier the payer says is missing or wrong, as asked() gives what the other remarks ask for; None where it says nothing of one."""
    if not names_a_modifier(f):
        return None
    got = sorted(remarks(f) & set(MODIFIER_WORDS))
    change, know = likely_modifier(f, fx)
    grp = _group(f, fx)
    if not got and _carc(f) != "4":
        return {"key": "modifier", "codes": [NOT_VALID_CODE], "fix": change, "know": know,
                "says": "the procedure code is missing, incomplete or not valid for that day"}
    return {"key": "modifier", "codes": got or [f"{grp}-4" if grp else "4"], "fix": change, "know": know,
            "says": " and ".join(MODIFIER_WORDS[c] for c in got) or "the modifier does not go with the code"}


def biopsy_proof(f: dict, fx: dict | None, more: str = "") -> tuple[list[str], str]:
    """(the papers, the argument) for a biopsy counted in another service of the day: every lesion by its site, the specimen the pathology
    report gives for it, and what the payer did pay that day (the read of 24 Dec 2026: the step asked for an edit table only)."""
    from .codes import GLOBAL_DAYS
    from .settled import same_company
    code, svc = _code(f), str(f.get("service_date") or "")[:10]
    had = (fx or {}).get("r835") or {}
    paid = sorted({str(x["code"]) for x in S.standing_rows([*(had.get("rows") or []), *(had.get("day_rows") or [])]) if x.get("code") and x["code"] != code
                   and str(x.get("svc") or "")[:10] == svc and (x.get("paid") or 0) > 0 and GLOBAL_DAYS.get(str(x["code"])) in (0, 10, 90)
                   and same_company(S.row_group(x)[0], f.get("payer_group"))})
    beside = (f" {_cap(_payer(f))} paid {_listed(paid)} that day: the note has to show {code} at a site of its own, not where {' or '.join(paid)} was done." if paid else "")
    return ([f"the procedure note of {day(svc)}, with the site of each lesion marked", "the pathology report of that day: how many specimens it names, and the site of each",
             "the NCCI edit table excerpt for the code pair (no edit, or modifier indicator 1)"],
            f"{separate_words(f, fx)}.{beside} List each lesion with its site and its specimen, and ask for every biopsy line of the day in the same letter.{more} {same_words(f)}")


def same_words(f: dict) -> str:
    """When a line bundled into another is not paid on its own: what the record then shows."""
    return ("If the report names one specimen for both, let it go." if PATHOLOGY.match(_code(f)) else
            "If the note shows the same lesion, site and session, let it go.")


def separate_words(f: dict, fx: dict | None) -> str:
    """Why a line bundled into another is paid on its own, in words that fit its code: slides by specimen, Mohs stages and the
    repair after them only where the claim has Mohs, everything else by lesion, site or session (the read of 24 Dec 2026: Mohs
    and repair words stood on claims with neither)."""
    code = _code(f)
    beside = _other_codes(f, fx)
    if PATHOLOGY.match(code):
        return f"{code} is separately reportable: it is the reading of a specimen of its own, as the pathology report shows"
    words = f"{code} is separately reportable: a distinct lesion, site or session, as documented"
    if MOHS.match(code) or REPAIRS.match(code) and any(MOHS.match(c) for c in beside):
        words += ". Mohs stages and the same surgeon's repairs are separately reportable under CPT and NCCI"
    return words


# ------------------------------------------------------------------------------------------- what a remark asks for (3)
def _referrer_says(got: set[str]) -> str:
    who = "the referring provider's"
    if got == {"N285"}:
        return f"{who} name is missing or not valid"
    if got == {"N286"}:
        return f"{who} NPI (the 10-digit number) is missing or not valid"
    return f"{who} name and NPI are missing or not valid"


def _orderer_says(got: set[str]) -> str:
    return ("the ordering provider's name is missing or not valid" if got == {"N264"} else
            "the ordering provider's NPI (the 10-digit number) is missing or not valid" if got == {"N265"} else
            "the ordering provider's name and NPI are missing or not valid")


def _drug_says(got: set[str]) -> str:
    said = [w for c, w in (("M119", "the drug's NDC (the 11-digit number on the package)"), ("N816", "the unit of measure of the drug's NDC"),
                           ("N815", "the quantity of the drug's NDC"), ("M123", "the drug's name, strength or dose")) if c in got]
    return f"{' and '.join(said)} {'is' if len(said) == 1 else 'are'} missing or not valid"


# Each remark that says a claim went out without something, or with something wrong: the codes, what the payer says in plain
# words, and what to put right. `says` and `fix` take the codes of the group the item carries, the item and its facts. The
# meanings are the official remark code list's (codes.RARC); the order is the order a biller would fix them in
_ASKS: tuple[tuple[str, frozenset[str], Any, Any], ...] = (
    ("patient_id", frozenset({"N382"}), "the patient's ID number on the claim is missing or not valid",
     lambda f, got: f"put the patient's current {'Medicare ID' if _medicare(f) else 'member ID'} on the claim, from an eligibility check "
                    f"for {day(f.get('service_date'))}"),
    ("referrer", frozenset({"N285", "N286"}), _referrer_says,
     lambda f, got: "put the referring provider's full name and own NPI on the claim, spelled as "
                    + ("in Medicare's enrollment records" if _medicare(f) else f"{_payer(f)} has them")),
    ("orderer", frozenset({"N264", "N265"}), _orderer_says,
     lambda f, got: "put the ordering provider's full name and own NPI on the claim, spelled as "
                    + ("in Medicare's enrollment records" if _medicare(f) else f"{_payer(f)} has them")),
    ("other_referrer", frozenset({"N276"}), "the number the other insurer knows the referring provider by is missing or not valid",
     lambda f, got: "put the referring provider's NPI in the other insurer's part of the claim too"),
    ("insurance", frozenset({"N245", "MA92"}), "the details of the patient's other insurance are missing or not valid",
     lambda f, got: "put the other plan's name, its payer ID and the patient's member number on the claim, or take the other insurance "
                    "off it if an eligibility check shows none"),
    ("first_payer", EOB_RARCS, lambda got: (
        "the other insurer's answer (its EOB) is missing or cannot be read" if "MA04" not in got else
        "it does not know which insurer pays first or what it paid"),
     lambda f, got: f"send {eob_words(f, 'the first insurer')} with the claim"),
    ("drug", frozenset({"M119", "N816", "N815", "M123"}), _drug_says,
     lambda f, got: (f"put the drug's name, strength and dose on the line of {_code(f)}" if got == {"M123"} else
                     f"put the drug's NDC on the line of {_code(f)} (the 11 digits, the unit and the quantity given"
                     + ("; the drug's name, strength and dose too)" if "M123" in got else ")"))),
    ("clinician", frozenset({"N289", "N290"}), lambda got: (
        "the name of the clinician who did the service is missing or not valid" if got == {"N289"} else
        "the NPI of the clinician who did the service is missing or not valid"),
     lambda f, got: f"put the name and own NPI of the clinician who did {_code(f)} on the claim, as enrolled with {_payer(f)}"),
    ("clinician_taxonomy", frozenset({"N288"}), "the specialty code (taxonomy) of the clinician who did the service is missing or not valid",
     lambda f, got: f"put the clinician's taxonomy code on the claim, the one {_payer(f)} has on file"),
    ("practice_taxonomy", frozenset({"N255"}), "the practice's specialty code (taxonomy) is missing or not valid",
     lambda f, got: f"correct the billing provider's taxonomy on the claim of {_code(f)}, to the one {_payer(f)} has on file"),
    ("practice_address", frozenset({"N258"}), "the practice's address on the claim is missing or not valid",
     lambda f, got: f"put the practice's street address on the claim as {_payer(f)} has it on file, not a PO box"),
    ("where", frozenset({"MA114"}), "where the service was done is missing or not valid",
     lambda f, got: f"put the name and street address of the place where {_code(f)} was done on the claim"
                    + (" (the laboratory, if the slide was made or read there)" if PATHOLOGY.match(_code(f)) else "")),
    ("place_code", frozenset({"M77"}), "the place of service code is missing or not valid",
     lambda f, got: f"fix the place of service on the claim of {_code(f)} (compare it with a claim of the same code this payer paid)"),
    ("laboratory", frozenset({"MA120"}), "the laboratory's CLIA certificate number is missing or not valid",
     lambda f, got: f"put the CLIA certificate number of the laboratory that did {_code(f)} on the claim"),
    ("other_code", frozenset({"M67"}), lambda got: "the code of a service that has to stand beside this one is missing or not valid",
     lambda f, got: (f"bill the drug that was given with {_code(f)}: its code (J or Q), the units, and its NDC (the 11 digits, the unit and the quantity)"
                     if INJECTION.match(_code(f)) else f"bill the code {_code(f)} goes with on the same claim (the note says which service it was)")),
    ("code", frozenset({"M20", "M51", "N56"}), lambda got: (
        "the procedure code does not fit the service, or is not valid for that day" if got == {"N56"} else
        "the procedure code is missing, incomplete or not valid for that day"),
     lambda f, got: f"check how {_code(f)} was entered against the note and the code list for {day(f.get('service_date'))}, and bill the code "
                    "that is valid that day"),
    ("category", frozenset({"N180"}), "the service does not meet the rules of the code it was billed under",
     lambda f, got: f"compare the note with what {_code(f)} stands for, and bill the code that fits what was done"),
    ("units", frozenset({"M53"}), "the number of units is missing or not valid",
     lambda f, got: f"put the number of units the note shows for {_code(f)} on the claim"),
    ("most_units", frozenset({"N362"}), "the number of units is more than it accepts for one day",
     lambda f, got: f"check the units of {_code(f)} against the note and put the right number on the claim"),
    ("patient_answers", S.PATIENT_ANSWER_RARCS, lambda got: (
        "the patient has to update their insurance details with the plan first" if got == {"N197"} else
        "it still needs the form that shows whether the patient is an eligible dependent" if got == {"N375"} else
        "it asked the patient for information and is waiting for it"),
     lambda f, got: f"call the patient: {_payer(f)} will not pay until " + (
         "the member who holds the policy has shown that the patient is an eligible dependent" if got == {"N375"} else
         "they answer it (it is usually about other insurance)")),
)
# what a biller needs to know to put a thing right, a step of its own beside the instruction
_HOW = {"drug": "The unit is ML for a liquid, UN for a vial of powder and GR for a cream or ointment; the 11 digits are on the vial or the box (5-4-2, with "
                "a zero in front of a short part). Send it now as a corrected claim: a dispute does not add it.",
        "laboratory": "It has ten characters, with a D in the third place, and stands on the laboratory's CLIA certificate. The certificate has to be "
                      "in force on the day of service and cover that kind of test.",
        "referrer": "It has to be the person's own NPI (not a practice's), and Medicare or the plan has to know them as able to refer.",
        "orderer": "It has to be the person's own NPI (not a practice's), and Medicare or the plan has to know them as able to order."}


def eob_words(f: dict, whose: str = "the other insurer") -> str:
    """The EOB a payer asks for: the very answer, with its insurer and its day, where it is known which one it is (`_eob`: story._others_request),
    else in general words."""
    got = f.get("_eob") or {}
    if got.get("group") and got.get("date"):
        return f"{_poss(got['group'])} answer of {day(got['date'])} (its EOB" + (f": it paid nothing, {got['codes']}" if got.get("codes") else "") + ")"
    return f"{_poss(whose)} EOB for this service (what it allowed, paid and left)"


def asked(f: dict, fx: dict | None = None) -> list[dict]:
    """What the item's remarks ask for, each in plain words: [{'key', 'codes', 'says', 'fix'}], in the order of _ASKS. Empty
    where no remark names a thing (the drawer still shows the remark's own meaning)."""
    have = remarks(f)
    out = []
    for key, codes, says, fix in _ASKS:
        got = have & codes
        said = sorted(got)
        if key == "patient_answers" and not got and _carc(f) == WAITS_FOR_PATIENT:
            # (the reason itself says so, with or without a remark: 227)
            grp = _group(f, fx)                 # (the insurer files it under the practice's group as well)
            said = [f"{grp}-{WAITS_FOR_PATIENT}" if grp else WAITS_FOR_PATIENT]
        if said:
            out.append({"key": key, "codes": said, "says": says(got) if callable(says) else says, "fix": fix(f, got)})
    return out


def to_fix(f: dict, fx: dict | None = None) -> list[dict]:
    """Everything the payer's answer says is missing or wrong on the claim, in the order to put it right: the diagnosis, the modifier, then what
    the other remarks ask for, each as asked() gives it, with what there is to know about it ('know'). Every step that corrects a claim reads it
    here, so no remark drops out because another one stands beside it (25 Dec 2026: Medicare returned a drug for its missing modifier and its
    missing name, and the step said the name alone, so the same claim would have come back)."""
    out, dx = [], diagnosis_remarks(f)
    if dx or _carc(f) == "11":
        grp = _group(f, fx)
        out.append({"key": "diagnosis", "codes": dx or [f"{grp}-11" if grp else "11"], "know": [],
                    "says": " and ".join(DIAGNOSIS_WORDS[c] for c in dx) or "the diagnosis does not go with the procedure",
                    "fix": f"correct the diagnosis for {_code(f)} from the visit note"})
    mod = _modifier_asked(f, fx)
    if mod:
        out.append(mod)
    for x in asked(f, fx):
        if mod and x["key"] == "code" and wrong_period(f):
            continue            # (the code was right, and not valid only with that modifier)
        if mod and x["codes"] == ["M123"]:
            # the drug's name is the second thing to look at: Medicare names it beside the modifier on lines whose name was there
            out.append(dict(x, know=[], fix="check the drug's name, strength and dose on that line too"))
        else:
            out.append(dict(x, know=[f"{_cap(x['fix'])}."] if x["key"] == "patient_answers" else [_HOW[x["key"]]] if x["key"] in _HOW else []))
    return out


BEFORE_SENDING = "Before anything goes out"          # (a step the lists give beside the first line: story.list_line)


def also_waits(f: dict) -> str:
    """What the patient has to do first, where the plan waits for their own answer as well as for a change to the claim: the claim sent again
    before they answer is refused again. '' where it waits for nothing of theirs, or for that alone (waits_for_patient)."""
    got = next((x for x in asked(f) if x["key"] == "patient_answers"), None)
    return f"{_cap(got['fix'])}." if got and not waits_for_patient(f) else ""


def sent_with_it_before(f: dict, fx: dict | None, items: list[dict] | None = None) -> bool:
    """Refused more than once for a missing modifier with one on it each time, and the payer names no other: sent the same way again, it is refused
    again. Its page disputes it as billed, and the packet's words for a corrected claim say when one is right."""
    items = to_fix(f, fx) if items is None else items
    return bool(times_refused(f, fx) > 1 and _mods(f) and _change(items).startswith(CHECK_THE_MODIFIER))


def _change(items: list[dict]) -> str:
    """The changes themselves, in the order to make them. (What only the patient can answer changes nothing on the claim.)"""
    return "; ".join(x["fix"] for x in items if x["key"] != "patient_answers")


def _all_said(items: list[dict]) -> str:
    return "; ".join(f"{x['says']} ({', '.join(x['codes'])})" for x in items)


def _coded(items: list[dict]) -> bool:
    """A coder reads the note for the change: a diagnosis or a modifier."""
    return any(x["key"] in ("diagnosis", "modifier") for x in items)


def _note_for(f: dict, items: list[dict]) -> list[str]:
    """The note a modifier is read from, with what a drug's note has to show."""
    if not any(x["key"] == "modifier" for x in items):
        return []
    return [f"the note of {day(f.get('service_date'))}"
            + (", with how much of the drug was given and how much was thrown away" if DRUG.match(_code(f)) and not NO_DRUG.match(_code(f)) else "")]


def change_words(f: dict, fx: dict | None = None) -> str:
    """What to change on the claim, where its remarks name it, else '': for the packet, and for a dispute that asks for the change."""
    return _change(to_fix(f, fx))


def waits_for_patient(f: dict) -> bool:
    """The payer waits for the patient's own answer, and nothing is asked for but the other insurance they are asked about, or its EOB
    (the comparison of 24 Dec 2026: MA92 beside N179 and N197 read as "put the other plan on the claim", which only the patient knows)."""
    return "patient_answers" in (keys := {x["key"] for x in asked(f)}) and keys <= {"patient_answers", "insurance", "first_payer"} \
        and not names_a_modifier(f)


def fix_words(f: dict, fx: dict | None = None) -> str | None:
    """The change the remarks ask for, as an instruction with what the payer said: 'Put the referring provider's full name
    and own NPI on the claim ...: Medicare KY says the referring provider's name is missing or not valid (N285)'."""
    got = to_fix(f, fx)
    return f"{_cap('; '.join(x['fix'] for x in got))}: {_payer(f)} says {_all_said(got)}" if got else None


# words that already have a biller put a modifier on the line or change the one it has
_MODIFIER_TOLD = re.compile(r"\bmodifiers? (?:\d\d|[A-Z][A-Z0-9])\b|\b(?:[Aa]dd(?:s|ing)?|[Cc]orrect|[Cc]hang(?:e|ing)|[Aa]ppend|[Rr]eplace)\b[^.;:]{0,40}\bmodifier"
                            r"|\b[Aa]dd (?:RT|LT|JZ|Q7|\d\d)\b")


def modifier_too(f: dict, fx: dict | None, said: str) -> str | None:
    """The modifier the payer names beside another reason (a service refused as given too often, not covered, not authorized), where the words
    said of the item have nobody look at one: what it says and the likely change, for its page and its row alike. None where they do."""
    if not remarks(f) & set(MODIFIER_WORDS) or S.paid_as_billed(f):
        return None                     # (a line the payer pays as it was billed is disputed as billed: no modifier of it changes)
    if _mods(f) & SEPARATE_MODIFIERS:
        said = said.replace("add 59 or XS", "")         # (a label's words for a line that went out without one)
    if _MODIFIER_TOLD.search(said):
        return None
    x = _modifier_asked(f, fx)
    return f"{_cap(_payer(f))} also says {_all_said([x])}. {BEFORE_SENDING}, {x['fix']}."


# ----------------------------------------------------------------------------------- how a correction goes, and until when
def corrected_limit(f: dict, today: str | None = None) -> dict:
    """The payer's own limit for a corrected claim: {'state', 'date', 'basis'}. state: 'open' (its rule is on file and the day
    is ahead), 'about' (ahead, by a rule RemitWatch could not confirm), 'common' (ahead, by a common number: the agreement's own is not on file),
    'passed', 'common_passed' (the common number passed: the agreement may give more), 'unknown' (only the participation
    agreement says), 'none' (Original Medicare takes no corrected claims). A dispute's day is never this limit (the read of 24
    Dec 2026: a two-year dispute window printed as the last day for a corrected claim)."""
    from . import codes
    t = S._today(today)
    if _medicare(f):
        return {"state": "none", "date": None, "basis": None}
    sig = "DENIED_MISSING_INFO" if diagnosis_remarks(f) else f.get("signal")
    rule = codes.corrected_rule(f.get("payer_group"), f.get("payer_kind"), f.get("rarc"), sig, _carc(f), **codes.rule_facts(f))
    if not rule:
        return {"state": "unknown", "date": None, "basis": None}
    last = S._later(*codes.corrected_window(rule, f.get("service_date"), f.get("payment_date")))
    if not last:
        return {"state": "unknown", "date": None, "basis": rule.get("label")}
    ahead = str(last)[:10] >= t
    state = (("common" if ahead else "common_passed") if rule.get("agreement") else
             ("open" if rule.get("verified") else "about") if ahead else "passed")
    return {"state": state, "date": str(last)[:10], "basis": rule.get("label")}


def _windows(f: dict, fx: dict | None) -> dict[str, str]:
    """The last day of each request the item can still take: {'appeal', 'reopening', 'corrected'} by date. A whole claim read as
    its main line (ema_only) keeps its own windows: `_item`."""
    out: dict[str, str] = {}
    for w in S.windows(f.get("_item") or f, fx=fx):
        d = str(w.get("date") or "")[:10]
        if d and d > out.get(w["process"], ""):
            out[w["process"]] = d
    return out


def dispute_day(f: dict, fx: dict | None, today: str | None = None) -> str | None:
    """The day to ask the payer to look at its answer again by (an appeal, Medicare's redetermination), while it is ahead: the
    item's own safe day where the item is dated by that request, else the last day of the payer's window for it. Past a window nobody
    confirmed, the day its item stays open until (usual_limit): the page says "now" in its place, for that day is no day of the payer's."""
    t = S._today(today)
    if S.no_appeal(f):
        return None                 # a payer that takes no appeal of an ordinary denial is never offered one (states.no_appeal_step)
    it = f.get("_item") or f
    own_day = str(S._deadline(it)[0] or "")[:10]
    if _plans_day(it):
        # (a claim another plan may have to get is dated by that plan's day: the refusal is disputed by the day of the payer that gave it)
        theirs = refusers_day(it)[0] or ""
        return theirs if theirs >= t else None
    # (a refusal known only from EMA is dated by the payer's dispute window whatever fixes it: ema_checks.denial_window)
    ema = f.get("_ema_only") or it.get("signal") == "EMA_DENIED"
    if (it.get("actionable") != "correct_and_resubmit" or ema) and own_day >= t:
        return own_day
    d = _windows(f, fx).get("appeal")
    # (the payer answered some days before EMA posted it: past the safe day, the payer's own last day counts that delay too, and so does the step)
    legal = str(it.get("legal_deadline") or "")[:10] if ema else ""
    if d and t <= legal < d:
        return legal
    if d and d >= t:
        return d
    usual = max((str(w.get("usual") or "") for w in S.windows(it, fx=fx) if w["process"] == "appeal"), default="")
    return usual if usual >= t else None


def new_claim_day(f: dict) -> str | None:
    """The last day a claim can reach Original Medicare: one calendar year from the service (42 CFR 424.44)."""
    from . import codes
    if not S._d(f.get("service_date")):
        return None
    rule = codes.corrected_rule("Medicare", "medicare", "MA130")
    return codes.corrected_window(rule, str(f.get("service_date"))[:10], None)[0]


NEW_CLAIM_YEAR = "Original Medicare takes a new claim for one year from the day of service (42 CFR 424.44)"


def _paid_since(f: dict, fx: dict | None) -> bool:
    """Whether the payer's remittances after the refusal pay the service, the practice or the patient (reason 100): a new claim would be a second one for
    it. On 2 Jan 2027 the page of a wart removal Medicare had paid to the patient asked for a new claim."""
    said = str(f.get("payment_date") or "")[:10]
    return any(x.get("line_key") and (x["date"] or "") > said and S._same_payer(S.row_group(x)[0], f.get("payer_group"))
               and ((x["paid"] or 0) > 0 or any(c == S.TO_PATIENT_CARC and a > 0 for _g, c, a in x["adj"]))
               for x in S.standing_rows(((fx or {}).get("r835") or {}).get("rows") or []))


def anew(f: dict, fx: dict | None, today: str | None = None) -> dict | None:
    """The new claim Original Medicare still takes for a service it refused, where the practice's record shows that it pays such claims (what_worked):
    {'until', 'way', 'tries', 'paid'}. A visit taken for a routine exam goes again at once, with the problem's diagnosis first; any other refusal once
    neither an appeal nor a reopening can go any more. None for every other item, and once the payer has paid the service, the practice or the patient."""
    if not _medicare(f) or f.get("category") not in ("denial", "bundling") or f.get("signal") in S.EMA_ONLY or _paid_since(f, fx):
        return None
    if not taken_as_routine(f):
        return what_worked.due(f, fx, today)
    got, until = what_worked.worked(f, what_worked.DIAGNOSES), new_claim_day(f)
    return {"until": until, "way": what_worked.DIAGNOSES, "tries": got[0], "paid": got[1]} if got and until and until >= S._today(today) else None


def _no_dispute(f: dict) -> str:
    """Why the payer cannot be asked to look at its answer again: it takes no appeal at all, or its window has closed."""
    return (f"{_payer(f)} takes no appeal of an ordinary claim denial" if S.no_appeal(f) else
            f"the window to {'ask for a redetermination' if _medicare(f) else 'dispute the denial'} has closed")


def dispute_words(f: dict) -> str:
    """What the payer calls the request to look at its answer again."""
    return "file a redetermination" if _medicare(f) else "dispute the denial"


def _ends_first(own_day: str, dis: str | None) -> bool:
    """The appeal behind a correction ends before the correction's own last day. Neither a reopening nor a corrected claim stops the appeal's
    clock, and Medicare's refusal to reopen cannot be appealed: one asked for after that day and refused leaves nothing."""
    return bool(dis and dis < own_day)


def correction(f: dict, fx: dict | None, today: str | None = None) -> dict:
    """How a correction goes to this payer: {'way', 'clause', 'steps', 'until'} and 'limit', the sentence of a corrected claim's
    limit alone where only the agreement gives it. The clause finishes 'Correct the diagnosis and ...'. Original Medicare takes no corrected claim: a claim it returned goes again as a new claim, any other error is a
    reopening. Every other payer: a corrected claim while its own limit is open; where that limit is not on file, the step says
    so and names the dispute as the other way; past it, the dispute carries the correction (point 6 of the read).
    'until' is the day to send it by: its own last day ('own_until'), or the appeal's behind it where that one ends first (the third comparison
    with the hand read, 25 Dec 2026: 72 pages gave a year for a reopening whose appeal ended in days or weeks)."""
    t = S._today(today)
    payer = _payer(f)
    dis = dispute_day(f, fx, t)
    if S.unprocessable(f) or (_medicare(f) and remarks(f) & NEW_CLAIM_ONLY):
        until = new_claim_day(f)
        return {"way": "new_claim", "until": until, "clause": "send it as a new claim" + (f" by {day(until)}" if until else ""), "steps": []}
    again = anew(f, fx, t)
    if again:
        reopen = S._add(f.get("payment_date"), S.REOPENING_DAYS)
        return {"way": "new_claim", "until": again["until"], "clause": f"send it again as a new claim by {day(again['until'])}",
                "steps": ["Send a new claim, not a corrected one: Medicare takes no corrected claims. Change nothing on it that the note does not support."]
                + ([f"It comes back as a duplicate (18): ask {payer} for a reopening to change the claim it has, on {_portal(f)} or by phone, until {day(reopen)}."]
                   if again["way"] == what_worked.DIAGNOSES and reopen and reopen >= t else ["It comes back as a duplicate (18): let it go with that reason."])}
    if _medicare(f):
        reopen = S._add(f.get("payment_date"), S.REOPENING_DAYS)
        if reopen and reopen >= t:
            first = _ends_first(reopen, dis)
            until = dis if first else reopen
            hurry = f" Do not wait: Medicare takes one until {day(reopen)}, but if it refuses, the appeal has to go in by {day(dis)}." if first else ""
            return {"way": "reopening", "until": until, "own_until": reopen, "hurry": hurry,
                    "clause": f"ask {payer} for a reopening to change it, by {day(until)}",
                    "steps": [f"Ask for the reopening on {_portal(f)} or by phone, and write its number in Mark sent (Medicare takes no corrected "
                              "claims)." + hurry]}
        return {"way": "dispute", "until": dis, "clause": "file a redetermination with the correction" + (f" by {day(dis)}" if dis else ""),
                "steps": []}
    lim = corrected_limit(f, t)
    num = _claim_number(fx)
    frequency = "Send it from EMA as a corrected claim: frequency 7, with " + (
        f"{_poss(payer)} claim number {num}" if num else f"{_poss(payer)} own claim number for the one it refused") + ", every other line unchanged."
    past = f"dispute the denial with the correction instead, by {day(dis)}" if dis else "nothing more can go"
    if lim["state"] in ("open", "about", "common"):
        about = {"open": f"{_poss(payer)} limit for it is {day(lim['date'])}.",
                 "about": f"{_poss(payer)} limit for it is about {day(lim['date'])} (not confirmed for this practice: the agreement decides).",
                 "common": f"Its limit is in the participation agreement and is not on file here; a common one, 90 days from the visit, is "
                           f"{day(lim['date'])}."}[lim["state"]]
        # a payer that takes no appeal of an ordinary denial (Kentucky Medicaid, 907 KAR 1:671): the corrected claim is the only way, and
        # the step says so with its rule
        none = str(S.no_appeal_step(f) or "").split("; ", 1)
        first = _ends_first(lim["date"], dis)
        return {"way": "corrected", "until": dis if first else lim["date"], "own_until": lim["date"], "clause": "send a corrected claim",
                "steps": [f"{frequency} {about}" + (f" Do not wait for it: if {payer} refuses, the dispute has to go in by {day(dis)}." if first else "")]
                + ([_cap(none[1]) + "."] if len(none) == 2 else [])}
    if lim["state"] in ("unknown", "common_passed"):
        # only the participation agreement gives the limit, and it is not on file: the usual 90 days says which request is the
        # likely one, and the step says how to check
        usual = lim["date"] or S._add(f.get("service_date"), USUAL_LIMIT_DAYS)
        where = f"{_poss(payer)} last day for a corrected claim is in the participation agreement and is not on file here"
        if usual and usual >= t:
            first = _ends_first(usual, dis)
            limit = f"{where}; the usual {USUAL_LIMIT_DAYS} days from the visit end on {day(usual)}. " + (
                f"Do not wait for it: if {payer} refuses, the dispute has to go in by {day(dis)}." if first else f"Past it: {past}.")
            return {"way": "corrected", "until": dis if first else usual, "own_until": usual, "clause": "send a corrected claim",
                    "steps": [f"{frequency} {limit}"], "limit": _cap(limit)}
        # (what changes on the claim goes on a corrected claim; the dispute is for a payer that no longer takes one, and the day is
        # the dispute's: the comparison of 24 Dec 2026, four rows that said only "dispute the denial with it")
        return {"way": "check", "until": dis, "clause": (f"send a corrected claim, or dispute the denial with it by {day(dis)} if {payer} no longer takes one" if dis else
                                                         f"send a corrected claim if {_poss(payer)} agreement still allows one"),
                "steps": [f"Ask first whether {payer} still takes a corrected claim: {where}, and the usual {USUAL_LIMIT_DAYS} days from the visit "
                          f"ended on {day(usual)}. It does: {_low(frequency)}"
                          # (a corrected claim does not stop the dispute's clock: 25 Dec 2026, a page with seven days left offered it alone)
                          + (f" File the dispute by {day(dis)} all the same, unless the corrected claim is paid before then." if dis else "")]}
    return {"way": "dispute", "until": dis, "clause": (f"dispute the denial with it by {day(dis)}" if dis else "let it go: every window has closed"),
            "steps": [f"Do not send a corrected claim: {_poss(payer)} limit for one passed on {day(lim['date'])}."]}


# ------------------------------------------------------------------------------------------------------- the kinds of answer
def diagnosis_remarks(f: dict) -> list[str]:
    return sorted(remarks(f) & set(DIAGNOSIS_WORDS))


def coverage_policy(f: dict) -> list[str]:
    """A refusal the payer decided under a coverage policy: CO-96 (not covered) or CO-50 (not medically necessary) with the
    remark of a national (N386) or a local (N115) coverage policy. The plan covers the service; the diagnosis, the units or
    the record did not meet the policy. A diagnosis remark beside it decides first (diagnosis_remarks)."""
    return [c for c in ("N115", "N386") if c in remarks(f)] if _carc(f) in ("96", "50") else []


def taken_back(f: dict, fx: dict | None) -> dict | None:
    """The refusing payer paid this line, took the payment back and left it refused: {'paid', 'on', 'back_on', 'parts', 'since'},
    by its own remittances (each payment of the service a later reversal answered, or a later check kept back: _kept_out; none left
    standing), else None. 'paid' and 'on': the most one of its answers paid the line (a whole claim: all its lines together), with that
    answer's own day. 'as': the other name that remittance came under, None where it is the same; 'parts': it went back in more than one
    step, the payer paying less in between; 'since': the item's own answer came before the payment, so what the payer last said is the
    takeback's day (row 143). A payment the payer undid the day it made it was never one. The read of 24 Dec 2026: such a line said it
    'was paid before this denial, which may be a duplicate or a second payer's answer', or was argued as never paid."""
    if fx is None or not f.get("payment_date") or _answered_an_older_share(f):
        return None
    from .settled import same_company
    grp, answer = f.get("payer_group"), str(f.get("payment_date"))[:10]
    keys, part = set(S._service_keys(f)), {"26", "TC"}       # (a reading or a slide is no part of the full code's payment: whole_back)
    mine = [x for x in fx["r835"]["rows"] if x.get("line_key") and (x.get("svc"), x.get("code")) in keys and same_company(S.row_group(x)[0], grp)
            and _set(x.get("modifiers")) & part == _mods(f) & part]
    back = {x.get("line_key"): str(x.get("date") or "")[:10] for x in mine if x["status"] == "22"}
    got = sorted((x for x in mine if x["status"] != "22" and (x.get("paid") or 0) > 0), key=lambda x: str(x.get("date") or ""))
    # (and what came under another of its names: a payment this payer reversed itself was its own, whatever name the remittance carried. The
    # hand read of 29 Dec 2026: an administrator paid as Wausau, and took it back as UMR)
    aliased = [x for x in fx["r835"]["rows"] if x.get("line_key") and (x.get("svc"), x.get("code")) in keys and x["status"] != "22"
               and (x.get("paid") or 0) > 0 and x.get("reversed_by") in back and x not in mine]
    on_ = lambda x: str(x.get("date") or "")[:10]       # noqa: E731
    got = sorted((x for x in got + aliased if back.get(x.get("reversed_by") or "") != on_(x)), key=on_)
    left = [x for x in got if back.get(x.get("reversed_by") or "") is None]
    kept = _kept_out(f, left) if left else None
    if not got or left and not kept:
        return None                 # nothing paid, or a payment of its own still stands
    answers: dict = {}                  # what each of its answers paid: of the line, or of the whole claim's lines together
    for x in got:
        a = answers.setdefault(x.get("line_key" if f.get("line_key") else "claim_key"), {"paid": 0, "on": on_(x), "row": x})
        a["paid"] += int(x["paid"])
    most = max(answers.values(), key=lambda a: a["paid"])           # (the first of equal ones: one it only answered again with moved no money)
    for a in answers.values():
        if a["paid"] == most["paid"] and "" < (back.get(most["row"].get("reversed_by") or "") or str(most["row"].get("taken_on") or "")[:10]) < a["on"]:
            most = a                    # (and the next where the first had gone back before it came: that is the money taken last)
    gone = max([back[x["reversed_by"]] for x in got if x not in left] + ([kept] if kept else []))
    # what the payer said last of it: its newest refusal on or after the takeback, whose reason leads the step
    last = max((x for x in mine if x["status"] != "22" and not (x.get("paid") or 0) and str(x.get("date") or "")[:10] >= gone),
               key=lambda x: (str(x.get("date") or ""), x.get("line_key") or ""), default=None)
    said = None
    if last is not None and not any(c == _carc(f) for _g, c, _a in last.get("adj") or []):
        from .detect import IGNORE_CARCS
        adj = [z for z in last.get("adj") or [] if z[1] and (z[0] != "PR" or z[1] not in S.PATIENT_SHARE)]
        top = max([z for z in adj if z[1] not in IGNORE_CARCS] or adj, key=lambda z: abs(z[2] or 0), default=None)
        if top:
            said = {"grp": top[0], "carc": top[1], "rarc": sorted(last.get("rmk") or []), "on": str(last["date"])[:10]}
    return {"paid": most["paid"], "on": most["on"], "back_on": gone, "parts": any(a["paid"] < most["paid"] and a["on"] > most["on"] for a in answers.values()),
            "since": gone > answer, "said": said, "kept": bool(kept), "as": S.row_group(most["row"])[0] if most["row"] in aliased else None,
            "received": min((str(x["received"])[:10] for x in got if x.get("received")), default=None)}


def _answered_an_older_share(f: dict) -> bool:
    """Whether what the payer took back was its part of an older answer of the payer before it, which has answered again since and left another share (evidence
    'second_share'): that takeback was right, and this refusal is of the newer share (1 Jan 2027: a page told the biller to dispute it)."""
    sh = S._ev(f.get("_item") or f).get("second_share")
    told = sh.get("answered_before") if isinstance(sh, dict) else None
    return bool(told and told.get("back") and str(sh.get("first_paid_on") or "")[:10] > str(told.get("on") or "")[:10]
                and abs(int(told.get("paid") or 0) + int(told.get("patient") or 0) - int(sh.get("share_cents") or 0)) > 100)


def claim_taken_back(f: dict, fx: dict | None) -> dict | None:
    """The payment taken back of a whole claim, read here as its main line `f`: {'codes', 'paid'}, every service of it the payer paid and took back on
    the main line's own two days. None for the refusal of one line, or where only the main line had been paid.
    The page said "it paid 99203 $69" of a claim whose biopsy had been paid and taken back with it (the reading of 31 Dec 2026)."""
    from . import ema_only
    item, tb = f.get("_item") or f, taken_back(f, fx)
    if not tb or item.get("signal") != ema_only.WHOLE:
        return None
    paid: dict[str, int] = {}
    got = ema_only.refused_lines(item, fx)
    for x in got:
        one = taken_back(ema_only._as_line(item, x, [y for y in got if y is not x]), fx)
        if one and (one["on"], one["back_on"]) == (tb["on"], tb["back_on"]):
            paid.setdefault(x["code"], one["paid"])         # (a code billed on two lines of the claim is counted once: taken_back reads the code of the day)
    return {"codes": list(paid), "paid": sum(paid.values())} if len(paid) > 1 else None


def _kept_out(f: dict, left: list[dict]) -> str | None:
    """The day a later check kept back every payment no reversal answered (the last of them): a provider-level adjustment that names the claim, as
    the run found it on this item (evidence 'taken_back_lines', or 'taken_back' for the one payment) or its ledger on the payment itself, for all of
    it. The third comparison with the hand read (25 Dec 2026): four pages argued such a line as never paid. None where any of it may still stand."""
    gone = S.recouped(f, left)
    if len(gone) == len(left) and all(x.get("taken_on") for x in gone):
        return max(str(x["taken_on"])[:10] for x in gone)       # (a service billed on two lines is paid, and taken back, twice)
    tb = S._ev(f).get("taken_back")
    if not isinstance(tb, dict) or len(left) != 1:
        return None
    paid, x = tb.get("paid") or {}, left[0]
    same = str(paid.get("date") or "")[:10] == str(x.get("date") or "")[:10] and int(paid.get("cents") or 0) == int(x["paid"])
    return str(tb.get("date") or "")[:10] or None if same and int(tb.get("cents") or 0) >= int(x["paid"]) else None


# what a reversal only repeats of the payment it takes back: its contract cut, a share, another payer's part
_OF_THE_PAYMENT = frozenset({"1", "2", "3", "23", "45", "94", "131", "144", "187", "237", "253"})
_DUPLICATE = frozenset({"18", "B13"})
_NOT_ELIGIBLE = frozenset({"N30"})


def copy_of_taken(f: dict, fx: dict | None) -> dict | None:
    """The payer refused the service as a duplicate though the payment it repeats is the one it took back, that day or before, and nothing it paid
    for the service stands: taken_back's facts and 'refused', the day of that refusal. None otherwise. (The hand read of 29 Dec 2026: two claims an
    insurer ran again, $83.36 and $98.00, whose pages said to find the claim the refusal repeats, or to match the takeback to a letter.)"""
    tb = taken_back(f, fx)
    if not tb:
        return None
    said = tb["said"] or {"carc": _carc(f), "on": str(f.get("payment_date"))[:10]}
    return dict(tb, refused=said["on"]) if said["carc"] in _DUPLICATE and tb["back_on"] <= said["on"] else None


def pay_it_again(f: dict, fx: dict | None, got: dict, until: str | None, post: str) -> dict:
    """The step of copy_of_taken: the payer is asked to pay the service again, with its own two remittances."""
    payer, code = _payer(f), _code(f)
    then = "" if got["refused"] == got["back_on"] else f" on {day(got['refused'])}"
    by = f" by {day(until)}" if until else ""
    return {"do": f"Ask {payer} to pay {code} again: on {day(got['back_on'])} it took back its {usd(got['paid'])} and{then} refused the service as a duplicate of "
                  "that same payment, so nothing it paid for it stands.",
            "line": "The payer took its payment back and refused the service as a duplicate of that same payment: ask it to pay it again.",
            "steps": [f"Call, or send a dispute{by}: name {_poss(payer)} remittance of {day(got['on'])} that paid the service, and the one of {day(got['refused'])} "
                      "that refuses it as a duplicate.",
                      "It pays again: post the payment, and the item closes.", "It says the takeback was right: ask why, and work that reason.", post],
            "needs": [f"{_poss(payer)} remittances of {day(got['on'])} and {day(got['refused'])}"], "who": "Biller", "until": until, "packet": False}


def takeback_reason(f: dict, fx: dict | None) -> dict | None:
    """Why the payer took the payment of a TAKEBACK item back, as the remittance that took it says itself: {'codes': '(CO-186 with N362)', 'words': what
    they mean, 'lapse': the patient was not eligible that day}. Read from the reversal, less what the payment had said already. None where it gives no
    reason; an entry on the check never gives one."""
    from .codes import CARC, RARC
    from .settled import same_company
    tb = S._ev(f).get("taken_back")
    if fx is None or f.get("signal") != "TAKEBACK" or not isinstance(tb, dict):
        return None
    keys, on = set(S._service_keys(f)), str(tb.get("date") or "")[:10]
    mine = [x for x in fx["r835"]["rows"] if x.get("line_key") and (x.get("svc"), x.get("code")) in keys
            and same_company(S.row_group(x)[0], f.get("payer_group"))]
    back = [x for x in mine if x["status"] == "22" and str(x.get("date") or "")[:10] == on]
    paid = [x for x in mine if x["status"] != "22" and (x.get("paid") or 0) > 0]
    had = {c for x in paid for _g, c, _a in x.get("adj") or []} | {r for x in paid for r in [*(x.get("rmk") or []), *(x.get("crmk") or [])]}
    why = sorted({(g, c) for x in back for g, c, a in x.get("adj") or [] if a and c in CARC and c not in _OF_THE_PAYMENT | had})
    rem = sorted({r for x in back for r in [*(x.get("rmk") or []), *(x.get("crmk") or [])]
                  if r not in had and RARC.get(r) and not RARC[r].startswith("Alert") and r != "N807"})
    if not why and not rem:
        return None
    first, then = " and ".join(f"{g}-{c}" for g, c in why), " and ".join(rem)
    words = [CARC[c] for _g, c in why] + [RARC[r] for r in rem]
    return {"codes": f"({first} with {then})" if first and then else f"({first or then})", "words": "; ".join(_low(w) for w in words),
            "lapse": bool(set(rem) & _NOT_ELIGIBLE or {c for _g, c in why} & S.COVERAGE_LAPSE_CODES)}


def takeback_why(f: dict, fx: dict | None) -> str | None:
    """That reason in a sentence of its own, for a step that leads with something else."""
    why = takeback_reason(f, fx)
    return f"Its remittance of {day(S._ev(f)['taken_back'].get('date'))} gives the reason {why['codes']}: {why['words']}." if why else None


def takeback_posted(f: dict, fx: dict | None) -> str | None:
    """The day EMA posted the takeback a TAKEBACK item is about: money going back on its own line of the service, on or after the day the payer took it,
    for as much as it took; or, for a part of a claim's money, what EMA posted from that check on any of the claim's services (fx ema.took). None
    where it is still to post."""
    ev = S._ev(f)
    tb = ev.get("taken_back")
    if fx is None or not isinstance(tb, dict):
        return None
    took, on = int(ev.get("taken_cents") or tb.get("cents") or 0), str(tb.get("date") or "")[:10]
    booked = fx["ema"].get("took")
    if booked and -sum(c for _code, c in booked["by"]) >= took > 0:
        return booked["posted"]
    gone = [p for p in fx["ema"]["pays"] if (p["cents"] or 0) < 0 and str(p.get("posted") or "")[:10] >= on]
    return max(str(p["posted"])[:10] for p in gone) if gone and -sum(p["cents"] for p in gone) >= took > 0 else None


def takeback_closed(f: dict, fx: dict | None, posted: str | None) -> str:
    """Why EMA's line shows nothing open though nobody paid what the payer took back: what EMA took off the service the day it posted the takeback
    (`posted`: takeback_posted) or since. "" where the line has money open, or where that does not explain it. Whoever opens the claim in EMA sees a
    balance of $0 there, and would let the money go as settled."""
    tot = S._ema_line_totals(fx) if fx is not None and posted else None
    if not tot or not tot["n"] or tot["several"] or tot["balance"] > 0:
        return ""
    off = [(str(z["first"])[:10], f"{z['grp']}-{z['code']}" if z.get("grp") else str(z.get("code") or "an adjustment"), (z.get("contr") or 0) + (z.get("nonc") or 0))
           for z in fx["ema"]["reasons"] if str(z.get("first") or "")[:10] >= posted and (z.get("contr") or 0) + (z.get("nonc") or 0) > 0]
    ev = S._ev(f)
    if sum(c for _d, _w, c in off) + S.SLACK_CENTS < int(ev.get("taken_cents") or (ev.get("taken_back") or {}).get("cents") or 0) or not off:
        return ""
    said = _listed([f"{usd(c)} as {why}" + ("" if on == posted else f" on {day(on)}") for on, why, c in sorted(off)])
    return f", and its line shows nothing open only because EMA took off {said}: nobody paid it"


def takeback_step(f: dict, fx: dict | None, until: str | None, post: str, today: str | None = None) -> dict | None:
    """The step of a payment taken back where the payer's own remittance says why (takeback_reason) or refuses the service as a copy of that payment
    (copy_of_taken), or where the practice had cancelled the claim (_cancelled). None where nothing says why: that is then the first thing to find out."""
    if cancelled.of(f):
        said = _cancelled(f, fx, S._today(today))
        return dict(said, steps=[*said["steps"], post])
    copy = copy_of_taken(f, fx)
    if copy:
        return pay_it_again(f, fx, copy, until, post)
    why = takeback_reason(f, fx)
    if not why:
        return None
    payer, code, tb = _payer(f), _code(f), S._ev(f)["taken_back"]
    by, svc = f" by {day(until)}" if until else "", day(f.get("service_date"))
    cents, back = usd(tb.get("cents")), f"{_poss(payer)} takeback of {day(tb.get('date'))}"
    paid = (tb.get("paid") or {}).get("date")
    if why["lapse"]:
        return {"do": f"Check the patient's coverage on {svc}: {payer} took back the {cents} it had paid for {code} because the patient was not eligible that day "
                      f"{why['codes']}. If another plan covered the day, send it the claim now; if none did, bill the patient; if {payer} did cover it, dispute the "
                      f"takeback{by}.",
                "line": "The payer took the payment back because the patient was not eligible that day: find the plan that covered it.",
                "steps": [f"Look up the patient's eligibility for {svc} with {payer}, and ask the patient for every insurance card they had that day.",
                          f"Another plan covered the day: put it on the patient's account in EMA and send it the claim, with {back} as the reason it is late.",
                          f"{_cap(payer)} did cover the day: dispute the takeback{by} with the proof of coverage"
                          + (f" and its own payment of {day(paid)}." if paid else "."),
                          "No plan covered the day: the visit is the patient's to pay.", post],
                "needs": [f"{_poss(payer)} remittance of the takeback"], "who": "Biller", "until": until, "packet": False}
    return {"do": f"Fix what {payer} names, or dispute the takeback{by}: it took back the {cents} it had paid for {code}. Its remittance gives the reason "
                  f"{why['codes']}: {why['words']}.",
            "line": "The payer's remittance says why it took the payment back: fix what it names, or dispute the takeback.",
            "steps": [f"Read its remittance of {day(tb.get('date'))} beside the note, or call, to see what it found.",
                      f"It is right: send a corrected claim that puts it right, or let it go. It is wrong: dispute the takeback{by} with the note.", post],
            "needs": [f"{_poss(payer)} remittance of the takeback"], "who": "Billing lead", "until": until, "packet": False}


def takeback_basis(f: dict, fx: dict | None, lead: str) -> tuple[str, str] | None:
    """The state's sentence of such a takeback after `lead` ("Paid, then taken back by ..."), and how its title ends instead of ": find out why, ...".
    None where nothing says why."""
    if cancelled.of(f):
        return (f"{lead}: {cancelled.words(f)}, and nothing was billed in its place. Bill it again as a new claim, or let it go if it was cancelled on purpose",
                f": {cancelled.words(f)}, and nothing was billed in its place")
    if copy_of_taken(f, fx):
        return (f"{lead}, and it refused it as a duplicate of the payment it took back: nothing it paid stands, so ask it to pay the service again",
                " and refused as a duplicate of that payment")
    why = takeback_reason(f, fx)
    if not why:
        return None
    if why["lapse"]:
        return (f"{lead}: its remittance says the patient was not eligible that day {why['codes']}. Find the plan that covered the day, or dispute the takeback",
                f": the patient was not eligible that day {why['codes']}")
    return (f"{lead}: its remittance gives the reason {why['codes']}. Fix what it names, or dispute the takeback", f": its remittance gives the reason {why['codes']}")


def _back_said(tb: dict) -> str:
    return f"took the payment back in parts, the last of it on {day(tb['back_on'])}," if tb["parts"] else (
        f"took the payment back on {day(tb['back_on'])}")


def paid_when(tb: dict) -> str:
    """'$37.62 on Mar 3, 2026', with the name that remittance came under where it is not the one the refusal came under."""
    return f"{usd(tb['paid'])} on {day(tb['on'])}" + (f" under the name {tb['as']}" if tb.get("as") else "")


def _back_whole(tb: dict) -> str:
    """'took the payment back on Jun 30, 2026 and refused it'. A later check that kept it back gave no new answer: the refusal before the
    payment stands again."""
    return f"{_back_said(tb)} and {'left it refused' if tb.get('kept') else 'refused it'}"


def paid_first(f: dict, fx: dict | None) -> str | None:
    """The step of a refusal argued on other words (a visit beside a surgery) where the payer first paid it and took the payment back: its own
    payment is part of the argument, and the reason it changed its mind is asked for."""
    tb = taken_back(f, fx)
    if not tb:
        return None
    return (f"{_payer(f)} paid it {paid_when(tb)} and took the payment back on {day(tb['back_on'])}: ask why, and send its own "
            f"remittance of {day(tb['on'])} with the note.")


def back_words(f: dict, fx: dict | None) -> str | None:
    """'Medicare KY paid it on Mar 22, 2026, took the payment back on Jun 30, 2026 and refused it', for the state's reason."""
    tb = taken_back(f, fx) if kind(f, fx) == "taken_back" else None
    return f"{_payer(f)} paid it {paid_when(tb)}, {_back_whole(tb)}" if tb else None


def refusals(f: dict, fx: dict | None) -> list[str]:
    """The days the payer refused this service with the item's own reason, oldest first (its remittances on file)."""
    if fx is None:
        return []
    from .settled import same_company
    grp, carc = f.get("payer_group"), _carc(f)
    keys = set(S._service_keys(f))
    return sorted({str(x["date"])[:10] for x in fx["r835"]["rows"] if x.get("date") and x["status"] != "22" and (x.get("paid") or 0) <= 0
                   and (x.get("svc"), x.get("code")) in keys and same_company(S.row_group(x)[0], grp)
                   and any(c == carc for _g, c, _a in list(x.get("adj") or []) + list(x.get("cadj") or []))})


def sent_again(f: dict, fx: dict | None) -> dict | None:
    """The service went to the payer again and was refused the same way: {'times', 'days', 'sent'}, else None. Counted by the
    payer's own answers (two or more days with the item's reason), each to a claim it received anew: its received dates differ,
    or its claim numbers. 'sent': the days the 837 claim files show, where they are kept."""
    days = refusals(f, fx)
    if len(days) < 2 or fx is None:
        return None
    from .settled import same_company
    grp = f.get("payer_group")
    keys = set(S._service_keys(f))
    rows = [x for x in fx["r835"]["rows"] if str(x.get("date") or "")[:10] in days and x["status"] != "22"
            and (x.get("svc"), x.get("code")) in keys and same_company(S.row_group(x)[0], grp)]
    got = {str(x.get("received") or "")[:10] for x in rows if x.get("received")}
    ids = {str(x.get("pccn") or "") for x in rows if x.get("pccn")}
    if max(len(got), len(ids)) < 2:
        return None                 # one claim answered twice is the payer's own reprocessing, never the practice's resend
    from .detect import payer_company
    company = payer_company(grp)
    sent = sorted({s["date"] for s in fx.get("s837") or [] if s.get("freq") != "8" and s["date"] > days[0] and s["date"] <= days[-1]
                   and S._837_payer(s)[1] == company}) if company else []
    return {"times": len(days), "days": days, "sent": sent}


def _dates(days: list[str]) -> str:
    got = [day(d) for d in days]
    return got[0] if len(got) == 1 else ", ".join(got[:-1]) + " and " + got[-1]


def again_words(f: dict, fx: dict | None) -> str | None:
    """'Medicare KY refused it 3 times the same way (Mar 22, 2026, May 1, 2026 and Jun 9, 2026)', for a service sent again."""
    a = sent_again(f, fx)
    return f"{_payer(f)} has refused it {a['times']} times the same way ({_dates(a['days'])})" if a else None


def _answers_to(f: dict, fx: dict | None) -> list[dict]:
    """The remittance lines on which the item's payer answered this service, whichever claim it came on."""
    from .settled import same_company
    keys = set(S._service_keys(f))
    return [x for x in fx["r835"]["rows"] if x.get("date") and x["status"] != "22" and (x.get("svc"), x.get("code")) in keys
            and same_company(S.row_group(x)[0], f.get("payer_group"))] if fx else []


def answered_before(f: dict, fx: dict | None) -> bool:
    """The payer had answered this service before the answer the item stands on: it was sent again, disputed or run again, so what
    is still to do is what comes after the last answer (29 Dec 2026: "nobody worked this line" on a claim sent three times)."""
    own = str(f.get("payment_date") or "")[:10]
    return any(str(x["date"])[:10] < own for x in _answers_to(f, fx))


def refused_with(f: dict, fx: dict | None, mod: str) -> str | None:
    """The last day the payer refused this service, for the item's own reason, with the modifier `mod` on it: a corrected claim that
    puts it back asks for what was refused already (29 Dec 2026: two repairs billed with 79 first and with 58 since)."""
    return max((str(x["date"])[:10] for x in _answers_to(f, fx) if mod in _set(x.get("modifiers")) and not (x.get("paid") or 0)
                and any(str(c) == _carc(f) for _g, c, _a in [*(x.get("adj") or []), *(x.get("cadj") or [])])), default=None)


def first_answer(f: dict, fx: dict | None) -> str | None:
    """The day the refusing payer first answered this service, where every answer to it paid nothing and there are two or more."""
    if fx is None:
        return None
    rows = _answers_to(f, fx)
    seen = sorted({str(x["date"])[:10] for x in rows})
    return seen[0] if len(seen) > 1 and all((x.get("paid") or 0) <= 0 for x in rows) else None


def first_answer_window(f: dict, fx: dict | None, today: str) -> str | None:
    """A payer that counts its window from its original answer (UnitedHealthcare), on a service it has refused more than once and never
    paid: the day that window ends, where it is before the item's own; else None (the read of 24 Dec 2026)."""
    from .codes import appeal_rule, legal_deadline, rule_facts, window_end
    first, now = first_answer(f, fx), dispute_day(f, fx, today)
    if not first or not now:
        return None
    r = appeal_rule(f.get("payer_group"), f.get("payer_kind"), **rule_facts(f))
    if "original EOB" not in str(r.get("label") or ""):
        return None
    end = S._later(window_end(first, r), legal_deadline(first, r))
    return end if end and end < now else None


def _count_from_first(f: dict, fx: dict | None, end: str, today: str) -> str:
    who = f"{_cap(_payer(f))} counts its window to dispute from its original answer, of {day(first_answer(f, fx))}"
    return (f"{who}: the last day is {day(end)}, not a year from its newest answer." if end >= today else
            f"{who}, and that window ended on {day(end)}: send it now, and name its newest answer in the letter.")


def other_days(f: dict, fx: dict | None) -> dict:
    """What the refusing payer did with the same treatment on the patient's other days (surgery_days.gather_days; sister_days where the
    remittance names no member number)."""
    got = (fx or {}).get("days") or S._ev(f).get("other_days") or {}
    more = (fx or {}).get("sisters") or S._ev(f).get("sister_days") or {}
    if not more:
        return got
    # (the refused days and their lines go together: never the days of one reading beside the lines of the other)
    return {**more, **{k: v for k, v in got.items() if v}, **({"lines": got.get("lines") or []} if got.get("refused") else {})}


def sister_days(conn: Any, items: list[dict]) -> dict[str, dict]:
    """surgery_days.gather_days' answer for the items whose remittance names no member number (UnitedHealthcare's give the name alone):
    the patient's other days by EMA's own keyed person. And 'again': [[day, paid on]], the days it refused at first and paid once a
    replacement claim went out, which shows the way to ask (the read of 24 Dec 2026: a paid visit of the same course was not named)."""
    from . import surgery_days as D
    from .actions import owner_codes
    from .settled import same_company
    todo = {f["finding_id"]: f for f in items if f.get("claim_key") and D._wants_days(f)}
    if not todo or not all(S._table(conn, t) for t in ("claims", "lines", "transactions", "adjustments", "ema_lines")) or not (
            {"person", "claim_id", "link"} <= S._cols(conn, "ema_lines") and {"patient_id", "claim_frequency_code"} <= S._cols(conn, "claims")):
        return {}
    S._temp(conn, "sis_it", ["fid TEXT", "ck TEXT", "link INTEGER", "lo TEXT", "hi TEXT"],
            [(fid, f["claim_key"], lk, S._add(str(f["service_date"])[:10], -D.COURSE_DAYS), S._add(str(f["service_date"])[:10], D.COURSE_DAYS) + "~")
             for fid, f in todo.items() for lk in S._links_of(f, None)])
    live = "AND COALESCE(t.superseded, 0) = 0" if "superseded" in S._cols(conn, "transactions") else ""
    S._temp(conn, "sis_cl", ["fid TEXT", "pcn TEXT", "lo TEXT", "hi TEXT"], conn.execute(
        """SELECT DISTINCT i.fid, o.claim_id, i.lo, i.hi FROM temp.sis_it i JOIN claims c ON c.claim_key = i.ck JOIN ema_lines e ON e.link = i.link
           JOIN ema_lines o ON o.person = e.person WHERE COALESCE(TRIM(c.patient_id), '') = '' AND e.person IS NOT NULL AND o.claim_id IS NOT NULL
           AND o.svc BETWEEN i.lo AND i.hi""").fetchall())
    rows: dict[str, dict] = {}
    for fid, lk, status, payer, cfi, freq, on, code, svc, mods, paid, allowed in conn.execute(
            f"""SELECT s.fid, l.line_key, c.claim_status_code, c.payer_name, c.claim_filing_indicator, c.claim_frequency_code, t.payment_date, l.procedure_code,
                       l.service_date, l.modifiers, COALESCE(l.paid_cents, 0), COALESCE(l.allowed_cents, 0)
                FROM temp.sis_cl s JOIN claims c ON c.patient_control_number = s.pcn JOIN transactions t ON t.transaction_key = c.transaction_key
                JOIN lines l ON l.claim_key = c.claim_key WHERE l.service_date BETWEEN s.lo AND s.hi {live}""").fetchall():
        if same_company(S.row_group({"payer": payer, "cfi": cfi})[0], todo[fid].get("payer_group")):
            rows.setdefault(fid, {}).setdefault((str(svc)[:10], str(code or "").split(" ")[0].upper()), []).append(
                {"on": str(on or "")[:10], "back": status == "22", "lk": lk, "again": str(freq or "") == "7", "mods": _set(mods), "paid": paid, "allowed": allowed})
    S._drop(conn, "sis_it", "sis_cl")
    said: dict[str, set] = {}
    nothing = sorted({x["lk"] for by in rows.values() for xs in by.values() for x in xs if not x["back"] and x["paid"] <= 0 and x["allowed"] <= 0 and x["lk"]})
    S._temp(conn, "sis_lk", ["k TEXT"], [(k,) for k in nothing])
    for lk, c in conn.execute("SELECT a.line_key, a.reason_code FROM temp.sis_lk z JOIN adjustments a ON a.line_key = z.k").fetchall():
        said.setdefault(lk, set()).add(str(c or ""))
    S._drop(conn, "sis_lk")
    out, aside = {}, owner_codes(conn) if rows else frozenset()
    for fid, by in rows.items():
        f = todo[fid]
        code, day0, of = _code(f), str(f["service_date"])[:10], D.course(_code(f))
        paid, refused, kx, again = [], [], [], []
        for (d, c), xs in by.items():
            if (d, c) == (day0, code):
                continue
            far, last, money = abs(S._days(d, day0) or 0), max(xs, key=lambda x: (x["on"], not x["back"])), sum(x["paid"] for x in xs)
            if c == code and far <= D.NEAR_DAYS and money > 0:
                on = max(x["on"] for x in xs if x["paid"] > 0)
                paid.append((far, [d, sorted(set().union(*(x["mods"] for x in xs))), on]))
                first = min(x["on"] for x in xs)
                if any(x["again"] and x["paid"] > 0 for x in xs) and first < on and not any(x["paid"] > 0 for x in xs if x["on"] == first):
                    again.append((far, [d, on]))
            if of and D.course(c) == of and c not in aside and not last["back"] and money <= 0 and last["allowed"] <= 0 and _carc(f) in said.get(last["lk"], ()):
                refused.append((d, c, last["lk"]))
            if of == "radiation" and D.course(c) == of and any("KX" in x["mods"] for x in xs):
                kx.append((far, [d, c]))
        got = {"paid": [x for _n, x in sorted(paid)[:3]], **D.course_lines(refused), "kx": [x for _n, x in sorted(kx)[:2]],
               "again": [x for _n, x in sorted(again)[:3]]}
        if any(got.values()):
            out[fid] = got
    return out


def paid_again(f: dict, fx: dict | None) -> list[list[str]]:
    """The patient's other days the payer paid only once a replacement claim went out: [[day, paid on]], nearest first."""
    return other_days(f, fx).get("again") or []


def replaced_words(f: dict, fx: dict | None, cor: dict) -> str | None:
    """What those days say about the way to ask: a replacement claim got the same refusal paid."""
    got = paid_again(f, fx)
    if not got:
        return None
    those = "that day" if len(got) == 1 else "those days"
    return (f"{_cap(_payer(f))} refused {_code(f)} of {' and '.join(day(d) for d, _on in got)} for this patient at first and paid it on {day(got[0][1])}, after a "
            "replacement claim (frequency 7): " + (f"send this one the same way, and name {those}." if cor["way"] in ("corrected", "check") else
                                                    f"ask for the same here, and name {those}."))


def paid_day(f: dict, fx: dict | None) -> dict | None:
    """The nearest other day on which the refusing payer paid the same code for the same patient: {'svc', 'mods', 'on'}."""
    got = other_days(f, fx).get("paid") or []
    return dict(zip(("svc", "mods", "on"), got[0])) if got else None


COUNTED_WHOLE = frozenset({"97", "234", "236", "B20", "18"})        # the reasons that count a part of a code in the code billed whole


def _counted_in_whole(f: dict) -> bool:
    """A part of a service refused for its whole, or one the practice cancelled since, whose newest answer is that of its own void."""
    return _carc(f) in COUNTED_WHOLE or cancelled.of(f) is not None


def whole_back(f: dict, fx: dict | None) -> dict | None:
    """The full code of the day, on another claim, that the payer counted a reading (26) or a slide (TC) in and whose payment it
    took back since: the refusal has lost its ground. {'on': the day it was taken back}."""
    part = _mods(f) & {"26", "TC"}
    if not part or not _counted_in_whole(f):
        return None
    kept = (fx or {}).get("whole") or S._ev(f).get("whole_back") or None        # (on a claim of its own: whole_taken_back)
    if fx is None:
        return kept
    from .settled import same_company
    svc, code = str(f.get("service_date") or "")[:10], _code(f)
    full = [x for x in {id(x): x for x in [*fx["r835"]["rows"], *(fx["r835"].get("day_rows") or [])]}.values()
            if x.get("code") == code and str(x.get("svc") or "")[:10] == svc and not _set(x.get("modifiers")) & {"26", "TC"}
            and same_company(S.row_group(x)[0], f.get("payer_group"))]
    # (a payment kept back from a later check by an entry of its own, with no reversal, is taken back as well)
    held = [x for x in full if (x.get("paid") or 0) > 0 and (x.get("taken") or 0) >= x["paid"] and x.get("taken_on")]
    back = [str(x.get("date") or "")[:10] for x in full if x.get("status") == "22"] + [str(x["taken_on"])[:10] for x in held]
    if any((x.get("paid") or 0) > 0 or (x.get("allowed") or 0) > 0 for x in S.standing_rows(full) if x not in held):
        return None                     # never taken back, or answered again since (a correction): the full code's answer stands
    return {"on": max(back), "paid": any((x.get("paid") or 0) > 0 for x in full if x.get("status") != "22")} if back else kept


def whole_taken_back(conn: Any, items: list[dict]) -> dict[str, dict]:
    """whole_back's answer where the full code went on a claim of its own, which the item's facts do not hold (they hold its own bill):
    {'on': the day the payer took that claim's answer back, 'paid': it had paid it (else it was put on the patient's deductible)}, when
    it allowed nothing for the code since. By the patient's member number and
    by EMA's own keyed person (the read of 24 Dec 2026: seven such refusals were told to argue another specimen, or which provider's
    service was counted)."""
    from types import SimpleNamespace

    from .settled import same_company
    from .stakes import patient_claims
    todo = {f["finding_id"]: f for f in items if f.get("finding_id") and f.get("claim_key") and _mods(f) & {"26", "TC"} and _counted_in_whole(f)}
    if not todo or not all(S._table(conn, t) for t in ("claims", "lines", "transactions")) or "patient_id" not in S._cols(conn, "claims"):
        return {}
    others = patient_claims(SimpleNamespace(conn=conn), sorted({f["claim_key"] for f in todo.values()}), "wtb_pt")
    if S._table(conn, "ema_lines") and {"person", "claim_id", "link", "svc"} <= S._cols(conn, "ema_lines"):
        S._temp(conn, "wtb_it", ["k TEXT", "link INTEGER", "svc TEXT"], [(f["claim_key"], lk, str(f.get("service_date") or "")[:10])
                                                                         for f in todo.values() for lk in S._links_of(f, None)])
        for ck, other in conn.execute("""SELECT DISTINCT i.k, c.claim_key FROM temp.wtb_it i JOIN ema_lines e ON e.link = i.link
                                         JOIN ema_lines o ON o.person = e.person AND o.svc = i.svc JOIN claims c ON c.patient_control_number = o.claim_id
                                         WHERE e.person IS NOT NULL AND o.claim_id IS NOT NULL AND c.claim_key <> i.k""").fetchall():
            if other not in others.setdefault(ck, []):
                others[ck].append(other)
        S._drop(conn, "wtb_it")
    S._temp(conn, "wtb_cl", ["k TEXT"], [(k,) for k in sorted({k for ks in others.values() for k in ks})])
    live = "WHERE COALESCE(t.superseded, 0) = 0" if "superseded" in S._cols(conn, "transactions") else ""
    # the payments an insurer kept back from a later check, by an entry that names the claim and with no reversal of it: {line: the day}
    from .stakes import kept_back
    kept = kept_back(conn)
    by: dict[str, list] = {}
    for lk, ck, status, payer, cfi, code, svc, mods, paid, allowed, on in conn.execute(
            f"""SELECT l.line_key, c.claim_key, c.claim_status_code, c.payer_name, c.claim_filing_indicator, l.procedure_code, l.service_date, l.modifiers,
                       COALESCE(l.paid_cents, 0), COALESCE(l.allowed_cents, 0), t.payment_date FROM temp.wtb_cl z JOIN claims c ON c.claim_key = z.k
                JOIN transactions t ON t.transaction_key = c.transaction_key JOIN lines l ON l.claim_key = c.claim_key {live}""").fetchall():
        by.setdefault(ck, []).append((str(status or ""), S.row_group({"payer": payer, "cfi": cfi})[0], str(code or "").split(" ")[0].upper(),
                                      str(svc or "")[:10], _set(mods), paid, str(on or "")[:10], max(paid, allowed), kept.get(lk)))
    S._drop(conn, "wtb_cl")
    out = {}
    for fid, f in todo.items():
        full = [x for ck in others.get(f["claim_key"], ()) for x in by.get(ck, ()) if x[2] == _code(f) and x[3] == str(f.get("service_date") or "")[:10]
                and not x[4] & {"26", "TC"} and same_company(x[1], f.get("payer_group"))]
        parts = [x for ck in others.get(f["claim_key"], ()) for x in by.get(ck, ()) if x[2] == _code(f) and x[3] == str(f.get("service_date") or "")[:10]
                 and x[4] & ({"26", "TC"} - _mods(f)) and same_company(x[1], f.get("payer_group"))]
        split = "N390" in remarks(f) and bool(parts) and not any(x[0] != "22" and x[7] > 0 for x in parts)
        back = max((x[8] or x[6] for x in full if x[0] == "22" or x[8]), default=None)
        if back and any(x[0] != "22" and x[7] > 0 for x in full) and not any(x[0] != "22" and x[7] > 0 and x[6] >= back and not x[8] for x in full):
            out[fid] = {"on": back, "paid": any(x[0] != "22" and x[5] > 0 for x in full), **({"split": True} if split else {})}
    return out


def paid_main(f: dict, fx: dict | None) -> dict | None:
    """The main code of an add-on that the same payer paid that day: {'code', 'on', 'here'}, else None. 'course': the add-on is the
    image guidance of the surface radiation codes, and the code paid is another of them (GOES_WITH says no more than that)."""
    from .codes import ADD_ON_PRIMARIES
    from .settled import same_company
    mains = ADD_ON_PRIMARIES.get(_code(f)) or GOES_WITH.get(_code(f)) or ()
    if fx is None or not mains:
        return None
    svc = str(f.get("service_date") or "")[:10]
    got = [x for x in S.standing_rows([*fx["r835"]["rows"], *(fx["r835"].get("day_rows") or [])]) if x.get("code") in mains
           and str(x.get("svc") or "")[:10] == svc and (x.get("paid") or 0) > 0 and same_company(S.row_group(x)[0], f.get("payer_group"))]
    x = max(got, key=lambda x: (x.get("claim_key") == f.get("claim_key"), str(x.get("date") or "")), default=None)
    return {"code": str(x["code"]), "on": str(x.get("date") or "")[:10], "here": x.get("claim_key") == f.get("claim_key"),
            **({"course": True} if _code(f) in GOES_WITH else {})} if x else None


def _changed_from(f: dict) -> str | None:
    """The code billed, where the payer answered the line under another one."""
    billed = str(f.get("original_procedure_code") or f.get("billed_code") or "").split(" ")[0].upper()
    return billed if billed and f.get("procedure_code") and billed != _code(f) else None


def _folded(f: dict) -> tuple[str, str] | None:
    """(the visit billed, the procedure it was answered as), where the payer changed a visit's code to a procedure's."""
    from .codes import EM_CODES
    billed = _changed_from(f)
    return (billed, _code(f)) if billed in EM_CODES and _code(f) not in EM_CODES else None


def left_off_59(f: dict, fx: dict | None) -> dict | None:
    """A line refused as part of another one that went out without the modifier that says it was separate, where a corrected
    claim (Original Medicare: a reopening) adds it before any appeal: {'main'} for an add-on whose own main code went out
    with 59 or an X modifier on the same claim (17000-59 paid, 17003 refused), {'medicare': True} for a line Original Medicare
    bundled under its code-pair rules (CO-236 or CO-97) billed with no such modifier, {'named': True} for one whose payer says itself that a
    modifier is missing (N822)."""
    from . import appeals
    from .codes import ADD_ON_PRIMARIES
    from .codes import is_radiation_code
    if f.get("signal") not in ("PROCEDURE_BUNDLED", "ADDON_BUNDLED") or _carc(f) not in ("97", "236", "234", "B10", "B15"):
        return None
    mods = _mods(f)
    p = paid_day(f, fx)
    if p and not mods & SEPARATE_MODIFIERS and set(p["mods"]) & SEPARATE_MODIFIERS:
        return {"sister": p["svc"], "mod": sorted(set(p["mods"]) & SEPARATE_MODIFIERS)[0]}
    if (mods & (SEPARATE_MODIFIERS | {"79", "58", "78", "26", "TC"}) or appeals.global_period_remarks(f)
            or remarks(f) & {"M97", "M144", "N525"} or is_radiation_code(_code(f)) or S._ev(f).get("strap_with")):
        # a global period, the facility's payment, a radiation course and a strap have arguments of their own (story._appeal_needs)
        return None
    mains = ADD_ON_PRIMARIES.get(_code(f)) or frozenset()
    if fx is not None and mains:
        svc = str(f.get("service_date") or "")[:10]
        for x in S.standing_rows(list(fx["r835"].get("day_rows") or [])):
            if x.get("code") in mains and str(x.get("svc") or "")[:10] == svc:
                carried = sorted(_set(x.get("modifiers")) & SEPARATE_MODIFIERS)
                if carried:
                    return {"main": str(x["code"]), "mod": carried[0]}
    if _medicare(f) and _carc(f) in ("236", "97", "234") and f.get("signal") == "PROCEDURE_BUNDLED":
        return {"medicare": True, "mod": "59"}
    if _medicare(f) and mains and _carc(f) in ("236", "97", "234"):
        return {"medicare": True, "mod": "59"}
    if remarks(f) & {"N822", "M78", "N793"}:
        return {"named": True, "mod": "59"}     # any payer that says so itself: the modifier goes on before an appeal argues without it
    return None


def led_elsewhere(f: dict) -> bool:
    """The item's own evidence answers its refusal more exactly than the reason and the day's codes can: the diagnoses billed on
    the visit (surgery_package), a paid line of its claim that carries the modifier (followup), a line refused as a copy of its
    twin (twin_lines), a new-patient code (new_patient). Those words stand wherever the item is shown: the list, the drawer, the
    packet and the letter."""
    from . import followup, new_patient, surgery_package, twin_lines
    return bool(surgery_package.leads(f) or followup.sister(f) or twin_lines.of(f) or new_patient.of(f))


def share_not_covered(f: dict) -> bool:
    """A plan that comes second refused the share the payer before it left (evidence second_share) as outside its benefits: a question about the patient's plan."""
    from .settled import NOT_A_BENEFIT
    c, r = _carc(f), remarks(f)
    return isinstance(S._ev(f).get("second_share"), dict) and (c in NOT_A_BENEFIT or c == "A1" and "N130" in r) and not r & (DOCUMENT_RARCS | EOB_RARCS)


def taken_as_routine(f: dict) -> bool:
    """A visit billed for a problem and refused as a routine exam (reason 49)."""
    return _carc(f) == "49" and bool(PROBLEM_VISIT.match(_code(f))) and f.get("signal") in REFUSED | {"DENIED_PLAN_EXCLUSION"}


def problem_behind(dx: list[str] | None) -> tuple[str, str] | None:
    """(the first diagnosis the claim lists, the first one after it that names a problem) where the claim leads with a code that names none
    (a Z code: an exam, counselling, a history). None where a problem leads, or where the claim names none."""
    got = list(dx or [])
    if not got or not got[0].startswith("Z"):
        return None
    behind = next((d for d in got if not d.startswith("Z")), None)
    return (got[0], behind) if behind else None


def routine_to_check(fx: dict, carc: str | None = None) -> dict | None:
    """A problem visit refused as a routine exam (reason 49; `carc`: the reason of the answer a bill to the patient is from) whose diagnoses
    are looked at before anybody bills the patient: {"order": problem_behind's pair, or None}, with "beside" where the visit's own line names no
    problem and the claim's other lines do, and "unseen" where the visit's diagnoses are not on file. None for any other item, and where the next payer put the visit on the patient too and nothing on file shows the order was wrong: two payers read
    it the same way, and the patient owes it. An insurer that pays second follows the first one's answer, so where the claim's own diagnoses
    do show it, what that insurer said changes nothing (29 Dec 2026: two visits for a skin cancer, billed to the patient)."""
    f = fx["item"]
    if str(carc or _carc(f)) != "49" or not PROBLEM_VISIT.match(_code(f)):
        return None
    conn = fx.get("_conn")
    own = fx["dx"] if "dx" in fx else billed_diagnoses(conn, f) if conn is not None else None
    order, beside = problem_behind(own), False
    if own and not order:
        # (a visit beside a procedure: staff put the procedure's problem first on the visit too, and Medicare paid all four: 2 Jan 2027)
        order = problem_behind([*own, *(fx["dx_beside"] if "dx_beside" in fx else diagnoses_beside(conn, f) if conn is not None else ())])
        beside = bool(order)
    if not order and (S.next_payer_answer(fx) or {}).get("pr"):
        return None
    return {"order": order, **({"beside": True} if beside else {}), **({} if own else {"unseen": True})}


def order_words(exam: dict | None, payer: str) -> str:
    """'The claim lists Z71.89 first and L57.0 after it, and Medicare KY went by the first one.' '' where the diagnoses are not on file."""
    first, behind = (exam or {}).get("order") or ("", "")
    if not first:
        return ""
    return (f"The visit's own line names {first} and no problem; {behind} stands only on the claim's other lines, and {payer} went by the visit's."
            if exam.get("beside") else f"The claim lists {first} first and {behind} after it, and {payer} went by the first one.")


def exam_again(fx: dict, today: str | None = None) -> dict | None:
    """A problem visit refused as a routine exam that its payer still takes again with the problem's diagnosis first: routine_to_check's answer with
    'until' and 'way' (correction). None where the claim names no problem. One whose diagnoses are not on file counts where every such visit the
    practice sent again with its diagnoses changed shows that the order was the reason (what_worked)."""
    f = fx["item"]
    exam = routine_to_check(fx) if taken_as_routine(f) else None
    if not exam or not exam["order"] and not (exam.get("unseen") and what_worked.worked(f, what_worked.DIAGNOSES)):
        return None
    cor, t = correction(f, fx, today), S._today(today)
    return {**exam, "until": cor["until"], "way": cor["way"]} if cor["way"] != "dispute" and cor["until"] and cor["until"] >= t else None


def kind(f: dict, fx: dict | None = None) -> str | None:
    """Which kind of answer the item's refusal is (the list at the top), the most telling first; None where the item keeps the
    step of its signal."""
    from . import surgery_days
    from .codes import is_unlisted
    sig = f.get("signal") or ""
    c, r = _carc(f), remarks(f)
    if cancelled.of(f):
        return "cancelled"              # (whatever the payer answered: the claim is withdrawn, so nothing of it can be corrected or disputed)
    from . import ema_only
    if sig in ema_only.AS_A_LINE:
        # no remittance on file, only EMA's posting, or a whole claim: read as a remittance's refusal of one line would be
        return ema_only.kind(f, fx)
    if led_elsewhere(f):
        return None
    if sig == "DENIED_TIMELY_FILING":
        return "taken_back" if taken_back(f, fx) else "late"
    if sig in ("DENIED_PROVIDER", "DENIED_ENROLLMENT", "DENIED_AUTH") and (taken_back(f, fx) or {}).get("since"):
        return "taken_back"             # (paid since this refusal, and taken back: the refusal is not what the payer said last)
    if sig in ("DENIED_PROVIDER", "DENIED_ENROLLMENT"):
        return ("network" if c == "242" else "this_service" if paid_otherwise(f) else "unloaded" if c == UNLOADED_CARC and not r & ENROLLMENT_REMARKS else
                "enrollment" if c in ENROLLMENT_CARCS or r & ENROLLMENT_REMARKS else None)
    if sig == "DENIED_AUTH":
        # (the VA's community care has a referral of its own: story._decide_step; a Medicaid plan wants one from the patient's own doctor)
        if OFFICE_VISIT.match(_code(f)) and c in ("197", "198", "210") and f.get("payer_kind") not in ("va", "medicaid"):
            return "visit_auth"
        return "course" if surgery_days.course(_code(f)) and f.get("payer_kind") != "va" else None
    if sig == "HMO_ZERO_ALLOWED":
        return "unpriced" if _changed_from(f) else None     # (else the owner's question for the contract: capitation or no benefit)
    if sig == "CODE_CHANGED":
        return "visit_folded" if _folded(f) else None
    if sig in surgery_days.VISIT_SIGNALS:
        # a visit refused as part of a surgery's payment; with no surgery on file, B20 and M86 mean another service of someone's
        return surgery_days.kind(f, fx) or ("counted" if (c == "B20" or "M86" in r) and not surgery_days.calls_for(f, surgery_days._around(f, fx)) else None)
    if taken_as_routine(f):
        return "routine"
    if sig not in REFUSED or f.get("category") not in ("denial", "bundling"):
        return None
    if taken_back(f, fx):
        return "taken_back"
    if c in UNDER_REVIEW_CARCS:
        return "under_review"
    if S.unprocessable(f) or (_medicare(f) and (r & NEW_CLAIM_ONLY or "MA114" in r and moved_to(f, fx))):
        return "returned"
    if c == "29":
        return "late"
    if c in WRONG_PAYER_CARCS or r & WRONG_PAYER_REMARKS:
        from . import second_payer
        # (a Medicaid plan that came second says so though the first payer has answered: the claim goes back to it, story._cob_step)
        return None if fx is not None and second_payer.sent_back(dict(fx, item=f)) else "wrong_payer"
    if c in INJURY_CARCS:
        return "injury"
    if c in S.NOT_A_MEMBER_CARCS and waits_for_patient(f):
        return "missing"
    if c in ("96", "16") and r & NOT_LINKED_REMARKS:
        return "enrollment"                     # 'not covered' or 'something is missing', over the clinician's link to the group
    if share_not_covered(f):
        return "share_not_covered"              # (before the day's surgeries: the payer before it took the service as it was billed)
    if c in LAPSE_CARCS:
        return "no_coverage"
    if c == "31":
        return "not_member"
    if c == "B9":
        return "hospice"
    if c == "114":
        return "not_approved"
    if "N163" in r:
        return "unsupported"
    if (diagnosis_remarks(f) or c == "11") and not (c in PAPER_CARCS and r & DOCUMENT_RARCS):
        return "diagnosis"                      # (252 with the paper it wants named: the records first, and the diagnosis beside them)
    if coverage_policy(f):
        return "policy"
    if DRUG.match(_code(f)) and is_unlisted(_code(f)) and c in DRUG_UNNAMED and not r & DOCUMENT_RARCS:
        return "unnamed_drug"
    around = surgery_days.kind(f, fx)
    if around:
        return around                           # ... under any other signal, and a procedure inside an earlier surgery's period
    if whole_back(f, fx):
        return "whole_back"
    if c == "B20" or "M86" in r:
        return "counted"
    if ("MA66" in r or sig == "DENIED_MISSING_PRIMARY" and _code(f) in GOES_WITH) and paid_main(f, fx):
        return "main"
    if "M97" in r:
        return "place"
    if "drug" in {x["key"] for x in asked(f)}:
        return "missing"                        # an NDC goes on a corrected claim, whatever reason stands beside the remark
    if c in PAPER_CARCS or r & DOCUMENT_RARCS or (c in ("16", "22") and "N4" in r and sig == "DENIED_MISSING_INFO") or (c in ("A1", S.NOT_COVERED_CARC) and r & EOB_RARCS):
        return "document"
    if wrong_period(f) and sig in ("DENIED_CODING", "DENIED_MISSING_MODIFIER", "DENIED_MISSING_INFO", "DENIED_OTHER"):
        return "modifier"
    if c == "4" and "79" in _mods(f) and sig == "DENIED_CODING" and not REPAIRS.match(_code(f)):
        return "unrelated"
    if "N362" in r:
        return "units"
    if c in surgery_days.ONE_TOO_MANY and sig == "DENIED_FREQUENCY":
        return "repeat"
    if c == "4" and lacks_jz(f):
        return "modifier"
    if (sig == "DENIED_OTHER" or c == "A1" or wants_its_own(f)) and names_a_modifier(f):
        return "modifier"                       # (A1 says only that a remark says why; a drug bundled with N822 lacks JZ or JW, never 59)
    if FOOT_CARE.match(_code(f)) and c in ("96", "50", "204", "272"):
        return "foot_care"
    if c == "45":
        return "unpriced"
    if c in ("150", "186"):
        return "level" if c == "150" else "visit_level" if OFFICE_VISIT.match(_code(f)) else "level_of_care"
    if c == "242":
        return "network"
    if sig == "DENIED_OTHER" and r & {"M20", "M51", "N56"}:
        return "missing"
    if f.get("actionable") == "correct_and_resubmit":
        if sig == "DENIED_MISSING_MODIFIER" or sig == "DENIED_CODING" and names_a_modifier(f):
            # (57 beside minor procedures only, the 79 a paid line carries, and a line this payer pays as billed have words of
            # their own: story._corrected_change, appeals.as_billed)
            from . import appeals
            own_words = "57" in _mods(f) or S._ev(f).get("global_79") or S.paid_as_billed(f) or appeals.as_billed(f)
            return None if own_words else "modifier"
        if asked(f):
            return "missing"
    if left_off_59(f, fx):
        return "left_off"
    return None


# the kinds whose step changes what stands on the line, whatever the claim carried
CHANGES_THE_LINE = frozenset({"left_off", "modifier", "unrelated", "visit_folded", "routine"})


def clerical(f: dict, fx: dict | None = None) -> bool:
    """Whether the item's own step puts something on the claim that it went out without: the 25, 24 or 57 the day calls for, a 79, 58 or 78 inside a
    surgery's period, a 59, a hospice patient's GW, the order of the diagnoses. Medicare calls that a clerical error and reopens the claim for a year
    from its remittance (42 CFR 405.980); every other payer takes it on a corrected claim. So the item is open for as long as that request is
    (states.windows): the page asked for the reopening while the list had given the item up with the window to appeal (2 Jan 2027: 33 visits of a
    year). What the claim carried already is argued, never corrected, and what EMA's posting alone shows names no modifier: nobody can say one was
    missing."""
    from . import surgery_days
    k = kind(f, fx)
    if k in CHANGES_THE_LINE:
        return True
    if k in AROUND:
        ar = surgery_days._around(f, fx)
        if ar["mods"] is None:
            return False
        # (a procedure that carried its 79 is none of these kinds: surgery_days.kind)
        return bool(surgery_days.lacking(f, ar)) if k == "visit" else k == "period" or not ar["mods"] & SEPARATE_MODIFIERS
    if k == "hospice":
        return "GW" not in _mods(f)
    return k == "this_service" and bool((paid_otherwise(f) or {}).get("after")) and not _mods(f) & surgery_days.PERIOD_MODIFIERS


# -------------------------------------------------------------------------------------------------- the words on the rows
LABELS = {
    "cancelled": ("You cancelled this claim, and nothing was billed in its place", "Cancelled, not billed again"),
    "under_review": ("The payer had not decided yet: still under review", "Still under review"),
    "taken_back": ("Paid, then taken back and refused", "Payment taken back"),
    "returned": ("Medicare returned the claim: it needs a new one", "Returned by Medicare"),
    "wrong_payer": ("Sent to the wrong payer", "Sent to the wrong payer"),
    "no_coverage": ("Coverage was not in effect that day", "No coverage that day"),
    "not_member": ("The payer does not find the patient as its member", "Not found as a member"),
    "hospice": ("The patient was in hospice", "Patient in hospice"),
    "share_not_covered": ("The second insurer says its plan does not cover this share", "Share not covered"),
    "diagnosis": ("The diagnosis is missing or not accepted", "Diagnosis not accepted"),
    "policy": ("Refused under a coverage policy", "Coverage policy"),
    "place": ("Paid to the facility, not to the practice", "Paid to the facility"),
    "document": ("The payer asked for a document", "Document asked for"),
    "unpriced": ("The whole charge taken as a contract reduction, nothing allowed", "Nothing allowed"),
    "counted": ("The payer counts it in another service it paid", "Counted in another service"),
    "network": ("Refused as not given by a network provider", "Not in the network"),
    "level_of_care": ("The payer changed the level of care", "Level of care"),
    "visit_level": ("The payer changed the level of the visit", "Visit level changed"),
    "unnamed_drug": ("The payer has to be told which drug it was", "Drug not named"),
    "units": ("More units or days than the payer accepts", "Over the payer's most"),
    "enrollment": ("The clinician or the practice was not enrolled with the payer", "Not enrolled"),
    "this_service": ("The payer would not pay this clinician for this service", "Refused for this service"),
    "unloaded": ("The clinician's contract rate is not on the payer's file", "Contract rate not loaded"),
    "routine": ("A problem visit taken as a routine exam", "Taken as routine"),
    "injury": ("The payer says work or accident insurance pays", "Work or accident insurance"),
    "patient_answers": ("The payer waits for the patient's answer", "Waits for the patient"),
    "another_first": ("The payer says another plan pays first", "Another plan pays first"),
}


def _labelled(f: dict) -> tuple[str, str] | None:
    if f.get("signal") == "SECONDARY_NOT_BILLED":
        from . import second_payer
        return second_payer.label(f)        # (by who has the claim now)
    if f.get("state_rule") == S.SENT_TO_PATIENT_RULE:
        return "The payer paid the patient, not the practice", "Paid to the patient"
    k = kind(f) if f.get("signal") != "EMA_DENIED" else None      # (that no remittance is on file is what its own label says)
    if k == "modifier" and f.get("signal") in ("DENIED_OTHER", "DENIED_MEDICAL_NECESSITY"):
        # (reason A1 or another that says nothing itself: "not medically necessary" is not what the payer said)
        from .insights import SHORT_LABELS, SIGNAL_LABELS
        return SIGNAL_LABELS["DENIED_MISSING_MODIFIER"][0], SHORT_LABELS["DENIED_MISSING_MODIFIER"]
    return LABELS.get(k or "") or LABELS.get(_undecided(f) or "")


def _undecided(f: dict) -> str | None:
    """What a refusal that decided nothing waits for: the patient's own answer, or the plan that pays first (22). None for any other."""
    if f.get("signal") not in REFUSED and f.get("signal") != "CLAIM_DENIED_UNPAID":
        return None
    return "patient_answers" if waits_for_patient(f) else "another_first" if _carc(f) == "22" else None


def label(f: dict) -> str | None:
    """What the refusal is, in the words of the item's title and the lists, where its signal's own label is wrong for it."""
    return (_labelled(f) or (None,))[0]


def short_label(f: dict) -> str | None:
    return (_labelled(f) or (None, None))[1]


# a denial EMA posted, with no remittance on file: what its reason says, where the class of the reason says another thing
_REASON_WORDS = {"109": "sent to the wrong payer", "26": "coverage not in effect that day", "27": "coverage not in effect that day",
                 "200": "coverage not in effect that day", "32": "this dependent is not covered", "33": "dependents are not covered",
                 "177": "the patient was not eligible", "31": "patient not found as a member", "B9": "patient in hospice",
                 "B15": "the main service it goes with is missing or was refused", "107": "the main service it goes with is missing or was refused"}


def reason_words(reason: str | None) -> str | None:
    """The words for a reason as EMA posts it ('CO-27'), or None (the words of its class)."""
    return _REASON_WORDS.get(str(reason or "").rsplit("-", 1)[-1].strip().upper())


# the openings detection gives a refusal's title by its reason alone ("17000 not covered (96)"), and the words that replace them
# where the payer's own answer says something else. A title that already says more (paid in part, the 79 another line carries,
# paid as billed on other lines) is kept
_BY_REASON = re.compile(r"(?<=\S )(?:not covered|paid \$0|denied for missing information|denied: coding error|denied: medical necessity / "
                        r"documentation|denied: code/modifier inconsistent|denied: qualifying/primary service missing or denied|"
                        r"denied: frequency/units|bundled into another same-day service)(?= \()")
TITLES = {"policy": "refused under a coverage policy", "under_review": "still under review at the payer", "wrong_payer": "sent to the wrong payer",
          "no_coverage": "refused: coverage not in effect that day", "not_member": "refused: patient not found as a member",
          "hospice": "refused: patient in hospice", "diagnosis": "refused for its diagnosis",
          "share_not_covered": "refused: the second plan does not cover this share",
          "place": "paid to the facility, not the practice", "counted": "refused as a service already paid",
          "units": "refused as more units or days than the payer accepts", "injury": "refused: the payer says work or accident insurance pays",
          "patient_answers": "not paid until the patient answers the payer", "another_first": "refused: the payer says another plan pays first"}


def title(f: dict, old: str) -> str:
    """The title detection stores for a refusal, with the words of the payer's own answer in place of the reason's: "17000 refused
    under a coverage policy (96)" where it read "17000 not covered (96)" (the read of 24 Dec 2026). N525 speaks of another
    service's follow-up period, never of a bundle with a service of the same day (row 139)."""
    if f.get("signal") not in REFUSED or not _BY_REASON.search(old or ""):
        return old
    words = TITLES.get(kind(f) or "") or TITLES.get(_undecided(f) or "")
    if not words and f.get("signal") == "PROCEDURE_BUNDLED" and "N525" in remarks(f):
        words = "refused inside another service's follow-up period"
    return _BY_REASON.sub(lambda m: words, old, count=1) if words else old


# ------------------------------------------------------------------------------------------------------- each kind's step
def units_billed(f: dict, fx: dict | None) -> int:
    """How many units of the item's code went out on the line refused: as its remittance gives them, else as EMA holds them. 1 where
    nothing on file says more (a row, which has no lines, says none)."""
    svc = str(f.get("service_date") or "")[:10]
    got = [x.get("ounits") or x.get("units") for x in S.own_rows(fx) if x.get("code") == _code(f)] if fx is not None else []
    got += [x.get("units") for x in ((fx or {}).get("ema") or {}).get("lines") or [] if str(x.get("cpt") or _code(f)).split(" ")[0] == _code(f)
            and str(x.get("svc") or svc)[:10] == svc]
    return max([int(abs(float(u))) for u in got if u] or [1])


def record_words(f: dict) -> str:
    """The papers that show the service, by code: what a payer's request for records, or a dispute, needs."""
    code, svc = _code(f), day(f.get("service_date"))
    if VEIN_TREATMENT.match(code):
        return (f"the procedure note of {svc}, the ultrasound report and the record of the conservative treatment tried first (compression "
                "stockings, for example)")
    if code in VEIN_STUDIES:
        return "the study's report and the note naming the symptoms that called for it (swelling, pain, skin changes, an ulcer)"
    if ALLERGY_TESTS.match(code):
        return "the test record (which tests, how many) and the note with the history that called for them"
    if code in WOUND_PREPARATION:
        return f"the operative note of {svc} showing the wound bed that was prepared: its size, its depth and the tissue removed"
    if FOOT_CARE.match(code):
        return f"the visit note of {svc} naming the disease and the findings on the feet (pulses, skin, sensation)"
    if DRUG.match(code):
        return f"the visit note of {svc} with the drug, its dose and the treatments tried before it"
    if PATHOLOGY.match(code):
        return "the pathology report and the note that called for it"
    from .codes import EM_CODES
    if code in EM_CODES:
        return f"the visit note of {svc}"
    slides = bool(re.match(r"^11[0-6]\d\d$", code))
    return f"the visit note{',' if slides else ' and'} the procedure note{' and the pathology report' if slides else ''} of {svc}"


def _policy_rule(f: dict, fx: dict | None = None) -> str | None:
    """What the coverage policy of this code asks for, where it is one rule known by code."""
    code, sent = _code(f), list((fx or {}).get("dx") or [])
    if FOOT_CARE.match(code):
        carried = sorted(_mods(f) & {"Q7", "Q8", "Q9"})
        return (f"{code} is routine foot care: it is covered only for a patient with a disease that makes it risky (diabetes with nerve or "
                "circulation damage, for example). The claim has to name that disease and carry modifier Q7, Q8 or Q9 for the findings on "
                "the feet" + (f" (this one carries {', '.join(carried)}: check the disease named)." if carried else " (this one carries none)."))
    if code in KERATOSES:
        return (f"{code} destroys actinic keratoses, which Medicare covers with no limit on how many or where (National Coverage Determination "
                "250.4): the claim has to point L57.0 to it." + (f" This one sent {_went_with(fx)}." if sent and "L57.0" not in sent else ""))
    if BENIGN_REMOVAL.match(code):
        return ("Removing a benign lesion is covered only for a reason the note records (bleeding, pain, itching, inflammation, rapid change, "
                "a suspicion of cancer, or a lesion that blocks vision or function), with a diagnosis code that matches it.")
    return None


def letter_reason(f: dict) -> str | None:
    """The ground of a dispute's letter for a refusal under a coverage policy: the policy's own criteria, never "a covered
    benefit under the member's plan" with an invitation to bill the patient; and for one over a clinician the plan pays for other services, those
    payments, never an enrollment date left to fill in. None for every other refusal."""
    if kind(f) == "this_service":
        got = paid_otherwise(f)
        return (f"The plan paid the same clinician {paid_otherwise_words(f).replace('that day', 'this date')} (dates of service {day(got['first'])} to "
                f"{day(got['last'])}), so the clinician was enrolled with it and eligible to be paid. We request that the service be processed on the same terms, or "
                "the specific rule that excludes it.")
    pol = coverage_policy(f) if kind(f) == "policy" else []
    if not pol:
        return None
    return (f"The diagnosis billed, the indication and the findings recorded at the visit meet the coverage policy the plan cites ({' and '.join(pol)}): "
            "[name the policy and the criteria the note meets].")


def _charged(conn: Any, f: dict) -> dict[str, list[str]]:
    """{code: the diagnosis codes it was billed with, in their order}, of the item's claim and day: what EMA's charge lines hold, else, for a code they
    do not hold, what the practice's own claim was sent with (x12_837.sent_diagnoses: every claim says, and the weekly exports reach a few months back)."""
    b, svc = S.bill_of(f.get("patient_control_number")), str(f.get("service_date") or "")[:10]
    out: dict[str, list[str]] = {}
    if not b:
        return out
    if S._table(conn, "ema_rows") and {"claim_id", "service_date", "cpt", "icd10", "family"} <= S._cols(conn, "ema_rows"):
        for cid, on, cpt, said in conn.execute("SELECT claim_id, service_date, cpt, icd10 FROM ema_rows WHERE claim_id >= ? AND claim_id < ? AND "
                                               "family = 'charge_lines' AND icd10 IS NOT NULL ORDER BY row_index", (b, b + "~")).fetchall():
            if S.bill_of(cid) == b and str(on or "")[:10] == svc:
                got = out.setdefault(str(cpt or "").split(" ")[0].upper(), [])
                got += [c for c in dict.fromkeys(re.findall(r"\b[A-Z]\d[0-9A-Z](?:\.[0-9A-Z]{1,4})?\b", str(said).upper())) if c not in got]
    for (_b, on, code), sent in sent_diagnoses(conn, [b]).items():
        if on == svc and not out.get(code):
            out[code] = [dotted(c) for c in sent]
    return out


def billed_diagnoses(conn: Any, f: dict) -> list[str]:
    """The diagnosis codes billed on the item's code and day, in their order (_charged). [] where none is on file (the step then names none)."""
    return _charged(conn, f).get(_code(f), []) if _code(f) else []


def diagnoses_beside(conn: Any, f: dict) -> list[str]:
    """The diagnosis codes billed on the other lines of the item's claim that day ([] where none is on file)."""
    return list(dict.fromkeys(c for code, dx in _charged(conn, f).items() if code != _code(f) for c in dx))


def _listed(names: list[str]) -> str:
    """'A', 'A and B', 'A, B and C'."""
    return " and ".join(names) if len(names) < 3 else ", ".join(names[:-1]) + " and " + names[-1]


def _went_with(fx: dict | None) -> str:
    """'D22.5 and L82.1': the diagnoses the claim sent for this line, where they are on file."""
    return _listed(list((fx or {}).get("dx") or []))


def _counted(f: dict) -> bool:
    """A code billed by the unit, where a policy also limits how many: tests, drugs, slides."""
    code = _code(f)
    return bool(ALLERGY_TESTS.match(code) or DRUG.match(code) or PATHOLOGY.match(code))


def _no_bill(f: dict, fx: dict | None) -> str:
    return " Do not bill the patient: the payer put the denial on the practice (group CO)." if _group(f, fx) == "CO" else ""


def _paid_words(f: dict, p: dict | None) -> str:
    return f"it paid {_code(f)} of {day(p['svc'])} for the same patient" if p else ""


def again_proof(f: dict, fx: dict | None, by: str) -> tuple[str, list[str]] | None:
    """What to dispute a second refusal with, where the payer paid the same code for this patient on another day: that payment, and the
    course's one authorization where that is what it asked for. None: nothing of the kind is on file."""
    from . import surgery_days
    from .detect import AUTH_CARCS
    f = surgery_days.as_line(f, fx)
    p, of = paid_day(f, fx), surgery_days.course(_code(f))
    if not p:
        return None
    auth = of and _carc(f) in AUTH_CARCS
    paper = f"the authorization of the whole {COURSE_NAMES[of]} and " if auth else ""
    unless = f"No authorization lists {_code(f)} for that day" if auth else f"The record does not support {_code(f)}"
    left = left_off_59(f, fx) or {}
    add = (f" Neither send carried modifier {left['mod']}, and {_payer(f)} paid that day's {_code(f)} with it: ask for {_code(f)} with {left['mod']}."
           if left.get("sister") else "")
    return (f"{_cap(dispute_words(f))}{by} with {paper}{_poss(_payer(f))} own payment of the same code: {_paid_words(f, p)}.{add} {unless}: Let go with that reason.",
            [_attach_paid(f, p)])


def _attach_paid(f: dict, p: dict) -> str:
    far = S._days(p["svc"], str(f.get("service_date") or "")[:10]) or 0
    return (f"Attach {_poss(_payer(f))} remittance of {day(p['on'])}: it paid {_code(f)} of {day(p['svc'])}, {abs(far)} day{'s' if abs(far) != 1 else ''} "
            f"{'before' if far > 0 else 'after'} this one, for the same patient.")


def _course_policy(f: dict, fx: dict | None, t: str, p: dict | None, kx: list) -> dict:
    """A day of a radiation course refused under a coverage policy, where the course's other days answer it: the KX they went out
    with and this one did not, and the payment of the same code (the read of 24 Dec 2026, 24 rows)."""
    payer, code, dis = _payer(f), _code(f), dispute_day(f, fx, t)
    ask, pol = dispute_words(f), coverage_policy(f)
    cor = correction(f, fx, t)
    reopen = cor["until"] if cor["way"] == "reopening" else None
    seen = f"{kx[0][1]} of {day(kx[0][0])}" if kx else ""
    record = ("The record has to show the diagnosis with its pathology report, the lesion's size and site, the plan with the number of sessions, and the "
              f"treatment given on {day(f.get('service_date'))}.")
    named = _named(f, fx, *pol)
    needs = ["the treatment record of the course", "the pathology report", "the coverage policy with the criteria met marked"]
    if kx and reopen:
        return {"do": f"Ask {payer} for a reopening to add KX to {code}, by {day(reopen)}: the patient's other lines of the course carry it ({seen}) and this one went "
                      f"out without it. {payer} refused it under its coverage policy {named}" + (f", though {_paid_words(f, p)}" if p else "") + ".",
                "line": f"Ask the payer for a reopening to add KX to {code}: the patient's other lines of the course carry it.",
                "steps": ["KX says that the record meets the policy's conditions: add it only where the treatment record shows them.", *cor["steps"]]
                + ([f"A reopening does not hold the appeal's day. No answer yet, or a refusal: {ask} with the treatment record by {day(dis)}. {record}"] if dis else [])
                + ([_attach_paid(f, p)] if p else []),
                "needs": needs, "who": "Coder, then the biller", "until": reopen, "packet": False}
    return {"do": (f"{_cap(ask)} with the treatment record by {day(dis)}" if dis else f"Let it go: {_no_dispute(f)}")
                  + f": {payer} refused {code} under its coverage policy {named}" + (f", though {_paid_words(f, p)}" if p else "") + ".",
            "line": f"{_cap(ask)} with the treatment record: " + ("the payer paid the same code for this patient on another day." if p else
                                                                 "the patient's other lines of the course carry KX."),
            "steps": ([_attach_paid(f, p)] if p else [])
            + ([f"Say in it that KX belongs on the line: the patient's other lines of the course carry it ({seen})."] if kx else []) + [record],
            "needs": needs, "who": "Coder, then the biller", "until": dis, "packet": bool(dis)}


def _policy(f: dict, fx: dict | None, t: str) -> dict:
    from .codes import is_radiation_code
    payer, code = _payer(f), _code(f)
    pol, p = coverage_policy(f), paid_day(f, fx)
    kx = [] if "KX" in _mods(f) else other_days(f, fx).get("kx") or []
    if is_radiation_code(code) and (p or kx):
        return _course_policy(f, fx, t, p, kx)
    what = "the diagnosis and the units" if _counted(f) else "the diagnosis"
    cor = correction(f, fx, t)
    dis = dispute_day(f, fx, t)
    papers = record_words(f)
    names = " and ".join(f"{c} is {POLICY_RARCS[c]}" for c in pol)
    where = "in Medicare's coverage database" if f.get("payer_kind") in ("medicare", "medicare_advantage") else f"on {_poss(payer)} provider site"
    steps = [f"Find the policy for {code} {where} ({names}) and read which diagnoses it covers"
             + (", how many units" if _counted(f) else "") + " and what the note must show."]
    rule, sent = _policy_rule(f, fx), _went_with(fx)
    if rule:
        steps.append(rule)
    if p:
        steps.append(f"{_attach_paid(f, p)} Compare the two claims' diagnoses.")
    steps.append(f"The diagnosis on the claim was wrong or missing: correct it and {cor['clause']}." + (f" {' '.join(cor['steps'])}" if cor["steps"] else ""))
    ask = dispute_words(f)
    steps.append(f"The diagnosis was right and the note meets the policy: {ask} by {day(dis)}, with {papers}." if dis else
                 f"The diagnosis was right: {_no_dispute(f)}, so nothing more can go. Let it go with that reason.")
    steps.append(f"The note does not meet the policy: let it go with that reason.{_no_bill(f, fx)}")
    fixed = "ask for a reopening to correct it" if _medicare(f) else "send a corrected claim"
    return {"do": f"Compare {what} billed for {code}{f' ({sent})' if sent else ''} with the coverage policy {payer} refused it under {_named(f, fx, *pol)}: if the diagnosis was "
                  f"wrong or missing, {fixed}" + (f"; if it was right, {ask} with the note by {day(dis)}." if dis else "."),
            "line": f"Compare {what} billed with the coverage policy the payer cites. Wrong or missing diagnosis: {fixed}."
                    + ("" if S.no_appeal(f) else f" Right: {ask} with the note.") + " If the note does not meet the policy, let it go.",
            "steps": steps, "needs": [papers, "the coverage policy with the criteria the note meets marked"],
            "who": "Coder, then the biller", "until": dis, "packet": True}


def _diagnosis(f: dict, fx: dict | None, t: str) -> dict:
    payer, code, svc = _payer(f), _code(f), day(f.get("service_date"))
    got = diagnosis_remarks(f)
    says = " and ".join(DIAGNOSIS_WORDS[c] for c in got) or "the diagnosis does not go with the procedure"
    fits = "N657" in remarks(f)         # the service should be billed with the code that fits it: the code is a question too
    cor = correction(f, fx, t)
    steps = [f"Read the visit note of {svc}: bill the diagnosis of the condition treated with {code}, in full detail (kind, site, side) and valid "
             "that day (the codes change every October 1)" + (", listed first." if "MA63" in got else ".")]
    sent, several = _went_with(fx), len((fx or {}).get("dx") or []) > 1
    if sent:
        steps.insert(0, f"The claim sent {sent} for {code}. Check {'each of them' if several else 'it'} against the note"
                     + (": each specimen has its own, so split the line and give each specimen's line its own diagnosis." if several and PATHOLOGY.match(code) else "."))
    if "M76" in got:
        steps.append("M76 can mean any diagnosis on the claim, not only this line's: check each one for missing digits, a code no longer valid that day, "
                     "and two codes that may not go together (the code book's Excludes1 notes).")
    if fits:
        steps.append(f"The remark N657 asks for the code that fits the service: compare what the note says was done with {code}, and change the code "
                     "if another one fits it better.")
    rest = [x for x in to_fix(f, fx) if x["key"] != "diagnosis"]
    more = _change(rest)
    then = f"; {more}, then" if more else " and"
    steps += [w for x in rest for w in x["know"]] + cor["steps"]
    dis = dispute_day(f, fx, t)
    if dis and cor["way"] in ("corrected", "reopening", "check"):
        steps.append(f"If the diagnosis on the claim was already right, do not send the same claim again: {dispute_words(f)} with the note by {day(dis)}.")
    return {"do": f"Correct the diagnosis for {code}{' (or the code itself)' if fits else ''}{then} {cor['clause']}: {payer} says {says} "
                  f"{_named(f, fx, *got, *(['N657'] if fits else []))}{'; ' + _all_said(rest) if rest else ''}.",
            "line": f"Correct the diagnosis from the visit note{then} {cor['clause']}.",
            "steps": steps, "needs": [f"the visit note of {svc}"], "who": "Coder, then the biller", "until": cor["until"], "packet": cor["way"] == "dispute"}


def first_now(f: dict, fx: dict | None) -> dict | None:
    """The payer EMA now lists first for the item's lines, where it is another one than the payer that refused them and has
    answered none of the bill: {'payer', 'kind', 'sent', 'claim'}, else None (the read of 24 Dec 2026: a claim refused as another plan's,
    or returned by one state's Medicare contractor, was to be sent there again while EMA already listed the right one). 'sent':
    the day a claim file on hand went to it; 'claim': the first A/R that showed a claim to it, made since the refusal, whose payer is the one."""
    if fx is None:
        return None
    from .settled import _new_claims_after, _not_the_denier
    made: dict[str, str] = {}
    for a in _new_claims_after(fx):
        made[a["ar_payer_group"]] = max(made.get(a["ar_payer_group"], ""), str(a.get("hist_first_seen") or a.get("as_of") or "")[:10])
    seen = {S._grp_kind(g) for g in made} or {S._grp_kind(str(ln["primary_payer"])) for ln in fx["ema"]["lines"] if ln.get("primary_payer")}
    if len(seen) != 1:
        return None
    grp, knd = seen.pop()
    # (two Medicare contractors are one program and two payers: each takes the claims of its own states)
    if grp in ("Unknown", "Patient", "Self Pay") or not _not_the_denier(grp, f):
        return None
    if any(S.row_group(x)[0] == grp for x in fx["r835"].get("bill_rows") or fx["r835"]["rows"]):
        return None                     # it answered already: that answer is the one to work
    if sent_to(fx, grp):
        return None                     # the refused claim itself went to that plan: the refusing payer answered for it
    sent = [s["date"] for s in fx.get("s837") or [] if s.get("date") and S._grp_kind(str(s.get("payer") or ""))[0] == grp]
    return {"payer": _plan_said(fx, grp), "kind": knd, "sent": max(sent, default=None), "claim": made.get(grp)}


def moved_to(f: dict, fx: dict | None) -> str | None:
    """The payer the new claim goes to where Medicare returned this one and EMA now lists another first payer (first_now)."""
    got = first_now(f, fx) if _medicare(f) else None
    return got["payer"] if got else None


def moved_in_ema(f: dict, fx: dict | None) -> str:
    """Where EMA holds the charge of a claim refused as another plan's, once the practice took it off that claim: under another first payer, or
    on the patient's account; '' where the claim still holds it. Its page said "EMA shows the line closed with no payment on it" and "nobody
    has worked it", which hides the one thing to do: no claim went to the plan EMA now lists (29 Dec 2026)."""
    lines = fx["ema"]["lines"] if fx is not None else []
    if not lines or any(ln.get("charges") for ln in lines) or kind(f, fx) not in ELSEWHERE:
        return ""
    to = first_now(f, fx)
    if to:
        # (a claim to it is what the item waits on, and says so itself)
        return "" if to["sent"] or to["claim"] else f"EMA has moved the charge to {to['payer']} since, with no claim to it on file"
    return "EMA has moved the charge to the patient's account since" if any(int(ln.get("pat_charge_joined") or 0) > 0 for ln in lines) else ""


def _went_already(to: dict) -> str:
    """Whether a claim to that payer is on its way, by the claim files on hand."""
    return (f"A claim file went to {to['payer']} on {day(to['sent'])} and no answer is on file: ask it about that claim before sending another."
            if to["sent"] else f"EMA's A/R shows a claim to {to['payer']} since {day(to['claim'])} and no answer is on file: ask it about that claim before "
            "sending another." if to["claim"] else f"First look in EMA for a claim to {to['payer']} that already went out; none answered is on file here.")


def visit_codes(f: dict, fx: dict | None) -> list[str]:
    """Every code of the item's bill on its day, as any payer's remittance or EMA lists them: one claim carries them all."""
    svc = str(f.get("service_date") or "")[:10]
    rows = (fx["r835"].get("bill_rows") or fx["r835"]["rows"]) if fx is not None else []
    got = {str(x["code"]) for x in rows if x.get("code") and str(x.get("svc") or "")[:10] == svc}
    return sorted(got | ({_code(f)} if f.get("procedure_code") else set()))


def _returned(f: dict, fx: dict | None, t: str) -> dict:
    payer = _payer(f)
    until = new_claim_day(f)
    now = first_now(f, fx)
    to = now["payer"] if now else None
    by = " inside its own filing limit" if now and now["kind"] != "medicare" else f" by {day(until)}" if until else ""
    items = to_fix(f, fx)
    fix, says = "; ".join(x["fix"] for x in items), _all_said(items)
    if not fix and fx is not None and f.get("signal") in ("DENIED_CODING", "DENIED_MISSING_MODIFIER", "EM_BUNDLED_NO_MODIFIER"):
        from .story import _corrected_change
        fix = _low(_corrected_change(f, fx, tail=False))
    hosp = _carc(f) == "B9" and "GW" not in _mods(f)
    if hosp:
        fix = f"add modifier GW to {_code(f)} if the visit had nothing to do with the terminal illness" + (f"; {fix}" if fix else "")
    # one that came on paper goes the same way electronically, with whatever else the answer asks for
    paper = "M117" in remarks(f)
    head = (f"{_cap(fix)}, then send {to or payer} a new claim{' electronically' if paper else ''}{by}" if fix else
            f"Send {to or payer} a new claim electronically{by}" if paper else
            f"Fix what the remark codes name ({', '.join(sorted(remarks(f) - {'MA130'})) or 'see the remittance'}) and send {to or payer} a new claim{by}")
    placed = "MA114" in remarks(f) and "MA130" not in remarks(f) and not S.unprocessable(f)
    why = (f"{payer} refused this one ({says})" if placed else
           f"{payer} {'returned this one without a decision (MA130): it' if 'MA130' in remarks(f) else 'refused this one: it'} came on paper, and Medicare takes "
           "claims electronically only (M117)" + (f"; {says}" if says else "") if paper else
           f"{payer} returned this one without a decision (MA130)" + (f": {says}" if says else ""))
    steps = []
    if now:
        steps.append(f"EMA now lists {to} as the first payer: the new claim goes there, never to {payer} again. {_went_already(now)}")
    again = again_words(f, fx)
    if again:
        steps.append(f"{again.replace('refused it', 'returned it')}: the new claim has to change what it names, or it comes back again.")
    steps += [w for x in items if x["key"] == "modifier" for w in x["know"]]
    steps.append("Send it from EMA through the clearinghouse as a new claim (frequency 1) and keep the acceptance report. "
                 + ("Each Medicare contractor takes only its own states' claims, by where the service was done." if placed else
                    "Medicare made no decision on this claim, so nothing can be appealed or reopened, and it takes no corrected claims."))
    return {"do": f"{head}. {why}.",
            "line": f"{_cap(fix)}, then send Medicare a new claim within a year of the service: it returned this one without a decision (MA130)."
                    if fix else "Send Medicare a new claim electronically within a year of the service: this one came on paper (M117)." if paper else None,
            "steps": steps, "needs": _note_for(f, items), "who": "Coder, then the biller" if _coded(items) else "Biller", "until": until,
            "basis": "Original Medicare takes a claim for one calendar year from the day of service (42 CFR 424.44)", "packet": False}


NO_PLAN = re.compile(r"UNKN|CONFIRM", re.I)     # (some remittances fill the right payer's name with "unknown", or "confirm with the patient")


def _plans_seen(f: dict, fx: dict | None) -> tuple[list[str], str | None]:
    """The payers on file for the item's bill besides the one that refused it: (their groups, the name its remittance gives
    as the right payer)."""
    if fx is None:
        return [], None
    names, told = set(), None
    from .settled import same_company
    for ln in fx["ema"]["lines"]:
        for k in ("primary_payer", "secondary_payer"):
            if ln.get(k):
                names.add(S._grp_kind(str(ln[k]))[0])
    for x in S.own_rows(fx):
        if x.get("corrected") and not NO_PLAN.search(str(x["corrected"])):
            told = str(x["corrected"]).strip()
    others = sorted(n for n in names if n and n not in ("Unknown", "Patient", "Self Pay") and not same_company(n, f.get("payer_group")))
    return others, told


def _still_to_find(f: dict, fx: dict | None) -> tuple[list[str], str | None, dict | None]:
    """_plans_seen without the plan that answered the visit first, and that plan's answer (second_payer.behind): a claim sent to it again comes back as
    a copy, so it is not the plan that is still to be billed."""
    from . import second_payer
    from .settled import same_company
    others, told = _plans_seen(f, fx)
    had = second_payer.behind(dict(fx, item=f)) if fx is not None else None
    if not had or not (had["paid"] or had["share"]):
        return others, told, None
    first = S._grp_kind(str(had["first"]))[0]
    return [n for n in others if not same_company(n, first)], told, had


def _contract(fx: dict | None) -> str:
    """The Medicare Advantage contract the remittance gives for the right plan (CMS's number: a letter and four digits), with the company known
    to run it (codes.MA_CONTRACTS): a plan's legal name alone ("TESTCARE HEALTH PLAN") is in nobody's list of insurers (29 Dec 2026)."""
    from . import codes
    ids = {str(x.get("corrected_id") or "").strip().upper() for x in S.own_rows(fx) if x.get("corrected")} if fx is not None else set()
    one = next((i for i in sorted(ids) if re.fullmatch(r"[HRE]\d{4}", i)), None)
    who = codes.MA_CONTRACTS.get(one or "")
    return "" if not one else (f" (Medicare Advantage contract {one}: {who}'s)" if who else f" (Medicare Advantage contract {one}: the eligibility check "
                                                                                             "names the company that runs it)")


def _plan_said(fx: dict, plan: str) -> str:
    """A payer EMA lists (its group) as the page names it: the company's own name, as EMA writes it, where the group stands for many."""
    raw = next((str(ln[k]) for ln in fx["ema"]["lines"] for k in ("primary_payer", "secondary_payer") if ln.get(k) and S._grp_kind(str(ln[k]))[0] == plan), None)
    return S.name_words(raw, plan)


def _plan_listed(f: dict, fx: dict | None) -> tuple[str | None, bool]:
    """The one other plan EMA lists for the item's visit (its group), and whether EMA has it pay before the payer that refused. (None, False) where EMA
    lists none, or several and no single one of them first."""
    if fx is None:
        return None, False
    from .settled import same_company
    at: dict[str, set] = {"primary_payer": set(), "secondary_payer": set()}
    for ln in fx["ema"]["lines"]:
        for place, names in at.items():
            group = S._grp_kind(str(ln[place]))[0] if ln.get(place) else None
            if group and group not in ("Unknown", "Patient", "Self Pay") and not same_company(group, f.get("payer_group")):
                names.add(group)
    for place in ("primary_payer", "secondary_payer"):
        if at[place]:
            return (next(iter(at[place])), place == "primary_payer") if len(at[place]) == 1 else (None, False)
    return None, False


def _only_behind_medicare(f: dict, fx: dict | None, plan: str) -> bool:
    """Whether EMA lists this insurer for the item's visit only behind Medicare, the payer that refused the claim as another plan's: it
    pays what Medicare leaves, and takes no claim first. A Medicare Advantage plan stands in for Medicare whatever its place in EMA."""
    if fx is None or not _medicare(f):
        return False
    def at(place: str) -> bool:
        return any(S._grp_kind(str(ln[place]))[0] == plan for ln in fx["ema"]["lines"] if ln.get(place))
    return at("secondary_payer") and not at("primary_payer") and S._grp_kind(plan)[1] != "medicare_advantage"


def sent_to(fx: dict | None, plan: str | None) -> str | None:
    """The day the refused claim itself went out to this plan, by the claim files sent (the last send before the item's answer),
    else None: a plan's processor answers under its own name (rows 190 and 194: the page said to send the claim to the plan it
    had just gone to). With no claim file on hand it is None, and the step says to check."""
    if fx is None or not plan:
        return None
    from .settled import same_company
    answer = str(fx["item"].get("payment_date") or "")[:10]
    sends = [s for s in fx.get("s837") or [] if s.get("date") and s["date"] <= answer]
    last = max(sends, key=lambda s: s["date"], default=None)
    return last["date"] if last and same_company(S._grp_kind(str(last.get("payer") or ""))[0], plan) else None


def plan_limit(f: dict, plan: str | None) -> tuple[str | None, str]:
    """The last day this plan takes a first claim for the item's service, by the filing table's rule of its own (codes.own_filing_rule),
    and the rule's words; (None, "") for a plan the table only guesses about. The hand check of 29 Dec 2026: a federal employees' plan
    takes a claim until December 31 of the next year, two days away, and the page and the list named no day for it."""
    from . import codes
    grp, kind = S._grp_kind(str(plan or ""))
    rule = codes.own_filing_rule(grp, kind) if plan else None
    end = codes.window_end(str(f.get("service_date") or "")[:10], rule) if rule else None
    return end, rule["label"] if end else ""


MEDICARES_YEAR = "Original Medicare takes a claim for one year from the day of service; another plan's own limit is often shorter"


# the limits plans commonly set for a first claim, in days from the day of service, for a plan whose own is not on file: the claim goes by the
# next one still ahead (the first two are those of codes.FILING_DEFAULTS; a year is Original Medicare's and the longest one on file)
USUAL_LIMITS = (90, 180, 365)
USUAL_WORDS = {90: "the shortest limit plans commonly set for a first claim, 90 days from the day of service",
               180: "the 90 days many plans give for a first claim have passed, and others give 180 days from the day of service",
               365: "the 90 and 180 days many plans give for a first claim have passed, and some give a year from the day of service"}
NOT_KNOWN = ": the right plan's own limit is not confirmed"


def _usual_day(f: dict, days: int) -> str | None:
    svc = S._d(f.get("service_date"))
    return None if not svc else new_claim_day(f) if days == 365 else S._add(svc.isoformat(), days)      # (a calendar year, as Medicare counts it)


def _may_be_medicare(f: dict, sure: bool) -> bool:
    """Whether the right plan may still be Original Medicare: not where the plan is named (`sure`), and not where Medicare itself says a
    managed care plan had the patient that day, or that its coverage was not in effect."""
    return not sure and not (_medicare(f) and _carc(f) in ("24", "26", "27", "200"))


def _plans_day(f: dict) -> bool:
    """Whether the item's own day is that of the right plan (states.decide), not of the payer that refused the claim."""
    from . import codes
    words = str(f.get("deadline_basis") or "")
    return bool(f.get("appeal_deadline")) and (NOT_KNOWN in words or words in (MEDICARES_YEAR, NEW_CLAIM_YEAR) or any(words == r["label"] for r in codes.FILING_RULES))


def refusers_day(f: dict) -> tuple[str | None, str]:
    """(the last day to dispute the refusal with the payer that gave it, its words): the item's own, or, once a run has dated the item by the
    right plan's day (states.decide), that payer's window from its remittance."""
    from . import codes
    pay, words = str(f.get("payment_date") or "")[:10], str(f.get("deadline_basis") or "")
    if not pay or f.get("appeal_deadline") and not _plans_day(f):
        return str(f.get("appeal_deadline") or "")[:10] or None, words
    r = codes.appeal_rule(f.get("payer_group"), f.get("payer_kind"), **codes.rule_facts(f))
    return codes.window_end(pay, r), codes.rule_at(pay, r)["label"]


def plan_ends(f: dict, plan: str | None) -> tuple[str | None, str]:
    """The day nothing is left to send this plan: its own limit where a source confirms it, else the longest plans commonly set, a year."""
    from . import codes
    own, words = plan_limit(f, plan)
    guess = codes.unconfirmed_until(str(f.get("service_date") or "")[:10], codes.own_filing_rule(*S._grp_kind(str(plan or "")))) if own else None
    return (own, words) if own and not guess else (_usual_day(f, USUAL_LIMITS[-1]), USUAL_WORDS[USUAL_LIMITS[-1]] + NOT_KNOWN)


def _right_plan_until(f: dict, t: str, plan: str | None = None, sure: bool = False) -> tuple[str | None, str | None]:
    """The day to send the right plan its claim by: the named plan's own limit (plan_limit), else the next of the limits plans commonly set
    (USUAL_LIMITS), (None, None) once a year has passed. While the plan has to be found, the refusing payer's own last day counts where it
    is sooner: it can still be asked about its answer. A visit of 83 days before said "282 days" by Medicare's year, though its remittance
    named another plan (29 Dec 2026)."""
    own, words = plan_limit(f, plan)
    if own:
        return (own, words) if own >= t else (None, None)
    n = next((n for n in USUAL_LIMITS if (_usual_day(f, n) or "") >= t), None)
    if not n:
        return None, None
    d, basis = _usual_day(f, n), MEDICARES_YEAR if n == 365 and _may_be_medicare(f, sure) else USUAL_WORDS[n] + NOT_KNOWN
    theirs, words = refusers_day(f) if not plan else (None, "")
    return (theirs, words) if theirs and t <= theirs < d else (d, basis)


def second_by(f: dict, fx: dict, plan: str, today: str | None = None) -> tuple[str | None, str]:
    """(The day to send a second insurer the claim by, a sentence about its limit): the day only where its own rule gives one that is still ahead. A
    limit nobody confirmed is named as the usual one, never as a day the claim is lost on (usual_limit)."""
    from .settled import payer_limit
    t = S._today(today)
    end, _words, sure = payer_limit(fx, plan)
    if not end or not sure:
        return None, "Its own time limit is not on file, so send it now."
    if end < t:
        return None, f"Its limit ended on {day(end)}: ask for an exception, with the first insurer's remittance as the reason it is late."
    return end, f"It takes the claim until {day(end)}."


def _hurry(f: dict, t: str, plan: str) -> str:
    """" now" where no day left can be trusted: the plan's own limit has passed, or its limit is not on file and the 90 days many plans give have."""
    own, _words = plan_limit(f, plan)
    return "" if (own or _usual_day(f, USUAL_LIMITS[0]) or "") >= t else " now"


def _limit_step(f: dict, t: str, refused: str, plan: str | None = None, sure: bool = False) -> str:
    own, words = plan_limit(f, plan)
    ask = f"ask for an exception and send this refusal as proof the claim went out in time to {refused}."
    if own:
        return f"{_poss(plan)} own filing limit counts: it {'takes' if own >= t else 'took'} a first claim for this visit until {day(own)} ({words}). Past it, {ask}"
    (short, half, year), med = [_usual_day(f, n) for n in USUAL_LIMITS], _may_be_medicare(f, sure)
    lead = "The right plan's own filing limit counts, from the day of service"
    if not short:
        return f"{lead}. Past it, {ask}"
    if year < t:
        return f"{lead}: the year {'Original Medicare gives' if med else 'some plans give'}, the longest one, ended on {day(year)}. Send it now, {ask}"
    longest = f"Original Medicare takes a claim until {day(year)}, one year from the service" if med else f"some give a year, until {day(year)}"
    if half < t:
        when = f"the 90 days many plans give and the 180 days others give have passed ({day(short)} and {day(half)}), so send it now. {longest[:1].upper()}{longest[1:]}"
    elif short < t:
        when = f"many plans give only 90 days, which ended on {day(short)}, so send it now. Others give 180 days, until {day(half)}, and {longest}"
    else:
        when = f"many plans give only 90 days, so send it by {day(short)} to be safe. Others give 180 days, and {longest}"
    return f"{lead}: {when}. Past that, {ask}"


def _wrong_payer(f: dict, fx: dict | None, t: str) -> dict:
    payer, svc = _payer(f), day(f.get("service_date"))
    others, told, _had = _still_to_find(f, fx)
    behind = [n for n in others if _only_behind_medicare(f, fx, n)]
    others = [_plan_said(fx, n) for n in others if n not in behind]
    now = first_now(f, fx)
    target = told or (now["payer"] if now else others[0] if len(others) == 1 else None)
    codes = sorted(remarks(f) & WRONG_PAYER_REMARKS)
    until, basis = _right_plan_until(f, t, target, bool(target))
    now_ = _hurry(f, t, target)
    rail = "Railroad" in payer
    managed = _carc(f) == "24"
    why = (f"{payer} covers only railroad retirees, and says this claim is not its own" if rail else
           f"{payer} says a Medicare Advantage plan had the patient that day" if managed and _medicare(f) else
           f"{payer} says a managed care plan had the patient that day and pays for it" if managed else f"{payer} says this claim is not its to pay")
    if target:
        do = f"Send the claim to {target}{now_}: {why} {_named(f, fx, *codes)}."
        first = (f"{'The remittance names' if told else 'EMA now lists' if now else 'EMA lists'} {target}{_contract(fx) if told else ''} "
                 f"{'as the first payer' if now and not told else 'for this patient'}. "
                 f"Check that it was active on {svc} (an eligibility check). "
                 + (_went_already(now) if now and not told else "Check that no claim has gone to it yet."))
    else:
        do = f"Find the plan that covered the patient on {svc} and send it the claim: {why} {_named(f, fx, *codes)}."
        first = (f"Run an eligibility check for {svc}" + (f" (on this bill so far: {', '.join(others)})" if others else "")
                 + (": Medicare's own check names the Medicare Advantage plan and its member ID." if managed and _medicare(f) else
                    ": the state's Medicaid check names the managed care plan and its member ID." if managed and f.get("payer_kind") == "medicaid" else
                    ": Original Medicare, a Medicare Advantage plan or another insurer."))
        if behind:
            first += f" EMA lists {' and '.join(_plan_said(fx, n) for n in behind)} only behind Medicare: it pays what Medicare leaves, and takes no claim first."
    return {"do": do, "line": (("A Medicare Advantage plan had the patient that day: find it and send it the claim within its own limit." if _medicare(f) else
                                "A managed care plan had the patient that day: find it and send it the claim within its own limit.") if managed else
                               "Sent to the wrong payer: find the plan that covered the patient that day and send it the claim within its own limit."),
            "steps": [first, "Send it as a new claim (frequency 1) with the patient's member ID in that plan, and fix the plan in EMA so the next "
                             "claims go right.",
                      _limit_step(f, t, payer, target, bool(target)), f"Nothing to appeal with {payer}: it made no decision on the service."],
            "needs": [], "who": "Biller", "until": until, "basis": basis, "packet": False, "plan": target}


def _no_coverage(f: dict, fx: dict | None, t: str) -> dict:
    payer, svc = _payer(f), day(f.get("service_date"))
    others, _told, _had = _still_to_find(f, fx)
    why = NO_COVER_WORDS.get(_carc(f), "it did not cover the patient")
    now = first_now(f, fx) if _medicare(f) else None        # (another plan may be the one EMA lists, answering for it)
    if now and not now["sent"] and not now["claim"]:
        # EMA holds the plan that did cover the day, and nothing went to it: one claim with every service of the visit
        to, codes = now["payer"], visit_codes(f, fx)
        until, basis = _right_plan_until(f, t, to, True)
        return {"do": f"Send {to} one new claim for the whole visit of {svc}" + (_hurry(f, t, to) and ", now" or f", to reach it by {day(until)}")
                      + (f" ({', '.join(codes)})" if len(codes) > 1 else "")
                      + f": {payer} says {why} {_named(f, fx)}, and EMA now lists {to} as the first payer.",
                "line": "Coverage was not in effect that day: send the plan EMA now lists one new claim for the whole visit; do not bill the patient.",
                "steps": [f"Check that {to} was active on {svc} (an eligibility check). {_went_already(now)}",
                          "Put every service of the visit on that one claim (frequency 1), with the patient's member ID in that plan.",
                          f"Keep {_poss(payer)} remittance of {day(f.get('payment_date'))} with it: it proves the claim went out in time, to a plan that did "
                          "not cover the day.", _limit_step(f, t, payer, to, True),
                          "Do not bill the patient while another plan covered the day."],
                "needs": [f"{_poss(payer)} remittance of {day(f.get('payment_date'))}"], "who": "Biller", "until": until, "basis": basis, "packet": False,
                "plan": to}
    first = f"Run an eligibility check for {svc}, or ask the patient which insurance they had that day."
    went = sent_to(fx, others[0]) if len(others) == 1 else None
    others = [_plan_said(fx, n) for n in others]
    named = others[0] if len(others) == 1 and not went else None        # (the only other plan EMA holds, where nothing went to it)
    do = (f"Find the plan that covered the patient on {svc} and bill it" + (f" (EMA also holds {named} for them)" if named else "")
          + f": {payer} says {why} {_named(f, fx)}.")
    until, basis = _right_plan_until(f, t, named)
    if went:
        first += (f" The refused claim itself went to {others[0]} on {day(went)}, the only plan EMA holds, and {payer} answered it: do not send it "
                  "there again unless the check shows that plan was active.")
    elif others:
        first += f" EMA lists {', '.join(others)}: check whether it was active, and that this claim has not gone to it already."
    else:
        first += " EMA holds no other plan for this bill: do not send it to the same plan again unless the check shows it was active."
    steps = [first, "Send that plan a new claim (frequency 1) with the patient's member ID in it, and fix the plan in EMA.", _limit_step(f, t, payer, named)]
    if _group(f, fx) == "PR":
        steps.append(f"No plan covered that day: bill the patient, as {_poss(payer)} remittance says. If {payer} was in fact active that day, ask it to "
                     "reprocess the claim with the eligibility check as proof.")
    else:
        steps.append(f"If {payer} was in fact active that day, ask it to reprocess the claim with the eligibility check as proof. No plan covered the "
                     "day: let it go with that reason.")
    return {"do": do, "line": "Coverage was not in effect that day: find the plan that was active and bill it; bill the patient only if none was.",
            "steps": steps, "needs": [], "who": "Biller", "until": until, "basis": basis, "packet": False, "plan": named}


def _not_member(f: dict, fx: dict | None, t: str) -> dict:
    payer, svc = _payer(f), day(f.get("service_date"))
    others = [_plan_said(fx, n) for n in _still_to_find(f, fx)[0]]
    until, basis = _right_plan_until(f, t)
    return {"do": f"Check the patient's insurance for {svc}: {payer} does not find them as its member {_named(f, fx)}.",
            "line": "The payer does not find the patient as its member: check the member ID, name and birth date, or bill the plan that covered the day.",
            "steps": [f"Run an eligibility check with {payer} for {svc}: name, birth date and member ID as on the card.",
                      f"They were its member: put the right details on the claim and {correction(f, fx, t)['clause']}.",
                      "They were not: find the plan that covered the day" + (f" (EMA lists {', '.join(others)})" if others else "")
                      + " and send it a new claim. " + _limit_step(f, t, payer)],
            "needs": [], "who": "Biller", "until": until, "basis": basis, "packet": False}


def _share_not_covered(f: dict, fx: dict | None, t: str) -> dict:
    """A plan that comes second refused, as outside its benefits, the share the payer before it left. That payer took the service as it was billed, so neither the
    visit's note nor a modifier answers this: the patient's plan pays such a share or it does not (1 Jan 2027: three pages asked for the note beside a surgery)."""
    from .second_payer import never_the_patients
    sh, payer, owed = S._ev(f)["second_share"], _payer(f), usd(f.get("shortfall_cents"))
    first, what = S.group_words(sh.get("first_payer"), "the first payer"), sh.get("share") or "share"
    dis = dispute_day(f, fx, t)
    nobody = fx is not None and (S.medicaid_member(fx) == "yes" or never_the_patients(fx))
    end = "let it go with that reason: nobody may bill this patient" if nobody else f"the {what} is the patient's, so bill them {owed}"
    paid = f"paid {usd(sh['first_paid_cents'])} and " if (sh.get("first_paid_cents") or 0) > 0 else ""
    return {"do": f"Ask {payer}" + (f" by {day(dis)}" if dis else "") + f" whether the patient's plan pays the {what} {first} left ({owed}): it refused it as not "
                  f"covered {_named(f, fx)}. If it does not, {end}.",
            "line": f"Ask whether the patient's plan pays the {what} the first insurer left. If it does not, {'let it go' if nobody else 'bill the patient'}.",
            "steps": [f"{first} answered first, on {day(sh.get('first_paid_on'))}: it {paid}left {owed}, the {what}. So the service is not in question, and no visit note is needed.",
                      "Look up the member's benefits for that day on the portal, or call: does the plan pay what another insurer left?",
                      f"It does: ask {payer} to work the claim again as the second insurer, with {whose(first)} remittance.",
                      f"It does not: {end}."],
            "needs": [], "who": "Biller", "until": dis, "packet": False}


def _hospice(f: dict, fx: dict | None, t: str) -> dict:
    payer, code, svc = _payer(f), _code(f), day(f.get("service_date"))
    until = new_claim_day(f)
    related = (f"The visit was for the terminal illness: the hospice pays for it, not {'Medicare' if _medicare(f) else payer}. Bill the hospice if "
               f"you have an agreement with it, or let it go.{_no_bill(f, fx)}")
    if _medicare(f):
        if "GW" in _mods(f):
            dis = dispute_day(f, fx, t)
            return {"do": "File a redetermination with the note" + (f" by {day(dis)}" if dis else "") + f": {payer} refused {code} because the "
                          f"patient was in hospice {_named(f, fx)}, though GW on the claim says the visit had nothing to do with the terminal illness.",
                    "line": "File a redetermination with the note showing the visit had nothing to do with the terminal illness.",
                    "steps": [related], "needs": [f"the visit note of {svc} showing a problem unrelated to the terminal illness"],
                    "who": "Biller", "until": dis, "packet": True}
        cor = correction(f, fx, t)
        reopen = cor["until"] if cor["way"] == "reopening" else None
        can = bool(reopen)
        do = (f"Read the note: if the visit had nothing to do with the terminal illness, ask {payer} for a reopening to add modifier GW to {code}"
              + (f", by {day(reopen)}" if can else "") + f". The patient was in hospice that day {_named(f, fx)}." if can else
              f"Read the note: if the visit had nothing to do with the terminal illness, file a redetermination asking for modifier GW on {code}. The "
              f"patient was in hospice that day {_named(f, fx)}.")
        steps = [f"Ask for it on {_portal(f)} or by phone, and write its number in Mark sent." + (cor["hurry"] if can else "")
                 + (f" If it asks for a new claim instead, send one with GW on {code} by {day(until)}." if until and until >= t else ""), related]
        return {"do": do, "line": "If the visit had nothing to do with the terminal illness, ask Medicare for a reopening to add modifier GW.",
                "steps": steps, "needs": [], "who": "Coder, then the biller", "until": reopen if can else None,
                "basis": "a Medicare reopening to correct a claim, within a year of the remittance (42 CFR 405.980)" if can else None, "packet": False}
    can = bool(until and until >= t)
    return {"do": "Bill Original Medicare" + (f" by {day(until)}" if can else "") + f", with modifier GW on {code} if the visit had nothing to do with "
                  f"the terminal illness: the patient was in hospice that day, and Original Medicare pays such care, not {payer} {_named(f, fx)}.",
            "line": "Bill Original Medicare with modifier GW: while a member is in hospice it pays for care unrelated to the terminal illness.",
            "steps": ["Send it as a new claim (frequency 1) to the Medicare contractor, with the patient's Medicare ID and this refusal on file.",
                      related] + ([] if can else [f"Original Medicare's year for a claim ended on {day(until)}: let it go."] if until else []),
            "needs": [], "who": "Biller", "until": until if can else None,
            "basis": "Original Medicare takes a claim for one calendar year from the day of service (42 CFR 424.44)" if can else None, "packet": False}


def _place(f: dict, fx: dict | None, t: str) -> dict:
    payer, code, svc = _payer(f), _code(f), day(f.get("service_date"))
    cor, dis = correction(f, fx, t), dispute_day(f, fx, t)
    slide = bool(PATHOLOGY.match(code))
    how = (f"ask {payer} for a reopening that bills" if cor["way"] == "reopening" else "send a corrected claim that bills" if cor["way"] == "corrected" else
           "ask for the claim to be reprocessed as")
    split = (f"There was one: {how} only the reading of the slide, {code}-26"
             + (f", by {day(cor['until'])}" if cor["until"] and cor["way"] in ("reopening", "corrected") else "")
             + ". The rest (the technical part) is the facility's to pay you under your agreement with it." if slide else
             f"There was one: {how} {code} with the place of service where the patient was staying (31 for a skilled nursing stay, 21 for a hospital), so "
             f"{payer} pays the clinician's part. The rest is the facility's.")
    return {"do": f"Find out whether the patient was staying in a hospital or nursing facility on {svc}: {payer} says it pays the facility for "
                  f"{code}, not the practice {_named(f, fx, 'M97')}.",
            "line": "Find out whether the patient was in a hospital or nursing facility that day: the payer says it pays the facility for this service.",
            "steps": ["Run an eligibility check for the day, or ask the patient or the facility.", split,
                      f"There was none: {dispute_words(f)}" + (f" by {day(dis)}" if dis else "") + ", with the note showing the service was done in the "
                      "office and the check showing no stay."],
            "needs": [f"the note of {svc} showing where the service was done", "the eligibility check showing no facility stay that day"],
            "who": "Biller", "until": dis, "packet": True}


def _document(f: dict, fx: dict | None, t: str) -> dict:
    payer = _payer(f)
    r = remarks(f)
    num = _claim_number(fx)
    codes = sorted(r & (DOCUMENT_RARCS | EOB_RARCS))
    goes_by = lacks_the_answer(f, fx)       # (a supplement goes by the answer of the payer before it, and has not named the paper)
    eob = goes_by or bool(r & EOB_RARCS) and not r & DOCUMENT_RARCS
    bills = [CLAIM_PAPERS[c] for c in sorted(r & set(CLAIM_PAPERS))]
    papers = eob_words(f) if eob else _listed([*([] if bills and not r & DOCUMENT_RARCS - set(CLAIM_PAPERS) else [
        record_words(f) + (", with the photos" if "N929" in r else "")]), *bills])
    named = [DOCUMENT_WORDS[c] for c in sorted(r & DOCUMENT_RARCS)]
    said = "a document" if goes_by else "the other insurer's answer (its EOB)" if eob else _listed(named) or "a document"
    lacks = PAPER_SAID.get(_carc(f)) if goes_by or not eob and not named else None
    more = ["It does not say which paper it lacks. A Medicare supplement pays by the answer of the insurer before it, so that goes first: the visit's note goes only if "
            "its letter asks for it."] if goes_by else []
    # whose EOB it is, where the files say so: the payer that answered first, by its name (the read of 29 Dec 2026)
    first = first_payers_answer(f, fx) if eob and not f.get("_eob") else None
    if first:
        papers = (f"{_poss(first['payer'])} remittance of {day(first['on'])} (its EOB: what it allowed, paid and left)" if first["on"] and not first.get("posted")
                  else f"{_poss(first['payer'])} EOB for this service (what it allowed, paid and left)")
    others, told = _plans_seen(f, fx) if eob and not first and not f.get("_eob") else ([], None)
    nobody = eob and not first and not f.get("_eob") and fx is not None and not _medicare(f) and not others and not told
    plan, says = S.name_words(told, told) if told else None, f"its remittance names {S.name_words(told, told)}" if told else ""
    if others and not plan:
        # EMA's own record names it (30 Dec 2026: a surgery's claim, the largest refused so, asked for "the other insurer's EOB" while EMA listed that insurer)
        listed, before = _plan_listed(f, fx)
        if listed and before:
            told, plan = listed, _plan_said(fx, listed)
            says = f"EMA lists {plan}"
        elif listed:
            return _which_pays_first(f, fx, t, listed, codes)
    if plan:
        # that plan's answer is what it waits for: that plan's claim comes first
        from .settled import same_company
        papers = f"{_poss(plan)} EOB for this service (what it allowed, paid and left)"
        sent = max((str(s["date"])[:10] for s in fx.get("s837") or [] if s.get("date")
                    and same_company(S._grp_kind(str(s.get("payer") or ""))[0], S._grp_kind(str(told))[0])), default=None)
        lead = [f"A claim file went to {plan} on {day(sent)} and no answer of it is on file here: ask it for its answer first." if sent else
                f"No claim to {plan} is on file here: bill it first, and send its EOB when it answers."]
        more.append(f"The patient had no cover with {plan} that day: they have to tell {payer} so (its other-insurance form, or a call to the number on their "
                    "card). Then ask it to work the claim again.")
    elif eob and not first and not nobody:
        more.append(f"The patient has no other insurance: they have to tell {payer} so (its other-insurance form, or a call to the number on their "
                    "card). Then ask it to work the claim again.")
    elif r & DOCUMENT_RARCS == {"N706"}:
        # 'missing documentation' names no paper: it was the other insurer's EOB as often as the note
        more.append(f"N706 does not say which paper: {_poss(payer)} request letter or its portal does. If it wants the other insurer's EOB, send that; if it "
                    "wants the patient's other-insurance record put right, the patient has to do it with the plan.")
    dis = dispute_day(f, fx, t)
    until = str(S._later((f.get("_item") or f).get("appeal_deadline"), None) or "")[:10] or None
    until = until if until and until >= t else dis
    by = f" by {day(until)}" if until else ""
    if _medicare(f):
        do = (f"Send {payer} {papers} with a redetermination{' by ' + day(dis) if dis else ''}: "
              + (f"{says} as the plan that pays first" if plan else lacks or f"it asked for {said}") + f" {_named(f, fx, *codes)}.")
        steps = [f"File it on {_portal(f)} or by mail: a reopening takes no documents, and Medicare takes no faxed redeterminations."]
        until = dis
    else:
        do = (f"Send {payer} {papers}{by}: " + (f"{says} as the plan that pays first, and {payer}" if plan else f"{lacks}, and it" if lacks else
                                                f"it asked for {said} and")
              + f" pays nothing until {'the right one comes' if lacks else 'they come' if len(named) > 1 or SEVERAL.search(said) else 'it comes'} {_named(f, fx, *codes)}.")
        steps = ["Send it as the answer to its request for records (its portal's upload, or the fax number on the remittance)"
                 + (f", with claim number {num}" if num else ", with its claim number") + ". It is not a corrected claim: nothing on the claim changes.",
                 "Keep the confirmation, then check after two weeks that it arrived and the claim is being worked again."]
        if dis and dis > (until or ""):
            steps.append(f"If {payer} says it is too late for records, dispute the denial with the same papers by {day(dis)}.")
    wrong = diagnosis_remarks(f)
    if wrong:
        steps.append(f"It also says that {' and '.join(DIAGNOSIS_WORDS[c] for c in wrong)} ({', '.join(wrong)}): check it against the note at the same time"
                     + (f" (the claim sent {_went_with(fx)})" if _went_with(fx) else "") + ". It is wrong: correct it on the claim too.")
    steps = (lead if plan else []) + steps + more
    if nobody:
        # no remittance, no claim and no record of EMA's names another plan: there is no EOB to send yet
        return {"do": f"Find out which plan {payer} holds as the one that pays first, then send {payer} that plan's EOB{by}: it pays nothing until it comes "
                      f"{_named(f, fx, *codes)}, and no other plan is on file here.",
                "line": "Find out which plan the payer holds as the one that pays first, then send it that plan's EOB: no other plan is on file here.",
                "steps": [f"Ask {payer} (its portal or by phone) which plan it holds as first, then ask the patient whether they had that plan on "
                          f"{day(f.get('service_date'))}.",
                          f"They had it: bill that plan now, and send {payer} its EOB when it answers.",
                          f"They had no other plan that day: they have to tell {payer} so (its other-insurance form, or a call to the number on their card). Then ask "
                          "it to work the claim again.", *steps],
                "needs": [f"the other plan's EOB, or the patient's correction at {payer}"], "who": "Biller", "until": until, "packet": True}
    return {"do": do, "line": f"Send the payer the document it asked for ({said}) with its claim number.",
            "steps": steps, "needs": [papers], "who": "Biller", "until": until, "packet": True}


def _which_pays_first(f: dict, fx: dict, t: str, listed: str, codes: list[str]) -> dict:
    """The payer that got the claim first wants another insurer's EOB, and EMA lists that insurer (`listed`) only after it: there is no EOB to send until it
    is settled which of the two pays first, and each answer has a step of its own (30 Dec 2026)."""
    payer, plan, svc, dis = _payer(f), _plan_said(fx, listed), day(f.get("service_date")), dispute_day(f, fx, t)
    until = str(S._later((f.get("_item") or f).get("appeal_deadline"), None) or "")[:10] or None
    until = until if until and until >= t else dis
    ends, _rule = plan_limit(f, listed)
    medicare = S._grp_kind(listed)[1] == "medicare"
    turns = (" Medicare's rule turns on work: a plan from a job the patient or their spouse still had that day usually pays before Medicare, any other plan after it."
             if medicare else "")
    return {"do": f"Settle which plan pays first, {payer} or {plan}" + (f", by {day(until)}" if until else "")
                  + f": {payer} wants the other insurer's EOB and pays nothing until then {_named(f, fx, *codes)}, and EMA lists {plan} only as the second payer.",
            "line": "Settle which plan pays first: the payer that got the claim wants the other plan's EOB, and EMA lists that plan only as the second payer.",
            "steps": [f"Check both plans' eligibility for {svc}, and ask the patient which one is first.{turns}",
                      f"{plan} pays first: send it the claim as the first payer" + (f" by {day(ends)}" if ends and ends >= t else "")
                      + f", correct the order in EMA, and send {payer} its EOB when it answers.",
                      f"{payer} pays first: the patient has to tell it so (its other-insurance form, or a call to the number on their card). Then ask it to work the "
                      "claim again."],
            "needs": [f"which plan pays first on {svc}"], "who": "Front desk, then the biller", "until": until, "packet": False}


def _not_approved(f: dict, fx: dict | None, t: str) -> dict:
    """A drug or product refused as not approved by the FDA (114): its approval for what the note treats is the answer, never "check
    benefits" (the read of 24 Dec 2026)."""
    payer, code, svc, dis, cor = _payer(f), _code(f), day(f.get("service_date")), dispute_day(f, fx, t), correction(f, fx, t)
    ask = dispute_words(f)
    proof = f"proof that the product billed as {code} is approved by the FDA for the condition treated, the note of {svc} and the product's invoice with its NDC"
    return {"do": (f"{_cap(ask)} by {day(dis)} with {proof}" if dis else f"Let it go: {_no_dispute(f)}") + f": {payer} says it is not approved {_named(f, fx)}.",
            "line": f"{_cap(ask)} with proof that the FDA approves the product for the condition treated, the note and the invoice.",
            "steps": ["The approval is the product's own label or approval letter (its maker sends it): mark the use it is approved for, and the same diagnosis in the note.",
                      f"Another product was used than the one {code} stands for: correct the code and {cor['clause']}.",
                      f"The product is not approved for what the note treats: let it go with that reason.{_no_bill(f, fx)}"],
            "needs": [f"the note of {svc}", "the FDA approval or label of the product", "the product's invoice with its NDC"], "who": "Coder, then the biller",
            "until": dis, "packet": bool(dis)}


def _unsupported(f: dict, fx: dict | None, t: str) -> dict:
    """The record the payer has does not support the code (N163): the record that shows what the code stands for is the answer."""
    from . import surgery_days
    payer, code, svc, dis, cor = _payer(f), _code(f), day(f.get("service_date")), dispute_day(f, fx, t), correction(f, fx, t)
    ask, n, of = dispute_words(f), units_billed(f, fx), surgery_days.course(code)
    if of == "product":
        papers = (f"the application record of {svc}: the product's name and size, the {f'{n} units' if n > 1 else 'units'} used and what was thrown away, the size and place of "
                  "the wound, and the product's invoice or label")
    elif DRUG.match(code):
        papers = f"the record of {svc}: the drug's name, strength, dose and NDC, the {f'{n} units' if n > 1 else 'units'} billed, and its invoice"
    else:
        papers = f"{record_words(f)}, with each thing {code} stands for marked"
    return {"do": (f"{_cap(ask)} by {day(dis)} with {papers}" if dis else f"Let it go: {_no_dispute(f)}")
                  + f". {payer} says the record it has does not support {code} {_named(f, fx, 'N163')}.",
            "line": f"{_cap(ask)} with the record that shows what {code} stands for: the payer says the one it has does not support the code.",
            "steps": [f"Compare the record with what {code} stands for first. It shows another code: correct it and {cor['clause']}.",
                      "The record shows neither: let it go with that reason." + _no_bill(f, fx)],
            "needs": [papers], "who": "Coder, then the biller", "until": dis, "packet": bool(dis)}


def _said(x: dict) -> str:
    """The codes of an answer that is not the item's own: '(CO-97 with M144, of Jul 9, 2026)'."""
    rem = x.get("rarc") or []
    return f"({x['grp']}-{x['carc']}" + (f" with {' and '.join(rem)}" if rem else "") + (f", of {day(x['on'])}" if x.get("on") else "") + ")"


def takeback_window(f: dict, tb: dict) -> dict:
    """The dispute window of a payment taken back after the item's own answer: the payer's own rule, from the takeback's day."""
    from .codes import appeal_rule, legal_deadline, rule_facts, window_end
    r = appeal_rule(f.get("payer_group"), f.get("payer_kind"), **rule_facts(f))
    return {"payment_date": tb["back_on"], "appeal_deadline": window_end(tb["back_on"], r), "legal_deadline": legal_deadline(tb["back_on"], r),
            "deadline_basis": r.get("label")}


def _taken_back(f: dict, fx: dict | None, t: str) -> dict:
    tb = taken_back(f, fx) or {}
    payer, code = _payer(f), _code(f)
    # the item's own day while it is ahead (the day the whole page and its state show); past it, the window the takeback opened,
    # where the item's own answer is older than the payment
    dis = dispute_day(f, fx, t) or (dispute_day(dict(f, _item=None, **takeback_window(f, tb)), fx, t) if tb["since"] else None)
    said = tb.get("said")
    if said:
        # the payer's newest answer after the takeback gives another reason than the item's: that one leads
        f = dict(f, carc=said["carc"], carc_group=said["grp"], rarc=",".join(said["rarc"]) or None)
    same = tb["since"] or tb["back_on"] == str(f.get("payment_date") or "")[:10]
    all_ = claim_taken_back(f, fx)
    why = f"it paid {_listed(all_['codes']) if all_ else code} {paid_when(dict(tb, paid=all_['paid']) if all_ else tb)}, {_back_whole(tb)}" + (
        "" if same else f" on {day(f.get('payment_date'))}")
    ask = "file a redetermination" if _medicare(f) else "dispute the takeback"
    r = remarks(f)
    review = (" The remark N432 says a recovery audit decided it: get the auditor's results letter first (Medicare's contractor for it, or the plan's audit "
              "unit), and answer what that letter found." if "N432" in r else
              " The remark N421 says a review organization decided it: get that decision first." if "N421" in r else "")
    named = _said(said) if said else _named(f, fx)
    by = f" by {day(dis)}" if dis else ""
    proof = f"{_poss(tb.get('as') or payer)} remittance of {day(tb['on'])} that paid the line"
    if _carc(f) == "29":
        # it paid the claim, so it had it: its own payment proves the filing
        got = f" (it shows the claim received on {day(tb['received'])})" if tb.get("received") else ""
        return {"do": f"{_cap(ask)}{by}: {payer} now says the claim came too late {named}, but {why}. It had the claim then, and its own payment is the proof.",
                "line": "The payer paid this line, then took the payment back as filed too late: dispute the takeback, with its own payment as the proof.",
                "steps": [f"Attach {proof}{got}. The filing limit counts from the service to the first claim, never to a later one.",
                          "Only a claim that truly first reached it after the limit is lost: let it go then, and do not bill the patient.",
                          "Post the takeback in EMA, so the line shows open."],
                "needs": [proof], "who": "Biller", "until": dis, "packet": True}
    back = f"{_poss(payer)} takeback of {day(tb['back_on'])}"
    if _carc(f) in S.COVERAGE_LAPSE_CODES and not (_carc(f) in S.NOT_A_MEMBER_CARCS and waits_for_patient(f)):
        # no cover with this payer that day: whoever did cover it pays, and the takeback is why the claim reaches them late
        # (a dependent's form still to fill in, 32 with N375, is a question to the member, as in kind())
        svc = day(f.get("service_date"))
        return {"do": f"Find the plan that covered the patient on {svc} and send it the claim now, with {back} as the reason it is late: {why} {named}.",
                "line": f"Find the plan that covered the patient on {svc} and send it the claim now, with the takeback as the reason it is late.",
                "steps": ["Ask the patient for every insurance card they had that day, and check each plan's eligibility for it.",
                          f"{payer} did cover that day: {ask}{by} with the proof of coverage and its own payment of {day(tb['on'])}.",
                          "No plan covered that day: " + ("bill the patient, the remittance puts the amount on them (PR)." if _group(f, fx) == "PR" else
                                                          "let it go, or bill the patient only where the remittance puts the amount on them."),
                          "Either way post the takeback in EMA, so the line shows open."],
                "needs": [f"{_poss(payer)} remittance of the takeback"], "who": "Biller", "until": dis, "packet": False}
    if "MA04" in r:
        # the reason is known: it wants the answer of the plan it holds as the first payer, and no visit note is that (the comparison of
        # 24 Dec 2026: two takebacks disputed with the note, beside the remark that asks for the other plan's answer)
        return {"do": f"Find out which plan {payer} holds as the one that pays first, then send {payer} that plan's answer{by}: {why} {named}.",
                "line": "The payer took its payment back because it holds another plan as the one that pays first: find that plan, and send the payer its answer.",
                "steps": [f"Ask {payer} (its portal or by phone) which plan it holds as first and what it still needs, then ask the patient whether they had that "
                          f"plan on {day(f.get('service_date'))}.{review}",
                          f"They had it: bill that plan now, with {back} as the reason the claim is late, and send {payer} its EOB when it answers.",
                          f"They did not: have the patient correct their other insurance with {payer}, then ask it to work the claim again.",
                          "Either way post the takeback in EMA, so the line shows open."],
                "needs": [f"the other plan's EOB, or the patient's correction at {payer}"], "who": "Biller", "until": dis, "packet": False}
    if waits_for_patient(f) or _carc(f) in INJURY_CARCS:
        # the reason is known, and only the patient can answer it: nothing is disputed before that
        got = (_injury if _carc(f) in INJURY_CARCS else _missing)(f, fx, t)
        return dict(got, do=f"{got['line']} {_cap(why)} {named}.", steps=[*got["steps"], "Either way post the takeback in EMA, so the line shows open."], until=dis)
    if _carc(f) in ("", "45", "253"):
        return {"do": f"Ask {payer} for the reason in writing, then {ask}{by}: {why}, and its remittance gives no reason for it{' ' + named if named else ''}.",
                "line": "The payer paid this line and took the payment back with no reason: ask for the reason in writing, then dispute the takeback.",
                "steps": [f"Look for {_poss(payer)} letter about the takeback; else ask on its portal or by phone for the reason, the letter's date and a "
                          f"reference number.{review}",
                          f"No reason, or a wrong one: {ask} with {record_words(f)} and {_poss(payer)} own payment of {day(tb['on'])}.",
                          "The reason is right: fix what it names, or let it go. Either way post the takeback in EMA, so the line shows open."],
                "needs": [record_words(f), proof], "who": "Biller", "until": dis, "packet": True}
    from . import surgery_days
    called = surgery_days.modifier_for(f, fx)
    if called:
        # the payer paid it before it had the surgery beside it on file: the modifier that surgery calls for is the answer (the read of
        # 24 Dec 2026: "ask why" on five takebacks a missing 24, 25 or 79 explains)
        cor = correction(f, fx, t)
        return {"do": f"{_cap(called['change'])}, then {cor['clause']}: {why} {named}.",
                "line": f"The payer paid this line, took the payment back and refused it. {_cap(called['change'])}, then {cor['clause']}.",
                "steps": cor["steps"] + [f"The line was right as it was billed: {ask}{by} with {record_words(f)} and {_poss(payer)} own payment of {day(tb['on'])}.",
                                         f"{called['else']} Either way post the takeback in EMA, so the line shows open."],
                "needs": [record_words(f), proof], "who": "Coder, then the biller", "until": cor["until"] or dis, "packet": cor["way"] == "dispute"}
    return {"do": f"Ask {payer} why it took its payment back, then {ask}{by}: {why} {named}.",
            "line": "The payer paid this line, took the payment back and refused it: ask why, then dispute the takeback.",
            "steps": [f"Look for {_poss(payer)} letter about the takeback, or ask on its portal or by phone what changed since it paid.{review}",
                      f"The reason is wrong: {ask} with {record_words(f)} and {_poss(payer)} own payment of {day(tb['on'])}.",
                      "The reason is right: fix what it names, or let it go. Either way post the takeback in EMA, so the line shows open."],
            "needs": [record_words(f), proof], "who": "Biller", "until": dis, "packet": True}


def _left_off(f: dict, fx: dict | None, t: str) -> dict:
    lo = left_off_59(f, fx) or {}
    payer, code = _payer(f), _code(f)
    cor, dis = correction(f, fx, t), dispute_day(f, fx, t)
    if lo.get("sister"):
        add = lo["mod"]
        why = f"{payer} paid {code} of {day(lo['sister'])} for the same patient with {add} on it, and this one went out without"
        when = ""
    elif lo.get("main"):
        add = lo["mod"]
        why = f"{lo['main']}, the code it adds to, went out with {add} on the same claim, and {code} did not"
        when = ""
    else:
        add = "59 or XS"
        why = "it went out with no modifier saying it was separate from the day's other services" + (
            f", and {payer} says {_all_said([_modifier_asked(f, fx)])}" if names_a_modifier(f) else "")
        when = " if the note shows another lesion, site or specimen than the day's other services"
    how = (f"ask {payer} for a reopening to add modifier {add} to {code}" if cor["way"] == "reopening" else
           f"add modifier {add} to {code} and {cor['clause']}")
    do = f"{_cap(how)}{when}" + (f", by {day(cor['until'])}" if cor["way"] == "reopening" and cor["until"] else "") + f": {why} {_named(f, fx)}."
    steps = list(cor["steps"])
    if dis:
        steps.append(f"Appeal only if that is refused: {dispute_words(f)} with the note by {day(dis)}.")
    if when:
        beside = _other_codes(f, fx)
        steps.append((f"Services on file that day besides it: {', '.join(beside)}. " if beside else
                      f"No other service of that day is on file here: ask {payer} which one it counted {code} in. ")
                     + "Same lesion or specimen: let it go.")
    return {"do": do, "line": f"{_cap(how)}{when}." + (" Appeal only if that is refused." if dis else ""), "steps": steps,
            "needs": [record_words(f)], "who": "Coder, then the biller", "until": cor["until"] or dis, "packet": False}


def _if_silent(f: dict, fx: dict | None) -> str:
    """What is left where the patient never answers: what the insurer before this one left on them, never the whole charge this remittance puts
    there; the whole of it only where no other insurer answered and the remittance puts it on them (PR)."""
    if _group(f, fx) != "PR":
        return "bill them only where the remittance puts the amount on the patient."
    share = S.patient_share(fx) if fx is not None else {}
    if share.get("first") and share["left"] > 0:
        return f"bill the patient the {usd(share['left'])} that {share['first'][0]['group']} left on them, not the whole charge."
    return "bill the patient, the remittance puts the amount on them (PR)."


# what the payer takes the visit for (its reason), and who pays for that: 19 at work, 20 by somebody's liability, 21 in a car
INJURY_WORDS = {"19": ("a work injury", "workers' compensation"), "20": ("an injury somebody else answers for", "that person's or business's liability insurance"),
                "21": ("a car accident", "the car's no-fault insurance")}


def _injury(f: dict, fx: dict | None, t: str) -> dict:
    """The payer leaves the visit to another kind of insurance, for an injury (INJURY_WORDS). Only the patient can say whether it was one, so they are
    asked before anybody is billed or anything is disputed (30 Dec 2026: four services an insurer had paid, and took back so, were on no list)."""
    payer, svc, dis = _payer(f), day(f.get("service_date")), dispute_day(f, fx, t)
    was, pays = INJURY_WORDS[_carc(f)]
    return {"do": f"Ask the patient whether the visit of {svc} was for {was}. {payer} says {pays} pays for it {_named(f, fx)}.",
            "line": f"Ask the patient whether the visit was for {was}.",
            "steps": [f"It was not: the patient has to tell {payer} so (the form it sent them, or a call to the number on their card). Then ask {payer} to work the "
                      "whole claim again (its portal or by phone).",
                      f"It was: get that insurance's name, its address and the claim number from the patient{' or their employer' if _carc(f) == '19' else ''}, and send it "
                      f"the claim with the note of {svc} now: its own filing limit counts.",
                      f"{payer} has the patient's answer and still refuses: {dispute_words(f)} with that answer and the note by {day(dis)}." if dis else "",
                      f"They do not answer: {_if_silent(f, fx)}"],
            "needs": [], "who": "Front desk, then the biller", "until": dis, "packet": False}


def _missing(f: dict, fx: dict | None, t: str) -> dict:
    """What the remarks say was missing or wrong, a modifier too, put right and sent the way this payer takes it (point 3 of the read)."""
    payer, items = _payer(f), to_fix(f, fx)
    if not items:
        # (refused for its modifier by a reason and remarks this module has no words for)
        change, know = likely_modifier(f, fx)
        items = [{"key": "modifier", "codes": [_carc(f)], "says": "the modifier does not go with the code", "fix": change, "know": know}]
    cor, dis = correction(f, fx, t), dispute_day(f, fx, t)
    if "N704" in remarks(f) and not _medicare(f):
        # (the payer's own words: no appeal of this answer, a corrected claim may go)
        cor = {"way": "corrected", "clause": "send a corrected claim", "until": cor["until"], "steps": [
            f"Send it from EMA as a corrected claim: frequency 7, with {_poss(payer)} own claim number for the one it refused, every other line unchanged. Ask it first "
            "until when it takes one: it says this answer takes no appeal, only a corrected claim (N704)."]}
    says = _all_said(items)
    if waits_for_patient(f):
        # only the patient can answer it: no claim is corrected
        fix = _cap(next(x["fix"] for x in items if x["key"] == "patient_answers"))
        do, eob = fix, any(x["key"] == "first_payer" for x in items)
        # (the other insurer's answer is what it waits for: on file, it goes at once; else only the patient knows the plan)
        theirs = f.get("_eob") if eob else None
        first = first_payers_answer(f, fx) if eob and not theirs else None
        if theirs:
            do = f"Send {payer} {eob_words(f)}, and {_low(fix)}"
        elif first:
            do = (f"Send {payer} {_poss(first['payer'])} " + (f"remittance of {day(first['on'])} (its EOB: what it allowed, paid and left)"
                                                              if first["on"] and not first.get("posted") else "EOB for this service (what it allowed, paid and left)")
                  + f", and {_low(fix)}")
        silent = "" if theirs else _if_silent(f, fx)
        form = "N375" in remarks(f)
        return {"do": f"{do}. {payer} says {says}.", "line": f"{fix}.",
                "steps": [f"Ask {payer} which form it needs and where it goes; the member who holds the policy fills it in." if form else
                          f"Ask {payer} what it asked the patient for, and when: most often their other insurance, or an accident."]
                + ([f"They have another plan that pays first: bill that plan first where no claim went to it, and send {payer} its EOB. They have none: they "
                    f"have to tell {payer} so."] if eob and not first and not theirs else [])
                + [f"When they have answered it, ask {payer} to work the whole claim again (its portal or by phone)."]
                + ([f"They do not answer: {silent}"] if silent else []),
                "needs": [], "who": "Biller", "until": dis, "packet": False}
    fix = _cap(_change(items))
    steps = [w for x in items for w in x["know"]] + cor["steps"]
    times, on = times_refused(f, fx), ", ".join(sorted(_mods(f)))
    if dis and cor["way"] in ("corrected", "check") and sent_with_it_before(f, fx, items):
        # correcting it once more is the one thing that has not worked: the claim that carried the modifier is the argument
        from .codes import EM_CODES
        note = "visit note" if _code(f) in EM_CODES else "note"
        said = _named(f, fx, *(c for c in items[0]["codes"] if c != _carc(f)))
        return {"do": f"{payer} refused {_code(f)} {times} times for a missing modifier {said}, with {on} on it each time: do not send it again as it was. "
                      f"If the {note} supports {on}, {dispute_words(f)} with the note by {day(dis)}, and show it {on} on the claim.",
                "line": f"The payer refused it {times} times for a missing modifier, with {on} on it each time: {dispute_words(f)} with the note, and show it {on} on the claim.",
                "steps": [f"The note calls for another modifier: {_low(fix)} and {cor['clause']}.", *(w for x in items for w in x["know"]), *cor["steps"]],
                "needs": _note_for(f, items), "who": "Coder, then the biller", "until": dis, "packet": True}
    if "N704" in remarks(f):
        steps.append("The claim was right as it went out: ask the payer by phone or on its portal what it found wrong. A letter of appeal changes nothing here.")
    elif wrong_period(f) and {x["key"] for x in items} == {"modifier"}:
        pass                    # (no note supports it: the modifier can never stand on that code)
    elif dis and cor["way"] in ("corrected", "reopening") and {x["key"] for x in items} == {"modifier"}:
        steps.append(f"The note supports the line as it was billed: do not send the same claim again, {dispute_words(f)} with the note by {day(dis)}.")
    elif dis and cor["way"] in ("corrected", "reopening"):
        steps.append(f"If the claim already carried it as it should, do not send the same claim again: {dispute_words(f)} by {day(dis)}, with a copy "
                     "of the claim that shows it.")
    return {"do": f"{fix}, then {cor['clause']}. {payer} says {says}.", "line": f"{fix}, then {cor['clause']}.",
            "steps": steps, "needs": _note_for(f, items), "who": "Coder, then the biller" if _coded(items) else "Biller", "until": cor["until"],
            "packet": cor["way"] == "dispute"}


def one_a_day(f: dict, fx: dict | None) -> bool:
    """Refused as more units or days than the payer accepts, with one unit on the line, or beside another day of the code the payer paid: the days
    are what it counted, never the units of this one. The page and its letter both ask here."""
    billed = {x.get("units") for x in S.own_rows(fx) if x.get("code") == _code(f)} - {None, ""} if fx is not None else set()
    return bool(paid_day(f, fx) or billed and all(float(u) <= 1 for u in billed if str(u).replace(".", "", 1).isdigit()))


def _units(f: dict, fx: dict | None, t: str) -> dict:
    payer, code, svc = _payer(f), _code(f), day(f.get("service_date"))
    cor, dis, p = correction(f, fx, t), dispute_day(f, fx, t), paid_day(f, fx)
    ask = dispute_words(f)
    if dis and one_a_day(f, fx):
        return {"do": f"{_cap(ask)} by {day(dis)} with the record that shows why {code} was needed again on {svc}: {payer} says it is more units or days than it "
                      f"accepts {_named(f, fx, 'N362')}" + (f", and {_paid_words(f, p)}" if p else "") + ".",
                "line": f"{_cap(ask)} with the record that shows why {code} was needed again that day: the payer says it is more units or days than it accepts.",
                "steps": ["The record has to show what was found that day, what was done, and why it could not wait or be left out."]
                + ([_attach_paid(f, p)] if p else []) + ([replaced_words(f, fx, cor)] if paid_again(f, fx) else [])
                + [f"The service was not needed again, or the units were wrong: correct the number and {cor['clause']}, or let it go."],
                "needs": [record_words(f)], "who": "Coder, then the biller", "until": dis, "packet": True}
    return {"do": f"Compare the units billed for {code} with the note of {svc}: {payer} says the number is more than it accepts for one day "
                  f"{_named(f, fx, 'N362')}. If the number was wrong, correct it and {cor['clause']}"
                  + (f"; if it was right, {ask} with the record of each unit by {day(dis)}." if dis else "."),
            "line": f"Compare the units billed with the note. Wrong number: correct it. Right: {ask} with the record of each unit.",
            "steps": cor["steps"] + ["The record has to show each unit: how many tests, lesions or doses, where, and why that many were needed."],
            "needs": [record_words(f)], "who": "Coder, then the biller", "until": dis, "packet": True}


def _unrelated(f: dict, fx: dict | None, t: str) -> dict:
    """79 refused as not going with a code that repairs or closes nothing (a biopsy, a destruction): for a new lesion inside an
    earlier surgery's post-op period 79 is the modifier, so the payer's record of that surgery is the question first."""
    payer, code, svc = _payer(f), _code(f), day(f.get("service_date"))
    cor, dis = correction(f, fx, t), dispute_day(f, fx, t)
    ask = dispute_words(f)
    from . import surgery_days
    ar = surgery_days._around(f, fx)
    if not ar["earlier"]:
        # no surgery on file whose period covers the day: 79 answers nothing here until one is found (the read of 24 Dec 2026: "79 is right"
        # on days no follow-up period was running)
        from .codes import EM_CODES, GLOBAL_DAYS
        other = [x["code"] for x in ar["day"]] or [c for c in _other_codes(f, fx) if c in GLOBAL_DAYS and c not in EM_CODES]
        sep = f" (with 59 or XS instead, if the note shows another lesion or site than the day's {', '.join(other[:3])})" if other else ""
        return {"do": f"Look in the chart for an earlier surgery whose follow-up period {svc} falls in: none is on file here, and that is what 79 on {_billed(f)} "
                      f"is for. There is none: send {code} without 79{sep}, and {cor['clause']}. {payer} says the modifier does not go with the code "
                      f"{_named(f, fx)}.",
                "line": f"Look in the chart for the earlier surgery 79 answers: none is on file here. There is none: send {code} without 79, and {cor['clause']}.",
                "steps": cor["steps"] + ["There is one, by the same surgeon or one of the same group and specialty: 79 is right for a new lesion"
                                         + (f". {_cap(ask)} with the note by {day(dis)}, naming that surgery." if dis else ".")],
                "needs": [f"{record_words(f)}, showing the lesion was a new one"], "who": "Coder, then the biller", "until": cor["until"] or dis,
                "packet": cor["way"] == "dispute"}
    # 79 speaks to the surgeon's own follow-up period, or that of one of the same group and specialty. Who did the earlier surgery decides
    # which request comes first (the second read of 24 Dec 2026: seven pages headed "79 is right" above a step that took it off)
    ones = [x for x in ar["earlier"] if x.get("same")]
    what = surgery_days._earlier_names(ones or ar["earlier"])
    planned = (f"The note shows another modifier belongs on {code} (58 for a step planned at that surgery): change it and {cor['clause']}.")
    if ones:
        return {"do": f"Modifier 79 is right for a new lesion on {_billed(f)}: the same clinician did {what}, whose follow-up period {svc} falls in. "
                      + (f"{_cap(ask)} with the note by {day(dis)}, naming that surgery" if dis else f"Let it go: {_no_dispute(f)}")
                      + f". {payer} says the modifier does not go with the code {_named(f, fx)}.",
                "line": f"79 is right for a new lesion in the follow-up period of {what}, by the same clinician: {ask} with the note.",
                "steps": ["Do not send the same line again: it would be refused the same way.", " ".join([planned, *cor["steps"]])],
                "needs": [f"{record_words(f)}, showing the lesion was a new one"], "who": "Biller", "until": dis, "packet": bool(dis)}
    by_other = any(x.get("same") is False for x in ar["earlier"])
    day_codes = [x["code"] for x in ar["day"]] or [c for c in _other_codes(f, fx) if c in surgery_days.GLOBAL_DAYS and c not in surgery_days.EM_CODES]
    sep = f" (with 59 or XS instead, if the note shows another lesion or site than the day's {', '.join(day_codes[:3])})" if day_codes else ""
    return {"do": f"Check who did {what}, whose follow-up period {svc} falls in: 79 on {_billed(f)} is only for the same surgeon, or one of the same group and "
                  f"specialty" + (", and another clinician did it" if by_other else "") + f". Not of that specialty: send {code} without 79{sep}, and "
                  f"{cor['clause']}. {payer} says the modifier does not go with the code {_named(f, fx)}.",
            "line": f"Check who did {what}: 79 is only for the same surgeon, or one of the same group and specialty. Another specialty: send {code} without 79, "
                    f"and {cor['clause']}.",
            "steps": cor["steps"] + ["The same surgeon, or one of the same group and specialty: 79 is right for a new lesion"
                                     + (f". {_cap(ask)} with the note by {day(dis)}, naming that surgery." if dis else "."), planned],
            "needs": [f"{record_words(f)}, showing the lesion was a new one"], "who": "Coder, then the biller", "until": cor["until"] or dis,
            "packet": cor["way"] == "dispute"}


def filed_before(f: dict, fx: dict | None) -> dict | None:
    """The refusing payer's own earlier answer of the service, under any reason but late filing: {'on', 'received', 'pccn'}, else None. It
    had the claim by then, so that remittance proves the filing (row by row, the read of 24 Dec 2026: 'appeal only with the
    clearinghouse's report', beside the payer's own answer of the month before)."""
    if fx is None:
        return None
    from .settled import same_company
    keys, answer = set(S._service_keys(f)), str(f.get("payment_date") or "9999")[:10]
    got = [x for x in fx["r835"]["rows"] if x.get("line_key") and (x.get("svc"), x.get("code")) in keys and x["status"] != "22"
           and str(x.get("date") or "9999")[:10] < answer and same_company(S.row_group(x)[0], f.get("payer_group"))
           and not any(c == "29" for _g, c, _a in list(x.get("adj") or []) + list(x.get("cadj") or []))]
    x = min(got, key=lambda x: str(x["date"]), default=None)
    return {"on": str(x["date"])[:10], "received": str(x.get("received") or "")[:10] or None, "pccn": x.get("pccn")} if x else None


def filed_elsewhere(f: dict, fx: dict | None) -> dict | None:
    """Another payer that had this bill before the refusing one did, and refused it: {'payer', 'filed', 'on'}, else None. That refusal is
    what an appeal over late filing rests on; the claim did not reach the refusing payer in time (the read of 24 Dec 2026)."""
    if fx is None:
        return None
    from .settled import same_company
    keys, answer = set(S._service_keys(f)), str(f.get("payment_date") or "9999")[:10]
    got = [x for x in fx["r835"].get("bill_rows") or fx["r835"]["rows"] if x.get("line_key") and (x.get("svc"), x.get("code")) in keys and x["status"] != "22"
           and S.row_group(x)[0] not in ("", "Unknown") and not same_company(S.row_group(x)[0], f.get("payer_group"))
           and str(x.get("date") or "9999")[:10] < answer and not (x.get("paid") or 0) and not (x.get("allowed") or 0)]
    x = min(got, key=lambda x: str(x["date"]), default=None)
    return {"payer": S.row_words(x), "filed": str(x.get("received") or "")[:10] or None, "on": str(x["date"])[:10]} if x else None


def _late(f: dict, fx: dict | None, t: str) -> dict:
    """A claim refused as filed too late: only proof of the first filing answers it. The payer's own earlier answer is the best
    one, then the clearinghouse's report of the first send."""
    payer, svc = _payer(f), str(f.get("service_date") or "")[:10]
    tp = S.timely_proof(f, fx) if fx is not None else {}
    lim, dis = tp.get("limit"), dispute_day(f, fx, t)
    limit = f" The first-filing limit was {day(lim)} ({S._short_label(tp.get('label'))})." if lim else ""
    by = f" by {day(dis)}" if dis else ""
    ask = "send the claim again with the proof" if S.no_appeal(f) else f"{dispute_words(f)}{by}"
    let_go = 'Let go with the reason "lost to timely filing" (provider liability: do not bill the patient)'
    line = "Find the clearinghouse's acceptance report of the first claim: only proof of the first filing answers a late claim."
    why = f"{payer} says the claim came too late {_named(f, fx)}"
    before = filed_before(f, fx)
    had = (before["received"] or before["on"]) if before else None
    if before and (dis or S.no_appeal(f)) and (not lim or had <= lim):
        num = f", claim number {before['pccn']}" if before.get("pccn") else ""
        return {"do": f"{_cap(ask)}: {why}, but it answered an earlier claim for this service itself on {day(before['on'])}"
                      + (f" (received {day(before['received'])})" if before["received"] else "") + f". That remittance is the proof.{limit}",
                "line": "The payer answered an earlier claim for this service itself: dispute the late-filing refusal with that remittance as the proof.",
                "steps": [f"Attach {_poss(payer)} remittance of {day(before['on'])}{num}, and ask it to take the later claim as a correction of that one: the "
                          "limit counts to the first claim, never to a later one.",
                          f"Work the reason that first answer gave too: {payer} will go back to it."],
                "needs": [f"{_poss(payer)} remittance of {day(before['on'])}"], "who": "Biller", "until": dis, "packet": True}
    first_other = filed_elsewhere(f, fx)
    if first_other and (dis or S.no_appeal(f)):
        o = first_other["payer"]
        return {"do": f"{_cap(ask)}: {why}, but the claim was first filed with {o}" + (f" on {day(first_other['filed'])}" if first_other["filed"] else "")
                      + f", which refused it on {day(first_other['on'])}. That refusal is the ground, with the day the right payer was found.{limit}",
                "line": "The claim was first filed with another payer, which refused it: dispute the late-filing refusal with that payer's remittance.",
                "steps": [f"Attach {_poss(o)} remittance of {day(first_other['on'])}, and ask {payer} to count its limit from that day (many payers do for a claim "
                          "first sent to another one; its provider manual says how long).",
                          f"Never say that the claim reached {payer} in time: it did not. {payer} does not count from the other payer's answer: {_low(let_go)}."],
                "needs": [f"{_poss(o)} remittance of {day(first_other['on'])}"], "who": "Biller", "until": dis, "packet": True}
    from .detect import payer_company
    ours = payer_company(f.get("payer_group"))
    sends = sorted({s["date"] for s in (fx or {}).get("s837") or [] if s.get("date") and s["date"] >= svc and S._837_payer(s)[1] in ("", ours)})
    seen = [w for w in (f"the claim files show it first sent on {day(sends[0])}" if sends else None,
                        f"EMA's claim-status export shows it first sent on {day(tp['submitted'])}" if tp.get("submitted") else None,
                        f"the payer first received it on {day(tp['received'])}" if tp.get("received") else None) if w]
    first = min([d for d in (sends[:1] + [tp.get("received"), tp.get("submitted")]) if d], default=None)
    report = "the clearinghouse's acceptance report (277CA) of the first claim"
    went = min([d for d in (sends[:1] + [tp.get("submitted")]) if d], default=None)
    got = tp.get("received")
    if lim and went and went <= lim and got and got > lim and (dis or S.no_appeal(f)):
        # sent in time and received after the limit: the day it was sent proves nothing by itself
        return {"do": f"{_cap(ask)} only with a clearinghouse acceptance report (277CA) dated {day(lim)} or before: {why}. The claim was first sent on {day(went)}, "
                      f"but {payer} first received it on {day(got)}, after the limit.{limit}", "line": line,
                "steps": [f"The report has to show that {payer} took the claim by {day(lim)}: that it was sent by then is not enough.",
                          f"No report shows it: {_low(let_go)}."],
                "needs": [f"the clearinghouse's acceptance report dated {day(lim)} or before"], "who": "Biller", "until": dis, "packet": True}
    if first and lim and first <= lim and (dis or S.no_appeal(f)):
        return {"do": f"{_cap(ask)} with {report}: {why}, but {' and '.join(seen)}, inside the limit.{limit}", "line": line,
                "steps": [f"The report has to show that {payer} took the claim, not only that it was sent.",
                          f"No report shows it: {_low(let_go)}."],
                "needs": [report], "who": "Biller", "until": dis, "packet": True}
    # (the words a biller knows this answer by, kept: "On file: ..., after the limit", "No earlier submission is on file")
    late = first and lim and first > lim
    on_file = (f" On file: {' and '.join(seen)}{', after the limit' if late else ''}.{limit}{' No earlier submission is on file.' if late else ''}" if seen else limit)
    return {"do": f"Find the clearinghouse's acceptance report of the first claim for {day(svc)}: {why}, and only proof of the first filing answers that."
                  f"{on_file} With it, {ask}. Without it, {let_go}.", "line": line,
            "steps": [f"The report shows it reached {payer} in time: {ask}, with the report.", f"No report, or it shows a late claim: {_low(let_go)}."],
            "needs": [report], "who": "Biller", "until": dis, "packet": False}


def _same_answer(f: dict, fx: dict | None) -> list[str]:
    """The claim's other lines of the day whose whole charge the payer took the same way, by code: one request asks for all."""
    if fx is None:
        return []
    svc, code = str(f.get("service_date") or "")[:10], _code(f)
    rows = list(fx["r835"]["rows"]) + list(fx["r835"].get("day_rows") or [])
    return sorted({str(x["code"]) for x in rows if x.get("code") and x["code"] != code and x.get("claim_key") == f.get("claim_key") and x["status"] != "22"
                   and str(x.get("svc") or "")[:10] == svc and not (x.get("paid") or 0) and not (x.get("allowed") or 0) and (x.get("charge") or 0) > 0
                   and sum(a or 0 for _g, c, a in x.get("adj") or [] if c == "45") >= x["charge"]})


def _unnamed_drug(f: dict, fx: dict | None, t: str) -> dict:
    """A drug billed under an unlisted code (J3490) and left unpaid: the payer cannot price it, or tell it from the injection, without
    its name, dose, drug code and price; a rate to look up or modifier 59 answers nothing (the read of 24 Dec 2026)."""
    payer, code, cor, dis = _payer(f), _code(f), correction(f, fx, t), dispute_day(f, fx, t)
    by = f" by {day(dis)}" if dis else ""
    ask = ("file a redetermination" if _medicare(f) else "send a payment reconsideration") + by
    did = "allowed nothing for it" if _carc(f) == "45" else "counted it in another service"
    papers = "the drug's name, strength, dose given, National Drug Code and invoice"
    return {"do": f"Tell {payer} which drug {code} was: the code fits any drug without one of its own, and {payer} {did} {_named(f, fx)}. "
                  f"{ask[0].upper()}{ask[1:]} with {papers}.",
            "line": f"Tell the payer which drug it was: {papers}.",
            "steps": ["Look the drug up in the visit note and on the invoice first.",
                      f"It has a code of its own: put that code on the claim and {cor['clause']}.", *cor["steps"],
                      "It was only part of the injection (a local anesthetic, the fluid it was mixed with): let it go."],
            "needs": ["the drug's invoice", "the record of the injection: drug, strength, dose, lot"], "who": "Biller", "until": dis, "packet": True}


def _unpriced(f: dict, fx: dict | None, t: str) -> dict:
    """The whole charge written down as the contract's reduction, nothing allowed, no other reason: the payer has to price it."""
    payer, code, svc = _payer(f), _code(f), day(f.get("service_date"))
    others, dis = _same_answer(f, fx), dispute_day(f, fx, t)
    hmo = f.get("signal") == "HMO_ZERO_ALLOWED"
    was = _changed_from(f)
    changed = f" (billed as {was}, answered as {code})" if was else ""
    every = " and ".join([code] + others) if len(others) < 2 else ", ".join([code] + others[:-1]) + " and " + others[-1]
    ask = "file a redetermination" if _medicare(f) else "send a payment reconsideration"
    by = f" by {day(dis)}" if dis else ""
    from . import surgery_days
    want = surgery_days.calls_for(f, surgery_days._around(f, fx)) if surgery_days._is_visit(f) else []
    never, usual = S._ev(f).get("payer_has_no_rate"), int(f.get("expected_cents") or 0)
    rate = "" if never or others or not usual else f" (about {usd(usual)} by what it allows for the code elsewhere)"
    if want and not hmo:
        # beside a procedure that takes a visit in, the note with its modifiers is what answers a $0 price; whether a rate is loaded
        # comes after it (the second comparison of the pages with the hand read, 24 Dec 2026)
        told = surgery_days._visit(f, fx, t)
        return {**told, "steps": [*([f"{surgery_days._and(others)} of the same claim {'was' if len(others) == 1 else 'were'} answered the same way: one request covers them all."]
                                    if others else []), *(x for x in told["steps"] if x),
                                  f"{payer} says it counted the visit in nothing, and has no rate for {code}: ask it to price the visit by its fee schedule{rate}{by}."
                                  + (" Do not bill the patient: the payer put the amount on the practice (CO)." if _group(f, fx) == "CO" else "")]}
    from . import second_payer
    before = second_payer.behind(fx) if fx is not None and not hmo and not _medicare(f) else None
    if before and before["share"] > 0:
        # (the plan pays second: what it owes is what the first one left, by no rate of its own, as the letter asks: answer_letters._unpriced)
        first, left = str(before["first"]), f"{usd(before['share'])}" + (f" of {before['of']}" if before.get("of") else "")
        return {"do": f"Send {payer} {_poss(first)} remittance of {day(before['on'])}{by} and ask it, as the second payer, for the {left} {first} left: {payer} took "
                      f"the whole charge of {code} as the contract's reduction {_named(f, fx)}, as if nobody had paid before it.",
                "line": "Send the payer the first insurer's remittance and ask it to pay what that one left: it took the whole charge as the contract's reduction.",
                "steps": ["It says nothing is left by its own rules: ask which one, and let it go only if the patient's plan says so."
                          + (" Do not bill the patient: the payer put the amount on the practice (CO)." if _group(f, fx) == "CO" else "")],
                "needs": [f"{_poss(first)} remittance of {day(before['on'])}"], "who": "Biller", "until": dis, "packet": True}
    if hmo:
        return {"do": f"Ask {payer} why {code} of {svc} was priced at $0{changed}: it wrote the whole charge down and allowed nothing {_named(f, fx)}."
                      + (f" No good reason: {ask}{by}." if dis else ""),
                "line": f"Ask the payer why it was priced at $0. No good reason: {ask}.",
                "steps": ["Ask whether the member's HMO pays the practice a fixed sum a month that covers the code, and whether the contract holds that. It does: let it go.",
                          *([f"Ask why the code was changed from {was} to {code}: the note decides which one stands."] if changed else []),
                          f"It does not, and its fee schedule has a rate: {ask}{by}."],
                "needs": [f"{_poss(payer)} fee schedule for {code}"], "who": "Biller", "until": dis, "packet": True}
    return {"do": f"Ask {payer} to price {every} of {svc}: it took the whole charge as the contract's reduction {_named(f, fx)}, allowed nothing and gave no "
                  "other reason." + (" One request covers them all." if others else ""),
            "line": f"Ask the payer to price it: it took the whole charge as the contract's reduction and allowed nothing. Then {ask}.",
            "steps": [f"Look the claim up on {_poss(payer)} portal, or call: does its fee schedule have a rate for {every}, for this clinician and this place? "
                      "Nothing allowed often means that no rate is loaded.",
                      f"It has a rate{rate}: {ask}{by} asking for {'them' if others else 'it'}"
                      + (f", with a remittance on which it paid {code}." if not never else f". No remittance on file shows it paying {code}, so quote its fee schedule."),
                      "It has none: the agreement says what it pays for a code with no rate (often a share of the charge). Ask for that; let it go only if the "
                      "agreement pays nothing for it."
                      + (" Do not bill the patient: the payer put the amount on the practice (CO)." if _group(f, fx) == "CO" else "")],
            "needs": [f"{_poss(payer)} fee schedule for {every}"], "who": "Biller", "until": dis, "packet": True}


def _counted_elsewhere(f: dict, fx: dict | None, t: str) -> dict:
    """'Furnished by another provider' (B20) or 'already paid for the same or a like service in this time frame' (M86), with no
    surgery of the patient on file here: which provider's service it counted is the question, and only the payer can say."""
    payer, code, svc = _payer(f), _code(f), day(f.get("service_date"))
    dis, cor = dispute_day(f, fx, t), correction(f, fx, t)
    codes = sorted(remarks(f) & COUNTED_REMARKS)
    ask = dispute_words(f)
    from .codes import EM_CODES
    mod = "24" if code in EM_CODES else "79"
    return {"do": f"Ask {payer} which provider's service it counted for {code} of {svc}, of what day and under which claim: it says that service was already "
                  f"paid {_named(f, fx, *codes)}.",
            "line": "Ask the payer which provider's service it counted, and of what day: it says the service was already paid.",
            "steps": [f"It counted another practice's service: {ask} with the note showing that {code} was done here" + (f", by {day(dis)}." if dis else "."),
                      f"It counted a surgery of this practice that {svc} follows: add {mod} where the note shows another problem, and {cor['clause']}. Care after "
                      "that surgery is in its payment: let it go.",
                      "It counted this same service, paid on another claim: find that payment in EMA, and let this one go as a duplicate.",
                      *cor["steps"], "Do not bill the patient: it is not a benefit the plan leaves out."],
            "needs": [record_words(f)], "who": "Biller", "until": dis, "packet": False}


def _level(f: dict, fx: dict | None, t: str) -> dict:
    payer, code, svc = _payer(f), _code(f), day(f.get("service_date"))
    dis, cor = dispute_day(f, fx, t), correction(f, fx, t)
    ask, papers = dispute_words(f), record_words(f)
    return {"do": f"Have the coder compare the note of {svc} with {code}: {payer} says what it has does not support the service as billed {_named(f, fx)}. "
                  + (f"The note supports {code}: {ask} with it by {day(dis)}. " if dis else "") + f"It supports another code: change it and {cor['clause']}.",
            "line": f"Have the coder compare the note with the code. It supports the code: {ask} with the note. It supports another: correct the code.",
            "steps": [f"The note has to show what {code} stands for (size, site, depth, number, or the work of the visit): mark those lines for the payer."]
            + cor["steps"] + ["The note supports neither: let it go."],
            "needs": [papers], "who": "Coder, then the biller", "until": dis, "packet": True}


def _visit_level(f: dict, fx: dict | None, t: str) -> dict:
    """CO-186 on an office visit: the payer changed its level. The note answers it, never the place it was given (the read of 24 Dec 2026)."""
    payer, code, svc, dis = _payer(f), _code(f), day(f.get("service_date")), dispute_day(f, fx, t)
    return {"do": f"Check that the note of {svc} supports {code} by the time written down or by the medical decision making: {payer} changed the level of the "
                  f"visit {_named(f, fx)}." + (f" It does: {dispute_words(f)} with the note by {day(dis)}." if dis else ""),
            "line": f"Check that the note supports the level billed. It does: {dispute_words(f)} with the note. It does not: let it go.",
            "steps": ["Mark for the payer the problems, the data and the risk behind the decision making, or the total time of that day.",
                      "The note supports only the level it paid: let it go with that reason."],
            "needs": [record_words(f)], "who": "Coder, then the biller", "until": dis, "packet": True}


def _level_of_care(f: dict, fx: dict | None, t: str) -> dict:
    """CO-186: the payer says the level of care (where it was done) is not the one it pays. A procedure at the surgery center
    (place of service 24) is a question of the place, never of the note's level."""
    payer, code, svc = _payer(f), _code(f), day(f.get("service_date"))
    dis, cor = dispute_day(f, fx, t), correction(f, fx, t)
    place = str((fx or {}).get("place") or S._ev(f).get("place") or "")
    center = place == "24"
    ask = dispute_words(f)
    billed = " (billed at the surgery center, place of service 24)" if center else f" (billed at place of service {place})" if place else ""
    return {"do": f"Check where {code} of {svc} was done against the place of service on the claim{billed}: {payer} says the level of care is not the one it "
                  f"pays for {_named(f, fx)}.",
            "line": "Check where it was done against the place of service on the claim: the payer says the level of care is not the one it pays for.",
            "steps": [(f"It was done at the surgery center: ask {payer} for its rule on where {code} may be done, then {ask}" if center else
                       f"The place on the claim is right: ask {payer} for its rule on where {code} may be done, then {ask}") + (f" by {day(dis)}" if dis else "")
                      + ", with the operative note and why it needed that place (size, site, bleeding risk, the patient's condition), and the approval if one was given.",
                      f"The place on the claim is wrong: correct it and {cor['clause']}. The surgery center's own claim has to say the same place.", *cor["steps"]],
            "needs": [record_words(f), "the approval for the place, if one was given"], "who": "Biller", "until": dis, "packet": True}


def _under_review(f: dict, fx: dict | None, t: str) -> dict:
    """The payer answered that the service was pending further review and nothing since is on file: its decision is what is missing (the reading of
    29 Dec 2026: the page asked for a corrected claim, though nothing was said to be wrong)."""
    payer, code, svc, dis, num = _payer(f), _code(f), day(f.get("service_date")), dispute_day(f, fx, t), _claim_number(fx)
    on = f" on {day(f.get('payment_date'))}" if f.get("payment_date") else ""
    return {"do": f"Ask {payer} for its decision on {code} of {svc}: its answer{on} says it still had the service under review {_named(f, fx)}, and no answer since "
                  "is on file.",
            "line": f"Ask {payer} for its decision on {code}: it still had the service under review, and no answer since is on file.",
            "steps": [f"Look it up on its portal, or call with the claim number it gave{f' ({num})' if num else ''}: what does the review still wait for, and until when does "
                      "it take it?",
                      f"It waits for papers: send {record_words(f)} the way it asks for them.",
                      "It has decided since: get that remittance or EOB and work the answer it gives.",
                      "Do not send the claim again while it is under review: the copy comes back as a duplicate."]
            + ([f"No decision comes: dispute this answer with the same papers before {day(dis)} ends."] if dis else []),
            "needs": [], "who": "Biller", "until": dis, "packet": False}


def _network(f: dict, fx: dict | None, t: str) -> dict:
    payer, code, svc = _payer(f), _code(f), day(f.get("service_date"))
    dis = dispute_day(f, fx, t)
    patients = _group(f, fx) == "PR"
    rules = " N130 points to the plan's own papers: its provider manual, or the member's benefits, say which providers count." if "N130" in remarks(f) else ""
    return {"do": f"Check whether the clinician and the practice were in the network of the patient's plan on {svc}: {payer} refused {code} as not given by a "
                  f"network provider {_named(f, fx, *(['N130'] if 'N130' in remarks(f) else []))}.",
            "line": "Check whether the clinician and the practice were in the network of the patient's plan that day.",
            "steps": [f"Ask {payer} for the network status of the plan on the patient's card, by the clinician's NPI and the practice's tax ID, for {svc}.{rules}",
                      f"In the network that day: ask {payer} to work the claim again as in network" + (f", by {day(dis)}" if dis else "")
                      + ", with the participation letter or its start date (credentialing has it), and every other claim it refused so.",
                      "The plan wants a referral from the primary care doctor: ask that office for one that covers the day, then send the claim with it.",
                      "Not in that plan's network: " + (f"bill the patient what {_poss(payer)} remittance puts on them, as the office's own policy says." if patients else
                                                       "let it go; do not bill the patient (the payer put the amount on the practice, CO).")],
            "needs": ["the participation letter or the network start date"], "who": "Credentialing coordinator, then the biller", "until": dis, "packet": False}


COURSE_NAMES = {"radiation": "radiation course", "light": "course of light treatments", "drug": "drug treatment", "product": "series of applications"}


def drugs_given(f: dict, fx: dict | None) -> list[str]:
    """The drugs billed with an injection that day, by the claim, EMA's lines and its A/R report (a remittance may name one by its NDC)."""
    svc = str(f.get("service_date") or "")[:10]
    got = set(_other_codes(f, fx))
    for x in list((fx or {}).get("r835", {}).get("bill_rows") or []) + S.own_rows(fx) if fx is not None else []:
        if str(x.get("svc") or svc)[:10] == svc:
            got |= {str(x.get("ocode") or "").upper()}
    for x in (((fx or {}).get("ema") or {}).get("lines") or []) + ((fx or {}).get("ar") or []):
        if str(x.get("svc") or svc)[:10] == svc:
            got |= {str(x.get("cpt") or "").split(" ")[0].upper()}
    return sorted(c for c in got if DRUG.match(c))


def _injection(f: dict, fx: dict | None, t: str) -> dict:
    """The giving of a drug refused as not authorized: the number belongs to the drug, and no authorization lists the injection (the read
    of 24 Dec 2026)."""
    payer, code, svc, dis, cor = _payer(f), _code(f), day(f.get("service_date")), dispute_day(f, fx, t), correction(f, fx, t)
    drugs = drugs_given(f, fx)
    drug = f"{' and '.join(drugs)}, the drug" if drugs else "the drug"
    ask = dispute_words(f)
    return {"do": f"Find {_poss(payer)} authorization for {drug} injected on {svc}, and {cor['clause'].replace(' with it ', ' with its number ')}"
                  + (" with its number" if cor["way"] in ("corrected", "reopening") else "")
                  + f": {payer} refused {code} as not authorized {_named(f, fx)}, and {code} is only the injection.",
            "line": f"Find the authorization for the drug injected that day and put its number on the claim: {code} is only the injection, which has none of its own.",
            "steps": cor["steps"] + ["One request covers every line of the visit refused so: the drug, the injection and the visit.",
                                     f"There is none: check on {_poss(payer)} list whether the drug needs one at all. It does not: {ask} with that list"
                                     + (f" by {day(dis)}" if dis else "") + ". It does: the letter needs the reason nobody asked in time; without one, let the drug and its "
                                     "injection go with that reason and tell the front desk.", "Do not bill the patient."],
            "needs": ["the authorization of the drug (its number, codes and dates)", f"the note of {svc} with the drug and its dose"],
            "who": "Referral coordinator, then the biller", "until": cor["until"] or dis, "packet": False}


def _visit_auth(f: dict, fx: dict | None, t: str) -> dict:
    """An office visit refused for no authorization: plans ask one for the drug or the procedure of the day, seldom for the visit, so
    nobody looks for the visit's own (the read of 24 Dec 2026)."""
    payer, code, svc, dis, cor = _payer(f), _code(f), day(f.get("service_date")), dispute_day(f, fx, t), correction(f, fx, t)
    beside = sorted({x.split("-")[0] for x in refused_beside(f, fx)} - {code} | set(drugs_given(f, fx)))
    what, ask = _listed(beside), dispute_words(f)
    go = f"{_cap(ask)} by {day(dis)}" if dis else _cap(cor["clause"].replace(" with it ", " "))
    return {"do": f"{go}: an office visit seldom needs an authorization of its own. {payer} refused {code} as not authorized {_named(f, fx)}"
                  + (f", with {what} given or done the same day" if beside else "") + ".",
            "line": f"{_cap(ask)}: an office visit seldom needs an authorization of its own. What was given or done that day may.",
            "steps": [f"Look {code} up on {_poss(payer)} list of services that need one (its portal). It is not there: say so in the letter, with the visit note"
                      + ("" if not beside else " (25 on the visit, where the note shows a problem of its own beside the day's other service)") + "."]
            + ([f"What may need the number is {what}: look for that authorization. It is there: send one corrected claim for the visit with its number."] if beside else [])
            + [f"The plan does want one for visits (some want a referral from the patient's own doctor): ask for it for {svc}. It cannot be had: let the visit go with that "
               "reason.", "Do not bill the patient."],
            "needs": [f"the visit note of {svc}"], "who": "Biller", "until": dis or cor["until"], "packet": bool(dis)}


def refusal_stands(f: dict) -> bool:
    """The payer's own published rule on file for this code (data/payer_code_rules.json) says that a refusal for no authorization stands
    where none listed it: then nobody asks for one after the fact, or to add the code to it (the read of 24 Dec 2026)."""
    from .rarely_paid import entry_for
    got = entry_for(f.get("payer_group"), _code(f), f.get("service_date")) or {}
    return bool(re.search(r"With no such authorization, a denial for no authorization \(CO-197\) stands", str(got.get("what_to_show") or "")))


def refused_beside(f: dict, fx: dict | None) -> list[str]:
    """The item's line and the others of its claim the payer refused for the same reason and paid nothing on: 'G6001', 'G6001-59'."""
    if fx is None:
        return []
    mine = {x["line_key"]: x for k in ("rows", "day_rows", "bill_rows") for x in fx["r835"].get(k) or [] if x.get("line_key") and x.get("code")
            and x.get("claim_key") == f.get("claim_key") and x.get("status") != "22"}.values()
    # (a drug the remittance names by its package number, the NDC's 11 digits, goes by the code it was billed with)
    return sorted("-".join([str(x.get("ocode") or x["code"]) if re.fullmatch(r"\d{10,11}", str(x["code"])) else str(x["code"]), *sorted(_set(x.get("modifiers")))]) for x in mine
                  if not (x.get("paid") or 0) and any(r == _carc(f) for _g, r, _a in x.get("adj") or []))


def _course(f: dict, fx: dict | None, t: str) -> dict:
    """No authorization for one day of a treatment given over many: the course has one authorization, and the payer paid other days of it.
    Never "get one after the fact" (the read of 24 Dec 2026, 36 rows)."""
    from . import surgery_days
    if INJECTION.match(_code(f)):
        return _injection(f, fx, t)
    payer, code, svc, dis = _payer(f), _code(f), str(f.get("service_date") or "")[:10], dispute_day(f, fx, t)
    name, ask, p = COURSE_NAMES[surgery_days.course(code) or "drug"], dispute_words(f), paid_day(f, fx)
    rest = [x for x in other_days(f, fx).get("refused") or [] if x != [svc, code]]
    every = sorted([[svc, code]] + rest)
    lines = ", ".join(f"{c} of {day(d)}" for d, c in every[:6]) + (f" and {len(every) - 6} more" if len(every) > 6 else "")
    one = f" in one letter for the {len(every)} lines of the course it refused so ({lines})" if rest else ""
    cor, stands = correction(f, fx, t), refusal_stands(f)
    none = (f"No authorization lists {code} for that day: {_poss(payer)} own rule lets the refusal stand. Do not ask for one after the fact, or to add the code: let the "
            "line go with that reason, and put the code on the next course's request." if stands else "")
    if not dis and cor["way"] == "corrected" and cor["until"]:
        return _course_corrected(f, fx, t, cor, every, none)
    return {"do": f"Find {_poss(payer)} authorization for the whole {name} and check that it lists {code} and {day(svc)}: {payer} refused the line as not authorized "
                  f"{_named(f, fx)}" + (f", though {_paid_words(f, p)}" if p else "") + "."
                  + (f" Then {ask}{one} by {day(dis)}." if dis else f" {_cap(_no_dispute(f))}: with the number, ask {payer} to work the claim again{one}."),
            "line": f"Find the authorization for the whole {name} and check that it lists this code and day, then {ask} for every line of it refused so.",
            "steps": ([_attach_paid(f, p) + " A day it paid shows that it knew of the course."] if p else [])
            + [f"The authorization lists the code and the day: {ask} with its number and the treatment record (a corrected claim with the number where the payer wants "
               "the number on the claim).",
               *([none, "Do not bill the patient."] if stands else [
               f"It covers the course and leaves out this code or this day: ask {payer} to add it to that authorization (the order and the plan of treatment show it "
               "belongs to the course), and send its answer with the letter.",
               f"There is none: check on {_poss(payer)} list whether the code needs one at all. If it does, the letter needs the reason nobody asked in time; without one, "
               "let the course go with that reason and tell the front desk. Do not bill the patient."])],
            "needs": [f"the authorization of the {name} (its number, codes and dates)", "the treatment record"]
            + ([f"{_poss(payer)} remittance of {day(p['on'])}"] if p else []), "who": "Referral coordinator, then the biller", "until": dis, "packet": bool(dis)}


def _course_corrected(f: dict, fx: dict | None, t: str, cor: dict, every: list, none: str) -> dict:
    """The same refusal once its dispute window has closed and a corrected claim can still go: one claim with the number on it, for every
    line of the claim refused so, by that limit and no other day; never a letter (the comparison of 24 Dec 2026). `none`: what to say where
    no authorization lists the code and the payer's own rule lets the refusal stand."""
    from . import surgery_days
    payer, code, svc, until = _payer(f), _code(f), str(f.get("service_date") or "")[:10], str(cor["until"])[:10]
    name, p, left = COURSE_NAMES[surgery_days.course(code) or "drug"], paid_day(f, fx), S._days(t, until)
    near = f", {left} {'day' if left == 1 else 'days'} from now" if left is not None and 0 < left <= 14 else ", today" if left == 0 else ""
    here = refused_beside(f, fx)
    send = f"send one corrected claim with its number for the {len(here)} lines of this claim it refused so ({', '.join(here)})" if len(here) > 1 else \
        "send a corrected claim with its number"
    more = len(every) - max(1, len(here))
    return {"do": f"Find {_poss(payer)} authorization for the whole {name}, check that it lists {code} and {day(svc)}, and {send} by {day(until)}{near}. {payer} refused the "
                  f"line as not authorized {_named(f, fx)}" + (f", though {_paid_words(f, p)}" if p else "") + ", and the window to dispute that has closed.",
            "line": f"Find the authorization for the whole {name} and send one corrected claim with its number by {day(until)}: the window to dispute the denial has closed.",
            "steps": [*cor["steps"], "Put the authorization number on it. The window to dispute the denial has closed.",
                      *([f"{more} more {'line' if more == 1 else 'lines'} of the course {'was' if more == 1 else 'were'} refused so on other claims: each claim takes a corrected "
                         "claim of its own, by its own day."] if more > 0 else []),
                      none or f"There is none, or it leaves out this code or this day: ask {payer} whether it can still be added before the claim goes. It cannot: let the line go "
                      "with that reason and tell the front desk.", "Do not bill the patient."],
            "needs": [f"the authorization of the {name} (its number, codes and dates)"], "who": "Referral coordinator, then the biller", "until": until, "packet": False}


def _repeat(f: dict, fx: dict | None, t: str) -> dict:
    """CO-151 and CO-119 on one of several lines of a code: each line is a lesion of its own, and one letter asks for all of them."""
    payer, code, svc, dis = _payer(f), _code(f), day(f.get("service_date")), dispute_day(f, fx, t)
    ask, c, p = dispute_words(f), _carc(f), paid_day(f, fx)
    mine = list({x["line_key"]: x for k in ("rows", "day_rows", "bill_rows") for x in fx["r835"].get(k) or [] if x.get("line_key") and x.get("code")
                 and x.get("claim_key") == f.get("claim_key") and x.get("status") != "22"}.values()) if fx is not None else []
    said = lambda x: "-".join([str(x["code"]), *sorted(_set(x.get("modifiers")))])  # noqa: E731
    refused = sorted({said(x) for x in mine if not (x.get("paid") or 0) and any(r == c for _g, r, _a in x.get("adj") or [])})
    twice = sum(1 for x in mine if x["code"] == code) > 1 or bool(_mods(f) & (SEPARATE_MODIFIERS | {"76"}))
    says = ("the record it has does not support this many services" if c == "151" else "the most it pays for in that time was reached")
    every = f" for every line it refused so on this claim ({', '.join(refused)})" if len(refused) > 1 else ""
    how = f"{_cap(ask)} by {day(dis)}" if dis else f"Let it go: {_no_dispute(f)}"
    n, papers, last = units_billed(f, fx), [record_words(f)], "The record shows one lesion, or no need for the second service: let that line go."
    if code in MOHS_STAGES:
        # every unit is one more stage of one tumor: the maps count them, never "another lesion" (the read of 24 Dec 2026)
        stages = f"each of the {n} extra stages" if n > 1 else "each extra stage"
        proof = f"with the Mohs operative note and the maps, which have to show {stages}, tumor by tumor"
        why = f"{payer} says {says} {_named(f, fx)}, and {code} counts the stages after the first of each tumor"
        first = "17311" if code == "17312" else "17313"
        lines = {x["line_key"] for x in (list((fx or {}).get("r835", {}).get("bill_rows") or []) + S.own_rows(fx) if fx is not None else [])
                 if x.get("code") == first and str(x.get("svc") or "")[:10] == str(f.get("service_date") or "")[:10] and x.get("line_key")
                 and x.get("claim_key") == f.get("claim_key")}
        tumors = f" The claim has {len(lines)} tumors ({len(lines)} lines of {first})." if len(lines) > 1 else ""
        steps = [f"Count the stages after the first on the maps: {'they have to come to ' + str(n) if n > 1 else 'the map has to show each one'}.{tumors} Say in the "
                 "letter how many were of which tumor, and where each tumor was."]
        papers = [f"the Mohs operative note and the maps of {svc}"]
        last = "The maps show fewer stages than were billed: correct the number, and ask for the stages they do show."
    elif n > 1 and not DRUG.match(code):
        # one line of several units: the number is what the payer doubts, so the record has to count them
        from .codes import ADD_ON_PRIMARIES
        biopsy = code in BIOPSY_ADD_ONS
        proof = (f"with the note and the pathology report, which have to count each of the {n} biopsies billed as {code}" if biopsy else
                 f"with the note, which has to count each of the {n} units billed as {code}")
        why = f"{payer} says {says} {_named(f, fx)}"
        steps = [f"Mark each {'biopsy' if biopsy else 'unit'} in the note by its site and size, and say in the letter how the number comes to {n}"
                 + (f": the day's first biopsy is {' or '.join(sorted(ADD_ON_PRIMARIES[code]))}, and every other one is a unit of {code}." if biopsy else ".")]
        last = "The note counts fewer: correct the number, and ask for the ones it does show."
    elif twice:
        proof = "with the treatment record of each lesion"
        why = f"{payer} says {says} {_named(f, fx)}, and each line of {code} is a lesion of its own"
        steps = ["The record has to name each lesion by its site and size, say which line stands for which, and show why each was treated that day."]
    else:
        proof = f"with the record that shows why {code} was needed on {svc}"
        why = f"{payer} says {says} {_named(f, fx)}"
        steps = ["The record has to show what was found that day, what was done, and why it was needed again."]
    if p:
        steps.append(_attach_paid(f, p))
    return {"do": f"{how}{every} {proof}: {why}." if dis else f"{how}.", "line": f"{_cap(ask)} {proof}" + (", in one letter for every line it refused so." if twice else "."),
            "steps": steps + [last], "needs": papers, "who": "Coder, then the biller", "until": dis, "packet": bool(dis)}


def lacks_the_answer(f: dict, fx: dict | None) -> bool:
    """Whether what a Medicare supplement says it lacks is the answer of the payer before it: it wants a paper and names none that shows the service. A
    supplement reads no visit's note, it pays by what Medicare allowed and left. (1 Jan 2027: three services Medicare had just answered anew came back
    "the wrong paper", CO-250 with N705, and their pages asked for the note.)"""
    return f.get("payer_kind") == "supplement" and not remarks(f) & (DOCUMENT_RARCS - NO_PAPER_NAMED) and bool(first_payers_answer(f, fx))


def first_payers_answer(f: dict, fx: dict | None) -> dict | None:
    """The answer of the payer that came before the refusing one: {'payer', 'on', 'posted'} (its remittance's day; 'posted': its remittance
    is not on file and the day is the one EMA posted it; else no day: only the claim file sent to the refusing payer names it), or None where
    nothing shows a payer before it. It goes with the claim whenever a second payer gets it again (the read of 24 Dec 2026, 15 rows that
    did not say so)."""
    if fx is None:
        return None
    from .settled import same_company
    mine, upto = f.get("payer_group"), str(f.get("payment_date") or "9999")[:10]
    other = lambda g: bool(g) and g != "Unknown" and not same_company(g, mine)  # noqa: E731
    got = [x for x in S.standing_rows(fx["r835"]["rows"]) if x.get("line_key") and other(S.row_group(x)[0]) and str(x.get("date") or "9999")[:10] <= upto
           and ((x.get("paid") or 0) > 0 or (x.get("allowed") or 0) > 0 or any(a > 0 for _c, a in S.put_on_patient(x))) and not S.asks_only(x)
           and not S.second_plan_answer(x)]
    if got:
        x = max(got, key=lambda x: str(x["date"]))
        return {"payer": S.row_words(x), "on": str(x["date"])[:10]}
    said = [p for p in (fx.get("ema") or {}).get("pays") or [] if p.get("role") == "primary" and other(p.get("group")) and p.get("posted")
            and (p.get("cents") or p.get("check")) and str(p["posted"])[:10] <= upto]
    if said:
        p = max(said, key=lambda p: str(p["posted"]))
        return {"payer": S.answer_words(p), "on": str(p["posted"])[:10], "posted": True}
    sent = [s for s in fx.get("s837") or [] if s.get("resp") in S.LATER_PLACES and s.get("other_payer") and str(s.get("date") or "9999")[:10] <= upto]
    for s in sorted(sent, key=lambda s: str(s["date"]), reverse=True):
        g = S._grp_kind(s["other_payer"])[0]
        if other(g):
            return {"payer": S.name_words(s["other_payer"]), "on": None}
    return None


def clinician_words(f: dict, fx: dict | None) -> str:
    """'the clinician (Testdoc, Anna)': who did the service, by the claim as sent where the remittance names nobody or the practice
    (activity.clinician_sent), so that whoever fixes an enrollment knows whose it is; 'the clinician' where nobody is named."""
    sent = (fx or {}).get("clinician")
    name = " ".join(str(sent.get("name") if sent else f.get("rendering_provider_name") or "").split())
    return f"the clinician ({name.title() if name.isupper() else name})" if name else "the clinician"


def _enrollment(f: dict, fx: dict | None, t: str) -> dict:
    """The clinician or the practice was not enrolled, or not linked, that day (B7 with N570, 208, 185 with N767, N198, N255, N288)."""
    payer, svc, r, dis = _payer(f), day(f.get("service_date")), remarks(f), dispute_day(f, fx, t)
    codes = sorted(r & ENROLLMENT_REMARKS)
    first = first_payers_answer(f, fx)
    theirs = (f"{_poss(first['payer'])} answer" + (f" that EMA posted on {day(first['on'])}" if first.get("posted") else
                                                   f" of {day(first['on'])}" if first["on"] else "")) if first else None
    lim = corrected_limit(f, t)
    until = lim["date"] if lim["state"] in ("open", "about") else dis
    taxonomy = [w for c, w in (("N255", "the practice's"), ("N288", "the clinician's")) if c in r]
    # (a specialty code the claim lacks is a fault of the claim itself: "nothing else is wrong" stands only without one)
    also = f"and the claim lacks {' and '.join(taxonomy)} specialty code (taxonomy)" if taxonomy else "and nothing else on it is wrong"
    beside = [w for w in ("both specialty codes on it" if len(taxonomy) > 1 else "that specialty code on it" if taxonomy else None, theirs) if w]
    again = "Then send the claim again" + (f" with {' and '.join(beside)}" if beside else "")
    if "N286" in r and _carc(f) == "208":
        # the number it could not match is the referring clinician's, not the one who did the service
        return {"do": f"Correct the referring clinician's NPI on the claim, or take it off where the service needs no referral: {payer} refused the claim over it "
                      f"{_named(f, fx, 'N286')}, and it has to be one {payer} has enrolled. {again}" + (f", before {day(until)}" if until and beside else
                                                                                                f" before {day(until)}" if until else "") + ".",
                "line": f"Correct the referring clinician's NPI on the claim, or take it off, then send the claim again: it has to be one {payer} has enrolled.",
                "steps": [f"Look the referring clinician up on {_poss(payer)} provider portal: enrolled that day, and under which NPI.",
                          "Ask for every other claim that names the same clinician in the same way."],
                "needs": [], "who": "Biller", "until": until, "packet": False}
    who = clinician_words(f, fx)
    return {"do": f"Have credentialing confirm that {who} and the practice were enrolled with {payer} on {svc}, and linked to each other: {payer} refused the "
                  f"claim over that {_named(f, fx, *codes)}, {also}. {again}" + (f", before {day(until)}" if until and beside else f" before {day(until)}" if until else "") + ".",
            "line": f"Have credentialing confirm that {who} and the practice were enrolled with the payer that day and linked, then send the claim again"
                    + (" with the specialty codes on it." if taxonomy else "."),
            "steps": [f"Look both up on {_poss(payer)} provider portal: the start dates, the link between them, and the address and NPI the claim carried.",
                      f"Not enrolled or not linked on {svc}: ask for a start date that goes back to it (most programs allow some months), and wait for the letter."]
            + ([f"The remark asks for the specialty code (taxonomy): {' and '.join(taxonomy)} on the claim has to be the one on the enrollment."] if taxonomy else [])
            + ["Then send the claim again" + (f" with {theirs}, which came first," if first else "")
               + " and ask for every other claim refused for the same reason in the same request.",
               "No start date that far back: let it go with that reason. Do not bill the patient for it."],
            "needs": ["the enrollment letter with its start date"], "who": "Credentialing coordinator, then the biller", "until": until, "packet": False}


def paid_otherwise(f: dict) -> dict:
    """What the payer paid the same clinician for around the day of a CO-B7 that names no enrollment (stakes.paid_near), or {}."""
    from . import stakes
    got = S._ev(f).get(stakes.PAID_NEAR)
    return got if isinstance(got, dict) and got.get("n") else {}


def paid_otherwise_words(f: dict) -> str:
    """'for 12 other services within a month of that day'."""
    return f"for {paid_otherwise(f)['n']:,} other services within a month of that day"


def _this_service(f: dict, fx: dict | None, t: str) -> dict:
    """The payer says the clinician could not be paid for this service on this day (CO-B7), and paid the same clinician for others around it: nothing
    of the enrollment is missing. The payer is asked why, and to work the service again. A wound's care names the surgery it came after: the two notes
    decide whether the line needs 78, 58 or 79 as well, or whether it is let go."""
    payer, code, svc, dis, got = _payer(f), _code(f), day(f.get("service_date")), dispute_day(f, fx, t), paid_otherwise(f)
    cor = correction(f, fx, t) if _medicare(f) else {"way": "dispute", "until": dis, "steps": []}
    ask = ((f"for a reopening, by {day(cor['until'])}" if cor["way"] == "reopening" else "to process it again")
           + (f", by {day(dis)}" if cor["way"] != "reopening" and dis else ""))
    after, notes, compare = got.get("after") or {}, [f"the note of {code} of {svc}"], []
    if after.get("code"):
        from . import patient_days
        days = patient_days.days_between(after["date"], f.get("service_date"))
        notes.append(f"the note of the {after['code']} of {day(after['date'])}")
        compare = [f"Before you ask: {code} came {days} day{'s' if days != 1 else ''} after the {after['code']} of {day(after['date'])}"
                   + (f", on claim {after['claim']}" if after.get("claim") else "")
                   + f". That surgery's payment covers the care around it for {after['global_days']} days, so compare the two notes and ask for the modifier "
                   "they support in the same request: 78 if the patient went back to the operating or procedure room for a complication, 58 if it was planned "
                   "at that surgery or went further than it, 79 if it had nothing to do with it. None fits: let it go."]
    return {"do": f"Ask {payer} why it refused {code}, and {ask}: it says {clinician_words(f, fx)} could not be paid for it on {svc} {_named(f, fx)}, but it paid "
                  f"the same clinician {paid_otherwise_words(f)}. So the enrollment is in order: the refusal is about this service alone.",
            "line": f"Ask the payer why it refused {code}, and to work it again: it paid the same clinician for other services in those weeks.",
            "steps": compare + list(cor["steps"])
            + [f"It names something missing from the clinician's record for {code}: have credentialing put it right, then ask again."]
            + ([f"It will not pay: {dispute_words(f)} with the note by {day(dis)}."] if dis else []),
            "needs": notes, "who": "Biller", "until": cor["until"], "packet": False}


def _unloaded(f: dict, fx: dict | None, t: str) -> dict:
    """CO-147: the price agreed with this clinician has ended or is not on the payer's file. The clinician is enrolled: the payer
    has to load the rate and price the claim again (the read of 24 Dec 2026, 7 rows told to fix the enrollment instead)."""
    payer, code, svc, dis = _payer(f), _code(f), day(f.get("service_date")), dispute_day(f, fx, t)
    mine = {x["line_key"]: x for k in ("rows", "day_rows", "bill_rows") for x in fx["r835"].get(k) or [] if x.get("line_key") and x.get("code")
            and x.get("claim_key") == f.get("claim_key") and x.get("status") != "22"} if fx is not None else {}
    same = [x for x in mine.values() if any(c == UNLOADED_CARC for _g, c, _a in x.get("adj") or [])]
    others = sorted({str(x["code"]) for x in same if str(x["code"]) != code})
    every = [code] + others
    named = " and ".join(every) if len(every) < 3 else ", ".join(every[:-1]) + " and " + every[-1]
    own = next((x for x in same if x["line_key"] == f.get("line_key")), None)
    allowed, usual = int((own or {}).get("allowed") or 0), int(f.get("expected_cents") or 0)
    cut = allowed > 0 and usual > allowed
    gave = (f" and allowed {usd(allowed)} for {code}, where it usually allows about {usd(usual)}" if cut else f" and allowed nothing for {code}" if own and not allowed else "")
    return {"do": f"Ask {payer} to load the clinician's contract rate and to process {named} of {svc} again at it: it says the price agreed with this clinician has "
                  f"ended or is not on its file {_named(f, fx, *sorted(remarks(f) & {'M16'}))}{gave}.",
            "line": "Ask the payer to load the clinician's contract rate, then to process the claim again at that rate.",
            "steps": [f"Call {_poss(payer)} provider or contract line: was the clinician on the practice's agreement on {svc}, and from which day is the rate on file?",
                      "The rate is missing or starts later: ask it to load it from the clinician's first day, then to process again every claim it answered with this "
                      "reason, in one request."]
            + ([f"Ask too why {code} was cut to {usd(allowed)}: the answer names no other reason."] if cut else [])
            + ["The clinician was never put on the agreement: credentialing asks for a start date that goes back to that day.",
               f"It will not load the rate: {dispute_words(f)}" + (f" by {day(dis)}" if dis else "") + ", with the agreement's fee schedule."],
            "needs": ["the agreement's page that names the clinician, or the letter with the start date"], "who": "Credentialing coordinator, then the biller",
            "until": dis, "packet": False}


def _routine(f: dict, fx: dict | None, t: str) -> dict:
    payer, code, cor = _payer(f), _code(f), correction(f, fx, t)
    patients = _group(f, fx) == "PR"
    seen = order_words(routine_to_check(fx), payer) if fx else ""
    return {"do": f"Look at the order of the diagnoses on {code} first: {payer} took the visit as a routine exam {_named(f, fx)}. If the note shows a problem was "
                  f"treated, put that diagnosis first and {cor['clause']}.",
            "line": f"Look at the order of the diagnoses on {code}: the payer took the visit as a routine exam. A problem was treated: put it first and {cor['clause']}.",
            "steps": [x for x in [seen, *cor["steps"]] if x]
            + [f"The note says the visit was routine: {'bill the patient, as the remittance says' if patients else 'let it go with that reason'}."],
            "needs": [f"the visit note of {day(f.get('service_date'))}"], "who": "Coder, then the biller", "until": cor["until"], "packet": False}


def _new_claim_by(f: dict, t: str) -> str | None:
    """The last day this payer still takes a new claim for the service, by its own rule or, where none is on file, by the 90 days plans commonly set.
    None once it has passed, and for Medicare: a line it refused goes to its appeal, never out a second time."""
    if _medicare(f):
        return None
    end = plan_limit(f, f.get("payer_group"))[0] or _usual_day(f, USUAL_LIMITS[0])
    return end if end and end >= t else None


def _part_again_by(f: dict, t: str) -> str | None:
    """The last day a part refused for its whole goes out again as a new claim, once the whole's payment went back. None where the payer takes no new claim
    any more, and where it said that the part is never billed by itself (N390): the same claim again gets the same answer."""
    return None if "N390" in remarks(f) else _new_claim_by(f, t)


def goes_again(f: dict, fx: dict | None, today: str) -> bool:
    """Whether the item's work is the service billed once more to the payer that has it, as a new claim: the practice cancelled its claim, a part was
    refused for a whole service whose payment went back, or Original Medicare pays such a claim once it is sent again (anew), while the payer still
    takes a claim. So it is no appeal, and no batch of appeals takes it."""
    k = kind(f, fx)
    return k == "cancelled" or k == "whole_back" and bool(_part_again_by(f, today)) or bool(anew(f, fx, today))


def _whole_back(f: dict, fx: dict | None, t: str) -> dict:
    payer, code, dis = _payer(f), _code(f), dispute_day(f, fx, t)
    got, part = whole_back(f, fx) or {}, sorted(_mods(f) & {"26", "TC"})[0]
    if got.get("split"):
        # (N390: it cannot be billed separately. Both parts went out apart and neither was paid)
        cor = correction(f, fx, t)
        until = cor["until"] or dis
        return {"do": f"Bill {code} once, whole, with no modifier, in place of its TC and 26 claims" + (f", by {day(until)}" if until else "") + f". {payer} does not take its two parts apart "
                      f"{_named(f, fx, 'N390')}, and it took its answer to the whole code back on {day(got.get('on'))}, so nothing is paid for it now.",
                "line": f"Bill {code} once, whole, with no modifier, in place of its TC and 26 claims.",
                "steps": [*cor["steps"], "One claim answers both parts: work the other part's item with this one. Do not argue for the two parts apart."],
                "needs": [], "who": "Biller", "until": until, "packet": False}
    again, paid = _part_again_by(f, t), got.get("paid", True)
    if again:
        # (1 Jan 2027: nine claims whose two parts were refused while the whole stood paid, and the payer still took a claim for most of a year. Of the
        # claims sent again after such a refusal, Medicare Advantage plans paid six in ten, as often as of the corrected ones)
        back = f"its remittance of {day(got.get('on'))} that took {'the payment' if paid else 'its answer'} back"
        return {"do": f"Send {code}-{part} again as a new claim by {day(again)}: {payer} refused it {_named(f, fx)} because it had "
                      f"{'paid' if paid else 'answered'} {code} billed whole on another claim, and took that {'payment' if paid else 'answer'} back on "
                      f"{day(got.get('on'))}, so " + ("nobody has paid it now." if paid else "nothing is allowed for it now."),
                "line": f"Send {code}-{part} again as a new claim: the payer took back its {'payment' if paid else 'answer'} for the full code it had counted this one in.",
                "steps": [f"The other part of {code} is a row of its own where it was billed: send both the same day.",
                          f"{_cap(payer)} refuses it again, or as a duplicate: ask it to work the claim, with {back}" + (f", by {day(dis)}." if dis else ".")],
                "needs": [], "who": "Biller", "until": again, "packet": False}
    return {"do": f"Ask {payer} to work {code}-{part} again" + (f" by {day(dis)}" if dis else "") + f": it counted it in {code} billed whole on another claim "
                  f"{_named(f, fx)}, and took " + (f"that claim's payment back on {day(got.get('on'))}, so nothing is paid for it now." if got.get("paid", True) else
                                                    f"its answer to that claim back on {day(got.get('on'))}, so nothing is allowed for it now."),
            "line": f"Ask the payer to work {code}-{part} again: it took back its answer to the full code it had counted this one in.",
            "steps": [f"Quote its remittance of {day(got.get('on'))} that took {'the payment of ' + code if got.get('paid', True) else 'that answer'} back.",
                      f"It will not: {dispute_words(f)} with that remittance and the pathology report" + (f" by {day(dis)}." if dis else ".")],
            "needs": [f"{_poss(payer)} remittance of {day(got.get('on'))}"], "who": "Biller", "until": dis, "packet": True}


def _gone_since(f: dict, fx: dict | None) -> str:
    """'Humana paid it on May 20, 2026 and took the payment back on Jun 30, 2026': what became of the money of a service nothing is paid for now,
    of its own claim or of the whole service a part of it was counted in; '' where the payer never paid it, or the files cannot say."""
    tb, whole = taken_back(f, fx), whole_back(f, fx)
    if tb:
        return f"{_payer(f)} paid it on {day(tb['on'])} and took the payment back on {day(tb['back_on'])}"
    mine = S._ev(f).get("taken_back")
    if isinstance(mine, dict) and mine.get("date"):
        paid = str((mine.get("paid") or {}).get("date") or "")[:10]
        return f"{_payer(f)} paid it" + (f" on {day(paid)}" if paid else "") + f" and took the payment back on {day(mine['date'])}"
    if whole and whole.get("paid", True):
        return f"{_payer(f)} paid {_code(f)} billed whole on another claim, and took that payment back on {day(whole.get('on'))}"
    return ""


def _cancelled(f: dict, fx: dict | None, t: str) -> dict:
    """A claim the practice cancelled with nothing in its place (remitwatch.cancelled): the service goes out again, as a new claim inside the payer's own
    limit for one. Its refusal is nothing to appeal: the claim it was given to is withdrawn."""
    payer, code, part, said = _payer(f), _code(f), sorted(_mods(f) & {"26", "TC"}), cancelled.words(f) or "you cancelled this claim"
    name, plan = f"{code}-{part[0]}" if part else code, f.get("payer_group")
    until, basis = _right_plan_until(f, t, plan, True)
    over, over_words = plan_ends(f, plan) if not until else (None, "")
    gone = _gone_since(f, fx)
    steps = ["If it was cancelled on purpose (billed by mistake, or billed under another code), press Let it go and say why.",
             f"Send a new claim, not a corrected one: a cancelled claim is off {_poss(payer)} books, so it can be neither corrected nor appealed."]
    if over:
        steps.insert(0, f"The time for a new claim ended on {day(over)} ({over_words}): send it only with the reason it is late.")
    if part:
        steps.append(f"Its other part is a row of its own where it was billed: send both the same day. Or bill {code} once, whole, with no modifier, and both are answered.")
    steps.append(f"{_cap(payer)} refuses it as a duplicate: call, and say the first claim was cancelled" + (" and the payment taken back." if gone else "."))
    return {"do": f"Bill {name} again as a new claim" + (f" by {day(until)}" if until else "") + f": {said}, and nothing was billed in its place."
                  + (f" {gone}, so nobody has paid it." if gone else ""),
            "line": f"Bill {name} again as a new claim: {said}, and nothing was billed in its place.",
            "steps": steps, "needs": [], "who": "Biller", "until": until, "basis": basis, "plan": plan, "packet": False}


def _sent_anew(f: dict, fx: dict | None, t: str, again: dict) -> dict:
    """The claim Original Medicare can still get once its appeal and its reopening are over (anew)."""
    payer, code, until, cor = _payer(f), _code(f) or "the claim", again["until"], correction(f, fx, t)
    dx = again["way"] == what_worked.DIAGNOSES
    how = "with the diagnosis its policy covers, if the note supports one" if dx else "with the same codes, if the note supports them"
    return {"do": f"Bill {code} again as a new claim by {day(until)}, {how}: the time to appeal {_poss(payer)} refusal {_named(f, fx)} has passed, but it takes a "
                  f"claim for a year from the visit, and it has paid {again['paid']} of the {again['tries']} claims sent again to it that way.",
            "line": f"Bill {code} again as a new claim, {how}: the payer takes one for a year from the visit, and it has paid {again['paid']} of {again['tries']} sent "
                    "again that way.",
            "steps": cor["steps"], "needs": [f"the visit note of {day(f.get('service_date'))}"], "who": "Coder, then the biller" if dx else "Biller", "until": until,
            "basis": NEW_CLAIM_YEAR, "packet": False}


def _main(f: dict, fx: dict | None, t: str) -> dict:
    payer, code, cor, m = _payer(f), _code(f), correction(f, fx, t), paid_main(f, fx) or {}
    where = "on the same claim" if m.get("here") else "on another claim of the day"
    dis = dispute_day(f, fx, t)
    if "MA66" not in remarks(f):
        # (refused for want of a paid service it goes with: nothing on the claim is wrong, so it is disputed, never sent again)
        return {"do": f"Dispute the refusal of the add-on {code}" + (f" by {day(dis)}" if dis else "") + f": {payer} says the service it depends on was not covered "
                      f"{_named(f, fx)}, but it paid {m['code']}, the day's other surface radiation service, {where} on {day(m['on'])}.",
                "line": "Dispute the refusal of the add-on: the payer paid the service it goes with that day.",
                "steps": [f"Quote its remittance of {day(m['on'])} with the line of {m['code']}: {dispute_words(f)}" + (f" by {day(dis)}." if dis else "."),
                          "The note has to show the image guidance itself: what was seen, and the field it set."],
                "needs": [f"{_poss(payer)} remittance of {day(m['on'])}", record_words(f)], "who": "Biller", "until": dis, "packet": True}
    fix = cor["steps"] if m.get("here") else [f"The two codes have to stand on one claim: put {code} under {m['code']} and {cor['clause']}.", *cor["steps"]]
    what = "the day's other surface radiation service" if m.get("course") else f"the code {code} adds to"
    return {"do": f"Ask {payer} to work the add-on {code} again: it says the main code is missing {_named(f, fx, 'MA66')}, but it paid {m['code']}, {what}, "
                  f"{where} on {day(m['on'])}.",
            "line": "Ask the payer to work the add-on again: it paid the main code it adds to that day.",
            "steps": [f"Quote its remittance of {day(m['on'])} with the line of {m['code']}."] + fix,
            "needs": [f"{_poss(payer)} remittance of {day(m['on'])}"], "who": "Biller", "until": cor["until"] or dis, "packet": False}


def _foot_care(f: dict, fx: dict | None, t: str) -> dict:
    payer, code, cor, dis = _payer(f), _code(f), correction(f, fx, t), dispute_day(f, fx, t)
    member = f.get("payer_kind") == "medicare_advantage"
    return {"do": f"Read the note of {day(f.get('service_date'))}: {payer} pays {code} only for feet at risk {_named(f, fx)}. If it shows the findings and the disease "
                  f"behind them, put both on the claim and {cor['clause']}; if not, let it go.",
            "line": f"Read the note: {code} is paid only for feet at risk. The findings and the disease are there: put both on the claim. If not, let it go.",
            "steps": [_policy_rule(f) or "", *cor["steps"]]
            + ([f"The claim carried both already: {dispute_words(f)} with the note by {day(dis)}."] if dis else [])
            + ["The note shows neither: let it go with that reason." + (" A Medicare Advantage member is billed only where the plan decided so before the service."
                                                                        if member else _no_bill(f, fx))],
            "needs": [record_words(f)], "who": "Coder, then the biller", "until": cor["until"] or dis, "packet": False}


def _visit_folded(f: dict, fx: dict | None, t: str) -> dict:
    payer, svc, cor, dis = _payer(f), day(f.get("service_date")), correction(f, fx, t), dispute_day(f, fx, t)
    visit, into = _folded(f) or (_code(f), "")
    return {"do": f"Read the visit note of {svc}: {payer} counted the visit {visit} in the day's {into}. If the note shows a problem of its own, add 25 to {visit} and "
                  f"{cor['clause']}.",
            "line": f"Read the visit note: the payer counted the visit {visit} in the day's {into}. A problem of its own: add 25 to {visit} and {cor['clause']}.",
            "steps": cor["steps"] + ([f"{visit} carried 25 already, or the correction is refused: {dispute_words(f)} with the note by {day(dis)}."] if dis else [])
            + [f"The visit was only the check before {into}: let it go."],
            "needs": [f"the visit note of {svc}"], "who": "Coder, then the biller", "until": cor["until"], "packet": False}


_STEPS = {"injury": _injury, "under_review": _under_review, "visit_auth": _visit_auth, "course": _course, "repeat": _repeat, "enrollment": _enrollment, "this_service": _this_service, "unloaded": _unloaded, "routine": _routine,
          "whole_back": _whole_back, "main": _main, "cancelled": _cancelled,
          "foot_care": _foot_care, "visit_folded": _visit_folded, "late": _late, "unpriced": _unpriced, "counted": _counted_elsewhere,
          "level": _level, "visit_level": _visit_level, "level_of_care": _level_of_care, "unnamed_drug": _unnamed_drug, "network": _network,
          "modifier": _missing, "missing": _missing, "units": _units,
          "unrelated": _unrelated, "taken_back": _taken_back, "returned": _returned, "wrong_payer": _wrong_payer, "no_coverage": _no_coverage,
          "not_member": _not_member, "hospice": _hospice, "share_not_covered": _share_not_covered, "not_approved": _not_approved, "unsupported": _unsupported, "diagnosis": _diagnosis, "policy": _policy, "place": _place, "document": _document,
          "left_off": _left_off}


ELSEWHERE = frozenset({"wrong_payer", "no_coverage", "not_member"})      # (the claim goes to another plan than the one that refused it)
NEW_CLAIM = ELSEWHERE | {"cancelled", "anew"}       # ... or to the same one again, as a new claim: both are dated by the limit of the plan that gets it


def send_by(f: dict, fx: dict, today: str) -> dict | None:
    """The day a claim that goes out as a new one (to another plan, again after the practice cancelled it, or again to Original Medicare: anew) has to go
    out by, as its page's step gives it: {'date', 'basis', 'own': whether it is that
    plan's own limit, 'plan': the plan where one is named, else None, 'over': whether that day has passed, for a named plan only, 'again': the same
    payer gets it again}. None for any other item, and once no plan takes a claim whose plan nobody knows.
    The item is dated by it wherever it shows (states.decide): the appeal of the payer that said the claim is not its own never closes a
    claim whose plan is known. Three claims EMA had already moved to another plan, worth about $500, stood closed as "the last window
    closed" while that plan still took them (29 Dec 2026)."""
    if f.get("signal") == "NO_ANSWER":
        # (never answered, and EMA now holds its charge under another insurer with no claim created: that one's own limit counts)
        from . import unanswered
        end = unanswered.moved_day(f)
        return {"date": end["date"], "basis": end["basis"], "own": True, "plan": end["plan"], "over": end["date"] < S._today(today)} if end else None
    again = anew(f, fx, today)
    if again:
        return {"date": again["until"], "basis": NEW_CLAIM_YEAR, "own": True, "plan": None, "over": False, "again": True}
    if f.get("signal") != "TAKEBACK" and (f.get("category") not in ("denial", "bundling") or f.get("signal") in S.EMA_ONLY) or kind(f, fx) not in NEW_CLAIM:
        return None
    step = own(f, fx, today) or {}
    until, basis, plan = step.get("until"), step.get("basis") or "", step.get("plan")
    if not until and plan:
        # (its page gives no day once it has passed; the item closes by that day, never by the refusing payer's of months before)
        until, basis = plan_ends(f, plan)
    if not until:
        return None
    from . import codes
    until = str(until)[:10]
    return {"date": until, "basis": basis, "own": any(basis == r["label"] for r in codes.FILING_RULES), "plan": plan, "over": until < S._today(today)}


def own(f: dict, fx: dict | None = None, today: str | None = None) -> dict | None:
    """The item's own step where its answer is one of these kinds, else None (the step of its signal stands)."""
    from . import ema_only, surgery_days
    k, t = kind(f, fx), S._today(today)
    again = anew(f, fx, t) if k != "routine" else None
    if again:
        out = _sent_anew(f, fx, t, again)
        return dict(out, kind="anew", steps=[x for x in out["steps"] if x])
    if not k:
        return None
    item, f = f, ema_only.line_read(f, fx, k)
    end = first_answer_window(f, fx, t) if k not in ("returned", "taken_back", "late", "cancelled") else None
    if end and end >= t:
        # the day the step names is the earlier one, while it is ahead
        f = dict(f, appeal_deadline=end, legal_deadline=None, _item=dict(f.get("_item") or f, appeal_deadline=end, legal_deadline=None))
    out = (surgery_days.step if k in AROUND else ema_only.STEPS.get(k) or _STEPS[k])(f, fx, t)
    # (paid, taken back and refused for another reason than the takeback's: surgery_days.step says it of its own)
    before = paid_first(f, fx) if k in REFUSED_SINCE else None
    out.update(kind=k, steps=[x for x in [before, *out["steps"]] if x])
    out.setdefault("basis", None)
    if out.get("until") and k not in NEW_CLAIM:              # (the day of a new claim is no day of a correction to this payer)
        cor = correction(f, fx, t)
        if cor.get("own_until") and cor["until"] == out["until"] and _ends_first(cor["own_until"], cor["until"]):
            # why this day, for the page's tooltip: it is the appeal's, though the step asks for the correction first
            out["basis"] = (f"the last day to {'appeal' if cor['way'] == 'reopening' else 'dispute the answer'}: the "
                            f"{'reopening' if cor['way'] == 'reopening' else 'corrected claim'} asked for first does not hold it")
    if item.get("signal") == ema_only.WHOLE:
        ema_only.whole_claim(item, fx, out, t)
    again = again_words(f, fx) if k not in ("returned", "taken_back", "cancelled", "share_not_covered") else None
    if again:
        # sent again and refused the same way (point 14 of the read): the same claim a third time changes nothing
        out["steps"].insert(0, f"{again}: sending the same claim again changes nothing, so something on it has to change, or the note has to go with it.")
    if end and out.get("until"):
        out["steps"].insert(0, _count_from_first(f, fx, end, t))
        dis = dispute_day(f, fx, t) if end < t else None
        if dis:
            # that window has ended: no page may name a day its newest answer would give (the second read of 24 Dec 2026: "by Mar 3" in
            # the first line, "that window ended in December: send it now" below it)
            for a in (f" by {day(dis)}", f", before {day(dis)}", f" before {day(dis)}"):
                out["do"] = out["do"].replace(a, " now")
                out["steps"] = [x.replace(a, " now") for x in out["steps"]]
            out.update(until=None, over=end)
    return out


# what a step asks the refusing payer for, by the words a biller reads in it
_REQUESTS = (("for a reopening", "reopening"), ("a redetermination", "redetermination"), ("send a corrected claim", "corrected"), ("send one corrected claim", "corrected"),
             ("that plan's answer by", "records"), ("dispute the denial", "dispute"), ("dispute the refusal", "dispute"), ("dispute the takeback", "dispute"),
             ("dispute its answer", "dispute"))


def asks_for(said: dict | None) -> list[str]:
    """What the page's own step asks the refusing payer for, in the order its words give it: 'records', 'reopening', 'redetermination', 'corrected',
    'dispute', 'again' (work the claim again), 'patient' (the same, once the patient has answered). Empty where this payer is asked for nothing yet:
    another plan's claim, a new claim, the practice's enrollment, a look first. The card that says where to send it follows these (routes._request).
    Read beside the open pages on 31 Dec 2026, it called the papers a payer had asked for a corrected claim (15 items), sent a Medicare reopening as
    a redetermination (33) and a claim that waits for the patient as a corrected claim (18), and it was missing where a page disputes a denial that
    has no rule of its own among the signals (about 200)."""
    k, do = (said or {}).get("kind"), str((said or {}).get("do") or "").lower().replace("do not send a corrected claim", "")
    if not k or k in NEW_CLAIM or k in ("returned", "enrollment"):
        return []
    if do.startswith("call the patient"):
        return ["patient"]
    got = list(dict.fromkeys(what for _at, what in sorted((do.index(w), what) for w, what in _REQUESTS if w in do)))
    if got or not (k == "document" or do.startswith("ask ")):
        return got
    return ["records"] if k == "document" else ["dispute" if said.get("packet") else "again"]


def one_line(f: dict, today: str | None = None) -> str | None:
    """The step in a sentence or two, for a row, the export, Ask and the item's box, from the item alone."""
    got = own(f, None, today)
    line = got.get("line") if got else None
    return " ".join(x for x in (line, also_waits(f)) if x) if line and kind(f) in CORRECTED_KINDS | {"returned"} else line


def _correction_day(cor: dict) -> str:
    """The window sentence of a step that corrects first: the correction's own last day, or the appeal's behind it where that one ends first."""
    again = cor["way"] == "reopening"
    if _ends_first(cor["own_until"], cor["until"]):
        return f" If the {'reopening' if again else 'corrected claim'} is refused, {'an appeal' if again else 'a dispute'} has to go in by {day(cor['until'])}."
    return f" A {'reopening can be asked for until' if again else 'corrected claim can go until about'} {day(cor['until'])}."


def corrected_first(f: dict, fx: dict | None, t: str) -> dict | None:
    """The correction (correction()) an item's own step makes before anything is appealed, where its route is an appeal: a modifier the claim
    went out without, an entry the payer says is missing. None where the step disputes at once."""
    if (k := kind(f, fx)) != "unrelated" and k not in AROUND and k not in CORRECTED_KINDS:
        return None
    cor = correction(f, fx, t)
    return cor if cor["way"] in ("reopening", "corrected") and cor["until"] and (own(f, fx, t) or {}).get("until") == cor["until"] else None


def window_words(f: dict, fx: dict | None, today: str, route: str) -> str | None:
    """The window sentence of a Work now verdict, where the ordinary one names the wrong request or the wrong day (story.
    _verdict_window): the new claim's year, the right plan's own limit, the document asked for; and for a corrected claim whose
    limit only the participation agreement gives, never the dispute's day as that limit. None: the ordinary words stand."""
    from . import ema_only
    k = kind(f, fx)
    f = ema_only.line_read(f, fx, k)
    t = S._today(today)
    payer = _payer(f)
    if k in ("missing", "taken_back") and waits_for_patient(f):
        return ""                       # nothing goes to the payer but the patient's own answer
    if k == "late":
        dis = dispute_day(f, fx, t)
        return f" The late-filing refusal can be disputed until {day(dis)}." if dis else None
    if k == "returned":
        d = new_claim_day(f)
        return (f" A new claim can reach Medicare until {day(d)}." if d >= t else f" The year for a new claim ended on {day(d)}.") if d else ""
    if k in ("wrong_payer", "no_coverage", "not_member"):
        return f" What counts is the right plan's own filing limit, not {_poss(payer)} appeal day."
    if k == "cancelled" or k == "whole_back" and _new_claim_by(f, t) or anew(f, fx, t):
        got = own(f, fx, t) or {}
        return f" A new claim can go until {day(got['until'])}." if got.get("until") else ""
    if k == "hospice":
        got = own(f, fx, t) or {}
        if not got.get("until"):
            return ""
        return (f" A reopening can be asked for until {day(got['until'])}." if _medicare(f) and "GW" not in _mods(f) else
                f" A redetermination can go until {day(got['until'])}." if _medicare(f) else
                f" Original Medicare takes the claim until {day(got['until'])}.")
    if k == "document":
        got = own(f, fx, t) or {}
        return f" The document can still go until {day(got['until'])}." if got.get("until") else None
    if k == "unrelated" or (k in AROUND or k in CORRECTED_KINDS) and route in ("appeal", "decide"):
        # the step adds a modifier first: the day of that request, never the appeal's alone. A step that disputes at once, because every
        # modifier went out on the claim, is dated by the dispute (the second read of 24 Dec 2026: 38 pages named the other day)
        cor = corrected_first(f, fx, t)
        if cor:
            return _correction_day(cor)
        if k == "unrelated":
            dis = dispute_day(f, fx, t)
            return f" The denial can be disputed until {day(dis)}." if dis else None
    if _medicare(f) and route == "corrected":
        # Original Medicare takes no corrected claim: the request its fix goes by, and that request's day
        cor = correction(f, fx, t)
        if cor["way"] == "reopening":
            return _correction_day(cor)
        return f" A redetermination can be asked for until {day(cor['until'])}." if cor["until"] else None
    if route == "corrected" and corrected_limit(f, t)["state"] == "unknown":
        dis = dispute_day(f, fx, t)
        return (f" {_cap(_poss(payer))} last day for a corrected claim is in the participation agreement, not on file here"
                + (f"; the denial can be disputed until {day(dis)}." if dis else "."))
    return None
