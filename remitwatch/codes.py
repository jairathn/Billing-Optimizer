"""
Reference tables: CARC/RARC meanings, dermatology code attributes, payer normalization.

CARC and RARC texts are abbreviated from the X12 code lists
(https://x12.org/codes). Keep them short; the dashboard shows them as hints.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, timedelta
from typing import Callable, Iterable

# --------------------------------------------------------------------------- CARC
CARC: dict[str, str] = {
    "1": "Deductible", "2": "Coinsurance", "3": "Copay", "4": "Procedure code inconsistent with modifier",
    "5": "Procedure inconsistent with place of service", "6": "Procedure inconsistent with patient age",
    "8": "Procedure inconsistent with the provider's type/specialty (taxonomy)",
    "11": "Diagnosis inconsistent with procedure", "15": "Authorization number missing/invalid",
    "16": "Claim lacks information or has billing error (see RARC)", "18": "Exact duplicate claim/service",
    "19": "Work-related injury or illness: the workers' compensation carrier's to pay", "20": "Injury or illness covered by the liability carrier",
    "21": "Injury or illness the no-fault carrier's to pay",
    "22": "Coordination of benefits: may be covered by another payer", "23": "Prior payer adjudication impact",
    "24": "Charges covered under capitation/managed care", "26": "Expenses incurred prior to coverage",
    "27": "Expenses incurred after coverage terminated", "29": "Time limit for filing has expired",
    "31": "Patient cannot be identified as insured", "32": "Patient is not an eligible dependent in the payer's records",
    "33": "Insured has no dependent coverage", "35": "Lifetime benefit maximum reached",
    "39": "Services denied at the time authorization was requested", "45": "Charge exceeds fee schedule/maximum allowable",
    "49": "Routine/preventive service not covered", "50": "Not deemed a medical necessity by payer",
    "51": "Pre-existing condition", "54": "Multiple physicians/assistants not covered",
    "55": "Procedure/treatment deemed experimental/investigational", "56": "Procedure not proven effective",
    "58": "Treatment deemed rendered in inappropriate setting", "59": "Multiple/concurrent procedure rules applied",
    "96": "Non-covered charge(s) (see RARC)", "97": "Benefit included in another service already adjudicated",
    "100": "Payment made to patient/insured", "104": "Managed care withholding", "107": "Related/qualifying claim not identified",
    "109": "Claim not covered by this payer/contractor", "110": "Billing date predates service date",
    "112": "Service not furnished directly to patient", "119": "Benefit maximum reached", "129": "Prior processing information appears incorrect",
    "131": "Claim specific negotiated discount", "133": "Service(s) pending review", "140": "Patient/insured ID mismatch",
    "144": "Incentive adjustment (MIPS and similar)", "146": "Diagnosis invalid for date of service",
    "147": "Provider contracted/negotiated rate expired", "150": "Payer deems information does not support this level of service",
    "151": "Payment adjusted: information does not support this many/frequency of services",
    "167": "Diagnosis(es) not covered", "169": "Alternate benefit provided", "170": "Payment denied when performed by this type of provider",
    "171": "Payment denied when performed by this provider in this facility", "172": "Payment adjusted for this type of provider",
    "181": "Procedure code invalid on date of service", "182": "Procedure modifier invalid on date of service",
    "185": "Rendering provider not eligible to perform the service", "186": "Level of care change adjustment",
    "187": "Consumer spending account payments", "197": "Precertification/authorization absent",
    "198": "Precertification/authorization exceeded", "199": "Revenue code and procedure code do not match",
    "200": "Expenses incurred during lapse in coverage", "204": "Service/equipment/drug not covered under plan",
    "208": "NPI not matched", "210": "Payment adjusted: pre-certification/authorization not received in a timely fashion",
    "216": "Based on findings of a review organization", "222": "Exceeds contracted maximum units/hours/days",
    "226": "Information requested from billing provider was not provided/insufficient",
    "227": "Information requested from patient/insured was not provided/insufficient",
    "231": "Mutually exclusive procedures cannot be done same day", "234": "Procedure not paid separately (see RARC)",
    "236": "Procedure or modifier combination not compatible (NCCI or workers comp edits)",
    "242": "Services not provided by network/primary care providers", "243": "Services not authorized by network/primary care providers",
    "246": "Non-payable code for required reporting only", "252": "Attachment/other documentation required to adjudicate",
    "253": "Sequestration: reduction in federal payment", "256": "Service not payable per managed care contract",
    "272": "Coverage/program guidelines not met", "273": "Coverage/program guidelines exceeded",
    "275": "Prior payer's patient responsibility not covered", "276": "Services denied by prior payer not covered",
    "A1": "Claim/service denied (see RARC)", "A8": "Ungroupable DRG", "B5": "Coverage/program guidelines not met",
    "B7": "Provider not certified/eligible to be paid for this procedure on this date", "B8": "Alternative services were available",
    "B10": "Allowed amount reduced because a component of the basic procedure was paid (bundled)",
    "B11": "Claim/service transferred to proper payer", "B12": "Services not documented in patient's medical records",
    "B13": "Previously paid: payment for this claim/service may have been provided in a previous payment",
    "B14": "Only one visit/consultation per physician per day is covered", "B15": "Service requires a qualifying service/procedure to be received and covered",
    "B16": "New patient qualifications were not met", "B20": "Procedure/service partially or fully furnished by another provider",
    "B22": "Payment adjusted based on the diagnosis", "B23": "Procedure billed is not authorized per your CLIA certification",
    "P1": "State-mandated requirement for property and casualty", "W1": "Workers compensation state fee schedule",
    "114": "Procedure/product not approved by the Food and Drug Administration", "B9": "Patient is enrolled in a Hospice",
    "177": "Patient has not met the required eligibility requirements", "179": "Patient has not met the required waiting requirements",
    "288": "Referral absent",
    # seen on remittances with no words beside them (30 Dec 2026)
    "37": "Balance does not exceed the deductible", "40": "Charges do not meet qualifications for emergent/urgent care",
    "89": "Professional fees removed from charges", "94": "Processed in excess of charges", "102": "Major medical adjustment",
    "115": "Procedure postponed, canceled, or delayed", "121": "Indemnification adjustment: compensation for outstanding member responsibility",
    "132": "Prearranged demonstration project adjustment", "149": "Lifetime benefit maximum has been reached for this service/benefit category",
    "161": "Provider performance bonus", "163": "Attachment or other documentation named on the claim was not received",
    "183": "The referring provider is not eligible to refer the service billed",
    "189": "An unlisted procedure code was billed when there is a specific code for this procedure/service",
    "192": "Non-standard adjustment code from a paper remittance",
    "193": "Original payment decision is being maintained: the payer reviewed the claim and says it was processed properly",
    "207": "National Provider Identifier (NPI) in an invalid format", "225": "Penalty or interest payment by the payer",
    "228": "Information a previous payer asked the provider or the subscriber for was not supplied",
    "250": "The attachment/other documentation that was received was the incorrect one", "251": "The attachment/other documentation that was received was incomplete",
    "257": "Undetermined during the premium payment grace period", "261": "Procedure or service is inconsistent with the patient's history",
    "274": "Not payable per the patient's care coordination arrangement", "280": "Not a benefit of the medical plan: submit to the patient's pharmacy plan",
    "286": "Appeal time limits not met", "299": "The billing provider is not eligible to receive payment for the service billed",
    "A0": "Patient refund amount", "B1": "Non-covered visits", "P12": "Workers' compensation fee schedule adjustment",
    "P24": "Payment adjusted based on a preferred provider organization (PPO)",
    # read by the rules, seen on no remittance yet
    "38": "Services not provided or authorized by the designated (network/primary care) providers",
    "42": "Charges exceed our fee schedule or maximum allowable amount", "62": "Denied/reduced for absence of, or exceeded, precertification/authorization",
    "66": "Blood deductible", "209": "Per regulatory or other agreement the provider cannot collect this amount from the patient; it may be billed to a later payer",
    "237": "Legislated/regulatory penalty", "A2": "Contractual adjustment", "B6": "Payment adjusted for this type of provider, facility or specialty",
    "152": "The information submitted does not support this length of service",
}

# --------------------------------------------------------------------------- RARC
RARC: dict[str, str] = {
    "M15": "Separately billed services/tests have been bundled; they are components of the same procedure",
    "M20": "Missing/incomplete/invalid HCPCS", "M25": "Information furnished does not substantiate the need for this level of service",
    "M26": "Information does not support this many services/supplies", "M27": "Patient was previously notified of liability",
    "M51": "Missing/incomplete/invalid procedure code(s)", "M53": "Missing/incomplete/invalid days or units of service",
    "M54": "Missing/incomplete/invalid total charges", "M62": "Missing/incomplete/invalid treatment authorization code",
    "M64": "Missing/incomplete/invalid other diagnosis", "M67": "Missing/incomplete/invalid other procedure code(s)", "M76": "Missing/incomplete/invalid diagnosis or condition",
    "M77": "Missing/incomplete/invalid place of service", "M79": "Missing/incomplete/invalid charge",
    "M80": "Not covered when performed during the same session/date as a previously processed service",
    "M81": "Code to the highest level of specificity", "M86": "Service denied: payment already made for same/similar procedure within set time frame",
    "M127": "Missing patient medical record for this service", "M144": "Pre-/post-operative care payment is included in the allowance for the surgery",
    "MA01": "Alert: you may appeal this decision (redetermination within 120 days)", "MA02": "Alert: you may appeal; reconsideration within 180 days",
    "MA04": "Secondary payment cannot be considered without the identity of or payment information from the primary payer",
    "MA07": "Alert: claim information has been forwarded to Medicaid", "MA15": "Alert: claim has been separated to expedite handling",
    "MA18": "Alert: claim information forwarded to the patient's supplemental insurer", "MA61": "Missing/incomplete/invalid Social Security number",
    "MA118": "Alert: no Medicare payment issued for this claim under either Part A or Part B", "MA130": "Claim contains incomplete/invalid information; no appeal rights; resubmit",
    "N4": "Missing/incomplete/invalid prior insurance carrier EOB", "N16": "Family/member out-of-pocket maximum has been met",
    "N19": "Procedure code incidental to primary procedure", "N20": "Service not payable with other service rendered on the same date",
    "N22": "This procedure code was added/changed because it more accurately describes the services rendered",
    "N23": "Alert: patient liability may be affected due to coordination of benefits", "N29": "Missing documentation/orders/notes/summary/report/chart",
    "N30": "Patient ineligible for this service", "N54": "Claim information inconsistent with pre-certified/authorized services",
    "N56": "Procedure code billed is not correct/valid for the services billed or the date of service billed",
    "N59": "Alert: please refer to your provider manual for additional program and provider information",
    "N115": "Decision based on a Local Coverage Determination (LCD)", "N130": "Consult plan benefit documents/guidelines for information about restrictions",
    "N142": "The original claim was denied; resubmit a new claim, not a replacement", "N174": "This is not a covered service/procedure/equipment/bed; patient is liable",
    "N179": "Additional information has been requested from the member", "N185": "Alert: do not resubmit this claim; a replacement claim is being processed",
    "N198": "Rendering provider must be affiliated with the pay-to provider", "N255": "Missing/incomplete/invalid billing provider taxonomy",
    "N264": "Missing/incomplete/invalid ordering provider name", "N265": "Missing/incomplete/invalid ordering provider primary identifier",
    "N285": "Missing/incomplete/invalid referring provider name", "N286": "Missing/incomplete/invalid referring provider primary identifier",
    "N381": "Alert: consult contractual agreement for restrictions/billing/payment information", "N390": "This service/report cannot be billed separately",
    "N408": "This payer does not cover deductibles assessed by a previous payer", "N418": "Misrouted claim; see the payer's claim submission instructions",
    "N431": "Not covered with this procedure", "N463": "Missing support data for claim", "N519": "Invalid combination of HCPCS modifiers",
    "N525": "These services are not covered when performed within the global period of another service",
    "N536": "We are not an appropriate payer for this claim", "N570": "Missing/incomplete/invalid credentialing data",
    "N640": "Exceeds number/frequency approved/allowed within time period", "N657": "This should be billed with the appropriate code for these services",
    "N669": "Adjusted based on the Medicare fee schedule", "N702": "Decision based on review of previously adjudicated claims or for claims in process for the same/similar type of services",
    "N706": "Missing documentation", "N770": "The adjustment request received from the provider has been processed; the original claim has been adjusted",
    "N781": "Alert: patient is a Medicaid/QMB beneficiary; do not bill", "N782": "Alert: patient is a Medicaid/QMB beneficiary; review patient liability",
    "N793": "Alert: service must be billed with the appropriate modifier", "N807": "Payment adjustment based on the Merit-based Incentive Payment System (MIPS)",
    "N822": "Missing procedure modifier(s)", "N823": "Incomplete/invalid procedure modifier(s)",
    "MA63": "Missing/incomplete/invalid principal diagnosis", "MA65": "Missing/incomplete/invalid admitting diagnosis",
    "MA67": "Correction to a prior claim",
    "N104": "This claim/service is not payable under our claim jurisdiction area",
    "N89": "Alert: payment information for this claim has been forwarded to more than one other payer",
    # of the clinician, the practice and the doctor who referred (insurer_signs.py)
    "N95": "This provider type/provider specialty may not bill this service", "N257": "Missing/incomplete/invalid billing provider/supplier primary identifier",
    "N256": "Missing/incomplete/invalid billing provider/supplier name", "N258": "Missing/incomplete/invalid billing provider/supplier address",
    "N288": "Missing/incomplete/invalid rendering provider taxonomy", "N289": "Missing/incomplete/invalid rendering provider name",
    "N290": "Missing/incomplete/invalid rendering provider primary identifier", "N291": "Missing/incomplete/invalid rendering provider secondary identifier",
    "N516": "Records indicate a mismatch between the submitted NPI and EIN",
    "N521": "Mismatch between the submitted provider information and the provider information stored in the payer's system",
    "N574": "The ordering/referring provider is of a type/specialty that cannot order or refer",
    "N575": "Mismatch between the submitted ordering/referring provider name and the one in the payer's records",
    "N767": "The Medicaid state requires the provider to be enrolled in the member's Medicaid state program before any claim benefits are processed",
    "MA120": "Missing/incomplete/invalid CLIA certification number",
    # what a refusal asks for, or why it was made (answer_steps.py; the official list's own meanings)
    "M16": "Alert: see the payer's web site, mailings or bulletins for more details concerning this policy/procedure/decision",
    "M29": "Missing operative note/report", "M30": "Missing pathology report", "M31": "Missing radiology report",
    "M78": "Missing/incomplete/invalid HCPCS modifier",
    "M97": "Not paid to practitioner when provided to patient in this place of service; payment included in the reimbursement issued to the facility",
    "M119": "Missing/incomplete/invalid/deactivated/withdrawn National Drug Code (NDC)",
    "M123": "Missing/incomplete/invalid name, strength, or dosage of the drug furnished",
    "MA92": "Missing plan information for other insurance",
    "MA114": "Missing/incomplete/invalid information on where the services were furnished",
    "N90": "Covered only when performed by the attending physician",
    "N180": "This item or service does not meet the criteria for the category under which it was billed",
    "N197": "The subscriber must update insurance information directly with the payer",
    "N210": "Alert: you may appeal this decision", "N245": "Incomplete/invalid plan information for other insurance",
    "N276": "Missing/incomplete/invalid other payer referring provider identifier",
    "N362": "The number of days or units of service exceeds our acceptable maximum",
    "N375": "Missing/incomplete/invalid questionnaire/information required to determine dependent eligibility", "N382": "Missing/incomplete/invalid patient identifier",
    "N386": "Decision based on a National Coverage Determination (NCD)",
    "N393": "Missing progress notes/report", "N395": "Missing laboratory report", "N457": "Missing diagnostic report",
    "N479": "Missing Explanation of Benefits (Coordination of Benefits or Medicare Secondary Payer)",
    "N480": "Incomplete/invalid Explanation of Benefits (Coordination of Benefits or Medicare Secondary Payer)", "N503": "Missing work status report",
    "N668": "Incomplete/invalid prescription", "N461": "Missing nursing notes", "N791": "Missing history & physical report",
    "N163": "Medical record does not support code billed per the code definition",
    "N704": "Alert: you may not appeal this decision but can resubmit this claim or service with corrected information if warranted",
    "N421": "Claim payment was the result of a payer's retroactive adjustment due to a review organization decision",
    "N432": "Alert: adjustment based on a recovery audit", "MA66": "Missing/incomplete/invalid principal procedure code",
    "N522": "Duplicate of a claim processed, or to be processed, as a crossover claim",
    "N646": "Reimbursement has been adjusted based on the guidelines for an assistant",
    "N815": "Missing/incomplete/invalid National Drug Code (NDC) unit count",
    "N816": "Missing/incomplete/invalid National Drug Code (NDC) unit of measure",
    # seen on remittances with no words beside them (30 Dec 2026)
    "N105": "Misdirected claim: the patient is a Railroad Medicare beneficiary, whose claims go to its own contractor",
    "N127": "Misdirected claim: the patient is a beneficiary of a mine workers' health fund", "N472": "Payment for this service has been issued to another provider",
    "N686": "Missing/incomplete/invalid questionnaire needed to complete the payment determination", "N675": "Additional information is required from the injured party",
    "N559": "Not payable in this service area: file with the plan where the ordering physician is located",
    "N549": "Alert: the patient's yearly out-of-pocket maximum has been met", "N517": "Resubmit a new claim with the requested information",
    "N111": "No appeal right except on the question of a duplicate: the service was on a claim already decided", "N578": "Coverages do not apply to this loss",
    "N465": "Missing physical therapy notes/report", "N709": "Incomplete/invalid notes", "N710": "Missing notes", "N929": "Missing/incomplete/invalid photo(s)",
    "N705": "Incomplete/invalid documentation", "N939": "Alert: you may contact us for a peer-to-peer review",
    "N888": "Alert: an electronic request for additional information was sent for this claim",
    "N48": "Claim information does not agree with information received from the other insurance carrier",
    "N448": "This drug/service/supply is not included in the fee schedule or contracted fee arrangement",
    "M115": "This item is denied when provided by a non-contract or non-demonstration supplier",
    "N891": "The first insurer already paid the most this plan allows", "N936": "Reduced as the second or a later procedure of the day",
    "N670": "This service is the primary procedure under the multiple procedure reduction", "N846": "The National Drug Code (NDC) does not match the code billed",
    "N442": "Payment based on an alternate fee schedule", "N425": "Statutorily excluded service", "MA125": "Payment constitutes payment in full by law",
    "N36": "Claim must meet the primary payer's processing requirements before this payer can consider payment",
    "N10": "Decision based on the findings of a review organization, a professional consultant or a manual review",
    "N572": "Not payable unless the required reporting codes and modifiers are submitted", "N650": "This policy was not in effect for this date of loss",
    "N82": "Provider must accept insurance payment as payment in full when a third party payer contract specifies full reimbursement",
    "MA27": "Missing/incomplete/invalid entitlement number or name shown on the claim", "N34": "Incorrect claim form/format for this service",
    "N211": "Alert: you may not appeal this decision", "MA44": "Alert: no appeal rights; the decision is based on law",
    "N535": "Payment is adjusted when the procedure is performed in this place of service", "N520": "Alert: paid from a consumer spending account",
    "N367": "Alert: claim information forwarded to a consumer spending account processor", "N510": "Alert: the consumer spending account does not hold enough to pay this",
    "M117": "Not covered unless submitted electronically", "N199": "Additional payment or recoupment approved based on a payer-initiated review/audit",
    "N216": "This type of service is not covered, or the patient is not enrolled in this portion of the benefit package",
    "N192": "Alert: patient is a Medicaid/Qualified Medicare Beneficiary",
    "N12": "Policy provides coverage supplemental to Medicare, and the member is not enrolled in that part of Medicare",
    "N122": "Add-on code cannot be billed by itself", "N598": "Health care policy coverage is primary",
    "N694": "Alert: this reversal is due to a resubmission/change to the claim by the provider", "N692": "Alert: this reversal is due to an incorrect rate on the initial adjudication",
    "N377": "Payment based on a processed replacement claim", "MA83": "The claim did not say whether this plan is the primary or secondary payer",
    "N202": "Alert: additional information/explanation will be sent separately", "N1": "Alert: you may appeal this decision in writing within the required time limits",
    "N617": "The enrollee is in the second or third month of the premium grace period", "N619": "Coverage ended for non-payment of premium",
    "N674": "Not covered unless a prerequisite procedure/service has been provided", "N426": "No coverage when self-administered",
    "N573": "Alert: you have been overpaid and will be asked separately to refund it",
    "N6": "Under federal employees' law the payer cannot pay more than Medicare would have allowed", "N170": "A new/revised/renewed certificate of medical necessity is needed",
    "M47": "Missing/incomplete/invalid payer claim control number", "N181": "Additional information is required from another provider involved in this service",
    "N538": "A facility is responsible for payment to outside providers who furnish these services to its residents", "N656": "Interest payment",
    "MA13": "Alert: you may be subject to penalties if you bill the patient for amounts not reported with the PR (patient responsibility) group code",
    "MA59": "Alert: the patient overpaid you for these services", "MA72": "Alert: the patient overpaid you for these assigned services",
    "MA91": "Alert: this determination is the result of the appeal you filed", "MA64": "This payer pays third: it needs what the first and the second one paid",
    "MA30": "Missing/incomplete/invalid type of bill", "M13": "Only one initial visit is covered per specialty per medical group", "M23": "Missing invoice",
    "M28": "Does not qualify for payment under Part B when Part A coverage is exhausted or not otherwise available",
    "M41": "Not paid: the patient has no legal obligation to pay for this", "M135": "Missing/incomplete/invalid plan of treatment", "N3": "Missing consent form",
    "N13": "Payment based on professional/technical component modifier(s)", "N15": "Services for a newborn must be billed separately",
    "N26": "Missing itemized bill/statement", "N35": "Program integrity/utilization review decision", "N37": "Missing/incomplete/invalid tooth number/letter",
    "N113": "Only one initial visit is covered per physician, group practice or provider", "N123": "Split service: this part represents some of the units submitted",
    "N152": "Missing/incomplete/invalid replacement claim information", "N161": "This drug/service/supply is covered only when the associated service is covered",
    "N182": "This claim/service must be billed according to the schedule for this plan", "N189": "Paid as a one-time exception to the plan's benefit restrictions",
    "N206": "The supporting documentation does not match the information sent on the claim", "N237": "Incomplete/invalid patient medical record for this service",
    "N347": "Payment has already been made for this same service to another provider", "N354": "Incomplete/invalid invoice",
    "N363": "Alert: new policies/procedures that would affect this determination are to come", "N397": "Benefits are not available for incomplete services/undelivered items",
    "N416": "This service is allowed once in a three-year period", "N428": "Not covered when performed in this place of service",
    "N435": "Exceeds the number/frequency approved within the time period without support documentation", "N569": "Not covered when performed for the reported diagnosis",
    "N607": "Service provided for a non-compensable condition", "N623": "Not covered when deemed unscientific/unproven/outmoded/experimental/excessive/inappropriate",
    "N658": "The billed service is not considered a medical expense", "N693": "Alert: this reversal is due to a cancellation of the claim by the provider",
    "N755": "Missing/incomplete/invalid ICD indicator", "N776": "This service is not a covered telehealth service",
    "N783": "Alert: patient is a Medicaid/QMB beneficiary; review your records for any wrongfully collected copayment",
    # read by the rules, seen on no remittance yet
    "M85": "Subjected to review of physician evaluation and management services", "N610": "Alert: payment based on an appropriate level of care",
    "N102": "Denied without reviewing the medical record: the requested records were not received, or not in time",
    "N109": "Alert: this claim/service was chosen for complex review", "N55": "Procedures for billing with group/referring/performing providers were not followed",
}

# --------------------------------------------------------------------------- code attributes
EM_CODES = {"99202", "99203", "99204", "99205", "99211", "99212", "99213", "99214", "99215"}
EM_LEVEL = {c: int(c[-1]) for c in EM_CODES}

# Add-on codes (CMS global indicator ZZZ: never reduced for multiple procedures, paid with their primary) and global
# surgical periods, from CMS's fee schedule relative value file (remitwatch/pfs.py). Codes outside the dermatology ranges
# that file covers and that this practice can bill as add-ons are listed by hand.
from .pfs import PFS_INDICATORS  # noqa: E402

ADD_ON_CODES = {c for c, (glob, _m) in PFS_INDICATORS.items() if glob == "ZZZ"} | {"96367", "96368", "96375", "96376", "G2211"}


def _spans(*spans: str) -> frozenset[str]:
    """'11102', '17311-17314' as the codes they name (a span: every number from the first to the last)."""
    out: set[str] = set()
    for s in spans:
        a, _, b = s.partition("-")
        if a.isdigit() and (not b or b.isdigit()):
            out.update(str(n) for n in range(int(a), int(b or a) + 1))
        else:
            out.add(s)
    return frozenset(out)


# The main procedures each add-on is reported with (CPT's "use in conjunction with" notes, the primary codes CMS's add-on
# code edits list), for the add-ons a dermatology practice bills. An add-on the payer denied because its main procedure
# was not paid (CO-B15, CO-107: DENIED_MISSING_PRIMARY) is worked with that procedure, never with another paid line of
# the visit (the judge read of 11 Dec 2026: other procedures of the visit, and a pathology line on another bill, were taken
# for an add-on's main procedure). Code numbers only. An add-on not listed here has no main procedure on record: its step
# says to check which one it went with, never a guess.
ADD_ON_PRIMARIES: dict[str, frozenset[str]] = {
    # fine-needle aspiration, each further lesion; a soft-tissue marker, each further one
    "10004": _spans("10021"), "10006": _spans("10005"), "10008": _spans("10007"), "10010": _spans("10009"),
    "10012": _spans("10011"), "10036": _spans("10035"),
    # debridement, each further part
    "11001": _spans("11000"), "11045": _spans("11042"), "11046": _spans("11043"), "11047": _spans("11044"),
    "97598": _spans("97597"),
    # biopsies: each further lesion goes with the first lesion's biopsy of the same or a more complex kind (tangential,
    # punch, incisional)
    "11103": _spans("11102", "11104", "11106"), "11105": _spans("11104", "11106"), "11107": _spans("11106"),
    "56606": _spans("56605"),
    # skin tags, each further 10; nail avulsion, each further nail; tattooing, each further 20 sq cm
    "11201": _spans("11200"), "11732": _spans("11730"), "11922": _spans("11921"),
    # complex repairs, each further 5 cm; adjacent tissue transfer, each further 30 sq cm
    "13102": _spans("13101"), "13122": _spans("13121"), "13133": _spans("13132"), "13153": _spans("13152"),
    "14302": _spans("14301"),
    # wound bed preparation and grafts, each further area
    "15003": _spans("15002"), "15005": _spans("15004"), "15101": _spans("15100"), "15111": _spans("15110"),
    "15116": _spans("15115"), "15121": _spans("15120"), "15131": _spans("15130"), "15136": _spans("15135"),
    "15201": _spans("15200"), "15221": _spans("15220"), "15241": _spans("15240"), "15261": _spans("15260"),
    "15272": _spans("15271"), "15274": _spans("15273"), "15276": _spans("15275"), "15278": _spans("15277"),
    "15772": _spans("15771"), "15774": _spans("15773"), "15787": _spans("15786"), "16036": _spans("16035"),
    # destruction of premalignant lesions, the 2nd to 14th; Mohs, each further stage or block
    "17003": _spans("17000"), "17312": _spans("17311"), "17314": _spans("17313"), "17315": _spans("17311-17314"),
    # breast procedures, each further lesion
    "19001": _spans("19000"), "19082": _spans("19081"), "19084": _spans("19083"), "19086": _spans("19085"),
    "19126": _spans("19125"), "19282": _spans("19281"), "19284": _spans("19283"), "19286": _spans("19285"),
    "19288": _spans("19287"),
    # vein ablation, each further vein; nerve block, each further level
    "36474": _spans("36473"), "36476": _spans("36475"), "36479": _spans("36478"), "64421": _spans("64420"),
    # radiation: respiratory motion management with its simulation
    "77293": _spans("77295", "77301"),
    # pathology: stains and frozen sections, each further one
    "88314": _spans("17311-17315", "88302-88309", "88331", "88332"), "88332": _spans("88331"), "88334": _spans("88331", "88333"),
    "88341": _spans("88342"), "88350": _spans("88346"), "88364": _spans("88365"), "88369": _spans("88368"),
    "88373": _spans("88367"),
    # reflectance confocal microscopy, each further lesion
    "96934": _spans("96931"), "96935": _spans("96932"), "96936": _spans("96933"),
    # the visit complexity add-on goes with an office visit
    "G2211": _spans("99202-99205", "99211-99215"),
}

# Global surgical period days (Medicare): 0, 10 or 90 for codes with a global period; codes without one are absent.
GLOBAL_DAYS: dict[str, int] = {c: int(glob) for c, (glob, _m) in PFS_INDICATORS.items() if glob in ("000", "010", "090")}

# Codes Medicare reduces as a second or later procedure on the same day (multiple-procedure indicator 2 or 3).
# The injection of a lesion with a chemotherapy drug (96405, up to seven lesions; 96406, more) is one of them: Medicare gives both
# indicator 2, and the table, built for the dermatology ranges, lacks them. 96567 (photodynamic therapy) is not: its indicator is 0.
MPPR_CODES = {c for c, (_g, mult) in PFS_INDICATORS.items() if mult in ("2", "3")} | {"96405", "96406"}

RADIATION_CODES = {"77401", "77402", "77407", "77412", "77427", "77431", "77432", "77435", "77436", "77437", "77280",
                   "77285", "77290", "77295", "77300", "77301", "77306", "77307", "77316", "77317", "77318", "77321",
                   "77331", "77332", "77333", "77334", "77336", "77370", "77385", "77386", "77387", "77600", "77605",
                   "77610", "77615", "77620", "G6001", "G6002", "G6003", "G6004", "G6005", "G6006", "G6007", "G6008",
                   "G6009", "G6010", "G6011", "G6012", "G6013", "G6014", "G6015", "G6016", "G6017", "0394T", "0395T"}



def is_radiation_base(code: str) -> bool:
    """The radiation rule on a code as it is given: in RADIATION_CODES, or any code that starts with 77 (CPT's radiation
    oncology chapter). code_category and the provider tables' families (activity.service_family) read a code this way;
    is_radiation_code reads a code's base first and then asks the same rule."""
    return code in RADIATION_CODES or code.startswith("77")


