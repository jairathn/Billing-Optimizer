"""
What the home screen says: the work still inside a filing window grouped by the kind of work it takes, the bigger
levers that are not claim by claim (payer rates against Medicare, fees set below what payers allow, payment fees,
denial causes that keep recurring), and what in the data is hiding money (a stale feed, missing remittance weeks, EMA
exports that miss visits, deadlines resting on unconfirmed rules).

Everything here reads tables the dashboard's serverless copy keeps (findings, payer_rates, exposure, meta), so it
works on both hosts. Amounts are cents.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from . import usual_limit

OPEN = ("open", "in_progress", "appealed")
TODO = ("open", "in_progress")          # still to do: an item sent to the payer waits on the payer, not on a person
SMALL_CENTS = 2000                      # items known to be worth under $20: about a third of the list and a few percent of the money

# The kind of work each finding takes. A signal not named here falls to its action (fix and resubmit, appeal) and then
# to "check first".
WORK_TYPES: list[dict] = [
    {"key": "fix", "label": "Fix and resubmit", "needs": "EMA and the payer's claim number (for a claim rejected before the payer: its rejection report; for one still in EMA's print batch: the batch)", "short": "Correct it in EMA and resend it the way the item says.",
     "how": "The claim went out with something missing or wrong (a modifier, a code, information the payer asked for). Correct it in EMA and send the correction the way the payer takes it before the date shown (a corrected claim for most payers; for Medicare a reopening, a new claim or a redetermination, as the item says), then press Mark sent."},
    {"key": "auth", "label": "Get the authorization", "needs": "The authorization record, or the payer's portal",
     "short": "Find the authorization and appeal, or ask for a retro-auth.",
     "how": "Denied for a missing prior authorization. Find the authorization in EMA and appeal with it; if there is none, ask the payer for a retro-authorization. Tell the front desk so it does not happen again."},
    {"key": "note", "label": "Appeal with the visit note", "needs": "The visit or procedure note from EMA",
     "short": "Send the appeal letter with the visit note from EMA.",
     "how": "The payer says the visit or level was not supported, or bundled a separately documented visit. Build the appeal letter, attach the note for that date, send it, then press Mark sent."},
    # every letter of the kind attaches the operative or procedure note (appeals.build_packet), so the box names it
    {"key": "rule", "label": "Appeal on the coding rules", "needs": "The operative or procedure note for the date of service, from EMA (the letter cites the coding rule)",
     "short": "Send the appeal letter; it cites the coding rule.",
     "how": "The payer bundled a procedure or add-on that the coding rules let you bill. Appeal with the letter; if the rule allows a modifier and the sites were separate, add 59 or XS and resubmit instead."},
    {"key": "rate", "label": "Ask for the usual rate", "needs": "The payer's phone line or portal",
     "short": "Ask the payer to reprocess at its usual rate.",
     "how": "Paid less than this payer usually pays for the code. Ask it to reprocess at its usual rate; one request can list every claim for the same code."},
    {"key": "chase", "label": "Chase the payer", "needs": "The payer's portal or phone line",
     "short": "Find out where the claim is: the payer's portal, or call.",
     # the date an unanswered claim sent on time shows runs the payer's appeal window past its first-filing limit
     # (detect.run_ema_open_claims), so a claim the payer has no record of is sent again by that limit, not by that date
     "how": "EMA shows the claim sent and unpaid, and no answer from the payer has come back. Look it up on the payer's portal "
            "(or call). Not on file: send it again within the first-filing limit (see the filing window on the item). Rejected: "
            "correct it in EMA and send it again. Denied or paid: get the remittance or the EOB and work it here."},
    {"key": "follow", "label": "Follow up with the payer", "needs": "The item's history, and the payer's portal or phone line",
     "short": "Ask the payer where it stands, or work its answer.",
     # states.WORK_AGAIN: an item in Work now under a follow-up rule (route_of's 'call' route), whatever its signal's own
     # kind. Not every one follows a person's work (a payer forwarded the claim or said it paid; the archive's reversal), so
     # the words never say someone worked it (the review of 11 Dec 2026)
     "how": "The payer owes an answer, or gave one that needs working. Work sent to it may have had no answer in its usual "
            "time (a claim sent again, an appeal, the second payer billed, a call). It may have answered, paid short or taken "
            "its answer back. Or it said it paid or forwarded the claim and nothing came. The item's next step says what "
            "happened and what to ask: look the claim up on the payer's portal or call, then work the answer or record what "
            "you found."},
    {"key": "bill", "label": "Bill the second payer", "needs": "The first payer's remittance and the second payer's details in EMA",
     "short": "Send the claim to the second payer.",
     "how": "The first payer left a share, and nothing has come from the second payer on file. The share may be all of the "
            "bill, as with a deductible. Send the claim to the second payer with the first payer's remittance before the date "
            "shown, then press Mark billed."},
    {"key": "post", "label": "Post the payment", "needs": "The 835 (or the payer's portal) and EMA's posting screen",
     "short": "Post the payment or the denial in EMA.",
     "how": "The payer's remittance is on file but EMA never posted it (or posted less). Find the deposit, post the payment or "
            "the denial in EMA under the trace shown, then press Mark posted."},
    {"key": "check", "label": "Check first", "needs": "A look at the claim",
     "short": "Decide: other payer, the patient, appeal, or let go.",
     "how": "Something a person has to decide: bill another payer or the patient, fix an enrollment, find an earlier payment, or let it go."},
]
_WORK_OF = {
    "fix": {"DENIED_MISSING_MODIFIER", "DENIED_CODING", "DENIED_MISSING_INFO", "EM_BUNDLED_NO_MODIFIER", "EM_BUNDLED_MOD57_MINOR",
            "REJECTED_PRE_PAYER", "NOT_SENT"},
    "chase": {"NO_ANSWER", "FORWARDED_TO_CARRIER"},
    "bill": {"SECONDARY_NOT_BILLED"},
    "post": {"REMIT_NOT_POSTED"},
    "auth": {"DENIED_AUTH", "DENIED_REFERRAL"},
    "note": {"EM_BUNDLED_MOD25", "EM_BUNDLED_MOD57_MAJOR", "EM_BUNDLED_MOD24", "DENIED_MEDICAL_NECESSITY", "DENIED_FREQUENCY", "DENIED_LEVEL_OF_SERVICE",
             "DOWNCODE_SVC06", "DOWNCODE_VS_BILLED", "DOWNCODE_CHARGE", "DOWNCODE_LEVEL_REDUCED", "DOWNCODE_RATE", "DOWNCODE_LINE_SWAP", "DOWNCODE_LEVEL_DENIED"},
    "rule": {"PROCEDURE_BUNDLED", "ADDON_BUNDLED"},
    "rate": {"UNDERPAID_VS_OWN_RATE", "SECOND_RATE", "MPPR_EXCESS", "DENIED_CONTRACT_RATE", "PROVIDER_RATE_GAP", "OLD_FEE_SCHEDULE"},
    "check": {"DENIED_NONCOVERED", "DENIED_DUPLICATE_UNPAID", "DENIED_PROVIDER", "DENIED_ENROLLMENT", "DENIED_TIMELY_FILING", "DENIED_OTHER", "DENIED_MISSING_PRIMARY",
              "CODE_CHANGED", "EMA_DENIAL_AS_CONTRACTUAL", "CREDIT_BALANCE", "DENIED_COVERAGE_DATES", "DENIED_PLAN_EXCLUSION", "BUNDLED_IN_PART"},
}
SIGNAL_WORK = {sig: key for key, sigs in _WORK_OF.items() for sig in sigs}
# A whole claim denied takes the work its reason needs: fixed and sent again when the detector says so, else by the
# reason (the same groups detect.py uses for lines), else a person checks it first.
CLAIM_DENIAL = "CLAIM_DENIED_UNPAID"
# a denial only EMA saw (no remittance on file) is worked like a whole claim denied: by its action, else by its reason
CLAIM_DENIALS = (CLAIM_DENIAL, "EMA_DENIED")
CLAIM_KIND_CARCS = {
    "auth": {"197", "198", "15", "39", "62", "210", "243", "288"},
    "note": {"50", "B12", "B22", "167", "56", "A1", "B5", "272", "58", "216", "150", "186", "151", "119", "222", "273", "B14", "35"},
    "rule": {"97", "B10", "236", "234", "231", "M15"},
}
WORK_SIGNALS = set(SIGNAL_WORK) | set(CLAIM_DENIALS)

# What each finding is, in plain words, and the next step. Reason codes stay on the finding as detail.
SIGNAL_LABELS: dict[str, tuple[str, str]] = {
    "DOWNCODE_SVC06": ("Visit paid at a lower level than billed", "Appeal with the visit note for the level billed."),
    "DOWNCODE_VS_BILLED": ("Visit paid at a lower level than EMA shows was billed", "Check in EMA which code went out. If the higher level was sent, appeal with the visit note."),
    "DOWNCODE_CHARGE": ("Charged for a higher visit level than the code paid", "Check in EMA which code was sent. If it was the higher level, appeal with the visit note."),
    "DOWNCODE_LEVEL_REDUCED": ("Visit payment cut for its level, code left unchanged", "Appeal with the visit note showing the level billed."),
    "DOWNCODE_RATE": ("Visit paid at a lower level's rate", "Ask the payer why. If it is a level cut, appeal with the visit note."),
    "DOWNCODE_LINE_SWAP": ("Visit denied and a lower level paid instead", "Appeal with the visit note for the level billed."),
    "DOWNCODE_LEVEL_DENIED": ("Visit denied because of its level", "Appeal with the visit note; if it supports a lower level, resubmit at that level."),
    "CODE_CHANGED": ("Payer changed a procedure code", "Compare the note with both codes. If yours was right, appeal; if the payer's was, let it go and change how it is billed."),
    "EM_BUNDLED_NO_MODIFIER": ("Visit not paid: billed with a procedure and no modifier 25", "If the note shows a separate problem, add 25 and resubmit as a corrected claim."),
    "EM_BUNDLED_MOD57_MINOR": ("Visit not paid: modifier 57 used with a minor procedure", "Change 57 to 25 and resubmit as a corrected claim."),
    "EM_BUNDLED_MOD57_MAJOR": ("Visit on the day of a major surgery decision not paid", "Appeal with the visit note showing the decision for surgery was made at this visit."),
    "EM_BUNDLED_MOD25": ("Visit with modifier 25 not paid: bundled into a same-day procedure", "Appeal with the visit note showing a significant, separate problem."),
    "EM_BUNDLED_MOD24": ("Visit in a post-op period denied (modifier 24)", "Appeal with the note showing the problem was unrelated to the surgery."),
    "ADDON_BUNDLED": ("Add-on code paid $0", "Appeal: add-on codes such as 17312, 11103 and 17003 are paid with their main code."),
    "PROCEDURE_BUNDLED": ("Procedure bundled into another one done the same day", "Appeal with the operative note; if the rule allows a modifier and the sites were separate, add 59 or XS and resubmit."),
    "DENIED_MISSING_MODIFIER": ("Denied: a modifier is missing or wrong", "Add or correct the modifier the remark names and resubmit as a corrected claim."),
    "DENIED_CODING": ("Denied: the code and modifier do not fit together", "Fix the code or modifier and resubmit as a corrected claim."),
    "DENIED_MISSING_PRIMARY": ("Add-on denied because its main procedure was not paid", "Work the main procedure first; once it is paid, ask the payer to reprocess the add-on."),
    "DENIED_MISSING_INFO": ("Denied: information missing", "Send what the remark asks for (a diagnosis, an NDC number, a record) and resubmit."),
    "DENIED_AUTH": ("Denied: no authorization", "Find the authorization and appeal with it, or ask for a retro-authorization. Tell the front desk."),
    "DENIED_LEVEL_OF_SERVICE": ("Procedure denied: the payer says the records do not support it", "Appeal with the procedure note and the pathology report."),
    "DENIED_MEDICAL_NECESSITY": ("Denied as not medically necessary", "Appeal with the visit note and the coverage criteria it meets."),
    "DENIED_FREQUENCY": ("Denied: too many units or too often", "If the units were right, appeal with the note; if not, resubmit with the right units."),
    "DENIED_NONCOVERED": ("Not covered by this plan", "Check benefits: send it to the right payer, bill the patient where allowed, or let it go."),
    "DENIED_TIMELY_FILING": ("Denied: sent too late", "If the clearinghouse report shows it went out on time, appeal with that proof; otherwise let it go."),
    "DENIED_PROVIDER": ("Denied: the payer would not pay this clinician", "Where it pays the clinician for other services, ask it why it refused this "
                        "one; where it does not, fix the enrollment. Then ask it to reprocess."),
    "DENIED_ENROLLMENT": ("A credentialing question for the owner: the clinician's enrollment with this payer",
                          "Enroll or credential the clinician with the payer (back to the start date where it allows), then send the claims "
                          "it denied again inside their windows."),
    "DENIED_DUPLICATE_UNPAID": ("Denied as a duplicate, but never paid", "Look for the first claim's payment; if none was ever paid, ask the payer to reprocess."),
    "DENIED_OTHER": ("Paid $0 for another reason", "Read the reason on the item, then fix and resubmit, appeal, or let it go."),
    "NO_ANSWER": ("Sent, and the payer never answered", "Look the claim up on the payer's portal or call. If the payer has no record of it, send it "
                                                        "again within the first-filing limit (see the filing window on the item); if it was "
                                                        "denied or paid, get the remittance and work it here."),
    "REJECTED_PRE_PAYER": ("Never reached the payer: rejected, or still in EMA's print batch", "Correct it in EMA, or print it, and send it before the date shown."),
    "CLAIM_DENIED_UNPAID": ("Whole claim denied and never paid", "Read the reason: fix and resubmit if it names an error, appeal if not, let it go if the payer is right."),
    "UNDERPAID_VS_OWN_RATE": ("Paid less than this payer usually pays", "Ask the payer to reprocess at its usual rate; one request can list every claim for the code."),
    "BUNDLED_IN_PART": ("Paid in part, the rest cut as bundled with another service", "Read the visit note: if the two services were separate, the cut "
                                                                                      "is owed. Add the modifier the item names and ask for it."),
    "SECOND_RATE": ("Payer pays a second, lower amount for this code", "Ask the payer once about all the claims at this amount, giving the likely reason shown."),
    "PROVIDER_RATE_GAP": ("Payer pays one clinician below its usual rate", "Check the clinician's credentialing and the contract, then ask the payer once about every claim listed."),
    "OLD_FEE_SCHEDULE": ("Payer paid new-year services on its old fee schedule", "Send the payer one repricing request listing every claim at its new rates."),
    "MPPR_EXCESS": ("Multiple-procedure reduction cut too deep", "Ask the payer to reprocess: add-ons are not reduced, and later procedures are cut by half, not more."),
    "FEE_SKIM": ("Payment fee taken out of a payment", "Ask the payer or its payment vendor for standard direct deposit with no fee."),
    "TAKEBACK": ("Money the payer took back", "Match it to the payer's overpayment letter; if it was not owed, dispute it."),
    "CONTRACT_RATE_GAP": ("Commercial payer pays far below Medicare for a common code", "Bring it to the payer's contract review."),
    "MA_BELOW_MEDICARE": ("Medicare Advantage plan pays below Medicare", "Check the contract; if it promises a share of Medicare, ask for the difference."),
    "MPPR_POLICY": ("Payer pays third and later procedures below half", "Raise the multiple-procedure terms at contract review."),
    "CHARGE_BELOW_RATE": ("Your fee is lower than what the payer allows", "Raise your fee for this code above the highest amount any payer allows. Past claims cannot be appealed."),
    "EM25_REDUCTION_POLICY": ("Payer allows a visit with modifier 25 beside a minor procedure at half its rate",
                              "Check the contract; if it does not allow the cut, one dispute covers every claim listed."),
    "HMO_ZERO_ALLOWED": ("Nothing allowed on an HMO product: capitation or no benefit?",
                         "Confirm with the payer or the EOB how this product pays: capitated, another arrangement, or a claim to dispute."),
    "G2211_DENIED": ("G2211 denied on most visits by this payer", "Decide whether to keep billing G2211 to this payer. From 2027 it becomes modifier B1."),
    "DRUG_TOKEN_CHARGE": ("Drug billed at a token charge, and paid at its price on other doses",
                          "Say whether the practice bought the drug: if it did, correct the charge; if the maker gave it free or a pharmacy supplied it, let it go."),
    "MIPS_ADJUSTMENT": ("Medicare quality program (MIPS) adjustment", "For information."),
    "SEQUESTRATION": ("Federal 2 percent Medicare reduction", "For information; not recoverable."),
    "NOT_SENT": ("Claim never left EMA", "Fix what holds it in EMA (or print it) and send it before the date shown."),
    "EMA_DENIED": ("Denied in EMA, no remittance on file", "Get the EOB from the payer's portal, then work the denial like any other."),
    "REMIT_NOT_POSTED": ("Paid by 835, not posted in EMA", "Find the deposit and post the payment in EMA under the trace shown."),
    "EMA_DENIAL_AS_CONTRACTUAL": ("EMA writes off this payer's denials as contractual",
                                  "Have EMA post this reason as a denial, not a contractual adjustment, so it reaches the denial queue."),
    "FORWARDED_TO_CARRIER": ("Sent on by the payer to another carrier", "Expect the other carrier's payment; ask it for the claim if none comes by the follow-up date."),
    "DENIED_REFERRAL": ("Denied: no referral on file", "Get the referral from the patient's primary care doctor, then send the claim again."),
    "DENIED_COVERAGE_DATES": ("Denied: not covered on the date of service", "Check the patient's coverage on that date and bill the plan that covered it, else the patient."),
    "DENIED_PLAN_EXCLUSION": ("Denied: the plan excludes this service", "Check the plan's exclusion; bill the patient only if the plan allows it (never a Medicaid member)."),
    "DENIED_CONTRACT_RATE": ("Denied: no contracted rate for this clinician", "Ask the payer to load the clinician on the agreement, then have the claim paid at the contracted rate."),
    # (every share of a second payer, billed or not: what happened to one of them is second_payer.label's, by who has the claim)
    "SECONDARY_NOT_BILLED": ("The second payer has not paid its share", "Ask the second payer for its payment, or send it the claim with the first "
                             "payer's remittance where it has none."),
    "CREDIT_BALANCE": ("Paid more than was owed", "The item says whose money it is. Medicare's, Medicaid's and a patient's goes back; an insurer has to ask for its own."),
}
STATUS_LABELS = {"open": "To do", "in_progress": "Started", "appealed": "Sent", "resolved": "Paid", "lost": "Lost", "dismissed": "Let go"}
# A claim the never-answered check lists on evidence that says otherwise (ema_checks.unanswered_claims): the payer answered
# its other lines, or EMA last called it Rejected or not sent, so it may never have reached the payer. "Sent, and the payer
# never answered" is untrue of both (what_happened)
ANSWERED_IN_PART_LABEL = "The payer answered part of the claim and never the rest"
NEVER_REACHED_LABEL = "Rejected or not sent when EMA last showed it, and never answered"
# The same findings in six words or fewer, for list rows and the recurring causes; the full label above is the tooltip and
# the item's title.
SHORT_LABELS: dict[str, str] = {
    "DOWNCODE_SVC06": "Paid at a lower level", "DOWNCODE_VS_BILLED": "Paid lower than EMA shows",
    "DOWNCODE_CHARGE": "Charged a higher level", "DOWNCODE_LEVEL_REDUCED": "Cut for its level", "DOWNCODE_RATE": "Paid a lower level's rate",
    "DOWNCODE_LINE_SWAP": "Lower level paid instead", "DOWNCODE_LEVEL_DENIED": "Denied for its level", "CODE_CHANGED": "Payer changed the code",
    "EM_BUNDLED_NO_MODIFIER": "Visit bundled, no modifier 25", "EM_BUNDLED_MOD57_MINOR": "Modifier 57 on a minor procedure",
    "EM_BUNDLED_MOD57_MAJOR": "Visit with 57 bundled into surgery", "EM_BUNDLED_MOD25": "Visit with modifier 25 not paid",
    "EM_BUNDLED_MOD24": "Post-op visit denied", "ADDON_BUNDLED": "Add-on code paid $0", "PROCEDURE_BUNDLED": "Procedure bundled into another",
    "DENIED_MISSING_MODIFIER": "Modifier missing or wrong", "DENIED_CODING": "Code or modifier combination",
    "DENIED_MISSING_PRIMARY": "Add-on without its main code", "DENIED_MISSING_INFO": "Information missing on the claim",
    "DENIED_AUTH": "No authorization", "DENIED_LEVEL_OF_SERVICE": "Records do not support it", "DENIED_MEDICAL_NECESSITY": "Medical necessity",
    "DENIED_FREQUENCY": "Frequency or units", "DENIED_NONCOVERED": "Not covered by the plan", "DENIED_TIMELY_FILING": "Filed too late",
    "DENIED_PROVIDER": "Payer would not pay this clinician", "DENIED_ENROLLMENT": "Enrollment question for the owner",
    "DENIED_DUPLICATE_UNPAID": "Called a duplicate, never paid", "DENIED_OTHER": "Paid $0, other reason",
    "CLAIM_DENIED_UNPAID": "Whole claim denied", "NO_ANSWER": "No answer from the payer", "REJECTED_PRE_PAYER": "Never reached the payer", "UNDERPAID_VS_OWN_RATE": "Below the payer's usual rate", "SECOND_RATE": "Payer's second, lower rate",
    "BUNDLED_IN_PART": "Part cut as bundled",
    "MPPR_EXCESS": "Multiple-procedure cut too deep", "FEE_SKIM": "Payment fee", "TAKEBACK": "Money taken back",
    "CONTRACT_RATE_GAP": "Far below Medicare", "MA_BELOW_MEDICARE": "Below Medicare", "MPPR_POLICY": "Later procedures cut below half",
    "PROVIDER_RATE_GAP": "One clinician paid below rate", "OLD_FEE_SCHEDULE": "Paid on last year's fee schedule",
    "CHARGE_BELOW_RATE": "Your fee below the payer's rate", "G2211_DENIED": "G2211 usually denied", "MIPS_ADJUSTMENT": "MIPS adjustment",
    "DRUG_TOKEN_CHARGE": "Drug billed at a token charge",
    "EM25_REDUCTION_POLICY": "Visit with 25 cut to half", "HMO_ZERO_ALLOWED": "Nothing allowed on an HMO",
    "SEQUESTRATION": "Federal 2 percent reduction", "NOT_SENT": "Not sent from EMA", "EMA_DENIED": "EMA denial, no 835",
    "REMIT_NOT_POSTED": "Payment not posted", "EMA_DENIAL_AS_CONTRACTUAL": "Denials posted as contractual",
    "FORWARDED_TO_CARRIER": "Sent on to another carrier", "SECONDARY_NOT_BILLED": "Second payer has not paid",
    "DENIED_REFERRAL": "No referral", "DENIED_COVERAGE_DATES": "Not covered that day", "DENIED_PLAN_EXCLUSION": "Plan excludes it",
    "DENIED_CONTRACT_RATE": "No contracted rate",
    "CREDIT_BALANCE": "Paid too much",
}


# An item open only under a later window whose work is a corrected claim (states' open_late with the late window
# 'corrected', route_of's corrected route: an appeal's denial past its window to appeal, inside its payer's corrected-claim
# limit) takes a corrected claim, whatever its signal's own appeal or check (the judge read of 11 Dec 2026: "Appeal with the
# visit note" over a step that says not to appeal). A denial only EMA saw gets its EOB first (route eob_first): its own kind.
# today.js signalKindFor reads the same rule. The same holds under every rule route_of reads the later window under
# (states.LATE_KIND_RULES): a person's Started keeps the later window's work (the review of 14 Dec 2026, M1).
# Medicare takes no corrected claims: a reopening changes the claim it has ('reopening', rules 2.32), and is no appeal either.
LATE_FIX_FROM = ("note", "rule", "check")
LATE_FIX_NOT = ("EMA_DENIED",)
LATE_FIX_KINDS = ("corrected", "reopening")
# The other way round: a corrected claim's denial open only under its payer's later window to dispute the answer (open_late
# with the late window 'appeal', route_of's appeal route: past the payer's corrected-claim limit) takes a dispute with the
# note, never the corrected claim its signal names (the judge read of 11 Dec 2026). A denial only EMA saw gets its EOB first,
# and a claim that never reached a payer has no answer to dispute: their own kinds. today.js signalKindFor reads the same rule.
LATE_DISPUTE_FROM = ("fix",)
LATE_DISPUTE_TO = "note"
LATE_DISPUTE_NOT = ("EMA_DENIED", "REJECTED_PRE_PAYER", "NOT_SENT")


# A modifier denial detection gives a dispute (actionable 'appeal': its payer paid its other lines denied the same way as
# billed, detect.Detector.paid_as_billed) is worked by a dispute with the visit note, never the corrected claim its signal
# names (the judge read of 11 Dec 2026). today.js ownKindFor reads the same rule.
AS_BILLED_SIGNALS = ("DENIED_MISSING_MODIFIER",)
AS_BILLED_KIND = "note"

# A second payer's share whose insurer has the claim already (actionable 'ask_second': second_payer.action_of) is a follow-up with it, never
# a bill to send (29 Dec 2026: 198 rows said "Bill the second payer" of claims the first payer had sent on). today.js ownKindFor reads the
# same rule.
ASKED_SIGNALS = ("SECONDARY_NOT_BILLED",)
ASKED_ACTION = "ask_second"
ASKED_KIND = "follow"
# (the signals whose action alone names another kind than theirs, the action, the kind)
KIND_BY_ACTION = ((AS_BILLED_SIGNALS, "appeal", AS_BILLED_KIND), (ASKED_SIGNALS, ASKED_ACTION, ASKED_KIND))


def work_type(signal: str | None, actionable: str | None, carc: str | None = None, rule: str | None = None,
              late: str | None = None) -> str:
    """The kind of work an item takes (WORK_TYPES): what is due now when its state says it is back in Work now after its
    work (states.WORK_AGAIN: a follow-up, or a check first), a corrected claim when it is open only under a later window for
    one, or for Medicare's reopening (LATE_FIX_FROM), a dispute with the note when a corrected claim's denial is open only under a
    later dispute window (LATE_DISPUTE_FROM), else what its signal's problem takes. A claim no payer ever answered stays
    "chase" while its follow-up has had no answer either (states.STILL_UNANSWERED). `rule` is the item's state rule as the
    run stored it (findings.state_rule) and `late` its later window's kind (findings.late_kind); kind_sql reads them the
    same way. The later window is read under the rules route_of works a denial by it under (states.LATE_KIND_RULES:
    open_late, a person's Started, ...), none of them a rule of WORK_AGAIN, so the two readings never meet on one item."""
    from .states import LATE_KIND_RULES, STILL_UNANSWERED, WORK_AGAIN
    own = _signal_kind(signal, actionable, carc)
    if rule and rule in WORK_AGAIN and not (own == "chase" and rule in STILL_UNANSWERED):
        return WORK_AGAIN[rule]
    if rule in LATE_KIND_RULES and late in LATE_FIX_KINDS and own in LATE_FIX_FROM and signal not in LATE_FIX_NOT:
        return "fix"
    if rule in LATE_KIND_RULES and late == "appeal" and own in LATE_DISPUTE_FROM and signal not in LATE_DISPUTE_NOT:
        return LATE_DISPUTE_TO
    return own


# The words of the work a later window takes, in a decision's sentence (decided_no_appeal_step), by the window's kind
# (states.windows' process, findings.late_kind)
LATE_REQUEST = {"corrected": "send a corrected claim", "appeal": "dispute the payer's answer",
                "reopening": "ask Medicare for a reopening (a clerical error only)"}


def _own_request(item: dict) -> tuple[str, str, str]:
    """An item's own request in the words that end "if not, ...": (what to do, its kind among states.windows' processes,
    what its own last day closed). An appeal, or what takes its place: a corrected claim where one fixes the denial, a
    corrected or new claim to a payer that takes no appeal (Kentucky Medicaid), the reopening or the new claim a Medicare
    Part B denial is dated by (it takes no corrected claims), and the claim itself, or the bill, where no answer was given."""
    from .appeals import _medicare_route
    from .states import CLAIM_SIGNALS, no_appeal
    sig = item.get("signal")
    if SIGNAL_WORK.get(sig or "") == "chase":
        return "ask the payer where it stands", "first_filing", "the limit to file the claim passed"
    if sig in CLAIM_SIGNALS:
        return "send the claim", "first_filing", "the limit to file the claim passed"
    if SIGNAL_WORK.get(sig or "") == "bill":
        return "bill the second payer", "first_filing", "the limit to file the claim passed"
    if no_appeal(item):
        return "send a corrected or new claim", "corrected", "the limit for a corrected or new claim passed"
    if item.get("actionable") == "correct_and_resubmit":
        route = _medicare_route(item) if item.get("payer_kind") == "medicare" else None
        if route == "reopening":
            return "ask Medicare for a reopening", "reopening", "the year to ask for a reopening ended"
        if route == "new_claim":
            return "send a new claim", "corrected", "the limit to send a new claim passed"
        if route is None:
            return "send the corrected claim", "corrected", "the limit for a corrected claim passed"
    return "appeal", "appeal", "the window to appeal closed"


def decided_no_appeal_step(item: dict, today: str) -> str:
    """What to do on a decision not to appeal that EMA's billing note records beside other work, in Work now (states'
    decided_no_appeal): confirm the decision and Let go, or do the work that can still go, by its own day. One sentence,
    worked out from the item's own windows, for the drawer (story's decide step), the export, Ask and the item's What to do
    box (the release review's story_export-3): the item's own request (_own_request) by our target while it is open, then by
    its own last day (states.row_legal), and past that the later window still open, with the one that closed. It said to
    appeal by whatever day the row was dated by: Kentucky's Anthem Medicaid takes a corrected claim for months after its
    window to appeal closed, so a biller read "appeal by Apr 1, 2027" where the appeal closed on Sep 12 and only a corrected
    claim could still go (the gate review, r1left-3). A row older than the day its own limit passed names no later window
    yet: its last day, and what closed."""
    from .appeals import UNCONFIRMED_LIMIT_NEXT, limit_unconfirmed
    from .states import day, row_legal
    target, legal, closes, until = (str(x)[:10] if x else None for x in (item.get("appeal_deadline"), row_legal(item),
                                                                        item.get("closes_on"), item.get("late_until")))
    lead = f"{str(item.get('state_basis') or '').strip().rstrip('.')}. If that decision stands, Let go with that reason; if not, "
    act, process, shut = _own_request(item)
    if not target:
        return lead + ("appeal it." if act == "appeal" else f"{act}.")
    own = next((d for d in (target, legal) if d and d >= today), None)
    if own:
        return f"{lead}{act} by {day(own)}."
    passed = max(d for d in (target, legal) if d)
    if usual_limit.taken(item) and closes and closes >= today:
        # past a limit nobody confirmed: no day is known, so none is named
        go = act if item["late_kind"] == process else f"{LATE_REQUEST.get(item['late_kind'], 'act')} ({shut} on {day(passed)})"
        return f"{lead}{go} now: the usual limit is over, and nobody has confirmed this payer's own."
    late = item.get("late_kind") if until and until >= today else None
    by = until if late else closes if closes and closes >= today else None
    if not by:
        return f"{lead}nothing can be sent any more: its last window closed on {day(max(d for d in (passed, closes) if d))}."
    if late == process:
        return f"{lead}{act} by {day(by)}."
    # (a corrected-claim limit RemitWatch only estimates is said so, as every other place says it: appeals.limit_unconfirmed)
    check = f" {UNCONFIRMED_LIMIT_NEXT}" if late == "appeal" and process == "corrected" and limit_unconfirmed(item) else ""
    return f"{lead}{LATE_REQUEST.get(late or '', 'act')} by {day(by)}: {shut} on {day(passed)}.{check}"


# what to do on an item past every date to ask for it, with no longer window of its payer's (due_now), as its drawer says it
EXPIRED_STEP = "Expired: its last day has passed, and nothing can be recovered. There is no work to do."


NOTHING_TO_DO = "Nothing to do"
SENT_WAIT = "Wait for the payer's answer. The next analysis dates the follow-up."


def page_step(item: dict | None, state: str | None, today: str) -> str | None:
    """The first line of the item's own page as the newest run worded it (findings.page_step), while it holds: in the state that run
    gave it, until its first last day (page_step_to), and not once a person set its status since (state_by_status; a list's rows
    carry none then: api._finding_cols). None: word the step from the row."""
    it = item or {}
    said, to = str(it.get("page_step") or "").strip(), str(it.get("page_step_to") or "")[:10]
    if not said or state not in ("work_now", "waiting", "cant_check") or it.get("state_by_status") or (to and to < today):
        return None
    return said


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_BY_DAY = re.compile(rf"\bby ({'|'.join(_MONTHS)}) (\d{{1,2}}), (\d{{4}})\b")         # (a day as states.day writes it)


def first_by(step: str | None, last: str | None, today: str) -> str | None:
    """The day the first step of an item's page has to be done by (`step`: its first line), where that comes before the row's own last day (`last`): the row
    says both. Twenty-one rows named only the later one on 1 Jan 2027: a visit Medicare reopens until January stood at April, its appeal's last day."""
    days = [f"{y}-{_MONTHS.index(m) + 1:02d}-{int(d):02d}" for m, d, y in _BY_DAY.findall(step or "")]
    first = min((d for d in days if d >= today), default=None)
    return first if first and last and first < last else None


def due_now(signal: str | None, actionable: str | None, carc: str | None, rule: str | None, basis: str | None,
            state: str | None = None, item: dict | None = None, today: str | None = None) -> str | None:
    """What to do on an item the lists call a follow-up or a check first (states.WORK_AGAIN, under the kind work_type names
    for it): its state's own words, which say what happened and what is due now (its row shows them on hover, and its
    panel's next step starts from them), else that kind's short words. None for any other item: its signal's step says
    what to do (SIGNAL_LABELS), and a claim no payer ever answered keeps "Chase the payer" and its step. The Worklist's
    export, Ask's item and the item's What to do box say these words, never the first step of the item's first problem
    (the review of 11 Dec 2026: a second payer a person billed six weeks ago read "Send the claim to the second payer").
    A decision not to appeal in Work now (`state`) says to confirm it, or what can still go and by when, read from its row
    (`item`) on the practice's day (`today`; decided_no_appeal_step): its signal's step was the appeal alone, so a biller
    working from the export or Ask appealed a claim a person had decided not to appeal (the release review's
    story_export-3). An expired item a longer window of its payer's may still cover (states.longer_mark) says what to check;
    any other expired item says that nothing can go (EXPIRED_STEP). An item no EMA report on file can show the answer to yet
    (remitwatch.silence) says to leave it until a newer one is loaded.
    First of all it says the item's own page's first line, where the run kept it (page_step). The reading below stands in where it did
    not: a serverless host's run, and an item a person changed since. A finished item says that nothing is to do, and one that waits
    says so: the export told people to appeal claims that were paid, let go or already appealed (29 Dec 2026)."""
    from . import silence
    from .states import WORK_AGAIN, _today, longer_mark, longer_step
    if state in ("done", "accepted"):
        return f"{NOTHING_TO_DO}: {str(basis).strip().rstrip('.')}." if str(basis or "").strip() else f"{NOTHING_TO_DO}."
    kept = page_step(item, state, _today(today))
    if kept:
        return kept
    if state == "waiting":
        # its follow-up day has come since the run (the lists show it as due), or it still waits: its state's own words either way
        back = str((item or {}).get("follow_up_on") or "")[:10]
        said = str(basis or "").strip()
        if back and back <= _today(today):
            return said or next(t["short"] for t in WORK_TYPES if t["key"] == "follow")
        return f"Wait. {said}" if said else SENT_WAIT
    if rule == silence.RULE and state == "cant_check":
        return silence.STEP         # no report on file reaches the day its answer was due: nothing to do before a newer one
    if rule == "decided_no_appeal" and state == "work_now":
        return decided_no_appeal_step(dict(item or {}, state_basis=basis), _today(today))
    mark = longer_mark(dict(item or {}, work_state=state), _today(today)) if state == "expired" else None
    if mark:
        # expired, and a longer window of the payer's may still cover it: the plan is checked first, as its drawer says
        return longer_step(mark)
    if state == "expired":
        # past every date and no longer window: its signal's step said to appeal, where its drawer says nothing can be recovered
        return EXPIRED_STEP
    if signal == "TAKEBACK" and state == "work_now" and (item or {}).get("late_kind") == "corrected":
        # past the payer's window to dispute a takeback a corrected or new claim can still go (Kentucky Medicaid: states'
        # takeback_routes): its state's words say so and by when, where its signal's step still said to dispute it
        return str(basis or "").strip() or None
    kind = WORK_AGAIN.get(rule or "")
    if not kind or work_type(signal, actionable, carc, rule) != kind:
        return None
    return str(basis or "").strip() or next(t["short"] for t in WORK_TYPES if t["key"] == kind)


def what_happened(f: dict) -> str | None:
    """What happened to an item in plain words, for the Worklist export and Ask: its signal's label, except a never-answered
    item whose evidence (parsed, or as the store keeps it) says the payer answered part of the claim, or that EMA last called
    it Rejected or not sent. None for a signal with no label."""
    from .states import _ev
    if f.get("signal") == "NO_ANSWER":
        ev = _ev(f)
        if ev.get("never_reached"):
            return NEVER_REACHED_LABEL
        if ev.get("answered_in_part"):
            return ANSWERED_IN_PART_LABEL
    # a refusal whose signal's label says the wrong thing for the payer's own answer (answer_steps: a coverage policy or the
    # wrong payer was 'Not covered by this plan')
    from . import answer_steps
    said = answer_steps.label(f)
    if said:
        return said
    return (SIGNAL_LABELS.get(f.get("signal") or "") or (None,))[0]


def _signal_kind(signal: str | None, actionable: str | None, carc: str | None = None) -> str:
    """The kind of work its signal names (work_type with no state rule)."""
    own = next((k for sigs, act, k in KIND_BY_ACTION if signal in sigs and actionable == act), None)
    if own:
        return own
    if signal in CLAIM_DENIALS:
        if actionable == "correct_and_resubmit":
            return "fix"
        return next((k for k, carcs in CLAIM_KIND_CARCS.items() if (carc or "") in carcs), "check")
    if signal in SIGNAL_WORK:
        return SIGNAL_WORK[signal]
    return {"correct_and_resubmit": "fix", "appeal": "rule"}.get(actionable or "", "check")


def kind_sql(kind: str, cols: Any = None) -> tuple[str, list]:
    """work_type as a condition on the findings table, so a list filtered by kind holds what the counts counted. `cols`, the
    findings table's columns: where it keeps state_rule, an item back in Work now after its work (states.WORK_AGAIN) is of
    the kind its rule names, never of its signal's, as work_type reads it, but a claim no payer ever answered keeps
    "chase" under a rule that still means no answer (states.STILL_UNANSWERED); where it keeps late_kind too, an item open
    only under a later corrected-claim window is "fix", and a corrected claim's denial open only under a later dispute
    window is "note"; a store without the columns goes by the signal."""
    base, params = _signal_kind_sql(kind)
    if not cols or "state_rule" not in cols:
        return base, params
    if "late_kind" in cols and (kind == "fix" or kind in LATE_FIX_FROM):
        from .states import LATE_KIND_RULES
        rules = f"COALESCE(state_rule,'') IN ({','.join('?' * len(LATE_KIND_RULES))})"
        # open only under a later window for a corrected claim or a reopening, under a rule route_of reads it under (work_type):
        # a correction, whatever the signal's own kind
        late = (f"({rules} AND COALESCE(late_kind,'') IN ({','.join('?' * len(LATE_FIX_KINDS))}) "
                f"AND COALESCE(signal,'') NOT IN ({','.join('?' * len(LATE_FIX_NOT))}))")
        late_p = list(LATE_KIND_RULES) + list(LATE_FIX_KINDS) + list(LATE_FIX_NOT)
        # a corrected claim's denial open only under a later dispute window: a dispute with the note (work_type)
        dispute = (f"({rules} AND COALESCE(late_kind,'') = 'appeal' "
                   f"AND COALESCE(signal,'') NOT IN ({','.join('?' * len(LATE_DISPUTE_NOT))}))")
        dispute_p = list(LATE_KIND_RULES) + list(LATE_DISPUTE_NOT)
        if kind == "fix":
            parts = [_signal_kind_sql(k) for k in LATE_FIX_FROM]
            base = f"(({base} AND NOT {dispute}) OR ({late} AND ({' OR '.join(p[0] for p in parts)})))"
            params = params + dispute_p + late_p + [x for p in parts for x in p[1]]
        else:
            base = f"({base} AND NOT {late})"
            params = params + late_p
            if kind == LATE_DISPUTE_TO:
                parts = [_signal_kind_sql(k) for k in LATE_DISPUTE_FROM]
                base = f"({base} OR ({dispute} AND ({' OR '.join(p[0] for p in parts)})))"
                params = params + dispute_p + [x for p in parts for x in p[1]]
    # then the rules of WORK_AGAIN, none of them a rule of states.LATE_KIND_RULES: an item under one is of the kind it
    # names, unless it is a claim nobody answered whose rule still means no answer
    from .states import STILL_UNANSWERED, WORK_AGAIN
    again = sorted(WORK_AGAIN)
    mine = sorted(r for r, k in WORK_AGAIN.items() if k == kind)
    still, chase = sorted(STILL_UNANSWERED), sorted(sg for sg, k in SIGNAL_WORK.items() if k == "chase")
    # kept by its signal: no such rule, or a claim nobody answered whose rule still means no answer (never NULL: COALESCE)
    keep = (f"(COALESCE(state_rule,'') IN ({','.join('?' * len(still))}) AND COALESCE(signal,'') IN ({','.join('?' * len(chase))}))")
    out = f"({base} AND (COALESCE(state_rule,'') NOT IN ({','.join('?' * len(again))}) OR {keep}))"
    params = params + again + still + chase
    if mine:
        out = f"({out} OR (COALESCE(state_rule,'') IN ({','.join('?' * len(mine))}) AND NOT {keep}))"
        params += mine + still + chase
    return out, params


def _work_again() -> dict[str, str]:
    from .states import WORK_AGAIN
    return dict(WORK_AGAIN)


def _late_kind_rules() -> list[str]:
    from .states import LATE_KIND_RULES
    return list(LATE_KIND_RULES)


def _still_unanswered() -> list[str]:
    from .states import STILL_UNANSWERED
    return sorted(STILL_UNANSWERED)


def _rule_col(conn: sqlite3.Connection) -> str:
    """findings.state_rule as SQL, or NULL on a store or copy that does not keep it yet (work_type then goes by the signal)."""
    return "state_rule" if "state_rule" in {r[1] for r in conn.execute("PRAGMA table_info(findings)")} else "NULL"


def _late_col(conn: sqlite3.Connection) -> str:
    """findings.late_kind as SQL (the later window an item past its own deadline is open under), or NULL on a store or copy
    that does not keep it yet (work_type then goes by the signal and the rule)."""
    return "late_kind" if "late_kind" in {r[1] for r in conn.execute("PRAGMA table_info(findings)")} else "NULL"


def _signal_kind_sql(kind: str) -> tuple[str, list]:
    """The kind its signal names (work_type with no state rule), as a condition on the findings table."""
    parts, params = [], []
    named = sorted(sg for sg, k in SIGNAL_WORK.items() if k == kind)
    if named:
        parts.append(f"signal IN ({','.join('?' * len(named))})")
        params += named
    whole = "signal IN (" + ",".join(f"'{x}'" for x in CLAIM_DENIALS) + ")"
    if kind == "fix":
        parts.append(f"({whole} AND actionable='correct_and_resubmit')")
    elif kind in CLAIM_KIND_CARCS:
        cs = sorted(CLAIM_KIND_CARCS[kind])
        parts.append(f"({whole} AND COALESCE(actionable,'')!='correct_and_resubmit' AND carc IN ({','.join('?' * len(cs))}))")
        params += cs
    elif kind == "check":
        cs = sorted(set().union(*CLAIM_KIND_CARCS.values()))
        parts.append(f"({whole} AND COALESCE(actionable,'')!='correct_and_resubmit' AND COALESCE(carc,'') NOT IN ({','.join('?' * len(cs))}))")
        params += cs
    fallback = {"fix": "actionable='correct_and_resubmit'", "rule": "actionable='appeal'",
                "check": "COALESCE(actionable,'') NOT IN ('correct_and_resubmit','appeal')"}.get(kind)
    if fallback:            # a signal named nowhere goes by its action
        known = sorted(WORK_SIGNALS)
        parts.append(f"(COALESCE(signal,'') NOT IN ({','.join('?' * len(known))}) AND {fallback})")
        params += known
    # an item whose action alone names its kind is of that kind, never of its signal's (_signal_kind)
    held, less = [], []
    for sigs, act, own in KIND_BY_ACTION:
        one = f"(COALESCE(signal,'') IN ({','.join('?' * len(sigs))}) AND COALESCE(actionable,'') = ?)"
        if kind == own:
            parts.append(one)
            params += [*sigs, act]
        elif any(SIGNAL_WORK.get(sg) == kind for sg in sigs):
            held.append(f" AND NOT {one}")
            less += [*sigs, act]
    out = ("(" + " OR ".join(parts) + ")") if parts else "0"
    return (f"({out}{''.join(held)})" if held else out), params + less


def utc_today() -> str:
    """Today as the rest of the dashboard sees it: the practice's day (runtime.practice_today, REMITWATCH_TZ), so a window
    whose last day this is stays open until midnight where the practice is. The name is older than that rule."""
    from . import runtime
    return runtime.practice_today()


def claim_windows(conn: sqlite3.Connection, statuses: tuple, today: str | None = None) -> dict[str, list[tuple]]:
    """Each routine-rate finding's claims as (deadline, cents): such a finding stands for many claims with their own
    filing dates, and every count here takes its claims by their own dates (detect.pattern_windows), each dated on `today`
    (the day the count is for; the practice's day unless given) as a one-off item of it is: our target until it passes,
    then the payer's own last day (release check F1)."""
    from .detect import pattern_windows
    out: dict[str, list[tuple]] = defaultdict(list)
    try:
        for fid, _g, _c, d, n, cents in pattern_windows(conn, statuses, today=today):
            out[fid].append((d, cents or 0, n or 0))
    except sqlite3.Error as exc:
        from . import runlog
        runlog.caught(exc, "insights.claim_windows", level="warning")
    return out


def _in(windows: list[tuple], lo: str, hi: str | None = None) -> tuple[int, int]:
    """How many of a pattern's claims, and their cents, have a deadline from lo up to (not including) hi."""
    got = [(c, n) for d, c, n in windows if d and d >= lo and (hi is None or d < hi)]
    return sum(n for _c, n in got), sum(c for c, _n in got)


def _rows(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> list[dict]:
    cur = conn.execute(sql, params)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _tables(conn: sqlite3.Connection) -> set:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _meta(conn: sqlite3.Connection, key: str):
    try:
        row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row and row[0] else None
    except (sqlite3.Error, ValueError, TypeError):
        return None


def newest_payment(conn: sqlite3.Connection) -> str | None:
    """The newest payment date in the store that is a day on the calendar: one no calendar has (BPR16 20270229, kept as
    the file wrote it) is skipped for the real one before it."""
    if "transactions" not in _tables(conn):
        return None
    from .detect import real_day
    for (d,) in conn.execute("""SELECT DISTINCT payment_date FROM transactions WHERE COALESCE(superseded,0)=0
                                AND payment_date IS NOT NULL ORDER BY 1 DESC"""):
        if real_day(d):
            return d
    return None


def feed_day(conn: sqlite3.Connection, today: str) -> str | None:
    """The day the remittances reach for most payers (detect.feed_date), never after `today`: one stray newer file does not
    move it. Worked out from the store on a server. A serverless host's copy holds only the lines behind items, so there it
    is the date the last analysis worked out on the full store, else the newest payment that is a day on the calendar.
    What the fax hold (api._feed_day), the Data tab's feed check and the warning line on the pages all go by."""
    from . import runtime
    from .detect import FEED_META, feed_date, real_day
    if "transactions" not in _tables(conn):
        return None
    if not runtime.serverless():
        return feed_date(conn, today)
    saved = _meta(conn, FEED_META)
    d = saved.get("date") if isinstance(saved, dict) else None
    if not real_day(d):         # no analysis saved it (or saved a day no calendar has, before that was checked)
        d = newest_payment(conn)
    return min(str(d)[:10], today) if d else None


def feed_hole(conn: sqlite3.Connection, today: str) -> dict | None:
    """The weeks with no remittance from any payer that the day the remittances reach stops at (detect.feed_gap: "from",
    "to", "newest"), else None. Worked out from the store on a server; on a serverless host's copy, the hole the last
    analysis found on the full store (saved with FEED_META beside the date feed_day reads). What the fax hold
    (api._feed_gap) and the Data tab's feed check name (misuse check CH-6)."""
    from . import runtime
    from .detect import FEED_META, feed_gap, real_day
    if "transactions" not in _tables(conn):
        return None
    if not runtime.serverless():
        return feed_gap(conn, today)
    saved = _meta(conn, FEED_META)
    gap = saved.get("gap") if isinstance(saved, dict) else None
    if not isinstance(gap, dict) or not all(real_day(gap.get(k)) for k in ("from", "to", "newest")):
        return None             # none saved (no hole, or an analysis before this release)
    return {k: str(gap[k])[:10] for k in ("from", "to", "newest")}


def _last_day_cols(conn: sqlite3.Connection) -> str:
    """The payer's own limit and the item's last window (closes_on) as columns to select, NULL for one a store predates."""
    have = {r[1] for r in conn.execute("PRAGMA table_info(findings)")}
    return ", ".join(c if c in have else "NULL" for c in ("legal_deadline", "closes_on"))


# the newest detection run's start, as api._ANCHOR_RE checks it before it is written into SQL (the store's own timestamp)
_ANCHOR_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[0-9T:.+Z -]{0,30}")


def skin_held_sql(conn: sqlite3.Connection) -> str:
    """'The owner's skin substitute policy holds this item' as SQL over findings ('' on a store without the columns):
    accepted with its rule (remitwatch.states.SKIN_RULE), unless a person set the item's status since the newest run
    started, when their status decides until the next run, as every Work list reads it (api._state_expr): an item a person
    presses Started on is in Today's plan as it is in Work now."""
    from .states import SKIN_RULE
    cols = {r[1] for r in conn.execute("PRAGMA table_info(findings)")}
    if not {"work_state", "state_rule"} <= cols:
        return ""
    fresh = ""
    if "status_changed_at" in cols and conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='detection_runs'").fetchone():
        anchor = conn.execute("SELECT MAX(started_at) FROM detection_runs").fetchone()[0]
        if isinstance(anchor, str) and _ANCHOR_RE.fullmatch(anchor):
            fresh = f" AND COALESCE(status_changed_at, '') <= '{anchor}'"
    return f"(COALESCE(work_state, '') = 'accepted' AND COALESCE(state_rule, '') = '{SKIN_RULE}'{fresh})"


def _billers() -> str:
    """' AND <not the owner's work>' as SQL over findings: a contract question or a payment vendor's fees
    (detect.OWNER_WORK_SIGNALS) is the owner's to settle once, never money a biller works, so Today's plan, its steps and
    its batches leave it out; the owner's open questions are one line of their own (api.brief's owner_work)."""
    from .detect import owner_work_sql
    return f" AND NOT {owner_work_sql()}"


def _not_skin(conn: sqlite3.Connection) -> str:
    """' AND <not an item the owner's skin substitute policy holds, nor money paid too much>' as SQL over findings ('' on a store
    without the columns): the policy's items are out of the work and Today's plan, as they are out of Work now, and their
    lists leave them out the same way (api._filters); skin_held_sql says which they are. Money paid too much (24 Dec 2026,
    remitwatch.refunds) is out of them too, whatever the item's own category: it is on the Data tab's refunds list."""
    from .refunds import aside_sql
    held = skin_held_sql(conn)
    return f" AND NOT {held} AND NOT {aside_sql()}" if held else ""


def _in_live(live: tuple | None, but: str = "") -> tuple[str, tuple]:
    """The items the lists hold in Work now, as a condition to add to another and its values: the site gives it (api._brief), since the
    state is read as its lists read it (a person's newer status decides). An item the analysis found done, let go or past every window
    keeps the status To do until a person closes it, so a count by status sends a person to a pile that is mostly settled. `but`: what
    counts whatever its state. Nothing where no condition is given."""
    return (f" AND ({but}{live[0]})", tuple(live[1])) if live else ("", ())


def work(conn: sqlite3.Connection, today: str, live: tuple | None = None) -> dict:
    """Work still to do (not yet sent to the payer) inside its filing window, by the kind of work it takes, with what
    falls due in 7 and 30 days, and what is sent and waiting on the payer. The billers' work only (_billers): the owner's
    work, the routine-rate patterns among it, is a line of its own (api.brief owner_work). An item that stands for many
    claims would count them by their own dates: in window while one claim is, with the cents of those claims. `live`: the
    items in Work now alone (_in_live); what closed is counted whatever its state, since an item in Expired is part of it."""
    soon7 = (date.fromisoformat(today) + timedelta(days=7)).isoformat()
    soon30 = (date.fromisoformat(today) + timedelta(days=30)).isoformat()
    wins = claim_windows(conn, TODO, today)
    out = {t["key"]: dict(t, n=0, cents=0, due7_n=0, due7_cents=0, due30_n=0, due30_cents=0, working_n=0) for t in WORK_TYPES}
    expired_n = expired_cents = small_n = small_cents = 0
    from .states import last_day
    legal = _last_day_cols(conn)
    skin = _not_skin(conn) + _billers()
    rule = _rule_col(conn)      # the kind as the lists hold it (work_type, kind_sql): an item back in Work now goes by its rule
    late = _late_col(conn)      # ... and one open only under a later window by that window's work
    now, its = _in_live(live)
    for fid, sig, act, carc, status, dl0, lg, cl, cents, rl, lk, asks in conn.execute(
            f"""SELECT finding_id, signal, actionable, carc, status, appeal_deadline, {legal}, COALESCE(shortfall_cents,0), {rule}, {late}, (1{now})
                FROM findings
                WHERE status IN ({','.join('?' * len(TODO))}) AND COALESCE(stale,0)=0 AND appeal_deadline IS NOT NULL
                  AND category IN ('denial','bundling','downcoding','underpayment'){skin}""", its + TODO):
        dl = last_day(dl0, lg, today, cl)   # inside its window until its last window closes (states.last_day, e-1)
        if fid in wins:
            n_in, c_in = _in(wins[fid], today)
            n7, c7 = _in(wins[fid], today, soon7)
            n30, c30 = _in(wins[fid], today, soon30)
            gone = [c for d, c, _n in wins[fid] if d and d < today]
            if gone:
                expired_n += 1
                expired_cents += sum(gone)
            if not n_in or not asks:
                continue
            cents, d7, d30 = c_in, (1, c7) if n7 else (0, 0), (1, c30) if n30 else (0, 0)
        elif dl < today:
            expired_n += 1
            expired_cents += cents
            continue
        elif not asks:
            continue
        else:
            d7 = (1, cents) if dl < soon7 else (0, 0)
            d30 = (1, cents) if dl < soon30 else (0, 0)
        w = out[work_type(sig, act, carc, rl, lk)]
        # the whole count is the list it stands for: Work's "valid" keeps our target date (api._filters, orchestrator
        # decision 2), so an item past its target and inside a later window counts in its 7- and 30-day parts only
        if fid in wins or str(dl0)[:10] >= today:
            w["n"] += 1
            w["cents"] += cents
            w["working_n"] += status != "open"
            if fid not in wins and 0 < cents < SMALL_CENTS:
                small_n += 1
                small_cents += cents
        w["due7_n"] += d7[0]
        w["due7_cents"] += d7[1]
        w["due30_n"] += d30[0]
        w["due30_cents"] += d30[1]
    types = [out[t["key"]] for t in WORK_TYPES if out[t["key"]]["n"] or out[t["key"]]["due30_n"]]
    total = {k: sum(t[k] for t in types) for k in ("n", "cents", "due7_n", "due7_cents", "due30_n", "due30_cents", "working_n")}
    sent = conn.execute(f"""SELECT COUNT(*), COALESCE(SUM(shortfall_cents),0) FROM findings WHERE status='appealed' AND COALESCE(stale,0)=0
                            AND category IN ('denial','bundling','downcoding','underpayment'){_billers()}""").fetchone()
    undated = conn.execute(f"""SELECT COUNT(*), COALESCE(SUM(shortfall_cents),0) FROM findings WHERE status IN ({','.join('?' * len(TODO))})
                               AND COALESCE(stale,0)=0 AND appeal_deadline IS NULL
                               AND category IN ('denial','bundling','downcoding','underpayment'){skin}{now}""", TODO + its).fetchone()
    return {"types": types, "total": total, "expired_n": expired_n, "expired_cents": expired_cents, "sent_n": sent[0], "sent_cents": sent[1],
            "undated_n": undated[0], "undated_cents": undated[1], "small_n": small_n, "small_cents": small_cents, "small_under": SMALL_CENTS}


def recovered(conn: sqlite3.Connection, today: str) -> dict:
    """What came back: findings marked recovered, by a person or by a later payment, in the last 30 days and this year."""
    d30 = (date.fromisoformat(today) - timedelta(days=30)).isoformat()
    year = today[:4]
    r = conn.execute("""SELECT COALESCE(SUM(CASE WHEN COALESCE(recovered_date, status_changed_at, last_seen) >= ? THEN recovered_cents END),0),
                               COALESCE(SUM(CASE WHEN COALESCE(recovered_date, status_changed_at, last_seen) >= ? THEN 1 END),0),
                               COALESCE(SUM(CASE WHEN substr(COALESCE(recovered_date, status_changed_at, last_seen),1,4) = ? THEN recovered_cents END),0)
                        FROM findings WHERE status='resolved' AND COALESCE(recovered_cents,0) > 0 AND COALESCE(stale,0)=0
                          AND category IN ('denial','bundling','downcoding','underpayment')""", (d30, d30, year)).fetchone()
    return {"last30_cents": r[0], "last30_n": r[1], "year_cents": r[2], "year": year}


def contract_levers(conn: sqlite3.Connection, newest: str | None) -> dict:
    """Each commercial and Medicare Advantage payer against Medicare, for the pages that name payers and no plans. Where there is
    an insurer map, its figures (insurer_map_read.levers), with the "months" they are of and "when" to say it, so that no two
    pages give one insurer two percents. Where there is none (before the first one is made, on the serverless site), as before
    there was a map: its usual office rates against what Medicare pays the practice for the same codes, over the last full
    "year" of volume: the payer's mode times each code's lines, against Medicare's. Only codes with at least 20 clean lines
    carry a rate. A payer below Medicare is a contract question, not an appeal. A code the owner's rules for every payer name
    (actions.owner_codes: never pursued, from any payer) is left out of the lines and the dollars: no contract talk is about
    money the practice does not chase."""
    if not newest or not {"payer_rates", "exposure"} <= _tables(conn):
        return {"year": None, "payers": []}
    from . import insurer_map_read
    from .actions import owner_codes
    year = str(int(newest[:4]) - 1)        # payments for December's visits arrive into the next year: the newest year is never full
    mapped = insurer_map_read.levers(conn)
    if mapped:      # (the year stays: Contracts' table by code, beside these figures, is of a calendar year)
        return {"year": year, **mapped}
    skip = owner_codes(conn)
    rates = {}
    for r in conn.execute("""SELECT payer_group, code, tier, mode_cents, medicare_cents FROM payer_rates
                             WHERE year=? AND pos_class='office' AND n >= 20 AND medicare_cents > 0 AND mode_cents > 0""", (year,)):
        if str(r[1] or "").upper() not in skip:
            rates[(r[0], r[1], r[2])] = (r[3], r[4])
    agg: dict[str, dict] = {}
    for grp, kind, code, tier, lines in conn.execute("""SELECT payer_group, payer_kind, code, tier, SUM(lines) FROM exposure
                                                      WHERE substr(month,1,4)=? AND pos_class='office' AND payer_kind IN ('commercial','medicare_advantage')
                                                      GROUP BY 1,2,3,4""", (year,)):
        rt = rates.get((grp, code, tier))
        if not rt or not lines:
            continue
        a = agg.setdefault(grp, {"payer_group": grp, "payer_kind": kind, "lines": 0, "payer_cents": 0, "medicare_cents": 0, "em_payer": 0, "em_medicare": 0})
        a["lines"] += lines
        a["payer_cents"] += rt[0] * lines
        a["medicare_cents"] += rt[1] * lines
        if code.startswith("992"):
            a["em_payer"] += rt[0] * lines
            a["em_medicare"] += rt[1] * lines
    payers = []
    for a in agg.values():
        if a["lines"] < 200 or not a["medicare_cents"]:
            continue
        payers.append({"payer_group": a["payer_group"], "payer_kind": a["payer_kind"], "lines": a["lines"],
                       "pct_of_medicare": round(a["payer_cents"] / a["medicare_cents"], 3),
                       "visit_pct_of_medicare": round(a["em_payer"] / a["em_medicare"], 3) if a["em_medicare"] else None,
                       "gap_cents": a["medicare_cents"] - a["payer_cents"]})
    payers.sort(key=lambda p: -p["gap_cents"])
    return {"year": year, "payers": payers}


def fee_months(newest: str | None) -> tuple[str | None, str | None]:
    """The 12 full months before the newest payment's month (a month that is still being paid is not a full one)."""
    if not newest:
        return None, None
    y, m = int(newest[:4]), int(newest[5:7])
    end = (y, m - 1) if m > 1 else (y - 1, 12)
    start = (end[0] - 1, end[1] + 1) if end[1] < 12 else (end[0], 1)
    return f"{start[0]:04d}-{start[1]:02d}", f"{end[0]:04d}-{end[1]:02d}"


def fee_levers(conn: sqlite3.Connection, newest: str | None = None) -> dict:
    """Fees set below what a payer allows (CHARGE_BELOW_RATE), one row per code: what it left unpaid in all, the fee in
    the newest year and the highest amount a capped payer allowed that year (raise the fee above it). And payment-vendor
    fees (FEE_SKIM) still open, by payer, with the months they cover and the last 12 full months."""
    by: dict[str, dict] = {}
    for r in _rows(conn, """SELECT procedure_code code, payer_group, year, COALESCE(shortfall_cents,0) cents, evidence FROM findings
                            WHERE signal='CHARGE_BELOW_RATE' AND COALESCE(stale,0)=0 AND procedure_code IS NOT NULL
                              AND status IN ('open','in_progress')"""):
        try:
            ev = json.loads(r["evidence"] or "{}")
        except (TypeError, ValueError):
            ev = {}
        c = by.setdefault(r["code"], {"code": r["code"], "cents": 0, "lines": 0, "payers": set(), "first_year": r["year"], "year": r["year"],
                                      "charge_cents": None, "top_rate_cents": None})
        c["cents"] += r["cents"]
        c["lines"] += int(ev.get("lines") or 0)
        c["payers"].add(r["payer_group"])
        c["first_year"] = min(c["first_year"] or r["year"], r["year"] or c["first_year"])
        if (r["year"] or "") > (c["year"] or ""):
            c["year"], c["charge_cents"], c["top_rate_cents"] = r["year"], None, None
        if r["year"] == c["year"]:
            if ev.get("charge_cents"):
                c["charge_cents"] = max(c["charge_cents"] or 0, int(ev["charge_cents"]))
            if ev.get("payer_rate_cents"):
                c["top_rate_cents"] = max(c["top_rate_cents"] or 0, int(ev["payer_rate_cents"]))
    caps = sorted((dict(c, payers=sorted(p for p in c["payers"] if p)) for c in by.values()), key=lambda c: -c["cents"])
    lo, hi = fee_months(newest)
    fees = _rows(conn, """SELECT payer_group, SUM(shortfall_cents) cents, COUNT(DISTINCT month) months, MIN(month) first_month, MAX(month) last_month,
                                 COALESCE(SUM(CASE WHEN month >= ? AND month <= ? THEN shortfall_cents END),0) cents12
                          FROM findings WHERE signal='FEE_SKIM' AND COALESCE(stale,0)=0 AND status != 'dismissed'
                          GROUP BY payer_group ORDER BY cents DESC""", (lo or "", hi or ""))
    return {"charge_caps": caps, "charge_cap_cents": sum(c["cents"] for c in caps), "payment_fees": fees,
            "payment_fee_cents": sum(f["cents"] or 0 for f in fees),
            "payment_fee_since": min((f["first_month"] for f in fees if f.get("first_month")), default=None),
            "payment_fee12_cents": sum(f["cents12"] or 0 for f in fees), "payment_fee12_payers": sum(1 for f in fees if f["cents12"]),
            "payment_fee12_from": lo, "payment_fee12_to": hi}


# The causes that keep coming back, in the same short words the list rows use
CAUSES = {sig: SHORT_LABELS[sig] for sig in (
    "DENIED_AUTH", "DENIED_MISSING_INFO", "DENIED_MISSING_MODIFIER", "DENIED_CODING", "DENIED_NONCOVERED", "DENIED_MEDICAL_NECESSITY",
    "DENIED_FREQUENCY", "DENIED_DUPLICATE_UNPAID", "DENIED_TIMELY_FILING", "DENIED_PROVIDER", "DENIED_MISSING_PRIMARY", "CLAIM_DENIED_UNPAID",
    "EM_BUNDLED_MOD25", "EM_BUNDLED_NO_MODIFIER", "EM_BUNDLED_MOD57_MINOR", "PROCEDURE_BUNDLED", "EM_BUNDLED_MOD57_MAJOR", "ADDON_BUNDLED",
    "EM_BUNDLED_MOD24", "BUNDLED_IN_PART")}


def denial_causes(conn: sqlite3.Connection, newest: str | None) -> list[dict]:
    """The causes that keep coming back, by payment date: the last 90 days against the 90 before. Prevention, not
    appeals: each is a habit or a front-desk step to change."""
    if not newest:
        return []
    end = date.fromisoformat(newest[:10])
    a, b = (end - timedelta(days=90)).isoformat(), (end - timedelta(days=180)).isoformat()
    out = []
    for sig, label in CAUSES.items():
        r = conn.execute("""SELECT SUM(CASE WHEN payment_date > ? THEN 1 ELSE 0 END), SUM(CASE WHEN payment_date > ? THEN shortfall_cents ELSE 0 END),
                                   SUM(CASE WHEN payment_date > ? AND payment_date <= ? THEN 1 ELSE 0 END),
                                   SUM(CASE WHEN payment_date > ? AND payment_date <= ? THEN shortfall_cents ELSE 0 END)
                            FROM findings WHERE signal=? AND COALESCE(stale,0)=0""", (a, a, b, a, b, a, sig)).fetchone()
        n90, c90, nprev, cprev = (r[0] or 0), (r[1] or 0), (r[2] or 0), (r[3] or 0)
        if n90 or nprev:
            out.append({"signal": sig, "label": label, "work": work_type(sig, None), "n90": n90, "cents90": c90, "n_prev": nprev, "cents_prev": cprev})
    out.sort(key=lambda x: -x["cents90"])
    return out


_NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
                 "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "eighteen": 18, "twenty": 20, "thirty": 30, "forty": 40,
                 "forty five": 45, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}


def _unit_days(unit: str) -> int:
    return {"d": 1, "w": 7, "m": 30}.get(unit[:1], 365)


def password_days(value: str | None) -> int | None:
    """How long a password lasts, in days, however TriZetto's answer puts it: '90', '90 days', '8 weeks', '6 months',
    '1 year', '1 yr', 'six months', 'annually', 'quarterly', 'twice a year'. A number goes with the unit right after it,
    and a day count wins over another unit ('365 days (1 year)' is 365). 0 (no reminder) for nothing, 0 or 'never'; None
    when it cannot be read (the data checks then say so)."""
    import re
    v = " ".join(re.sub(r"[-_/,;()]", " ", (value or "").lower()).split())
    if not v:
        return 0
    if re.search(r"\bnever\b|\bnone\b|\bno expir|\bnot expire|n't expire", v):
        return 0
    if re.search(r"\bsemi ?annual|\btwice (a|per) year|\bhalf (a )?year|\bevery other quarter", v):
        return 182
    if re.search(r"\bbi ?(annual|ennial|yearly)", v):
        return None                     # twice a year, or every two years: ask
    if re.search(r"\bquarter", v):
        return 90
    for word, n in sorted(_NUMBER_WORDS.items(), key=lambda kv: -len(kv[0])):
        v = re.sub(rf"\b{word}\b", str(n), v)
    units = r"(days?|d|weeks?|wks?|w|months?|mos?|mths?|years?|yrs?|y)"
    pairs = re.findall(rf"(\d+) ?{units}\b", v)
    if pairs:
        days = [int(n) for n, unit in pairs if unit.startswith("d")]
        return days[0] if days else int(pairs[0][0]) * _unit_days(pairs[0][1])
    if re.fullmatch(r"\d+", v):
        return int(v)
    number = re.search(r"\d+", v)
    for unit in ("day", "week", "month", "year"):       # a number and a unit apart ("90 calendar days")
        if re.search(rf"\b{unit}s?\b", v):
            return (int(number.group(0)) if number else 1) * _unit_days(unit)
    if re.search(r"annual|yearly", v):
        return 365
    if re.search(r"monthly", v):
        return 30
    if re.search(r"weekly", v):
        return 7
    return None


def _who_enters() -> tuple[str, str]:
    """Who puts a new TriZetto password into this site, and how: the server's configure.sh, or Vercel's settings when a
    serverless host reads TriZetto itself (trizetto.here)."""
    from . import runtime
    if runtime.serverless():
        return ("whoever looks after the site in Vercel, who replaces TRIZETTO_SFTP_PASSWORD there (and TRIZETTO_SFTP_PASSWORD_SET, "
                "the day) and redeploys", "in Vercel, then redeploy")
    return "whoever runs the server, who enters it with configure.sh", "with configure.sh"


def trizetto_health(conn: sqlite3.Connection, today: str, env: dict | None = None) -> list[dict]:
    """The TriZetto feed's sign-in, which nothing else watches: a sign-in TriZetto refused (the feed holds off for a day so
    the login is never locked: remitwatch.trizetto), and a password about to expire (TriZetto makes it expire, every 60
    days to a year by vendors' accounts). Changed late, the feed stops. Said only by the site that reads TriZetto
    (trizetto.here: the server, unless a serverless host is switched on for it), and in line with docs/TRIZETTO_REQUEST.md:
    requests to TriZetto in writing, passwords never by email, the Site ID's own password never touched for RemitWatch."""
    import os

    from . import trizetto
    e = os.environ if env is None else env
    if not trizetto.configured(e):
        return []
    enters, how = _who_enters()
    out = []
    held = _meta(conn, trizetto.REFUSED_META)
    test_once = ("Whoever runs the site: press Test the TriZetto connection on /setup once. It says whether the feed is waiting, "
                 "and until when.")
    reset = ("the TriZetto administrator asks TriZetto in writing (the portal's Contact Us) to reset the RemitWatch login's "
             "password. Change it yourself only on a page that shows the RemitWatch login's username, never the Site ID's. "
             f"The new password goes by phone or in person, never by email, to {enters}; it is tried at once. If the feed uses "
             "the Site ID's own login (shared with ModMed), reset nothing: get the current password from whoever changed it, "
             "with ModMed.")
    # the day of the refusal where the practice is (the hold keeps a UTC time): one at 9 PM Eastern is that day's
    from .runtime import practice_date
    day = practice_date(str((held or {}).get("at") or ""))
    if held and held.get("at") and held.get("unclear"):
        out.append({"key": "trizetto_signin", "ok": False, "at": day,
                    "title": f"TriZetto's sign-in did not finish twice in a row on {_d(day)}",
                    "detail": "The feed waits 6 hours before it tries again, so the login is never locked. TriZetto may have "
                              "been down. If it keeps happening, the password may be refused without a clear answer.",
                    "who": f"{test_once} If it says TriZetto refused the sign-in, {reset}"})
    elif held and held.get("at") and held.get("kind") == "method":
        out.append({"key": "trizetto_signin", "ok": False, "at": day,
                    "title": f"TriZetto would not take a password for the feed's login on {_d(day)}",
                    "detail": "TriZetto's server asked for another way to sign in, so no remittances come straight from TriZetto. "
                              "The feed tries again once a day.",
                    "who": "TriZetto administrator: ask TriZetto in writing (the portal's Contact Us) for the RemitWatch login to "
                           "sign in with a password. Change nothing in the portal."})
    elif held and held.get("at"):
        # "the password" only when TriZetto refused a password sent by the password method (trizetto.SignInRefused.kind)
        what = "password" if held.get("kind") == "password" else "sign-in"
        out.append({"key": "trizetto_signin", "ok": False, "at": day,
                    "title": f"TriZetto refused the feed's {what} on {_d(day)}",
                    "detail": "No remittances come straight from TriZetto until it is fixed. The feed tries the same password only "
                              "once a day, so the login is never locked.",
                    "who": f"{test_once} If TriZetto still refuses it, {reset}"})
    raw = (e.get("TRIZETTO_SFTP_PASSWORD_DAYS") or "").strip()
    days = password_days(raw)
    if days is None:
        out.append({"key": "trizetto_password", "ok": False,
                    "title": "How long TriZetto's SFTP password lasts could not be read",
                    "detail": f"TRIZETTO_SFTP_PASSWORD_DAYS is \"{raw[:40]}\", which is not a number of days, so no reminder "
                              "comes before the password expires.",
                    "who": f"Whoever runs the site: enter it again as a number of days (0 if it never expires) {how}."})
        return out
    try:
        set_on = date.fromisoformat((e.get("TRIZETTO_SFTP_PASSWORD_SET") or "")[:10])
    except ValueError:
        set_on = None
    if set_on and days > 0:
        due = set_on + timedelta(days=days)
        left = (due - date.fromisoformat(today)).days
        if left <= 20:
            out.append({"key": "trizetto_password", "ok": False, "due": due.isoformat(), "days_left": left,
                        "title": (f"TriZetto's SFTP password expires on {due.isoformat()}" if left >= 0 else
                                  f"TriZetto's SFTP password expired on {due.isoformat()}"),
                        "detail": "Change it before then: the remittance feed stops on the old one.",
                        "who": "TriZetto administrator: ask TriZetto in writing (the portal's Contact Us) for a new password for "
                               "the RemitWatch login, or set it yourself only on a page that shows the RemitWatch login's username, "
                               f"never the Site ID's. Give it by phone or in person, never by email, to {enters}, the same day. "
                               "If the feed uses the Site ID's own login (shared with ModMed), change it only together with "
                               "ModMed, the same day."})
    return out


# A send week stands out (a batch that may never have reached the payers, the rest of trace finding T-N13) when at least
# LOST_BATCH_MIN of its claims are never answered, LOST_BATCH_SHARE of the week's claims at least, and LOST_BATCH_TIMES the
# usual share of the other weeks.
LOST_BATCH_MIN = 5
LOST_BATCH_SHARE = 0.25
LOST_BATCH_TIMES = 3


def unanswered_weeks(conn: sqlite3.Connection) -> dict:
    """The claims listed as never answered (NO_ANSWER items still to work) whose send the 837s show, by the week of that
    send (the item's evidence 'sent_837'), against the claims the 837s show sent that week (detect.WAITING_837_META's
    sent_by_week): {"weeks": [{"week", "unanswered", "cents", "sent", "share", "payers": [[group, n]]}], "usual_share",
    "stand_out": [the weeks that stand out]}. Both sides count the same claims, the 837s' sends: a claim no 837 carried
    (EMA's exports alone date it) is in neither, so a week never shows more claims unanswered than sent (fx-837-r2-7). A
    claim its payer answered in part, listed for the lines it left open (evidence 'answered_in_part': NA9, NA1), reached
    the payer: it is no sign of a lost batch and is not counted as unanswered here.
    Reads only the findings and the meta, so the dashboard's copy shows it too."""
    from .detect import WAITING_837_META, week_of
    from . import runlog
    meta = _meta(conn, WAITING_837_META) or {}
    sent = meta.get("sent_by_week") if isinstance(meta, dict) else None
    sent = sent if isinstance(sent, dict) else {}
    weeks: dict[str, dict] = {}
    try:
        rows = conn.execute("""SELECT evidence, shortfall_cents, payer_group FROM findings WHERE signal = 'NO_ANSWER'
                               AND COALESCE(stale, 0) = 0 AND status NOT IN ('resolved', 'lost', 'dismissed')""").fetchall()
    except sqlite3.Error as exc:
        runlog.caught(exc, "insights.unanswered_weeks")
        rows = []
    for ev, cents, grp in rows:
        try:
            ev = json.loads(ev or "{}") or {}
            if ev.get("answered_in_part"):
                continue
            s837 = ev.get("sent_837")
            day = s837.get("day") if isinstance(s837, dict) else None
        except (ValueError, TypeError, AttributeError) as exc:
            runlog.caught(exc, "insights.unanswered_weeks")
            day = None
        wk = week_of(day)
        if not wk:
            continue
        w = weeks.setdefault(wk, {"week": wk, "unanswered": 0, "cents": 0, "payers": defaultdict(int)})
        w["unanswered"] += 1
        w["cents"] += int(cents or 0)
        w["payers"][grp or "Unknown"] += 1
    out = []
    for wk in sorted(weeks):
        w = weeks[wk]
        n_sent = int(sent.get(wk) or 0)
        out.append({"week": wk, "unanswered": w["unanswered"], "cents": w["cents"], "sent": n_sent or None,
                    "share": round(w["unanswered"] / n_sent, 3) if n_sent else None,
                    "payers": sorted(([g, n] for g, n in w["payers"].items()), key=lambda x: (-x[1], x[0]))[:3]})
    shares = sorted(w["share"] for w in out if w["share"] is not None)
    usual = shares[len(shares) // 2] if shares else None
    stand = [w for w in out if w["share"] is not None and w["unanswered"] >= LOST_BATCH_MIN and w["share"] >= LOST_BATCH_SHARE
             and (usual is None or w["share"] >= LOST_BATCH_TIMES * usual)]
    return {"weeks": out, "usual_share": usual, "stand_out": stand}


def _waiting_837(conn: sqlite3.Connection) -> list[dict]:
    """The claims sent that no payer has answered yet and that are not due yet (detect.WAITING_837_META): on no list until
    their due day, so the Data tab says how many, their dollars and when they come due (blindness is loud)."""
    from .detect import WAITING_837_META
    w = _meta(conn, WAITING_837_META) or {}
    if not isinstance(w, dict) or not w.get("n"):
        return []
    n, cents = int(w.get("n") or 0), int(w.get("billed_cents") or 0)
    groups = sorted(((g, v) for g, v in (w.get("by_group") or {}).items() if isinstance(v, dict)),
                    key=lambda gv: (-int(gv[1].get("billed_cents") or 0), gv[0]))
    by = "; ".join(f"{g}: {int(v.get('n') or 0)} (${int(v.get('billed_cents') or 0) / 100:,.2f}, the first due {v.get('first_due')})"
                   for g, v in groups[:5]) + ("; and more" if len(groups) > 5 else "")
    # the claims past the named list (WAITING_LIST_MAX) are counted with their dollars (gapfix G7), and what EMA's reports
    # say of some waiting claims (a report check left them to their pass, or they never left EMA's print batch)
    un = w.get("unnamed") if isinstance(w.get("unnamed"), dict) else {}
    named = len(w.get("claims") or [])
    more = (f" The list names the first {named:,} by due day; {int(un.get('n') or 0):,} more "
            f"(${int(un.get('billed_cents') or 0) / 100:,.2f}, due from {un.get('first_due')} to {un.get('last_due')}) are counted "
            "here, not named.") if un.get("n") else ""
    reps = w.get("ema_reports") if isinstance(w.get("ema_reports"), dict) else {}
    said = {"rejected": "EMA's reports call rejected", "no_answer": "Production shows no answer to yet",
            "not_sent": "EMA's reports call never sent", "print_batch": "never left EMA's print batch and are not late yet",
            "left_out": "were answered by a remittance that left some of their lines out"}
    rep = "; ".join(f"{int(v.get('n') or 0):,} (${int(v.get('billed_cents') or 0) / 100:,.2f}) {said.get(k, k)}"
                    for k, v in sorted(reps.items()) if isinstance(v, dict) and v.get("n"))
    return [{"key": "waiting_837", "ok": True, "n": n, "cents": cents, "first_due": w.get("first_due"), "last_due": w.get("last_due"),
             "by_group": dict(groups), "by_due_week": w.get("by_due_week") or {}, "unnamed": un or None, "ema_reports": reps or None,
             "title": f"{n} {'claim' if n == 1 else 'claims'} sent {'is' if n == 1 else 'are'} waiting for the payer's answer "
                      f"(${cents / 100:,.2f} billed)",
             "detail": (f"{'It is' if n == 1 else 'They are'} not on any list until {'it comes' if n == 1 else 'they come'} due, "
                        f"from {w.get('first_due')} to {w.get('last_due')}" + (f". By payer: {by}" if by else "") + "."
                        + (f" Of these, {rep}: each waits for its own due day here, listed once if still unanswered then." if rep else "")
                        + more),
             "who": "Nobody yet: a claim still unanswered on its due day is listed under Chase the payer that day."}]


def _unanswered_weeks_item(conn: sqlite3.Connection) -> list[dict]:
    """The send weeks whose claims went unanswered far more often than usual (unanswered_weeks): a batch that may never
    have reached the payers."""
    got = unanswered_weeks(conn)
    stand = got["stand_out"]
    if not stand:
        return []
    n = len(stand)
    words = "; ".join(f"the week of {w['week']}: {w['unanswered']} of {w['sent']} claims sent got no answer (${w['cents'] / 100:,.2f}, "
                      + ", ".join(f"{g} {k}" for g, k in w["payers"]) + ")" for w in stand[:5]) + ("; and more" if n > 5 else "")
    usual = got.get("usual_share")
    return [{"key": "unanswered_weeks", "ok": False, "n": n, "weeks": stand, "usual_share": usual,
             "title": f"{n} {'week' if n == 1 else 'weeks'} of claims sent went mostly unanswered",
             "detail": (words[:1].upper() + words[1:] + "."
                        + (f" In a usual week {usual:.0%} of the claims sent get no answer." if usual is not None else "")
                        + " A batch that never reached the payers looks like this."),
             "who": "Billing lead: open the clearinghouse's acceptance report for those weeks, and send again the claims the "
                    "payers never received."}]


# why a never-answered claim is counted, not listed (detect.UNSEEN_REASONS), in the words the pages use
UNSEEN_WORDS = {
    "no_ema_reports": "no EMA report is in the store yet, so nothing can show the payer's answer",
    "payer_remittances_stop": "the payer's remittances stop before the claim was due, and EMA's reports do not show its answer",
    "production_stale": ("the answer was due after EMA's newest Production report, which is more than 14 days old, so nothing can show "
                         "whether the payer answered"),
    "payer_quiet": ("the payer has posted nothing in EMA in the 30 days before the newest Production report, so EMA cannot show "
                    "whether it answered"),
    "ambiguous": "EMA holds several claims with the same date, code and charge, and nothing says which is this one",
    "before_ema_reports": "the service is older than every EMA report in the store",
    "second_payer_not_matched": "the claim went to the visit's second payer, and EMA files the visit under its first payer",
    "voided_in_ema": "EMA shows the patient's charge for that day and code voided",
    "ema_claim_not_found": "no claim in EMA's reports matches it",
    "surgery_center": "it is the surgery center's own claim: its remittances go to another payee, and EMA shows no answer yet",
}
NO_ERA_LINES = 10          # the payers whose claims get no ERA named one by one on the Data tab; the rest share one line


def _d(day: str | None) -> str:
    """A day as the pages write it (Mar 2, 2026: DESIGN 2.2's one format, as the item's story writes it); one no calendar
    has, as it was written."""
    from .detect import real_day
    if not day:
        return ""
    if not real_day(day):
        return str(day)
    d = date.fromisoformat(str(day)[:10])
    return f"{d:%b} {d.day}, {d.year}"


def unseen_summary(conn: sqlite3.Connection, serverless: bool | None = None) -> dict | None:
    """The claims the 837s show sent that no 835 and no EMA report can show an answer to (detect.UNSEEN_KEY), for the pages:
    {'n', 'cents', 'billed_cents', 'reasons': [{reason, words, n, cents}] (most dollars first), 'groups': [{payer, n, cents}],
    'ema_reports_from', 'export' (the reports that would let the bridges run on the claims older than EMA's reports, or
    None), 'host_note' (on a host that reads only EMA's A/R, why the count is larger), 'at'}. None when nothing is counted.
    Reads only the meta, so the dashboard's copy shows it too."""
    from .detect import UNSEEN_KEY, real_day
    u = _meta(conn, UNSEEN_KEY) or {}
    if not isinstance(u, dict) or not u.get("n"):
        return None

    def dollars(v: dict) -> int:
        # the count an analysis before this release left (by group {n, billed_cents}, not yet valued) gives billed dollars
        # until the next analysis values it: every payer's line has its dollars, and they add up to the total (gapfix
        # review r2-7)
        return int(v.get("cents", v.get("billed_cents")) or 0)
    reasons = sorted(((k, v) for k, v in (u.get("by_reason") or {}).items() if isinstance(v, dict)),
                     key=lambda kv: (-dollars(kv[1]), kv[0]))
    groups = sorted(((k, v) for k, v in (u.get("by_group") or {}).items() if isinstance(v, dict)),
                    key=lambda kv: (-dollars(kv[1]), kv[0]))
    frm = u.get("ema_reports_from")
    old = [r for r in u.get("claims") or [] if isinstance(r, (list, tuple)) and len(r) > 5 and r[2] == "before_ema_reports" and r[5]]
    export = None
    if old and frm:
        first = min(str(r[5])[:10] for r in old)
        years = sorted({str(r[5])[:4] for r in old})
        last = (date.fromisoformat(frm[:10]) - timedelta(days=1)).isoformat() if real_day(frm) else frm
        export = (f"EMA's Production report for services from {_d(first)} to {_d(last)}, and the A/R report for service "
                  f"{'year' if len(years) == 1 else 'years'} {' and '.join(years) if len(years) <= 2 else ', '.join(years[:-1]) + ' and ' + years[-1]}")
    if serverless is None:
        from .runtime import serverless as _sl
        serverless = _sl()
    note = ("This site reads only EMA's A/R report, not Production, so it cannot see the answers Production holds for these "
            "claims: the count is larger here than on the server site, which reads both.") if serverless else None
    # the claims themselves, when the analysis that made the count kept them (every analysis since this release does)
    listed = isinstance(u.get("claims"), list)
    return {"n": int(u.get("n") or 0), "cents": dollars(u), "billed_cents": int(u.get("billed_cents") or 0),
            "reasons": [{"reason": k, "words": UNSEEN_WORDS.get(k, k), "n": int(v.get("n") or 0), "cents": dollars(v)}
                        for k, v in reasons],
            "groups": [{"payer": k, "n": int(v.get("n") or 0), "cents": dollars(v)} for k, v in groups],
            "ema_reports_from": frm, "export": export, "host_note": note, "at": u.get("at"), "listed": listed,
            "list_note": None if listed else ("The next analysis lists these claims one by one, with why each is not listed: "
                                              "this count was made before the site kept the list.")}


def _unseen_837(conn: sqlite3.Connection) -> list[dict]:
    """The never-answered claims no source can show the answer to, in dollars, by reason and payer (blindness is loud: the
    owner's rule 3), with the export that would let the bridges run on the ones older than EMA's reports."""
    u = unseen_summary(conn)
    if not u:
        return []
    n, cents = u["n"], u["cents"]
    why = "; ".join(f"{r['n']:,} ({_usd_words(r['cents'])}): {r['words']}" for r in u["reasons"][:6])
    top = ", ".join(f"{g['payer']} {g['n']:,} ({_usd_words(g['cents'])})" for g in u["groups"][:5]) + \
        (f", and {len(u['groups']) - 5} more payers" if len(u["groups"]) > 5 else "")
    who = ("Practice administrator: export " + u["export"] + " and put them where the server reads EMA's reports; the next run "
           "checks these claims against them. Billing lead: check the rest on each payer's portal, most dollars first (the Data "
           "tab lists them).") if u["export"] else ("Billing lead: check these claims on each payer's portal, most dollars first "
                                                     "(the Data tab lists them).")
    return [{"key": "unseen_837", "ok": False, "n": n, "cents": cents, "reasons": u["reasons"], "groups": u["groups"][:10],
             "export": u["export"], "host_note": u["host_note"],
             "title": f"{n:,} {'claim' if n == 1 else 'claims'} sent that no source can show an answer to ({_usd_words(cents)})",
             "detail": (f"No 835 answers {'it' if n == 1 else 'them'} and EMA's reports show no answer either, so "
                        f"{'it is' if n == 1 else 'they are'} counted here, not listed."
                        + (f" Why: {why}." if why else "") + f" By payer: {top}."
                        + (f" {u['host_note']}" if u["host_note"] else "") + (f" {u['list_note']}" if u.get("list_note") else "")),
             "who": who}]


def _usd_words(cents: int) -> str:
    return f"${int(cents or 0) / 100:,.2f}"


def _feeds_837(conn: sqlite3.Connection) -> list[dict]:
    """What the 837 claim files show that the other feeds do not, as the last analysis saved it (detect.NO_ERA_META and
    detect.SEND_WEEKS_META, which the dashboard's copy carries): a payer whose claims never get an ERA, so that only EMA's
    postings can show its answers; weeks one feed shows claims sent and the other none (trace finding T-N13); the send
    weeks whose claims went mostly unanswered (a lost batch); and the claims sent that are not due yet (waiting)."""
    from .detect import NO_ERA_META, SEND_WEEKS_META
    out: list[dict] = _unanswered_weeks_item(conn) + _waiting_837(conn) + _unseen_837(conn)
    payers = [p for p in _meta(conn, NO_ERA_META) or [] if isinstance(p, dict) and p.get("payer") and p.get("claims")]
    for p in payers[:NO_ERA_LINES]:
        n, cents = int(p.get("claims") or 0), int(p.get("billed_cents") or 0)
        listed, ema_ans, blind = int(p.get("listed") or 0), int(p.get("answered_in_ema") or 0), int(p.get("unchecked") or 0)
        parts = []
        if ema_ans:
            parts.append(f"{ema_ans} of those due EMA shows answered ({_usd_words(p.get('answered_in_ema_cents'))} billed)")
        if listed:
            parts.append(f"{listed} EMA shows no answer to {'is' if listed == 1 else 'are'} listed as never answered "
                         f"({_usd_words(p.get('listed_cents'))})")
        if blind:
            parts.append(f"{blind} no source can show an answer to {'is' if blind == 1 else 'are'} not listed "
                         f"({_usd_words(p.get('unchecked_cents'))})")
        out.append({"key": "no_era_837", "ok": False, "payer": p["payer"], "payer_id": p.get("payer_id"), "n": n, "cents": cents,
                    "listed": listed, "answered_in_ema": ema_ans, "unchecked": blind,
                    "title": f"No ERA comes for claims sent to {p['payer']}",
                    "detail": (f"{n} {'claim' if n == 1 else 'claims'} sent since {_d(p.get('since'))} (${cents / 100:,.2f} billed), and no 835 "
                               f"for any of them: only EMA's postings can show whether {p['payer']} answered."
                               + (" " + "; ".join(parts) + "." if parts else "")),
                    "who": f"Billing lead: ask {p['payer']} (or TriZetto) about ERA enrollment, and keep posting its payments in EMA. "
                           "Check the claims not listed on its portal."})
    rest = payers[NO_ERA_LINES:]
    if rest:
        # no silent cap: the payers past the first ones share one line, with their claims and dollars
        k = sum(int(p.get("claims") or 0) for p in rest)
        c = sum(int(p.get("billed_cents") or 0) for p in rest)
        b, bc = sum(int(p.get("unchecked") or 0) for p in rest), sum(int(p.get("unchecked_cents") or 0) for p in rest)
        out.append({"key": "no_era_837_more", "ok": False, "n": k, "cents": c, "payers": len(rest), "unchecked": b,
                    "unchecked_cents": bc,
                    "title": f"{len(rest)} more payers send no ERA: {k:,} {'claim' if k == 1 else 'claims'}, {_usd_words(c)} billed",
                    "detail": (", ".join(f"{p['payer']} ({int(p.get('claims') or 0)}, {_usd_words(p.get('billed_cents'))})" for p in rest[:15])
                               + (", and more" if len(rest) > 15 else "") + "."
                               + (f" {b:,} of their claims ({_usd_words(bc)}) no source can show an answer to are not listed." if b else "")),
                    "who": "Billing lead: ask each payer (or TriZetto) about ERA enrollment, and keep posting their payments in EMA."})
    weeks = _meta(conn, SEND_WEEKS_META) or {}
    a = [w for w in weeks.get("ema_no_837") or [] if isinstance(w, dict) and w.get("week")] if isinstance(weeks, dict) else []
    b = [w for w in weeks.get("no_ema_837") or [] if isinstance(w, dict) and w.get("week")] if isinstance(weeks, dict) else []
    if a or b:
        def wk(ws: list[dict], what: str) -> str:
            return "; ".join(f"the week of {w['week']} ({int(w.get('claims') or 0)} {what})" for w in ws[:6]) + ("; and more" if len(ws) > 6 else "")
        said = []
        if a:
            said.append(f"EMA shows claims sent and no 837 file is on file in {wk(a, 'claims in EMA')}")
        if b:
            said.append(f"the 837 files show claims sent and EMA's claim exports show none in {wk(b, 'claims in the 837s')}")
        n = len(a) + len(b)
        out.append({"key": "send_weeks", "ok": False, "n": n, "ema_no_837": a, "no_ema_837": b,
                    "title": f"{n} {'week' if n == 1 else 'weeks'} of claims sent are in one feed and not the other",
                    "detail": ("; ".join(said)[:1].upper() + "; ".join(said)[1:] + ". A claim sent in a week with no 837 on file cannot be "
                               "dated by it, and a week EMA does not show cannot be checked against EMA."),
                    "who": "Billing lead: put the 837 claim files for those weeks in the Dropbox folder. Practice administrator: pull "
                           "Claim & Claim Status again for the weeks EMA's exports miss."})
    return out


# Why a part a payer took back is on no item (detect.Detector._taken_in_part_items' reasons), in the Data tab's words
TAKEN_IN_PART_WHY = {
    "still_paid": "what is left is what the payer usually allows (most recover a double payment)",
    "no_price": "nothing on file says what the payer usually allows",
    "share_paid": "a second insurer's share of the service is paid all the same, or that insurer answered it again",
    "share_unknown": "a second insurer's share, and no answer of the first insurer is on file to say how much it owes",
    "second_payer": "what a Medicaid plan had paid beside another insurer",
    "other_item": "another item of the service on the work list carries it",
    "voided": "the practice voided the charge",
    "not_pursued": "a visit after surgery, G2211, or no date of service",
}


def _taken_in_part_why(why: Any) -> str:
    """The reasons of the parts taken back that no item lists, each with its dollars, the largest first. Nothing for a count an
    older build saved, which has none."""
    why = why if isinstance(why, dict) else {}
    got = sorted(((int(v[1]), str(k)) for k, v in why.items() if isinstance(v, (list, tuple)) and len(v) > 1), reverse=True)
    return "".join(f"{'; ' if i else ': '}${cents / 100:,.2f}, {TAKEN_IN_PART_WHY.get(k, k)}" for i, (cents, k) in enumerate(got))


def data_health(conn: sqlite3.Connection, newest: str | None, today: str, feed: str | None = None) -> list[dict]:
    """What in the data is hiding money, most urgent first. Each item says what to do and who does it. The feed check goes
    by the day the remittances reach for most payers (`feed`, else feed_day's), not the newest payment: one stray newer
    file, or the newest week put in after weeks that are missing, does not make the payments current."""
    from . import missing_remits
    items = []
    reach = (feed or feed_day(conn, today) or newest or "")[:10]
    if reach:
        age = (date.fromisoformat(today) - date.fromisoformat(reach)).days
        got = None
        try:
            got = conn.execute("SELECT MAX(ingested_at) FROM files WHERE kind IN ('835','remit','rmt')").fetchone()[0]
        except sqlite3.Error:
            pass
        # the day the last file came where the practice is (a file read at 8:30 PM Eastern came that day), as today is
        from .runtime import practice_date
        got = practice_date(str(got)) if got else None
        recent = bool(got) and (date.fromisoformat(today) - date.fromisoformat(got)).days <= 10
        later = (newest or "")[:10] > reach         # newer payments are in, from a few payers or after weeks that are missing
        # weeks with no remittance from any payer, then newer ones (misuse check CH-6): named, with what to do. Only the hole
        # this day stops at (it starts the day after it)
        gap = feed_hole(conn, today) if age > 10 else None
        if gap and gap["from"] != (date.fromisoformat(reach) + timedelta(days=1)).isoformat():
            gap = None
        from .detect import gap_words
        items.append({"key": "feed", "ok": age <= 10, "days": age, "newest": (newest or reach)[:10], "feed": reach,
                      "last_file": (got or "")[:10] or None, "gap": gap,
                      "title": "Payments are current" if age <= 10 else gap_words(gap) if gap else (
                          f"The remittances reach {reach} for most payers ({age} days ago)" if later else f"No payment newer than {reach} ({age} days ago)"),
                      "detail": "" if age <= 10 else (
                          "Nobody here can see what the payers paid in those weeks, so items paid then may still show as open." if gap else
                          "Newer payments are in for only a few payers, or after weeks of files that are missing, so items worked and paid "
                          "since then may still show as open." if later else
                          "Payments after that date are not in the site, so items worked and paid since then still show as open."
                          + (f" Files did arrive on {got[:10]}, but none holds a later payment." if recent else "")),
                      "who": ("Billing lead: get the files of those weeks from TriZetto and put them in the Dropbox folder. "
                              + missing_remits.OLD_FILES if gap else
                              "Billing lead, with TriZetto: ask whether newer remittances exist and why they are not in the downloads." if recent
                              else "Billing lead: put the latest TriZetto downloads in the Dropbox folder.")})
    # One payer's remittances stopped while the feed goes on (misuse check CH-8): the claims sent to it and due since its last
    # remittance, and that EMA's Production report does not show unanswered on the day the answer was due, are not listed as
    # never answered, since nothing on file says whether it answered them. The analysis saves
    # them (detect.PAYERS_BEHIND_META), most dollars first; a payer is named once its last remittance is more than
    # PAYER_QUIET_DAYS behind the day the feed reaches (before that it is between two files).
    from .detect import PAYER_QUIET_DAYS, PAYERS_BEHIND_META

    def quiet(p: dict) -> bool:
        try:
            return (date.fromisoformat(reach) - date.fromisoformat(str(p["since"])[:10])).days > PAYER_QUIET_DAYS
        except ValueError:
            return True             # a date no calendar has: named, so that a person looks
    behind = [p for p in _meta(conn, PAYERS_BEHIND_META) or [] if isinstance(p, dict) and p.get("payer") and p.get("since") and quiet(p)]
    if behind:
        def held(p: dict) -> str:
            k, c = int(p.get("claims") or 0), int(p.get("billed_cents") or 0)
            return (f"{k} {'claim' if k == 1 else 'claims'} sent to {p['payer']} and due since then (${c / 100:,.2f} billed) "
                    f"{'is' if k == 1 else 'are'} not listed as never answered (the Data tab lists "
                    f"{'it' if k == 1 else 'them'} with the claims no source can show an answer to)")
        n, cents = sum(int(p.get("claims") or 0) for p in behind), sum(int(p.get("billed_cents") or 0) for p in behind)
        one = behind[0]
        items.append({"key": "payer_stopped", "ok": False, "n": n, "cents": cents, "payers": behind[:20],
                      "title": (f"No remittance from {one['payer']} since {_d(one['since'])}" if len(behind) == 1 else
                                f"No recent remittance from {len(behind)} payers: "
                                + ", ".join(f"{p['payer']} (since {_d(p['since'])})" for p in behind[:3]) + (", and more" if len(behind) > 3 else "")),
                      "detail": (f"{held(one)}: nothing on file says whether {one['payer']} answered {'it' if n == 1 else 'them'}."
                                 if len(behind) == 1 else
                                 "; ".join(f"{p['payer']}, no remittance since {_d(p['since'])}: {held(p)}" for p in behind[:5])
                                 + ("; and more" if len(behind) > 5 else "") + ". Nothing on file says whether those payers answered them."),
                      "who": "Billing lead, with TriZetto: ask why the payer's remittances stopped (its ERA enrollment, or files missing from the "
                             "downloads) and put any missing files in the Dropbox folder. Until they are in, check those claims on the payer's portal."})
    items += _feeds_837(conn)
    items += trizetto_health(conn, today)
    # versions of one remittance that differ (remitwatch.store.mark_superseded): no rule can say which stands, so both are
    # counted until a person checks
    from .store import DIFFER_META
    found = [v for v in _meta(conn, DIFFER_META) or [] if isinstance(v, dict)]

    def listed(vs: list[dict]) -> str:
        return "; ".join(f"{v.get('payer') or 'a payer'}, trace {v.get('trace')}, paid {_d(v.get('payment_date'))}: versions of "
                         + " and ".join(f"${c / 100:,.2f}" for c in v.get("payments_cents") or []) for v in vs[:3]) + ("; and more." if len(vs) > 3 else ".")
    versions = [v for v in found if v.get("kind") != "lost"]
    if versions:
        n = len(versions)
        claims = sum(int(v.get("claims_on_both") or 0) for v in versions)
        twice = sum(int(v.get("cents_counted_twice") or 0) for v in versions)
        items.append({"key": "remit_versions", "ok": False, "n": n, "claims": claims, "cents": twice,
                      "title": "Two versions of one remittance differ" + (f" ({n} remittances)" if n > 1 else ""),
                      "detail": (f"Both versions are counted, so {claims} {'claim that is' if claims == 1 else 'claims that are'} on both "
                                 f"{'counts' if claims == 1 else 'count'} twice (${twice / 100:,.2f}). {listed(versions)}"),
                      "who": "Billing lead: look the payment up on the payer's portal, or ask TriZetto, which version stands, and tell "
                             "whoever looks after RemitWatch which file is wrong."})
    lost = [v for v in found if v.get("kind") == "lost"]
    if lost:
        n = len(lost)
        claims = sum(int(v.get("claims_not_counted") or 0) for v in lost)
        cents = sum(int(v.get("cents_not_counted") or 0) for v in lost)
        items.append({"key": "remit_copy_lost", "ok": False, "n": n, "claims": claims, "cents": cents,
                      "title": "A broken copy of a remittance holds claims the complete one does not" + (f" ({n} remittances)" if n > 1 else ""),
                      "detail": (f"RemitWatch counts the complete version and leaves out the copy that is cut short or does not add up, "
                                 f"so {claims} {'claim' if claims == 1 else 'claims'} only on that copy {'is' if claims == 1 else 'are'} not "
                                 f"counted (${cents / 100:,.2f} paid). {listed(lost)}"),
                      "who": "Billing lead: look the remittance up on the payer's portal, or ask TriZetto in writing for a whole copy that does "
                             "not go to ModMed, and check those claims before anyone chases them."})
    # A payer took back a payment no remittance on file shows: a reversal (trace finding T-I5), or a recoupment withheld from
    # a later check naming the claim (money-1). For a service after the payer's first remittance on file, the remittance that
    # paid it is missing. The analysis saves the counts (detect.REVERSALS_NOT_ON_FILE_META)
    from .detect import REVERSALS_NOT_ON_FILE_META
    rev = _meta(conn, REVERSALS_NOT_ON_FILE_META) or {}
    if isinstance(rev, dict) and int(rev.get("claims") or 0) > 0:
        n, cents = int(rev.get("claims") or 0), int(rev.get("cents") or 0)
        old_n, old_cents = int(rev.get("older_claims") or 0), int(rev.get("older_cents") or 0)
        rc_n, rc_cents = int(rev.get("recouped_claims") or 0), int(rev.get("recouped_cents") or 0)
        items.append({"key": "reversal_not_on_file", "ok": False, "claims": n, "cents": cents, "lines": int(rev.get("lines") or 0),
                      "entries": int(rev.get("entries") or 0), "recouped_claims": rc_n, "recouped_cents": rc_cents,
                      "older_claims": old_n, "older_cents": old_cents,
                      "title": (f"A payer took back a payment that no remittance on file shows (${cents / 100:,.2f})" if n == 1 else
                                f"Payers took back payments on {n} claims that no remittance on file shows (${cents / 100:,.2f})"),
                      "detail": ("The remittance that paid " + ("that claim" if n == 1 else "those claims") + " is missing: nothing on file "
                                 "shows the payment, so it is not counted, and the takeback takes nothing from the payments that are."
                                 + ((f" {'The claim was' if n == 1 else f'{rc_n} of the claims were'} taken back by a recoupment the payer "
                                     f"withheld from a later check (${rc_cents / 100:,.2f}); one of $500 or more is also on the work list, "
                                     "to match to the payer's letter.") if rc_n else "")
                                 + (f" {old_n} more {'claim takes back a payment' if old_n == 1 else 'claims take back payments'} made before "
                                    f"the remittances on file begin (${old_cents / 100:,.2f}): that is expected." if old_n else "")),
                      "who": "Billing lead: get the remittances that paid those claims from TriZetto (the payer's portal shows each payment) and "
                             "put them in the Dropbox folder. " + missing_remits.OLD_FILES})
    # A recoupment with no listing of its own (a WO under $500, an FB or a J1 naming the claim) took part of a payment and
    # left the rest standing. One that left the service short of the payer's usual amount is on the work list (the owner's
    # decision of 23 Dec 2026); every other dollar of them is here, with the reason (detect.TAKEN_IN_PART_META)
    from .detect import TAKEN_IN_PART_META
    part = _meta(conn, TAKEN_IN_PART_META) or {}
    if isinstance(part, dict) and int(part.get("cents") or 0) > 0:
        n, cents, pays = int(part.get("claims") or 0), int(part.get("cents") or 0), int(part.get("payments") or 0)
        items.append({"key": "taken_in_part", "ok": False, "claims": n, "payments": pays, "cents": cents,
                      "title": (f"A payer took back part of a payment and no item lists it (${cents / 100:,.2f})" if pays == 1 else
                                f"Payers took back part of {pays} payments on {n} {'claim' if n == 1 else 'claims'} and no item lists it "
                                f"(${cents / 100:,.2f})"),
                      "detail": ("A recoupment naming the claim (an overpayment under $500, a balance carried forward, or Medicare's "
                                 "withholding) took part of the payment and left the rest paid. A service it took in full, or left "
                                 "under what the payer usually allows (for a second insurer: under the share the first one left), is on the "
                                 "work list; this is not"
                                 + _taken_in_part_why(part.get("why")) + "."),
                      "who": "Billing lead: match each recoupment to the payer's letter, and dispute it if the first payment was right."})
    # A payment below the payer's own rate found after our target date for it had passed: the analysis makes no item (trace
    # finding T-N4) and counts its dollars instead (detect.RATE_PAST_DUE_META), the part still inside the payer's own last day
    # apart, until the owner says whether those are listed
    from .detect import RATE_PAST_DUE_META
    late = _meta(conn, RATE_PAST_DUE_META) or {}
    if isinstance(late, dict) and int(late.get("items") or 0) > 0:
        n, cents = int(late.get("items") or 0), int(late.get("cents") or 0)
        open_n, open_cents = int(late.get("open_items") or 0), int(late.get("open_cents") or 0)
        # the words count payments, not items: a clinician's rate gap or a second rate stands for many claims (a count an
        # older build saved has items only, one payment each)
        pays = int(late.get("payments") or 0) or n
        open_pays = int(late.get("open_payments") or 0) or open_n
        by = [r for r in late.get("by") or [] if isinstance(r, dict)]
        top = "; ".join(f"{SHORT_LABELS.get(r.get('signal') or '', r.get('signal') or '')} at {r.get('payer_group') or 'an unnamed payer'}: "
                        f"{int(r.get('payments') or r.get('items') or 0):,} (${int(r.get('cents') or 0) / 100:,.2f})" for r in by[:3])
        them = "it" if pays == 1 else "them"
        most = f" Most dollars: {top}." if top else ""
        if not open_n:
            # nothing of it can still be raised: shown with its dollars, so no dollar is out of sight, but no one's work
            items.append({"key": "rate_past_due", "ok": True, "n": n, "payments": pays, "cents": cents, "open_items": 0,
                          "open_cents": 0, "by": by[:20],
                          "title": (("A payment" if pays == 1 else f"{pays:,} payments") + " below the payer's own rate "
                                    + ("was" if pays == 1 else "were") + " found only after every window to ask had closed "
                                    f"(${cents / 100:,.2f})"),
                          "detail": (f"RemitWatch found {them} only after the payer's own last day to ask, so it made no item and "
                                     f"nothing can be raised. {'It is' if pays == 1 else 'They are'} counted here so the dollars "
                                     f"stay in sight.{most}"),
                          "who": "Nobody: nothing of it can still be raised."})
        else:
            if open_pays >= pays:
                window = f"{'It is' if pays == 1 else 'All of them are'} still inside the payer's own last day to ask."
            else:
                window = (f"{open_pays:,} {'is' if open_pays == 1 else 'are'} still inside the payer's own last day to ask "
                          f"(${open_cents / 100:,.2f}); the rest {'is' if pays - open_pays == 1 else 'are'} past every window.")
            items.append({"key": "rate_past_due", "ok": False, "n": n, "payments": pays, "cents": cents, "open_items": open_n,
                          "open_cents": open_cents, "by": by[:20],
                          "title": (("A payment" if pays == 1 else f"{pays:,} payments") + " below the payer's own rate "
                                    + ("was" if pays == 1 else "were") + " found after our target date and "
                                    + ("is" if pays == 1 else "are") + f" on no list (${cents / 100:,.2f})"),
                          "detail": (f"RemitWatch found {them} only after the day it aims to ask the payer by, so it made no "
                                     f"item. {window}{most}"),
                          "who": ("Owner: decide whether RemitWatch should list these while the payer's own window is still "
                                  "open. Until then they are counted here and not listed.")})
    info = _meta(conn, "activity:info") or {}
    gaps = info.get("gaps") or []
    if gaps:
        weeks = sum(int(g.get("weeks") or 0) for g in gaps)
        short: dict[str, int] = {}          # a payer's gaps share the months they leave short, so take each payer's largest
        for g in gaps:
            key = g.get("payer_id") or g.get("payer") or ""
            short[key] = max(short.get(key, 0), int(g.get("missing") or 0))
        missing = sum(short.values())
        items.append({"key": "missing_weeks", "ok": False, "n": len(gaps), "weeks": weeks, "payers": len(short), "claims": missing,
                      "title": f"{weeks} {'week' if weeks == 1 else 'weeks'} of remittances look missing from {len(short)} {'payer' if len(short) == 1 else 'payers'}",
                      "detail": f"About {missing:,} claims those weeks would have paid are not in the site.",
                      "who": "Billing lead: get the files of those weeks from TriZetto and put them in the Dropbox folder. " + missing_remits.OLD_FILES})
    items += missing_remits.data_health(conn)       # a payer that goes on paying while part of its remittances stopped arriving
    ema = _meta(conn, "ema:coverage") or {}
    thin = [w for w in ema.get("weeks") or [] if w.get("claims", 0) >= ema.get("min_claims", 30) and w.get("in_ema", 0) < ema.get("share", 0.8) * w["claims"]]
    if thin:
        items.append({"key": "ema_gaps", "ok": False, "n": len(thin), "weeks": [w["week"] for w in thin],
                      "title": f"EMA charge exports miss {len(thin)} {'week' if len(thin) == 1 else 'weeks'} of visits",
                      "detail": "What was billed cannot be checked against what was paid for those visits.",
                      "who": "Practice administrator: pull Encounter & Charge Lines again for those dates of service."})
    r = conn.execute(f"""SELECT COUNT(*), COALESCE(SUM(shortfall_cents),0), SUM(actionable='correct_and_resubmit') FROM findings
                         WHERE status IN ({','.join('?' * len(TODO))}) AND COALESCE(stale,0)=0 AND appeal_deadline >= ? AND deadline_basis LIKE '%not confirmed%'
                           AND category IN ('denial','bundling','downcoding','underpayment'){_billers()}""", TODO + (today,)).fetchone()
    if r[0]:
        items.append({"key": "deadlines", "ok": False, "n": r[0], "cents": r[1], "fixes": r[2] or 0,
                      "title": f"{r[0]:,} open items rest on a filing window not yet confirmed",
                      "detail": "The date shown is a default for that payer type, or the appeal window where a corrected claim's limit is "
                                "set by the payer agreement (often 90 days from the date of service, so it can be earlier).",
                      "who": "Practice administrator: check the windows in the payer agreements, Anthem and UnitedHealthcare first."})
    # a claim no payer answered has no remittance line, so no ERA row in EMA can ever describe it: left out of both counts.
    # EMA's side is known from its ERA export (ema_handling) or from Production's postings on the item's own line
    # (ema_outcome, when the line was found)
    fcols = {r[1] for r in conn.execute("PRAGMA table_info(findings)")}
    known = ("(ema_handling IS NOT NULL OR (ema_outcome IS NOT NULL AND ema_outcome NOT IN ('not_found','not_covered','shared_line')))"
             if "ema_outcome" in fcols else "ema_handling IS NOT NULL")
    h = conn.execute(f"""SELECT COUNT(*), SUM({known}) FROM findings WHERE status IN ({','.join('?' * len(TODO))})
                         AND COALESCE(stale,0)=0 AND appeal_deadline >= ? AND category IN ('denial','bundling','downcoding','underpayment')
                         AND signal NOT IN ('NO_ANSWER','REJECTED_PRE_PAYER','NOT_SENT','EMA_DENIED')""",
                     TODO + (today,)).fetchone()
    if h[0]:
        share = (h[1] or 0) / h[0]
        if share < 0.5:
            items.append({"key": "ema_handling", "ok": False, "share": round(share, 3),
                          "title": f"EMA's side is known for {share:.0%} of the open work",
                          "detail": "For the rest the site cannot tell whether a biller already wrote it off, moved it to the patient or resent it.",
                          "who": "Practice administrator: export ERA & Payment Line Adjustments every week (and once from November 2024)."})
    try:        # the self-check first (what the app cannot see, safe mode, red checks), then the store's size and memory
        from . import archive, selfcheck
        items = selfcheck.data_health(conn, today) + items + archive.data_health(conn)
    except (sqlite3.Error, ImportError, KeyError, TypeError, ValueError) as exc:
        from . import runlog
        runlog.caught(exc, "data_health:selfcheck", level="warning")
    items += ema_health(conn, today)
    return items


def ema_health(conn: sqlite3.Connection, today: str) -> list[dict]:
    """EMA's report items for the list (remitwatch.ema_checks.data_health: the reports on file and how old, held reports,
    missing columns, the map, payments with no remittance, credits, unknown status words), once a report has reached the
    site (its catalog, which the dashboard's copy holds too, so both hosts list the same items). On the copy they come
    from what the run stored; nothing is created or written here."""
    if "ema_report_files" not in _tables(conn):
        return []
    try:
        if not conn.execute("SELECT 1 FROM ema_report_files LIMIT 1").fetchone():
            return []
        from . import ema_checks as ec
        return ec.data_health(conn, today=today)
    except (sqlite3.Error, ImportError, KeyError, TypeError, ValueError):
        return []


MONEY_CATEGORIES = ("denial", "bundling", "downcoding", "underpayment")


def batches(conn: sqlite3.Connection, today: str, limit: int = 200, live: tuple | None = None) -> list[dict]:
    """Work still to do inside its window, as batches: one kind of work for one payer, so one person can clear a pile
    of the same thing in one sitting (one portal, one kind of letter). Each batch carries its first deadline, what
    closes within 7 and 14 days, how many of its items someone has started, how many are already sent (those have left
    the pile), and its commonest code. The billers' work only (_billers): never the owner's contract questions. An item
    that stands for many claims would count its claims in window, by their own dates. `live`: the items in Work now alone
    (_in_live), and how many a person already sent."""
    now, its = _in_live(live, "status='appealed' OR ")
    d7 = (date.fromisoformat(today) + timedelta(days=7)).isoformat()
    d14 = (date.fromisoformat(today) + timedelta(days=14)).isoformat()
    wins = claim_windows(conn, OPEN, today)
    out: dict[tuple, dict] = {}
    for fid, sig, act, carc, status, dl, cents, payer, claim, code, rl, lk in conn.execute(
            f"""SELECT finding_id, signal, actionable, carc, status, appeal_deadline, COALESCE(shortfall_cents,0), COALESCE(payer_group,'Unknown'),
                       COALESCE(claim_key, patient_control_number), procedure_code, {_rule_col(conn)}, {_late_col(conn)}
                FROM findings WHERE status IN ({','.join('?' * len(OPEN))}) AND COALESCE(stale,0)=0 AND appeal_deadline >= ?
                  AND category IN ({','.join('?' * len(MONEY_CATEGORIES))}){_not_skin(conn)}{_billers()}{now}""",
            OPEN + (today,) + MONEY_CATEGORIES + its):
        kind = work_type(sig, act, carc, rl, lk)
        b = out.setdefault((kind, payer), {"kind": kind, "payer_group": payer, "n": 0, "cents": 0, "claims": set(), "pattern_claims": 0,
                                           "first_deadline": None, "due7_n": 0, "due14_n": 0, "started_n": 0, "sent_n": 0, "codes": {}})
        if status == "appealed":
            b["sent_n"] += 1
            continue
        if fid in wins:
            mine = [(d, c, n) for d, c, n in wins[fid] if d and d >= today]
            if not mine:
                continue
            cents, first = sum(c for _d, c, _n in mine), min(d for d, _c, _n in mine)
            b["pattern_claims"] += sum(n for _d, _c, n in mine)
        else:
            first = dl
            if claim:
                b["claims"].add(claim)
        b["n"] += 1
        b["cents"] += cents
        b["first_deadline"] = min(b["first_deadline"] or first, first)
        b["due7_n"] += first < d7
        b["due14_n"] += first < d14
        b["started_n"] += status == "in_progress"
        if code:
            b["codes"][code] = b["codes"].get(code, 0) + cents
    rows = []
    for b in out.values():
        if not b["n"]:
            continue
        top = max(b["codes"].items(), key=lambda kv: kv[1])[0] if b["codes"] else None
        rows.append(dict({k: v for k, v in b.items() if k not in ("claims", "codes", "pattern_claims")},
                         claims=len(b["claims"]) + b["pattern_claims"], top_code=top))
    rows.sort(key=lambda r: -r["cents"])
    return rows[:limit]


DECIDE_ACTIONS = ("review", ASKED_ACTION)       # what an item a person decides or asks about first carries as its action


def to_decide(conn: sqlite3.Connection, newest: str | None, days: int = 120, today: str | None = None, live: tuple | None = None) -> dict:
    """Items with no filing date because a person has to decide what they are (a code the payer changed, a service
    called not covered, a duplicate, a payer's takeback): those paid in the last `days` days to today, where the practice
    is (not to the newest payment: a feed that stopped must not freeze the count), by kind and payer. `live`: the items in
    Work now alone (_in_live)."""
    if not newest:
        return {"n": 0, "cents": 0, "groups": []}
    now, its = _in_live(live)
    since = (date.fromisoformat(today or utc_today()) - timedelta(days=days)).isoformat()
    groups = _rows(conn, f"""SELECT signal, COALESCE(payer_group,'Unknown') payer_group, COUNT(*) n, COALESCE(SUM(shortfall_cents),0) cents,
                                    MAX(payment_date) last_paid
                             FROM findings WHERE status IN ({','.join('?' * len(TODO))}) AND COALESCE(stale,0)=0 AND appeal_deadline IS NULL
                               AND actionable IN {DECIDE_ACTIONS} AND category IN ({','.join('?' * len(MONEY_CATEGORIES))}) AND payment_date >= ?{_not_skin(conn)}{_billers()}{now}
                             GROUP BY 1,2 ORDER BY cents DESC""", TODO + MONEY_CATEGORIES + (since,) + its)
    return {"n": sum(g["n"] for g in groups), "cents": sum(g["cents"] for g in groups), "since": since, "days": days, "groups": groups[:30]}


def missed(conn: sqlite3.Connection, today: str, days: int = 30) -> dict:
    """Open items whose filing window closed in the last `days` days without anyone working them: the billers' work only
    (_billers; what the owner's work lost is on the owner's own line in Results). An item that stands for many claims
    would count when one of its claims closed then, with those claims' cents. An item the rules closed before its own
    last day (states C60) closed on the day the scoreboard dates its loss (results.closed_days): the same week on every
    page, never weeks after the scoreboard counted it lost."""
    from .results import closed_days
    from .states import last_day
    since = (date.fromisoformat(today) - timedelta(days=days)).isoformat()
    wins = claim_windows(conn, ("open",), today)
    closed = closed_days(conn)
    n = cents = 0
    legal = _last_day_cols(conn)
    for fid, dl0, lg, cl, c in conn.execute(f"""SELECT finding_id, appeal_deadline, {legal}, COALESCE(shortfall_cents,0) FROM findings WHERE status='open'
                                       AND COALESCE(stale,0)=0 AND appeal_deadline IS NOT NULL AND category IN ({','.join('?' * len(MONEY_CATEGORIES))}){_not_skin(conn)}{_billers()}""",
                                        MONEY_CATEGORIES):
        # a last-chance item closes on its last window (states.last_day, e-1); a loss the scoreboard dated on another day
        # (the run that saw the item closed recorded it) closed that day
        dl = closed.get(fid) or last_day(dl0, lg, today, cl)
        if fid in wins:
            got = [x for d, x, _l in wins[fid] if d and since <= d < today]
            if got:
                n, cents = n + 1, cents + sum(got)
        elif since <= dl < today:
            n, cents = n + 1, cents + c
    return {"n": n, "cents": cents, "days": days}


def done(conn: sqlite3.Connection, today: str) -> dict:
    """What people moved today and this week (Monday on): items, and the dollars of those sent or recorded paid. A report
    that an item was listed by mistake, and its undo, are neither (remitwatch.mistakes.report_event_sql): its Paid is
    $0.00 by a person's word and its Sent waits on work done elsewhere; the Results tab counts reports apart."""
    from .runtime import practice_date
    week = (date.fromisoformat(today) - timedelta(days=date.fromisoformat(today).weekday())).isoformat()
    tables = _tables(conn)
    if "finding_events" not in tables:
        return {"today_n": 0, "week_n": 0, "week_cents": 0}
    if "item_reports" in tables:
        from .mistakes import report_event_sql
        no_report = f"AND NOT {report_event_sql('e.')}"
    else:
        no_report = ""
    last: dict[str, tuple] = {}          # each item's last change by a person this week: an undo leaves nothing done
    # each change counts on the practice's day it was made (the history keeps UTC times, a day ahead from 7 PM Eastern)
    since = (date.fromisoformat(week) - timedelta(days=1)).isoformat()
    for fid, at, to, cents, sig, payer in conn.execute(f"""SELECT e.finding_id, e.at, e.to_status, COALESCE(e.amount_cents,0), f.signal, f.payer_name
                                                          FROM finding_events e LEFT JOIN findings f ON f.finding_id = e.finding_id
                                                          WHERE e.kind='manual' AND substr(e.at,1,10) >= ? {no_report} ORDER BY e.at, e.id""", (since,)):
        day = practice_date(at)
        if day < week:
            continue
        # asking a payer to stop its payment fees moves all its fee months at once: that is one request, and fees are not
        # money sent or paid
        key = ("fee", payer) if sig == "FEE_SKIM" else fid
        last[key] = (day, to, 0 if sig == "FEE_SKIM" else cents)
    moved = [v for v in last.values() if v[1] != "open"]
    return {"today_n": sum(1 for v in moved if v[0] == today), "week_n": len(moved),
            "week_cents": sum(v[2] for v in moved if v[1] in ("appealed", "resolved")), "week_start": week}


def report_kept_away(conn: sqlite3.Connection, alias: str = "") -> str:
    """SQL (an AND clause) that keeps out of the Sent follow-ups a person's report "Already worked, waiting on the payer"
    (remitwatch.mistakes) until its own follow-up day, and for good once the payer answered it: its state's rule says
    which (the report's Sent is its status; the person's day, not the 30 days of a Sent, decides when it comes back)."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(findings)")}
    if "state_rule" not in cols:
        return ""
    return f"AND COALESCE({alias}state_rule, '') NOT IN ('person_reported_waiting', 'person_reported_answered')"


def follow_ups(conn: sqlite3.Connection, newest: str | None, days: int = 30, today: str | None = None) -> dict:
    """Items marked sent to the payer more than `days` days ago and still not paid: sent before the practice's day
    `days` days before today. Counted to today, not to the newest payment, so they keep coming while the remittances
    are behind (api.brief then says so: EMA or the payer's portal is checked first). `newest` is no longer used."""
    from . import runtime
    cut = runtime.practice_day_start((date.fromisoformat(today or utc_today()) - timedelta(days=days)).isoformat())
    r = conn.execute(f"""SELECT COUNT(*), COALESCE(SUM(shortfall_cents),0) FROM findings WHERE status='appealed' AND COALESCE(stale,0)=0
                         AND COALESCE(appealed_at, status_changed_at) < ? AND category IN ({','.join('?' * len(MONEY_CATEGORIES))}){_billers()}
                         {report_kept_away(conn)}""",
                     (cut,) + MONEY_CATEGORIES).fetchone()
    return {"n": r[0], "cents": r[1], "days": days}


def brief(conn: sqlite3.Connection, today: str | None = None, live: tuple | None = None) -> dict:
    """Everything the home screen shows, in one call. `live`: the items in Work now (_in_live), which the plan's counts and
    the batches hold alone."""
    today = today or utc_today()
    tables = _tables(conn)
    if "findings" not in tables:
        return {"ready": False}
    newest = newest_payment(conn)
    feed = feed_day(conn, today)        # how far the remittances reach for most payers: the feed check and the warning line
    from . import runtime
    # tz: the practice's zone, which the pages date a stored moment in (today.js practiceDate), as the server does
    return {"ready": True, "today": today, "tz": runtime.practice_zone_name(), "newest_payment": newest, "feed_date": feed,
            "work": work(conn, today, live), "recovered": recovered(conn, today),
            "batches": batches(conn, today, live=live), "decide": to_decide(conn, newest, today=today, live=live), "missed": missed(conn, today),
            "done": done(conn, today),
            "follow_ups": follow_ups(conn, newest, today=today), "contracts": contract_levers(conn, feed or newest), "fees": fee_levers(conn, feed or newest),
            "causes": denial_causes(conn, feed or newest), "health": data_health(conn, newest, today, feed), "work_types": WORK_TYPES,
            "labels": {k: {"label": v[0], "next": v[1], "work": SIGNAL_WORK.get(k), "short": SHORT_LABELS.get(k, v[0])} for k, v in SIGNAL_LABELS.items()},
            "statuses": STATUS_LABELS,
            "claim_kinds": {k: sorted(v) for k, v in CLAIM_KIND_CARCS.items()},
            # the signals worked like a whole claim denied, by their action and reason (CLAIM_DENIALS), for the rows' kind
            # of work (today.js signalKindFor): a denial only EMA saw among them
            "claim_denials": list(CLAIM_DENIALS),
            # an item back in Work now after its work: the kind its state rule names (states.WORK_AGAIN, work_type), for
            # the rows' kind of work and their date's words (today.js kindFor, desk.js dueOf); and the rules under which a
            # claim no payer ever answered stays "chase" (states.STILL_UNANSWERED)
            "work_again": _work_again(), "still_unanswered": _still_unanswered(),
            # the rules under which an item's later window decides its kind of work (states.LATE_KIND_RULES, work_type),
            # for the rows' kind (today.js signalKindFor)
            "late_kind_rules": _late_kind_rules()}
