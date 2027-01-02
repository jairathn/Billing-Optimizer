"""
Appeal packet generator.

Builds a ready-to-send reconsideration letter (plain text) plus an evidence
block and an attachment checklist for one finding. Without a clinical note the
letter is a deterministic template with bracketed prompts for the biller. When
remitwatch.notes has reviewed the note, its paragraphs replace the prompts.

Statute wording comes from remitwatch.codes.LEGAL, which was checked against
the Kentucky and Indiana primary sources. Filing windows come from
remitwatch.codes.appeal_rule.
"""
from __future__ import annotations

import os
import re
from datetime import date
from typing import Any

from . import fee_share, followup, new_patient, part_cut, plan_price, returned, surgery_package, token_drug, twin_lines
from .codes import ADD_ON_CODES, CARC, LEGAL, RARC, appeal_rule, member_number

def _fax_line(number: str | None) -> str:
    d = "".join(ch for ch in (number or "") if ch.isdigit())
    d = d[1:] if len(d) == 11 and d.startswith("1") else d
    return f"({d[:3]}) {d[3:6]}-{d[6:]}" if len(d) == 10 else ""


# Who the letters come from. Set PRACTICE_NAME, PRACTICE_ADDRESS, PRACTICE_TIN and PRACTICE_NPI (and the contact lines)
# in the host's settings: until then the letters carry the bracketed words, which shows at a glance what is missing.
PRACTICE = {
    "name": os.environ.get("PRACTICE_NAME", "[practice name]"),
    "address": os.environ.get("PRACTICE_ADDRESS", "[practice address]"),
    "tin": os.environ.get("PRACTICE_TIN", "[practice tax ID]"),
    "npi": os.environ.get("PRACTICE_NPI", "[group NPI]"),
    "phone": os.environ.get("PRACTICE_PHONE", "[practice phone]"),
    # the number payers answer to: RemitWatch's own fax line when one is set up (remitwatch.fax), so their answers are read
    # and matched to the appeal, else the office's
    "fax": _fax_line(os.environ.get("SRFAX_CALLER_ID")) or os.environ.get("PRACTICE_FAX", "[practice fax]"),
    "email": os.environ.get("PRACTICE_EMAIL", "[billing email]"),
}

DOWNCODE_LETTER_SIGNALS = ("DOWNCODE_SVC06", "DOWNCODE_VS_BILLED", "DOWNCODE_CHARGE", "DOWNCODE_RATE", "DOWNCODE_LEVEL_REDUCED",
                           "DOWNCODE_LINE_SWAP", "DOWNCODE_LEVEL_DENIED")

EM_MDM = {
    "99212": "straightforward", "99213": "low", "99214": "moderate", "99215": "high",
    "99202": "straightforward", "99203": "low", "99204": "moderate", "99205": "high",
}


# the denials whose reason a reviewed note answers: the prompt in brackets gives way to what the records show
RECORD_REASONS = ("DENIED_MEDICAL_NECESSITY", "DENIED_LEVEL_OF_SERVICE", "DENIED_FREQUENCY", "DENIED_OTHER", "CLAIM_DENIED_UNPAID")


def _with_records(reason: str, clinical: list[str]) -> str:
    head = re.split(r":?\s*\[", reason, maxsplit=1)[0].rstrip(" .")
    return ((head + ". ") if head else "The attached records support the service billed. ") + "The records show:\n\n" + "\n".join("  " + p for p in clinical)


def money(c: int | None) -> str:
    return f"${(c or 0) / 100:,.2f}"


def _said(f: dict) -> str:
    """The payer's reason and every remark in their own words (answer_letters.refusal): a letter gave the first remark's words for all of them."""
    from .answer_letters import refusal
    return refusal(f)


def _why(f: dict) -> str:
    """The reason code's own words, for a letter's subject."""
    from .answer_letters import reason_words
    return reason_words(f.get("carc"))


def _allowed(f: dict, words: str = "allowed amount") -> str:
    """What a letter asks the payer to pay: the amount where one is known, and never "$0.00" for one nobody knows."""
    cents = int(f.get("expected_cents") or 0)
    return f"the {words} of {money(cents)}" if cents > 0 else "the plan's allowed amount"


# a prompt, so no fax takes the letter until a person has read it (fax.letter_blanks)
UNREAD = "[RemitWatch could not read this item's facts just now. Read the item's page, make this letter say what its next step says, then take this line out.]"


def _same_day(f: dict) -> str:
    """The other services of the day a refusal as part of another one is about; '' where none is on file."""
    return ", ".join(c for c in (f.get("evidence") or {}).get("same_day_codes") or [] if c and c != f.get("procedure_code"))


_USUAL = re.compile(r"\b(20\d\d) rate for\b")
# "what <payer> pays its physicians for 17003 in 2025, $16.00 on 155 of its 458 lines (the others' price is $14.00) x 13 units billed"
_PAYS = re.compile(r"^what .+? pays its .+? for \S+ in (20\d\d), \$[\d,]+(?:\.\d\d)? on (\d+) of its \d+ lines")
_PLANS_OWN = "the plan's own price for the code"


def own_payments(ev: dict | None) -> bool:
    """The expected amount is what the payer's own other payments to this practice show: the one ground a payer is told. How the analysis came to any
    other amount (other plans' prices, too few lines for a rate, what is left in EMA) is the practice's own business, and the page of evidence that
    goes out with a letter gave the payer such workings in 451 of 935 cases (the reading of 31 Dec 2026)."""
    basis = str((ev or {}).get("basis") or "")
    return bool(_PAYS.search(basis) or _USUAL.search(basis) or basis.startswith(_PLANS_OWN))


def usual_words(ev: dict | None) -> str:
    """Where the usual amount comes from, as a payer reads it: "as 48 of its other payments to this practice in 2026 show". The evidence keeps
    the analysis's own shorthand ("usual 2026 rate for 17000 (physician, n=48)"), which 81 letters repeated (the reading of 31 Dec 2026)."""
    by_fee = fee_share.letter_words(ev or {}, money)
    if by_fee:
        return by_fee
    basis = str((ev or {}).get("basis") or "")
    pays, n, part = _PAYS.search(basis), re.search(r"\bn=(\d+)", basis), re.search(r"(\d+)% of (?:it|that)\b", basis)
    year = pays or _USUAL.search(basis)
    many = int(pays.group(2) if pays else n.group(1) if n else 0)
    said = f"as {f'{many} of ' if many > 1 and not part else ''}its other payments to this practice{f' in {year.group(1)}' if year else ''} show"
    if "in this claim's plan" in basis or basis.startswith(_PLANS_OWN):
        said += " for this member's own plan"
    place = re.search(r"in its setting \((\w+)\)", basis)
    if place:
        said += " for a service done in " + ("a facility" if place.group(1) == "facility" else "the office")
    if part and part.group(1) != "100":
        said += f", at the {part.group(1)}% of it this plan pays a physician assistant or nurse practitioner"
    if "capped at the line's charge" in basis:
        said += ", and never more than the charge"
    if "sequestration" in basis:
        said += ", less the 2 percent of sequestration"
    return said


def _taken_besides(ev: dict) -> str:
    """The words for what the payer took of the same payment in a larger takeback, which is an item, and a letter, of its own (evidence
    on_a_listing_cents: detect._emit_taken_in_part): the sums of a payment taken back in part leave it out. '' where there is none."""
    more = int(ev.get("on_a_listing_cents") or 0)
    return f" (before a further {money(more)} withheld from the same payment in another recoupment)" if more > 0 else ""


def _share_first(ev: dict) -> tuple[str, str]:
    """The payer that left the share a second payer took its payment back from, as a letter names it, and the day of its remittance."""
    from . import states as S
    return S.group_words(ev.get("first_payer"), "the first insurer"), ev.get("first_paid_on") or "[date]"


def _evidence_block(d: dict) -> str:
    f = d["finding"]
    remit = d.get("remit") or {}
    claim = d.get("claim") or {}
    lines = d.get("lines") or []
    adjs = d.get("adjustments") or []
    rems = d.get("remarks") or []
    out = []
    out.append("REMITTANCE (X12 835) EVIDENCE")
    out.append(f"  Payer: {remit.get('payer_name') or f.get('payer_name')}   Payer ID: {remit.get('payer_id') or ''}")
    out.append(f"  Check/EFT trace number (TRN02): {remit.get('trace_number') or ''}   Payment date: {remit.get('payment_date') or f.get('payment_date')}")
    out.append(f"  Payer claim control number (CLP07): {claim.get('payer_claim_control_number') or ''}   Patient control number (CLP01): {f.get('patient_control_number')}")
    out.append(f"  Date of service: {f.get('service_date')}   Rendering provider NPI: {f.get('rendering_provider_npi') or ''}   Claim status (CLP02): {claim.get('claim_status_code') or ''}")
    out.append("  Service lines:")
    adj_by_line: dict[str, list] = {}
    for a in adjs:
        adj_by_line.setdefault(a.get("line_key") or "claim", []).append(a)
    rem_by_line: dict[str, list] = {}
    for r in rems:
        rem_by_line.setdefault(r.get("line_key") or "claim", []).append(r)
    for ln in lines:
        mark = "  >>" if ln["line_key"] == f.get("line_key") else "    "
        mods = ",".join(__import__("json").loads(ln["modifiers"])) if ln.get("modifiers") else ""
        orig = f" (submitted as {ln['original_procedure_code']})" if ln.get("original_procedure_code") else ""
        out.append(f"{mark} {ln['procedure_code']}{'-' + mods if mods else ''}{orig}  charge {money(ln['charge_cents'])}  allowed {money(ln['allowed_cents'])}  paid {money(ln['paid_cents'])}")
        for a in adj_by_line.get(ln["line_key"], []):
            out.append(f"         CAS {a['group_code']}-{a['reason_code']} {money(a['amount_cents'])}: {CARC.get(a['reason_code'], '')}")
        for r in rem_by_line.get(ln["line_key"], []):
            out.append(f"         RARC {r['code']}: {RARC.get(r['code'], '')}")
    for a in adj_by_line.get("claim", []):
        out.append(f"    claim-level CAS {a['group_code']}-{a['reason_code']} {money(a['amount_cents'])}: {CARC.get(a['reason_code'], '')}")
    ev = f.get("evidence") or {}
    if own_payments(ev):
        out.append(f"  Expected amount basis: {usual_words(ev)}" + (", at half as a later procedure of the day" if "counted at half" in str(ev["basis"]) else ""))
    if ev.get("taken_part"):
        # a payment taken back in part: what the line allowed says nothing of what it has left (a second payer's is measured by the share it was for)
        whole = f"Share {_share_first(ev)[0]} left: {money(ev.get('share_cents'))}" if ev.get("second_payer") else f"Usual allowed: {money(ev.get('usual_cents'))}"
        out.append(f"  {whole}   Left after {money(ev.get('taken_cents'))} was taken back on {ev.get('taken_on')}: "
                   f"{money(ev.get('left_cents'))}{_taken_besides(ev)}   Shortfall: {money(f.get('shortfall_cents'))}")
    elif f.get("expected_cents"):
        out.append(f"  Expected allowed: {money(f['expected_cents'])}   Actual allowed: {money(f.get('allowed_cents'))}   Shortfall: {money(f.get('shortfall_cents'))}"
                   + (" for the day, with the reduction on the lower-valued procedure" if ev.get("back_cents") else ""))
    ema = d.get("ema") or []
    billed = [e for e in ema if e.get("family") == "charge_lines" and e.get("activity_type") == "Charge"]
    if billed:
        # (what was billed, never the status it has there: "Resolved/Paid" beside a letter that says the plan did not pay)
        out.append("  Practice management system (ModMed EMA) billed lines for this claim:")
        for e in billed[:12]:
            out.append(f"    {e.get('service_date')} {e.get('cpt')}{'-' + e['modifiers'].strip('[]').replace(chr(34), '') if e.get('modifiers') else ''} units {e.get('units')} charge {money(e.get('charges_cents'))}")
    return "\n".join(out)


def _medicare_route(f: dict) -> str:
    """How a Medicare Part B finding is worked, as its filing date was set (detect, codes.CORRECTED_RULES): a new claim
    for one returned as unprocessable (MA130), a reopening for a clerical error, else a redetermination."""
    if f.get("actionable") == "correct_and_resubmit":
        basis = f.get("deadline_basis") or ""
        if "MA130" in basis:
            return "new_claim"
        if twin_lines.of(f) or new_patient.of(f) or surgery_package.fix_words(f):
            return "reopening"              # the modifier that sets a claim's two lines of one code apart, the established-patient code
            #                                 of a visit billed as a new patient's, or the 25 of a visit for a problem beside a
            #                                 planned surgery (each dated by a redetermination's day)
        if "reopening" in basis and "takes no documents" not in basis:
            return "reopening"
    return "redetermination"


MEDICARE_NEXT = {
    "reopening": "Medicare Part B takes no corrected claims. Fix it by asking the Medicare contractor for a reopening (a clerical error) "
                 "through its portal, by phone or in writing, within a year of the remittance.",
    "new_claim": "Medicare returned the claim as unprocessable (MA130), so it has no appeal rights. Fix what the remark codes name and send "
                 "it as a new claim, not a corrected claim, within a year of the date of service.",
    "redetermination": "Send Medicare a redetermination request with the records or information the remark asks for, within 120 days "
                       "of receiving the remittance (Medicare presumes it arrived 5 days after its date). A reopening takes no documents, "
                       "and Medicare Part B takes no corrected claims.",
}