SKIN_SUBSTITUTE_RE = re.compile(r"^Q4[0-9]{3}$|^A2[0-9]{3}$|^C9[0-9]{3}$")
DRUG_RE = re.compile(r"^J[0-9]{4}$")

# The owner's decision of 28 Nov 2026 ("Skin subs should be flagged separately. We aren't going to get those back."): the
# products it covers are HCPCS Q4100 to Q4999 and A2000 to A2999. SKIN_SUBSTITUTE_RE above is a pricing family (a dose per
# line, archive rule 10) that also takes in Q40xx casting supplies and drugs and C9xxx pass-through codes: the policy never
# widens to them. The products' application codes, CPT 15271 to 15278, are covered only where the same bill carries a
# product line on the same date of service (states.skin_scope reads the bill's lines for that)
SKIN_PRODUCT_RE = re.compile(r"^(?:Q4(?:1[0-9]{2}|[2-9][0-9]{2})|A2[0-9]{3})$")
SKIN_APPLICATION_CODES = frozenset(str(c) for c in range(15271, 15279))


def is_skin_substitute_product(code: str | None) -> bool:
    """A skin substitute product the owner's policy covers: HCPCS Q4100 to Q4999 or A2000 to A2999 (never Q40xx, never
    C9xxx)."""
    return bool(SKIN_PRODUCT_RE.match(str(code or "").strip().upper()))


def is_skin_substitute_application(code: str | None) -> bool:
    """A skin substitute's application code, CPT 15271 to 15278 (covered only beside a product on the same bill and day)."""
    return str(code or "").strip() in SKIN_APPLICATION_CODES


# The owner's decision of 29 Nov 2026: every item that involves a skin substitute carries a label, so a biller sees at once
# that it is a special case and chooses whether to work it (states.skin_kind decides it per item). One code at a time, as
# a file may write it: any case, spaces around it, a modifier after it ("Q4186-KX", "15275 59", "HC:Q4186:KX")
_SKIN_CODE = re.compile(r"^(?:HC:)?([A-Z0-9]{5})(?:[\s:\-,/]+[A-Z0-9]{2})*$")
# a surgery center's (or hospital outpatient department's) codes for applying a low-cost skin substitute, C5271 to C5278 (the
# facility twins of 15271 to 15278): labeled as applications too (review r-7). The label only: the policy's scope
# (is_skin_substitute_application, skin_scope) keeps 15271 to 15278
SKIN_FACILITY_APPLICATION_CODES = frozenset(f"C{n}" for n in range(5271, 5279))


def skin_substitute_kind(code: str | None) -> str | None:
    """'product' (HCPCS Q4100 to Q4999, A2000 to A2999), 'application' (CPT 15271 to 15278, or a facility's C5271 to C5278)
    or None, for one code; the label's rule (never Q40xx, never C9xxx, as the policy's)."""
    m = _SKIN_CODE.match(str(code or "").strip().upper())
    if not m:
        return None
    if is_skin_substitute_product(m.group(1)):
        return "product"
    return "application" if is_skin_substitute_application(m.group(1)) or m.group(1) in SKIN_FACILITY_APPLICATION_CODES else None


# The owner's goal of 5 Dec 2026: the dashboard shows skin substitutes and radiation as parts of their own (the owner counts
# them as money that will not come back, for the owner's own analysis only; the app keeps listing and working them). An
# item's family is a label only (states.service_family decides it per item, findings.service_family keeps it): no state,
# outcome, closure, ranking or decision reads it
SERVICE_FAMILIES = ("skin_substitute", "radiation", "other")


def is_radiation_code(code: str | None) -> bool:
    """A radiation code, read as the Skin substitute label reads a code (any case, spaces around it, an HC: prefix and
    modifiers after it dropped: "hc:77401:gc", "G6001 GC"), by the one radiation rule (is_radiation_base)."""
    s = str(code or "").strip().upper()
    if not s:
        return False
    m = _SKIN_CODE.match(s)
    return is_radiation_base(m.group(1) if m else s)


def service_family_of_code(code: str | None) -> str | None:
    """One code's family: 'skin_substitute' when the Skin substitute label names it (skin_substitute_kind), else
    'radiation' (is_radiation_code), else 'other'; None for no code at all."""
    if not str(code or "").strip():
        return None
    if skin_substitute_kind(code):
        return "skin_substitute"
    return "radiation" if is_radiation_code(code) else "other"

# Unlisted procedure codes (CPT) and not-otherwise-classified codes (HCPCS): each claim is priced on its own (an
# unclassified drug, J3490, can be any drug), so the amounts a payer allowed for the code are no rate for another claim
# of it (the owner's rule on rate evidence, plans/audit_calibration_2026-11-24.md section 3 fix 5).
UNLISTED_CODES = frozenset({
    "15999", "17999", "19499", "20999", "21299", "21499", "22899", "22999", "23929", "24999", "25999", "26989", "27299",
    "27599", "27899", "28899", "29799", "29999", "30999", "31299", "31599", "36299", "37799", "38999", "40799", "40899",
    "41599", "41899", "42299", "42699", "42999", "46999", "54699", "55899", "58999", "60699", "64999", "66999", "67299",
    "67399", "67599", "67999", "68399", "68899", "69399", "69799", "69949", "69979", "76499", "76999", "77299", "77399",
    "77499", "77799", "79999", "84999", "85999", "86849", "87999", "88099", "88199", "88299", "88399", "89240", "90749",
    "90899", "92499", "93799", "94799", "95199", "95999", "96379", "96549", "96999", "97039", "97139", "97799", "99199",
    "99429", "99499", "99600",
    "J3490", "J3590", "J3591", "J7599", "J7699", "J7799", "J7999", "J8499", "J8597", "J8999", "J9999", "C9399", "A4649",
    "A9698", "A9699", "A9999", "E1399", "L8699", "Q4100", "T1999", "T5999",
})


def is_unlisted(code: str | None) -> bool:
    """An unlisted or not-otherwise-classified code: priced claim by claim, so it has no rate of its own."""
    return (code or "").strip().upper() in UNLISTED_CODES


# The parts of a service a line can bill: the professional reading (modifier 26) and the technical part (TC). A line with
# neither bills the whole service.
COMPONENTS = ("26", "TC")
UNKNOWN_PART = "?"          # a line of a code billed in parts whose part nothing on file names


def component_of(mods) -> str:
    """The part of a service a line bills: '26' (the professional reading), 'TC' (the technical part) or '' (the whole
    service), from its modifiers (a list, JSON text, or text such as '26', '26,59' or '26:59'). The rate tables key on it,
    so the whole service is always '' (never None)."""
    if not mods:
        return ""
    parts = mods if isinstance(mods, (list, tuple)) else re.split(r"[^A-Za-z0-9]+", str(mods))
    for m in parts:
        m = str(m or "").strip().upper()
        if m in COMPONENTS:
            return m
    return ""


def part_fits(want: str, got) -> bool:
    """Whether answers for these parts of a service answer a claim's line for part `want` (the release's T-C1): a 26 by a
    26 or the whole service, a TC by a TC or the whole service, the whole service by the whole service or by both parts.
    A line whose part nothing names (UNKNOWN_PART) answers only a claim for the whole service: for a claim of one part it
    may be the other part."""
    got = set(got or ())
    if want in COMPONENTS:
        return want in got or "" in got
    return "" in got or UNKNOWN_PART in got or set(COMPONENTS) <= got


# What may be shown, exported, searched and printed in a letter as a member number. A payer can also send a Social
# Security number (34), the old Medicare claim number built on one (HN) or a tax ID (FI) in the same place, and a
# nine-digit number labelled as a medical record number can be a Social Security number too; none of those leave the
# server.
MEMBER_QUALS = ("MI", "II", "MR", "")


def member_number(c: dict) -> str:
    """The number to show for a patient: the member number the payer gave for them, else the insured person's (a
    dependent is often listed under the policy holder's). Empty when the payer sent nothing that is a member number."""
    for k in ("patient", "insured"):
        v, qual = (c.get(f"{k}_id") or "").strip(), (c.get(f"{k}_id_qual") or "").strip()
        if v and qual in MEMBER_QUALS and not (qual == "MR" and re.fullmatch(r"\d{9}", v)):
            return v
    return ""


# The fewest letters and digits a member id must keep to tell people apart: a shorter one ('12345', 'NONE', 'N/A') is no
# key (a payer or a practice writes such values for many people).
MEMBER_CORE_MIN = 6


def member_written(member_id) -> str | None:
    """A payer's member id as written: upper case, letters and digits only (a card's spaces and dashes aside), nothing cut.
    None when fewer than MEMBER_CORE_MIN letters and digits are left: such an id is no key. What a rule compares when it
    has the member id alone, with no name beside it (member_core says why)."""
    s = "".join(ch for ch in str(member_id or "").upper() if ch.isalnum())
    return s if len(s) >= MEMBER_CORE_MIN else None


def member_core(member_id) -> str | None:
    """The part of a payer's member id that every way of writing it shares, compared wherever a rule asks whether two claims
    (two remittances, a remittance and an 837, two 837s, a payer's letter and a claim) are one person's and compares the
    patient's name too: the id as written (member_written), then, for an id of 12 or more letters and digits whose first
    three hold a letter, without those three. None where member_written is None: such an id is no key."""
    # Why the first three: Anthem writes one person's id with its three-character plan prefix on one remittance and
    # without it on another (letters and nine, or letter-digit-letter and nine, against the nine alone; the nine can hold
    # letters too: 999A99999, AA9999999, 9999999AA). On the practice's copy about 900 Anthem member ids are written both
    # ways, and a Mohs 17311 paid at exactly half was listed as $330 short because the patient's higher procedure that day
    # sat on a claim with the other form. An id of digits only keeps its first three: a long numeric id (some states'
    # Medicaid ids are twelve digits) has no prefix to cut, so the 3-digit prefix a few payers print is left alone rather
    # than guessed at.
    # Why it is safe beside a name: the short form is always the long form's last nine or more characters, so cutting the
    # prefix off makes the two forms equal and never makes an id equal to one that ends otherwise. The same-person key also
    # needs the name (detect.patient_keys: the member id AND the last and first name), so two different people are taken
    # for one only when they share their whole name and the last nine or more characters of their ids; a family on one
    # subscriber id shares the core but not the first name, and stays two people.
    # Why never alone: a rule that has the member id and no name beside it (an 837 read before the reader kept the
    # patient, a member id's one remitted name, a payer's letter naming no one, the payer group of a member's other
    # claims) cannot tell a family member written under the other form from the patient, nor one person's two plans (two
    # prefixes over the same nine) from one plan. Such a rule compares member_written, as it compared the id before; it
    # takes the core only where a first name confirms it (detect._billed_same_day, detect._837_paid_elsewhere,
    # fax.match_inbound). The one rule that takes the core alone is the count of codes paid more than once in a patient's
    # day (detect.resolve_elsewhere): taking two people for one there can only make a code look paid twice a day, which
    # keeps a denial listed rather than closing it.
    s = member_written(member_id)
    if s and len(s) >= 12 and any(ch.isalpha() for ch in s[:3]):
        s = s[3:]
    return s


def register_member_core(conn) -> None:
    """member_core as the SQL function rw_member_core(id) on a connection (ema_reports.register_functions registers it
    beside rw_name_key): SQL that compares member ids beside a name, or counts codes paid twice in a patient's day,
    compares cores, and an id too short to be a key gives NULL, which equals nothing. Deterministic, as rw_name_key is:
    every SQLite the hosts run (3.40 and later) has such functions."""
    conn.create_function("rw_member_core", 1, member_core, deterministic=True)


def code_category(code: str | None) -> str:
    if not code:
        return "other"
    if code in EM_CODES:
        return "em"
    if is_radiation_base(code):
        return "radiation"
    if SKIN_SUBSTITUTE_RE.match(code):
        return "skin_substitute"
    if DRUG_RE.match(code):
        return "drug"
    if code.startswith("1731") or code in ("17312", "17313", "17314", "17315"):
        return "mohs"
    if code.startswith("1110"):
        return "biopsy"
    if code.startswith("170") or code.startswith("171"):
        return "destruction"
    if code.startswith("114") or code.startswith("116") or code.startswith("113") or code.startswith("112"):
        return "excision"
    if code.startswith("12") or code.startswith("13") or code.startswith("14") or code.startswith("15"):
        return "repair"
    if code.startswith("88"):
        return "pathology"
    if code.startswith("969") or code.startswith("9691"):
        return "phototherapy"
    if code.startswith("119"):
        return "injection"
    if code == "G2211":
        return "g2211"
    if code == "99024":
        return "postop"
    return "other"


# --------------------------------------------------------------------------- payer normalization
# (regex on upper-cased 835 payer name) -> (payer group, kind)
# kind: medicare | medicare_advantage | medicaid | commercial | supplement | tricare | va | other
PAYER_RULES: list[tuple[str, str, str]] = [
    (r"\bKY MEDICARE\b|MEDICARE OF KENTUCKY|^KENTUCKY MEDICARE", "Medicare KY (CGS J15)", "medicare"),
    (r"\bIN MEDICARE\b|MEDICARE OF INDIANA|^INDIANA MEDICARE", "Medicare IN (WPS J8)", "medicare"),
    (r"RAILROAD MEDICARE|MEDICARE.*\bRAILROAD\b|\bPALMETTO\b.*\bRAILROAD\b", "Railroad Medicare", "medicare"),
    (r"^MEDICARE\b", "Medicare (other)", "medicare"),
    # Medicaid in any spelling the practice's systems use: EMA and the 837s name WellCare's Kentucky Medicaid plan with
    # 'Medcaid'. WellCare's Medicaid plan keeps WellCare's group (the one its 835s get from CLP06 MC), so its own windows
    # apply, never the Wellcare Medicare Advantage plan's (deadlines review r2-1)
    (r"WELLCARE.*\bMEDI?CAID\b|\bMEDI?CAID\b.*WELLCARE", "WellCare / Ambetter (Centene) Medicaid", "medicaid"),
    # Anthem's Medicaid plans under the names EMA and the 837s give them ('Anthem <state> Medicaid <program>', 'Anthem
    # <program> <state> Medicaid'): Anthem's Medicaid group, the one its 835s get from CLP06 MC, so the windows of
    # Anthem's plan in the state the name gives apply, never the state program's (fx-windows)
    (r"^ANTHEM\b.*\bMEDI?CAID\b", "Anthem / BCBS Medicaid", "medicaid"),
    # the state's own fee-for-service program: a name that starts with the state (the 835s' 'KY MEDICAID', 'IN MEDICAID') or
    # with the word Medicaid and then the state (EMA's and the 837s' 'Medicaid of Kentucky', 'Medicaid of Indiana'). A managed
    # care plan's name starts with the plan's own ('<plan> Medicaid of Kentucky', '<plan> Indiana Medicaid'): it is never the
    # state's program, whose rules (Kentucky's no appeal, Indiana's 180 days) are not the plan's (fx-windows)
    (r"^(?:KY|KENTUCKY)\b.*\bMEDI?CAID\b|^MEDI?CAID\b(?:\W+OF)?\W+(?:KY|KENTUCKY)\b", "Medicaid KY", "medicaid"),
    (r"^(?:IN|INDIANA)\b.*\bMEDI?CAID\b|^MEDI?CAID\b(?:\W+OF)?\W+(?:IN|INDIANA)\b", "Medicaid IN", "medicaid"),
    (r"MEDI?CAID", "Medicaid (other)", "medicaid"),
    (r"HUMANA CARE PLAN|HUMANA.*(MEDICARE|ADVANTAGE|GOLD|\bDUAL\b|\bD-?SNP\b)", "Humana Medicare Advantage", "medicare_advantage"),
    (r"^HUMANA", "Humana", "commercial"),
    # (Dual Complete is UnitedHealthcare's Medicare Advantage plan for people with Medicare and Medicaid, a D-SNP: EMA files
    # claims under that name, and the content bridge must see it as the remittances' UHC Medicare Advantage, K9 of 2026-12-01)
    # (and its other names for them: "UHC Dual", "UHC MA HMO", AARP MedicareComplete written as one word: the hand read of 24
    # Dec 2026 found claims under such names in a group of their own, with no price and no remittance)
    (r"AARP.*(ADVANTAGE)|UNITED.*MEDICARE ADV|UHC.*MEDICARE|AARP MEDICARE ?COMPLETE|(?:UNITED|UHC|AARP).*\bDUAL\b|"
     r"\bUHC\b.*\bMA\b", "UHC Medicare Advantage", "medicare_advantage"),
    (r"AARP.*SUPPLEMENT|AARP MEDICARE SUPPLEMENT", "AARP Medicare Supplement (UHC)", "supplement"),
    # (its Community Plan is written both ways too: with the space it was a payer of its own, with nobody's limits)
    (r"UNITED HEALTHCARE OF ALL STATES|^UHC$|UNITEDHEALTHCARE|UNITED HEALTHCARE(?: COMMUNITY PLAN)?$|UNITED HEALTH CARE", "UnitedHealthcare", "commercial"),
    (r"(?:UNITEDHEALTH|UHC) INTEGRATED|WAUSAU", "UHC Integrated Services (Wausau)", "commercial"),
    (r"UNITED MEDICAL RESOURCES|^UMR\b", "UMR", "commercial"),
    # VA Community Care before Optum: Optum runs part of the VA's network, and its VA remittances say so ("OPTUM VA ...")
    (r"VETERAN|^VA\b|TRIWEST|OPTUM VA|CCN|VACAA", "VA Community Care", "va"),
    (r"OPTUM", "Optum (UHC)", "commercial"),
    (r"SUREST|BIND", "Surest (UHC)", "commercial"),
    (r"ANTHEM.*(MEDICARE|ADVANTAGE)|BLUE.*MEDICARE ADV|BCBS.*MEDICARE", "Anthem Medicare Advantage", "medicare_advantage"),
    (r"^ANTHEM|BLUE CROSS|BLUE SHIELD|^BCBS|BLUECARD|WELLPOINT|ELEVANCE", "Anthem / BCBS", "commercial"),
    # Aetna's Medicare supplement, under the names EMA and the remittances give it (its own name, or American Continental, which
    # underwrites it): before the Medicare Advantage rule, for its name may say Medicare, and never Aetna's commercial plan,
    # whose 120 days to file are not a supplement's year (the read of 24 Dec 2026)
    (r"AETNA.*(?:SUPPLEMENT|\bSUPP\b|SENIOR PRODUCTS)|AMERICAN CONTINENTAL", "Aetna Senior Supplemental (American Continental)", "supplement"),
    (r"AETNA.*(MEDICARE|ADVANTAGE|\bDUAL\b|\bD-?SNP\b)", "Aetna Medicare Advantage", "medicare_advantage"),
    (r"^AETNA", "Aetna", "commercial"),
    (r"CIGNA.*(MEDICARE|SUPPLEMENT)", "Cigna Medicare Supplement", "supplement"),
    (r"^CIGNA", "Cigna", "commercial"),
    # Ambetter is Centene's marketplace (individual) plan, never Medicare Advantage or Medicaid whatever CLP06 says
    (r"AMBETTER", "Ambetter (Centene)", "commercial"),
    (r"WELLCARE", "WellCare / Ambetter (Centene)", "medicare_advantage"),
    (r"TRICARE", "Tricare", "tricare"),
    (r"UMWA", "UMWA Health & Retirement Funds", "commercial"),
    (r"MUTUAL OF OMAHA|MEDICO|GREAT AMERICAN LIFE|AMERICAN ENTERPRISE|BANKERS FIDELITY|WELLABE|PHYSICIANS MUTUAL|"
     r"COMBINED INSURANCE|COMPANION LIFE|FORETHOUGHT|ATLANTIC COAST|MANHATTAN LIFE|GLOBAL CARE|RESERVE NATIONAL|"
     r"AMERICAN INS ADMIN|ACTUARIAL MANAGEMENT|STANDARD LIFE|CONTINENTAL LIFE|HEARTLAND NATIONAL|GOLDEN RULE|"
     r"LUMICO|SHENANDOAH|AMERICAN RETIREMENT|TRANSAMERICA|STATE FARM|USAA|NEW ERA|EVEREST|CENTRAL STATES|ELIPS|"
     r"OMAHA|SUPPLEMENT|MEDIGAP|UNITED AMERICAN|COLONIAL PENN|GERBER|LIBERTY NATIONAL|GLOBE LIFE|THRIVENT|"
     r"OXFORD LIFE|ACCENDO|AMERICAN FAMILY|FIRST HEALTH LIFE", "Medicare Supplement carriers", "supplement"),
    (r"AUXIANT|DUNN AND ASSOCIATES|MERITAIN|HEALTHCOMP|ALLIANCE COAL|BENEFIT ADMINISTRATIVE|ADMINISTRATIVE CONCEPTS|"
     r"LIFEPRINT|TPA|BENEFIT|ADMINISTRATOR|TRUSTMARK|ALLIED|GROUP & PENSION|HEALTHSCOPE|UMR", "Self-funded plan TPAs", "commercial"),
]


_GROUP_KINDS = {group: kind for _pattern, group, kind in PAYER_RULES}


def normalize_payer(name: str | None) -> tuple[str, str]:
    """Return (payer_group, kind) for an 835 payer name. A group's own name is that group: read by the rules for payers' names, one
    Medicare contractor's group came out as "Medicare (other)", and so did the Medicare supplements' (29 Dec 2026)."""
    if not name:
        return ("Unknown", "other")
    if name in _GROUP_KINDS:
        return name, _GROUP_KINDS[name]
    u = name.upper()
    for pattern, group, kind in PAYER_RULES:
        if re.search(pattern, u):
            return (group, kind)
    return (name.strip().title(), "other")


# Medicaid plans named by a brand without the word Medicaid: the large companies' Medicaid managed care plans and the
# states' own names for their Medicaid programs. The payer name rules read the company's name in such a brand as its
# commercial plan; on a plan's own claims the filing indicator (MC) tells (payer_group_kind), but a name an 835 gives as the
# payer to bill next (NM1*PR), or a plan's name alone, has no filing indicator. Only names that mean a Medicaid plan (or a
# plan for people on both Medicare and Medicaid, whose members are Medicaid members) whatever else the company sells: a
# company's name alone (Molina, CareSource, Amerigroup, MDwise, Managed Health Services) is not one, since the same name
# also sells marketplace or Medicare Advantage plans, and a name that says Medicare or Advantage, or Ambetter (a
# marketplace plan), is not read by this list. Each brand is matched as whole words, one space between them whatever the
# name's spacing (names_medicaid_plan): Medi-Cal only with its hyphen, so the word MEDICAL in a commercial plan's name never
# matches, and Healthy Blue not where a Blue plan names its commercial HMO or PPO products with it (Healthy Blue Living,
# Healthy Blue Outcomes)
MEDICAID_BRANDS = re.compile(
    r"\bAETNA BETTER HEALTH\b|(?:\bUNITED ?HEALTH ?CARE|\bUHC)\W+COMMUNITY PLAN\b|\bHEALTHY HORIZONS\b|"
    r"\bHEALTHY BLUE\b(?! (?:LIVING|OUTCOMES)\b)|"
    r"\bHEALTHKEEPERS PLUS\b|\bPASSPORT HEALTH PLAN\b|\bHOOSIER HEALTHWISE\b|\bHEALTHY INDIANA PLAN\b|"
    r"\bHOOSIER CARE CONNECT\b|\bPATHWAYS FOR AGING\b|\bMEDI-CAL\b|\bMASSHEALTH\b|\bTENNCARE\b|\bSOONERCARE\b|"
    r"\bBADGERCARE\b|\bKANCARE\b|\bMAINECARE\b|\bAHCCCS\b")
_NOT_A_MEDICAID_BRAND = re.compile(r"MEDICARE|ADVANTAGE|AMBETTER")


def names_medicaid_plan(name: str | None) -> bool:
    """Whether a payer's name names a Medicaid plan by itself, with no filing indicator: the payer name rules place it as
    Medicaid (the word Medicaid in any spelling they know), or it is a Medicaid brand (MEDICAID_BRANDS)."""
    u = " ".join(str(name or "").upper().split())      # two spaces or a tab between a brand's words is the same brand
    if not u:
        return False
    if normalize_payer(u)[1] == "medicaid":
        return True
    return bool(MEDICAID_BRANDS.search(u)) and not _NOT_A_MEDICAID_BRAND.search(u)


# A payer's name that names the patient (self pay, cash, no insurance): no payer to bill. One pattern for detection's rules
# (detect.SELF_PAY: the second payer on file, the payer behind an open claim) and the self-audit's second-payer rule
# (selfcheck._cov_secondary), so the two sides can never read the same name two ways. Read on the name with its spaces made
# single (PRIVATE PAY)
SELF_PAY = re.compile(r"SELF|PATIENT|CASH|PRIVATE PAY|NO INSURANCE|UNINSURED", re.I)


def payer_kind_from_cfi(cfi: str | None, default: str) -> str:
    """Refine kind with the claim filing indicator (CLP06)."""
    if cfi == "16":
        return "medicare_advantage"
    if cfi in ("MA", "MB"):
        return "medicare"
    if cfi == "MC":
        return "medicaid"
    if cfi in ("CH", "TV"):
        return "tricare"
    if cfi == "VA":
        return "va"
    return default


# --------------------------------------------------------------------------- place of service
# CLP08 place-of-service codes that Medicare (and payers that follow it) pay at the facility rate.
FACILITY_POS = {"02", "19", "21", "22", "23", "24", "26", "31", "34", "41", "42", "51", "52", "53", "56", "61"}


def pos_class(pos: str | None) -> str:
    """'facility' when the claim's place of service is paid at the facility rate, else 'office'."""
    return "facility" if (pos or "") in FACILITY_POS else "office"


# --------------------------------------------------------------------------- which plan an item is
# One payer group can hold plans with different windows: Anthem's Medicaid plans in Kentucky and in Indiana, the Federal
# Employee Program inside Anthem's commercial group, Oxford and the other payers the name rules do not know whose claims
# carry Medicare's filing indicator. What tells them apart is what the remittance or the 837 carries: the plan (the 835's
# contract class, REF*CE), the payer's name and id, the claim filing indicator (CLP06), the state a plan's or a payer's
# name gives, the denial's reason (CARC) and whether the line was paid. appeal_rule, filing_rule and corrected_rule take
# them as optional keyword arguments (rule_facts reads them off an item, a line or a claim), so every call site keeps
# working without them. A rule that needs a fact the item does not carry is passed over: an item that does not say which
# plan it is gets the shorter window, and the label of that window says so. 'carcs' is every denial reason an item carries
# beside its top one (a whole claim denied CO-96 on two lines and CO-50 on a third): appeal_rule then dates the item by the
# shortest of their windows and keeps the longest last day (_together; fx-windows review r2-2). 'code' is the item's
# procedure code where it has one (an office visit's level is a coding matter for Anthem: ANTHEM_EM_LEVEL).
PLAN_FACTS = ("plan", "payer_name", "payer_id", "cfi", "state", "carc", "paid", "carcs", "code")

# The VA's community care networks: claims go out under these payer ids, and EMA and the 837s name the network after its
# administrator ('Optum Unitedhealth Care'), whose name the rules read as UnitedHealthcare's administered plans. Where a
# claim carries one of these ids, the VA's windows apply whatever group its name gave (A17 review a17-r1-3, fx-windows).
# detect.VA_PAYER_IDS and ema_reports.VA_PAYER_IDS hold the same ids (tests/test_fx_windows.py checks they agree).
VA_PAYER_IDS = frozenset({"VACCN", "TWVACCN"})
VA_GROUP = ("VA Community Care", "va")


# A company's Medicaid plan under a name the payer name rules place only as "a Medicaid plan" (EMA's '<company> Medicaid <program>'): the group its
# remittances give it (payer_group_kind, filed MC), so one plan has one limit whichever file names it. Only the companies the tables below hold
# limits of: Anthem's and WellCare's plans keep their own group by their names already
_COMPANY_MEDICAID = ((re.compile(r"^(?:UNITED ?HEALTH ?CARE|UHC)\b"), "UnitedHealthcare Medicaid"), (re.compile(r"^HUMANA\b"), "Humana Medicaid"),
                     (re.compile(r"^AETNA\b"), "Aetna Medicaid"))


def _by_payer_id(grp: str, kind: str, f: dict) -> tuple[str, str]:
    """The group and kind a window is looked up by: the VA's network where the claim carries its payer id, the company's own Medicaid plan where
    only the plan's name tells it from the other Medicaid plans, else the ones given."""
    if str(f.get("payer_id") or "").strip().upper() in VA_PAYER_IDS:
        return VA_GROUP
    if grp == "Medicaid (other)":
        name = " ".join(str(f.get("payer_name") or "").upper().split())
        return next((g for company, g in _COMPANY_MEDICAID if company.search(name)), grp), kind
    return grp, kind


def rule_kind(group: str | None) -> str | None:
    """The kind the payer rules (PAYER_RULES) give a payer group; None for a group no rule names."""
    global _RULE_KINDS
    if _RULE_KINDS is None:
        _RULE_KINDS = {g: k for _p, g, k in PAYER_RULES}
    return _RULE_KINDS.get(group or "")


_RULE_KINDS: dict[str, str] | None = None


US_STATES = {
    "ALABAMA": "AL", "ALASKA": "AK", "ARIZONA": "AZ", "ARKANSAS": "AR", "CALIFORNIA": "CA", "COLORADO": "CO", "CONNECTICUT": "CT",
    "DELAWARE": "DE", "DISTRICT OF COLUMBIA": "DC", "FLORIDA": "FL", "GEORGIA": "GA", "HAWAII": "HI", "IDAHO": "ID", "ILLINOIS": "IL",
    "INDIANA": "IN", "IOWA": "IA", "KANSAS": "KS", "KENTUCKY": "KY", "LOUISIANA": "LA", "MAINE": "ME", "MARYLAND": "MD",
    "MASSACHUSETTS": "MA", "MICHIGAN": "MI", "MINNESOTA": "MN", "MISSISSIPPI": "MS", "MISSOURI": "MO", "MONTANA": "MT",
    "NEBRASKA": "NE", "NEVADA": "NV", "NEW HAMPSHIRE": "NH", "NEW JERSEY": "NJ", "NEW MEXICO": "NM", "NEW YORK": "NY",
    "NORTH CAROLINA": "NC", "NORTH DAKOTA": "ND", "OHIO": "OH", "OKLAHOMA": "OK", "OREGON": "OR", "PENNSYLVANIA": "PA",
    "RHODE ISLAND": "RI", "SOUTH CAROLINA": "SC", "SOUTH DAKOTA": "SD", "TENNESSEE": "TN", "TEXAS": "TX", "UTAH": "UT",
    "VERMONT": "VT", "VIRGINIA": "VA", "WASHINGTON": "WA", "WEST VIRGINIA": "WV", "WISCONSIN": "WI", "WYOMING": "WY"}
# the longest names first, so WEST VIRGINIA is not read as VIRGINIA
_STATE_RE = re.compile(r"\b(" + "|".join(sorted(US_STATES, key=len, reverse=True)) + r")\b")


def plan_state(plan: str | None = None, payer_name: str | None = None) -> str | None:
    """The state (its two-letter code) the plan's name (the 835's contract class, which for Anthem's Medicaid plans starts
    with KENTUCKY, INDIANA or IN) or else the payer's name (a plan 'OF KENTUCKY') names; None when neither names one. Only
    KY and IN have rules of their own: a plan of another state is told apart from one that names no state, so its item can
    say which it is (deadlines review r1-9)."""
    for text in (plan, payer_name):
        u = " ".join(str(text or "").upper().split())
        if not u:
            continue
        # the state's code after 'of' ('<plan> Medicaid of Ky', as EMA names a plan) names it too (fx-windows)
        if re.search(r"\bKENTUCKY\b|\bOF KY\b", u) or u.startswith("KY "):
            return "KY"
        # (and Indiana's own Medicaid programs, by which its managed care plans are named: Hoosier Healthwise, Hoosier Care
        # Connect and PathWays for Aging; the Healthy Indiana Plan names the state itself)
        if re.search(r"\bINDIANA\b|\bHOOSIER\b|\bPATHWAYS FOR AGING\b|\bOF IN\b", u) or u.startswith("IN "):
            return "IN"
        m = _STATE_RE.search(u)
        if m:
            return US_STATES[m.group(1)]
    return None


def rule_facts(item=None, **over) -> dict:
    """The plan facts of an item (a finding), an 835 line or a claim, as appeal_rule's, filing_rule's and corrected_rule's
    keyword arguments: its plan (the contract class), the payer's name and id, the claim filing indicator, the denial's
    reason (CARC), whether the line was paid (None when not known), and where the item has them its procedure code
    ('code') and every denial reason it carries ('carcs', from a call site). `over` sets or replaces any of them."""
    get = item.get if item is not None and hasattr(item, "get") else (lambda _k, d=None: d)
    plan = get("plan") or get("contract_class") or ""
    plan = plan.strip() if isinstance(plan, str) else ""
    paid = get("paid_cents")
    facts = {"plan": plan or None, "payer_name": get("payer_name"), "payer_id": get("payer_id"),
             "cfi": get("claim_filing_indicator"), "carc": get("carc"),
             "paid": None if paid is None else int(paid or 0) > 0}
    if get("carcs"):
        facts["carcs"] = get("carcs")
    if get("procedure_code"):
        facts["code"] = get("procedure_code")
    facts.update({k: v for k, v in over.items() if k in PLAN_FACTS})
    return facts


def _carc_of(code) -> str:
    """A reason code as the rules hold it: 'CO-50', 'co 50' and '50' are all '50'."""
    s = str(code or "").strip().upper()
    m = re.match(r"^(?:CO|PR|OA|PI|CR)\s*-?\s*(\S+)$", s)
    return m.group(1) if m else s


def _facts(kw: dict) -> dict:
    """A call's plan facts, with the state the plan's or the payer's name gives where none is passed. An unknown keyword
    is refused, so a misspelt fact fails at once instead of quietly giving the shorter window."""
    bad = sorted(set(kw) - set(PLAN_FACTS))
    if bad:
        raise TypeError(f"unknown plan facts: {', '.join(bad)}")
    f = dict(kw)
    if not f.get("state"):
        f["state"] = plan_state(f.get("plan"), f.get("payer_name"))
    carcs = f.get("carcs")
    if carcs and not isinstance(carcs, (str, bytes)):
        f["carcs"] = frozenset(c for c in (_carc_of(x) for x in carcs) if c)
    elif carcs:
        f["carcs"] = frozenset({_carc_of(carcs)} - {""})
    return f


def _fits(r: dict, grp: str, kind: str, f: dict) -> bool:
    """Whether a window rule applies to this payer group and kind with these facts. Each of a rule's conditions ('plan': a
    pattern on the plan's name, 'plan_state': the state the plan's own name gives (never the payer's: an 835 comes from the
    local plan that processed the claim, whoever's member it is) is one of these, 'state', 'other_state': a state the item
    names that is none of these, 'carcs': the denial's reason is one of these, 'other_carcs': it is known and none of
    these, 'code': a pattern on the procedure code, 'paid', 'cfi') needs its fact: a fact the item does not carry fails the
    condition."""
    if not re.search(r["match"], grp) or (r.get("kinds") is not None and kind not in r["kinds"]):
        return False
    if "plan" in r and not re.search(r["plan"], str(f.get("plan") or "").upper()):
        return False
    if "plan_state" in r and plan_state(f.get("plan")) not in r["plan_state"]:
        return False
    if "state" in r and f.get("state") != r["state"]:
        return False
    if "other_state" in r and (not f.get("state") or f.get("state") in r["other_state"]):
        return False
    carc = str(f.get("carc") or "")
    if "carcs" in r and carc not in r["carcs"]:
        return False
    if "other_carcs" in r and (not carc or carc in r["other_carcs"]):
        return False
    if "code" in r and not re.search(r["code"], str(f.get("code") or "").strip().upper()):
        return False
    if "paid" in r and f.get("paid") is not r["paid"]:
        return False
    if "cfi" in r and str(f.get("cfi") or "") not in r["cfi"]:
        return False
    return True