LATE_DISPUTE_NEXT = ("Do not send a corrected claim: the payer's limit for one has passed. Dispute its answer with the note before its "
                     "window to dispute closes: ask it to reprocess the claim as billed where the note supports it.")
# the same where the payer says a modifier is missing: the change a corrected claim would have made (answer_steps.change_words)
LATE_MODIFIER_NEXT = ("Do not send a corrected claim: the payer's limit for one has passed. Dispute its answer with the note before its window to "
                      "dispute closes, and ask in it for the change: {change}.")
LATE_FIX_NEXT = ("Do not appeal: the payer's window to appeal has passed. Send a corrected claim before its corrected-claim limit, only "
                 "with what the claim can change (the item says what); if a corrected claim changes nothing, let it go.")
# the same at Medicare, which takes no corrected claims: a reopening changes the claim it has (states.medicare_reopening)
LATE_REOPENING_NEXT = ("Do not appeal: the window to appeal has passed. Medicare takes no corrected claims: ask it for a reopening to change the claim by the "
                       "date shown, only with what the note supports (the item says what); if nothing on the claim can change, let it go.")
# a late dispute whose corrected-claim limit RemitWatch only estimates (limit_unconfirmed): what to check before giving up on a
# corrected claim
UNCONFIRMED_LIMIT_NEXT = ("The corrected-claim limit used here is not confirmed for this practice: check the participation agreement "
                          "first, and if it allows a corrected claim later, send one instead.")
# A procedure inside an earlier surgery's global period that was not unrelated to it can still be paid outside that surgery's
# package (review 2 of 12 Dec 2026): staged or planned at it, or more extensive than it (a re-excision for margins), with 58;
# a return to the operating or procedure room for a complication of it, with 78, where the payer pays that. Only that
# surgery's own care (a post-op visit, a complication treated in the office) is in its payment. Every step of a
# global-period denial names them beside 79 (story's words read these two).
STAGED_WORDS = "staged or planned at {surgery}, or more extensive than it (a wider re-excision for margins)"
RETURN_WORDS = "78 for a return to the operating or procedure room for a complication of that surgery, where {payer} pays that"
OTHER_GLOBAL_NEXT = (f"If the note shows the line was {STAGED_WORDS.format(surgery='the earlier surgery')}, the modifier is 58 instead, or "
                     f"{RETURN_WORDS.format(payer='the payer')}.")
# The modifiers that say how a line inside an earlier surgery's global period relates to that surgery, the first a line carries
# in this order deciding (global_modifier): 79 unrelated to it; 58 staged or planned at it, or more extensive than it; 78 done
# on a return to the operating or procedure room for a complication of it. A line billed with 58 or 78 is argued as billed,
# with the operative note: the claim itself says it was not unrelated, so 79 takes its place only where the note shows it
# was, and a 78 the payer does not pay is that surgery's own care (review 3 of 13 Dec 2026: the letter told the payer a 58 or
# 78 line was unrelated and that 79 was left off the claim)
GLOBAL_MODIFIERS = ("79", "58", "78")
HELD_WORDS = {"58": "staged or planned at that surgery, or more extensive than it",
              "78": "done on a return to the operating or procedure room for a complication of that surgery"}


def _as_billed_next(held: str, medicare: bool) -> str:
    """The item box's and the export's "What to do" for a line billed with 58 or 78 inside an earlier surgery's global period:
    the appeal (Medicare's redetermination) as billed, and what takes the modifier's place where the note shows otherwise."""
    who = "Medicare" if medicare else "the payer"
    how = "File a redetermination with the operative note" if medicare else "Appeal with the operative note"
    said = STAGED_WORDS.format(surgery="that surgery") if held == "58" else HELD_WORDS["78"]
    head = (f"{how}, as billed: {who} put the line inside an earlier surgery's global period though it was billed with modifier "
            f"{held}, {said}.")
    if held == "58":
        return (f"{head} Only if the note shows it was unrelated to that surgery, ask for 79 in place of 58; if it was "
                f"{HELD_WORDS['78']}, 78 in place of 58, where {who} pays that. If it was part of that surgery's own care, let it go.")
    return (f"{head} If {who} does not pay such a return, or the note shows the complication was treated without one, let it go: "
            "that is the surgery's own care. Only if the note shows the line was unrelated to that surgery, ask for 79 in place of "
            f"78; if it was {HELD_WORDS['58']}, 58 in place of 78.")


GLOBAL_PERIOD_AS_BILLED_NEXT = {m: _as_billed_next(m, False) for m in ("58", "78")}
GLOBAL_PERIOD_AS_BILLED_MEDICARE_NEXT = {m: _as_billed_next(m, True) for m in ("58", "78")}
# a late dispute whose line went out wrong in a way the item's own facts name (named_change): the dispute asks for that change
LATE_79_NEXT = ("Do not send a corrected claim: the payer's limit for one has passed. Dispute its answer with the operative note before "
                "its window to dispute closes: ask it to reprocess the line with modifier 79 added, as on the paid line of the same claim "
                f"that carries it. {OTHER_GLOBAL_NEXT} Let it go if the note shows the line was part of the earlier surgery's own care.")
LATE_25_NEXT = ("Do not send a corrected claim: the payer's limit for one has passed. Dispute its answer with the visit note before its "
                "window to dispute closes: ask it to reprocess the visit with modifier 25 in place of 57 (the day's procedures have a 0- or "
                "10-day global period, so 57 does not apply); let it go if the note shows no separate evaluation.")
LATE_ADD_25_NEXT = ("Do not send a corrected claim: the payer's limit for one has passed. Dispute its answer with the visit note before its "
                    "window to dispute closes: ask it to reprocess the visit with modifier 25 added (the claim sent it with no modifier "
                    "beside a same-day procedure); let it go if the note shows no separate evaluation.")
LATE_24_NEXT = ("Do not send a corrected claim: the payer's limit for one has passed. Only if the visit note shows a problem unrelated to "
                "the earlier surgery whose global period the visit fell in, dispute its answer before its window to dispute closes: ask it "
                "to reprocess the visit with modifier 24 added. A post-op visit of that surgery is in its payment: let it go.")
# a late dispute of a claim a missing-information remark says went out without something (named_change's 'supply')
LATE_SUPPLY_NEXT = {
    "diagnosis": ("Do not send a corrected claim: the payer's limit for one has passed. Dispute its answer with the visit note before its "
                  "window to dispute closes: ask it to reprocess the line with the diagnosis of the condition treated listed first, which the "
                  "remark says was missing or invalid on the claim."),
    "taxonomy": ("Do not send a corrected claim: the payer's limit for one has passed. Dispute its answer before its window to dispute "
                 "closes: ask it to reprocess the claim with the billing provider's taxonomy as enrolled with the payer, which the remark "
                 "says was missing or invalid on the claim."),
    "referrer": ("Do not send a corrected claim: the payer's limit for one has passed. Dispute its answer with the referral or order before "
                 "its window to dispute closes: ask it to reprocess the line with the referring or ordering provider's name and NPI, which "
                 "the remark says were missing or invalid on the claim."),
}
AS_BILLED_NEXT = ("Ask the payer to reprocess the line as billed, with the visit note: it paid its other lines denied the same way as "
                  "billed (the item names them). Do not send a corrected claim changing the modifier.")
GLOBAL_79_NEXT = ("Add modifier 79 to the line, as on the paid line of the same claim that carries it, and send a corrected claim. "
                  f"{OTHER_GLOBAL_NEXT} Let it go if the note shows the line was part of the earlier surgery's own care.")
# a visit billed with 57 on a day whose procedures all have a 0- or 10-day global period (named_change's 'replaces'), while the
# payer still takes the change: 25 in place of 57, never a modifier added beside it (review 2 of 12 Dec 2026)
MINOR_57_NEXT = ("Change modifier 57 to 25 on the visit and send a corrected claim: the day's procedures have a 0- or 10-day global "
                 "period, so 57 does not apply; let it go if the note shows no separate evaluation.")
MEDICARE_MINOR_57_NEXT = ("Medicare Part B takes no corrected claims. Ask the Medicare contractor for a reopening (a clerical error) to change "
                          "modifier 57 to 25 on the visit, through its portal, by phone or in writing, within a year of the remittance: the "
                          "day's procedures have a 0- or 10-day global period, so 57 does not apply; let it go if the note shows no "
                          "separate evaluation.")
# a visit billed with no modifier inside the same clinician's earlier surgery's global period, with no procedure that day
# (named_change's add 24, stakes.postop_step; guard JLM, K9), while the payer still takes the change: 24, and only for a
# problem unrelated to that surgery, never the 25 of a visit beside a same-day procedure
POSTOP_24_NEXT = ("Only if the visit note shows a problem unrelated to the earlier surgery whose global period the visit fell in, add "
                  "modifier 24 to the visit and send a corrected claim. A post-op visit of that surgery is in its payment: let it go.")
MEDICARE_POSTOP_24_NEXT = ("Medicare Part B takes no corrected claims. Only if the visit note shows a problem unrelated to the earlier "
                           "surgery whose global period the visit fell in, ask the Medicare contractor for a reopening (a clerical error) "
                           "to add modifier 24 to the visit, through its portal, by phone or in writing, within a year of the remittance. "
                           "A post-op visit of that surgery is in its payment: let it go.")
# a procedure the payer put inside an earlier surgery's global period (global_period_remarks), with no paid line carrying 79:
# the appeal's question is modifier 79, never a separate lesion or site (the label's 59 or XS answers a bundle of the same day)
# The change of the modifier comes first, the appeal only where that is refused (the read of 24 Dec 2026)
GLOBAL_PERIOD_NEXT = ("The payer put the line inside an earlier surgery's global period. If the note shows it was unrelated to that surgery, "
                      "send a corrected claim that adds modifier 79, not 59 or XS; appeal with the operative note only if that is refused. "
                      f"{OTHER_GLOBAL_NEXT} If it was part of that surgery's own care, let it go.")
GLOBAL_PERIOD_MEDICARE_NEXT = ("Medicare put the line inside an earlier surgery's global period. If the note shows it was unrelated to that "
                               "surgery, ask the Medicare contractor for a reopening that adds modifier 79, not 59 or XS; file a "
                               "redetermination with the operative note only if that is refused. "
                               f"{OTHER_GLOBAL_NEXT} If it was part of that surgery's own care, let it go.")
GLOBAL_PERIOD_HAS_79_NEXT = ("Appeal with the operative note: the payer put the line inside an earlier surgery's global period though it "
                             "was billed with modifier 79. Show it was unrelated to that surgery. If the note shows it was "
                             f"{STAGED_WORDS.format(surgery='that surgery')}, the fix is 58 in place of 79 (a corrected claim, or a "
                             f"reopening for Medicare), or {RETURN_WORDS.format(payer='the payer')}. If it was part of that surgery's own "
                             "care, let it go.")
# the same at Medicare Part B, whose global-period texts all say redetermination (review 3 of 13 Dec 2026: its box said
# "Appeal" beside the step's redetermination)
GLOBAL_PERIOD_HAS_79_MEDICARE_NEXT = ("File a redetermination with the operative note: Medicare put the line inside an earlier surgery's "
                                      "global period though it was billed with modifier 79. Show it was unrelated to that surgery. If the "
                                      f"note shows it was {STAGED_WORDS.format(surgery='that surgery')}, the fix is 58 in place of 79 (a "
                                      f"reopening), or {RETURN_WORDS.format(payer='Medicare')}. If it was part of that surgery's own care, "
                                      "let it go.")


# The signals whose next_step reads the item's evidence (a payer's record of paying the denial as billed, the 79 a paid twin
# line carries, the earlier surgery a bundled procedure or a post-op visit falls after; and story.SHORT_STEP_SIGNALS: what a
# payer answered of a claim, a first payer known to EMA alone, an 835 with no trace number; the claims of a drug billed at a
# token charge, and their days): a caller holding rows without the
# evidence column (the Worklist export) reads it for the items step_reads_evidence names
STEP_EVIDENCE_SIGNALS = ("DENIED_MISSING_MODIFIER", "PROCEDURE_BUNDLED", "ADDON_BUNDLED", "EM_BUNDLED_NO_MODIFIER",
                         "EM_BUNDLED_MOD25", "EM_BUNDLED_MOD24", followup.SURGERY_57, "CODE_CHANGED",
                         "NO_ANSWER", "SECONDARY_NOT_BILLED", "REMIT_NOT_POSTED", part_cut.SIGNAL, twin_lines.SIGNAL, token_drug.SIGNAL)


def step_reads_evidence(r: dict) -> bool:
    """Whether next_step reads the evidence of this item: by its signal, a payment found that may be its own or part of it
    (its hint, states.CHECK_HINTS: how much was paid, and what is left), or a modifier the payer says is missing, whatever the signal (the
    day's other codes name which one: answer_steps.likely_modifier)."""
    from . import answer_steps
    from .states import CHECK_HINTS
    return r.get("signal") in STEP_EVIDENCE_SIGNALS or str(r.get("hint") or "").startswith(CHECK_HINTS) or answer_steps.names_a_modifier(r)


def global_period_remarks(f: dict) -> list[str]:
    """The payer's words that put a procedure denied as bundled (CO-97) inside another surgery's global period, where they
    do: N525 (not covered within the global period of another service) always; M144 (pre- and post-operative care is in the
    surgery's payment) only where detection found an earlier surgery of the patient whose global period covers the date
    (evidence 'global_of', detect.Detector.earlier_global, read the same on the dashboard's copy), for a payer also uses it
    for a procedure bundled into a surgery of the same day. For these the question is modifier 79 (an unrelated procedure in
    an earlier surgery's postoperative period); for a same-day bundle it is a separate lesion or site (59 or XS). The item's
    step, its letter, the note review and "What to do" all read it here (reviews of 11 Dec 2026)."""
    from .states import _ev
    if followup.of(f).get("remarks"):
        return list(followup.of(f)["remarks"])      # what detection found on all of the patient's bills (followup.refusal)
    if str(f.get("carc") or "") != "97":
        return []
    said = sorted({x.strip() for x in str(f.get("rarc") or "").split(",") if x.strip()} & {"N525", "M144"})
    if "N525" in said:
        return said
    return said if said and isinstance(_ev(f).get("global_of"), dict) else []


def _marks(f: dict) -> list[str]:
    """The line's modifiers as billed, in order."""
    return [m.strip().upper() for m in str(f.get("modifiers") or "").split(",") if m.strip()]


def global_modifier(f: dict) -> str | None:
    """The modifier the line was billed with that says how it relates to an earlier surgery whose global period it fell in
    (GLOBAL_MODIFIERS: 79, else 58, else 78), or None. The item's step, its letter, the note review and "What to do" read it
    here, so a line billed with one is argued as billed everywhere (review 3 of 13 Dec 2026)."""
    marks = _marks(f)
    return next((m for m in GLOBAL_MODIFIERS if m in marks), None)


def as_billed(f: dict) -> dict | None:
    """A modifier denial detection gives a dispute because its payer paid its other lines denied the same way as billed
    (states.paid_as_billed): that record, else None."""
    from .states import paid_as_billed
    return paid_as_billed(f)


def next_step(f: dict) -> str | None:
    """What to do, for the item's row, the export, its box and Ask (_step), with the modifier the payer says is missing beside another reason
    where those words name none (answer_steps.modifier_too); None where the label of the signal says it all."""
    from .insights import SIGNAL_LABELS
    said = _step(f)
    if f.get("category") not in ("denial", "bundling") or f.get("work_state") not in (None, "work_now"):
        return said
    from . import answer_steps
    label = said or SIGNAL_LABELS.get(f.get("signal") or "", ("", ""))[1]
    more = answer_steps.modifier_too(f, None, label)
    return " ".join(x for x in (label, more) if x) if more else said


def _step(f: dict) -> str | None:
    """What to do, where the item's evidence or the payer's own route differs from the plain label: the drawer's own sentence
    where the evidence says more than the signal (story.short_step: a claim answered in part, a denial paid in part since, a
    first payer known to EMA alone, a payment with no trace number), a Medicare Part B fix goes by its route, a corrected
    claim's denial past the payer's corrected-claim limit is disputed (late_dispute), and an appeal's denial past its window
    to appeal is corrected (late_fix). A claim no payer answered, or one rejected before reaching the payer, has no
    remittance to reopen or redetermine: its label says what to do (detect.run_ema_open_claims)."""
    from .story import short_step
    said = short_step(f)
    if said:
        return said
    if f.get("signal") in ("NO_ANSWER", "REJECTED_PRE_PAYER"):
        return None
    if f.get("signal") == part_cut.SIGNAL:
        # cut in part as bundled: the note first, then the request its window takes (part_cut)
        from .states import LATE_KIND_RULES
        return part_cut.next_step(f, f.get("late_kind") if f.get("state_rule") in LATE_KIND_RULES else None)
    if f.get("signal") == token_drug.SIGNAL:
        return token_drug.step(f)["line"]
    if f.get("work_state") in (None, "work_now") and f.get("state_rule") in returned.ASKED and returned.approved_of(f):
        return returned.ask(f)
    # an answer with a step of its own (a coverage policy, a claim Medicare returned, the wrong payer, ...), in one sentence;
    # one a corrected claim fixes keeps the words of its later window below, where only that window is left
    from . import answer_steps
    reopens = f.get("late_kind") == "reopening"         # (Medicare's own words speak of the reopening already)
    later_words = (late_fix(f) and not reopens or late_dispute(f)) and answer_steps.kind(f) in answer_steps.CORRECTED_KINDS
    own = None if later_words else answer_steps.one_line(f)
    if own:
        return own
    from . import ema_only
    if f.get("signal") in ema_only.AS_A_LINE:
        # a refusal only EMA holds, or a whole claim's, for a reason whose signal's own words stand: those of one line's refusal
        from .insights import SIGNAL_LABELS
        g = ema_only.as_answered(f)
        return (_step(g) or SIGNAL_LABELS[g["signal"]][1]) if g else None
    if twin_lines.of(f):
        from .states import LATE_KIND_RULES
        return twin_lines.next_step(f, f.get("late_kind") if f.get("state_rule") in LATE_KIND_RULES else None)
    from .states import LATE_KIND_RULES
    said = followup.next_step(f, f.get("late_kind") if f.get("state_rule") in LATE_KIND_RULES else None)
    said = said or new_patient.next_step(f, late_dispute(f))
    if said:
        # refused for another surgery of the patient: which one, and the modifier it asks for; or a new-patient code of a patient
        # seen before (past a corrected-claim limit only estimated, with what to check first)
        return f"{said} {UNCONFIRMED_LIMIT_NEXT}" if late_dispute(f) and limit_unconfirmed(f) else said
    if late_fix(f):
        return LATE_REOPENING_NEXT if reopens else LATE_FIX_NEXT
    if late_dispute(f):
        chg = named_change(f)
        if (chg is None or chg.get("supply")) and answer_steps.names_a_modifier(f):
            # the payer says which kind of thing is missing: the dispute asks for it in the words of the corrected claim it no longer takes
            text = LATE_MODIFIER_NEXT.format(change=answer_steps.change_words(f))
        else:
            text = _late_change_next(chg) if chg else LATE_DISPUTE_NEXT
        return f"{text} {UNCONFIRMED_LIMIT_NEXT}" if limit_unconfirmed(f) else text
    if as_billed(f):
        return AS_BILLED_NEXT
    if f.get("signal") in ("PROCEDURE_BUNDLED", "ADDON_BUNDLED") and global_period_remarks(f):
        # inside an earlier surgery's global period: the modifier 79 question the step argues, never the label's 59 or XS; a
        # line billed with 79, 58 or 78 as billed (global_modifier)
        held = global_modifier(f)
        medicare = f.get("payer_kind") == "medicare"
        if held == "79":
            return GLOBAL_PERIOD_HAS_79_MEDICARE_NEXT if medicare else GLOBAL_PERIOD_HAS_79_NEXT
        if held:
            return (GLOBAL_PERIOD_AS_BILLED_MEDICARE_NEXT if medicare else GLOBAL_PERIOD_AS_BILLED_NEXT)[held]
        return GLOBAL_PERIOD_MEDICARE_NEXT if medicare else GLOBAL_PERIOD_NEXT
    from .states import _ev
    g79 = _ev(f).get("global_79")       # the row's evidence, parsed or as the store keeps it
    if isinstance(g79, dict) and f.get("payer_kind") != "medicare" and f.get("actionable") == "correct_and_resubmit":
        return GLOBAL_79_NEXT           # the 79 left off one line (detect.global_79_twin); Medicare's reopening is below
    if f.get("signal") in ("DENIED_MISSING_MODIFIER", "EM_BUNDLED_NO_MODIFIER") and f.get("actionable") == "correct_and_resubmit":
        # the change the item's own facts name, as the step says (story._corrected_change): 25 in place of 57 beside only
        # minor procedures; 24 for a post-op visit, and only for an unrelated problem (stakes.postop_step)
        chg = named_change(f) or {}
        texts = ((MINOR_57_NEXT, MEDICARE_MINOR_57_NEXT) if chg.get("replaces") == "57" else
                 (POSTOP_24_NEXT, MEDICARE_POSTOP_24_NEXT) if chg.get("add") == "24" else None)
        if texts:
            if f.get("payer_kind") != "medicare":
                return texts[0]
            if _medicare_route(f) == "reopening":
                return texts[1]
    if f.get("payer_kind") == "medicare" and f.get("actionable") == "correct_and_resubmit":
        return MEDICARE_NEXT[_medicare_route(f)]
    return None


def _process(f: dict, own: dict | None = None) -> str:
    """Name the payer's own first-level process so the request lands in the right queue, and the longer window it goes under where a
    person checked that one covers it (states.longer_worked), or the payer would file it as late."""
    from .states import longer_worked
    longer = longer_worked(f)
    return " ".join(x for x in ((own or {}).get("process") or _first_level(f), (longer or {}).get("letter")) if x)


def _first_level(f: dict) -> str:
    grp, kind = f.get("payer_group") or "", f.get("payer_kind")
    from .codes import rule_facts
    # a rule that names its route (Anthem's clinical appeal, or the clinical appeal or payment dispute a BlueCard or
    # unknown member's denial may take) speaks for the item's own facts: its plan and its reason (catch-up review D)
    r = appeal_rule(f.get("payer_group"), kind, **rule_facts(f))
    if r.get("process"):
        return r["process"]
    if grp.startswith("Anthem") and kind in ("commercial", "supplement", "other"):
        return ("This is a Claim Payment Reconsideration, the first step of the Claim Payment Dispute process in the Anthem provider manual, "
                "filed within the two years the manual allows from the issue date of the Explanation of Payment.")
    if kind == "medicare":
        route = _medicare_route(f)
        if route == "reopening":
            return ("This is a request to reopen the initial determination shown on the remittance advice to correct a clerical error, "
                    "made within one year of that determination (42 CFR 405.980(b)(1)).")
        if route == "new_claim":
            return ("The claim was returned as unprocessable (remark code MA130), which carries no appeal rights; "
                    "it is being sent again as a new claim with the error corrected.")
        return "This is a request for redetermination of the initial determination shown on the remittance advice."
    if kind == "medicare_advantage":
        return "This is a contracted provider payment dispute filed under the plan's provider manual."
    return "This is a first-level provider payment dispute (reconsideration) filed under the plan's provider manual."


def _desk(f: dict, level: int = 1) -> str:
    """Who at the payer the letter is for: Medicare's first level is a redetermination (or a reopening), not a reconsideration;
    its second level is a reconsideration, at another contractor (the QIC). A fax at the second level names that desk."""
    if int(level or 1) >= 2:
        return "Reconsiderations (Qualified Independent Contractor)" if f.get("payer_kind") == "medicare" else "Provider Appeals, Second-Level Review"
    if f.get("payer_kind") == "medicare":
        return {"reopening": "Reopenings", "new_claim": "Claims"}.get(_medicare_route(f), "Redeterminations")
    return "Provider Appeals / Claim Reconsideration"


def _medicare_subject(f: dict, subject: str) -> str:
    """A Medicare Part B letter names the level it is: a redetermination or a reopening, never a reconsideration (the QIC's)."""
    if f.get("payer_kind") != "medicare":
        return subject
    word = {"reopening": "Request to reopen", "new_claim": "New claim (the original was returned as unprocessable)"}.get(
        _medicare_route(f), "Request for redetermination")
    for old in ("Request for reconsideration of denial", "Request for reconsideration of", "Request for reconsideration"):
        if subject.startswith(old):
            return word + subject[len(old):]
    return subject


def _header(d: dict, subject: str, show_phi: bool = False, own: dict | None = None) -> str:
    """The letter's head. Of a letter that asks for several services of other days (own's rows: a course of treatment), the claims and the days are
    the list's; of one that works the payer's newest answer, the remittance is that answer's; the clinician is the claim's (answer_letters.facts)."""
    f = d.get("answer") or d["finding"]
    late = d.get("latest") or {}
    remit = dict(d.get("remit") or {}, **{k: late[k] for k in ("trace_number", "payment_date") if late.get(k)})
    claim = dict(d.get("claim") or {}, **{k: late[k] for k in ("payer_claim_control_number",) if late.get(k)})
    who = d.get("clinician") or {"npi": f.get("rendering_provider_npi"), "name": f.get("rendering_provider_name")}
    days = sorted({x["svc"] for x in (own or {}).get("rows") or [] if x.get("svc")})
    more = " and those listed below" if len(days) > 1 else ""
    patient = "[patient name]    Member ID: [member ID]"
    if show_phi and (claim.get("patient_last") or claim.get("patient_id")):
        # only a number the payer labelled a member number: a Social Security number or tax ID is left for the biller to replace
        patient = f"{claim.get('patient_first') or ''} {claim.get('patient_last') or ''}".strip() + f"    Member ID: {member_number(claim) or '[member ID]'}"
    from .runtime import practice_today
    return "\n".join([
        f"{practice_today()}",          # the practice's date: a letter written at 8 PM Eastern carries that day's
        "",
        f"To: {remit.get('payer_name') or f.get('payer_name')}, {(own or {}).get('desk') or _desk(f)}",
        f"From: {PRACTICE['name']}, {PRACTICE['address']}, TIN {PRACTICE['tin']}, Group NPI {PRACTICE['npi']}",
        f"Re: {subject}",
        f"Patient: {patient}",
        f"Patient account (claim) number: {f.get('patient_control_number') or '[claim number]'}{more}    Payer claim number: "
        f"{claim.get('payer_claim_control_number') or '[payer claim number]'}{more}",
        (f"Dates of service: {days[0]} to {days[-1]}, each listed below" if more else f"Date of service: {f.get('service_date') or '[date of service]'}")
        + f"    Rendering provider: {who.get('name') or '[clinician]'} NPI {who.get('npi') or '[NPI]'}",
        f"Remittance: trace number {remit.get('trace_number') or '[check or EFT number]'}, dated {remit.get('payment_date') or f.get('payment_date') or '[date]'}{more}",
        "",
        _process(f, own),
        "",
        "",
    ])