def _public(r: dict, **extra) -> dict:
    """The rule as the call sites read it: days (the length in days, for a caller that counts days; a window in months or
    to a year's end is longer or equal), label, source, verified, months, year_end, receipt_days, legal, since and before
    (a window that applies from an effective date, and the one before it), no_appeal (and no_appeal_step, the words of the
    work a no-appeal payer takes instead; takeback_step, what it still takes for a payment it took back once its window to
    dispute that has closed), cob (how the payer counts a claim it gets as the second payer:
    second_claim_window), and the clock, its date-of-service alternative (or_dos), resubmit_denials, the earliest date, the
    longer windows its label names beside the one it uses ('longer': LONGER_WINDOWS), or
    the words of the payer's own process for the letter and the next step ('process', 'channel') where the rule has them."""
    out = {k: r[k] for k in ("days", "label", "source", "verified")}
    out.update(months=r.get("months"), year_end=r.get("year_end"), receipt_days=int(r.get("receipt_days") or 0), legal=r.get("legal"),
               since=r.get("since"), before=_public(r["before"]) if r.get("before") else None, no_appeal=bool(r.get("no_appeal")),
               no_appeal_step=r.get("no_appeal_step"), takeback_step=r.get("takeback_step"), cob=r.get("cob"))
    # (second_days: the days a payer gives for its second level, from its answer to the first)
    for k in ("clock", "or_dos", "resubmit_denials", "crossover", "process", "channel", "agreement", "longer", "second_days"):
        if k in r:
            out[k] = r[k]
    out.update(extra)
    return out


# --------------------------------------------------------------------------- a longer window the remittance cannot confirm
# Some payers have two windows, and the remittance does not say which one covers an item. The rules below use the shorter one and
# say so in their label, so nothing is planned too late; but an item past it is filed as expired while the longer one may be open.
# Each window here is one a rule's own label names (the rule's 'longer' lists it): how long it runs, what it can cover, the one fact
# that decides it and how a biller finds that out, in the words the lists, the drawer, the export and Ask share
# (states.longer_words). It moves no date: an expired item is marked with the day it ends, and a person checks the plan first.
#   window: its length, read as a rule's is (window_end), from the day the rule's own window opened; the name of another window the
#     rule itself holds ('or_dos', which runs from the date of service); or, with 'like', the window the same payer's own rule for
#     a plan of that state gives, so its length is written once
#   kinds, states: the kinds of plan, and the state the plan or the payer names (None: it names none)
#   about: the items it is for: 'rate', a payment below the payer's rate (RATE_DISPUTES); 'unknown denial', a refusal whose reason
#     is not known (NO_REASON_CARCS). Any item the rule dates, without it
#   process: what goes to the payer, as states.windows names it ('appeal', a dispute; 'corrected'; 'first_filing', the claim itself)
#   name, letter: the window in a few words and the sentence of the payer's letter, once a person has checked that it covers the item
#   insured: that check says the plan is fully insured, so its letter asks for nothing as a self-funded plan's would (appeals._closing)
RATE_DISPUTES = frozenset({"UNDERPAID_VS_OWN_RATE", "SECOND_RATE", "MPPR_EXCESS", "PROVIDER_RATE_GAP", "OLD_FEE_SCHEDULE"})
NO_REASON_CARCS = frozenset({"", "A1"})        # A1 says only that the claim or service was denied: its reason is in a remark, if anywhere
_BY_ADDRESS = "Medicaid goes by the state the patient lives in: look at the address in EMA, or at the member's card."
LONGER_WINDOWS: dict[str, dict] = {
    # commercial plans only: a Medicare Advantage plan runs by Medicare's rules, not by a state's insurance law, and its card would
    # read as "fully insured" to anyone who looked
    "aetna_insured": {
        "name": "Aetna's 2 years for a fully insured plan",
        "window": {"months": 24}, "kinds": ("commercial",), "states": (None, "KY", "IN"), "process": "appeal",
        "past": "the 180 days Aetna gives most plans", "if": "this plan is fully insured", "gives": "Aetna gives 2 years", "check": "the plan",
        "how": "Look at the back of the member's card: a self-funded plan says it is administered by Aetna. Or call the number on it. "
               "The 2 years are for Kentucky (participating providers) and Indiana.",
        "letter": "The member's plan is fully insured, and Aetna takes a dispute under such a plan within 2 years in Kentucky (participating "
                  "providers) and Indiana, its state exceptions to the 180-day filing standard.", "insured": True},
    "humana_ky_rate": {
        "name": "Humana's 24 months for a contracted-rate dispute in Kentucky",
        "window": {"months": 24}, "kinds": ("medicaid",), "states": (None, "KY"), "about": "rate", "process": "appeal",
        "past": "the 120 days Humana's Kentucky Medicaid plan gives an appeal",
        "if": "this is that plan and the dispute is about the contracted rate", "gives": "it has 24 months", "check": "the plan",
        "how": _BY_ADDRESS + " The 24 months are for a payment below the contracted rate, not for a denial.",
        "letter": "This is a contracted-rate dispute, which Humana Healthy Horizons in Kentucky takes within 24 months."},
    "wellcare_ky_payment": {
        "name": "WellCare of Kentucky's 24 months for a claim payment appeal",
        "window": {"months": 24}, "kinds": ("medicaid",), "states": ("KY",), "about": "unknown denial", "process": "appeal",
        "past": "the days WellCare of Kentucky gives most denials",
        "if": "it refused this for late filing, bundling, an unlisted code or a non-covered code", "gives": "it gives 24 months",
        "check": "the reason", "how": "RemitWatch has no reason for this denial. Look the claim up in WellCare's portal, or call and ask why it was refused.",
        "letter": "This is a claim payment appeal, which WellCare of Kentucky takes within 24 months."},
    "anthem_ky": {
        "name": "the window of Anthem's Kentucky Medicaid plan",
        "window": {"like": "KY"}, "kinds": ("medicaid",), "states": (None,), "process": "appeal",
        "past": "the 60 days Anthem's Indiana Medicaid plan gives", "if": "this is Anthem's Kentucky Medicaid plan", "gives": "it gives longer",
        "check": "the plan", "how": _BY_ADDRESS,
        "letter": "This is a payment appeal to Anthem's Kentucky Medicaid plan, inside the window that plan gives (its provider manual and KRS 205.534)."},
    "anthem_ky_claim": {
        "name": "the limit of Anthem's Kentucky Medicaid plan for a claim",
        "window": {"like": "KY"}, "kinds": ("medicaid",), "states": (None,), "process": "first_filing",
        "past": "the 90 days from the service Anthem's Indiana Medicaid plan gives a claim", "if": "this is Anthem's Kentucky Medicaid plan",
        "gives": "it takes a claim for longer", "check": "the plan", "how": _BY_ADDRESS},
    "indiana_denied": {
        "name": "Indiana Medicaid's 180 days from the service for a denied claim",
        "window": "or_dos", "kinds": ("medicaid",), "states": (None, "IN"), "process": "corrected",
        "past": "the 60 days Indiana Medicaid gives to change a paid claim", "if": "it paid nothing on this claim",
        "gives": "it takes a corrected claim for 180 days from the service", "check": "the claim",
        "how": "Look the claim up in the state's portal: it was denied, or paid in part."},
}


# --------------------------------------------------------------------------- appeal windows
# Days from the remittance (EOP) date to file the first-level dispute, per the payer's published provider manual, the
# regulation or the statute. `verified` is True only where the wording was read in the primary source (docs/RESEARCH_SUMMARY.md
# lists the sources and their words). A participation agreement can set a different period, so every deadline shown by
# the dashboard is an estimate. A window the payer states in months or years ("months") is counted in calendar months to
# the same day of the month (window_end); one that runs to the end of a later year ("year_end") ends on its December 31;
# "days" is then the shortest length the window can have, for a caller that counts days.
#
# The practice bills the large Medicare Advantage plans (Humana, UnitedHealthcare, Anthem) and Ambetter as a contracted
# (participating) provider: their volume and their contracted payments say so. A provider that is not contracted has a
# shorter window (60 days from receipt of the notice, 42 CFR 422.582(b)); the labels name it, the dates do not use it.
#
# KRS 205.534(1)(d)1, as amended by 2026 Ky. Acts ch. 179 (effective April 14, 2026): every Kentucky Medicaid managed care
# plan must let a provider "file any grievance or appeal related to the reduction or denial of the claim within one hundred
# twenty (120) days of confirmed receipt of a notification from the managed care organization that payment for a submitted
# claim has been reduced or denied". The statute counts from the notice of the denial, so the window applies by the date of
# the denial (the remittance): a remittance dated on or after April 14, 2026 has it, an earlier one the plan's own window.
# Receipt is presumed 5 days after the remittance, as the product presumes for Medicare (42 CFR 405.942(a)(1)), so the
# plan's last day is 125 days after the remittance; the plan's own shorter window stays the safe date.
KRS_205_534_SINCE = "2026-04-14"
KY_MCO_LEGAL = {"days": 125}
KY_MCO_WORDS = ("since April 14, 2026 Kentucky law lets a provider appeal a reduced or denied claim 'within one hundred twenty (120) days "
                "of confirmed receipt' of the notice (KRS 205.534(1)(d)1), counted here from the remittance plus 5 days for receipt")
KRS_SOURCE = "KRS 205.534(1)(d)1 (2026 Ky. Acts ch. 179, effective April 14, 2026)"
NONCONTRACTED_MA = ("A provider not contracted with the plan asks for a reconsideration within 60 calendar days of receipt of the "
                    "organization determination, presumed 5 days after its date (42 CFR 422.582(b)), with a waiver of liability")
# WellCare of Kentucky's Medicaid plan has two appeal clocks (its 2026 Medicaid Quick Reference Guide and 2025-2026 manual).
# CLAIM PAYMENT APPEALS, 24 months from the EOP: 'claim denials for issues related to untimely filing, incidental
# procedures, unlisted procedure codes and non-covered codes'. CLINICAL APPEALS, 60 calendar days: a denial 'for lack of
# prior authorization, services exceeding the authorization, insufficient documentation or late notification ... Anything
# else related to authorization, or medical necessity'. The reasons below are the claim-payment ones (untimely filing 29;
# incidental and bundled 97, B15, 234, 236; non-covered 96, 204, 167); every other or unknown reason gets the clinical
# window, the shorter, with the statute's 120 days from receipt as its last day (deadlines review r1-3)
WELLCARE_KY_PAYMENT_CARCS = frozenset({"29", "97", "B15", "234", "236", "96", "204", "167"})
# the clinical ones the guide names, for the label and the tests: authorization 15, 39, 62, 197, 198, 243, 288; medical
# necessity 50, 55, 56, 150, 151, 152; documentation 226, 251, 252, B12; late notification 210
WELLCARE_KY_CLINICAL_CARCS = frozenset({"15", "39", "62", "197", "198", "243", "288", "50", "55", "56", "150", "151", "152",
                                        "226", "251", "252", "B12", "210"})
# a clinical decision: not medically necessary (50), experimental or investigational (55, 56). Anthem's Claim Payment
# Dispute 'does not apply to appeals regarding a clinical decision denial' (its 2026 manuals, Claim Payment Disputes); its
# clinical appeal is for a claim 'denied as not medically necessary or experimental/investigational' (Clinical Appeals)
ANTHEM_CLINICAL_CARCS = frozenset({"50", "55", "56"})
# a denial a medical policy's clinical criteria can give, and a coding edit or the contract can give too: the level,
# frequency or length of service the information submitted does not support (150, 151, 152) and the rest of the product's
# medical-necessity and documentation class (detect.MEDNEC_CARCS: a diagnosis not covered 167, adjusted by the diagnosis
# B22, coverage guidelines not met 272 and B5, not documented B12, the place of service 58, a review organization's
# findings 216, denied A1). The remittance does not say which made it, so the item is worked by the clinical appeal's
# window and kept open to the payment dispute's (fx-windows review r2-4)
MAYBE_CLINICAL_CARCS = frozenset({"150", "151", "152", "167", "B22", "272", "B5", "B12", "58", "216", "A1"})
# An office visit's level the information does not support (CARC 150 on an evaluation and management code, 99202 to 99499)
# is Anthem's coding review, not a clinical decision: 'Prior to payment, Anthem may review E&M Claims to determine, in
# accordance with correct coding requirements and/or reimbursement policy as applicable, whether the E&M code level
# submitted is higher than the E&M code level supported on the Claim' (its 2026 manuals, Evaluation and Management (E&M)
# Services), and the Claim Payment Dispute covers 'Claim code editing issues' (fx-windows review r2-4)
ANTHEM_EM_LEVEL = r"^99(?:20[2-9]|2[1-9]\d|[34]\d\d)$"
MEDICAL_NECESSITY_CARCS = ANTHEM_CLINICAL_CARCS | MAYBE_CLINICAL_CARCS
# A BlueCard member's plan, by the 835's plan name (its contract class): BlueCard's own words ('ITS HOST', 'BLUECARD',
# 'BLUE CARD'), or a name that starts with the two-letter code of a state other than Kentucky and Indiana ('GA ... PPO').
# A plan that spells out another state's name is found by its state (the rows' other_state).
ANTHEM_HOME_PLAN = (r"\bITS\b|\bHOST\b|\bBLUE ?CARD\b|^\s*(?:"
                    + "|".join(sorted(set(US_STATES.values()) - {"KY", "IN"})) + r")\b")
# Anthem's own member: the 835's plan names Kentucky or Indiana. A plan that names no state does not say whose member it
# is: Anthem's plans and other Blue plans give their products the same names, and members of other states' plans carry
# them too (fx-windows review r1-1, r2-6). The payer's name is not read for it: the local plan sends the 835 for its own
# members and BlueCard members alike.
ANTHEM_OWN_STATES = ("KY", "IN")
ANTHEM_CLINICAL_SOURCE = ("Anthem Blue Cross and Blue Shield Kentucky Commercial Provider Manual (2026, v1 effective September 1, 2026 and "
                          "v2 effective March 1, 2027) and Indiana Provider Manual (2026, v1 effective August 1, 2026), Clinical Appeals, "
                          "Claim Payment Disputes and BlueCard Members")
ANTHEM_BLUECARD_CLINICAL = (
    "Anthem commercial, a BlueCard member's clinical denial (not medically necessary or experimental/investigational; the plan is "
    "another Blue plan's): such appeals 'are the responsibility of the Blue Plan ... (the Member's Home Plan)', and 'if the appeal "
    "relates to a Claim denial, and the Provider or Facility did not receive this information from the Member's Home Plan', 'a "
    "Claim Payment Dispute should be submitted ... to the local Anthem Plan', two years from the EOP: the last day. The clinical "
    "appeal's 180 days from the remittance are the date shown, since the Home Plan's own directions can be that short")
ANTHEM_MAYBE_CLINICAL = (
    "Anthem commercial, a denial a medical policy's clinical criteria or a coding edit can give (the level, frequency or length of "
    "service; a diagnosis or a coverage guideline; the records; the place of service): the remittance does not say which made it. A "
    "clinical decision of Anthem's own member takes a clinical appeal within 180 calendar days of the notice, the date shown here, "
    "counted from this remittance; a coding edit, a payment issue or a BlueCard member's denial goes in the Claim Payment Dispute, two "
    "years from the EOP, the last day used")
# (No 'initial' or 'original' in this label or the others that keep the dispute's two years: states.first_denial counts a
# window whose label says so from the service's first denial with the same reason, which would move the dispute's last day
# earlier for a denial repeated on a later remittance.)
# The words of the payer's own process for the next step and the appeal letter (story._appeal_channel and
# appeals._process read 'channel' and 'process' where a rule has them): a clinical appeal is not a Claim Payment Dispute
# (fx-windows review r2-3)
ANTHEM_CLINICAL_PROCESS = ("This is a clinical appeal of a decision that the service was not medically necessary or was experimental "
                           "or investigational, filed within the one hundred eighty (180) calendar days the Anthem provider manual allows "
                           "from receipt of Anthem's initial decision (Clinical Appeals); the Claim Payment Dispute process does not apply "
                           "to a clinical decision denial.")
ANTHEM_CLINICAL_CHANNEL = ("File it with Anthem as a clinical appeal, the way its provider manual's Clinical Appeals section says, with "
                           "the records that show the service was needed, attaching the packet's PDF: not as a Claim Payment Dispute, "
                           "which does not apply to a clinical decision.")
ANTHEM_EITHER_PROCESS = ("This is an appeal of a denial that may rest on a clinical decision: if the member is Anthem's own, it is a "
                         "clinical appeal, filed within the one hundred eighty (180) calendar days the Anthem provider manual allows "
                         "from receipt of Anthem's initial decision (Clinical Appeals); otherwise it is a Claim Payment Reconsideration, "
                         "the first step of the Claim Payment Dispute process, which a BlueCard member's claim denial takes at the local "
                         "Anthem plan when the member's Home Plan gave no directions of its own.")
ANTHEM_EITHER_CHANNEL = ("Check on Availity whether the member is Anthem's own or another Blue plan's (BlueCard) and what the denial "
                         "rests on. A clinical decision of Anthem's own member goes as a clinical appeal within 180 days of the notice, "
                         "with the records; otherwise file it on Availity as a Claim Payment Dispute (Claims & Payments > Disputes). "
                         "Attach the packet's PDF.")
GEHA_MATCH = r"(?i)^(geha\b|government employees (health|hospital) association)"
MHBP_MATCH = r"(?i)^(mhbp\b|mail ?handlers\b)"
# the company behind a Medicare Advantage contract number a remittance gives for the right plan (CMS's own numbers): only those a source
# confirms. H5253: UnitedHealthcare's own plan documents carry it (uhc.com, Summary of Benefits H5253-024-000, searched 29 Dec 2026)
MA_CONTRACTS: dict[str, str] = {"H5253": "UnitedHealthcare Medicare Advantage"}
FEP_PLAN = r"FEDERAL EMPLOYEE"
# the Federal Employee Program reaches the practice through Anthem (the 835's contract class names it); Anthem's provider
# manual, not the member's brochure, sets a participating provider's limits for it (deadlines reviews r1-1, r2-3, r2-4).
# Its rows reach Anthem's group and a payer named for the program itself (normalize_payer keeps an unknown name as its
# group: 'Federal Employee Program', 'Fep Blue'); another payer's remittance keeps its own payer's windows whatever plan
# words it carries (Medicare's, TRICARE's, a Medicaid plan's)
FEP_GROUP = r"^(?:Anthem / BCBS$|Federal Employee Program\b|Fep\b)"
FEHBP_MANUAL = ("Anthem Blue Cross and Blue Shield Kentucky Provider Manual (2026, v1 and v2) and Indiana Provider Manual (2026), "
                "Submission of Claims under the FEHBP and PSHBP")
KY_FFS_NO_APPEAL_STEP = ("send a corrected or new claim within 12 months of the date of service (907 KAR 1:673); Kentucky Medicaid "
                         "takes no appeal of an ordinary claim denial (907 KAR 1:671)")
# and what can still go for a payment it took back, past its 30 days to dispute that (the owner's decision of 22 Dec 2026,
# question 1: such a takeback stays on the list until the claim's own limit, states.takeback_routes)
KY_FFS_TAKEBACK_STEP = "a corrected or new claim can be paid within 12 months of the date of service (907 KAR 1:673)"
# a payer the name rules do not know (its group is its own name) whose claims carry Medicare's filing indicator (MA, MB):
# payer_group_kind calls it Medicare, but it is not Medicare, and Medicare's windows are not its own
NOT_MEDICARE_ITSELF = r"^(?!Medicare\b|Railroad Medicare\b)"