def _closing(d: dict, ask: str, own: dict | None = None) -> str:
    from .states import longer_worked
    f = d.get("answer") or d["finding"]
    kind, sig = f.get("payer_kind"), f.get("signal") or ""
    legal: list[str] = []
    if kind in ("commercial", "supplement", "other"):
        if sig in ("UNDERPAID_VS_OWN_RATE", "MPPR_EXCESS", part_cut.SIGNAL) and part_cut.SAID_WHY not in (f.get("evidence") or ""):
            legal.append("To the extent this coverage is subject to Kentucky insurance law: " + LEGAL["KRS_708"])
        if sig == "TAKEBACK" or (own or {}).get("taken_back"):
            legal.append("To the extent this coverage is subject to Kentucky insurance law: " + LEGAL["KRS_714"])
        legal.append("To the extent this coverage is subject to Kentucky insurance law: " + LEGAL["KRS_702"] + " " + LEGAL["KRS_730"]
                     + " We request interest on the amount paid on reprocessing.")
        if sig in DOWNCODE_LETTER_SIGNALS or sig == "CODE_CHANGED":
            legal.append("If the member's coverage is issued in Indiana: " + LEGAL["IC_6_5"] + " The remittance shows no request for, and no "
                         "review of, the medical record before the code or payment level was changed.")
        if not (longer_worked(f) or {}).get("insured"):         # (its first lines say that the plan is fully insured)
            legal.append(LEGAL["ERISA"])
    elif kind == "medicare_advantage":
        legal.append(LEGAL["MA"])
    elif kind == "medicare" and _medicare_route(f) == "redetermination":
        legal.append(LEGAL["MEDICARE"])
    return "\n".join([
        "",
        ask,
        "",
        "\n\n".join(legal),
        "",
        "Please reprocess the claim and issue payment with a corrected remittance. If the determination is upheld, provide the written rationale, "
        "the specific policy or edit relied on, and the next level of appeal with its deadline.",
        "",
        "Sincerely,",
        "",
        "____________________________",
        f"Billing Department, {PRACTICE['name']}",
        f"Phone: {PRACTICE['phone']}    Fax: {PRACTICE['fax']}    Email: {PRACTICE['email']}",
    ])


def _month_words(m: str | None) -> str:
    try:
        return date(int(m[:4]), int(m[5:7]), 1).strftime("%B %Y")
    except (TypeError, ValueError, IndexError):
        return m or "[month]"


def fee_request_letter(s: dict) -> dict[str, Any]:
    """The request to one payer, as its remittances name it, to pay this practice by standard EFT with no fee. It is about
    the practice's payments, not a claim: no patient, no claim lines, no appeal rights or prompt-pay statutes. `s` is that
    payer's fee summary (api._fee_payers): cents and cents12, months, first_month and last_month, the 12-month period and
    the payment vendors the remittances name."""
    payer = s.get("payer_name") or s.get("payer_group") or "[payer]"
    subject = "Request for standard ACH electronic funds transfer with no payment fees"
    vendors = " and ".join(s.get("vendors") or []) or "a payment vendor"
    months = int(s.get("months") or 0)
    since = _month_words(s.get("first_month"))
    if s.get("cents12") and s.get("period_from"):
        amounts = (f"{money(s.get('cents12'))} in the 12 months {_month_words(s.get('period_from'))} to {_month_words(s.get('period_to'))}, "
                   f"and {money(s.get('cents'))} since {since} ({months} {'month' if months == 1 else 'months'} with a fee)")
    else:
        amounts = (f"{money(s.get('cents'))} between {since} and {_month_words(s.get('last_month'))} "
                   f"({months} {'month' if months == 1 else 'months'} with a fee)")
    from .runtime import practice_today
    letter = "\n".join([
        f"{practice_today()}",
        "",
        f"To: {payer}, Provider Services (electronic funds transfer enrollment)",
        f"From: {PRACTICE['name']}, {PRACTICE['address']}, TIN {PRACTICE['tin']}, Group NPI {PRACTICE['npi']}",
        f"Re: {subject}",
        "",
        f"Payments from {payer} to this practice have arrived through {vendors}, which withheld fees from them: {amounts}.",
        "",
        "We did not agree to a fee-based payment service. We request delivery of all payments by the standard health care electronic funds transfer "
        "(ACH CCD+ with the reassociation trace number, 45 CFR 162.1601 and 162.1602), with no enrollment in any virtual card or fee-based "
        "payment product, and written confirmation of the date the change takes effect. Our banking details will be supplied through your "
        "standard EFT enrollment process.",
        "",
        "Requested action: move this practice to standard ACH EFT with no fees, and refund the fees withheld to date.",
        "",
        "Sincerely,",
        "",
        "____________________________",
        f"Billing Department, {PRACTICE['name']}",
        f"Phone: {PRACTICE['phone']}    Fax: {PRACTICE['fax']}    Email: {PRACTICE['email']}",
    ])
    return {
        "finding_id": s.get("finding_id"), "signal": "FEE_SKIM", "subject": subject, "letter": letter, "payer_name": payer,
        "deadline_basis": "No filing window: ask once. Fees that keep arriving after the change was asked for show up again.",
        "process": None, "corrected_claim_instructions": None,
        "attachments": ["Copy of this letter", "Remittance pages showing the fee adjustments (PLB segments)"],
        "evidence": f"Payment fees withheld by {payer}: {amounts}. Vendors named on the remittances: {vendors}.",
        "deadline": None, "payer_contact": {"phone": None, "url": None},
    }


def _cost_share_words(ev: dict) -> str:
    """'deductible', 'deductible and coinsurance', ...: the member's cost shares an item on the patient carries (its
    evidence's to_patient, detect's build 1); '' for any other item."""
    share = ev.get("to_patient") if isinstance(ev, dict) else None
    if not isinstance(share, dict) or not share:
        return ""
    return " and ".join(k for k in ("deductible", "coinsurance", "copay") if share.get(k)) or "cost share"


def late_fix(f: dict) -> bool:
    """An appeal's (or a check's) denial open only under its payer's later window for a corrected claim, or for Medicare's reopening (states'
    open_late with the late window 'corrected' or 'reopening', as the analysis stored it: past its window to appeal), or under any rule route_of reads that
    window under (states.LATE_KIND_RULES: a person's Started keeps it): worked by a corrected claim, never an appeal, as its
    kind of work says in every list (insights.work_type, LATE_FIX_FROM; the review of 11 Dec 2026: the export said "Fix and
    resubmit" beside the signal's appeal)."""
    from .insights import LATE_FIX_FROM, LATE_FIX_KINDS, LATE_FIX_NOT, work_type
    from .states import LATE_KIND_RULES
    return (f.get("state_rule") in LATE_KIND_RULES and f.get("late_kind") in LATE_FIX_KINDS and f.get("signal") not in LATE_FIX_NOT
            and work_type(f.get("signal"), f.get("actionable"), f.get("carc")) in LATE_FIX_FROM)


# The remarks that say what a claim went out without, by what it lacked: a late dispute asks for it (named_change's 'supply'),
# and story._corrected_change reads this same table to say what a corrected claim supplies, so the two never part (review of
# 13 Dec 2026: MA65 was a diagnosis to the corrected claim and nothing to the dispute, which then argued the claim as billed)
SUPPLY_RARCS = (("diagnosis", frozenset({"MA63", "M64", "M76", "M81", "MA65"})), ("taxonomy", frozenset({"N255"})),
                ("referrer", frozenset({"N285", "N286", "N264", "N265"})))


def named_change(f: dict) -> dict | None:
    """The change to the line the item's own facts name, where the rules know how it went out wrong: modifier 79 left off a
    line denied inside another surgery's global period while a paid line of the same claim and day carries it
    (detect.global_79_twin: {'add': '79', 'twin', 'remark'}); modifier 57 on a visit whose same-day procedures all have a
    0- or 10-day global period, where 25 is the modifier (EM_BUNDLED_MOD57_MINOR, or a modifier denial whose evidence names
    such a day: {'add': '25', 'replaces': '57', 'same'}); a visit billed with no modifier beside a same-day procedure, which
    takes 25 ({'add': '25', 'same'}), or inside the same clinician's earlier surgery's global period with no procedure that
    day, which takes 24 and only for an unrelated problem (EM_BUNDLED_NO_MODIFIER, stakes.postop_of: {'add': '24',
    'postop'}); or what a missing-information remark says the claim lacked: the diagnosis of the condition treated, the
    billing provider's taxonomy, the referring or ordering provider (DENIED_MISSING_INFO: {'supply': what, 'remark'}).
    None where only the note can say. A dispute past the payer's corrected-claim limit asks for that change, never for the
    line as billed, which is what the payer denied (reviews of 11 Dec 2026)."""
    from .codes import GLOBAL_DAYS
    from .states import _ev
    sig = f.get("signal") or ""
    ev = _ev(f)
    g79 = ev.get("global_79")
    if sig == "DENIED_MISSING_MODIFIER" and isinstance(g79, dict) and g79.get("code"):
        return {"add": g79.get("mod") or "79", "twin": str(g79["code"]), "remark": g79.get("remark")}
    mods = {m.strip() for m in str(f.get("modifiers") or "").split(",") if m.strip()}
    same = [str(c) for c in (ev.get("same_day_codes") or []) if c]
    # story._corrected_change's reading of the day: a procedure with no global period counts as none
    minor = bool(same) and all((GLOBAL_DAYS.get(c) or 0) in (0, 10) for c in same)
    if sig == "EM_BUNDLED_MOD57_MINOR" or (sig == "DENIED_MISSING_MODIFIER" and "57" in mods and minor):
        return {"add": "25", "replaces": "57", "same": [c for c in same if GLOBAL_DAYS.get(c) in (0, 10)] or same}
    if sig == "EM_BUNDLED_NO_MODIFIER":
        # the rule's own title: billed with a procedure and no modifier 25; a post-op visit (story._corrected_change reads it
        # first, through stakes.postop_step) takes 24 instead, and only for a problem unrelated to that surgery
        post = ev.get("postop")
        if isinstance(post, dict) and post.get("procedure"):
            return {"add": "24", "postop": post}
        return {"add": "25", "same": same}
    if sig == "DENIED_MISSING_INFO":
        rarcs = {x.strip() for x in str(f.get("rarc") or "").split(",") if x.strip()}
        for what, said in SUPPLY_RARCS:
            if rarcs & said:
                return {"supply": what, "remark": sorted(rarcs & said)[0]}
    return None


def _late_change_next(chg: dict) -> str:
    """The Worklist's and the item box's "What to do" for a late dispute asking for the change named_change gives."""
    if chg.get("supply"):
        return LATE_SUPPLY_NEXT[chg["supply"]]
    if chg.get("add") == "79":
        return LATE_79_NEXT
    if chg.get("replaces") == "57":
        return LATE_25_NEXT
    return LATE_24_NEXT if chg.get("add") == "24" else LATE_ADD_25_NEXT


def limit_unconfirmed(f: dict) -> bool:
    """The corrected-claim limit an item is dated by is one RemitWatch estimates, not one the payer's own manual sets (its
    deadline basis marks that limit "(not confirmed ...)", before what it says of a later window to dispute: detect._dated).
    A late dispute past such a limit says so, with what to check, instead of saying flatly that the limit passed (review of
    11 Dec 2026: a guide's example of an agreement's 90 days, not this practice's agreement)."""
    return "not confirmed" in str(f.get("deadline_basis") or "").split(". After that, a dispute")[0]


def late_dispute(f: dict) -> bool:
    """A corrected claim's denial open only under its payer's later window to dispute the answer (states' open_late with the
    late window 'appeal', as the analysis stored it: past the payer's corrected-claim limit), or under any rule route_of reads
    that window under (states.LATE_KIND_RULES: a person's Started keeps the dispute, the review of 14 Dec 2026, M1). Its
    packet is a dispute of the answer, never a corrected claim the payer no longer takes (the judge read of 11 Dec 2026)."""
    from .states import LATE_KIND_RULES
    return (f.get("actionable") == "correct_and_resubmit" and f.get("state_rule") in LATE_KIND_RULES and f.get("late_kind") == "appeal"
            and f.get("signal") not in ("EMA_DENIED", "REJECTED_PRE_PAYER", "NOT_SENT"))