APPEAL_RULES: list[dict] = [
    # The Federal Employee Program, which the practice bills through Anthem as a participating provider. Anthem's provider
    # manual sets the provider's dispute: its Claim Payment Dispute ('Contractual payment issues', 'Disagreements over reduced
    # or zero-paid Claims', 'Claim code editing issues', 'Timely filing issues') has 'a minimum of two (2) years from the issue
    # date of the EOP', with no exception for the FEP; it 'does not apply to appeals regarding a clinical decision denial'
    # (not medically necessary, experimental), which go through the FEP's disputed claims process: a reconsideration 'within
    # 6 months from the date of the notice' (5 CFR 890.105(b)(1)), the member's, or the provider's for the member with written
    # consent. 180 days stays the safe date (deadlines review r2-4). A denial that may rest on a clinical decision or on a
    # coding edit (MAYBE_CLINICAL_CARCS) keeps the dispute's two years as its last day, as Anthem's commercial rows below do
    # (fx-windows review r2-4).
    {"match": FEP_GROUP, "plan": FEP_PLAN, "kinds": None, "carcs": ANTHEM_CLINICAL_CARCS, "days": 180, "verified": False, "legal": {"months": 6},
     "label": "Federal Employee Program, a clinical denial (not medically necessary or experimental): 180 days used as a safe date; Anthem's "
              "Claim Payment Dispute 'does not apply to appeals regarding a clinical decision denial', and the FEP's disputed claims process "
              "takes a reconsideration 'within 6 months from the date of the notice' (5 CFR 890.105(b)(1)), filed for the member with "
              "the member's written consent",
     "source": "Anthem Blue Cross and Blue Shield Kentucky Provider Manual (2026 v2), Claim Payment Disputes and Clinical Appeals; "
               "5 CFR 890.105(b)(1) (eCFR as of 2026-11-24); 2026 Service Benefit Plan brochure RI 71-005, Section 8"},
    {"match": FEP_GROUP, "plan": FEP_PLAN, "kinds": None, "carcs": MAYBE_CLINICAL_CARCS, "days": 180, "verified": False, "legal": {"years": 2},
     "label": "Federal Employee Program, a denial that may be a clinical denial or a coding edit (the level, frequency or length of service; a "
              "diagnosis or a coverage guideline; the records; the place of service): the remittance does not say which. A clinical decision "
              "goes through the FEP's disputed claims process, a reconsideration 'within 6 months from the date of the notice' (5 CFR "
              "890.105(b)(1)), filed for the member with the member's written consent; a coding edit goes in Anthem's Claim Payment Dispute, "
              "'a minimum of two (2) years from the issue date of the EOP', the last day used. 180 days is the date shown",
     "source": "Anthem Blue Cross and Blue Shield Kentucky Provider Manual (2026 v2), Claim Payment Disputes and Clinical Appeals; "
               "5 CFR 890.105(b)(1) (eCFR as of 2026-11-24)"},
    {"match": FEP_GROUP, "plan": FEP_PLAN, "kinds": None, "days": 180, "verified": False, "legal": {"years": 2},
     "label": "Federal Employee Program: 180 days used as a safe date. A provider's Claim Payment Dispute (a contractual payment issue, a "
              "reduced or zero-paid claim, a coding edit, timely filing) has 'a minimum of two (2) years from the issue date of the EOP' "
              "in Anthem's provider manual, which makes no exception for the FEP: that is the last day used. The member's own "
              "reconsideration is due within 6 months of the denial notice (5 CFR 890.105(b)(1)); the FEP's provider dispute period is "
              "not confirmed",
     "source": "Anthem Blue Cross and Blue Shield Kentucky Provider Manual (2026 v2), Claim Payment Disputes; 5 CFR 890.105(b)(1) "
               "(eCFR as of 2026-11-24)"},
    # A clinical decision (not medically necessary, experimental or investigational) of Anthem's own member is appealed as a
    # clinical appeal, not by the Claim Payment Dispute below, which 'does not apply to appeals regarding a clinical decision
    # denial'. The manuals count the 180 days from receipt of the notice: the remittance's date is the safe date, and receipt
    # presumed 5 days after it (as for KRS 205.534 above) the last day. A BlueCard member (another Blue plan's, the Home
    # Plan's) is not Anthem's: the Home Plan decides a clinical appeal, and a claim denial the provider appeals without the
    # Home Plan's directions goes to the local plan as a Claim Payment Dispute (the manuals, BlueCard Members), two years from
    # the EOP. Only a plan that names Kentucky or Indiana shows the member is Anthem's own (ANTHEM_OWN_STATES): a BlueCard
    # plan (ANTHEM_HOME_PLAN, or a plan or payer of another state), a plan that names no state and a denial whose plan is
    # not known (EMA's) keep the clinical appeal's 180 days as the date shown (the Home Plan's directions can be that short)
    # and the dispute's two years as the last day: a guess never makes an item expire early (fx-windows, reviews r1-1 and
    # r2-6). A denial that may rest on a clinical decision or a coding edit (MAYBE_CLINICAL_CARCS) has the same two dates
    # for any member (review r2-4). 'process' and 'channel' are the words of the route for the letter and the next step.
    {"match": r"^Anthem / BCBS$", "kinds": {"commercial", "supplement", "other"}, "carcs": ANTHEM_CLINICAL_CARCS, "plan": ANTHEM_HOME_PLAN,
     "days": 180, "verified": True, "legal": {"years": 2}, "label": ANTHEM_BLUECARD_CLINICAL, "source": ANTHEM_CLINICAL_SOURCE,
     "process": ANTHEM_EITHER_PROCESS, "channel": ANTHEM_EITHER_CHANNEL},
    {"match": r"^Anthem / BCBS$", "kinds": {"commercial", "supplement", "other"}, "carcs": ANTHEM_CLINICAL_CARCS, "other_state": ("KY", "IN"),
     "days": 180, "verified": True, "legal": {"years": 2}, "label": ANTHEM_BLUECARD_CLINICAL, "source": ANTHEM_CLINICAL_SOURCE,
     "process": ANTHEM_EITHER_PROCESS, "channel": ANTHEM_EITHER_CHANNEL},
    {"match": r"^Anthem / BCBS$", "kinds": {"commercial", "supplement", "other"}, "carcs": ANTHEM_CLINICAL_CARCS, "plan_state": ANTHEM_OWN_STATES,
     "days": 180, "verified": True, "legal": {"days": 185},
     "label": "Anthem commercial, a clinical appeal of Anthem's own member (the plan names Kentucky or Indiana; a claim 'denied as not "
              "medically necessary or experimental/investigational'): 'Providers and Facilities have one hundred eighty (180) calendar days "
              "to file a clinical appeal from the date they receive notice of Anthem's initial decision'. The Claim Payment Dispute's two "
              "years 'does not apply to appeals regarding a clinical decision denial'. Counted here from the remittance; the last day "
              "presumes the notice was received 5 days after it",
     "source": ANTHEM_CLINICAL_SOURCE, "process": ANTHEM_CLINICAL_PROCESS, "channel": ANTHEM_CLINICAL_CHANNEL},
    {"match": r"^Anthem / BCBS$", "kinds": {"commercial", "supplement", "other"}, "carcs": ANTHEM_CLINICAL_CARCS,
     "days": 180, "verified": True, "legal": {"years": 2},
     "label": "Anthem commercial, a clinical denial (not medically necessary or experimental/investigational) whose member's home plan is "
              "not known (the remittance names no plan, or a plan that names no state, which Anthem's own members and other Blue plans' "
              "members share): Anthem's own member has 180 calendar days from the notice to file a clinical appeal, the date shown here, "
              "counted from the remittance; a BlueCard member's (another Blue plan's) denial goes to the local Anthem plan as a Claim "
              "Payment Dispute, two years from the EOP, the last day used until the home plan is known",
     "source": ANTHEM_CLINICAL_SOURCE, "process": ANTHEM_EITHER_PROCESS, "channel": ANTHEM_EITHER_CHANNEL},
    {"match": r"^Anthem / BCBS$", "kinds": {"commercial", "supplement", "other"}, "carcs": frozenset({"150"}), "code": ANTHEM_EM_LEVEL,
     "days": 730, "months": 24, "verified": True, "legal": {"years": 2},
     "label": "Anthem commercial, an office visit's level the information submitted does not support: 'Anthem may review E&M Claims to "
              "determine, in accordance with correct coding requirements and/or reimbursement policy as applicable, whether the E&M code "
              "level submitted is higher than the E&M code level supported on the Claim', a coding matter for the Claim Payment Dispute "
              "('Claim code editing issues'): a Claim Payment Reconsideration within two years of the EOP issue date",
     "source": "Anthem Blue Cross and Blue Shield Kentucky Commercial Provider Manual (2026, v1 and v2) and Indiana Provider Manual (2026), "
               "Evaluation and Management (E&M) Services and Claim Payment Disputes"},
    {"match": r"^Anthem / BCBS$", "kinds": {"commercial", "supplement", "other"}, "carcs": MAYBE_CLINICAL_CARCS,
     "days": 180, "verified": True, "legal": {"years": 2}, "label": ANTHEM_MAYBE_CLINICAL, "source": ANTHEM_CLINICAL_SOURCE,
     "process": ANTHEM_EITHER_PROCESS, "channel": ANTHEM_EITHER_CHANNEL},
    {"match": r"^Anthem / BCBS$", "kinds": {"commercial", "supplement", "other"}, "days": 730, "months": 24, "verified": True, "legal": {"years": 2},
     "label": "Anthem commercial: Claim Payment Reconsideration within two years of the EOP issue date; "
              "Claim Payment Appeal within 90 days of the reconsideration decision",
     "source": "Anthem Blue Cross and Blue Shield Kentucky Commercial Provider Manual, effective September 1, 2026, Claim Payment Disputes"},
    {"match": r"^Anthem", "kinds": {"medicare_advantage"}, "days": 120, "verified": True,
     "label": "Anthem Medicare Advantage: reconsideration within 120 days of the date on the EOP; appeal within 30 days of the "
              "reconsideration letter. A provider not contracted with the plan asks for a reconsideration of a denial 'within 65 calendar "
              "days from the remittance notification' instead, with a waiver of liability (guidebook 7.2)",
     "source": "Anthem Blue Cross and Blue Shield Medicare Advantage Provider Guidebook, edition of January 1, 2027, 5.3 and 7.2"},
    {"match": r"^Anthem", "kinds": {"medicaid"}, "state": "KY", "days": 90, "verified": True, "since": KRS_205_534_SINCE, "legal": KY_MCO_LEGAL,
     "label": "Anthem Kentucky Medicaid: payment appeal within 90 calendar days of the remittance date (its Kentucky Medicaid manual); "
              + KY_MCO_WORDS,
     "source": "Anthem Blue Cross and Blue Shield Kentucky Medicaid Provider Manual, payment appeals; " + KRS_SOURCE,
     "before": {"days": 90, "verified": True, "source": "Anthem Blue Cross and Blue Shield Kentucky Medicaid Provider Manual, payment appeals",
                "label": "Anthem Kentucky Medicaid: payment appeal within 90 calendar days of the remittance date (a denial before "
                         "April 14, 2026, when KRS 205.534's 120 days began)"}},
    {"match": r"^Anthem", "kinds": {"medicaid"}, "state": "IN", "days": 60, "verified": True,
     "label": "Anthem Indiana Medicaid: a claim dispute 'must be received by Anthem within 60 calendar days from the date on the EOB'; an "
              "appeal of its answer within 60 calendar days of that answer",
     "source": "Anthem Blue Cross and Blue Shield (Indiana Medicaid), IHCP Works 2026: Top denials and quick tips, October 2026"},
    {"match": r"^Anthem", "kinds": {"medicaid"}, "other_state": ("KY", "IN"), "days": 60, "verified": False,
     "label": "Anthem Medicaid: the remittance names a plan of another state than Kentucky or Indiana; that plan's windows are not "
              "checked, so Indiana's shorter one is used: a claim dispute within 60 calendar days from the date on the EOB",
     "source": "Anthem (Indiana Medicaid), IHCP Works 2026: Top denials and quick tips (the other state's plan not checked)"},
    {"match": r"^Anthem", "kinds": {"medicaid"}, "days": 60, "verified": True,
     "label": "Anthem Medicaid: the remittance does not say whether this is Anthem's Kentucky or its Indiana Medicaid plan, so the "
              "shorter window is used: Indiana's claim dispute within 60 calendar days from the date on the EOB (Kentucky: a payment "
              "appeal within 90 days, and at least 120 days from receipt since April 14, 2026)",
     "source": "Anthem (Indiana Medicaid), IHCP Works 2026: Top denials and quick tips; Anthem Kentucky Medicaid Provider Manual; " + KRS_SOURCE,
     "longer": ("anthem_ky",)},
    {"match": r"^(UnitedHealthcare|UHC)(?! Integrated)", "kinds": None, "days": 365, "months": 12, "verified": True, "legal": {"months": 12},
     "label": "UnitedHealthcare: reconsideration and appeal together within 12 months of the original EOB or PRA (one window for both steps). "
              "On a Medicare Advantage plan, a provider not contracted with it has 60 days from receipt of the notice instead (42 CFR 422.582(b))",
     "source": "UnitedHealthcare Administrative Guide 2026, chapter 10 (revised May 13, 2026); uhcprovider.com appeals page"},
    {"match": r"^(UMR|Optum|Surest|UHC Integrated)", "kinds": None, "days": 365, "months": 12, "verified": False, "legal": {"months": 12},
     "label": "UnitedHealthcare-administered plan: 12 months from the original EOB or PRA, as for UnitedHealthcare",
     "source": "UnitedHealthcare Administrative Guide 2026 (the plan's own rules not checked)"},
    # an Indiana Medicaid managed care plan no row of its own covers (Anthem's has its own above): the plan's dispute window
    # is not checked; 60 days, the shortest known (Anthem's Indiana plan, the program's own administrative review), is used,
    # which is also the window an Indiana plan's name was given while it was read as the program itself (fx-windows)
    {"match": r"^(?!Medicaid (?:IN|KY)$)", "kinds": {"medicaid"}, "state": "IN", "days": 60, "verified": False,
     "label": "Indiana Medicaid managed care plan: the plan's own dispute window is not checked; 60 days from the remittance is used, the "
              "window Anthem's Indiana plan gives ('within 60 calendar days from the date on the EOB') and the program gives for its own "
              "administrative review",
     "source": "Anthem (Indiana Medicaid), IHCP Works 2026: Top denials and quick tips; IHCP Provider Reference Module, Claim "
               "Administrative Review and Appeals (the plan's own manual not checked)"},
    {"match": r"^Humana", "kinds": {"medicaid"}, "days": 120, "verified": False,
     "label": "Humana Medicaid: 120 days used. Humana Healthy Horizons in Kentucky takes an appeal of a denial or reduction within 120 days "
              "(KRS 205.534) and a contracted-rate dispute within 24 months; the Indiana plan allows 60 days. The remittance does not say which plan",
     "source": "Humana Healthy Horizons in Kentucky appeals page (2026) and KRS 205.534; Humana Healthy Horizons in Indiana provider manual (2026)",
     "longer": ("humana_ky_rate",)},
    {"match": r"^Humana", "kinds": {"medicare_advantage"}, "days": 540, "months": 18, "verified": True, "legal": {"months": 18},
     "label": "Humana: claim dispute within 18 months of receiving the original claim determination (counted here from the remittance date). "
              + NONCONTRACTED_MA,
     "source": "Humana Provider Manual 2026 (773902ALL0725), claims disputes, for all products; 42 CFR 422.582(b) (eCFR as of 2026-11-24)"},
    {"match": r"^Humana", "kinds": None, "days": 540, "months": 18, "verified": True, "legal": {"months": 18},
     "label": "Humana: claim dispute within 18 months of receiving the original claim determination (counted here from the remittance date)",
     "source": "Humana Provider Manual 2026 (773902ALL0725), claims disputes, for all products"},
    {"match": r"^WellCare", "kinds": {"medicaid"}, "state": "KY", "carcs": WELLCARE_KY_PAYMENT_CARCS, "days": 730, "months": 24,
     "verified": True, "legal": {"months": 24},
     "label": "WellCare of Kentucky Medicaid: a claim payment appeal ('claim denials for issues related to untimely filing, incidental "
              "procedures, unlisted procedure codes and non-covered codes') 'within 24 months of the date on the EOP'",
     "source": "WellCare of Kentucky 2026 Medicaid Quick Reference Guide, Claim Payment Appeals; 2025-2026 Kentucky Medicaid Provider "
               "Manual, Claim Payment Appeals"},
    {"match": r"^WellCare", "kinds": {"medicaid"}, "state": "KY", "days": 60, "verified": True, "since": KRS_205_534_SINCE, "legal": KY_MCO_LEGAL,
     "label": "WellCare of Kentucky Medicaid: a clinical appeal 'within 60 calendar days of a claims denial for lack of prior authorization, "
              "services exceeding the authorization, insufficient documentation or late notification', or anything related to "
              "authorization or medical necessity (its 2026 Quick Reference Guide); " + KY_MCO_WORDS + ". A claim payment appeal of an "
              "untimely filing, bundling or non-covered code denial has 24 months; where the denial's reason is none of those or not known, "
              "the shorter window is used",
     "source": "WellCare of Kentucky 2026 Medicaid Quick Reference Guide, Clinical Appeals; 2025-2026 Kentucky Medicaid Provider Manual, "
               "Provider Appeals Process; " + KRS_SOURCE,
     "longer": ("wellcare_ky_payment",),
     "before": {"days": 60, "verified": True, "source": "WellCare of Kentucky 2025-2026 Kentucky Medicaid Provider Manual, Provider Appeals Process",
                "label": "WellCare of Kentucky Medicaid: an appeal within 60 calendar days of the denial (a denial before April 14, 2026, "
                         "when KRS 205.534's 120 days began)"}},
    {"match": r"^(?!Medicaid KY$)", "kinds": {"medicaid"}, "state": "KY", "days": 120, "verified": True, "since": KRS_205_534_SINCE,
     "legal": KY_MCO_LEGAL,
     "label": "Kentucky Medicaid managed care plan: the plan's own window is not checked; " + KY_MCO_WORDS + ". The date shown is "
              "120 days from the remittance",
     "source": KRS_SOURCE,
     "before": {"days": 90, "verified": False, "source": "conservative default for a Medicaid managed care plan",
                "label": "Kentucky Medicaid managed care plan: 90 days is the conservative default for a denial before April 14, 2026 "
                         "(the plan's own window is not checked)"}},
    {"match": r"^Medicaid IN$", "kinds": {"medicaid"}, "days": 60, "verified": True,
     "label": "Indiana Medicaid (fee-for-service): 'Requests for administrative review must be filed within 60 calendar days of notification "
              "of claim payment or denial' (the date on the RA); an appeal of the review's decision within 15 calendar days of it",
     "source": "IHCP Provider Reference Module, Claim Administrative Review and Appeals (published March 24, 2026), Introduction"},
    {"match": r"^Medicaid KY$", "kinds": {"medicaid"}, "days": 30, "verified": True, "legal": {"days": 35}, "no_appeal": True,
     "no_appeal_step": KY_FFS_NO_APPEAL_STEP, "takeback_step": KY_FFS_TAKEBACK_STEP,
     "label": "Kentucky Medicaid (fee-for-service) takes no appeal of an ordinary claim denial: its dispute resolution, 'within thirty (30) "
              "calendar days of the date the notice was received', is only for the department's own determinations (an overpayment to "
              "repay, a sanction, payments withheld: 907 KAR 1:671 Sections 8 and 9). A denied claim is fixed by a corrected or new "
              "claim within 12 months of the date of service (907 KAR 1:673). A dispute is counted here from the remittance plus 5 days "
              "for receipt",
     "source": "907 KAR 1:671 Sections 8(1) and 9(4) (certified effective September 24, 2026); 907 KAR 1:673 Section 2(1)(b)"},
    # Aetna's dispute page covers its commercial and Medicare plans only; its Medicaid plans (Aetna Better Health) and the
    # supplement group are not on it (deadlines review r1-6)
    {"match": r"^Aetna", "kinds": {"commercial"}, "days": 180, "verified": True, "second_days": 60,
     "label": "Aetna: 'File your reconsideration within 180 calendar days of the initial claim decision'; an appeal within 60 days of the "
              "reconsideration decision. For a fully insured plan Aetna allows 2 years in Kentucky (participating providers) and Indiana; "
              "the remittance does not say whether the plan is fully insured, so the shorter window is used",
     "source": "Aetna, Health care professionals: Disputes and appeals overview; Dispute & appeal process: state exceptions to filing "
               "standard (read 2026-11-26)",
     "longer": ("aetna_insured",)},
    # the same 180 days, without the two years a state's insurance law gives an employer's insured plan: Medicare's rules run this one
    {"match": r"^Aetna", "kinds": {"medicare_advantage"}, "days": 180, "verified": True, "second_days": 60,
     "label": "Aetna Medicare Advantage: 'File your reconsideration within 180 calendar days of the initial claim decision'; an appeal within "
              "60 days of the reconsideration decision",
     "source": "Aetna, Health care professionals: Disputes and appeals overview, for its commercial and Medicare plans (read 2026-11-26)"},
    {"match": r"^Aetna", "kinds": {"medicaid"}, "days": 90, "verified": False, "legal": {"days": 180},
     "label": "Aetna Medicaid (Aetna Better Health): the remittance does not say the plan's state and the plan's own window is not checked; "
              "90 days, the Medicaid default, is the safe date, and Aetna's 180 days for its other plans the last day used",
     "source": "conservative default for a Medicaid managed care plan; Aetna, Disputes and appeals overview (commercial and Medicare plans)"},
    {"match": r"^Cigna", "kinds": None, "days": 180, "verified": False,
     "label": "Cigna: payment review within 180 days of the initial payment or denial",
     "source": "Cigna reference guide (as reported in research)"},
    {"match": r"(?i)^champ\s*-?\s*va", "kinds": None, "days": 365, "months": 12, "verified": True, "legal": {"months": 12},
     "label": "CHAMPVA: a request for reconsideration 'within one year of the date of the initial determination' (38 CFR 17.277(b); one "
              "year also under 38 CFR 3.2500(a)(1)); a review by VA within 90 days of that decision",
     "source": "38 CFR 17.277(b) and 3.2500(a)(1) (eCFR as of 2026-11-24)"},
    # The VA's community care network: no source for its reconsideration window in this region was found (the A17 research,
    # this unit). 90 days, the default used for the VA, stays the date shown; the last day is 12 months, the window of the
    # UnitedHealthcare-administered plans whose administrator runs the network here, which these claims had while their
    # name decided their group: telling them apart by the payer id must not close one earlier on a guess (fx-windows
    # review r2-8)
    {"match": r"^VA Community Care$", "kinds": {"va"}, "days": 90, "verified": False, "legal": {"months": 12},
     "label": "VA Community Care Network: the network's reconsideration window for this region is not confirmed (no source found). 90 days "
              "from the denial is the date shown; 12 months, the window of the UnitedHealthcare-administered plans whose administrator runs "
              "the network, is the last day used, so an item is not closed early on a window nobody has confirmed",
     "source": "not confirmed: no source for the network's reconsideration window was found; UnitedHealthcare Administrative Guide 2026 "
               "for the 12 months"},
    # GEHA's brochure speaks to the member; no GEHA provider source was read, so its 6 months is the member's own window, used
    # as the last day (a provider files it for the member with written consent), and not confirmed for a network provider
    {"match": GEHA_MATCH, "kinds": None, "days": 180, "verified": False, "legal": {"months": 6},
     "label": "GEHA (Federal Employees Health Benefits): 'Write to us within 6 months from the date of our decision' (5 CFR 890.105(b)(1)), "
              "the member's own request, which a provider files for the member with written consent; the date shown is 180 days, the last "
              "day 6 months; then OPM's review within 90 days. A network provider's own dispute period is not confirmed",
     "source": "2026 GEHA Benefit Plan brochure RI 71-006, Section 8, step 1; 5 CFR 890.105(b)(1) (eCFR as of 2026-11-24)"},
    {"match": r"(?i)^oxford", "kinds": None, "days": 365, "months": 12, "verified": True, "legal": {"months": 12},
     "label": "Oxford (UnitedHealthcare): 'file your reconsideration and/or appeal request of an administrative claim determination within "
              "12 months (or as required by law or your Agreement) from the date of the original EOB or PRA' (one window for both steps)",
     "source": "2026 UnitedHealthcare Administrative Guide, Oxford commercial supplement, Claim reconsideration (p. 336)"},
    {"match": NOT_MEDICARE_ITSELF, "kinds": {"medicare"}, "days": 120, "receipt_days": 5, "verified": False, "legal": {"days": 125},
     "label": "This payer is not Medicare itself, though its claims carry Medicare's filing indicator: its own window is not known, so "
              "Medicare's redetermination window is used as the shorter one (120 days from receipt of the remittance, 125 from its date)",
     "source": "42 CFR 405.942 as a stand-in; the payer's own rules not checked"},
]
# The payer's own limit where the due date shown is a safer, earlier one (the answer key compared each window with its
# document): Medicare's 120 days run from the receipt of the remittance, presumed 5 days after it (42 CFR 405.942: 125
# days from the remittance); CMS's 2026 guidance gives Medicare Advantage reconsiderations 65 days; a window in months or
# years ends on the same calendar day (18 months is not 540 days, two years across a leap day is 731). The safe date stays
# the item's due date; the legal one is shown beside it ("file by <due>; the payer's limit is <legal>").
APPEAL_LEGAL_DEFAULTS: dict[str, dict] = {"medicare": {"days": 125}, "medicare_advantage": {"days": 65}}
FEP_LEGAL = {"months": 6}           # federal employee plans: 6 months (5 CFR 890.105)
APPEAL_DEFAULTS: dict[str, tuple[int, str]] = {
    "medicare": (120, "Medicare Part B: redetermination within 120 days of receipt of the remittance (42 CFR 405.942), which is presumed "
                      "received 5 days after its date (405.942(a)(1)), so the date shown is 125 days after the remittance"),
    "medicare_advantage": (60, "Medicare Advantage: contracted providers follow the plan manual; 60 days is the conservative default"),
    "medicaid": (90, "Medicaid managed care: 90 days is the conservative default; check the plan manual"),
    "commercial": (180, "Commercial plans: 180 days is the common default (also the ERISA minimum for a member appeal)"),
    "supplement": (180, "Supplement plans: 180 days default"),
    "tricare": (90, "TRICARE: 90 days from the date of the EOB"),
    "va": (90, "VA Community Care: 90 days from the denial"),
    "other": (180, "Default 180 days"),
}
# 42 CFR 405.942(a)(1): a Medicare Part B redetermination is due 120 days from receipt of the notice of initial determination,
# and the notice (the remittance) is presumed received 5 calendar days after its date
MEDICARE_RECEIPT_DAYS = 5
APPEAL_DEFAULT_RECEIPT = {"medicare": MEDICARE_RECEIPT_DAYS}


# A claim fixed and sent again (a corrected claim, or for Medicare Part B a reopening) runs on its own clock, which is
# not the appeal window: some payers count from the date of service, others from the original remittance. Only rules
# read in the payer's own manual or the regulation are listed; for other payers the filing limit in the participation
# agreement applies, and the finding keeps the appeal window with a note saying so.
# (what traditional Medicare says of a claim it will not decide on: it returned it as unprocessable, or the claim came on paper. No appeal goes, and a
# new claim mends either, whatever reason stands beside the remark. The weekly check reads it too)
NEW_CLAIM_ONLY = frozenset({"MA130", "M117"})
CORRECTED_RULES: list[dict] = [
    {"match": r"^Medicare|^Railroad Medicare", "kinds": {"medicare"}, "rarc": "MA130", "days": 365, "months": 12, "clock": "dos", "verified": True,
     "label": "Medicare Part B: a claim returned as unprocessable (MA130) is fixed by sending a new claim within 1 calendar year of the date of service (42 CFR 424.44)",
     "source": "42 CFR 424.44; WPS, How to correct a rejected claim"},
    {"match": r"^Medicare|^Railroad Medicare", "kinds": {"medicare"}, "rarc": "M117", "days": 365, "months": 12, "clock": "dos", "verified": True,
     "label": "Medicare Part B: a claim refused for coming on paper (M117) has no appeal (MA44). Like one returned as unprocessable (MA130) it is fixed by a new "
              "claim, sent electronically, within 1 calendar year of the date of service (42 CFR 424.44)",
     "source": "42 CFR 424.32(d) and 424.44; the remarks' own words"},
    {"match": r"^Medicare|^Railroad Medicare", "kinds": {"medicare"}, "clerical": True, "days": 365, "months": 12, "clock": "remit", "verified": True,
     "label": "Medicare Part B takes no corrected claims: ask for a reopening (a clerical error, including a wrong or missing modifier) within 1 year of the initial determination (42 CFR 405.980)",
     "source": "42 CFR 405.980(b); CMS Claims Processing Manual ch. 34 sec. 10.4; CGS reopening and redetermination job aid, December 2025"},
    {"match": r"^Medicare|^Railroad Medicare", "kinds": {"medicare"}, "days": 120, "receipt_days": MEDICARE_RECEIPT_DAYS, "clock": "remit",
     "verified": True, "legal": {"days": 125},
     "label": "Medicare Part B: information or records the claim lacked go in a redetermination within 120 days of receipt of the remittance "
              "(42 CFR 405.942; presumed received 5 days after its date, so 125 days after it); a reopening takes no documents",
     "source": "42 CFR 405.942; CGS reopening and redetermination job aid, December 2025 (documentation is not reviewed in a reopening)"},
    # The 'Claim Disputes and Corrected Claims' tip sheet this rule cited could not be found (the A17 research, A17 product
    # finding 19, and this unit: Humana's how-to page no longer carries it): the manual's claim limit dates the corrected
    # claim, not confirmed for one (fx-windows)
    {"match": r"^Humana", "kinds": {"medicare_advantage"}, "days": 365, "months": 12, "clock": "dos", "verified": False,
     "label": "Humana Medicare Advantage: a corrected claim within 1 year of the date of service, the manual's limit for a claim ('Medicare "
              "lines of business: 1 year from date of service', unless the agreement says otherwise). The manual sets no corrected-claim "
              "window of its own, and the tip sheet earlier cited for one was not found",
     "source": "Humana 2026 Provider Manual for physicians, hospitals and healthcare providers (773902ALL0725-A), claims submission"},
    {"match": r"^Humana", "kinds": {"medicaid"}, "days": 365, "clock": "dos", "verified": False,
     "label": "Humana Medicaid: corrected claim within 365 days of the date of service, the Kentucky plan's rule; the remittance does not say "
              "whether the member is in the Kentucky or the Indiana plan, and the Indiana plan's limit is not checked",
     "source": "Humana Healthy Horizons in Kentucky provider manual, 2025"},
    {"match": r"^Anthem", "kinds": {"medicare_advantage"}, "days": 365, "clock": "dos", "verified": True,
     "label": "Anthem Medicare Advantage: corrected claim within 365 days of the date of service, if the original claim was sent on time",
     "source": "Anthem Medicare Advantage provider guidebook (effective January 1, 2027); Anthem corrected claims reimbursement policy"},
    {"match": r"^Anthem", "kinds": {"medicaid"}, "state": "KY", "days": 365, "clock": "dos", "verified": True,
     "label": "Anthem Kentucky Medicaid: a corrected claim 'when received within the applicable timely filing requirements of the original "
              "claim': 365 days from the date of service",
     "source": "Anthem Blue Cross and Blue Shield Medicaid (Kentucky) Reimbursement Policy G-16001, Corrected Claims (last approved 08/28/2023)"},
    # A participating provider's FEP claims, corrected ones included, go within the agreement's filing limit (Anthem's provider
    # manual); the brochure's December 31 is the member's own deadline (deadlines reviews r1-1, r2-3)
    {"match": FEP_GROUP, "plan": FEP_PLAN, "kinds": None, "days": 90, "clock": "dos", "verified": False, "agreement": True,
     "label": "Federal Employee Program (Anthem): a corrected claim goes within the filing limit in the participation agreement, counted from "
              "the date of service: FEP claims go 'within the timeframe listed in the Provider or Facility Agreement', and 'Any rejected "
              "Claims must be corrected and resubmitted within the timely filing period'. The agreement's number is not on file: the date "
              "shown is the common 90 days",
     "source": FEHBP_MANUAL + "; the same manual, Claims Filing Tips, Proof of Timely Filing"},
    # the 90 days is the guide's example of an agreement's limit, not the practice's own number (deadlines review r1-8)
    {"match": r"^(UnitedHealthcare|UHC)(?! Integrated)", "kinds": None, "days": 90, "clock": "dos", "verified": False,
     "agreement": True,
     "label": "UnitedHealthcare: a corrected claim must reach it within the participation agreement's filing limit, counted from the date of "
              "service ('This number of days also applies to submission of corrected claims'). The agreement's number is not on file: "
              "the date shown uses the guide's own example, 90 days",
     "source": "2026 UnitedHealthcare Administrative Guide, chapter 10, Timely filing of corrected claims (PDF revised May 13, 2026)"},
    {"match": r"(?i)^oxford", "kinds": None, "days": 365, "months": 12, "clock": "remit", "verified": True,
     "label": "Oxford (UnitedHealthcare): corrected information goes in a reconsideration 'within 12 months (or as required by law or your "
              "Agreement) from the date of the original EOB or PRA'",
     "source": "2026 UnitedHealthcare Administrative Guide, Oxford commercial supplement, Claim reconsideration (p. 336)"},
    {"match": r"^WellCare", "kinds": {"medicaid"}, "state": "KY", "days": 365, "months": 12, "clock": "dos", "verified": True,
     "label": "WellCare of Kentucky Medicaid: 'Providers must submit claims (initialed, corrected and voided) within 12 months' of the date "
              "of service; corrected and voided claims 'are subject to timely claims submission'",
     "source": "WellCare of Kentucky 2025-2026 Kentucky Medicaid Provider Manual, Timely Claims Submission; Corrected or Voided Claims"},
    # crossover: a claim billed to Medicare first may also go within 6 months of Medicare's adjudication (907 KAR 3:005); detection
    # dates it where Medicare's remittance for the same bill and day is on file (deadlines review r1-5)
    {"match": r"^Medicaid KY$", "kinds": {"medicaid"}, "days": 365, "months": 12, "clock": "dos", "verified": True,
     "crossover": {"kinds": ("medicare",), "months": 6},
     "label": "Kentucky Medicaid (fee-for-service): a corrected or new claim, since 'Claims shall be submitted for payment within twelve (12) "
              "months of the date the service was rendered' (907 KAR 1:673); a claim billed to Medicare first may also go 'Within six (6) "
              "months of the Medicare adjudication date' if that is later (907 KAR 3:005)",
     "source": "907 KAR 1:673 Section 2(1)(b) (certified effective September 24, 2026); 907 KAR 3:005 Section 1 (amended effective July 16, 2026)"},
    # resubmit_denials: the program wants every denial its claim information caused corrected and sent again as a new claim
    # before an administrative review (IHCP, 'For Claim Denials'), so a denial's item stays workable inside this window
    # whatever its route (deadlines review r2-6)
    {"match": r"^Medicaid IN$", "kinds": {"medicaid"}, "paid": False, "days": 180, "clock": "dos", "verified": True, "resubmit_denials": True,
     "label": "Indiana Medicaid (fee-for-service): 'a denied claim that is resubmitted with corrected information is considered to be an "
              "initial claim and, as such, is subject to the 180-day timely filing limit', counted from the date of service; a denial "
              "caused by the claim's information is corrected and sent again before any administrative review",
     "source": "IHCP Provider Reference Module, Claim Submission and Processing (version 8.6, published November 24, 2026), Section 11; "
               "Claim Administrative Review and Appeals (March 24, 2026), For Claim Denials"},
    {"match": r"^Medicaid IN$", "kinds": {"medicaid"}, "paid": True, "days": 60, "clock": "remit", "verified": True,
     "label": "Indiana Medicaid (fee-for-service): a paid claim's adjustment or replacement 'must be filed within 60 days of notification of "
              "the claim's disposition' (the date on the RA)",
     "source": "IHCP Provider Reference Module, Claim Administrative Review and Appeals (March 24, 2026), Steps Taken Prior to the "
               "Administrative Review Process"},
    # not known whether the line was paid: the earlier of the two windows, 60 days from the RA or 180 days from the service
    # (corrected_window dates both; deadlines review r1-7)
    {"match": r"^Medicaid IN$", "kinds": {"medicaid"}, "days": 60, "clock": "remit", "or_dos": {"days": 180}, "verified": True,
     "label": "Indiana Medicaid (fee-for-service): a paid claim's adjustment or replacement 'must be filed within 60 days of notification of "
              "the claim's disposition' (the date on the RA); a denied claim corrected is a new claim within 180 days of the service. The "
              "remittance does not say which this line is, so the earlier of the two dates is used",
     "source": "IHCP Provider Reference Module, Claim Administrative Review and Appeals (March 24, 2026), Steps Taken Prior to the "
               "Administrative Review Process; Claim Submission and Processing (November 24, 2026), Section 11",
     "longer": ("indiana_denied",)},
    {"match": r"^Tricare", "kinds": {"tricare"}, "days": 365, "months": 12, "clock": "dos", "verified": True,
     "label": "TRICARE: a claim returned for more information goes back 'no later than the later of' one year after the service or 90 days "
              "from the date it was returned (32 CFR 199.7(d)(1))",
     "source": "32 CFR 199.7(d)(1) (eCFR as of 2026-11-24)"},
]
AGREEMENT_FILING_NOTE = (" For a corrected claim the filing limit in the participation agreement applies instead, counted from the date of "
                         "service; it can be much shorter (often 90 days) and is not confirmed here.")

# What a Medicare Part B reopening can fix: a clerical error, such as a wrong or missing modifier or code. Information or
# records the claim lacked go in a redetermination, because a reopening takes no documents.
# A line cut in part as bundled (part_cut) is one where a modifier was missing from its pair (states.medicare_reopening asks it), and
# a drug billed at a token charge (token_drug) one with a wrong billed amount, which Medicare's contractors correct by a reopening.
# A refusal as a duplicate is a clerical error by the regulation's own list (42 CFR 405.980(a)(3)(iii)): of 186 second lesions Medicare had refused
# as the first one's copy, it paid 132 later, nearly all with no new claim, 17 of them more than 120 days after the refusal (1 Jan 2027)
MEDICARE_CLERICAL_SIGNALS = {"EM_BUNDLED_NO_MODIFIER", "EM_BUNDLED_MOD57_MINOR", "DENIED_MISSING_MODIFIER", "DENIED_CODING", "BUNDLED_IN_PART",
                             "DRUG_TOKEN_CHARGE", "DENIED_DUPLICATE_UNPAID"}
MEDICARE_CLERICAL_CARCS = {"4", "5", "6", "11", "146", "181", "182", "199"} | {"18", "B13"}         # a whole claim denied for its codes or modifiers, or as a copy


# the plan asked the patient for something and has no answer yet: it pays or refuses once it has one, so nobody is billed first, and nothing on the
# claim is there to correct
WAITS_FOR_PATIENT = "227"
# ... or it leaves the visit to another kind of insurance, for an injury: at work (19), by somebody's liability (20), in a car (21). Only the
# patient can say whether it was one, so such an answer waits for them as well
INJURY_CARCS = frozenset({"19", "20", "21"})
# reasons that say a paper is missing: one the payer asks for (252, 226), one the claim names that never reached it (163), a wrong one (250), an
# incomplete one (251)
PAPER_CARCS = frozenset({"226", "252", "163", "250", "251"})
# reasons that only restate the payer's price, an earlier payer's part or the patient's share: they refuse nothing
IGNORE_CARCS = {"45", "253", "144", "23", "94", "187", "59", "131", "237", "A2", "P1", "W1", "3", "2", "1"}


def nothing_allowed(charge: int | None, paid: int | None, allowed: int | None, adj) -> bool:
    """Whether the amount a payer prints as allowed says nothing: the whole charge, on a line it paid nothing for, left none of to the patient's
    share and refused, or on the reversal of such a line (`adj`: its reasons, or its claim's where it has none: group, reason and cents). One
    insurer prints it so. It allowed nothing, and the analysis reads nothing (30 Dec 2026: a second lesion refused as a duplicate was on no
    list, and such a line ranked as the day's dearest surgery)."""
    if not charge or paid or allowed != charge:
        return False
    return any(a and rc not in IGNORE_CARCS for _g, rc, a in adj) and not any(a and g == "PR" and rc in ("1", "2", "3") for g, rc, a in adj)


def corrected_rule(payer_group: str | None, payer_kind: str | None, rarcs: str | None = None, signal: str | None = None,
                   carc_code: str | None = None, **facts) -> dict | None:
    """The clock for fixing and resending a claim to this payer: {'days', 'clock' ('dos' or 'remit'), 'label', 'source',
    'verified', ...}, or None when only the participation agreement says. `rarcs` are the remarks on the line and its claim;
    `signal` and the CARC (`carc_code`, or the facts' carc) say whether a Medicare fix is clerical (a reopening) or needs
    records (a redetermination). `facts` (rule_facts) tell one plan of the group from another: an Indiana Medicaid line that
    was paid is adjusted within 60 days of the remittance, a denied one is a new claim within 180 days of the service."""
    grp, kind = payer_group or "", payer_kind or "other"
    f = _facts(facts)
    grp, kind = _by_payer_id(grp, kind, f)
    carc = carc_code or f.get("carc")
    if carc and not f.get("carc"):
        f["carc"] = carc
    if (carc == WAITS_FOR_PATIENT or carc in INJURY_CARCS) and "MA130" not in (rarcs or "") and not _appeal_one(grp, kind, f).get("no_appeal"):
        # no corrected claim goes, so its limit never closes such an item: the day that counts is the payer's window to look at its answer again
        # (30 Dec 2026: a visit whose patient had to answer the plan was past the limit of a claim nobody had to send, and its page disputed it)
        return None
    clerical = signal in MEDICARE_CLERICAL_SIGNALS or (signal == "CLAIM_DENIED_UNPAID" and (carc or "") in MEDICARE_CLERICAL_CARCS)
    for r in CORRECTED_RULES:
        if r.get("rarc") and r["rarc"] not in (rarcs or ""):
            continue
        if r.get("clerical") and not clerical:
            continue
        if _fits(r, grp, kind, f):
            return _public(r)
    return None


def appeal_rule(payer_group: str | None, payer_kind: str | None, plan: str | None = None, **facts) -> dict:
    """Filing window for the first-level dispute: {'days', 'label', 'source', 'verified', 'months', 'receipt_days', 'legal',
    'no_appeal', ...} (its last day: window_end; the payer's own limit: legal_deadline). `plan` (the 835's contract class)
    and `facts` (rule_facts: the payer's name, the denial's reason...) tell one plan of the group from another. Where the
    item carries several denial reasons (`carcs`) whose windows differ, the rule is their windows together (_together):
    the earliest is the date shown and the latest the last day."""
    grp, kind = payer_group or "", payer_kind or "other"
    f = _facts(facts)
    grp, kind = _by_payer_id(grp, kind, f)
    if plan and not f.get("plan"):
        f["plan"] = plan
        if not facts.get("state"):
            f["state"] = plan_state(plan, f.get("payer_name"))
    reasons = sorted(set(f.get("carcs") or ()) | ({_carc_of(f.get("carc"))} - {""}))
    if len(reasons) > 1:
        return _together([_appeal_one(grp, kind, dict(f, carc=c)) for c in reasons])
    if reasons and not f.get("carc"):
        f = dict(f, carc=reasons[0])
    return _appeal_one(grp, kind, f)


def _appeal_one(grp: str, kind: str, f: dict) -> dict:
    """appeal_rule's window for one set of facts (one denial reason)."""
    for r in APPEAL_RULES:
        if _fits(r, grp, kind, f):
            return _public(r)
    days, label = APPEAL_DEFAULTS.get(kind, APPEAL_DEFAULTS["other"])
    return {"days": days, "label": label, "source": "default by payer type", "verified": kind == "medicare", "months": None, "year_end": None,
            "receipt_days": APPEAL_DEFAULT_RECEIPT.get(kind, 0), "legal": APPEAL_LEGAL_DEFAULTS.get(kind), "since": None, "before": None,
            "no_appeal": False, "no_appeal_step": None, "takeback_step": None, "cob": None}


def _span(rule: dict, last: bool = False) -> float:
    """About how many days a rule's window runs (to its last day, with `last`): only to tell a shorter window from a longer
    one; the dates themselves come from window_end and legal_deadline."""
    n = max(float(rule.get("days") or 0), 30.44 * int(rule.get("months") or 0), 365.0 * int(rule.get("year_end") or 0))
    spec = rule.get("legal") if last else None
    if isinstance(spec, dict):
        n = max(n, float(spec.get("days") or 0), 30.44 * (int(spec.get("months") or 0) + 12 * int(spec.get("years") or 0)),
                365.0 * int(spec.get("year_end") or 0))
    return n


def _together(members: list[dict]) -> dict:
    """One window for an item whose denial reasons pick different windows (an Anthem claim denied CO-96 on two lines, the
    two-year payment dispute, and CO-50 on a third, a clinical appeal in 180 days): the date shown is the earliest the
    windows give, so no reason's window passes unseen, and the last day the latest, so no reason's route is closed early
    (window_end, legal_deadline and rule_at read 'members'; fx-windows review r2-2). Its days, label and verified flag are
    the earliest window's, its label naming the longest too."""
    uniq: list[dict] = []
    for m in members:
        if m not in uniq:
            uniq.append(m)
    if len(uniq) == 1:
        return uniq[0]
    shown = min(uniq, key=lambda m: (_span(m), _span(m, True)))
    longest = max(uniq, key=lambda m: (_span(m, True), _span(m)))
    label = shown["label"]
    if longest is not shown:
        label += (". The item carries more than one denial reason: the date shown is the earliest their windows give, and the last day "
                  "the latest: " + longest["label"])
    return dict(shown, label=label, members=uniq)