def has_letter(f: dict) -> bool:
    """Whether the app can write a letter for the item (`f`: its row). It writes one from the payer's remittance: a refusal that only EMA's postings
    show has none, nor does a pattern or a context row. A takeback and a card fee are written from the payment itself."""
    return bool(f.get("claim_key")) or f.get("signal") in ("TAKEBACK", "FEE_SKIM")


def build_packet(d: dict, show_phi: bool = False, clinical: list[str] | None = None) -> dict[str, Any]:
    """`clinical` is the list of paragraphs written from the reviewed note; without it the letter carries prompts in brackets."""
    f = d.get("answer") or d["finding"]        # (under the payer's newest answer, where the item's page works that one: answer_letters.facts)
    sig = f["signal"]
    if sig == "FEE_SKIM":
        # a payer's fees are one request about its payments, never a claim appeal: the summary of all its fee months when
        # the caller has it, else this month alone
        ev = f.get("evidence") or {}
        one = {"payer_name": f.get("payer_name"), "payer_group": f.get("payer_group"), "cents": f.get("shortfall_cents"), "cents12": 0,
               "months": 1, "first_month": f.get("month"), "last_month": f.get("month"),
               "vendors": ["Zelis"] if any("ZELIS" in str(k).upper() for k in (ev.get("references") or {})) else []}
        return dict(fee_request_letter(d.get("fee_summary") or one), finding_id=f.get("finding_id"))
    code = f.get("procedure_code") or ""
    ev0 = f.get("evidence") or {}
    orig = f.get("original_procedure_code") or ev0.get("billed_code") or ev0.get("charge_implies")
    if orig == code:
        orig = None
    payer = f.get("payer_group") or f.get("payer_name")
    attachments = ["Copy of this letter", "Copy of the 835 remittance page for this claim (or the payer EOB)", "Copy of the submitted claim (CMS-1500 image or 837 print)"]
    corrected_claim = None

    # a visit refused as part of a surgery's payment, where the day calls for more than one modifier or for one left off; then the letter of
    # the answer's own kind, from the facts the item's page reads: one letter for a course, the record asked for, a payment taken back, ...
    from . import answer_letters, surgery_days
    around = surgery_days.letter(f, clinical, _allowed(f))
    own = None if around else answer_letters.letter(d, clinical)
    if around or own:
        subject, body, ask = (around or own)["subject"], (around or own)["body"], (around or own)["ask"]
        attachments += (around or own)["attachments"]
    elif sig in DOWNCODE_LETTER_SIGNALS:
        billed = orig or code
        kept_code = sig in ("DOWNCODE_LEVEL_REDUCED", "DOWNCODE_RATE", "DOWNCODE_LEVEL_DENIED") or not orig
        like = ev0.get("paid_like")
        if sig == "DOWNCODE_LEVEL_DENIED":
            subject = f"Request for reconsideration: office visit {billed} denied as not supported at the level billed ({f.get('carc') or f.get('rarc') or 'level of service'})"
            what = f"We dispute the denial of the office visit, CPT {billed}, on the date of service above for the stated reason that the level of service is not supported."
        elif sig == "DOWNCODE_LINE_SWAP":
            subject = f"Request for reconsideration: office visit {billed} denied and a lower level paid in its place"
            what = (f"We dispute the denial of the office visit billed as CPT {billed} and the payment of CPT {ev0.get('paid_line_code') or '[lower level]'} "
                    "in its place on the date of service above.")
        elif kept_code:
            subject = f"Request for reconsideration: payment for office visit {billed} reduced for level of care ({f.get('carc') or 'reason code 186'})"
            what = (f"We dispute the reduction in payment for the office visit, CPT {billed}, on the date of service above. The remittance keeps the code we billed "
                    f"and reduces the allowed amount with a level of care adjustment{', to the amount the plan pays for CPT ' + like if like else ''}.")
        else:
            subject = f"Request for reconsideration of evaluation and management level reduction, {billed} paid as {code}"
            what = f"We dispute the reduction of the office visit on the date of service above from CPT {billed} to CPT {code}."
        if clinical:
            support = ["The documentation, attached, supports the level billed as follows:", ""] + [("  " + p) for p in clinical]
        else:
            support = [
                "The documentation, attached, supports that level as follows:",
                "",
                "  Number and complexity of problems addressed: [describe: for example two or more stable chronic conditions, or one chronic condition with exacerbation, or an undiagnosed new problem with uncertain prognosis]",
                "  Amount and complexity of data reviewed and analyzed: [describe: external records reviewed, tests ordered or reviewed, independent historian, discussion with another physician]",
                "  Risk of complications or morbidity of patient management: [describe: prescription drug management, decision regarding minor or major surgery, social determinants limiting treatment]",
                "  Total time on the date of the encounter, if used instead of MDM: [minutes and activities]",
            ]
        anthem = (f.get("payer_group") or "").startswith("Anthem") and f.get("payer_kind") in ("commercial", "supplement", "other")
        method = ("The plan's provider manual states that it reviews evaluation and management claims before payment to decide whether the level submitted "
                  "is higher than the level supported on the claim. A claim carries diagnosis codes. It does not carry the problems addressed, the data "
                  "reviewed or the risk of management, which are the elements that set the level under CPT. The level of this visit can only be judged "
                  "from the medical record, and the record was not requested." if anthem else
                  "The claim was adjudicated at a lower level without a request for records and without a stated clinical basis. A level reduction made "
                  "from claim data alone is not a determination of the service that was documented and rendered.")
        denied = sig == "DOWNCODE_LEVEL_DENIED"         # (refused outright: no lower level was paid, and there is no difference to ask for)
        if denied and not anthem:
            method = ("The visit was denied without a request for records and without a stated clinical basis. A denial made from claim data alone is not a "
                      "determination of the service that was documented and rendered.")
        body = "\n".join([
            what,
            "",
            f"The visit was coded under the AMA CPT office or other outpatient evaluation and management guidelines in effect on the date of service, "
            f"which select the level by medical decision making (MDM) or by total time on the date of the encounter. CPT {billed} "
            f"requires {EM_MDM.get(billed, '[level]')} MDM. " + support[0],
            *support[1:],
            "",
            method,
            "",
            f"We ask that the claim be reprocessed at the level billed, and that we be given the written rationale and the edit or policy relied on if the {'denial' if denied else 'reduction'} is upheld.",
        ])
        ask = f"Requested action: reprocess CPT {billed} as billed and pay {_allowed(f)}." if denied and not f.get("allowed_cents") else (
               f"Requested action: reprocess CPT {billed} as billed and pay the difference of {money(f.get('shortfall_cents'))} (expected allowed "
               f"{money(f.get('expected_cents'))} versus {money(f.get('allowed_cents'))} allowed)." if f.get("expected_cents") else
               f"Requested action: reprocess CPT {billed} as billed and pay the plan's allowed amount for it.")
        kinds = _cost_share_words(ev0)
        if kinds:
            # a visit allowed at a lower level's rate with all of it on the member's cost share (build 1: the check of 5 Dec,
            # problem 13): the plan pays nothing more until it reprocesses, so the letter asks for the reprocess
            body += (f"\n\nThe whole allowed amount was applied to the member's {kinds}. Please recalculate the member's cost share and "
                     "the plan's payment on the allowed amount of the level billed.")
            ask = (f"Requested action: reprocess CPT {billed} as billed at the expected allowed amount of {money(f.get('expected_cents'))} "
                   f"(versus {money(f.get('allowed_cents'))} allowed), with the member's cost share and the plan's payment recalculated on it.")
        attachments += ["Complete progress note for the date of service, signed", "Any orders, results, outside records and prescriptions referenced in the note", "AMA CPT E/M MDM table (2021 guidelines) with the applicable rows highlighted"]
    elif sig == part_cut.SIGNAL:
        subject, body, ask = part_cut.letter(dict(f, evidence=ev0), money, _cost_share_words(ev0))
        attachments += ["The note of the date of service, with the part that shows the two services were separate"]
    elif new_patient.letter(f):
        subject, body, ask = new_patient.letter(f)
        attachments += ["Complete progress note for the date of service, signed"]
    elif late_dispute(f) and followup.dispute(f):
        # past the payer's corrected-claim limit, a line that lacks a modifier the patient's other surgeries ask for (followup)
        why, how, enclosed = followup.dispute(f)
        mods = ",".join(m.strip() for m in str(f.get("modifiers") or "").split(",") if m.strip())
        billed = f"{code}-{mods}" if mods else code
        subject = f"Claim payment dispute: {billed} denied ({f.get('carc')} {_why(f)})".replace(" )", ")")
        body = "\n".join([
            f"CPT {billed} on the date of service above was denied with {_said(f)}.", "", why,
            *(["", "The attached note documents it:", "", *("  " + p for p in clinical)] if clinical else []), "",
            f"We ask that CPT {code} be reprocessed {how} and paid."])
        ask = f"Requested action: reprocess CPT {code} {how} and pay {_allowed(f)}."
        attachments += enclosed
    elif late_dispute(f) and named_change(f):
        # a corrected claim's denial past the payer's corrected-claim limit whose line went out wrong in a way its own facts
        # name (named_change): the dispute asks for that change, never for the line as billed, which is what the plan denied
        chg = named_change(f)
        mods = ",".join(m.strip() for m in str(f.get("modifiers") or "").split(",") if m.strip())
        billed = f"{code}-{mods}" if code and mods else code
        subject = f"Claim payment dispute: {billed or 'claim'} denied ({f.get('carc')} {_why(f)})".replace(" )", ")")
        said = f"{'CPT ' + billed if billed else 'The line'} on the date of service above was denied with {_said(f)}."
        note = ("\n\n" + "\n".join("  " + p for p in clinical)) if clinical else ""
        if chg.get("supply"):
            # what a missing-information remark says the claim went out without: the dispute supplies it
            what, blank, want, encl = {
                "diagnosis": ("the claim's diagnosis was missing or invalid", "The condition treated, as the attached note documents, "
                              "is [the diagnosis code and its description]", "with that diagnosis listed first",
                              ["Complete progress or procedure note for the date of service, signed"]),
                "taxonomy": ("the billing provider's taxonomy on the claim was missing or invalid", "The billing provider's taxonomy, as "
                             "enrolled with the plan, is [the taxonomy code]", "with that taxonomy", []),
                "referrer": ("the referring or ordering provider on the claim was missing or invalid", "The referring or ordering provider "
                             "is [the provider's name and NPI], as the attached referral or order documents", "with that provider",
                             ["The referral or order naming the referring or ordering provider"]),
            }[chg["supply"]]
            body = "\n".join([said, "", f"The remark says {what}. {blank}." + (note if chg["supply"] == "diagnosis" else ""), "",
                              f"We ask that CPT {code} be reprocessed {want} and paid."])
            named = {"diagnosis": "with the diagnosis named above listed first", "taxonomy": "with the taxonomy named above",
                     "referrer": "with the referring or ordering provider named above"}[chg["supply"]]
            ask = f"Requested action: reprocess CPT {code} {named} and pay {_allowed(f)}."
            attachments += encl
        elif chg.get("add") == "24":
            # a post-op visit billed with no modifier (stakes.postop_of): 24, and only for a problem unrelated to that surgery
            post = chg.get("postop") or {}
            span = f"{post['global_days']}-day global period" if post.get("global_days") else "global period"
            why = (f"The visit, CPT {code}, treated a problem unrelated to the earlier surgery, CPT {post.get('procedure')} on "
                   f"{post.get('procedure_date')}, whose {span} the date of service falls in, as the attached note documents"
                   + (":" + note if note else ": [describe the unrelated problem evaluated and managed]."))
            body = "\n".join([said, "", why, "", "Modifier 24, an unrelated evaluation during a postoperative period, applies to it and "
                              "was left off the claim.", "", f"We ask that CPT {code} be reprocessed with modifier 24 and paid."])
            ask = f"Requested action: reprocess CPT {code} with modifier 24 and pay {_allowed(f)}."
            attachments += ["Complete progress note for the date of service, signed"]
        elif chg.get("add") == "25" and not chg.get("replaces"):
            # a visit billed with no modifier beside a same-day procedure: 25, left off the claim
            same_day = ", ".join(chg.get("same") or []) or "procedure"
            why = (f"The visit, CPT {code}, was a significant, separately identifiable evaluation beyond the pre-procedure work of the "
                   f"same-day {same_day}, as the attached note documents" + (":" + note if note else ": [describe the separate problem "
                                                                                      "evaluated and managed]."))
            body = "\n".join([said, "", why, "", "Modifier 25 says so, and it was left off the claim.", "",
                              f"We ask that CPT {code} be reprocessed with modifier 25 and paid."])
            ask = f"Requested action: reprocess CPT {code} with modifier 25 and pay {_allowed(f)}."
            attachments += ["Complete progress note for the date of service, signed", "Procedure note for the same-day procedure"]
        elif chg["add"] == "79":
            why = (f"CPT {code} was unrelated to the earlier surgery whose global period the date of service falls in, as the attached "
                   "operative note documents" + (":" + note if note else ": [describe the site or problem it treated, and why it was not "
                                                                        "part of the earlier surgery's care]."))
            body = "\n".join([said, "", why, "", f"CPT {chg['twin']}-79 on the same claim, for the same date of service, says the same, and "
                              f"the plan paid it. Modifier 79 was left off CPT {code}.", "",
                              f"We ask that CPT {code} be reprocessed with modifier 79 and paid."])
            ask = f"Requested action: reprocess CPT {code} with modifier 79 and pay {_allowed(f)}."
            attachments += ["Operative note for the date of service, signed"]
        else:
            same_day = ", ".join(chg.get("same") or []) or "the same-day procedure"
            why = (f"The visit, CPT {code}, was a significant, separately identifiable evaluation beyond the pre-procedure work of the "
                   f"same-day {same_day}, as the attached note documents" + (":" + note if note else ": [describe the separate problem "
                                                                                      "evaluated and managed]."))
            body = "\n".join([said, "", why, "", "Those procedures have a 0- or 10-day global period, so the visit takes modifier 25. "
                              "Modifier 57, which the claim carried, applies to the decision for a major surgery only.", "",
                              f"We ask that CPT {code} be reprocessed with modifier 25 in place of 57 and paid."])
            ask = f"Requested action: reprocess CPT {code} with modifier 25 in place of 57 and pay {_allowed(f)}."
            attachments += ["Complete progress note for the date of service, signed", "Procedure note for the same-day procedure"]
    elif late_dispute(f) or as_billed(f) or sig == "DENIED_MISSING_MODIFIER" and _marks(f):
        # a corrected claim's denial past the payer's corrected-claim limit, open only under its window to dispute the answer
        # (states' open_late or a person's Started, late window 'appeal': late_dispute), or a modifier denial the payer paid as billed on its other lines
        # (states.paid_as_billed), or one refused for a missing modifier with one on it, sent again as it was: a dispute of the answer as billed
        pab = as_billed(f)
        mods = ",".join(m.strip() for m in str(f.get("modifiers") or "").split(",") if m.strip())
        billed = f"{code}-{mods}" if code and mods else code
        subject = f"Claim payment dispute: {billed or 'claim'} denied ({f.get('carc')} {_why(f)})".replace(" )", ")")
        body = "\n".join([
            f"{'CPT ' + billed if billed else 'The claim'} on the date of service above was denied with {_said(f)}."
            + (f" The line went out with modifier {' and '.join(_marks(f))}, as the copy of the claim shows." if sig == "DENIED_MISSING_MODIFIER" and _marks(f) else ""),
            "",
            ("The claim was billed correctly, as the attached record documents:\n\n" + "\n".join("  " + p for p in clinical)) if clinical else
            "The claim was billed correctly, as the attached record documents: [describe what the note shows that supports the code and "
            "its modifiers as billed].",
            *(["", f"The plan has paid as billed {pab['n']} other {'line' if int(pab['n']) == 1 else 'lines'} of CPT "
                   f"{', '.join(pab.get('codes') or [code])} with modifier {','.join(pab.get('modifiers') or [])} that it first denied "
                   f"for the same reason, with the modifier unchanged and no corrected claim, most recently on {pab.get('last')}."]
              if pab else []),
            "",
            "We ask that the line be reprocessed as billed and paid.",
        ])
        ask = f"Requested action: reprocess {'CPT ' + billed if billed else 'the claim'} as billed and pay {_allowed(f)}."
        attachments += ["Complete progress or procedure note for the date of service, signed"]
    elif sig == "CODE_CHANGED":
        subject = f"Request for reconsideration: procedure code changed by the payer from {orig} to {code}"
        body = "\n".join([
            f"The service on the date of service above was billed as CPT {orig} and adjudicated as CPT {code} (the remittance reports the submitted code in SVC06). "
            "No request for records preceded the change and no rationale was provided.",
            "",
            f"CPT {orig} correctly describes the service performed and documented: [describe the procedure, site, size or stage, and why {orig} rather than {code} applies]. "
            "A payer may not unilaterally recode a service without reviewing the documentation; if the plan maintains that a different code applies, "
            "we ask for the written clinical and coding rationale.",
            "",
            f"We ask that the line be reprocessed as CPT {orig} as billed.",
        ])
        ask = f"Requested action: reprocess CPT {orig} as billed and pay the difference of {money(f.get('shortfall_cents'))}."
        attachments += ["Procedure or operative note for the date of service", "Pathology report if applicable"]
    elif sig in ("EM_BUNDLED_MOD25", "EM_BUNDLED_MOD57_MAJOR", "EM_BUNDLED_MOD24") or surgery_package.asks(f):
        mod = {"EM_BUNDLED_MOD25": "25", "EM_BUNDLED_MOD24": "24", "EM_BUNDLED_NO_MODIFIER": ""}.get(sig, "57")
        marks = [m.strip() for m in str(f.get("modifiers") or "").split(",") if m.strip()]
        visit = f"{code}-{','.join(marks)}" if marks else f"{code}-{mod}" if mod else code      # (every modifier it was billed with)
        same_day = _same_day(f)
        subject = f"Request for reconsideration: evaluation and management service {visit} denied as included in a procedure ({f.get('carc')})"
        around = followup.visit_letter(f)       # the patient's surgeries on other bills, and the modifier each asks for
        if mod == "57" and followup.visit_of(f).get("major"):
            same_day = ", ".join(x["code"] for x in followup.visit_of(f)["major"])
        # the modifiers argued: the billed one, or the ones another problem beside a planned or earlier surgery asks for (by the
        # diagnoses billed: surgery_package), never the decision for surgery of a surgery that was planned before
        argued = surgery_package.asks(f) or [mod]
        rationales = []
        if "25" in argued:
            rationales.append("Modifier 25 identifies a significant, separately identifiable evaluation and management service by the same physician on the same "
                         "day as a procedure. Under the CMS National Correct Coding Initiative Policy Manual, Chapter I, the decision to perform a minor "
                         "procedure is included in the procedure, but the evaluation and management of a separate problem, or work significantly beyond "
                         "the usual pre-procedure work, is separately reportable with modifier 25. The documentation shows a separate problem was "
                         "evaluated and managed: [describe the separate problem(s), history, exam, assessment and plan distinct from the procedure].")
        if "57" in argued:
            rationales.append("Modifier 57 identifies the evaluation and management service at which the decision to perform a major surgery (90-day global) "
                         f"was made, on the day of or the day before the procedure ({same_day}). The global surgical package does not include the visit "
                         "at which the decision for surgery was made. The note documents the evaluation and the decision for surgery: [describe].")
        if "24" in argued:
            rationales.append("Modifier 24 identifies an unrelated evaluation and management service during a postoperative period. The visit addressed a "
                         "condition unrelated to the prior procedure: [describe the unrelated problem and its management].")
        rationale = "\n\n".join(rationales)
        if clinical:
            rationale = "\n\n".join(x.split(": [describe")[0].rstrip(".") + "." for x in rationales) + " The note documents the following:\n\n" \
                + "\n".join("  " + p for p in clinical)
        body = "\n".join([
            (f"The office visit {visit} on the date of service above was denied for its modifier, " if str(f.get("carc")) in ("4", "16") else
             f"The office visit {visit} on the date of service above was denied as part of {surgery_package.surgery_words(f)}, "
             if surgery_package.asks(f) else
             # (24 answers a surgery done before: "on the same day" only where the day has another service)
             f"The office visit {visit} on the date of service above was denied as included in another service"
             + (f" on the same day{f' ({same_day})' if same_day else ''}, " if same_day or argued != ["24"] else ", "))
            + f"{_said(f)}.",
            "",
            rationale,
            *([around] if around else []),
            "",
            "The attached documentation supports a separately payable service. We ask that the line be reprocessed and paid.",
        ])
        ask = f"Requested action: reprocess line {visit}{surgery_package.how(f)} and pay {_allowed(f)}."
        papers = {"25": "Procedure note for the same-day procedure", "57": "Operative note of the surgery decided on", "24": "Operative note of the earlier surgery"}
        attachments += ["Complete progress note for the date of service showing the separate E/M work",
                        *([papers[m] for m in ("25", "57", "24") if m in argued] or [papers["25"]])]
    elif sig == "PROCEDURE_BUNDLED" and (f.get("evidence") or {}).get("strap_with"):
        # a strap denied CO-96 with N180 beside a surgery the plan paid that day (detect.strap_with): the plan's coding rule
        surgery = f["evidence"]["strap_with"]
        subject = f"Request for reconsideration: {code} denied beside {surgery} ({f.get('carc')} {_why(f)})"
        body = "\n".join([
            f"CPT {code} on the date of service above, beside CPT {surgery} on the same claim, which the plan paid, was denied with {_said(f)}.",
            "",
            "The denial applies the plan's coding rule for a strap applied with a surgery, not a benefit the plan excludes. The strapping "
            f"was a service separate from {surgery}, as the attached operative note documents: "
            + ("\n\n" + "\n".join("  " + p for p in clinical) if clinical else "[describe the site and the problem it treated]."),
            "",
            "We ask that the line be reprocessed and paid.",
        ])
        ask = f"Requested action: reprocess CPT {code} and pay {_allowed(f)}."
        attachments += ["Operative note for the date of service"]
    elif sig in ("PROCEDURE_BUNDLED", "ADDON_BUNDLED") and global_period_remarks(f):
        # CO-97 with N525, or with M144 after an earlier surgery on file (global_period_remarks): the payer put the line inside
        # another surgery's global period. The letter argues what the item's step argues, modifier 79 (a procedure unrelated to
        # that surgery) with the operative note, or the line as billed where it carries 79, 58 or 78 (global_modifier); never
        # that no NCCI edit bundles the codes, nor a separate lesion, site or session, which answer a bundle of the same day and
        # are denied again (review of 11 Dec 2026)
        said = global_period_remarks(f)
        g = ev0.get("global_of") if isinstance(ev0, dict) and isinstance(ev0.get("global_of"), dict) else {}
        marks = _marks(f)
        billed = f"{code}-{','.join(marks)}" if code and marks else code
        swap = [m for m in marks if m in ("59", "XE", "XP", "XS", "XU")]
        subject = f"Request for reconsideration: {code} denied inside another surgery's global period ({f.get('carc')} {' and '.join(said)})"
        span = f"{g['global_days']}-day global period" if g.get("global_days") else "global period"
        who = "Medicare" if f.get("payer_kind") == "medicare" else "The plan"
        where = (f"{who} counted it as part of the global period of an earlier surgery, CPT {g['code']} on {g['date']}, whose {span} "
                 "covers the date of service." if g.get("code") and g.get("date") else
                 f"{who} counted it as part of the global period of an earlier surgery.")
        held = global_modifier(f)
        if held in ("58", "78"):
            # billed with 58 or 78: the claim says the line was not unrelated to that surgery, and the letter argues it as
            # billed, never that it was unrelated or that 79 was left off (review 3 of 13 Dec 2026)
            prompt = {"58": "[describe how it was staged or planned at the earlier surgery, or how it was more extensive than it]",
                      "78": "[describe the complication of the earlier surgery and the return to the operating or procedure room to "
                            "treat it]"}[held]
            why = (f"CPT {code} was {HELD_WORDS[held]}, as the attached operative note documents"
                   + (":\n\n" + "\n".join("  " + p for p in clinical) if clinical else f": {prompt}."))
        else:
            why = (f"CPT {code} was unrelated to that surgery: it treated a different problem or site, as the attached operative note "
                   "documents" + (":\n\n" + "\n".join("  " + p for p in clinical) if clinical else
                                  ": [describe the problem or site it treated, and why it was not part of the earlier surgery's care]."))
        rule79 = "Modifier 79, an unrelated procedure by the same physician during the postoperative period,"
        if held == "79":
            mod = "It was billed with modifier 79, an unrelated procedure by the same physician during the postoperative period, which says the same."
            want, act = f"We ask that CPT {billed} be reprocessed as billed and paid.", f"reprocess CPT {billed} as billed"
        elif held:
            mod = {"58": "It was billed with modifier 58, a staged or related procedure by the same physician during the postoperative "
                         "period, which is paid apart from the earlier surgery's global payment.",
                   "78": "It was billed with modifier 78, an unplanned return to the operating or procedure room by the same physician "
                         "for a related procedure during the postoperative period, which is paid apart from the earlier surgery's "
                         "global payment."}[held]
            want, act = f"We ask that CPT {billed} be reprocessed as billed and paid.", f"reprocess CPT {billed} as billed"
        elif swap:
            mod = (f"{rule79} applies to it. Modifier{'s' if len(swap) > 1 else ''} {' and '.join(swap)}, which the claim carried, "
                   f"describe{'' if len(swap) > 1 else 's'} a distinct procedure on the same day, not one in an earlier surgery's "
                   "postoperative period.")
            want = f"We ask that CPT {code} be reprocessed with modifier 79 in place of {' and '.join(swap)} and paid."
            act = f"reprocess CPT {code} with modifier 79 in place of {' and '.join(swap)}"
        else:
            mod = f"{rule79} applies to it and was left off the claim."
            want, act = f"We ask that CPT {code} be reprocessed with modifier 79 and paid.", f"reprocess CPT {code} with modifier 79"
        body = "\n".join([
            f"{'CPT ' + billed if billed else 'The line'} on the date of service above was denied with {_said(f)}.",
            "", where, "", why, "", mod, "", want,
        ])
        ask = f"Requested action: {act} and pay {_allowed(f)}."
        attachments += ["Operative note for the date of service, signed"]
    elif sig in ("PROCEDURE_BUNDLED", "ADDON_BUNDLED"):
        same_day = _same_day(f)
        subject = f"Request for reconsideration: {code} denied as included in another service ({f.get('carc')})"
        body = "\n".join([
            f"CPT {code} on the date of service above was denied as included in another service{f' ({same_day})' if same_day else ''}, {_said(f)}.",
            "",
            ("This code is an add-on code reported in addition to its primary procedure; add-on codes are not subject to multiple procedure reduction and are payable with the primary service (CPT Appendix D; CMS MPFS status indicator). " if sig == "ADDON_BUNDLED" else
             "There is no National Correct Coding Initiative procedure-to-procedure edit that bundles this service into the other services on this claim, or the edit allows a modifier and the services were distinct (separate lesion, separate site, or separate session) as documented. "
             + ("Mohs micrographic surgery stages (17311 to 17315) and reconstructive repairs or flaps performed by the same surgeon are separately reportable under CPT and NCCI guidance. "
                if re.search(r"\b1731[1-5]\b", f"{code} {same_day}") else "")),
            ("The procedure note, attached, documents the following:\n\n" + "\n".join("  " + p for p in clinical)) if clinical else
            "[Describe the lesion(s), site(s), stage(s) and the distinct work performed.]",
            "",
            "We ask that the line be reprocessed and paid.",
        ])
        ask = f"Requested action: reprocess CPT {code} and pay {_allowed(f)}."
        attachments += ["Operative or procedure note(s) for the date of service", "Pathology report(s) if applicable", "NCCI PTP edit table excerpt for the code pair (showing no edit, or modifier indicator 1)"]
    elif sig in ("DENIED_MEDICAL_NECESSITY", "DENIED_LEVEL_OF_SERVICE", "DENIED_FREQUENCY", "DENIED_AUTH", "DENIED_PROVIDER", "DENIED_ENROLLMENT", "DENIED_NONCOVERED", "DENIED_OTHER", "CLAIM_DENIED_UNPAID", "DENIED_DUPLICATE_UNPAID", "DENIED_TIMELY_FILING", "DENIED_MISSING_PRIMARY"):
        subject = f"Request for reconsideration of denial: {code or 'claim'} ({f.get('carc')} {_why(f)})"
        reasons = {
            "DENIED_MEDICAL_NECESSITY": "The service was medically necessary and is covered under the applicable coverage policy. The attached records document the diagnosis, the indication, the treatment plan and the clinical findings that support the service: [summarize].",
            "DENIED_LEVEL_OF_SERVICE": "The plan states that the information submitted does not support the service as billed. The attached records document the lesion, the site, the indication and each stage or component of the procedure performed: [summarize].",
            "DENIED_FREQUENCY": "The number of units or frequency billed reflects the services actually rendered and documented: [describe counts, sites, fractions or sessions and the policy that allows them].",
            "DENIED_AUTH": "The service [was authorized under reference number ___ / did not require prior authorization under the plan's policy / was urgent and authorization could not be obtained in advance]. We request retroactive authorization and reprocessing.",
            "DENIED_PROVIDER": "The rendering provider is enrolled and credentialed with the plan [effective date ___, provider ID ___]. We request that the provider record be corrected and the claim reprocessed.",
            "DENIED_ENROLLMENT": "The rendering provider is enrolled and credentialed with the plan [effective date ___, provider ID ___]. We request that the provider record be corrected and the claim reprocessed.",
            "DENIED_NONCOVERED": "The service is a covered benefit under the member's plan [cite the plan document or coverage policy]. If the plan maintains the service is not covered, provide the specific exclusion and confirm the member may be billed.",
            "DENIED_DUPLICATE_UNPAID": "This service was denied as a duplicate; however, no payment was ever issued for it on any remittance. Please identify the original payment (check number and date) or reprocess the line for payment.",
            "DENIED_TIMELY_FILING": "The claim was submitted within the filing limit. Proof of timely submission is attached (clearinghouse acceptance report / 277CA with date). We request that the timely-filing denial be reversed.",
            "DENIED_MISSING_PRIMARY": "The qualifying primary service was rendered and billed on the same claim; if the primary line was denied, that denial is also being appealed. Please reprocess both lines together.",
            "DENIED_OTHER": "[State the basis for reconsideration.]",
            "CLAIM_DENIED_UNPAID": "[State the basis for reconsideration and attach the corrected claim if the denial was for a correctable error.]",
        }
        # a refusal under a coverage policy is answered with that policy's criteria, whatever its signal (answer_steps)
        from . import answer_steps
        policy = answer_steps.letter_reason(f)
        if sig == "CLAIM_DENIED_UNPAID":
            # the ground of a whole claim's letter is its main line's (ema_only)
            from . import ema_only
            line = ema_only.as_answered(f) or {}
            reasons[sig] = reasons.get(line.get("signal"), reasons[sig]) if line.get("signal") != "DENIED_OTHER" else reasons[sig]
        if twin_lines.of(f):
            reasons[sig] = twin_lines.letter(f)
        reason = policy or reasons.get(sig, reasons["DENIED_OTHER"])
        body = "\n".join([
            f"{answer_letters.services(d)} on the date of service above {'were' if answer_letters.several(d) else 'was'} denied with {_said(f)}.",
            "",
            _with_records(reason, clinical) if clinical and (sig in RECORD_REASONS or policy) else reason,
            "",
            "We ask that the claim be reprocessed and paid.",
        ])
        ask = f"Requested action: reprocess and pay {_allowed(f, 'expected allowed amount')}."
        attachments += ["Complete medical record for the date of service", "Any applicable coverage policy or LCD with the relevant criteria highlighted"]
        if sig == "DENIED_AUTH":
            attachments.append("Authorization confirmation or portal screenshot, if any")
        if sig == "DENIED_TIMELY_FILING":
            attachments.append("Clearinghouse acceptance report or 277CA showing the original submission date")
    elif sig in ("UNDERPAID_VS_OWN_RATE", "MPPR_EXCESS"):
        ev = f.get("evidence") or {}
        # the whole allowed amount went to the member's cost share (build 1, the owner, 5 Dec 2026): the plan pays nothing more
        # until it reprocesses, and what the member owes changes with it, so the letter asks for a reprocess, never for the
        # payer to pay the difference, and says the line was allowed, not paid, at its share (the check of 5 Dec, problem 9)
        kinds = _cost_share_words(ev)
        subject = f"Request for payment reconciliation: {code} allowed below the contracted/usual rate"
        from .states import physician_ask, units_short
        units = units_short(f)
        if sig == "MPPR_EXCESS" and ev.get("rank") is None:
            # the reduction on an add-on code (reason code 59): its evidence has no rank or share of a later procedure
            why = ("This add-on code was reduced as a multiple procedure (reason code 59). An add-on code is priced in full beside its "
                   "primary procedure, not reduced as a later procedure. ")
        elif sig == "MPPR_EXCESS":
            why = ("This line was reduced as a multiple procedure beyond the plan's published multiple procedure policy "
                   f"({'allowed' if kinds else 'paid'} at {int(100 * float(ev.get('pct_of_usual', 0)))}% of the usual allowed as procedure "
                   f"#{ev.get('rank')}). ")
        elif physician_ask(f):
            why = ("The remittance names no rendering clinician. The claim as submitted names a physician, and the amount allowed is the "
                   "plan's lower rate for physician assistants and nurse practitioners. ")
        elif units and f.get("carc"):
            # units left out come with their reason more often than not (too many of them): the letter names it
            why = f"The remittance gives reason code {f['carc']}" + (f" (\"{CARC[f['carc']]}\")" if f["carc"] in CARC else "") + " for the reduction. "
            if f["carc"] == "59" and code in ADD_ON_CODES:
                why += "An add-on code is priced in full beside its primary procedure, not reduced as a later procedure. "
        else:
            why = "No multiple-procedure reduction, modifier, or other adjustment reason reported on the remittance explains the lower allowed amount. "
        # a later procedure of the day is due its share of the usual amount, and the letter called that share the usual amount
        share = float(ev.get("policy_pct") or 0) if sig == "MPPR_EXCESS" and ev.get("rank") is not None else 0
        full = int(round(int(f.get("expected_cents") or 0) / share)) if 0 < share < 1 else 0
        said = ev.get(part_cut.SAID_WHY)             # (a cut the payer gives its own reason for is no question of the price)
        named = plan_price.why_short(ev, money, str, letter=True)
        order = None if units or named else answer_letters.day_order(d, kinds)
        why = f"{named} " + (why if ev.get("facility_price") and sig == "MPPR_EXCESS" else "") if named else why
        allowed_at = f"CPT {code} on the date of service above was allowed at {money(f.get('allowed_cents'))}."
        # (a price the plan itself pays, read on its own payments, is never called its usual amount: plan_price.lower)
        priced = isinstance(ev.get("plan_price_cents"), int)
        amount = "the plan's own price" if priced else "the plan's usual amount"
        if units:
            n, k, limit = units["billed"], units["allowed"], units.get("limit")
            allowed_at = (f"CPT {code} on the date of service above was billed for {n} units and allowed at {money(f.get('allowed_cents'))}"
                          + (f", {amount} for {units['held']} units." if units["held"] else
                             f", {amount} for {k} unit{'' if k == 1 else 's'}." if k is not None else ".")
                          + (f" Another payment covered part of the rest: {money(units['rest'])} is still due." if units["rest"] else ""))
        body = "\n".join([
            f"{allowed_at} As a later procedure of the day the line is due {'half' if share == 0.5 else f'{share:.0%}'} of the plan's usual {money(full)} for this "
            f"code, {usual_words(ev)}: {money(f.get('expected_cents'))}." if full else
            f"{allowed_at} " + ("The plan's own price for this code, as its other payments show, is " if priced else
                                "The plan's usual allowed amount for this code and provider type is ")
            + (f"{money(units['price'])} a unit, " if units else "")
            + f"{money(f.get('expected_cents'))}"
            + (f" for the {limit} units the plan allows in a day" if units and limit else f" for the {units['billed']} units" if units else "")
            + ("." if priced else f", {usual_words(ev)}."),
            "",
            order[0] if order else why,
            *([] if order else [
            f"Please allow {'those units' if limit else 'every unit billed'} at that amount{'' if kinds else ' and pay the difference'}"
            + ("." if limit else ", or send the plan's written limit on units for this code.")
            if units and units["allowed"] is not None else
            "Please reverse that reduction and pay the difference, or send the policy it rests on and the dates you hold for the request."
            if said else
            ("Please reconcile the allowed amount to the fee schedule in effect on the date of service and reprocess the line at that amount, "
             "or provide the fee schedule amount and the basis for the reduction." if kinds else
             "Please reconcile the allowed amount to the fee schedule in effect on the date of service and pay the difference, or provide the fee schedule amount and the basis for the reduction."),
            ]),
        ])
        ask = order[1] if order else f"Requested action: pay the difference of {money(f.get('shortfall_cents'))}."
        if kinds:
            body += (f"\n\nThe whole allowed amount was applied to the member's {kinds}. Please recalculate the member's cost share and "
                     "the plan's payment on the corrected allowed amount.")
            ask = (f"Requested action: reprocess at the expected allowed amount of {money(f.get('expected_cents'))}, with the member's "
                   "cost share and the plan's payment recalculated on it.")
        attachments += (["The proof of what the letter says: for an authorization, the request with its day and number"] if said else
                        ["Contract fee schedule excerpt for this code, if available"])
        if units:
            attachments.append("The visit note, where the plan asks how many units were done")
    elif sig == "TAKEBACK" and ev0.get("taken_part"):
        # a part of the payment taken back: the rest is still paid, so the letter names what was paid, what was withheld and what
        # that leaves of the plan's usual amount, and asks for what is missing alone (less than was withheld, at times)
        taken, asked, ref = money(ev0.get("taken_cents")), money(f.get("shortfall_cents")), ev0.get("reference") or "[reference]"
        if share := ev0.get("second_payer"):
            first, left_on = _share_first(ev0)
            put = int(ev0.get("patient_share_cents") or 0)
            attachments.append(f"The remittance of {first} of {left_on}")
            left = (f"That leaves {money(ev0.get('left_cents'))} of the {money(ev0.get('share_cents'))} that {first} left for this service on its remittance of "
                    f"{left_on}{_taken_besides(ev0)}{f'. The plan put {money(put)} of it on the patient' if put else ''}, so {asked} is missing.")
        else:
            left = (f"That leaves {money(ev0.get('left_cents'))} allowed for the service{_taken_besides(ev0)}. The plan's usual allowed amount for this code and "
                    f"provider type is {money(ev0.get('usual_cents'))}, {usual_words(ev0)}, so {asked} is missing.")
        subject = f"Dispute of a partial overpayment recoupment of {taken} (remittance reference {ref})"
        body = "\n".join([
            f"The plan paid {money(ev0.get('paid_cents'))}{' as second payer' if share else ''} for {'CPT ' + code if code else 'the service'} on the date of service above "
            f"({((ev0.get('taken_back') or {}).get('paid') or {}).get('date') or '[date]'}). On its remittance of {ev0.get('taken_on')} it withheld {taken} of that "
            f"payment as recovery of an alleged overpayment (provider-level adjustment {ev0.get('reason_code') or 'WO'}, reference {ref}).",
            "",
            left + (" The reference names the claim and not the service: please tell us which service was reduced." if ev0.get("claim_services") else ""),
            "",
            "We have no record of a written notice that identifies the covered person, the date of service, the claim reference and the basis for the "
            "overpayment determination, or we dispute the determination for the reason stated here: [state reason, or state that no notice was received].",
            "",
            f"We ask that the {asked} be returned until proper notice is given and any dispute is resolved, and that the claim-level detail of the "
            "recoupment be sent to us.",
        ])
        ask = f"Requested action: return {asked} and provide the claim-level detail and basis for the recoupment."
        attachments += ["Copy of the overpayment notice, if one was received", "Proof of the original correct payment"]
    elif sig == "TAKEBACK":
        # the entry's reference, whole where the letter shows names; else the payment it stands on says which entry it is
        ref = (d.get("entry_reference") if show_phi else None) or ev0.get("reference")
        remit = d.get("remit") or {}
        which = f"reference {ref}" if ref else f"payment {remit.get('trace_number') or '[payment number]'} of {f.get('payment_date') or '[date]'}"
        subject = f"Dispute of overpayment recoupment of {money(f.get('shortfall_cents'))} ({'remittance ' if ref else ''}{which})"
        body = "\n".join([
            f"The remittance above withheld {money(f.get('shortfall_cents'))} from payments due to this practice as recovery of an alleged overpayment "
            f"(provider-level adjustment WO, {'' if ref else 'on '}{which}).",
            "",
            "We have no record of a written notice that identifies the covered person, the date of service, the claim reference and the basis for the "
            "overpayment determination, or we dispute the determination for the reason stated here: [state reason, or state that no notice was received].",
            "",
            "We ask that the withheld amount be returned until proper notice is given and any dispute is resolved, and that the claim-level detail of the "
            "recoupment be sent to us.",
        ])
        ask = f"Requested action: return the {money(f.get('shortfall_cents'))} withheld and provide the claim-level detail and basis for the recoupment."
        attachments += ["Copy of the overpayment notice, if one was received", "Proof of the original correct payment"]
    elif sig == "FEE_SKIM":
        subject = "Request for standard ACH electronic funds transfer with no payment fees"
        body = "\n".join([
            f"Remittances from this plan or its payment vendor withheld payment fees from amounts due to this practice ({f.get('title')}).",
            "",
            "We did not agree to a fee-based payment service. We request delivery of all payments by the standard health care electronic funds transfer "
            "(ACH CCD+ with the reassociation trace number, 45 CFR 162.1601 and 162.1602), with no enrollment in any virtual card or fee-based "
            "payment product, and written confirmation of the date the change takes effect. Our banking details will be supplied through your "
            "standard EFT enrollment process.",
        ])
        ask = "Requested action: move this practice to standard ACH EFT with no fees, and refund the fees withheld to date."
        attachments = ["Copy of this letter", "Remittance pages showing the fee adjustments (PLB segments)"]
    else:
        subject = f"Request for reconsideration: {f.get('title')}"
        body = "[State the basis for reconsideration.]"
        ask = f"Requested action: reprocess and pay {money(f.get('shortfall_cents'))}."

    # correctable errors come with instructions instead of an appeal, while the payer still takes a correction. Not where the letter is the answer to
    # what the payer asked for (its page says that no corrected claim goes: the record, the other insurer's answer), as 17 packets said beside it
    if f.get("actionable") == "correct_and_resubmit" and not late_dispute(f) and not own:
        fixes = {
            "EM_BUNDLED_NO_MODIFIER": f"Append modifier 25 to {code} (if the E/M was significant and separately identifiable from the same-day procedure) and submit a corrected claim (frequency code 7, original payer claim number in the reference field).",
            "EM_BUNDLED_MOD57_MINOR": f"Replace modifier 57 with modifier 25 on {code}: the same-day procedure has a 0- or 10-day global period, so modifier 57 does not apply. Submit a corrected claim (frequency code 7).",
            "DENIED_MISSING_MODIFIER": f"Add the missing or correct modifier to {code} as indicated by the remark code ({f.get('rarc')}) and submit a corrected claim (frequency code 7).",
            "DENIED_CODING": f"Correct the code or modifier combination on {code} ({f.get('carc')} {f.get('rarc') or ''}) and submit a corrected claim (frequency code 7).",
            "DENIED_MISSING_INFO": f"Supply the missing information named by the remark code ({f.get('rarc')}) and resubmit (corrected claim or attachment, per the payer's instructions).",
            "CLAIM_DENIED_UNPAID": "Correct the error named by the reason and remark codes and resubmit the claim.",
            twin_lines.SIGNAL: (f"{twin_lines.fix_words(f)}. Submit a corrected claim (frequency code 7, original payer claim number in the "
                                "reference field)." if twin_lines.of(f) else "Correct the claim and resubmit."),
            part_cut.SIGNAL: (part_cut.fix_words(f) + (":" if (part_cut.of(f).get("fix") or {}).get("done") else " and")
                              + " submit a corrected claim (frequency code 7, original payer claim number in the "
                              f"reference field), then ask the payer to pay {code} without the reduction."),
        }
        g79 = ev0.get("global_79") if isinstance(ev0, dict) else None
        if sig == "DENIED_MISSING_MODIFIER" and isinstance(g79, dict) and g79.get("code"):
            # the 79 left off one line (detect.global_79_twin): what the correction adds, and why
            fixes[sig] = (f"Add modifier 79 to {code} (unrelated to the earlier surgery whose global period the line fell in, as "
                          f"{g79['code']}-79 on the same claim, which the plan paid) and submit a corrected claim (frequency code 7).")
        if new_patient.of(f):
            fixes[sig] = f"{new_patient.fix_words(f)} (frequency code 7, original payer claim number in the reference field)."
        around_fix = followup.visit_fix(f) or (f"Add {followup.sister_words(f)}" if followup.sister(f) else "")
        if around_fix:
            # the modifiers the patient's other surgeries ask for, or the one a paid line of the claim carries (followup)
            fixes[sig] = f"{around_fix}. Submit a corrected claim (frequency code 7, original payer claim number in the reference field)."
        chg57 = named_change(f) if sig == "DENIED_MISSING_MODIFIER" and not (isinstance(g79, dict) and g79.get("code")) else None
        minor57 = f"the same-day procedures ({', '.join(chg57.get('same') or [])}) have a 0- or 10-day global period" \
            if chg57 and chg57.get("replaces") == "57" else ""
        if minor57:
            # 57 beside only minor procedures (named_change): the correction replaces it with 25, as the step says
            fixes[sig] = (f"Replace modifier 57 with modifier 25 on {code}: {minor57}, so modifier 57 does not apply. Submit a corrected "
                          "claim (frequency code 7).")
        chg24 = named_change(f) if sig == "EM_BUNDLED_NO_MODIFIER" else None
        post = chg24.get("postop") if chg24 and chg24.get("add") == "24" else None
        postop24 = (f"only if the note shows a problem unrelated to the {post.get('procedure')} of {post.get('procedure_date')}, whose "
                    f"{post.get('global_days')}-day global period the visit falls in" if isinstance(post, dict) else "")
        if postop24 and not surgery_package.leads(f):
            # a post-op visit with no procedure that day (stakes.postop_step, K9): 24, never the 25 of a same-day procedure
            fixes[sig] = (f"Add modifier 24 to {code}, {postop24}, and submit a corrected claim (frequency code 7, original payer claim "
                          "number in the reference field). A post-op visit of that surgery is in its payment: send nothing.")
        # the modifier the payer says is missing, and whatever else its remarks ask for, in the words of the item's own step; where the
        # facts above name the change themselves (79, 25 in place of 57, the patient's other surgeries), those stand
        from . import answer_steps
        own_words = bool(isinstance(g79, dict) and g79.get("code") or minor57 or around_fix or new_patient.of(f))
        waits = answer_steps.also_waits(f)          # (the patient's own answer, which the plan waits for too)
        change = answer_steps._cap(answer_steps.change_words(f)) if answer_steps.names_a_modifier(f) and not own_words else ""
        if change:
            fixes[sig] = f"{change}. Submit a corrected claim (frequency code 7, original payer claim number in the reference field)."
        corrected_claim = fixes.get(sig, "Correct the claim and resubmit.")
        if f.get("payer_kind") == "medicare":
            # Medicare Part B takes no corrected claims (frequency code 7): a clerical error is fixed by a reopening, a claim
            # returned as unprocessable by a new claim, and anything that needs records by a redetermination
            route = _medicare_route(f)
            what = {
                "EM_BUNDLED_NO_MODIFIER": (f"Add modifier 24 to {code}, {postop24}; a post-op visit of that surgery is in its payment." if postop24 else
                                           f"Add modifier 25 to {code} (if the visit was significant and separately identifiable from the same-day procedure)."),
                "EM_BUNDLED_MOD57_MINOR": f"Change modifier 57 to 25 on {code}: the same-day procedure has a 0- or 10-day global period.",
                "DENIED_MISSING_MODIFIER": (f"Add modifier 79 to {code}, as {g79['code']}-79 on the same claim, which Medicare paid."
                                            if isinstance(g79, dict) and g79.get("code") else
                                            f"Change modifier 57 to 25 on {code}: {minor57}." if minor57 else
                                            f"Add or correct the modifier on {code} that the remark code names ({f.get('rarc') or 'see the remittance'})."),
                "DENIED_CODING": f"Correct the code or modifier combination on {code} ({f.get('carc') or ''} {f.get('rarc') or ''}).".replace("( ", "(").replace(" )", ")"),
                part_cut.SIGNAL: f"{part_cut.fix_words(f)}, so that {code} is paid without the reduction.",
                twin_lines.SIGNAL: f"{twin_lines.fix_words(f)}." if twin_lines.of(f) else "Correct the claim.",
                **({sig: f"{around_fix}."} if around_fix else {}),
                **({sig: f"{change}."} if change else {}),
            }.get(sig, "Correct the error the reason and remark codes name.")
            if route == "new_claim":
                # (every remark's change, the item's own named one among them: answer_steps.to_fix)
                change = answer_steps._cap(answer_steps.change_words(f))
                corrected_claim = ("Medicare returned this claim as unprocessable (MA130), so it has no appeal rights. "
                                   + (f"{change}, then" if change else f"Fix what the remark codes name ({f.get('rarc') or 'see the remittance'}) and")
                                   + " send it as a new claim (frequency code 1, not a corrected claim) within 1 calendar year of the date of service.")
            elif route == "reopening":
                corrected_claim = (f"{what} Medicare Part B does not take corrected claims, so do not send one: ask the Medicare contractor for a "
                                   "reopening to correct the clerical error, through its provider portal, by phone or in writing, within 1 year of "
                                   "the initial determination.")
            else:
                corrected_claim = (f"Send a redetermination request with the information or records the remark code asks for "
                                   f"({f.get('rarc') or f.get('carc') or 'see the remittance'}) within 120 days of receiving the remittance. "
                                   "A reopening takes no documents, and Medicare Part B does not accept corrected claims.")

        if waits:
            corrected_claim = f"{corrected_claim} {waits}"
        if answer_steps.sent_with_it_before(f, d.get("fx")):
            # (the claim that carried the modifier is the argument; another correction is right only where the note asks for one: the page's order)
            corrected_claim = f"Only where the note calls for another modifier: {answer_steps._low(corrected_claim)}"
    more, papers = answer_letters.beside(d, body)
    # (the facts the item's page reads could not be read just now: a letter that may say less than the page never goes out by itself)
    body, attachments = "\n\n".join([*([UNREAD] if d.get("facts_failed") else []), body, *more]), attachments + papers
    subject = _medicare_subject(f, subject)
    letter = _header(d, subject, show_phi, own) + body + _closing(d, ask, own)
    rule = appeal_rule(f.get("payer_group"), f.get("payer_kind"), f.get("plan"))
    from .states import longer_worked
    longer = longer_worked(f) or {}         # past the item's own window: the day and the name of the one it goes under
    if (f.get("payer_group") or "").startswith("Anthem") and f.get("payer_kind") in ("commercial", "supplement", "other"):
        attachments.append("Anthem asks every dispute to include: a position statement (this letter), the provider name, address, phone, email and NPI or TIN, "
                           "the member's name and Anthem ID, the Anthem claim number and date of service, and all supporting documentation")
    # a code its payer almost never pays (the owner's decision 4): the payer's published rule and what the note or the claim
    # must show, for the biller before it goes (never sent: the PDF's enclosures are what goes); the rule itself is
    # enclosed only with an appeal it supports
    from . import rarely_paid
    rules_at_hand = d.get("payer_rules") if isinstance(d.get("payer_rules"), list) else None
    checklist = rarely_paid.checklist(f, d.get("lines"), rules_at_hand)
    attachments += [a for a in rarely_paid.enclosures(f, d.get("lines"), rules_at_hand) if a not in attachments]
    return {
        "finding_id": f.get("finding_id"), "signal": sig, "subject": subject, "letter": letter,
        "deadline_basis": longer.get("name") or f.get("deadline_basis") or rule["label"], "process": _process(f, own),
        "corrected_claim_instructions": corrected_claim,
        "attachments": attachments, "checklist": checklist,
        "evidence": _evidence_block(d),
        "deadline": longer.get("until") or f.get("appeal_deadline"),
        "payer_contact": {"phone": (d.get("remit") or {}).get("payer_contact_phone"), "url": (d.get("remit") or {}).get("payer_contact_url")},
    }