# --------------------------------------------------------------------------- calendar arithmetic
def add_months(d: date, months: int) -> date:
    """The same day of the month `months` calendar months on, or that month's last day when it has no such day
    (18 months from 2025-08-31 is 2027-02-28; 12 months from 2028-02-29 is 2029-02-28)."""
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


_add_months = add_months           # the name legal_deadline's callers knew


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """The n-th `weekday` (Monday 0) of a month; n = -1 is the last one."""
    if n > 0:
        first = date(year, month, 1)
        return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))
    last = date(year, month, calendar.monthrange(year, month)[1])
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def federal_holidays(year: int) -> frozenset:
    """The legal public holidays of 5 U.S.C. 6103(a) in `year`, and the workday observed in place of one that falls on a
    weekend (the Friday before a Saturday holiday, the Monday after a Sunday one: 5 U.S.C. 6103(b), Executive Order 11582).
    New Year's Day of the next year observed on December 31 is in the set too."""
    days = [date(year, 1, 1), _nth_weekday(year, 1, 0, 3), _nth_weekday(year, 2, 0, 3), _nth_weekday(year, 5, 0, -1),
            date(year, 6, 19), date(year, 7, 4), _nth_weekday(year, 9, 0, 1), _nth_weekday(year, 10, 0, 2), date(year, 11, 11),
            _nth_weekday(year, 11, 3, 4), date(year, 12, 25)]
    out = set(days)
    for d in days:
        if d.weekday() == 5:
            out.add(d - timedelta(days=1))
        elif d.weekday() == 6:
            out.add(d + timedelta(days=1))
    if date(year + 1, 1, 1).weekday() == 5:
        out.add(date(year, 12, 31))
    return frozenset(out)


def next_workday(d: date) -> date:
    """`d`, or the next day that is no Federal nonworkday (a Saturday, a Sunday, a legal public holiday or the workday
    observed in its place): the last day of a period that falls on a nonworkday moves to the next workday (42 CFR 424.44(c)).
    A day the President closes Federal offices on by a one-time order cannot be known in advance and is not counted."""
    while d.weekday() >= 5 or d in federal_holidays(d.year):
        d += timedelta(days=1)
    return d


def _variant(start: str, rule: dict) -> dict:
    """The rule a window that opens on `start` runs by: one that applies from an effective date ('since') gives way to the
    rule before it ('before') for an earlier start."""
    since = rule.get("since")
    if since and rule.get("before") and start < since:
        return rule["before"]
    return rule


def _day(start) -> date | None:
    try:
        return date.fromisoformat(str(start)[:10]) if start else None
    except ValueError:
        return None


def legal_deadline(start: str | None, rule: dict | None) -> str | None:
    """The payer's own limit for a window that starts on `start` (ISO date), from the rule's 'legal' spec ({'days': n},
    {'months': n}, {'years': n} or {'year_end': n}, December 31 of the n-th year after the start's; with 'next_workday',
    a last day on a Federal nonworkday moves to the next workday); None when the rule has none (the due date shown is the
    payer's own limit). For the windows of several denial reasons together (_together): the latest last day of any of
    them."""
    d = _day(start)
    if d is None or not rule:
        return None
    if rule.get("members"):
        lasts = [max(x for x in (window_end(start, m), legal_deadline(start, m)) if x)
                 for m in rule["members"] if window_end(start, m) or legal_deadline(start, m)]
        return max(lasts) if lasts else None
    spec = _variant(d.isoformat(), rule).get("legal")
    if not spec:
        return None
    if spec.get("days"):
        out = d + timedelta(days=int(spec["days"]))
    elif spec.get("year_end"):
        out = date(d.year + int(spec["year_end"]), 12, 31)
    else:
        months = int(spec.get("months") or 0) + 12 * int(spec.get("years") or 0)
        if not months:
            return None
        out = add_months(d, months)
    if spec.get("next_workday"):
        out = next_workday(out)
    return out.isoformat()


# --------------------------------------------------------------------------- a limit nobody confirmed
# Where no source confirms a payer's limit ('verified' false), the day the rules show is a guess by the kind of payer: the day to act by.
# It orders the list and warns; it never closes an item by itself before a year has gone by since the day it counts from, the longest limit
# in common use. Measured on 1 Jan 2027, where the site was run again for days long past: it had given up a second payer's share by such a
# guess (90 days from the visit) on services the payer paid two weeks later, and over three years insurers paid about a third of the second
# claims that reached them 91 days to a year after the visit, and next to none of the later ones. A second payer's year runs from the first
# payer's answer, for nobody could bill it before: of the 31 shares left more than a year after the visit and answered, 24 were paid and one
# was called too late
UNCONFIRMED_SPAN = {"days": 365, "months": 12}
UNCONFIRMED_WHAT = "the longest limit in common use"


def unconfirmed_until(start: str | None, rule: dict | None, since: str | None = None) -> str | None:
    """The day an item dated by a limit nobody confirmed stays open until: a year from `start`, the day that limit counts from, or from `since`
    where that is later (the day the first payer left a second payer its share). None where a source confirms the rule, where the rule's own
    last day is no sooner, and without a day it can read. For the windows of several denial reasons together (_together): the latest of
    theirs."""
    d = _day(start)
    if d is None or not rule:
        return None
    if rule.get("members"):
        return max((x for x in (unconfirmed_until(start, m, since) for m in rule["members"]) if x), default=None)
    rule = _variant(d.isoformat(), rule)
    if rule.get("verified") or rule.get("no_appeal"):
        return None
    late = _day(since)
    year, own = window_end(max(d, late or d).isoformat(), UNCONFIRMED_SPAN), max((x for x in (window_end(start, rule), legal_deadline(start, rule)) if x), default="")
    return year if year and year > own else None


# --------------------------------------------------------------------------- first filing
# The limit for a claim's first filing, counted from the date of service: a claim the payer has no record of (never
# answered, or rejected before it reached the payer) must reach it by then. The rules below were read in the regulation or
# the payer's own manual; every other limit is the common one for the kind of payer and is not confirmed: the
# participation agreement's own limit applies, and it can be shorter.
# "cob" says how a payer counts a claim it gets as the second payer, where its source says (second_claim_window): "dos",
# from the date of service even then (Medicare, CHAMPVA and TRICARE grant a delay by the first payer only as an exception on
# request; GEHA's brochure counts from the year of service); "remit", from the first payer's explanation of benefits
# (Ambetter's coordination of benefits, Anthem's FEP). Where the source is silent, the safe date runs from the date of
# service and the last day from the first payer's remittance, so a guess never makes a second payer's share a loss early.
FILING_RULES: list[dict] = [
    {"match": r"^Medicare|^Railroad Medicare", "kinds": {"medicare"}, "days": 365, "months": 12, "verified": True, "cob": "dos",
     "legal": {"months": 12, "next_workday": True},
     "label": "Medicare Part B: 'no later than the close of the period ending 1 calendar year after the date of service' (42 CFR "
              "424.44(a)(1)); a last day on a Saturday, Sunday or Federal holiday moves to the next workday (424.44(c))",
     "source": "42 CFR 424.44(a)(1) and (c) (eCFR as of 2026-11-24)"},
    {"match": r"^Humana", "kinds": {"medicare_advantage"}, "days": 365, "months": 12, "verified": True,
     "label": "Humana Medicare Advantage: 1 year from the date of service (Humana Provider Manual 2026, claims submission)",
     "source": "Humana Provider Manual 2026"},
    {"match": r"^WellCare", "kinds": {"medicare_advantage"}, "days": 180, "verified": True,
     "label": "Wellcare Medicare Advantage: 'Timely Filing guidelines: 180 days from date of service' (its Kentucky Medicare Quick Reference "
              "Guide, January 2026)",
     "source": "Wellcare, Kentucky Medicare Quick Reference Guide, January 2026"},
    # the payer rules do not know CHAMPVA's names ("CHAMPVA", "CHAMP VA - HAC", "CHAMPVA-HAC MEDICARE CROSSOVER"): their group is the name
    {"match": r"(?i)^champ\s*-?\s*va", "kinds": None, "days": 365, "months": 12, "verified": True, "cob": "dos",
     "label": "CHAMPVA: 'One year after the date of service' (38 CFR 17.276(a)(1)); a first payer's delay is an exception only on a written "
              "request (17.276(b))", "source": "38 CFR 17.276(a)(1) and (b)"},
    {"match": r"^Tricare", "kinds": {"tricare"}, "days": 365, "months": 12, "verified": True, "cob": "dos",
     "label": "TRICARE: claims 'no later than one year after the services are provided' (32 CFR 199.7(d)); a delay by another health "
              "insurance is an exception only on request (199.7(d)(2))",
     "source": "32 CFR 199.7(d) (eCFR as of 2026-11-24)"},
    # Anthem's provider manual, not the member's brochure, sets a participating provider's FEP limit (deadlines reviews r1-1, r2-3)
    {"match": FEP_GROUP, "plan": FEP_PLAN, "kinds": None, "days": 90, "verified": False, "cob": "remit",
     "label": "Federal Employee Program (Anthem): 'All Claims under the FEHBP and PSHBP must be submitted to the Plan for payment within the "
              "timeframe listed in the Provider or Facility Agreement', counted 'from the date of the primary payer's explanation of "
              "benefits' where another payer is first. The agreement's number is not on file: the date shown is the common 90 days for a "
              "participating provider. The brochure's December 31 of the year after the service is the member's own deadline",
     "source": FEHBP_MANUAL + "; 2026 Service Benefit Plan brochure RI 71-005, Section 7"},
    # GEHA's brochure speaks to the member and no GEHA provider source was read: its December 31 is the latest the plan takes
    # any claim, used to date the item so a guess never expires it, and the 90 days a network agreement often sets is named
    {"match": GEHA_MATCH, "kinds": None, "days": 365, "year_end": 1, "verified": False, "earliest": 90, "cob": "dos",
     "label": "GEHA (Federal Employees Health Benefits): its brochure's 'You must submit the claim by December 31 of the year after the year "
              "you received the service' is the member's own deadline and the latest the plan takes a claim; a network provider's own "
              "limit is in its agreement, which is not on file, and it can be 90 days",
     "source": "2026 GEHA Benefit Plan brochure RI 71-006, Section 7, Deadline for filing your claim"},
    # another federal employees' plan with the same December 31, by its brochure and its website; no provider source was read (29 Dec 2026)
    {"match": MHBP_MATCH, "kinds": None, "days": 365, "year_end": 1, "verified": False, "earliest": 90, "cob": "dos",
     "label": "MHBP (Federal Employees Health Benefits): by its brochure the plan has to receive a claim by December 31 of the year after "
              "the year of the service; a network provider's own limit is in its agreement, not confirmed here, and it can be 90 days",
     "source": "2026 MHBP brochure RI 71-007, Section 7; mhbp.com, Frequently Asked Questions (as a web search quotes them, 29 Dec 2026)"},
    {"match": r"^Ambetter", "kinds": None, "days": 90, "verified": True, "legal": {"days": 180}, "cob": "remit",
     "label": "Ambetter: initial claims within 180 calendar days of the date of service for a participating provider and 90 for a "
              "non-participating one (its Kentucky and Indiana 2026 manuals); the date shown is 90 days, the participating limit 180. As "
              "the second payer: 180 (90) days 'from the date of Explanation of Payment from the primary payers'",
     "source": "Ambetter from WellCare of Kentucky Provider and Billing Manual 2026; Ambetter (Indiana) Provider and Billing Manual 2026, Timely Filing"},
    # Anthem's Medicaid plans count a claim they get as the second payer from the other payer's answer: Kentucky's 'time frames
    # for filing a claim will begin on the date of the third party's resolution of the claim', Indiana's 90 days run 'between
    # the other payer's remittance advice (RA) date and the Anthem receipt date' (second_claim_window; fx-windows)
    {"match": r"^Anthem", "kinds": {"medicaid"}, "state": "KY", "days": 365, "verified": True, "cob": "remit",
     "label": "Anthem Kentucky Medicaid: claims 'must be received within 365 calendar days of the date of discharge for inpatient services "
              "and date of service for outpatient services'; as the second payer, 'the time frames for filing a claim will begin on the "
              "date of the third party's resolution of the claim'",
     "source": "Anthem Blue Cross and Blue Shield Kentucky Medicaid Provider Manual, 11.7 Timely Filing"},
    {"match": r"^Anthem", "kinds": {"medicaid"}, "state": "IN", "days": 90, "verified": True, "cob": "remit",
     "label": "Anthem Indiana Medicaid: 'Participating providers have 90 calendar days from the date of service' (nonparticipating ones too); "
              "as the second payer, '90 calendar days between the other payer's remittance advice (RA) date and the Anthem receipt date'",
     "source": "Anthem Blue Cross and Blue Shield (Indiana Medicaid), IHCP Works 2026: Top denials and quick tips, October 2026"},
    {"match": r"^Anthem", "kinds": {"medicaid"}, "other_state": ("KY", "IN"), "days": 90, "verified": False,
     "label": "Anthem Medicaid: the remittance names a plan of another state than Kentucky or Indiana; that plan's limit is not checked, "
              "so Indiana's shorter one is used: 90 calendar days from the date of service",
     "source": "Anthem (Indiana Medicaid), IHCP Works 2026: Top denials and quick tips (the other state's plan not checked)"},
    {"match": r"^Anthem", "kinds": {"medicaid"}, "days": 90, "verified": True, "cob": "remit",
     "label": "Anthem Medicaid: the remittance does not say whether this is Anthem's Kentucky or its Indiana Medicaid plan, so the shorter "
              "limit is used: Indiana's 90 calendar days from the date of service (Kentucky's: 365 days); as the second payer, both count "
              "from the other payer's answer",
     "source": "Anthem (Indiana Medicaid), IHCP Works 2026: Top denials and quick tips; Anthem Kentucky Medicaid Provider Manual",
     "longer": ("anthem_ky_claim",)},
    # the second payer's alternative is the later of the two dates (second_claim_window's 'later'; fx-windows)
    {"match": r"^WellCare", "kinds": {"medicaid"}, "state": "KY", "days": 365, "months": 12, "verified": True, "cob": {"later": {"months": 6}},
     "label": "WellCare of Kentucky Medicaid: 'Providers must submit claims (initialed, corrected and voided) within 12 months (or six months "
              "from the Medicaid or primary insurance payment date, whichever is later) from the date of service'",
     "source": "WellCare of Kentucky 2025-2026 Kentucky Medicaid Provider Manual, Timely Claims Submission"},
    # Indiana Medicaid's managed care plans (Anthem's has its rows above): the program's bulletin sets a plan's limit for a
    # provider in its network, and for one out of it; whether the practice is in each plan's network is not on file, so the
    # in-network 90 days is the date shown and the out-of-network 180 the last day (fx-windows)
    {"match": r"^(?!Medicaid (?:IN|KY)$)", "kinds": {"medicaid"}, "state": "IN", "days": 90, "verified": True, "legal": {"days": 180},
     "label": "Indiana Medicaid managed care plan: 'the timely filing limit on claims for services rendered to members enrolled in managed "
              "care by in-network providers' is 90 days, and 'The managed care claim timely filing limit for out-of-network providers also "
              "remains at 180 calendar days'. The date shown is 90 days from the date of service; the last day, 180, is for a provider "
              "outside the plan's network",
     "source": "IHCP bulletin BT202072 (June 11, 2020), Managed care claim timely filing returns to 90 days"},
    {"match": r"^Medicaid IN$", "kinds": {"medicaid"}, "days": 180, "verified": True,
     "label": "Indiana Medicaid (fee-for-service): claims 'must be originally filed within 180 days of the date of service'; a crossover "
              "claim Medicare or a Medicare Advantage plan paid is not held to it, and a primary payer's late notice moves it to 180 "
              "days from that payer's EOB",
     "source": "IHCP Provider Reference Module, Claim Administrative Review and Appeals (March 24, 2026), Introduction; Claim Submission "
               "and Processing (November 24, 2026), Section 11"},
    {"match": r"^Medicaid KY$", "kinds": {"medicaid"}, "days": 365, "months": 12, "verified": True,
     "label": "Kentucky Medicaid (fee-for-service): 'Claims shall be submitted for payment within twelve (12) months of the date the service "
              "was rendered' (907 KAR 1:673); a claim billed to Medicare first may also go 'Within six (6) months of the Medicare "
              "adjudication date' if that is later (907 KAR 3:005)",
     "source": "907 KAR 1:673 Section 2(1)(b); 907 KAR 3:005 Section 1"},
    {"match": r"", "cfi": {"WC"}, "kinds": None, "days": 45, "verified": True,
     "label": "Workers' compensation (Kentucky): bills are due within 45 days of the treatment (KRS 342.020; 803 KAR 25:096); an Indiana "
              "claim's limit is not checked, so Kentucky's is used",
     "source": "803 KAR 25:096 Section 6 and KRS 342.020"},
    # the VA's community care networks, by their group or (filing_rule's _by_payer_id) by the payer id a claim carries
    {"match": r"^VA Community Care$", "kinds": {"va"}, "days": 180, "verified": True,
     "label": "VA Community Care Network (38 U.S.C. 1703D(b)): a provider 'shall submit to the Secretary a claim for payment for furnishing the hospital care, "
              "medical service, or extended care service not later than 180 days after the date on which the entity or provider furnished' it",
     "source": "38 U.S.C. 1703D(b), Prompt payment standard (VA community care)"},
    {"match": r"(?i)^gallagher bassett", "kinds": None, "days": 45, "verified": True,
     "label": "Workers' compensation (Kentucky): bills are due within 45 days of the treatment (KRS 342.020; 803 KAR 25:096); an Indiana "
              "claim's limit is not checked, so Kentucky's is used",
     "source": "803 KAR 25:096 Section 6 and KRS 342.020"},
    {"match": r"(?i)^oxford", "kinds": None, "days": 365, "months": 12, "verified": False, "earliest": 90,
     "label": "Oxford (UnitedHealthcare): the participation agreement sets the limit ('Refer to your internal contracting contact or "
              "Participation Agreement for timely filing information'), and it is not on file. The date shown is the longest common "
              "limit, 1 year from the date of service; it can be 90 days",
     "source": "2026 UnitedHealthcare Administrative Guide, front contact table"},
    {"match": NOT_MEDICARE_ITSELF, "kinds": {"medicare"}, "days": 365, "months": 12, "verified": False, "earliest": 90,
     "label": "This payer is not Medicare itself, though its claims carry Medicare's filing indicator: its limit is not known. Common "
              "limits run from 90 days to 1 year from the date of service; the date shown is the longest, and it can be 90 days",
     "source": "common limit for an unknown payer"},
]
FILING_DEFAULTS: dict[str, tuple[int, str]] = {
    "medicare": (365, "Medicare: 1 calendar year from the date of service (42 CFR 424.44)"),
    "medicare_advantage": (365, "Medicare Advantage: 1 year from the date of service is the common limit; a contracted plan's agreement can set less"),
    "medicaid": (365, "Medicaid: 365 days from the date of service is the common limit; check the plan"),
    "commercial": (90, "Commercial plans: 90 days from the date of service is the common limit for participating providers; the agreement's own limit applies"),
    "supplement": (365, "Supplement plans: claims normally follow Medicare's, so 1 year from the date of service"),
    "tricare": (365, "TRICARE: 1 year from the date of service"),
    "va": (180, "VA Community Care Network: 180 days from the date of service"),
    # A payer the rules do not know: its item is dated by the longest common limit, so a guess never makes it expire, and
    # the item also names the shortest one (FILING_EARLIEST) as the date to send it by where possible.
    "other": (365, "This payer's limit is not known: common limits run from 90 days to 1 year from the date of service. The date "
                   "shown is the longest; the agreement's own limit applies, and it can be 90 days"),
}
FILING_EARLIEST: dict[str, int] = {"other": 90}
COMMON_LIMIT = "common limit for this kind of payer"     # the source of a limit the table only guesses, by the payer's kind
# the defaults stated in years ("1 calendar year", "1 year"), counted in calendar months; the others are stated in days
FILING_DEFAULT_MONTHS: dict[str, int] = {"medicare": 12, "medicare_advantage": 12, "supplement": 12, "tricare": 12, "other": 12}


def filing_rule(payer_group: str | None, payer_kind: str | None, **facts) -> dict:
    """The first-filing limit for this payer: {'days', 'label', 'source', 'verified', 'earliest', 'months', 'legal', ...},
    counted from the date of service. 'earliest' is set only where the limit is not known: the shortest common limit, to
    send the claim by where possible, while 'days' is the longest, which dates the item. `facts` (rule_facts: the plan, the
    payer's name, the claim filing indicator) tell one plan of the group from another.

    A first payer the rules do not know, or whose name falls among the supplement carriers, is called commercial for its
    price alone (unanswered.first_by_its_claim): nobody knows its limit, so it is dated as any payer whose limit is not
    known, never by the commercial plans' 90 days (that guess closed the item: the hand read of 24 Dec 2026)."""
    grp, kind = payer_group or "", payer_kind or "other"
    f = _facts(facts)
    grp, kind = _by_payer_id(grp, kind, f)
    if kind == "commercial" and rule_kind(grp) in (None, "supplement"):
        kind = "other"
    for r in FILING_RULES:
        if _fits(r, grp, kind, f):
            return _public(r, earliest=r.get("earliest"))
    days, label = FILING_DEFAULTS.get(kind, FILING_DEFAULTS["other"])
    known = kind if kind in FILING_DEFAULTS else "other"
    return {"days": days, "label": label, "source": COMMON_LIMIT, "verified": kind == "medicare",
            "earliest": FILING_EARLIEST.get(known), "months": FILING_DEFAULT_MONTHS.get(known), "year_end": None, "receipt_days": 0,
            "legal": None, "since": None, "before": None, "no_appeal": False, "no_appeal_step": None, "takeback_step": None, "cob": None}


def own_filing_rule(payer_group: str | None, payer_kind: str | None, **facts) -> dict | None:
    """The first-filing rule the table holds for this very payer; None where it only guesses by the payer's kind (COMMON_LIMIT). A guess
    may date an item, but nobody is told it as the payer's own last day, and it never makes a claim a loss (settled.payer_limit)."""
    rule = filing_rule(payer_group, payer_kind, **facts)
    return rule if rule["verified"] or rule["source"] != COMMON_LIMIT else None


def window_end(start: str | None, rule: dict) -> str | None:
    """The last day of a window that opens on `start` (YYYY-MM-DD), as the rule states it: in calendar months where the
    payer states months or years (Humana's 18 months, Anthem's two years, a calendar year from the date of service), on
    December 31 where the window runs to the end of a later year (a federal employee plan's claim), in days where it states
    days; counted from the day a notice is presumed received where the rule says so (receipt_days: Medicare's 5 days, 42 CFR
    405.942(a)(1)); by the rule before an effective date for an earlier start; for the windows of several denial reasons
    together (_together), the earliest of their last days. None without a date it can read."""
    d = _day(start)
    if d is None or not rule:
        return None
    if rule.get("members"):
        ends = [e for e in (window_end(start, m) for m in rule["members"]) if e]
        return min(ends) if ends else None
    rule = _variant(d.isoformat(), rule)
    d += timedelta(days=int(rule.get("receipt_days") or 0))
    if rule.get("year_end"):
        return date(d.year + int(rule["year_end"]), 12, 31).isoformat()
    months = rule.get("months")
    return (add_months(d, int(months)) if months else d + timedelta(days=int(rule["days"]))).isoformat()


# the longest a claim sent on time and never answered stays open (unanswered_until), and what its window is called
UNANSWERED_DISPUTE_DAYS = 180
UNANSWERED_WHAT = "the time to send it again with proof"
UNANSWERED_BASIS = "a year from the visit, then the payer's window to dispute; no payer answered, so none of its own has started"


def unanswered_until(service_date: str | None, dispute: dict | None) -> str | None:
    """The last day to work a claim that went out on time and that no payer ever answered; None without a date or a rule. No
    answer means that none of the payer's own windows has started. The item is dated by its first-filing limit and then its
    window to dispute (detect._open_claim_dates), which no payer confirms for such a claim, and where that limit is shorter
    than a year this guess took the claim off the list while it could still go again with proof of its first send (the hand
    read of 24 Dec 2026). So the item stays as long as one of a payer whose limit nobody knows (FILING_DEFAULTS 'other'): a
    year from the visit, the longest first-filing limit in common use, and then the payer's window to dispute an answer,
    UNANSWERED_DISPUTE_DAYS at most. `dispute`: that window's rule (appeal_rule)."""
    year = window_end(service_date, {"days": FILING_DEFAULTS["other"][0], "months": FILING_DEFAULT_MONTHS["other"]})
    end = window_end(year, dispute or {})
    return min(end, (_day(year) + timedelta(days=UNANSWERED_DISPUTE_DAYS)).isoformat()) if end else None


def rule_at(start: str | None, rule: dict | None) -> dict | None:
    """The rule a window that opens on `start` was dated by, with its own label and verified flag: for a window that applies
    from an effective date (KRS 205.534's 120 days since April 14, 2026), the rule before it for an earlier start. An item
    names the rule that decided its date (deadlines review r2-5). The windows of several denial reasons together are each
    taken at that date and put together again."""
    if not rule:
        return rule
    d = _day(start)
    if d is not None and rule.get("members"):
        return _together([_variant(d.isoformat(), m) for m in rule["members"]])
    return _variant(d.isoformat(), rule) if d is not None else rule


def corrected_window(rule: dict | None, service_date: str | None, remit_date: str | None) -> tuple[str | None, str | None]:
    """(the safe date, the payer's own last day where later) of a corrected-claim rule (corrected_rule), from its clock: the
    date of service ('dos') or the remittance ('remit'), the other when one is missing. A rule with 'or_dos' (Indiana
    Medicaid, where the remittance does not say whether the line was paid) runs to the earlier of its own window and the
    one from the date of service it names: the shorter is used (deadlines review r1-7)."""
    if not rule:
        return None, None
    start = (service_date if rule.get("clock") == "dos" else remit_date) or remit_date or service_date
    safe, legal = window_end(start, rule), legal_deadline(start, rule)
    alt = rule.get("or_dos")
    if alt and service_date:
        other = window_end(service_date, alt)
        if other and (not safe or other < safe):
            safe = other
    return safe, (legal if legal and safe and legal > safe else None)


def second_claim_window(rule: dict | None, service_date: str | None, first_answer: str | None,
                        first_payer: str | None = None) -> tuple[str | None, str | None, str]:
    """A second payer's limit for a share the first payer left, from the second payer's first-filing rule (filing_rule):
    (the safe date, the payer's own last day where later, how they are counted, in words). The rule's 'cob' says how the
    payer counts a claim it gets as the second payer: 'dos' from the date of service (Medicare, CHAMPVA, TRICARE, GEHA's
    brochure), 'remit' from the first payer's remittance (Ambetter's coordination of benefits, Anthem's FEP and Medicaid
    plans), {'later': window} the later of its own window from the date of service and that window from the first payer's
    payment (WellCare of Kentucky's Medicaid plan: 12 months, 'or six months from the Medicaid or primary insurance payment
    date, whichever is later'). Where its source does not say, the safe date runs from the date of service and the last day
    from the first payer's remittance, so a guess never makes the share a loss early (deadlines review r1-2)."""
    if not rule:
        return None, None, ""
    cob = rule.get("cob")
    svc = service_date or first_answer
    rem = first_answer or service_date
    whose = f"{first_payer}'s remittance" if first_payer else "the first payer's remittance"
    if isinstance(cob, dict) and cob.get("later"):
        # both dates are the payer's own limit, whichever is later: no later last day (fx-windows)
        n = cob["later"].get("months")
        span = f"{n} months" if n else f"{cob['later'].get('days')} days"
        payer = f"{first_payer}'s" if first_payer else "the first payer's"
        if not service_date:
            # the date of service is not known: the service came before the payment, so the payer's own window from it ends
            # before the same window counted from the payment. The safe date is the payment's own alternative, the last day
            # the payer's window counted from the payment (fx-windows review r2-5)
            safe, last = window_end(first_answer, cob["later"]), window_end(first_answer, rule)
            how = (f"{span} from {payer} payment ({first_answer}); the date of service is not known, so the payer's own window from it "
                   f"can end no later than {last}" if first_answer else "")
            return safe, (last if last and safe and last > safe else None), how
        own = window_end(service_date, rule)
        alt = window_end(first_answer, cob["later"]) if first_answer else None
        safe = max((d for d in (own, alt) if d), default=None)
        how = (f"the later of the payer's own window from the date of service ({service_date}) and {span} from {payer} payment "
               f"({first_answer})" if first_answer else f"counted from the date of service ({service_date}): the first payer's payment "
               "date is not known")
        return safe, None, how
    if cob == "remit":
        safe, last = window_end(rem, rule), legal_deadline(rem, rule)
        how = f"counted from {whose} ({rem})"
    elif cob == "dos":
        safe, last = window_end(svc, rule), legal_deadline(svc, rule)
        how = f"counted from the date of service ({svc})"
    else:
        safe = window_end(svc, rule)
        last = max((d for d in (window_end(rem, rule), legal_deadline(rem, rule), legal_deadline(svc, rule)) if d), default=None)
        how = (f"the safe date counted from the date of service ({svc}), the last day from {whose} ({rem}): how this payer counts a "
               "second claim is not known")
    return safe, (last if last and safe and last > safe else None), how


def longer_window(rule: dict | None, start: str | None, payer_group: str | None, payer_kind: str | None, *, signal: str | None = None,
                  category: str | None = None, service_date: str | None = None, **facts) -> dict | None:
    """The longer window (LONGER_WINDOWS) the rule that dates an item names beside its own, where it can cover this item: {'key',
    'date': its last day, 'process'}. `start` is the day the rule's own window opened. None without that day, for another kind of
    plan, for a plan of a state it is not for, and for an item it is not about. It never says that window applies: the remittance does
    not tell, and a person checks."""
    if not rule or _day(start) is None:
        return None
    f, kind = _facts(dict(facts)), payer_kind or "other"
    reasons = set(f.get("carcs") or ()) | {_carc_of(f.get("carc"))}
    for key in rule.get("longer") or ():
        w = LONGER_WINDOWS[key]
        if kind not in w["kinds"] or f.get("state") not in w["states"]:
            continue
        if w.get("about") == "rate" and signal not in RATE_DISPUTES:
            continue
        if w.get("about") == "unknown denial" and not ((category in ("denial", "bundling") or signal == "EMA_DENIED")
                                                       and reasons <= NO_REASON_CARCS):
            continue
        at, own = start, w["window"]
        if isinstance(own, str):
            at, own = service_date, rule.get(own)       # the rule's other window runs from the date of service
        elif own.get("like"):
            look = filing_rule if w["process"] == "first_filing" else appeal_rule
            own = look(payer_group, payer_kind, **dict(facts, state=own["like"]))
        end = max((d for d in (window_end(at, own), legal_deadline(at, own)) if d), default=None)
        if end:
            return {"key": key, "date": end, "process": w["process"]}
    return None


# --------------------------------------------------------------------------- statutes cited in letters
# Wording checked against the Kentucky Legislative Research Commission statute PDFs and the Indiana Code.
LEGAL = {
    "KRS_702": "KRS 304.17A-702 requires an insurer to pay, deny or contest a clean claim within 30 calendar days of receipt.",
    "KRS_708": "KRS 304.17A-708(1) provides that an insurer shall not require a provider to appeal errors in payment where the insurer "
               "has not paid the claim according to the contracted rate, and that miscalculations shall be corrected and paid within "
               "30 calendar days of receipt of documentation verifying the error.",
    "KRS_730": "KRS 304.17A-730 requires interest on the unpaid amount of a clean claim at 12 percent per year when paid 1 to 30 days "
               "late, 18 percent when 31 to 60 days late and 21 percent when more than 60 days late, added without a request from the provider.",
    "KRS_714": "KRS 304.17A-714 requires written notice of an overpayment within 24 months of payment, with the covered person, date of "
               "service, claim reference and the basis for the determination, allows the provider 30 calendar days to dispute it, and bars "
               "recoupment until a timely dispute is resolved.",
    "IC_6_5": "Indiana Code 27-8-5.7-6.5 (and 27-13-36.2-4.5 for health maintenance organizations) provides that an insurer may not alter "
              "the CPT code submitted on a clean claim, or pay for a CPT code of lesser monetary value, unless the code submitted is not in "
              "accordance with coding guidelines, clinical care guidelines or the provider contract, or an employee or contractor of the "
              "insurer has reviewed the medical record.",
    "ERISA": "If this plan is an employer self-funded plan governed by ERISA, we request, as the member's authorized representative under "
             "the assignment of benefits, a copy of the specific rule, guideline, protocol or edit relied on for this determination "
             "(29 CFR 2560.503-1(g) and (h)).",
    "MA": "Medicare Advantage organizations must provide the basic benefits of original Medicare and follow its coverage and coding rules "
          "(42 CFR 422.101).",
    "MEDICARE": "This is a request for redetermination under 42 CFR 405.940 et seq., submitted within 120 days of receipt of the notice of "
                "initial determination (42 CFR 405.942(a)).",
}

# Medicare same-day visit policy, CY 2027 physician fee schedule final rule (CMS-1848-F; CMS fact sheet November 4, 2026;
# Federal Register November 9, 2026): when a separately identifiable office visit is furnished on the same day as a 0-day
# global procedure, the most expensive service (procedure or visit) is paid at 100 percent and every other service that
# day at 80 percent ("all services except the highest value service", a 10- or 90-day procedure on the claim included).
# Only a 0-day procedure brings the rule in: the proposed 50 percent and the 10- and 90-day triggers were not finalized.
MEDICARE_SAME_DAY_EM = {"effective": "2027-01-01", "pct": 0.80, "confirmed": True}


FIXED_KIND_GROUPS = frozenset({"Ambetter (Centene)"})
# Two names of one payer's plans: the group the payer name rules give a plan's own name (EMA's and the claim files', "UHC
# Dual Complete"), and the group its remittances are read under, the company's name with the filing indicator of Medicare
# Advantage (payer_group_kind). A claim under the first name is priced, and its payer's last remittance read, by the second
# wherever the first has no remittance line of its own (detect.Detector._known_group; the hand read of 24 Dec 2026: such
# claims were sized at the full charge)
GROUP_TWINS = {
    "UHC Medicare Advantage": "UnitedHealthcare Medicare Advantage",
    "Anthem Medicare Advantage": "Anthem / BCBS Medicare Advantage",
    "WellCare / Ambetter (Centene)": "WellCare / Ambetter (Centene) Medicare Advantage",
}
GROUP_TWINS.update({v: k for k, v in list(GROUP_TWINS.items())})


# One name for all of a company's plans. In June 2026 Humana's remittances went from HUMANA to HUMANA CARE PLAN for every plan at once, its payer id and
# filing indicators staying as they were. Most of those claims are Medicare Advantage, and the name rules say so; beside the indicator of an indemnity or PPO
# plan (15, 12) it is the plan HUMANA was there: the supplement that pays after Original Medicare, or a commercial plan (2 Jan 2027: 483 answers of the
# supplement were filed under a plan nobody with Original Medicare can have, and ModMed's "Humana Commercial" was no longer the same payer)
_ONE_NAME_FOR_ALL = re.compile(r"\s*HUMANA CARE PLAN\b", re.I)


def named_group(name: str | None, cfi: str | None) -> tuple[str, str]:
    """(payer group, kind) as the payer's name gives them (normalize_payer), but for a name the company prints for all its plans, which
    the claim filing indicator has to tell apart."""
    return ("Humana", "commercial") if cfi in ("12", "15") and _ONE_NAME_FOR_ALL.match(name or "") else normalize_payer(name)


def payer_group_kind(name: str | None, cfi: str | None) -> tuple[str, str]:
    """Payer group and kind for a claim: the payer name rules refined by the claim filing indicator (CLP06).
    Medicare Advantage and Medicaid products that share a commercial payer's name get their own group."""
    grp, kind = named_group(name, cfi)
    if grp in FIXED_KIND_GROUPS:
        return grp, kind            # a plan whose kind its claim filing indicator misreports
    refined = payer_kind_from_cfi(cfi, kind)
    if refined == "medicare" and kind in ("supplement", "commercial", "medicare_advantage", "medicaid"):
        refined = kind          # supplement and commercial carriers sometimes label their claims MB; they are not Medicare itself
    kind = refined
    if kind == "medicare_advantage" and "Medicare Advantage" not in grp:
        grp = f"{grp} Medicare Advantage"
    elif kind == "medicaid" and "Medicaid" not in grp:
        # a Medicare Advantage brand's claim filed as Medicaid (MC) is that company's Medicaid plan: "Humana Medicaid",
        # never "Humana Medicare Advantage Medicaid", whose name would bring in the Medicare Advantage plan's rules
        base = grp[: -len(" Medicare Advantage")] if grp.endswith(" Medicare Advantage") else grp
        grp = f"{base} Medicaid"
    return grp, kind


# Groups that stand for many companies: labels RemitWatch made for payers whose names its rules do not know one by one. Nobody can call
# such a label, or find it on a portal or a remittance: a page names the company itself (payer_words)
SHARED_GROUPS = ("Medicare Supplement carriers", "Self-funded plan TPAs", "Medicare (other)", "Medicaid (other)", "Unknown")
_NAMELESS = {"Medicare Supplement carriers": "the Medicare supplement insurer", "Self-funded plan TPAs": "the plan's administrator",
             "Medicare (other)": "Medicare", "Medicaid (other)": "the Medicaid plan"}


def shared_group(payer_group: str | None) -> bool:
    """Whether a payer group holds many companies, its products (" Medicare Advantage", " Medicaid": payer_group_kind) with it."""
    pg = (payer_group or "").strip()
    return any(pg == g or pg.startswith(g + " ") for g in SHARED_GROUPS)


def payer_words(payer_group: str | None, payer_name: str | None = None, default: str = "the payer") -> str:
    """The payer as a biller can call it: its group, and the company's own name, as the remittance or EMA writes it, where the group stands
    for many (the read of 28 Dec 2026: eight pages said to ask "Self-funded plan TPAs"). With no name on file, what kind of payer it is.
    `default`: the words where neither is known; "The payer" starts a sentence."""
    grp, name = str(payer_group or "").strip(), " ".join(str(payer_name or "").split())
    if grp and not shared_group(grp):
        return grp[:1].upper() + grp[1:] if default[:1].isupper() else grp
    if name and not shared_group(name):
        return name
    kind = next((w for g, w in _NAMELESS.items() if grp == g or grp.startswith(g + " ")), None)
    return default if kind is None else kind[:1].upper() + kind[1:] if default[:1].isupper() else kind


_OWN_CLAIM = re.compile(r"(F?[A-Z]{2})([0-9OI]{2}[A-Z0-9]{5}C[0-9OI]{3})")


def own_claim_number(said: str | None) -> str | None:
    """The practice's claim number, where the payer has it with a letter O or I for a zero or a one: it read the number off a claim sent on paper.
    EMA's numbers never hold those two letters (30 Dec 2026: none of the 157,000 the practice had sent, and 74 in its remittances), so the
    answer is that claim's own. None where the number needs no such reading, or has another shape."""
    m = _OWN_CLAIM.fullmatch(said or "")
    own = m.group(1) + m.group(2).translate(str.maketrans("OI", "01")) if m else None
    return own if own != said else None


def own_line_number(said: str | None) -> str:
    """The practice's own number of a service line as a payer's answer repeats it (REF 6R), or "" where it names no line among all the claims:
    a mere place on the claim (1, 2), a word (UNKNOWN)."""
    n = (said or "").strip()
    return n if len(n) >= 5 and any(c.isdigit() for c in n) else ""


def answered_again_that_day(given: Iterable[str], backs: Iterable[str], on: str) -> bool:
    """Whether a payer that turned an answer round on day `on` answered the service more than once that day, so that the reversal can be of
    that day's own answer (30 Dec 2026). `given`, `backs`: the days of its answers to one service of a claim, and of their reversals. One has
    to be left standing: as many reversals as answers by then means that the claim's first answer is not on file (the archive starts in 2024)
    and the day's answer is that one given again. A file names a day's answers in any order, so their place in it says nothing."""
    given = [d for d in given if d <= on]
    return given.count(on) > 1 and len(given) > sum(d <= on for d in backs)


def claim_versions(a: str, b: str) -> bool:
    """Whether two numbers a payer gave its claims are one claim processed again: the same number, or versions of it, as some
    payers number what they process again (the last three characters or fewer changed, or as many added)."""
    a, b = sorted((a, b), key=len)
    kept = len(a) - (3 if len(a) == len(b) else 0)
    return a == b or (len(b) - len(a) <= 3 and kept >= 6 and a[:kept] == b[:kept])


def one_line(x, y, *, line: Callable, claim: Callable, mods: Callable) -> bool:
    """Whether two answers a payer that pays first gave to a service are about one line of it, answered again, or about two (two lesions, each
    answered on its own). The practice's own line numbers (own_line_number) say so where both answers name one. Else the payer's claim
    number: the same one is one claim processed again. A new one says nothing (many payers number each answer anew), and there the modifiers do: a
    second lesion is billed with one that sets it apart (30 Dec 2026: 281 such pairs of answers without a line number, none of two lesions)."""
    a, b = line(x), line(y)
    if a and b:
        return a == b
    m, n = claim(x), claim(y)
    return not m or not n or claim_versions(m, n) or set(mods(x) or ()) == set(mods(y) or ())


def second_plans(asked: Iterable, firsts: Iterable, *, group: Callable, claim: Callable, day: Callable, stood: Callable) -> list:
    """The answers a patient's second plan with an insurer gave to one visit, whose first plan answered it too. The two are two payers: what one answers,
    pays or takes back is never the other's (30 Dec 2026: since 2024 one insurer had refused about 60 shares, worth $5,000, as copies of its first
    plan's claims, and no list named one). `asked`: the visit's answers given as second payer; `firsts`: the ones given as the payer that pays first
    that paid a service of it or left the patient a share. Two plans show where an insurer answered as second payer while such an answer of its own stood
    on another claim (`stood(answer, day)`), and no other insurer answered first. One that learns that another plan pays first takes its first answer
    back before it answers as second payer. Medicare has no second plan: its answers are left out by the callers."""
    firsts = list(firsts)
    if len({group(y) for y in firsts}) != 1:
        return []
    mine = [x for x in asked if group(x) == group(firsts[0])]
    return mine if any(claim(y) != claim(x) and stood(y, day(x)) for x in mine for y in firsts) else []


def plan_words(payer_group: str | None, payer_name: str | None, which: str, beside: str | None) -> str:
    """The name of one of a patient's two plans with one insurer, the one that pays 'first' or the 'second'. As a payer group it is like no other: every
    rule that asks whether two answers are one payer's reads two payers. Two administrators that share a group (`beside`: the other plan's payer's
    own name) are two companies, and each keeps its name."""
    words = payer_words(payer_group, payer_name)
    return words if shared_group(payer_group) and payer_name != beside else f"the {which} {words} plan"


def item_payer(f: dict, default: str = "the payer") -> str:
    """An item's payer in every sentence that names it. Its group decides what the rules do; this only words it."""
    return payer_words(f.get("payer_group"), f.get("payer_name"), default)


def whose(name: object, default: str = "the payer") -> str:
    """A name as its owner: Anthem / BCBS's and CGS's (letters), UMWA Health & Retirement Funds' and TESTCARE ADMINISTRATORS' (words, which
    remittances write in capitals)."""
    n = str(name or default)
    return n + ("'" if n.endswith("s") or re.search(r"[AEIOUY][A-Z]*S$", n) else "'s")


def carc_text(code: str | None) -> str:
    return CARC.get(code or "", "")


def rarc_text(codes: str | None) -> str:
    """The official meaning of a remark code, or of each one of a line's list ('M123,N822'): with the first one's alone a page said
    "M123,N822 Missing ... name, strength, or dosage" and never that a modifier was missing."""
    return "; ".join(RARC[c] for c in (x.strip() for x in (codes or "").split(",")) if c in RARC)
