"""
The one place an item's state is decided (amendment 13.1). Every item is in exactly one of:

  work_now    a person needs to work it today or this week
  waiting     a person or EMA shows the work was done (an appeal or corrected claim faxed or sent, a resubmission the payer
              received, an EMA claim action, an A/R note about an appeal, a call or a resubmission); it follows up on the
              date the work was seen plus the payer's response time (the 90th percentile from the archive), and goes back to
              work_now on that date when the payer has not answered by then
  done        paid, or settled by the patient or a second payer, with the proof
  accepted    a loss someone accepted: the owner's write-off policy, a hide rule, or a person who let it go or marked it lost
  expired     past every window (the latest of the item's own deadline, the payer's own limit, its dispute window, the
              corrected-claim clock where a corrected claim can fix it, a Medicare reopening where a clerical fix can, the
              first-filing limit of a claim), with no work pending
  cant_check  the money never reaches any source RemitWatch reads (a remittance that goes to another payee, a payer whose
              answers reach neither the 835s nor EMA's postings): a data gap, never counted as fine

A person's status always wins over the automatic state where the two conflict, and the state says so ("Marked Sent by
... EMA shows it paid since: mark it Paid").

Public names:
  state_of(conn, item, *, outcome=None, today=None)      one item -> {'work_state', 'follow_up_on', 'state_basis', 'evidence', ...}
  states_of(conn, items, *, outcomes=None, today=None)   many items at once, gathered in chunks (the detection run's save)
  work_evidence(conn, item)                              the dated work on an item, oldest first
  work_days_on_file(conn, item)                          the days of work the item's evidence on file gives (a put-back)
  response_days(conn, payer_group, work=None)            the payer's answer time, 90th percentile, from the archive
  save_response_days(conn)                               measure it for every payer group into meta (the detection run)
  classify_note(text, as_of=None)                        what an A/R billing note says was done (for the A/R reader)
  facts_of(conn, items, ...)                             the facts the states rest on (remitwatch.story shows them)

Facts come from the store only: the 835 tables, RemitWatch's own records (statuses, events, faxes), and the EMA tables
(Production's line summaries, the A/R, the claim links and events). Every lookup goes through temporary key tables, 500
keys at a time, on the indexes a serverless compact store keeps too. Nothing here writes to the store except
save_response_days (meta) and the temporary tables. Dates are ISO strings, money is integer cents.
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Sequence

from . import on_patient          # what each reason under the patient's group says, and whose money it is
from . import silence             # an answer that never came, and the reports that end before it was due
from . import unanswered
from .archive_rules import WRONG_PAYER_CARCS as _ARCHIVE_WRONG_PAYER_CARCS
from . import twin_lines        # a line refused as a copy of another line of its own claim
from . import refunds
from . import returned            # money an insurer gave back by an entry of its own
from . import token_drug          # a drug billed at a token charge, and at its price elsewhere
from . import usual_limit         # a time limit nobody confirmed closes nothing by itself
from .actions import OWNER_RULE_NOTE
from .codes import item_payer as payer_words      # an item's payer in every sentence: its group, or the company's own name
from .codes import INJURY_CARCS, PAPER_CARCS, whose
from .runtime import practice_date
from .store import AS_READ

STATES = ("work_now", "waiting", "done", "accepted", "expired", "cant_check")
LABELS = {"work_now": "Work now", "waiting": "Waiting", "done": "Done", "accepted": "Accepted", "expired": "Expired",
          "cant_check": "Can't be checked"}

EXPIRE_GRACE_DAYS = 0           # past every window: expired that day (orchestrator decision 1: no grace in the work queue)
ARCHIVE_GRACE_DAYS = 30         # what unit E's archive waits after the last window before retiring an expired item
DEFAULT_RESPONSE_DAYS = 45      # a payer group with fewer than MIN_ANSWERS answers measured
MIN_ANSWERS = 20
RESPONSE_YEARS = 2              # the answers measured: remittances of the two years before the newest one
CLAIM_TRANSIT_DAYS = 7          # a corrected or new claim reaches the payer through the clearinghouse in about a week
CALL_WAIT_DAYS = 30             # what a payer's phone line or portal usually promises ("allow 30 days")
NOTE_HOLD_DAYS = 30             # a billing note of a kind RemitWatch cannot read, written after the denial, holds the item (C20)
FORWARD_WAIT_DAYS = 45          # a claim forwarded to another carrier (CO-B11, claim status 19 with a carrier named)
# the time the practice takes to bill a second payer after the first payer's payment: EMA sends the second claim when it
# posts that payment, a median 4 days after it and 3 in 4 within 16 days (the judges' read of 11 Dec 2026); 30 days
# covers nearly all of them. Before then a second payer with nothing on file is not yet "never billed" (second_bill_wait)
SECOND_BILL_DAYS = 30
FOLLOW_UP_MARGIN = 14           # a follow-up of work nobody can confirm falls due at least this long before the deadline
FOLLOW_UP_LEAST = 7             # what had to go by the deadline, and is on record as sent, is followed up no sooner than this after it was seen
# an appeal's answer: the payer's own decision time (fax.WAIT_DAYS), never shorter than its usual claim answer time
APPEAL_WAIT = {"medicare": 60, "medicare_advantage": 60, "medicaid": 30, "commercial": 30, "supplement": 30, "tricare": 45,
               "va": 45, "other": 45}
RESPONSE_KEY = "states:response_days"
# the days the 837 feed on file runs from and to, as the analysis read them (save_span_837): the dashboard's copy keeps only
# the items' own bills of the 837s, so it reads the feed's span from here
SPAN_837_KEY = "states:span_837"
CHUNK = 500
ONE_PASS = 50           # more bills or items than this at once, in a store without the index: read the table once (_export_rows, _keep_persons)
PERSONS = "st_person"   # the temporary table of _keep_persons

MONEY = ("denial", "bundling", "downcoding", "underpayment")
CLAIM_SIGNALS = ("NO_ANSWER", "REJECTED_PRE_PAYER", "NOT_SENT")
EMA_ONLY = ("EMA_DENIED", "NO_ANSWER", "REJECTED_PRE_PAYER", "NOT_SENT", "REMIT_NOT_POSTED")
INFO_ONLY = ("MIPS_ADJUSTMENT", "SEQUESTRATION")
CONTRACT = ("CONTRACT_RATE_GAP", "MA_BELOW_MEDICARE", "MPPR_POLICY", "CHARGE_BELOW_RATE", "SECOND_RATE", "PROVIDER_RATE_GAP",
            "EMA_DENIAL_AS_CONTRACTUAL", "G2211_DENIED", "EM25_REDUCTION_POLICY", "HMO_ZERO_ALLOWED", "DRUG_TOKEN_CHARGE")
# the contract items that stand for claims, each with its own filing window, dated by the last of them (detect._emit_pattern,
# emit_provider_gaps): a routine-rate review and a clinician's rate gap. Their work is raising those claims with the payer,
# so one nobody worked expires the day after its last claim's window closes, as the one-off underpayment of the same money
# does (a month-by-month replay of real data kept them Work now for good; replay-fix-2a A1). The other contract questions
# carry no claim window
WINDOWED_CONTRACT = ("SECOND_RATE", "PROVIDER_RATE_GAP")
# ... and the drug billed at a token charge (token_drug), whose claims are corrected, never raised with the payer: it expires with the last
# of them, and its steps name its own windows
CLAIMS_CONTRACT = WINDOWED_CONTRACT + ("DRUG_TOKEN_CHARGE",)
# one request to the payer for many claims it priced alike, money it owes (not a contract question): its own work, a
# repricing request, kept out of the bulk appeal like the contract items
BATCH = ("OLD_FEE_SCHEDULE",)
FEES = ("FEE_SKIM", "TAKEBACK")
OWN_RULES = ("SECONDARY_NOT_BILLED", "CREDIT_BALANCE")    # items whose money no denial rule judges: they have their own
DUP_CARCS = frozenset({"18", "B13"})
# reasons that say the claim is another payer's to pay (coordination of benefits, not its member, coverage dates, sent on to
# another carrier; detect.OTHER_PAYER_CARCS): the bill sent to another payer after one is the denial's work
OTHER_PAYER_CARCS = frozenset({"22", "109", "B11", "31", "26", "27", "200", "177", "B9"}) | INJURY_CARCS
# One list of the reasons that say another payer is responsible, for the Medicare rule of _follow (the owner's decision 2 of
# 29 Nov 2026): this module's list and the 835 archive's (archive_rules.WRONG_PAYER_CARCS adds 24, 32 and 33), and the
# remark of a misrouted claim. The archive's other remark, N30 (patient ineligible for this service), is left out on
# purpose: Medicare sends it for a service the patient is not eligible for (a frequency, a coverage limit), which an appeal
# can still fix, and the eligibility reasons themselves (26, 27, 31, 177, 200) are in the list
WRONG_PAYER_CARCS = OTHER_PAYER_CARCS | _ARCHIVE_WRONG_PAYER_CARCS
WRONG_PAYER_RARCS = frozenset({"N418"})
# Medicare's own remittance shows it sent the claim on to another payer itself (a crossover): the carrier it names
# (NM1*TT), claim status 19, or a remark: MA07 (to Medicaid), MA18 (to the patient's supplemental insurer), N89 (to more
# than one other payer)
MEDICARE_ITSELF = re.compile(r"(Medicare|Railroad Medicare)\b")
SHORT = ("downcoding", "underpayment")
PATIENT_SHARE = frozenset({"1", "2", "3"})               # PR deductible, coinsurance, copay: the patient's share
PAID_STATUS = ("1", "2", "3", "19", "20")                 # claim statuses that carry a payer's processing
SECOND_STATUS = ("2", "3", "20", "21")                    # processed as the second or third payer

# EMA's claim actions and statuses, as the work they show (EMA's own words: 'Initial Appeal Electronic', 'Submitted
# Corrected Claim Portal', 'Sent Medical Records Fax', 'Claim Reprocessing', 'Claim Billed To Secondary Tertiary
# Insurance', 'Pending Remit Information', 'Claim In Process', the status 'Insurance Reprocessing' ...)
ACTION_KINDS = (("appeal", re.compile(r"APPEAL", re.I)), ("corrected", re.compile(r"CORRECTED|RESUBMIT", re.I)),
                ("records", re.compile(r"RECORDS", re.I)), ("reprocess", re.compile(r"REPROCESS|ADJUSTMENT REQUEST", re.I)),
                ("secondary", re.compile(r"SECONDARY|TERTIARY", re.I)),
                ("call", re.compile(r"CLAIM IN PROCESS|PENDING REMIT", re.I)))
# the work, as a noun that reads in "follow up on <it>", "ask whether it received <it>" and "a billing note about <it>"
WORK_WORDS = {"appeal": "the appeal", "corrected": "the corrected claim", "records": "the records sent", "reprocess": "the reprocessing request",
              "secondary": "the claim billed to the next payer", "call": "the call or portal check", "sent": "the appeal or claim marked Sent",
              "fax": "the faxed appeal", "resubmitted": "the resubmitted claim", "started": "the work started", "billed": "the claim billed to the next payer",
              "follow_up": "the follow-up date set in EMA", "note": "the billing note in EMA", "packet": "the appeal packet",
              "no_appeal": "a decision not to appeal", "write_off": "a write-off", "new_claim": "the new claim to the other payer",
              # what the note reader also reads in a note (remitwatch.note_reader): never work that holds an item
              "paid": "a payment the payer reported", "denied": "a new denial the payer reported",
              "patient_billed": "a bill sent to the patient"}
# the verb that dates a piece of work ("the call or portal check, made Apr 2"; "the appeal, sent Apr 1")
WORK_WHEN = {"call": "made", "follow_up": "set", "note": "written", "started": "started", "no_appeal": "written", "write_off": "written"}
# work that holds an item (it waits for the payer's answer to it, or a person must read it first)
WORK_KINDS = ("sent", "fax", "appeal", "corrected", "records", "reprocess", "secondary", "call", "resubmitted", "billed", "note", "follow_up")
# a person's work or decision on an item, the days of which the scoreboard counts as the item worked (work_days, results'
# Worked column): the work above, a person's Started, a decision recorded in a billing note (no appeal, a write-off), and
# the new claim to the payer a denial points to that EMA's A/R shows (settled.new_claim_work, #706 (a): a day of work that
# holds no item by itself)
WORKED_KINDS = frozenset(WORK_KINDS) | {"started", "no_appeal", "new_claim"}
# denials whose route can be a corrected claim (an authorization number, a modifier, a code): its clock counts too
CORRECTABLE_SIGNALS = ("DENIED_AUTH", "DENIED_MISSING_MODIFIER", "DENIED_CODING", "EM_BUNDLED_NO_MODIFIER", "EM_BUNDLED_MOD57_MINOR",
                       "DENIED_MISSING_INFO", "DENIED_REFERRAL")
AUTH_CARCS = frozenset({"197", "198", "243", "288", "15", "62", "39"})
NO_AUTHORIZATION = frozenset({"197", "198", "15", "62", "39", "210"})        # (of them the authorization's own, a referral apart: ask_before_bill)
# of them, the reasons that name a referral (a member's primary care office's), whose number a claim carries in REF*9F
REFERRAL_CARCS = on_patient.REFERRALS
# remarks naming a code, a modifier or a diagnosis that is missing or wrong: a Medicare reopening can fix those (a clerical
# error); a wrong diagnosis behind a medical-necessity denial is one too (C24), and so is a drug's code (C59, M51)
CLERICAL_RARCS = frozenset({"M51", "M76", "M81", "MA63", "M20", "M67", "M77"})
# remarks and reasons that say a medical-necessity decision was made on the records: Medicare reviewed them and found they
# do not support the service (M25, M26, B12), asked for them and got none (M127, N102, N29, N706), or decided on a review or
# audit of its own (N109, N10, N199). Such a decision is no clerical error, so no reopening fits it: the records go in a
# redetermination, whose window is the last (the review of 1 Dec 2026, K6: $29,699 of skin substitutes kept open a year
# by a reopening that could never be granted)
RECORDS_REVIEW_RARCS = frozenset({"M25", "M26", "M127", "N102", "N29", "N706", "N109", "N10", "N199"})
RECORDS_REVIEW_CARCS = frozenset({"B12"})
REOPENING_DAYS = 365
# what EMA's current claim action says is pending at the payer (an item past every window still waits on it)
PENDING_ACTIONS = ("appeal", "corrected", "records", "reprocess")
# The owner's decision 2 (2026-11-26): archive rule 8's patient-group denials (remitwatch/on_patient.py: every reason that is not the
# patient's own part of a price nor a fault of the claim, group PR) are billed to the patient. A person records "Billed the
# patient" (a status Sent whose note starts with BILLED_PATIENT: the item waits for the patient's payment in EMA) or "Done"
# (a status Paid with $0 whose note starts with DONE_NOTE: done by that person). PATIENT_WAIT_DAYS: two monthly statements
# before an unpaid patient balance comes back to Work now (every waiting item has a follow-up day, selfcheck followup_date)
PATIENT_DENIAL_SIGNALS = ("DENIED_REFERRAL", "DENIED_COVERAGE_DATES", "DENIED_PLAN_EXCLUSION")
# the patient had no coverage on the date of service: before it began (26), after it ended (27), a lapse (200). The owner's
# decision of 7 Dec 2026: nothing can be recovered from a payer, and EMA bills the patient as any patient balance, so it is
# never Work now (unless EMA holds another plan as the claim's primary payer: that plan gets the claim)
COVERAGE_LAPSE_CODES = on_patient.NO_COVER
# The owner's order of 8 Dec 2026 (the first claim a biller opened said "bill the patient" for a patient EMA had already
# billed): the bill-the-patient category, in one constant. route_of sends these rules, and only these, to "bill_patient"
# (tests/test_bill_patient_in_ema.py fails when a rule of the category is missing), and none of them is put in Work now
# before what EMA's own reports hold is read (patient_side_in_ema): only money EMA still holds on the insurance side is
# work. A person's own decision (their Billed the patient and its unpaid follow-up, patient_unpaid there) is never re-read
BILL_PATIENT_RULES = frozenset({"bill_patient", "bill_patient_denial", "patient_unpaid", "second_pays_nothing",
                                "second_skips_deductible"})
# what EMA's reports showed instead, each done with its dated proof (patient_side_in_ema): an insurance payment after the
# denial left nothing open, nothing written off beside it (insurance_paid_after_denial); EMA's newest A/R holds the balance
# on the patient's own account (patient_billed_in_ema); EMA's posting rule wrote the patient's share off the day it posted
# a remittance, nobody's decision, so counted with the money given up without a decision (share_written_off_in_ema; a
# person's write-off is patient_share_written_off, on the owner's report of staff write-offs: settled.STAFF_RULES); EMA's
# line closed and its newest A/R holds nothing for the service on either side (patient_settled_in_ema)
EMA_PATIENT_SIDE_RULES = frozenset({"insurance_paid_after_denial", "patient_billed_in_ema", "share_written_off_in_ema",
                                    "patient_settled_in_ema"})
# done states whose own size (_size) is the money the item is about, so the save stores it as a Work now item's is
# (detect._set_states): a no-coverage answer is worth what the payer put on the patient, as its proof says; so is a bill EMA
# already put on the patient's account, and a share EMA's posting rule wrote off with no decision (what was given up)
# (and what insurers paid too much and have to ask for: remitwatch.refunds, 24 Dec 2026)
SIZED_DONE_RULES = frozenset({"patient_no_coverage", "patient_billed_in_ema", "share_written_off_in_ema", refunds.INSURER_ASKS})
# The owner's order of 8 Dec 2026 (an item is listed only when something is left for the biller to do): a denial the payer
# paid under another claim id, most often the corrected claim, on a check EMA posted to the denied service's own line
# (paid_on_corrected_claim). Paid at the payer's own rate for the item: done. Allowed for less: listed for the rest, its
# size the rest (CORRECTED_REST), the payment its evidence. A rest within CORRECTED_SLACK_CENTS (or 1 percent of the rate)
# is rounding between the payer's processings, never money short
CORRECTED_RULE = "paid_on_corrected_claim"
CORRECTED_SHORT_RULE = "corrected_claim_paid_short"
CORRECTED_REST = "corrected_claim_rest"
CORRECTED_SLACK_CENTS = 100
# a denial of a Qualified Medicare Beneficiary's service (qmb_share): worth the payer's share of its rate, the payer's rate
# kept as its expected amount (RATE_KEPT_SIZES)
QMB_SIZE = "qmb_payer_share"
# the evidence of a short payment sized so: {'size_before_cents': the whole gap} (_qmb_short), which a page starts from when it reads the item
QMB_PART = "qmb_part"
QMB_RARCS = frozenset({"N781", "N782"})
# the patient's shares a paid line carries that are taken once, not on every line: the deductible (met on that line) and
# the copay (one for the visit). The share qmb_share keeps is counted without them; coinsurance (PR-2) and sequestration
# (CO-253) come off every line, the overturned denial's too
QMB_ONCE_PR = frozenset({"1", "3"})
# a follow-up date set in EMA that passed with no claim sent since the payer's answer, on a claim whose fix an 837 would
# show (nothing_sent_since): the denial's own work, never a call
NOTHING_SENT_RULE = "follow_up_nothing_sent"
# a Medicaid member's missing referral (PR-288), never billed to the member: worth what the plan pays for the service once
# the referral is on the claim (its rate), not the charge the plan put on the member
MEDICAID_REFERRAL_SIZE = "medicaid_referral_rate"
# a refused claim sent again unchanged (resend_unchanged) and not answered by its day, or refused as a duplicate: the
# refusal's own work (the authorization or referral, the modifier, the dispute), never a call about the copy
RESEND_UNCHANGED_RULE = "resend_unchanged"
# refusals whose fix shows on the claim's own lines (a modifier, the units), or that only a dispute answers: the same lines
# sent again as an original fix nothing (the read of the whole list, 24 Dec 2026). A refusal that asks for something the 837
# reader does not keep by line (a diagnosis, a drug's number, a certificate, another payer's answer) is not among them: such
# a copy may carry the fix unseen
COPY_FIXES_NOTHING = frozenset({"EM_BUNDLED_MOD25", "EM_BUNDLED_MOD24", "EM_BUNDLED_MOD57_MAJOR", "EM_BUNDLED_MOD57_MINOR",
                                "EM_BUNDLED_NO_MODIFIER", "PROCEDURE_BUNDLED", "ADDON_BUNDLED", "DENIED_MISSING_MODIFIER",
                                "DENIED_DUPLICATE_UNPAID"})
COPY_FIXES_NOTHING_CARCS = frozenset({"4", "18", "97", "151", "222", "231", "234", "236", "B10"})
COPY_FIXES_NOTHING_RARCS = frozenset({"N822", "N823", "N519", "N362", "M53"})
# the practice's corrected claim (or the claim sent again) denied again the same way by the item's own answer
# (corrected_denied_again): worked, the denial upheld, a person's decision whether to dispute it
CORRECTED_AGAIN_RULE = "corrected_denied_again"
# sizes that are what is left of the item's money whatever its state: the save stores them as the item's shortfall and
# keeps its expected amount (the payer's rate for it), so the item's panel works the same rest out again from that rate
# (detect._set_states)
# (what a payer sent to the patient, SENT_SIZE: the money that is missing, whether EMA lets anyone check the patient's side or not)
SENT_SIZE = "sent_to_the_patient"
RATE_KEPT_SIZES = frozenset({CORRECTED_REST, QMB_SIZE, "patient_credit", "rest_still_missing", "left_on_claim", SENT_SIZE})
# a short payment part of which others have paid (rest_missing: the next insurer, the patient, another line of the claim): worth
# what is still missing, the payer's usual amount kept as its expected amount
REST_MISSING_SIZE = "rest_still_missing"
# a claim no payer answered that EMA holds only on the patient's side, paid by the patient (paid_on_patient_side, the list fix
# of 11 Dec 2026): found by the patient's keys alone
PATIENT_SIDE_RULE = "patient_paid_no_claim"
# the same, where the patient paid more than the charge there: no payer owes it, and the patient may be owed the difference
# back. Work now as a check of the patient's account (refund or apply the credit), sized at $0 from the payer, the payer's
# rate kept as its expected amount (RATE_KEPT_SIZES): never closed with the credit named in one proof row only (the review
# of 11 Dec 2026, F6)
PATIENT_SIDE_CREDIT_RULE = "patient_side_credit"
PATIENT_CREDIT_SIZE = "patient_credit"
# what the patient paid for a service the payer's refusal put on the practice (rule patient_paid_co)
PATIENT_PAID_SIZE = "patient_paid_back"
# state rules the dashboard's copy cannot decide again: it keeps no keyed name to tie another claim's answer to the
# patient (ema_reports.KEY_COLUMNS, no key salt; the two patient-side rules are found by the patient's keys alone), only
# the items' own bills of the 837s (how far the whole feed runs it reads from the span the analysis stored, span_837, yet
# nothing_sent_since stays the run's), and no authorization or referral number of a claim (resend_unchanged); its panel
# shows the state the run stored (story._state_of)
COPY_BLIND_RULES = frozenset({CORRECTED_RULE, CORRECTED_SHORT_RULE, NOTHING_SENT_RULE, RESEND_UNCHANGED_RULE, PATIENT_SIDE_RULE,
                              PATIENT_SIDE_CREDIT_RULE})
# The Work now rules whose work is a call (route_of's 'call' route: work went to the payer and nothing came, or a payer
# answered it, or the payer said it paid or forwarded the claim and nothing came) and those a person decides first
# ('decide': EMA shows it settled, a note RemitWatch cannot read, the patient paid what the payer put on the practice, the
# practice's corrected claim denied again the same way (corrected_denied_again), remitwatch.hindsight's two Work now
# rules, whose words are "Check it before working it": something happened on the claim since it was listed and the wait
# for its answer passed (touched_unsettled), or a payer answered after it (touched_answered), a payment a person reversed
# in EMA under its own check (post_backed_out) or whose charge EMA voided (post_charge_voided), and a patient's credit on a
# claim no payer answered (patient_side_credit)). Every route here is in ROUTE_BLOCKS, so a run gives each such item an
# appeal_block and no bulk appeal takes it (the review of 11 Dec 2026:
# hindsight's two kept their signal's appeal route and went out in bulk)
CALL_RULES = ("work_answered", "work_stale", "follow_up_due", "forwarded_late", "person_billed_paid", "stored_person",
              "payment_never_arrived", returned.NOT_PAID, "second_role_short", "person_reported_follow_up", "second_rejected_in_ema",
              "new_claim_denied_in_ema", CORRECTED_SHORT_RULE,
              # the second payer has answered and paid this line nothing (remitwatch.second_payer): its answer is what to work
              "second_answered_zero", "second_left_this_line")
# Medicare sent its own payment of an assigned claim to the patient (reason 100), and EMA shows the line open: the patient's payment
# is looked for in EMA first, and Medicare's part is never billed to them (_paid_to_patient, the read of 29 Dec 2026)
SENT_TO_PATIENT_RULE = "sent_to_patient"
DECIDE_RULES = ("check_first", "settled_in_ema", "patient_paid_co", "decided_no_appeal", "note_unread", "note_says_paid",
                "touched_unsettled", "touched_answered", CORRECTED_AGAIN_RULE, "post_backed_out", "post_charge_voided",
                "patient_side_credit", SENT_TO_PATIENT_RULE)
# The kind of work (insights.WORK_TYPES) an item takes while it is in Work now under one of these rules, in place of the
# kind its signal names (insights.work_type): every list, count, export and row says what is due now, never the item's
# first problem. A call is "follow", a kind of its own: "chase" stays the claims no payer ever answered (Today's "Chase
# claims the payer never answered" opens exactly those). A decision is "check". The owner, 11 Dec 2026: the practice
# manager kept meeting items "already worked" on the lists; a second payer billed six weeks ago with no answer since was
# shown as "Bill the second payer, bill by ...". Each rule here is given with Work now only (decided_no_appeal, given with
# Accepted too, is left out: a person's decision is its own kind). A second payer billed whose answers for this patient
# were all $0 (second_pays_nothing) is a bill to the patient at its follow-up: a check first too, its words the state's
# own ("Bill the patient ... Do not call"), its route still bill_patient (ROUTE_BLOCKS), never "Bill the second payer",
# the work done weeks before (the critic's review of 14 Dec 2026).
# A bill the payer's own later answer (its share put on the patient, its payment sent to them) or a second payer's takeback leaves to the
# patient (bill_patient) is one of them too: the export and Ask said the first refusal's fix, or "match the overpayment letter", where the
# item's own page said to bill the patient (the read of 29 Dec 2026).
PATIENT_AGAIN_RULES = ("second_pays_nothing", "second_skips_deductible", "bill_patient")
WORK_AGAIN: dict[str, str] = {**{r: "follow" for r in CALL_RULES}, **{r: "check" for r in DECIDE_RULES if r != "decided_no_appeal"},
                              **{r: "check" for r in PATIENT_AGAIN_RULES}}
# The call rules under which no answer has come yet: work went to the payer (the claim sent again, a call, a follow-up a
# person recorded) or a payer forwarded the claim to a carrier, and nothing came back in the payer's usual time. A claim no
# payer ever answered (its signal's own kind is "chase": sent and never answered, forwarded and never paid) stays "Chase
# the payer" under them (insights.work_type, kind_sql, the brief's still_unanswered for the rows), so Today's "Chase claims
# the payer never answered" counts every such claim, worked once or not; its row still says "Follow up now". The review of
# 11 Dec 2026: a claim sent again per EMA and still unanswered had left that step for a kind no step of Today's plan lists
STILL_UNANSWERED = frozenset({"work_stale", "follow_up_due", "forwarded_late", "person_reported_follow_up"})
BILLED_PATIENT = "Billed the patient"
_PATIENTS_PLAN = re.compile(r"['\u2019]?s\b.*\b(insur\w*|plan|payer|carrier|coverage|policy|primary|secondary|supplement\w*|medicare|medicaid)\b", re.I)
DONE_NOTE = "Done"
PATIENT_WAIT_DAYS = 60
# the rules of a patient-group denial whose work is on the patient's side (billing the patient, waiting on the patient's
# payment, checking the patient's account, settled by the patient, billed or written off in EMA, or a person's Done): sized
# at the patient's share. Any other work on it (a corrected claim or a resubmission sent to the payer, its follow-up) is with
# the payer and is worth what the payer pays for the service (review r1-4)
PATIENT_SIDE_RULES = frozenset({"bill_patient_denial", "patient_unpaid", "billed_patient", "cant_check_patient", "patient_paid",
                                "patient_no_coverage", "patient_billed_in_ema", "share_written_off_in_ema",
                                "patient_share_written_off", "patient_settled_in_ema",
                                "moved_to_patient", "person_done"})
# the rules a person's own decision-2 action leads to (Billed the patient, then the patient's payment or its absence; Done):
# when that action is newer than the run that stored the item's state, the state it gives is the item's (story._state_of)
PATIENT_PERSON_RULES = frozenset({"billed_patient", "patient_unpaid", "patient_paid", "person_done"})
# The owner's decision of 28 Nov 2026 ("Skin subs should be flagged separately. We aren't going to get those back."), an
# owner-approved policy decided by rules alone (_skin_policy): an item whose money is a skin substitute's (skin_scope) and
# whose work is getting money back from a payer or the patient, that no person decided and that is neither done, accepted
# nor expired, is accepted with SKIN_RULE: out of Work now, Today's plan and the money ranking, listed on its own. The record
# (meta SKIN_KEY) is the owner's switch on the Write-off policy page, every change with who and when. The owner's newer
# decision of 29 Nov 2026 ("Skin subs should be able to be worked if they are within the claim window, but they should
# have a label"): with no switch saved the policy is off (skin_policy), skin substitute items are ordinary work inside their
# windows, and every item that involves one carries a label (skin_kind), a label only. The owner's switch still turns the
# policy on, and then it works as built. An item the policy covers whose write-off in EMA was made on a day the policy was
# in force carries owner_policy (SKIN_POLICY), whatever its state and whatever the switch says later: that write-off is
# the policy's, never given up without a decision (results, selfcheck); one made before the owner turned it on, or while
# it was off, stays where it was counted then (past weeks do not change)
SKIN_KEY = "policy:skin_substitutes"
SKIN_RULE = "skin_substitute_policy"
SKIN_POLICY = "skin_substitute"
SKIN_DECIDED = "2026-11-28"
SKIN_BY = "the owner"
SKIN_BASIS = "Not pursued: the owner's decision for skin substitutes (28 Nov 2026)"
# the work that is not getting money back: what the practice may owe back or must post in EMA, fees, information, and the
# contract questions for the owner (a routine-rate review and a clinician's rate gap stand for claims' money: covered)
SKIN_NOT_RECOVERY = (frozenset({"CREDIT_BALANCE", "TAKEBACK", "FEE_SKIM", "REMIT_NOT_POSTED"}) | frozenset(INFO_ONLY)
                     | (frozenset(CONTRACT) - frozenset(WINDOWED_CONTRACT)))
# the states whose next step is a refund to a payer or a patient, or a posting in EMA: what the practice may owe back is
# never the policy's (patient_paid_co: the patient paid a denial the payer put on the practice, so it goes back to them unless
# they had agreed to pay for it; patient_side_credit: the patient paid more than the
# charge on a claim no payer answered, a credit to refund or apply, the release review's critic-4)
SKIN_OWE_RULES = frozenset({"credit_refund", "credit_unposted_takeback", "credit_posting_gap", "possible_overpayment", "post_payment", "patient_paid_co",
                            "overpaid_wait", "overpaid_refund", PATIENT_SIDE_CREDIT_RULE, refunds.INSURER_ASKS})
# C04 of the review of 2026-12-01: money a payment's claims show paid too much (paid twice, or backed out of EMA by a person)
# waits this long from the day it was known for the payer to take it back, then is listed as a refund to decide. The owner's
# question (whether a person's backing out always means a refund is sent) is open: this is the default until answered
OVERPAID_WAIT_DAYS = 60
SKIN_OPEN_STATES = ("work_now", "waiting", "cant_check")


# ------------------------------------------------------------------------------------------------------------ helpers
def _today(today: Any) -> str:
    """The day an item's state is decided on: the caller's (the run's day), else the practice's (runtime.practice_today),
    never the machine's (UTC on both hosts, a day ahead of a US practice each evening)."""
    if today:
        return str(today)[:10]
    from .runtime import practice_today
    return practice_today()


def _pday(v: Any) -> str:
    """YYYY-MM-DD of a stored day as written, or of a stored moment (an ISO time with its zone, as every record is
    written) on the practice's calendar (runtime.practice_date): a person's mark or a fax at 9:30 PM Eastern is that
    day's, never UTC's next day. '' when there is none. (A plain day, by far the most read, skips the parsing.)"""
    if not v:
        return ""
    s = str(v)
    return s if len(s) == 10 else practice_date(s)


def _moment(v: Any) -> datetime | None:
    """A stored moment (an ISO time with its zone, as every record is written) as a time that compares across zones;
    None for a plain day, a time with no zone or anything that is not a time."""
    s = str(v or "").strip()
    if len(s) <= 10:
        return None
    try:
        t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo is not None else None


def fax_day(sent_at: Any, created_at: Any) -> str:
    """The practice's day a fax went: its sent time as the fax line gave it, never before the day it was queued (a fax
    cannot go before it was queued: a service's placeholder time or a time in another zone's words gives way to the
    queueing day). '' when neither is a day."""
    sent, made = _pday(sent_at), _pday(created_at)
    sent = sent if _d(sent) else ""
    made = made if _d(made) else ""
    return max(sent, made) if sent and made else (sent or made)


def _newest_work(rows: list[dict]) -> dict | None:
    """The newest of a person's work rows: by the practice's day, then by the moment it was recorded, so of two marks on
    one day the later is the newest (review r2-3: Billed the patient after a Sent that morning is what the item waits on,
    and a corrected claim sent after a Billed the patient that day waits on the payer). A row with no moment ranks
    before one with a moment on its day."""
    def key(e: dict) -> tuple:
        m = _moment(e.get("at"))
        return (e.get("date") or "", m.timestamp() if m else float("-inf"))
    return max(rows, key=key, default=None)


def _came_after(read: Any, day: Any, moment: datetime | None, reopen_day: str) -> bool:
    """Whether a payment reached RemitWatch after a person's change at `moment`: by when its remittance was read, when
    the store knows it (an 835 often comes days before the payment date it carries, so a payment dated after the change
    may have been on file when the person decided, and rejected by them); else by its date against the practice's day of
    the change."""
    got = _moment(read)
    if got is not None and moment is not None:
        return got > moment
    return str(day or "") > reopen_day


def _d(iso: Any) -> date | None:
    """A stored day, or the practice's date of a stored moment (_pday): every day the states count with, compare or say
    is the practice's, as today is."""
    try:
        return date.fromisoformat(_pday(iso))
    except (TypeError, ValueError):
        return None


def _add(iso: Any, days: int) -> str | None:
    d = _d(iso)
    return (d + timedelta(days=int(days))).isoformat() if d else None


def _days(a: Any, b: Any) -> int | None:
    da, db = _d(a), _d(b)
    return (db - da).days if da and db else None


def usd(cents: Any) -> str:
    c = int(cents or 0)
    return f"-${abs(c) / 100:,.2f}" if c < 0 else f"${c / 100:,.2f}"


def day(iso: Any) -> str:
    """A date as the pages say it: Mar 3, 2026."""
    d = _d(iso)
    return f"{d:%b} {d.day}, {d.year}" if d else str(iso or "")


def tail(check: Any) -> str:
    """The last four letters or digits of a check or trace number: enough to find it, never the whole number."""
    return re.sub(r"[^A-Za-z0-9]", "", str(check or ""))[-4:]


def posting_of_835(p: dict) -> bool:
    """Whether EMA's posting (one of the facts' 'pays') is of a check an 835 carries, as the check match reads it
    (ema_checks' via835): an exact match of its number (in_835), a loose one (dashes, letters' case, leading zeros, a long
    trace's last 10 characters in the same payer group), or no 835 of its number but one the check match paired it with
    ('misnumbered') or a number a spreadsheet damaged ('damaged', most likely an 835's). Such a posting repeats that 835's
    answer; it is no answer of its own."""
    return bool(p.get("in_835")) or p.get("match") in ("exact", "loose") or p.get("cause") in ("misnumbered", "damaged")


def _table(conn: sqlite3.Connection, name: str) -> bool:
    # (a table the analysis works on before the store has it counts too: detect.TAKEN_TABLES on a first run)
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=? UNION ALL "
                        "SELECT 1 FROM sqlite_temp_master WHERE type='table' AND name=?", (name, name)).fetchone() is not None


def _cols(conn: sqlite3.Connection, table: str) -> set[str]:
    try:
        return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    except sqlite3.Error:
        return set()


def _indexed(conn: sqlite3.Connection, table: str, column: str) -> bool:
    """Whether an index of the table starts with the column: the server's store has one for most lookups, the serverless image
    keeps two (store.COMPACT_INDEXES), and there a lookup by any other column reads the whole table."""
    return any(got and got[2] == column for r in conn.execute(f"PRAGMA index_list({table})").fetchall()
               for got in (conn.execute(f"PRAGMA index_info('{r[1]}')").fetchone(),))


def _meta(conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
    try:
        r = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    except sqlite3.Error:
        return default
    if not r or r[0] is None:
        return default
    try:
        return json.loads(r[0])
    except ValueError:
        return r[0]


def _chunks(seq: Sequence, n: int = CHUNK):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _temp(conn: sqlite3.Connection, name: str, cols: Sequence[str], rows: Iterable[Sequence]) -> None:
    conn.execute(f"DROP TABLE IF EXISTS temp.{name}")
    conn.execute(f"CREATE TEMP TABLE {name} ({', '.join(cols)})")
    rows = list(rows)
    if rows:
        conn.executemany(f"INSERT OR IGNORE INTO temp.{name} VALUES ({','.join('?' * len(cols))})", rows)


def _drop(conn: sqlite3.Connection, *names: str) -> None:
    for n in names:
        conn.execute(f"DROP TABLE IF EXISTS temp.{n}")


def _ev(item: dict) -> dict:
    ev = item.get("evidence")
    if isinstance(ev, dict):
        return ev
    try:
        out = json.loads(ev) if ev else {}
    except (TypeError, ValueError):
        out = {}
    return out if isinstance(out, dict) else {}


_BILL = re.compile(r"([A-Z]{2}\d{2}[A-Z0-9]{5,6})C\d{0,3}")
_SUB = re.compile(r"C(\d{1,3})$")


def bill_of(pcn: Any) -> str | None:
    """An EMA claim id's bill (the id without its submission suffix, an F kept for the surgery center's claims)."""
    if not pcn:
        return None
    s = str(pcn)
    m = _BILL.fullmatch(s[1:] if s.startswith("F") and len(s) == 14 else s)
    if not m:
        return s
    return ("F" if s.startswith("F") and len(s) == 14 else "") + m.group(1)


def submission_no(pcn: Any) -> int:
    m = _SUB.search(str(pcn or ""))
    return int(m.group(1)) if m else 0


def _grp_kind(name: Any) -> tuple[str, str]:
    from .codes import normalize_payer
    return normalize_payer(name) if name else ("Unknown", "other")


_GK_CACHE: dict = {}


def row_group(x: dict) -> tuple[str, str]:
    """An 835 row's payer group and kind, its claim filing indicator considered (codes.payer_group_kind: a company's
    Medicare Advantage or Medicaid product is its own group, as the items name them)."""
    k = (x.get("payer"), x.get("cfi"))
    if k not in _GK_CACHE:
        if len(_GK_CACHE) > 5000:
            _GK_CACHE.clear()
        from .codes import payer_group_kind
        _GK_CACHE[k] = payer_group_kind(x.get("payer"), x.get("cfi")) if x.get("payer") else ("Unknown", "other")
    return (x["other_plan"], _GK_CACHE[k][1]) if x.get("other_plan") else _GK_CACHE[k]


def row_words(x: dict, default: str = "the payer") -> str:
    """The payer of an 835 row in words a biller can use (codes.payer_words): its group, or the company's own name."""
    from .codes import payer_words as words
    return words(row_group(x)[0], x.get("payer"), default)


def _paid_by(x: dict) -> str:
    """Who paid by an 835 row, for a proof: the payer's name as the remittance prints it, or which of an insurer's two plans it was (_plans_apart)."""
    return x.get("other_plan") or x.get("payer") or "the payer"


def answer_words(a: dict, default: str = "the payer") -> str:
    """The payer of an answer (_payer_answers_after, a patient's share) the same way."""
    from .codes import payer_words as words
    return words(a.get("group"), a.get("payer"), default)


def group_words(group: Any, default: str = "the payer") -> str:
    """A payer of which only the group is on file, the same way."""
    from .codes import payer_words as words
    return words(group, None, default)


def first_words(f: dict, default: str = "The first payer") -> str:
    """The payer that answered first on an item about another payer's share, the same way: the item's own payer where the item is that
    payer's answer, whose name the item keeps."""
    first = _ev(f).get("first_payer")
    return payer_words(f, default) if not first or first == f.get("payer_group") else group_words(first, default)


def name_words(name: Any, default: str = "the payer") -> str:
    """A payer EMA or a remittance names, the same way."""
    from .codes import payer_words as words
    return words(_grp_kind(name)[0] if name else None, name, default)


def _family(group: Any) -> str:
    """Payer groups as the 835 and EMA vocabularies both spell them (ema_checks._family)."""
    from . import ema_checks as ec
    return ec._family(group)


def _same_payer(a: Any, b: Any) -> bool:
    return bool(a) and bool(b) and (a == b or _family(a) == _family(b))


def _code_meaning(code: Any) -> str:
    from .codes import carc_text
    return carc_text(str(code or "")) or ""


# ------------------------------------------------------------------------------------------- what a billing note says
_NOTE_KINDS = (
    ("appeal", re.compile(r"appeal|reconsider|redetermin|dispute|reopen", re.I)),
    ("call", re.compile(r"\bcall(ed|ing)?\b|\bspoke\b|\bspk\b|\brep\b|ref(erence)?\s*(#|no|num)|escalat|portal|availity|checked (the )?status", re.I)),
    ("resubmitted", re.compile(r"resubmit|re-submit|corrected claim|\brefil|\bre-fil|rebill|re-bill|sent (a )?(new )?claim|frequency 7|freq 7|replacement claim", re.I)),
    ("records", re.compile(r"medical record|\brecords\b|notes? sent|faxed|attach", re.I)),
    ("reprocess", re.compile(r"reprocess|overturn|adjustment request|reconsideration approved", re.I)),
    ("follow_up", re.compile(r"\bf/u\b|follow[ -]?up|allow \d", re.I)),
    ("write_off", re.compile(r"write ?off|written off|\bw/o\b|adjust(ed)? off", re.I)),
)
_NO_APPEAL = re.compile(r"\b(no|not|don'?t|do not|won'?t|will not|decided not to|did not)\s+(\w+\s+){0,2}(appeal|dispute|resubmit)", re.I)
# words beside a decision not to appeal that make it no person's final choice: work not done yet or a choice for now ("not
# yet", "until", "for now", "pending", "waiting"), or a condition ("unless", "if")
_NOT_FINAL = re.compile(r"\b(yet|until|unless|if|pending|later|for now|at this time|at this point|for the moment|on hold|wait|waiting)\b", re.I)
# the words a person chooses with ("decided not to appeal", "will not", "won't", "do not", "don't appeal")
_CHOOSING = frozenset({"decided not to", "will not", "won't", "wont", "do not", "don't", "dont"})
_STOP = re.compile(r"\s*($|[,.;:!?)(/\-\u2013\u2014]|per\b)", re.I)
_NOTE_DATE = re.compile(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b")
_ALLOW = re.compile(r"allow\s*(\d{1,3})\s*(?:-|to)?\s*(\d{1,3})?\s*(?:business\s+|bus\.?\s+|working\s+)?(day|week)s?", re.I)
_NOTE_WORK = ("appeal", "call", "resubmitted", "records", "reprocess")
# the keyword reader's mark beside no_appeal (classify_note): the note records a person's choice not to appeal and nothing
# else. Only a decision so read is that person's decision on file (accepted: _decided, P2 of the sweep and its mend of Dec 3,
# 2026). A note read before the mark existed, or read by the AI alone, carries none: a person reads it first
NOTE_DECISION_ONLY = "decision_only"
# kinds that say how a note was read, never what it records: never shown as what the note is about
NOTE_MARKS = frozenset({NOTE_DECISION_ONLY})


def _chooses(t: str, m: re.Match) -> bool:
    """Whether the words of a decision not to appeal at m are a person's choice: "decided not to appeal", "will not
    appeal", "won't", "do not", "don't appeal", "not to appeal", "not going to appeal", "not worth appealing", or "no
    appeal" (or "no further appeal") before a stop, "per" or the note's end. Never a fact about the payer ("no appeal
    rights", "not appealable", "no appeal allowed") or what was not done ("not appealed", "did not appeal", "no appeal
    filed")."""
    lead = " ".join(m.group(1).lower().split())
    mids = m.group(0)[len(m.group(1)):m.end(3) - m.start()].split()[:-1]
    rest = re.match(r"[a-z]*", t[m.end():], re.I).group(0).lower()      # the verb's word goes on: appeal-able, appeal-ed
    after = t[m.end() + len(rest):]
    if lead in _CHOOSING:
        return not mids and not rest
    if lead == "not":
        return (mids in (["to"], ["going", "to"]) and not rest) or (mids == ["worth"] and rest in ("", "ing"))
    if lead == "no":
        return mids in ([], ["further"], ["more"]) and rest in ("", "s") and bool(_STOP.match(after))
    return False


def classify_note(text: str | None, as_of: str | None = None) -> dict:
    """What an A/R billing note says was done, without keeping its words: {'kinds': [...], 'date': the newest date the
    note states (on or before as_of; a date written without a year takes as_of's year, or the year before when it would
    fall after as_of), 'wait_days': the longest "allow N days" it states}. Kinds: appeal, call, resubmitted, records,
    reprocess, follow_up, write_off, and no_appeal when the note has words of a decision not to appeal or resubmit. The
    other kinds are read on the rest of the note (the words "no appeal" are no appeal; a resubmission written beside them
    is one), and NOTE_DECISION_ONLY marks a note that records a person's choice not to appeal and nothing else (_chooses:
    no other kind, nothing not done yet or for now). For the A/R reader to store next to the note's hash (needs_D.md)."""
    t = str(text or "")
    if not t.strip():
        return {"kinds": [], "date": None, "wait_days": None}
    negs = list(_NO_APPEAL.finditer(t))
    rest = t
    for m in reversed(negs):
        rest = rest[:m.start()] + " " * (m.end() - m.start()) + rest[m.end():]
    kinds = [k for k, rx in _NOTE_KINDS if rx.search(rest)]
    if negs:
        alone = not kinds and not _NOT_FINAL.search(t) and any(_chooses(t, m) for m in negs)
        kinds = kinds + ["no_appeal"] + ([NOTE_DECISION_ONLY] if alone else [])
    ref = _d(as_of) or _d(_today(None))         # the practice's day, where the note was written
    dates = []
    for m in _NOTE_DATE.finditer(t):
        mo, dy, yr = int(m.group(1)), int(m.group(2)), m.group(3)
        if not (1 <= mo <= 12 and 1 <= dy <= 31):
            continue
        y = (int(yr) + 2000 if len(yr) == 2 else int(yr)) if yr else ref.year
        try:
            d = date(y, mo, dy)
        except ValueError:
            continue
        if not yr and d > ref:
            try:
                d = date(y - 1, mo, dy)
            except ValueError:
                continue
        if d <= ref and (ref - d).days <= 800:
            dates.append(d)
    wait = None
    for m in _ALLOW.finditer(t):
        n = max(int(m.group(1)), int(m.group(2) or 0))
        n *= 7 if m.group(3).lower().startswith("week") else 1
        wait = max(wait or 0, n)
    return {"kinds": kinds, "date": max(dates).isoformat() if dates else None, "wait_days": wait}


def action_kind(value: Any) -> str | None:
    """The work an EMA claim action or status shows (appeal, corrected, records, reprocess, secondary, call), or None."""
    v = str(value or "")
    if not v.strip() or v.strip().lower() in ("none", "other", "-"):
        return None
    for k, rx in ACTION_KINDS:
        if rx.search(v):
            return k
    return None


# ------------------------------------------------------------------------------------------- the payer's answer time
_RESPONSE_CACHE: dict = {}


def response_table(conn: sqlite3.Connection) -> dict:
    """Each payer group's answer time from the archive: days from the payer's receipt of a claim (the 835's claim received
    date) to the remittance that answered it, over the remittances of the two years before the newest one. {'groups':
    {group: {'p50', 'p90', 'n'}}, 'all': {...}, 'default': 45, 'newest': date}. Groups as the items name them
    (codes.payer_group_kind: a company's Medicare Advantage or Medicaid product is its own group)."""
    stored = _meta(conn, RESPONSE_KEY, None)
    newest = None
    if _table(conn, "transactions"):
        newest = conn.execute("SELECT MAX(payment_date) FROM transactions WHERE COALESCE(superseded,0)=0").fetchone()[0]
    if isinstance(stored, dict) and stored.get("groups") is not None and stored.get("newest") == newest:
        return stored
    key = (id(conn), newest)
    if key in _RESPONSE_CACHE:
        return _RESPONSE_CACHE[key]
    out = {"groups": {}, "all": None, "default": DEFAULT_RESPONSE_DAYS, "newest": newest}
    if newest and _table(conn, "claims") and "received_date" in _cols(conn, "claims"):
        from .codes import payer_group_kind
        cache: dict = {}

        def grp(name: Any, cfi: Any) -> str:
            k = (name, cfi)
            if k not in cache:
                cache[k] = payer_group_kind(name, cfi)[0]
            return cache[k]
        conn.create_function("st_grp", 2, grp)
        since = _add(newest, -365 * RESPONSE_YEARS)
        rows = conn.execute("""SELECT st_grp(c.payer_name, c.claim_filing_indicator) AS g,
                                      CAST(julianday(t.payment_date) - julianday(c.received_date) AS INTEGER) AS d
                               FROM claims c JOIN transactions t ON t.transaction_key = c.transaction_key
                               WHERE COALESCE(t.superseded, 0) = 0 AND c.received_date IS NOT NULL AND t.payment_date >= ?
                                 AND c.claim_status_code IN ('1','2','3','4','19','20')""", (since,)).fetchall()
        by: dict[str, list] = {}
        everything: list = []
        for g, d in rows:
            if d is None or d < 0 or d > 730:
                continue
            by.setdefault(g or "Unknown", []).append(d)
            everything.append(d)

        def pct(v: list, p: int) -> int:
            v = sorted(v)
            return v[min(len(v) - 1, max(0, (len(v) * p + 99) // 100 - 1))]
        for g, v in by.items():
            out["groups"][g] = {"p50": pct(v, 50), "p90": pct(v, 90), "n": len(v)}
        if len(everything) >= MIN_ANSWERS:
            out["all"] = {"p50": pct(everything, 50), "p90": pct(everything, 90), "n": len(everything)}
    if len(_RESPONSE_CACHE) > 8:
        _RESPONSE_CACHE.clear()
    _RESPONSE_CACHE[key] = out
    return out


def span_837(conn: sqlite3.Connection) -> tuple:
    """(first, last): the days the 837 feed on file runs from and to (BHT04 of its claims), (None, None) with none. On the
    dashboard's copy (meta cache:built), which keeps only the items' own bills of the 837s, the span the analysis stored
    (SPAN_837_KEY) when it stored one."""
    try:
        copy = conn.execute("SELECT 1 FROM meta WHERE key = 'cache:built'").fetchone() is not None
    except sqlite3.Error as exc:
        # read as the server's store: the run's log says so, since on the dashboard's copy the span then covers only the
        # items' own bills (the release review's hosts_and_whole-1)
        from . import runlog
        runlog.caught(exc, "states:span_837", level="warning")
        copy = False
    stored = _meta(conn, SPAN_837_KEY, None) if copy else None
    if isinstance(stored, list) and len(stored) == 2:
        return (str(stored[0])[:10] if stored[0] else None, str(stored[1])[:10] if stored[1] else None)
    if not _table(conn, "claims_837"):
        return (None, None)
    lo, hi = conn.execute("SELECT MIN(bht_created), MAX(bht_created) FROM claims_837 WHERE bht_created IS NOT NULL").fetchone()
    return (str(lo)[:10] if lo else None, str(hi)[:10] if hi else None)


def save_span_837(conn: sqlite3.Connection) -> tuple:
    """Keep the 837 feed's span (span_837, read from the whole store) in meta states:span_837, so the dashboard's copy reads
    the feed as the analysis did. The detection run calls this once, before the states."""
    conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("DELETE FROM meta WHERE key=?", (SPAN_837_KEY,))
    got = span_837(conn)
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (SPAN_837_KEY, json.dumps(list(got))))
    conn.commit()
    return got


def save_response_days(conn: sqlite3.Connection) -> dict:
    """Measure every payer group's answer time and keep it in meta states:response_days, so a serverless dashboard copy
    (which holds only the claims of items) answers the same. The detection run calls this once, before the states."""
    conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("DELETE FROM meta WHERE key=?", (RESPONSE_KEY,))
    _RESPONSE_CACHE.clear()
    t = response_table(conn)
    t = dict(t, at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (RESPONSE_KEY, json.dumps(t, sort_keys=True)))
    conn.commit()
    return t


def response_days(conn: sqlite3.Connection, payer_group: str | None, work: str | None = None,
                  payer_kind: str | None = None) -> int:
    """The payer's answer time, the 90th percentile from the archive (response_table), 45 days when fewer than 20 of its
    answers are on file (the all-payer figure first, when there is one). By the kind of work waiting for the answer:
      None, 'claim'                     the measured time alone
      'corrected', 'resubmitted', 'sent_claim', 'secondary'   plus the week a claim takes to reach the payer
      'appeal', 'records', 'reprocess', 'sent', 'fax'         at least the payer's own decision time for an appeal
                                                             (60 days Medicare and Medicare Advantage, 30 commercial)
      'call', 'follow_up'               at least 30 days ("allow 30 days")
      'forwarded'                       45 days (a claim forwarded to another carrier)"""
    t = response_table(conn)
    groups = t.get("groups") or {}
    g = groups.get(payer_group or "")
    if g is None and payer_group:
        fam = _family(payer_group)
        g = next((v for k, v in groups.items() if _family(k) == fam and (v.get("n") or 0) >= MIN_ANSWERS), None)
    if g and (g.get("n") or 0) >= MIN_ANSWERS:
        base = int(g["p90"])
    elif t.get("all"):
        base = int(t["all"]["p90"])
    else:
        base = DEFAULT_RESPONSE_DAYS
    base = max(1, base)
    if work in (None, "claim"):
        return base
    if work in ("corrected", "resubmitted", "sent_claim", "secondary"):
        return base + CLAIM_TRANSIT_DAYS
    if work in ("appeal", "records", "reprocess", "sent", "fax"):
        kind = payer_kind or _grp_kind(payer_group)[1]
        return max(base, APPEAL_WAIT.get(kind or "other", APPEAL_WAIT["other"]))
    if work in ("call", "follow_up"):
        return max(base, CALL_WAIT_DAYS)
    if work == "forwarded":
        return FORWARD_WAIT_DAYS
    return base


# ------------------------------------------------------------------------------- the payer's record for a pattern
RECOVERY_MIN = 5                # fewer earlier items of a pattern than this: no rate
_RECOVERY_CACHE: dict = {}


def _pattern_key(item: dict) -> tuple:
    """An item's pattern: payer group x code x reason (the CARC; the signal when the item has none, as for a short payment)."""
    return (item.get("payer_group") or "", item.get("procedure_code") or "", str(item.get("carc") or item.get("signal") or ""))


# The rules of an item the practice took back to the payer outside the app (EMA's notes and exports, the 835s): the payer refused it
# again, or let its usual time pass
ASKED_RULES = frozenset({"work_answered", "work_stale", "follow_up_due", CORRECTED_AGAIN_RULE})


def billed_patient_note(note: str | None) -> bool:
    """Whether a Sent's note says that the patient was billed. "Billed the patient's Medicare Advantage plan" is a claim to a payer."""
    note = str(note or "")
    return note.startswith(BILLED_PATIENT) and not _PATIENTS_PLAN.match(note[len(BILLED_PATIENT):])


def was_asked(item: dict) -> bool:
    """Whether the payer was asked about an item again, and has answered or had the time to: a person sent it (never a bill to the
    patient), or work on file went to the payer. An item still waiting for its answer says nothing yet, and one nobody worked never says
    what the payer does when asked (25 Dec 2026): nor does one marked Lost that was never sent. A refusal that names another plan
    goes to that plan: the payer that refused it is not asked again."""
    if str(item.get("carc") or "") in WRONG_PAYER_CARCS:
        return False
    if item.get("state_rule") in ASKED_RULES:
        return True
    sent = item.get("appealed_at") or item.get("status") == "appealed"
    return bool(sent) and item.get("work_state") != "waiting" and not billed_patient_note(item.get("notes"))


def _agreed(item: dict) -> bool:
    """Whether an item the payer was asked about again reads as settled, though no payment closed it here: its answer paid or allowed it
    (EMA shows a check whose remittance is not on file; every unit allowed, on the patient), or a person closed it as done."""
    return item.get("status") == "resolved" or item.get("work_state") == "done" or \
        item.get("state_rule") == "work_answered" and "(paid $" in str(item.get("state_basis") or "")


def recovery_table(conn: sqlite3.Connection) -> dict:
    """RemitWatch's own record of every pattern (payer group x code x reason), from all the items it ever listed, open or
    closed: {pattern: {'n', 'paid', 'lost', 'asked', 'agreed'}}. 'paid': closed as paid (by the analysis on a later payment, or by a
    person who recorded a recovery); 'lost': marked Lost or let go; 'asked': taken back to the payer and answered (was_asked);
    'agreed': those of them the payer paid or allowed (_agreed). Worked out once per store state."""
    if not _table(conn, "findings"):
        return {}
    cols = _cols(conn, "findings")
    if not {"payer_group", "procedure_code", "carc", "signal", "status"} <= cols:
        return {}
    stamp = conn.execute("SELECT COUNT(*), MAX(rowid) FROM findings").fetchone()
    key = (id(conn), tuple(stamp))
    if key in _RECOVERY_CACHE:
        return _RECOVERY_CACHE[key]
    auto = "auto_note" if "auto_note" in cols else "NULL"
    rec = "recovered_cents" if "recovered_cents" in cols else "0"
    asks = ("status", "appealed_at", "notes", "work_state", "state_rule", "state_basis", "carc")
    more = ", ".join(c if c in cols else "NULL" for c in asks)
    out: dict = {}
    for grp, code, carc, sig, cat, status, note, cents, *own in conn.execute(
            f"""SELECT payer_group, procedure_code, carc, signal, category, status, {auto}, {rec}, {more} FROM findings
                WHERE category IN ('denial', 'bundling', 'downcoding', 'underpayment')"""):
        k = (grp or "", code or "", str(carc or sig or ""))
        d = out.setdefault(k, {"n": 0, "paid": 0, "lost": 0, "asked": 0, "agreed": 0})
        d["n"] += 1
        if was_asked(it := dict(zip(asks, own))):
            d["asked"] += 1
            d["agreed"] += _agreed(it)
        if status == "resolved" and (note or (cents or 0) > 0):
            d["paid"] += 1
        elif status in ("lost", "dismissed"):
            d["lost"] += 1
    if len(_RECOVERY_CACHE) > 4:
        _RECOVERY_CACHE.clear()
    _RECOVERY_CACHE[key] = out
    return out


def recovery_of(conn: sqlite3.Connection, item: dict, table: dict | None = None) -> dict:
    """The payer's record for the item's pattern, the item itself left out: {'n', 'paid', 'lost', 'asked' and 'agreed' (those taken back
    to the payer, and those of them it paid or allowed: recovery_table), 'rate' (None under RECOVERY_MIN earlier items), 'basis'}. What
    the worklist multiplies an item's dollars by (non-negotiable 4)."""
    t = table if table is not None else recovery_table(conn)
    k = _pattern_key(item)
    d = dict(t.get(k) or {"n": 0, "paid": 0, "lost": 0, "asked": 0, "agreed": 0})
    if d["n"] and item.get("status") not in ("resolved", "lost", "dismissed"):
        d["n"] -= 1             # this item, still open
        if was_asked(item):
            d["asked"], d["agreed"] = max(d["asked"] - 1, 0), max(d["agreed"] - _agreed(item), 0)
    grp, code, reason = k
    from .codes import shared_group
    what = f"{'payers of its kind' if shared_group(grp) else grp or 'this payer'}, {code or 'this code'}, {reason}"
    if d["n"] < RECOVERY_MIN:
        return dict(d, rate=None, basis=f"Too few earlier items like this ({d['n']}: {what}) to give a rate")
    rate = round(d["paid"] / d["n"], 3)
    return dict(d, rate=rate, basis=f"{d['paid']} of the {d['n']} earlier items like this ({what}) were later paid")


# ------------------------------------------------------------------------------------------------ gathering the facts
def _list(v: Any) -> list:
    """An evidence value as a list: some items keep a count where others keep the rows."""
    return list(v) if isinstance(v, (list, tuple)) else []


def _item_codes(item: dict) -> list[str]:
    out = []
    for c in (item.get("billed_code"), item.get("original_procedure_code"), item.get("procedure_code")):
        if c and c not in out:
            out.append(c)
    return out


def _service_keys(item: dict) -> list[tuple]:
    """The (date, code) services an item is about: its line, or the codes a claim-level or EMA-only item lists."""
    ev = _ev(item)
    svc = item.get("service_date")
    if item.get("line_key"):
        return [(svc, c) for c in _item_codes(item)] if svc else []
    out: list[tuple] = []
    for p in _list(ev.get("unpaid")):
        if isinstance(p, (list, tuple)) and len(p) == 2 and p[0]:
            out.append((p[1] or svc, p[0]))
    for ln in _list(ev.get("lines")):
        if isinstance(ln, (list, tuple)) and len(ln) >= 2:
            # EMA items list [code, date, ...]; NO_ANSWER and REJECTED from the exports list [date, code, ...] or dicts
            a, b = ln[0], ln[1]
            if isinstance(a, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", a or ""):
                out.append((a, b))
            elif b and isinstance(b, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", b[:10] or ""):
                out.append((b[:10], a))
        elif isinstance(ln, dict) and (ln.get("cpt") or ln.get("code")):
            out.append((ln.get("service_date") or ln.get("svc") or svc, ln.get("cpt") or ln.get("code")))
    if not out:
        for c in _list(ev.get("codes")):
            if c and svc:
                out.append((svc, c))
    if not out and svc and item.get("procedure_code"):
        out.append((svc, item["procedure_code"]))
    seen, uniq = set(), []
    for k in out:
        if k[0] and k[1] and k not in seen:
            seen.add(k)
            uniq.append(k)
    return uniq


def _links_of(item: dict, outcome: dict | None) -> list[int]:
    ev = _ev(item)
    lks: list[int] = []
    for v in [(outcome or {}).get("link"), item.get("ema_link"), ev.get("ema_link")] + _list(ev.get("ema_links")):
        try:
            if v is not None and int(v) not in lks:
                lks.append(int(v))
        except (TypeError, ValueError):
            continue
    for ln in (outcome or {}).get("lines") or []:
        try:
            if ln and ln[0] is not None and int(ln[0]) not in lks:
                lks.append(int(ln[0]))
        except (TypeError, ValueError):
            continue
    return lks


def _r835(conn: sqlite3.Connection, items: list[dict]) -> dict[str, dict]:
    """Every 835 adjudication of each item's services (its bill: every submission, every payer), reversals paired, with
    each line's reasons and remarks, and the takebacks (PLB) whose reference names the claim; for an item about a skin
    substitute's application code, every (date, code) its bill carries ('bill_services')."""
    from .codes import is_skin_substitute_application
    out: dict[str, dict] = {f["finding_id"]: {"rows": [], "plb": [], "bill": bill_of(f.get("patient_control_number"))}
                            for f in items}
    if not _table(conn, "claims") or not _table(conn, "lines"):
        return out
    want: dict[str, list] = {}
    for f in items:
        b = bill_of(f.get("patient_control_number"))
        if b:
            want.setdefault(b, []).append(f)
    if not want:
        return out
    tcols = _cols(conn, "transactions")
    ccols = _cols(conn, "claims")
    lcols = _cols(conn, "lines")
    has_adj = _table(conn, "adjustments")
    has_rmk = _table(conn, "remarks")
    method = "t.payment_method" if "payment_method" in tcols else "NULL"
    trace = "t.trace_number" if "trace_number" in tcols else "c.trace_number"
    recv = "c.received_date" if "received_date" in ccols else "NULL"
    freq = "c.claim_frequency_code" if "claim_frequency_code" in ccols else "NULL"
    pccn = "c.payer_claim_control_number" if "payer_claim_control_number" in ccols else "NULL"
    xover = "c.crossover_carrier_name" if "crossover_carrier_name" in ccols else "NULL"
    corr = "c.corrected_payer_name" if "corrected_payer_name" in ccols else "NULL"
    corr_id = "c.corrected_payer_id" if "corrected_payer_id" in ccols else "NULL"
    # the claim number as the payer has it, where it misread ours (store.own_numbers)
    as_read = (f"CASE WHEN c.other_refs LIKE '%\"{AS_READ}\"%' THEN json_extract(c.other_refs, '$.{AS_READ}') END" if "other_refs" in ccols else "NULL")
    # the answering payer's own id (N1*PR, REF*2U): an 835 may name the payer to bill by its id alone (_payer_answered)
    pid = ("COALESCE(c.payer_id, t.payer_id)" if "payer_id" in ccols and "payer_id" in tcols else
           "c.payer_id" if "payer_id" in ccols else "t.payer_id" if "payer_id" in tcols else "NULL")
    cpat = "c.patient_responsibility_cents" if "patient_responsibility_cents" in ccols else "NULL"
    lcn = "l.line_control_number" if "line_control_number" in lcols else "NULL"
    units = "l.paid_units" if "paid_units" in lcols else "NULL"
    ounits = "l.original_units" if "original_units" in lcols else "NULL"
    mods = "l.modifiers" if "modifiers" in lcols else "NULL"
    allowed = "l.allowed_cents" if "allowed_cents" in lcols else "NULL"
    sup = "COALESCE(t.superseded, 0)" if "superseded" in tcols else "0"
    # when RemitWatch read the remittance (its file's ingested_at): an 835 often comes days before the payment date it
    # carries (the EFT's), so only this says whether a payment was on file when a person decided (_decide, a reopen). The
    # dashboard's copy keeps no file of a payment: there it is unknown
    has_read = "file_sha256" in tcols and _table(conn, "files") and "ingested_at" in _cols(conn, "files")
    read = "fl.ingested_at" if has_read else "NULL"
    read_join = "LEFT JOIN files fl ON fl.sha256 = t.file_sha256" if has_read else ""
    bills = sorted(want)
    rows_by_bill: dict[str, list] = {}
    for part in _chunks(bills):
        _temp(conn, "st_b", ["bill TEXT PRIMARY KEY", "hi TEXT"], [(b, b + "~") for b in part])
        cur = conn.execute(f"""SELECT b.bill, c.claim_key, c.patient_control_number, c.claim_status_code, c.payer_name,
                    t.payment_date, {trace}, {method}, {recv}, {freq}, {pccn}, {xover}, c.charge_cents, c.paid_cents, {cpat},
                    l.line_key, COALESCE(l.service_date, c.statement_from), l.procedure_code, l.original_procedure_code, {mods},
                    l.charge_cents, l.paid_cents, {allowed}, {units}, {ounits}, {lcn}, c.transaction_key, c.claim_filing_indicator,
                    {read}, {corr}, {corr_id}, {pid}, {as_read}
                FROM temp.st_b b JOIN claims c ON c.patient_control_number >= b.bill AND c.patient_control_number < b.hi
                JOIN transactions t ON t.transaction_key = c.transaction_key
                {read_join}
                LEFT JOIN lines l ON l.claim_key = c.claim_key
                WHERE {sup} = 0""")
        for r in cur.fetchall():
            if bill_of(r[2]) != r[0]:
                continue
            rows_by_bill.setdefault(r[0], []).append(r)
    _drop(conn, "st_b")
    # reasons and remarks of those lines and claims
    lkeys = sorted({r[15] for rs in rows_by_bill.values() for r in rs if r[15]})
    ckeys = sorted({r[1] for rs in rows_by_bill.values() for r in rs if r[1]})
    adj_l: dict[str, list] = {}
    adj_c: dict[str, list] = {}
    rmk_l: dict[str, list] = {}
    rmk_c: dict[str, list] = {}
    # what the detection run's ledger found the payer's recoupments (PLB WO, FB, J1 naming a claim, on any later check)
    # took from each payment, and whether that takeback is on an item of its own (detect._save_taken): paid_proof never
    # counts what an unlisted takeback took as paid
    taken_l: dict[str, tuple] = {}
    if lkeys and _table(conn, "ledger_taken"):
        listed = "listed" if "listed" in _cols(conn, "ledger_taken") else "0"
        for part in _chunks(lkeys):
            taken_l.update((r[0], (r[1] or 0, int(r[2] or 0), r[3])) for r in conn.execute(
                f"SELECT line_key, taken_cents, {listed}, taken_on FROM ledger_taken WHERE line_key IN ({','.join('?' * len(part))})", part))
    # and what the payer's reversals took from each payment, as the same ledger paired them (detect._save_taken's
    # ledger_reversed: by the payer's ids and names seen together on the claim, of the reversal's own amount), so a
    # payment's standing is read as detection's paid_cover reads it (settled._paid_standing). None where no detection run
    # of this build made the table: the states' own pairing reads it then
    rev_l: dict[str, int] | None = None
    back_l: dict[str, str] = {}         # a payment reversed, whose money the payer sent back since: the day it came
    if _table(conn, "ledger_reversed"):
        rev_l = {}
        back = "back_cents, back_on" if "back_cents" in _cols(conn, "ledger_reversed") else "NULL, NULL"
        for part in _chunks(lkeys):
            for lk, cents, came, on in conn.execute(
                    f"SELECT line_key, reversed_cents, {back} FROM ledger_reversed WHERE line_key IN ({','.join('?' * len(part))})", part):
                rev_l[lk] = max(0, int(cents or 0) - int(came or 0))
                if came:
                    back_l[lk] = on
    if has_adj and (lkeys or ckeys):
        _temp(conn, "st_lk", ["k TEXT PRIMARY KEY"], [(k,) for k in lkeys])
        _temp(conn, "st_ck", ["k TEXT PRIMARY KEY"], [(k,) for k in ckeys])
        for lk, g, rc, amt in conn.execute("""SELECT a.line_key, a.group_code, a.reason_code, a.amount_cents FROM adjustments a
                                               WHERE a.line_key IN (SELECT k FROM temp.st_lk)"""):
            adj_l.setdefault(lk, []).append((g or "", rc or "", amt or 0))
        for ck, g, rc, amt in conn.execute("""SELECT a.claim_key, a.group_code, a.reason_code, a.amount_cents FROM adjustments a
                                               WHERE a.claim_key IN (SELECT k FROM temp.st_ck) AND a.line_key IS NULL"""):
            adj_c.setdefault(ck, []).append((g or "", rc or "", amt or 0))
        if has_rmk:
            for lk, code in conn.execute("SELECT r.line_key, r.code FROM remarks r WHERE r.line_key IN (SELECT k FROM temp.st_lk)"):
                rmk_l.setdefault(lk, []).append(code)
            for ck, code in conn.execute("""SELECT r.claim_key, r.code FROM remarks r WHERE r.claim_key IN (SELECT k FROM temp.st_ck)
                                            AND r.line_key IS NULL"""):
                rmk_c.setdefault(ck, []).append(code)
        _drop(conn, "st_lk", "st_ck")
    plb_by_bill: dict[str, list] = {}
    if _table(conn, "plb") and "reference" in _cols(conn, "plb"):
        pcns = sorted({r[2] for rs in rows_by_bill.values() for r in rs if r[2]})
        # a payer's own claim number that names one claim of a bill: a recoupment written 'WO:<that number>' names that claim
        # (the ledger reads it so: detect._plb_names; fx-ledger-r2-9), also with the two digits Medicare writes before it. An
        # entry that gave money back and names no claim is the claim's the last analysis settled it on (returned.claims_of)
        settled, less = returned.claims_of(conn), returned.less_than_said(conn)
        by_number: dict[str, set] = {}
        for rs in rows_by_bill.values():
            for r in rs:
                if r[10] and r[2]:
                    by_number.setdefault(str(r[10]).strip().upper(), set()).add(r[2])
        if pcns:
            _temp(conn, "st_pc", ["pcn TEXT PRIMARY KEY"], [(p,) for p in pcns])
            held = {x.upper(): x for x in pcns}
            # a remittance delivered twice is read once: the PLB entries of a superseded copy are not a second takeback (the
            # claims above leave it out the same way; review A1)
            plb_sup = ("""AND NOT EXISTS (SELECT 1 FROM transactions t WHERE t.transaction_key = p.transaction_key
                                             AND COALESCE(t.superseded, 0) <> 0)""" if "superseded" in tcols else "")
            ours = set(pcns)
            one = lambda w: next(iter(by_number[w])) if len(by_number.get(w, ())) == 1 else None        # noqa: E731
            for pid, ref, rc, amt, paid_on, payer, tr, ptk in conn.execute(
                    f"""SELECT p.id, p.reference, p.reason_code, p.amount_cents, p.payment_date, p.payer_name, p.trace_number, p.transaction_key
                       FROM plb p WHERE p.reference IS NOT NULL AND p.reason_code IN ('WO','FB','72','J1','L6','CS','C5') {plb_sup}"""):
                # the claim id in any letter case, by its whole number (returned.ours), else the payer's number
                hit = returned.ours(ref, held)
                if not hit:
                    found = set(returned.by_number(returned.words_of(ref), one))
                    hit = next(iter(found)) if len(found) == 1 else None
                own = not hit and settled.get(pid) in ours
                hit = settled[pid] if own else hit
                if hit:
                    # 'tk' and 'trace': the check that carries it, kept only to pair it with a reversal on that check (never shown);
                    # 'came' and 'booked': an entry that brought less than it says (returned.less_than_said)
                    plb_by_bill.setdefault(bill_of(hit), []).append({"reason": rc, "cents": amt or 0, "date": paid_on, "payer": payer,
                                                                      "check_tail": tail(tr), "claim_id": hit, "tk": ptk, "trace": tr,
                                                                      **({"settled": True} if own else {}),
                                                                      **(dict(zip(("came", "booked"), less[pid])) if pid in less else {})})
            _drop(conn, "st_pc")
    for b, fs in want.items():
        recs = []
        for r in rows_by_bill.get(b, []):
            # 'trace': the check's whole number, kept only to match EMA's postings of the same check (never shown)
            recs.append({"claim_key": r[1], "pcn": r[2], "status": str(r[3] or ""), "payer": r[4], "date": r[5], "check_tail": tail(r[6]),
                         "trace": r[6],
                         "method": r[7], "received": r[8], "freq": r[9], "pccn": r[10], "crossover": r[11], "claim_charge": r[12],
                         "claim_paid": r[13], "claim_pr": r[14], "line_key": r[15], "svc": r[16], "code": r[17], "ocode": r[18],
                         "modifiers": r[19], "charge": r[20], "paid": r[21], "allowed": r[22], "units": r[23], "ounits": r[24],
                         "lcn": r[25], "tk": r[26], "cfi": r[27], "read": r[28], "corrected": r[29], "corrected_id": r[30],
                         "payer_id": r[31], "read_as": r[32],
                         "taken": (taken_l.get(r[15]) or (0, 0, None))[0] if r[15] else 0,
                         "taken_listed": (taken_l.get(r[15]) or (0, 0, None))[1] if r[15] else 0,
                         "taken_on": (taken_l.get(r[15]) or (0, 0, None))[2] if r[15] else None,
                         "rev_taken": None if rev_l is None else rev_l.get(r[15], 0) if r[15] else 0,
                         "adj": adj_l.get(r[15], []) if r[15] else [], "rmk": rmk_l.get(r[15], []) if r[15] else [],
                         "cadj": adj_c.get(r[1], []), "crmk": rmk_c.get(r[1], [])})
        _pair_reversals(recs)
        for x in recs:
            if x["line_key"] in back_l:         # its money came back: the payment stands again
                x["reversed_by"], x["back_on"] = None, back_l[x["line_key"]]
        for f in fs:
            keys = set(_service_keys(f))
            codes = {c for _s, c in keys}
            dates = {s for s, _c in keys}
            if any(is_skin_substitute_application(c) for c in codes):
                # what the whole bill carries (every submission): whether a skin substitute's product went with this
                # application on the same day (skin_scope)
                out[f["finding_id"]]["bill_services"] = sorted({(x["svc"], c) for x in recs for c in (x["code"], x["ocode"]) if c},
                                                               key=lambda k: (k[0] or "", k[1]))
            mine = []
            for x in recs:
                if x["line_key"] is None:
                    # a claim with no service lines (a whole-claim answer): it answers every service of the claim
                    if x["pcn"] and (not dates or x["svc"] in dates or x["svc"] is None):
                        mine.append(x)
                    continue
                if (x["svc"], x["code"]) in keys or (x["svc"], x["ocode"]) in keys or (not dates and (x["code"] in codes or x["ocode"] in codes)):
                    mine.append(x)
            mine.sort(key=lambda x: (x["date"] or "", x["status"] == "22", x["claim_key"] or "", x["line_key"] or ""))
            out[f["finding_id"]]["rows"] = mine
            out[f["finding_id"]]["plb"] = plb_by_bill.get(b, [])
            # every answer of the bill, every date and claim id (the same list for each item of the bill): what detection
            # reads of the bill as a whole, a primary payment of another date standing for a duplicate's whole-claim denial
            # (settled._bare_settled), and what the claim's other lines needed from the second payer (_second_paid_on_claim)
            out[f["finding_id"]]["bill_rows"] = recs
            # the bill's other lines of the item's dates: a corrected claim that billed the service again under another code
            # (guard A's recode, settled.paid_on_work)
            out[f["finding_id"]]["day_rows"] = [x for x in recs if x["line_key"] and x["svc"] in dates and x not in mine]
    return out


def _same_payer_name(a: dict, b: dict) -> bool:
    """The same payer by its name alone (a company that reprocessed a claim under another of its products, a Medicare
    Advantage plan say, reverses the first answer under the new product's filing indicator)."""
    from .codes import normalize_payer
    if not a.get("payer") or not b.get("payer"):
        return False
    na, nb = normalize_payer(a["payer"])[0], normalize_payer(b["payer"])[0]
    return na == nb and na != "Unknown"


def _same_claim_number(a: dict, b: dict) -> bool:
    """Two answers of one claim by the payer's own records, whatever payer group their names fall in: the same non-empty
    payer claim number (CLP07) and the same claim id (sweep fix 3, P3)."""
    na, nb = str(a.get("pccn") or "").strip(), str(b.get("pccn") or "").strip()
    return bool(na) and na == nb and bool(a.get("pcn")) and a.get("pcn") == b.get("pcn")


def _pair_reversals(recs: list[dict], amount: Callable[[dict], int] = lambda x: x.get("paid") or 0) -> None:
    """Mark each status-22 line with the line it reverses, and that line as reversed (`amount`: what a line paid). A reversal repeats the
    received date of the claim it reverses (or a later one, the date the payer received the request to reprocess), so a line the
    payer received after the reversal's received date is never its pair; among the rest (same payer, code and charge, answered on
    or before the reversal):
    - the answer whose reasons the reversal negates exactly (one that gives none: the opposite payment), an answer dated before the
      reversal over one on its own remittance (the new answer, which may repeat the old one cent for cent), then the same received
      date, the same claim number, the same group, the newest. Every reversal looks for such an answer first;
    - else an older answer under the reversal's own claim number (or where one of the two has none), or one with the opposite payment:
      the payer ran that claim again. Never an answer of its own day for other reasons: that is the new one. Nor an older one
      under another number: that is another copy of the claim (1 Jan 2027: 800 new answers of three years were read as undone because
      the old one never reached us, and payments as taken back by the reversal of a duplicate's refusal).
    The same payer by name counts too when the filing indicator moved the claim to another of its products (a reversal then carries the
    new product's indicator); and so does any payer group when the answer carries the reversal's own payer claim number
    (CLP07) and claim id (a company that reverses under another of its names: UMR's reversal of an answer it gave as
    Wausau, sweep fix 3 P3). Results pairs them by this very function (results._pair_group). A reversal of an answer the archive
    does not hold stays unpaired: so does a second one of a claim number whose own answers on file were undone before (2 Jan 2027: a
    supplement took a claim back twice, and its payment of the corrected claim for the like amount was read as the one undone)."""
    for x in recs:
        x.setdefault("reversed_by", None)
        x.setdefault("reverses", None)
    key = lambda r: str(r.get("line_key") or r.get("claim_key") or "")                   # noqa: E731
    on = lambda r: str(r.get("date") or "")                                              # noqa: E731
    reasons = lambda r, sign=1: sorted((g, c, sign * a) for g, c, a in r.get("adj") or ())     # noqa: E731
    one_number = lambda o, x: bool(o.get("pccn")) and o.get("pccn") == x.get("pccn")     # noqa: E731
    backs = sorted((r for r in recs if r.get("status") == "22"), key=lambda r: (on(r), key(r)))
    for exact in (True, False):
        for x in backs:
            if x["reverses"]:
                continue
            rx, gx, undone = x.get("received"), row_group(x)[0], reasons(x, -1)

            def fits(o: dict) -> bool:
                back = amount(o) != 0 and amount(o) == -amount(x)
                if exact:
                    return reasons(o) == undone if undone else back
                return on(o) < on(x) and (back or one_number(o, x) or not o.get("pccn") or not x.get("pccn"))
            cands = [o for o in recs if o is not x and o.get("status") != "22" and not o.get("reversed_by") and on(o) <= on(x)
                     and (_same_payer(row_group(o)[0], gx) or _same_payer_name(o, x) or _same_claim_number(o, x))
                     and o.get("code") == x.get("code") and abs(o.get("charge") or 0) == abs(x.get("charge") or 0)
                     and (o.get("pccn") == x.get("pccn") or not o.get("pccn") or not x.get("pccn") or o.get("pcn") == x.get("pcn"))
                     and not (rx and o.get("received") and o["received"] > rx) and fits(o)]
            if not cands:
                continue
            pick = max(cands, key=lambda o: (on(o) < on(x), bool(rx) and o.get("received") == rx, one_number(o, x), amount(o) == -amount(x),
                                             _same_payer(row_group(o)[0], gx), on(o), key(o)))
            own = [o for o in recs if o.get("status") != "22" and one_number(o, x) and o.get("code") == x.get("code")
                   and abs(o.get("charge") or 0) == abs(x.get("charge") or 0) and on(o) <= on(x)]
            if own and pick.get("pccn") and not one_number(pick, x) and all(o.get("reversed_by") for o in own):
                continue
            pick["reversed_by"] = key(x)
            x["reverses"] = key(pick)


def _ema(conn: sqlite3.Connection, items: list[dict], outcomes: dict) -> dict[str, dict]:
    """Each item's EMA lines (its outcome's lines, else its bill's mapped lines of its services), their payments,
    reasons, status and action history, and the surgery center's twin line when EMA has one."""
    out: dict[str, dict] = {f["finding_id"]: {"lines": [], "pays": [], "reasons": [], "events": [], "twins": [], "links": []}
                            for f in items}
    if not _table(conn, "ema_lines"):
        return out
    ecols = _cols(conn, "ema_lines")
    want: dict[str, list] = {}         # fid -> [(link, svc, cpt)]
    need_map: dict[str, list] = {}     # fid -> bill, services (no outcome lines)
    bare: dict[str, str] = {}          # fid -> its own claim id: a whole claim denied with no service lines on file
    for f in items:
        fid = f["finding_id"]
        o = outcomes.get(fid) or {}
        lines = [(int(ln[0]), ln[1], ln[2]) for ln in o.get("lines") or [] if ln and ln[0] is not None]
        if lines:
            want[fid] = lines
            continue
        lks = _links_of(f, o)
        keys = _service_keys(f)
        if lks:
            want[fid] = [(lk, s, c) for lk in lks for s, c in keys] or [(lk, None, None) for lk in lks]
        elif not keys and f.get("signal") == "CLAIM_DENIED_UNPAID" and not f.get("line_key") and f.get("patient_control_number"):
            bare[fid] = f["patient_control_number"]
        b = bill_of(f.get("patient_control_number"))
        if b:
            need_map[fid] = [b, keys]
    by_claim: dict[str, list] = {}     # EMA's claim id -> its mapped links
    if need_map and _table(conn, "ema_link_map"):
        bills = sorted({v[0] for v in need_map.values()})
        by_bill: dict[str, list] = {}
        mcols = _cols(conn, "ema_link_map")
        fac = "COALESCE(m.facility, 0)" if "facility" in mcols else "0"
        cid = "m.claim_id" if "claim_id" in mcols else "NULL"
        for part in _chunks(bills):
            _temp(conn, "st_mb", ["bill TEXT PRIMARY KEY"], [(b,) for b in part])
            for b, lk, c in conn.execute(f"""SELECT m.bill, m.link, {cid} FROM ema_link_map m WHERE m.bill IN (SELECT bill FROM temp.st_mb)
                                             AND COALESCE(m.conflict, 0) = 0 AND {fac} = 0"""):
                by_bill.setdefault(b, []).append(lk)
                if c and lk not in by_claim.setdefault(c, []):
                    by_claim[c].append(lk)
        _drop(conn, "st_mb")
        for fid, (b, keys) in need_map.items():
            have = want.get(fid) or []
            for lk in by_bill.get(b, []):
                for s, c in keys:
                    if (lk, s, c) not in have:
                        have.append((lk, s, c))
            if have:
                want[fid] = have
    all_keys = sorted({k for v in want.values() for k in v}, key=lambda k: (k[0], k[1] or "", k[2] or ""))
    line_cols = [c for c in ("link", "svc", "cpt", "bill", "claim_id", "charges", "ins_paid", "ins_paid_no835", "contractual",
                             "noncontractual", "pat_paid_joined", "pat_adj_joined", "pat_join", "pat_after_denial", "balance",
                             "status", "status_class", "action", "action_on", "as_of", "facility", "twin_link", "units", "allowed",
                             "first_charge_posted", "first_posted", "last_posted", "first_ins_posting", "payer_group", "payer_kind",
                             "primary_payer", "secondary_payer", "denial_first_posted", "flags", "pat_charge_joined") if c in ecols]
    # a whole claim the payer denied with no service lines names no service to match EMA's lines by: EMA's lines of its own
    # claim id, kept apart ('bare_lines'), are read only for a charge taken off that claim (settled.charge_reversed)
    bare_links = sorted({lk for fid, pcn in bare.items() for lk in by_claim.get(pcn, [])})
    if bare_links:
        by_link: dict[int, list] = {}
        for part in _chunks(bare_links):
            _temp(conn, "st_bl", ["link INTEGER PRIMARY KEY"], [(x,) for x in part])
            for r in conn.execute(f"SELECT {', '.join('l.' + c for c in line_cols)} FROM temp.st_bl k JOIN ema_lines l ON l.link = k.link"):
                d = dict(zip(line_cols, r))
                by_link.setdefault(d["link"], []).append(d)
            _drop(conn, "st_bl")
        for fid, pcn in bare.items():
            out[fid]["bare_lines"] = [d for lk in by_claim.get(pcn, []) for d in by_link.get(lk, [])]
    if not all_keys:
        return out
    lines: dict[tuple, dict] = {}
    exact = [k for k in all_keys if k[1] is not None and k[2] is not None]
    loose = sorted({k[0] for k in all_keys if k[1] is None or k[2] is None})
    for part in _chunks(exact):
        _temp(conn, "st_el", ["link INTEGER", "svc TEXT", "cpt TEXT"], part)
        for r in conn.execute(f"""SELECT {', '.join('l.' + c for c in line_cols)} FROM temp.st_el k JOIN ema_lines l
                                  ON l.link = k.link AND l.svc = k.svc AND l.cpt = k.cpt"""):
            d = dict(zip(line_cols, r))
            lines[(d["link"], d["svc"], d["cpt"])] = d
    for part in _chunks(loose):
        _temp(conn, "st_ll", ["link INTEGER PRIMARY KEY"], [(x,) for x in part])
        for r in conn.execute(f"SELECT {', '.join('l.' + c for c in line_cols)} FROM temp.st_ll k JOIN ema_lines l ON l.link = k.link"):
            d = dict(zip(line_cols, r))
            lines[(d["link"], d["svc"], d["cpt"])] = d
    _drop(conn, "st_el", "st_ll")
    # the patient's money that two or more of the patient's claims of a day and code share, tied to each claim's line where
    # it meets what they leave open to the cent (the list fix of 11 Dec 2026)
    _tie_several(conn, list(lines.values()))
    keys_found = sorted(lines)
    pays: dict[tuple, list] = {}
    reasons: dict[tuple, list] = {}
    pcols = _cols(conn, "ema_line_payments")
    kjoin, tdate, tjoin = "", "NULL", ""
    for part in _chunks(keys_found):
        _temp(conn, "st_ek", ["link INTEGER", "svc TEXT", "cpt TEXT"], part)
        if pcols:
            in835 = "y.in_835" if "in_835" in pcols else "0"
            tkey = "y.trace_key" if "trace_key" in pcols else "NULL"
            # 'match' and 'cause': what the check match (ema_checks) made of the posting's check, beyond in_835 (an exact
            # match only): an 835's loosely, or with no 835 of its number the likely cause (posting_of_835 reads them);
            # 'trace_835': the 835 it paired the check with (by its number, exactly or loosely, or a misnumbered check's pair)
            kcols = _cols(conn, "ema_checks")
            # 'trace_cents': what the claims of the 835 of its number were paid in all, before anything the payer held back
            # (None when no 835 has its number): a check that brought less than the money is not where the money came from
            kok = {"check_no", "payer", "match", "cause", "damaged", "trace_key", "pair_trace", "trace_paid_cents"} <= kcols
            kmatch, kjoin = (("ck.match, ck.cause, ck.damaged, COALESCE(ck.trace_key, ck.pair_trace), ck.trace_paid_cents",
                              "LEFT JOIN ema_checks ck ON ck.check_no = y.check_no AND ck.payer = y.payer")
                             if kok else ("NULL, NULL, NULL, NULL, NULL", ""))
            # 'trace_date': the date of the 835 whose number the posting's check carries, exactly (in_835) or loosely (dashes,
            # letters' case, leading zeros, a long trace's last 10 characters: ema_checks keeps that 835 as its trace_key),
            # never a misnumbered check's pair, which is a guess. By the 835's primary key, kept in a compact store too. So a
            # takeback EMA posted late is told from one of money paid after it (the TAKEBACK rule; the release review's
            # states-1: a recoupment keyed with dashes had counted as a new taking)
            tdate, tjoin = (("t.payment_date", "LEFT JOIN transactions t ON t.transaction_key = "
                             + ("COALESCE(y.trace_key, ck.trace_key)" if kok else "y.trace_key"))
                            if "trace_key" in pcols and _table(conn, "transactions") else ("NULL", ""))
            for lk, svc, cpt, chk, posted, payer, grp, cents, i8, role, tk, td, km, kc, kd, kt, kp in conn.execute(
                    f"""SELECT y.link, y.svc, y.cpt, y.check_no, y.posted, y.payer, y.payer_group, y.ins_paid, {in835},
                               {'y.role' if 'role' in pcols else 'NULL'}, {tkey}, {tdate}, {kmatch}
                        FROM temp.st_ek k JOIN ema_line_payments y ON y.link = k.link AND y.svc = k.svc AND y.cpt = k.cpt
                        {kjoin} {tjoin}"""):
                pays.setdefault((lk, svc, cpt), []).append({"check": chk or "", "check_tail": tail(chk), "posted": posted, "payer": payer or "",
                                                           "group": grp, "cents": cents or 0, "in_835": bool(i8), "role": role,
                                                           "trace_key": tk, "trace_date": td, "match": km,
                                                           # a number a spreadsheet damaged is read as ema_checks reads it
                                                           "cause": "damaged" if kd and kc != "misnumbered" else kc,
                                                           "trace_835": tk or kt, "trace_cents": kp})
        if _table(conn, "ema_line_reasons"):
            for lk, svc, cpt, grp, code, cls, payer, contr, nonc, first, last in conn.execute(
                    """SELECT z.link, z.svc, z.cpt, z.grp, z.code, z.reason_class, z.payer, z.contractual, z.noncontractual,
                              z.first_posted, z.last_posted
                       FROM temp.st_ek k JOIN ema_line_reasons z ON z.link = k.link AND z.svc = k.svc AND z.cpt = k.cpt"""):
                reasons.setdefault((lk, svc, cpt), []).append({"grp": grp or "", "code": code or "", "cls": cls, "payer": payer or "",
                                                              "contr": contr or 0, "nonc": nonc or 0, "first": first, "last": last})
    _drop(conn, "st_ek")
    events: dict[int, list] = {}
    if _table(conn, "ema_link_events"):
        lks = sorted({k[0] for k in keys_found} | {lk for v in want.values() for lk, _s, _c in v})
        for part in _chunks(lks):
            _temp(conn, "st_ev", ["link INTEGER PRIMARY KEY"], [(x,) for x in part])
            for lk, kind, value, seen in conn.execute("""SELECT e.link, e.kind, e.value, e.first_seen FROM temp.st_ev k
                                                         JOIN ema_link_events e ON e.link = k.link"""):
                events.setdefault(lk, []).append({"kind": kind, "value": value, "first_seen": seen})
        _drop(conn, "st_ev")
    twins: dict[int, dict] = {}
    twin_links = sorted({ln.get("twin_link") for ln in lines.values() if ln.get("twin_link")})
    if twin_links:
        for part in _chunks(twin_links):
            _temp(conn, "st_tw", ["link INTEGER PRIMARY KEY"], [(x,) for x in part])
            for r in conn.execute(f"SELECT {', '.join('l.' + c for c in line_cols)} FROM temp.st_tw k JOIN ema_lines l ON l.link = k.link"):
                d = dict(zip(line_cols, r))
                twins.setdefault(d["link"], {})[(d["svc"], d["cpt"])] = d
        _drop(conn, "st_tw")
        _tie_several(conn, [d for v in twins.values() for d in v.values()])
    for f in items:
        fid = f["finding_id"]
        mine = [lines[k] for k in sorted(set(want.get(fid) or [])) if k in lines]
        if not mine:
            # loose keys (link only) give every line of the link; keep the item's services when it names any
            lk_only = {k[0] for k in want.get(fid) or [] if k[1] is None or k[2] is None}
            keys = set(_service_keys(f))
            mine = [ln for k, ln in sorted(lines.items()) if k[0] in lk_only and (not keys or (k[1], k[2]) in keys)]
        # one EMA line per service: the item's own claim number first, then a line with a charge, then the newest
        explicit = set(_links_of(f, outcomes.get(fid)))
        best: dict[tuple, tuple] = {}
        for ln in mine:
            rank = (ln["link"] in explicit, (ln.get("charges") or 0) > 0, ln.get("last_posted") or "", -ln["link"])
            cur = best.get((ln["svc"], ln["cpt"]))
            if cur is None or rank > cur[0]:
                best[(ln["svc"], ln["cpt"])] = (rank, ln)
        mine = [v[1] for _k, v in sorted(best.items(), key=lambda kv: (kv[0][0] or "", kv[0][1] or ""))]
        o = out[fid]
        o["lines"] = mine
        o["links"] = sorted({ln["link"] for ln in mine} | set(_links_of(f, outcomes.get(fid))))
        for ln in mine:
            k = (ln["link"], ln["svc"], ln["cpt"])
            o["pays"] += [dict(p, svc=ln["svc"], cpt=ln["cpt"], link=ln["link"]) for p in pays.get(k, [])]
            o["reasons"] += [dict(z, svc=ln["svc"], cpt=ln["cpt"], link=ln["link"]) for z in reasons.get(k, [])]
            tw = twins.get(ln.get("twin_link") or -1, {}).get((ln["svc"], ln["cpt"]))
            if tw:
                o["twins"].append(tw)
        for lk in o["links"]:
            o["events"] += [dict(e, link=lk) for e in events.get(lk, [])]
        o["pays"].sort(key=lambda p: (p["posted"] or "", p["check"]))
        o["reasons"].sort(key=lambda z: (z["first"] or "", z["grp"], z["code"]))
    # EMA's takebacks on the item's EMA claims, any line of them: a payer's recoupment naming the claim (a PLB) is posted on
    # whichever line EMA chose, often split over several rows of one day (plb_unbooked)
    neg_links = sorted({lk for o in out.values() for lk in o["links"]})
    if neg_links and pcols:
        negs: dict[int, list] = {}
        nets: dict[int, dict] = {}          # link -> {(check, its 835 on file): what EMA holds under it, every posting netted}
        # the checks that took a part of a claim's money back (evidence taken_checks): what EMA posted from each, service by service
        cuts = {f["finding_id"]: set(_ev(f).get("taken_checks") or ()) for f in items if (f.get("signal") or "") == "TAKEBACK"}
        cut, booked = set().union(*cuts.values()) if cuts else set(), {}
        for part in _chunks(neg_links):
            _temp(conn, "st_nl", ["link INTEGER PRIMARY KEY"], [(x,) for x in part])
            for lk, svc, cpt, chk, tkey, posted, payer, cents in conn.execute(
                    """SELECT y.link, y.svc, y.cpt, y.check_no, y.trace_key, y.posted, y.payer, y.ins_paid FROM temp.st_nl k
                       JOIN ema_line_payments y ON y.link = k.link WHERE COALESCE(y.ins_paid, 0) <> 0"""):
                on, under = nets.setdefault(lk, {}), (chk or "", tkey or "")
                on[under] = on.get(under, 0) + cents
                if tkey in cut:
                    booked.setdefault((lk, tkey), []).append((cpt, cents, str(posted or "")[:10]))
                if cents < 0:
                    negs.setdefault(lk, []).append({"link": lk, "svc": svc, "cpt": cpt, "check": chk or "", "posted": posted,
                                                    "payer": payer or "", "cents": cents, "trace_key": tkey or ""})
            _drop(conn, "st_nl")
        for fid, keys in cuts.items():
            got = [x for lk in out[fid]["links"] for tk in sorted(keys) for x in booked.get((lk, tk), ())]
            if got:
                by: dict[str, int] = {}
                for cpt, cents, _on in got:
                    by[cpt] = by.get(cpt, 0) + cents
                out[fid]["took"] = {"posted": max(x[2] for x in got), "by": sorted((c, n) for c, n in by.items() if n)}
        for o in out.values():
            if o["links"]:
                o["link_negs"] = sorted((p for lk in o["links"] for p in negs.get(lk, [])),
                                        key=lambda p: (p["posted"] or "", p["link"], p["svc"] or "", p["cpt"] or "", p["cents"]))
                o["link_nets"] = [(*under, cents) for lk in o["links"] for under, cents in sorted(nets.get(lk, {}).items())]
    # an item about a skin substitute's application code: every (date, code) EMA shows on its claims, so a product EMA holds
    # on the same claim and day is seen though no 835 carries it (skin_scope)
    from .codes import is_skin_substitute_application
    need = {f["finding_id"]: out[f["finding_id"]]["links"] for f in items if out[f["finding_id"]]["links"]
            and any(is_skin_substitute_application(c) for _s, c in _service_keys(f))}
    if need:
        held: dict[int, set] = {}
        for part in _chunks(sorted({lk for v in need.values() for lk in v})):
            _temp(conn, "st_sk", ["link INTEGER PRIMARY KEY"], [(x,) for x in part])
            for lk, svc, cpt in conn.execute("SELECT l.link, l.svc, l.cpt FROM temp.st_sk k JOIN ema_lines l ON l.link = k.link"):
                if cpt:
                    held.setdefault(lk, set()).add((svc, cpt))
            _drop(conn, "st_sk")
        for fid, lks in need.items():
            out[fid]["claim_services"] = sorted({x for lk in lks for x in held.get(lk, ())}, key=lambda k: (k[0] or "", k[1]))
    # an item about a share left for a second payer: every line of its EMA claims with its balance, and the payments posted
    # on the claims' other lines, so a second payer's payment EMA posted on another line of the claim is seen
    # (_second_paid_on_claim; sweep 3's judges: a supplement's payment of a whole claim's coinsurance posted on one line)
    # (and about a refusal whose line the patient paid: whether that is the visit's own copay, _own_share_paid)
    def patient_closed(f: dict) -> bool:
        ls = out[f["finding_id"]]["lines"]
        return f.get("category") in ("denial", "bundling") and any((ln.get("pat_paid_joined") or 0) > 0 for ln in ls) \
            and sum(ln.get("balance") or 0 for ln in ls) <= 0

    snb = {f["finding_id"]: out[f["finding_id"]]["links"] for f in items
           if out[f["finding_id"]]["links"] and (f.get("signal") == "SECONDARY_NOT_BILLED" or patient_closed(f))}
    if snb and "balance" in ecols and pcols:
        cl_lines: dict[int, list] = {}
        cl_pays: dict[int, list] = {}
        in835 = "y.in_835" if "in_835" in pcols else "0"
        off = " + ".join(f"COALESCE(l.{c}, 0)" for c in ("contractual", "noncontractual") if c in ecols) or "0"
        pat_paid = "l.pat_paid_joined" if "pat_paid_joined" in ecols else "0"
        for part in _chunks(sorted({lk for v in snb.values() for lk in v})):
            _temp(conn, "st_cl", ["link INTEGER PRIMARY KEY"], [(x,) for x in part])
            for lk, svc, cpt, bal, down, pat in conn.execute(f"""SELECT l.link, l.svc, l.cpt, l.balance, {off}, {pat_paid}
                                                                 FROM temp.st_cl k JOIN ema_lines l ON l.link = k.link"""):
                cl_lines.setdefault(lk, []).append({"link": lk, "svc": svc, "cpt": cpt, "balance": int(bal or 0),
                                                    "written": int(down or 0), "pat_paid": int(pat or 0)})
            for lk, svc, cpt, chk, posted, payer, grp, cents, i8, td in conn.execute(
                    f"""SELECT y.link, y.svc, y.cpt, y.check_no, y.posted, y.payer, y.payer_group, y.ins_paid, {in835}, {tdate}
                        FROM temp.st_cl k JOIN ema_line_payments y ON y.link = k.link {kjoin} {tjoin} WHERE COALESCE(y.ins_paid, 0) > 0"""):
                cl_pays.setdefault(lk, []).append({"link": lk, "svc": svc, "cpt": cpt, "check": chk or "", "check_tail": tail(chk),
                                                   "posted": posted, "payer": payer or "", "group": grp, "cents": int(cents or 0),
                                                   "in_835": bool(i8), "trace_date": td})
            _drop(conn, "st_cl")
        for fid, lks in snb.items():
            own = {(ln["link"], ln["svc"], ln["cpt"]) for ln in out[fid]["lines"]}
            out[fid]["claim_lines"] = [ln for lk in lks for ln in cl_lines.get(lk, [])]
            out[fid]["claim_pays"] = sorted((p for lk in lks for p in cl_pays.get(lk, []) if (p["link"], p["svc"], p["cpt"]) not in own),
                                            key=lambda p: (p["posted"] or "", p["check"], p["link"], p["svc"] or "", p["cpt"] or ""))
    return out


def _paid_elsewhere_item(f: dict) -> bool:
    """An item paid_on_corrected_claim may settle: an unpaid denied or bundled service (an 835 denial of a line or of a whole
    claim, a denial only EMA saw), never a claim no payer answered (claim_paid_in_ema reads EMA's payment of those), nor an
    item of its own rules (a second payer never billed, a credit)."""
    sig = f.get("signal") or ""
    return (f.get("category") in ("denial", "bundling") and sig not in OWN_RULES and sig not in CLAIM_SIGNALS
            and not (f.get("paid_cents") or 0))


def _initial(middle: Any) -> str:
    """A middle name's first letter, upper-cased ('' for none), as detect.resolve_elsewhere compares it."""
    return "".join(ch for ch in str(middle or "").upper() if ch.isalpha())[:1]


def _keys_837(conn: sqlite3.Connection, pcns: Iterable[str]) -> dict[str, tuple[set, set]]:
    """{claim id: ({keyed names}, {keyed names with the birth date})} of the 837s sent under these claim ids (x12_837 keeps
    the patient's keys since READ_VERSION 2); none where the store keeps no 837 or no keys."""
    out: dict[str, tuple[set, set]] = {}
    pcns = sorted({p for p in pcns if p})
    if not pcns or not _table(conn, "claims_837") or not {"patient_key", "person_key"} <= _cols(conn, "claims_837"):
        return out
    for part in _chunks(pcns):
        for pcn, nk, pk in conn.execute(f"""SELECT patient_control_number, patient_key, person_key FROM claims_837
                                            WHERE patient_control_number IN ({','.join('?' * len(part))})""", part):
            names, persons = out.setdefault(pcn, (set(), set()))
            if nk is not None:
                names.add(nk)
            if pk is not None:
                persons.add(pk)
    return out


def _paid_elsewhere(conn: sqlite3.Connection, items: list[dict], ema: dict[str, dict]) -> dict[str, list]:
    """For paid_on_corrected_claim: the 835 lines on the checks EMA posted to an unpaid denied service's own line. For each
    item _paid_elsewhere_item takes whose service is one EMA line: every insurance payment EMA posted to that line under a
    check number, netted check by check (a posting EMA took back under the same check leaves nothing of it: only a check
    whose postings on the line still add up to money counts); the 835s on file, not superseded, whose trace is that check
    (ema_ledger.check_key: leading zeros ignored); on them, the lines of the service's date and code on another bill (the
    item's own bill is the base's to read: paid_proof), each read with every answer of its own bill (a reversal paired, what
    a recoupment took: _r835), whether it names the item's patient and whether EMA's own maps put its claim id on another
    EMA claim. Each line carries what EMA's postings under its check net to on this service ('ema_net': it is this
    service's payment only when it paid exactly that, the link map's own vote by amount), whether EMA took insurance money
    back on the item's EMA claims under another check since it posted that one ('ema_taken_back': a recoupment whose
    remittance is not on file, or EMA's own posting moved), and which of the item's checks it is on ('check_ord', an ordinal:
    no check number leaves this function). An item EMA holds the same service of again for the same patient on another of
    its claims has no lines: the check's payment may be that claim's (a second lesion billed on a claim of its own, a second
    EMA claim of the visit). The patient is compared by the store's keyed names and person keys only (of the 835 claims,
    EMA's lines and postings, the 837s), never by a name, and no key leaves this function: a line carries 'same_patient' and
    'patient_by' ('person' or 'name').
    {finding id: [line, ...]}; [] wherever the store holds no such posting (a serverless store image reads EMA's A/R only,
    so it holds none), the posting has no check number, or no 835 on file carries its check."""
    out: dict[str, list] = {f["finding_id"]: [] for f in items}
    cand: dict[str, tuple] = {}
    for f in items:
        if not _paid_elsewhere_item(f):
            continue
        e = ema.get(f["finding_id"]) or {}
        lines = e.get("lines") or []
        if len(lines) != 1:
            continue
        ln = lines[0]
        here = (ln.get("link"), ln.get("svc"), ln.get("cpt"))
        # every insurance posting under a check, a takeback too: EMA's money on the line under that check is what they net to
        pays = [p for p in e.get("pays") or [] if (p.get("cents") or 0) != 0 and str(p.get("check") or "").strip()
                and (p.get("link"), p.get("svc"), p.get("cpt")) == here]
        if any((p.get("cents") or 0) > 0 for p in pays):
            cand[f["finding_id"]] = (f, ln, pays)
    if not cand or not all(_table(conn, t) for t in ("transactions", "claims", "lines")):
        return out
    from .ema_ledger import check_key
    nets: dict[str, dict] = {}          # finding id -> {check: what EMA's postings under it net to on the line, above $0}
    for fid, (_f, _ln, ps) in cand.items():
        per: dict[str, int] = {}
        for p in ps:
            k = check_key(p["check"])
            per[k] = per.get(k, 0) + int(p.get("cents") or 0)
        # a check number of zeros names no check
        nets[fid] = {k: v for k, v in per.items() if k and k.strip("0") and v > 0}
    keys = {k for v in nets.values() for k in v}
    digits = sorted(k for k in keys if k.isascii() and k.isdigit())
    sup = "COALESCE(t.superseded, 0) = 0" if "superseded" in _cols(conn, "transactions") else "1 = 1"
    _temp(conn, "st_pek", ["k TEXT PRIMARY KEY"], [(k,) for k in digits])
    _temp(conn, "st_pet", ["k TEXT PRIMARY KEY"], [(k,) for k in sorted(keys - set(digits))])
    txs: dict[str, str] = {}            # an 835 payment's transaction key -> its check, as check_key reads it
    for tk, trace in conn.execute(f"""SELECT t.transaction_key, t.trace_number FROM transactions t
                                      WHERE {sup} AND t.trace_number IS NOT NULL
                                        AND (ltrim(trim(t.trace_number), '0') IN (SELECT k FROM temp.st_pek)
                                             OR trim(t.trace_number) IN (SELECT k FROM temp.st_pet))"""):
        ck = check_key(trace)
        if ck in keys:
            txs[tk] = ck
    _drop(conn, "st_pek", "st_pet")
    if not txs:
        return out
    ocode = "l.original_procedure_code" if "original_procedure_code" in _cols(conn, "lines") else "NULL"
    by_check: dict[str, list] = {}
    # only the lines of the services' own dates: a large payer check carries thousands of other patients' lines
    _temp(conn, "st_ped", ["d TEXT PRIMARY KEY"], [(str(ln.get("svc") or "")[:10],) for _f, ln, _p in cand.values() if ln.get("svc")])
    for part in _chunks(sorted(txs)):
        _temp(conn, "st_pex", ["tk TEXT PRIMARY KEY"], [(t,) for t in part])
        for tk, lk, pcn, svc, code, oc in conn.execute(
                f"""SELECT c.transaction_key, l.line_key, c.patient_control_number, COALESCE(l.service_date, c.statement_from),
                           l.procedure_code, {ocode}
                    FROM claims c JOIN lines l ON l.claim_key = c.claim_key WHERE c.transaction_key IN (SELECT tk FROM temp.st_pex)
                      AND substr(COALESCE(l.service_date, c.statement_from), 1, 10) IN (SELECT d FROM temp.st_ped)"""):
            if lk and pcn:
                by_check.setdefault(txs[tk], []).append((lk, pcn, str(svc or "")[:10], code, oc))
        _drop(conn, "st_pex")
    _drop(conn, "st_ped")
    # finding id -> [(line key, claim id, date, code, its code billed, EMA's postings under its check, what they net to,
    # EMA took money back since, the check's ordinal)]
    hits: dict[str, list] = {}
    for fid, (f, ln, pays) in cand.items():
        bill, svc = bill_of(f.get("patient_control_number")), str(ln.get("svc") or "")[:10]
        codes = {c for c in [ln.get("cpt")] + _item_codes(f) if c}
        negs = [n for n in (ema.get(fid) or {}).get("link_negs") or [] if (n.get("cents") or 0) < 0]
        for i, ck in enumerate(sorted(nets[fid])):
            posted = [p for p in pays if check_key(p["check"]) == ck]
            first = min(str(p.get("posted") or "") for p in posted if (p.get("cents") or 0) > 0)
            # insurance money EMA took back on the item's EMA claims (any line: EMA posts a recoupment on whichever line it
            # chose) under another check, on or after the day it posted this one: the payment may not stand
            back = any(check_key(n.get("check")) != ck and str(n.get("posted") or "") >= first for n in negs)
            for lk, pcn, lsvc, code, oc in by_check.get(ck, []):
                if lsvc == svc and {code, oc} & codes and bill_of(pcn) != bill:
                    hits.setdefault(fid, []).append((lk, pcn, lsvc, code, oc, posted, nets[fid][ck], back, i))
    if not hits:
        return out
    ecols, pcols = _cols(conn, "ema_lines"), _cols(conn, "ema_line_payments")
    ema_keys: dict[tuple, tuple] = {}
    post_keys: dict[tuple, Any] = {}
    links = sorted({cand[fid][1].get("link") for fid in hits if cand[fid][1].get("link") is not None})
    for part in _chunks(links):
        q = ",".join("?" * len(part))
        if {"name_key", "person"} <= ecols:
            for lk, svc, cpt, nk, pk in conn.execute(f"SELECT link, svc, cpt, name_key, person FROM ema_lines WHERE link IN ({q})", part):
                ema_keys[(lk, svc, cpt)] = (nk, pk)
        if "name_key" in pcols:
            for lk, svc, cpt, chk, posted, payer, nk in conn.execute(
                    f"SELECT link, svc, cpt, check_no, posted, payer, name_key FROM ema_line_payments WHERE link IN ({q}) AND name_key IS NOT NULL",
                    part):
                post_keys[(lk, svc, cpt, chk or "", posted, payer or "")] = nk
    # EMA holds the same service (date and code) for the same patient again on another of its claims, with a charge: the
    # check's payment may be that claim's, so EMA's posting here ties no line on the check to this service alone. The
    # patient by EMA's own keys: the keyed name with the birth date where the item's line has one (a parent and a child of
    # one name differ), else the keyed name. Never the ASC's own facility claim of the service (a line the ledger marks a
    # facility's) or a line whose charge is gone
    if {"name_key", "person", "charges"} <= ecols:
        svc_keys = {fid: (cand[fid][1],) + ema_keys.get((cand[fid][1].get("link"), cand[fid][1].get("svc"), cand[fid][1].get("cpt")),
                                                        (None, None)) for fid in hits}
        pks = sorted({k[2] for k in svc_keys.values() if k[2] is not None})
        nks = sorted({k[1] for k in svc_keys.values() if k[2] is None and k[1] is not None})
        fac = "COALESCE(facility, 0) = 0" if "facility" in ecols else "1 = 1"
        again: dict[tuple, list] = {}
        for col, ks in (("person", pks), ("name_key", nks)):
            for part in _chunks(ks):
                for lk, svc, cpt, nk, pk in conn.execute(
                        f"""SELECT link, svc, cpt, name_key, person FROM ema_lines WHERE {col} IN ({','.join('?' * len(part))})
                            AND {fac} AND COALESCE(charges, 0) > 0""", part):
                    again.setdefault((svc, cpt), []).append((lk, nk, pk))
        for fid, (ln, enk, epk) in svc_keys.items():
            for lk, nk, pk in again.get((ln.get("svc"), ln.get("cpt")), []):
                if lk == ln.get("link"):
                    continue
                if (pk == epk) if epk is not None else (enk is not None and nk == enk):
                    del hits[fid]
                    break
        if not hits:
            return out
    # every answer of each paying line's own bill, reversals paired and recoupments read (the base's own reading, _r835)
    pseudo, at = [], {}
    for fid, hs in hits.items():
        for i, (lk, pcn, lsvc, code, oc, posted, net, back, ck_i) in enumerate(hs):
            pid = f"{fid}|{i}"
            pseudo.append({"finding_id": pid, "patient_control_number": pcn, "service_date": lsvc, "procedure_code": code,
                           "original_procedure_code": oc, "billed_code": None, "line_key": lk})
            at[pid] = (fid, lk, posted, net, back, ck_i)
    answers = _r835(conn, pseudo)
    # the patients' keys: of the 835 claims (the item's own and each paying line's), EMA's line and posting, the 837s
    from . import ema_reports as er
    er.register_functions(conn, create=False)       # rw_name_key with the store's salt (None where it has none)
    ccols = _cols(conn, "claims")
    corr = ("""CASE WHEN c.corrected_patient_last IS NOT NULL OR c.corrected_patient_first IS NOT NULL
                    THEN rw_name_key(COALESCE(c.corrected_patient_last, c.patient_last),
                                     COALESCE(c.corrected_patient_first, c.patient_first)) END"""
            if {"corrected_patient_last", "corrected_patient_first"} <= ccols else "NULL")
    # the middle name's initial, compared and never kept: one name with two initials is two people (a father and a son)
    mid = "c.patient_middle" if "patient_middle" in ccols else "NULL"
    claim_names: dict[str, set] = {}
    claim_mid: dict[str, str] = {}
    own_cks = sorted({f.get("claim_key") for f in (cand[fid][0] for fid in hits) if f.get("claim_key")})
    for part in _chunks(own_cks):
        for ck, nk, cnk, mi in conn.execute(f"""SELECT c.claim_key, rw_name_key(c.patient_last, c.patient_first), {corr}, {mid}
                                                FROM claims c WHERE c.claim_key IN ({','.join('?' * len(part))})""", part):
            claim_names[ck] = {nk, cnk} - {None}
            claim_mid[ck] = _initial(mi)
    line_names: dict[str, set] = {}
    line_mid: dict[str, str] = {}
    for part in _chunks(sorted({h[0] for hs in hits.values() for h in hs})):
        for lk, nk, cnk, mi in conn.execute(f"""SELECT l.line_key, rw_name_key(c.patient_last, c.patient_first), {corr}, {mid}
                                                FROM lines l JOIN claims c ON c.claim_key = l.claim_key
                                                WHERE l.line_key IN ({','.join('?' * len(part))})""", part):
            line_names[lk] = {nk, cnk} - {None}
            line_mid[lk] = _initial(mi)
    k837 = _keys_837(conn, [cand[fid][0].get("patient_control_number") for fid in hits]
                     + [h[1] for hs in hits.values() for h in hs])
    # the EMA claims EMA's own maps put each paying claim id on: the A/R's claim links, the bill map (no conflict)
    on_link: dict[str, set] = {}
    pay_pcns = sorted({h[1] for hs in hits.values() for h in hs})
    for part in _chunks(pay_pcns):
        q = ",".join("?" * len(part))
        if _table(conn, "ema_claim_links"):
            for cid, lk in conn.execute(f"SELECT claim_id, link FROM ema_claim_links WHERE claim_id IN ({q}) AND link IS NOT NULL", part):
                on_link.setdefault(cid, set()).add(lk)
        if _table(conn, "ema_link_map"):
            bills = {bill_of(p): p for p in part}
            fac = "COALESCE(facility, 0) = 0" if "facility" in _cols(conn, "ema_link_map") else "1 = 1"
            for b, lk in conn.execute(f"""SELECT bill, link FROM ema_link_map WHERE bill IN ({','.join('?' * len(bills))})
                                          AND COALESCE(conflict, 0) = 0 AND {fac} AND link IS NOT NULL""", list(bills)):
                for p in part:
                    if bill_of(p) == b:
                        on_link.setdefault(p, set()).add(lk)
    for pid, (fid, lk, posted, net, back, ck_i) in at.items():
        x = next((r for r in answers.get(pid, {}).get("rows") or [] if r.get("line_key") == lk), None)
        if x is None:
            continue                # its remittance was superseded by a later copy: the base reads that copy
        f, ln, _pays = cand[fid]
        enk, epk = ema_keys.get((ln.get("link"), ln.get("svc"), ln.get("cpt")), (None, None))
        own_n, own_p = k837.get(f.get("patient_control_number") or "", (set(), set()))
        pay_n, pay_p = k837.get(x.get("pcn") or "", (set(), set()))
        item_names = set(claim_names.get(f.get("claim_key") or "", set())) | set(own_n) | {enk} | {
            post_keys.get((p.get("link"), p.get("svc"), p.get("cpt"), p.get("check") or "", p.get("posted"), p.get("payer") or ""))
            for p in posted}
        item_persons = set(own_p) | {epk}
        payer_names = set(line_names.get(lk, set())) | set(pay_n)
        item_names.discard(None)
        item_persons.discard(None)
        if item_persons and pay_p:
            # a keyed name with the birth date on both sides decides either way: a parent and a child of one name differ
            same, by = bool(item_persons & pay_p), "person"
        else:
            same, by = bool(item_names & payer_names), "name"
            a_, b_ = claim_mid.get(f.get("claim_key") or "", ""), line_mid.get(lk, "")
            if same and a_ and b_ and a_ != b_:
                same = False        # the same keyed name with another middle initial on each claim: two people of one name
        out[fid].append({
            "line_key": lk, "claim_key": x.get("claim_key"), "pcn": x.get("pcn"), "tk": x.get("tk"), "check_tail": x.get("check_tail"),
            "date": x.get("date"), "payer": x.get("payer"), "cfi": x.get("cfi"), "status": x.get("status"), "svc": x.get("svc"),
            "code": x.get("code"), "ocode": x.get("ocode"), "modifiers": x.get("modifiers"), "charge": x.get("charge"),
            "paid": x.get("paid") or 0, "allowed": x.get("allowed"), "units": x.get("units"), "adj": list(x.get("adj") or []),
            "cadj": list(x.get("cadj") or []), "rmk": list(x.get("rmk") or []), "freq": x.get("freq"), "pccn": x.get("pccn"),
            "read": x.get("read"),
            "taken": x.get("taken") or 0, "taken_listed": x.get("taken_listed") or 0, "reversed": bool(x.get("reversed_by")),
            "same_patient": same, "patient_by": by,
            "other_link": any(k != ln.get("link") for k in on_link.get(x.get("pcn") or "", ())),
            "check_ord": ck_i, "ema_net": int(net), "ema_taken_back": bool(back),
            "posted": [{"posted": p.get("posted"), "check_tail": p.get("check_tail"), "cents": int(p.get("cents") or 0),
                        "payer": p.get("payer") or "", "link": p.get("link"), "svc": p.get("svc"), "cpt": p.get("cpt")}
                       for p in sorted(posted, key=lambda p: (p.get("posted") or "", p.get("check") or ""))]})
    return out


def _ar(conn: sqlite3.Connection, items: list[dict], links: dict[str, list]) -> dict[str, list]:
    """Each item's A/R rows (its claim id, its bill's other submissions, its EMA claim numbers), with the item history's
    first-seen and worked marks, and what the billing note says when the reader classified it (note_kind)."""
    out: dict[str, list] = {f["finding_id"]: [] for f in items}
    if not _table(conn, "ema_ar"):
        return out
    acols = _cols(conn, "ema_ar")
    icols = _cols(conn, "ema_ar_items") if _table(conn, "ema_ar_items") else set()
    extra = [c for c in ("note_kind", "note_date", "note_wait", "note_said", "note_by", "note_hash") if c in acols]
    # the line's own balance on its coverage and the payer group the row names (the second payer's on a Secondary row): what
    # EMA holds on the second payer's claim (settled.second_pending_in_ema); a debit or a credit (patient_side_in_ema)
    more = [(c, n) for c, n in (("balance_cents", "balance"), ("payer_group", "ar_payer_group"), ("balance_type", "balance_type"))
            if c in acols]
    sel = ["a.claim_id", "a.link", "a.svc", "a.cpt", "a.as_of", "a.exposure_cents" if "exposure_cents" in acols else "a.balance_cents",
           "a.denial_cents", "a.claim_status", "a.status_class", "a.claim_action", "a.follow_up", "a.has_note", "a.denial_category",
           "a.party", "a.coverage", "a.item_key"] + [f"a.{c}" for c in extra] + [f"a.{c}" for c, _n in more]
    names = ["claim_id", "link", "svc", "cpt", "as_of", "exposure", "denial", "status", "status_class", "action", "follow_up",
             "has_note", "denial_category", "party", "coverage", "item_key"] + extra + [n for _c, n in more]
    hist: dict[str, dict] = {}
    rows_by_cid: dict[str, list] = {}
    rows_by_link: dict[int, list] = {}
    pcns = sorted({f.get("patient_control_number") for f in items if f.get("patient_control_number")})
    bills = sorted({bill_of(p) for p in pcns if bill_of(p)})
    for part in _chunks(bills):
        _temp(conn, "st_ab", ["bill TEXT PRIMARY KEY", "hi TEXT"], [(b, b + "~") for b in part])
        for r in conn.execute(f"""SELECT b.bill, {', '.join(sel)} FROM temp.st_ab b JOIN ema_ar a
                                  ON a.claim_id >= b.bill AND a.claim_id < b.hi"""):
            if bill_of(r[1]) == r[0]:
                rows_by_cid.setdefault(r[0], []).append(dict(zip(names, r[1:])))
    _drop(conn, "st_ab")
    lks = sorted({lk for v in links.values() for lk in v})
    for part in _chunks(lks):
        _temp(conn, "st_al", ["link INTEGER PRIMARY KEY"], [(x,) for x in part])
        for r in conn.execute(f"SELECT {', '.join(sel)} FROM temp.st_al k JOIN ema_ar a ON a.link = k.link"):
            d = dict(zip(names, r))
            rows_by_link.setdefault(d["link"], []).append(d)
    _drop(conn, "st_al")
    keys = sorted({d["item_key"] for v in list(rows_by_cid.values()) + list(rows_by_link.values()) for d in v if d.get("item_key")})
    if keys and icols:
        isel = [c for c in ("item_key", "first_seen", "last_seen", "note_changed", "worked_on", "worked_how", "last_follow_up",
                            "first_status", "resent_on", "resent_from", "resent_after", "left_batch_on", "left_batch_after", "action_on")
                if c in icols]
        for part in _chunks(keys):
            _temp(conn, "st_ai", ["k TEXT PRIMARY KEY"], [(x,) for x in part])
            for r in conn.execute(f"SELECT {', '.join('i.' + c for c in isel)} FROM temp.st_ai k JOIN ema_ar_items i ON i.item_key = k.k"):
                d = dict(zip(isel, r))
                hist[d["item_key"]] = d
        _drop(conn, "st_ai")
    for f in items:
        fid = f["finding_id"]
        seen, rows = set(), []
        for d in rows_by_cid.get(bill_of(f.get("patient_control_number")) or "", []) + [d for lk in links.get(fid, [])
                                                                                     for d in rows_by_link.get(lk, [])]:
            k = (d.get("item_key"), d.get("as_of"), d.get("cpt"), d.get("svc"))
            if k in seen:
                continue
            seen.add(k)
            rows.append(dict(d, **{f"hist_{a}": b for a, b in (hist.get(d.get("item_key")) or {}).items() if a != "item_key"}))
        rows.sort(key=lambda d: (d.get("as_of") or "", d.get("svc") or "", d.get("cpt") or ""))
        out[fid] = rows
    return out


def _ar_patient(conn: sqlite3.Connection, ema: dict[str, dict]) -> dict[str, list]:
    """Each item's rows on EMA's A/R that hold its services on the patient's side (a Patient party row): what EMA moved to the
    patient's own account (patient_side_in_ema). EMA's A/R names no claim on a patient's row, so a row is the item's when it
    names the same patient as EMA's own Production report names the item's line (the keyed name, compared inside the store
    and never read out), the same date of service and the same code, and that names one patient: one record number among
    the A/R's patient rows of that name, day and code, and one patient (the keyed name and birth date) among EMA's lines of
    them. Two people of one name seen the same day for the same code cannot be told apart, so neither row is tied to an item
    (never a bill closed on a guess). The dashboard's copy keeps no keyed name: nothing is tied there, and the state the
    run saved stands (story._state_of). `ema`: _ema's answer for the items."""
    out: dict[str, list] = {fid: [] for fid in ema}
    if not (_table(conn, "ema_ar") and _table(conn, "ema_lines")) or "name_key" not in _cols(conn, "ema_ar") \
            or "name_key" not in _cols(conn, "ema_lines"):
        return out
    want: dict[tuple, list] = {}
    for fid, e in ema.items():
        for ln in e["lines"]:
            if ln.get("link") is not None and ln.get("svc") and ln.get("cpt"):
                want.setdefault((int(ln["link"]), str(ln["svc"]), str(ln["cpt"])), []).append(fid)
    if not want:
        return out
    acols, lcols = _cols(conn, "ema_ar"), _cols(conn, "ema_lines")
    sel = [c for c in ("as_of", "party", "coverage", "balance_type", "balance_cents", "exposure_cents", "denial_cents", "aging_date",
                       "claim_status", "item_key") if c in acols]
    mrn = "a.mrn_key" if "mrn_key" in acols else "NULL"
    who = "COALESCE(l.person, -l.link)" if "person" in lcols else "-l.link"
    patient_row = "lower(COALESCE(a.party, '')) NOT LIKE 'insur%'"
    # the keyed names, days and codes of the items' lines that the A/R's patient rows carry, kept to those that name one
    # patient (one record number on the A/R, one patient on EMA's lines): worked out inside the store, the keys never read
    # out. EMA's lines are read in full only when such a row exists
    _drop(conn, "st_apk", "st_apu")
    conn.execute("CREATE TEMP TABLE st_apk (nk INTEGER, svc TEXT, cpt TEXT, PRIMARY KEY (nk, svc, cpt))")
    try:
        for part in _chunks(sorted(want)):
            _temp(conn, "st_ap", ["link INTEGER", "svc TEXT", "cpt TEXT"], part)
            conn.execute(f"""INSERT OR IGNORE INTO temp.st_apk SELECT l.name_key, l.svc, l.cpt FROM temp.st_ap k
                             JOIN ema_lines l ON l.link = k.link AND l.svc = k.svc AND l.cpt = k.cpt
                             JOIN ema_ar a ON a.name_key = l.name_key AND a.svc = l.svc AND a.cpt = l.cpt
                             WHERE l.name_key IS NOT NULL AND {patient_row}""")
        _drop(conn, "st_ap")
        if conn.execute("SELECT 1 FROM temp.st_apk LIMIT 1").fetchone() is None:
            return out
        conn.execute(f"""DELETE FROM temp.st_apk WHERE rowid IN (
                             SELECT k.rowid FROM temp.st_apk k JOIN ema_ar a ON a.name_key = k.nk AND a.svc = k.svc AND a.cpt = k.cpt
                             WHERE {patient_row} GROUP BY k.rowid HAVING COUNT(DISTINCT {mrn}) > 1)""")
        conn.execute(f"""CREATE TEMP TABLE st_apu AS SELECT k.nk AS nk, k.svc AS svc, k.cpt AS cpt FROM temp.st_apk k
                         JOIN ema_lines l ON l.name_key = k.nk AND l.svc = k.svc AND l.cpt = k.cpt
                         GROUP BY k.nk, k.svc, k.cpt HAVING COUNT(DISTINCT {who}) = 1""")
        for part in _chunks(sorted(want)):
            _temp(conn, "st_ap", ["link INTEGER", "svc TEXT", "cpt TEXT"], part)
            for r in conn.execute(f"""SELECT k.link, k.svc, k.cpt, {', '.join('a.' + c for c in sel)} FROM temp.st_ap k
                                      JOIN ema_lines l ON l.link = k.link AND l.svc = k.svc AND l.cpt = k.cpt
                                      JOIN temp.st_apu u ON u.nk = l.name_key AND u.svc = l.svc AND u.cpt = l.cpt
                                      JOIN ema_ar a ON a.name_key = l.name_key AND a.svc = l.svc AND a.cpt = l.cpt
                                      WHERE l.name_key IS NOT NULL AND {patient_row}"""):
                d = dict(zip(sel, r[3:]))
                d.update(svc=r[1], cpt=r[2], balance=d.pop("balance_cents", None), exposure=d.pop("exposure_cents", None),
                         denial=d.pop("denial_cents", None))
                for fid in want[(r[0], r[1], r[2])]:
                    if all(x.get("item_key") != d.get("item_key") or x.get("as_of") != d.get("as_of") for x in out[fid]):
                        out[fid].append(dict(d))
    finally:
        _drop(conn, "st_ap", "st_apk", "st_apu")
    for rows in out.values():
        rows.sort(key=lambda d: (d.get("as_of") or "", d.get("svc") or "", d.get("cpt") or "", d.get("item_key") or ""))
    return out


def _patient_side(conn: sqlite3.Connection, items: list[dict], ema: dict[str, dict]) -> dict[str, list]:
    """The list fix of 11 Dec 2026: for a claim no payer answered (CLAIM_SIGNALS) on which EMA holds no claim line of its own,
    EMA's postings of its services on the patient's side alone (ema_patient_side with claim_lines 0: Production rows with no
    claim link, for a patient none of whose claim lines has that day and code): the charge posted there, the patient's
    payments and what was taken off their balance. A row is the claim's when it is the patient its 837 names, the same day
    and code: by the keyed name and birth date where the claim id's sends name one such patient; where they give no birth
    date, by the keyed name alone, and only when that name names one patient that day and code (one patient-side row, no
    claim line of that name). The keys are compared inside the store and never read out. The dashboard's copy keeps neither
    the table nor any keyed name: nothing is found there, and the state the run saved stands (story._state_of).
    {finding id: [{'svc', 'cpt', 'charges', 'pat_paid', 'pat_adj', 'rows', 'first_posted', 'last_posted',
    'first_charge_posted', 'last_paid', 'as_of', 'by'}]}."""
    out: dict[str, list] = {f["finding_id"]: [] for f in items}
    if not (_table(conn, "ema_patient_side") and _table(conn, "claims_837")) \
            or not {"patient_key", "person_key"} <= _cols(conn, "claims_837"):
        return out
    want = []
    for f in items:
        fid, pcn = f["finding_id"], f.get("patient_control_number")
        if f.get("signal") not in CLAIM_SIGNALS or not pcn or (ema.get(fid) or {}).get("lines"):
            continue
        want += [(fid, pcn, str(s)[:10], str(c)) for s, c in _service_keys(f)]
    if not want:
        return out
    cols = ("svc", "cpt", "charges", "pat_paid", "pat_adj", "rows", "first_posted", "last_posted", "first_charge_posted",
            "last_paid", "as_of")
    sel = ", ".join("s." + c for c in cols)
    no_line = ("AND NOT EXISTS (SELECT 1 FROM ema_lines l WHERE l.name_key = s.name_key AND l.svc = s.svc AND l.cpt = s.cpt)"
               if _table(conn, "ema_lines") and "name_key" in _cols(conn, "ema_lines") else "")
    try:
        for part in _chunks(want):
            _temp(conn, "st_ps", ["fid TEXT", "pcn TEXT", "svc TEXT", "cpt TEXT"], part)
            for r in conn.execute(f"""
                    SELECT k.fid, 'person', {sel} FROM temp.st_ps k
                    JOIN (SELECT patient_control_number AS pcn, MAX(person_key) AS pk FROM claims_837
                          WHERE patient_control_number IN (SELECT pcn FROM temp.st_ps) AND person_key IS NOT NULL
                          GROUP BY patient_control_number HAVING COUNT(DISTINCT person_key) = 1) c ON c.pcn = k.pcn
                    JOIN ema_patient_side s ON s.person = c.pk AND s.svc = k.svc AND s.cpt = k.cpt
                    WHERE s.claim_lines = 0
                    UNION ALL
                    SELECT k.fid, 'name', {sel} FROM temp.st_ps k
                    JOIN (SELECT patient_control_number AS pcn, MAX(patient_key) AS nk FROM claims_837
                          WHERE patient_control_number IN (SELECT pcn FROM temp.st_ps)
                          GROUP BY patient_control_number HAVING COUNT(person_key) = 0 AND COUNT(DISTINCT patient_key) = 1) c
                      ON c.pcn = k.pcn
                    JOIN ema_patient_side s ON s.name_key = c.nk AND s.svc = k.svc AND s.cpt = k.cpt
                    WHERE s.claim_lines = 0 {no_line}
                      AND (SELECT COUNT(*) FROM ema_patient_side t WHERE t.name_key = s.name_key AND t.svc = s.svc AND t.cpt = s.cpt) = 1"""):
                out[r[0]].append(dict(zip(cols, r[2:]), by=r[1]))
    finally:
        _drop(conn, "st_ps")
    for rows in out.values():
        rows.sort(key=lambda d: (d.get("svc") or "", d.get("cpt") or ""))
    return out


def _tie_several(conn: sqlite3.Connection, lines: list[dict]) -> None:
    """The list fix of 11 Dec 2026: EMA ties a patient's own payments (no claim link) to a claim line only when one claim
    line has the patient's day and code (pat_join 'one'); where two or more do ('several', two claims of one visit: the
    reading on one, the technical part on the other), the money is on neither line, and each looks open. Here it is tied
    when it can be no other way: the patient's money of that day and code (ema_patient_side) is payments alone (no charge
    and no adjustment posted beside it), every one of the patient's claim lines of the day and code is on file and none
    holds a credit, and the payments come to exactly what those lines leave open together, to the cent. Each line then
    counts what it left open as the patient's payment (pat_join 'allocated', pat_allocated its cents, pat_day the day's
    money). One cent over or under, and nothing is tied (who was paid cannot be told). The patient is compared by EMA's own
    keys inside the store, never read out; the dashboard's copy keeps neither, so its lines stay as EMA holds them. The
    line dicts (ema_lines rows, as _ema reads them) are changed in place: the store is never written."""
    keys = sorted({(ln["link"], ln["svc"], ln["cpt"]) for ln in lines
                   if ln.get("pat_join") == "several" and ln.get("link") is not None and ln.get("svc") and ln.get("cpt")})
    if not keys or not _table(conn, "ema_patient_side") or "person" not in _cols(conn, "ema_lines"):
        return
    got: dict[tuple, dict] = {}
    try:
        for part in _chunks(keys):
            _temp(conn, "st_sv", ["link INTEGER", "svc TEXT", "cpt TEXT"], part)
            for lk, svc, cpt, paid, n_side, last_paid, n, open_sum, low in conn.execute("""
                    SELECT k.link, k.svc, k.cpt, s.pat_paid, s.claim_lines, s.last_paid, COUNT(t.link),
                           SUM(CASE WHEN COALESCE(t.balance, 0) > 0 THEN t.balance ELSE 0 END), MIN(COALESCE(t.balance, 0))
                    FROM temp.st_sv k JOIN ema_lines l ON l.link = k.link AND l.svc = k.svc AND l.cpt = k.cpt
                    JOIN ema_patient_side s ON s.person = l.person AND s.svc = l.svc AND s.cpt = l.cpt
                    JOIN ema_lines t ON t.person = l.person AND t.svc = l.svc AND t.cpt = l.cpt
                    WHERE l.person IS NOT NULL AND s.claim_lines >= 2 AND COALESCE(s.charges, 0) = 0 AND COALESCE(s.pat_adj, 0) = 0
                      AND COALESCE(s.pat_paid, 0) > 0
                    GROUP BY k.link, k.svc, k.cpt"""):
                if n == n_side and (low or 0) >= 0 and int(paid or 0) == int(open_sum or 0) > 0:
                    got[(lk, svc, cpt)] = {"paid": int(paid), "lines": int(n), "last_paid": last_paid}
    finally:
        _drop(conn, "st_sv")
    for ln in lines:
        day_ = got.get((ln.get("link"), ln.get("svc"), ln.get("cpt")))
        if ln.get("pat_join") != "several" or day_ is None:
            continue
        mine = max(int(ln.get("balance") or 0), 0)
        ln.update(pat_allocated=mine, pat_paid_joined=int(ln.get("pat_paid_joined") or 0) + mine,
                  balance=int(ln.get("balance") or 0) - mine, pat_join="allocated", pat_day=dict(day_))


def tied_rows(fx: dict) -> list[dict]:
    """The proof of the patient's money _tie_several tied to the item's lines: one row a line, the day's money beside what
    its claims left open."""
    out = []
    for ln in fx["ema"]["lines"]:
        d = ln.get("pat_day") if ln.get("pat_join") == "allocated" else None
        if not d:
            continue
        mine, rest, n = int(ln.get("pat_allocated") or 0), int(d["paid"]) - int(ln.get("pat_allocated") or 0), int(d["lines"])
        out.append({"source": "production", "kind": "patient_tied", "date": d.get("last_paid"),
                    "text": f"{ln['cpt']} of {day(ln['svc'])}: the patient's payments of this day and code with no claim link, "
                            f"{usd(d['paid'])} in all, come to exactly what the patient's {n} claims of the day leave open "
                            f"({usd(mine)} on this line, {usd(rest)} on the other{'s' if n > 2 else ''}): this line's {usd(mine)} "
                            "is the patient's payment"})
    return out


def _ar_gone(conn: sqlite3.Connection, items: list[dict]) -> dict[str, list]:
    """For each SECONDARY_NOT_BILLED item, the A/R lines of its bill that EMA's newest A/R no longer lists (ema_ar_items with
    absent_since; ema_ar keeps the newest snapshot only): a second payer's claim that left the A/R (settled.second_pending_in_ema)."""
    out: dict[str, list] = {f["finding_id"]: [] for f in items}
    if not _table(conn, "ema_ar_items"):
        return out
    icols = _cols(conn, "ema_ar_items")
    need = ("item_key", "party", "coverage", "claim_id", "link", "cpt", "svc", "first_seen", "last_seen", "absent_since", "first_status",
            "last_status", "last_balance_cents")
    if not set(need) <= icols:
        return out
    want: dict[str, list] = {}
    for f in items:
        b = bill_of(f.get("patient_control_number"))
        if b and f.get("signal") == "SECONDARY_NOT_BILLED":
            want.setdefault(b, []).append(f["finding_id"])
    for part in _chunks(sorted(want)):
        _temp(conn, "st_ag", ["bill TEXT PRIMARY KEY", "hi TEXT"], [(b, b + "~") for b in part])
        for r in conn.execute(f"""SELECT b.bill, {', '.join('i.' + c for c in need)} FROM temp.st_ag b JOIN ema_ar_items i
                                  ON i.claim_id >= b.bill AND i.claim_id < b.hi WHERE i.absent_since IS NOT NULL"""):
            if bill_of(r[4]) != r[0]:
                continue
            for fid in want[r[0]]:
                out[fid].append(dict(zip(need, r[1:])))
        _drop(conn, "st_ag")
    return out


def _rw(conn: sqlite3.Connection, items: list[dict], moved: dict[str, str] | None = None) -> dict[str, dict]:
    """RemitWatch's own records of each item: its history (statuses, events) and its faxes. A status change a person undid
    (actions.UNDONE) and the Undo's own line (actions.UNDO) are left out: the item stands as if the change was never made,
    so no rule reads either as work, a decision or a step of the item's story (the drawer's history still shows both).
    moved: ids under which a run that is being saved finds them still ({old id: the item's new one}; detect.Detector.save)."""
    from .actions import UNDO, UNDONE
    out: dict[str, dict] = {f["finding_id"]: {"events": [], "faxes": []} for f in items}
    fids = sorted(out)
    item_of: dict[str, str] = {}
    olds: dict[str, list[str]] = {}
    for old in moved or {}:
        new, seen = moved[old], {old}
        while new in moved and new not in out and new not in seen:       # an heir that has an heir of its own
            seen.add(new)
            new = moved[new]
        if new in out and old not in out:
            item_of[old] = new
            olds.setdefault(new, []).append(old)

    def under(part: list[str]) -> list[tuple]:
        return [(x,) for fid in part for x in (fid, *olds.get(fid, ()))]
    if _table(conn, "finding_events"):
        for part in _chunks(fids):
            _temp(conn, "st_fe", ["fid TEXT PRIMARY KEY"], under(part))
            for fid, at, kind, fr, to, cents, actor, note in conn.execute(
                    """SELECT e.finding_id, e.at, e.kind, e.from_status, e.to_status, e.amount_cents, e.actor, e.note
                       FROM finding_events e WHERE e.finding_id IN (SELECT fid FROM temp.st_fe) AND COALESCE(e.kind, '') NOT IN (?, ?)
                       ORDER BY e.at, e.id""", (UNDONE, UNDO)):
                out[item_of.get(fid, fid)]["events"].append({"at": at, "kind": kind, "from": fr, "to": to, "cents": cents,
                                                             "actor": actor or "", "note": note})
        _drop(conn, "st_fe")
    if _table(conn, "faxes"):
        fcols = _cols(conn, "faxes")
        sel = [c for c in ("finding_id", "direction", "purpose", "level", "status", "created_at", "sent_at", "number", "payer_group")
               if c in fcols]
        for part in _chunks(fids):
            _temp(conn, "st_fx", ["fid TEXT PRIMARY KEY"], under(part))
            for r in conn.execute(f"""SELECT {', '.join('x.' + c for c in sel)} FROM faxes x
                                      WHERE x.finding_id IN (SELECT fid FROM temp.st_fx) ORDER BY x.created_at"""):
                d = dict(zip(sel, r))
                d["number_tail"] = tail(d.pop("number", None))
                d["finding_id"] = item_of.get(d["finding_id"], d["finding_id"])
                out[d["finding_id"]]["faxes"].append(d)
        _drop(conn, "st_fx")
    if _table(conn, "item_reports"):
        # a person's report that the item was listed by mistake, while it is in force (remitwatch.mistakes.is_in_force), on
        # the item as it is being decided: a run's own status change (a Paid on the payer's payment) is not in the stored
        # row yet while the run decides the states
        from .mistakes import is_in_force
        item = {f["finding_id"]: f for f in items}
        for part in _chunks(fids):
            _temp(conn, "st_rp", ["fid TEXT PRIMARY KEY"], under(part))
            for fid, rid, at, who, reason, follow in conn.execute(
                    """SELECT r.finding_id, r.report_id, r.reported_at, r.who, r.reason, r.follow_up_on FROM item_reports r
                       WHERE r.ended_at IS NULL AND r.finding_id IN (SELECT fid FROM temp.st_rp) ORDER BY r.reported_at, r.rowid"""):
                fid = item_of.get(fid, fid)
                if is_in_force(at, reason, item.get(fid) or {}):
                    out[fid]["report"] = {"report_id": rid, "at": at, "who": who or "", "reason": reason, "follow_up_on": follow}
            _drop(conn, "st_rp")
    for f in items:
        if f.get("status") == "in_progress" and not person_started(out[f["finding_id"]]["events"]):
            out[f["finding_id"]]["handoff"] = _handoff_of(conn, f, out[f["finding_id"]]["events"], moved)
    return out


# The run's own history line of a hand-off (detect.save's via_bill): the payer's answer to a claim a person was chasing, or
# the chase of a bill sent again, is a new item that starts Started when the chase was Started or Sent: "was <signal> on
# claim <claim id> (<status>), now <signal>"
HANDOFF_NOTE = re.compile(r"^was (\w+) on claim (.+) \((in_progress|appealed)\), now \w+$")


def person_started(events: list[dict]) -> bool:
    """Whether a person set the item's Started on this item: its newest status a person set (a manual line of its history)
    is Started. A Started the run handed on from a claim's chase (detect.save's via_bill) is nobody's decision on this item
    (replay-fix-2a A2); a person's own lines move with a whole hand-off (detect.carry_to_heirs), so such an heir keeps them."""
    manual = [e for e in events if e["kind"] == "manual"]
    return bool(manual) and manual[-1].get("to") == "in_progress"


def _handoff_of(conn: sqlite3.Connection, item: dict, events: list[dict], moved: dict[str, str] | None = None) -> dict:
    """Where a Started no person set on the item came from: {'handed': the run's hand-off is on record, 'status' (the
    chase's: appealed or in_progress), 'who', 'on'} (who marked the chase, and when, from the chase's own status line). The
    run's hand-off line names the chase's claim and signal; the run that hands it on decides the item's state before it
    writes that line, so then the chase is the item of the same bill a person marked Sent or Started, with the notes it
    handed on."""
    out: dict = {"handed": False, "status": None, "who": None, "on": None}
    if not _table(conn, "finding_events"):
        return out
    ev = next((e for e in reversed(events) if e["kind"] == "signal_changed" and e.get("to") == "in_progress"), None)
    if ev is not None:
        out.update(handed=True, status=ev.get("from"))
        m = HANDOFF_NOTE.match(str(ev.get("note") or ""))
        if not m:
            return out
        sig, claim, status = m.groups()
        out["status"] = status
        # (an item EMA's reports alone knew has no claim number: found by EMA's own)
        by, key = ("ema_link", item.get("ema_link")) if claim == "the same EMA claim" else ("patient_control_number", claim)
        row = conn.execute(f"""SELECT e.actor, e.at FROM finding_events e JOIN findings f ON f.finding_id = e.finding_id
                              WHERE f.{by} = ? AND f.signal = ? AND e.kind = 'manual' AND e.to_status = ?
                                AND e.at <= ? ORDER BY e.at DESC, e.id DESC LIMIT 1""",
                           (key, sig, status, ev.get("at") or "~")).fetchone()
        if row:
            out["who"], out["on"] = row[0] or "a person", row[1]
        return out
    bill = bill_of(item.get("patient_control_number"))
    if not bill:
        return out
    got = []
    for fid, pcn, notes, actor, at, to in conn.execute(
            """SELECT f.finding_id, f.patient_control_number, f.notes, e.actor, e.at, e.to_status FROM findings f
               JOIN finding_events e ON e.finding_id = f.finding_id
               WHERE (f.patient_control_number LIKE ? OR f.patient_control_number IS NULL AND f.ema_link = ?)
                 AND f.finding_id <> ? AND f.status IN ('appealed', 'in_progress')
                 AND e.kind = 'manual' AND e.to_status IN ('appealed', 'in_progress') ORDER BY e.at DESC, e.id DESC""",
            (str(bill) + "%", item.get("ema_link"), item.get("finding_id") or "")):
        if (pcn is None or bill_of(pcn) == bill) and fid not in (moved or {}):          # (one whose history goes to its heir handed nothing on)
            got.append((notes == item.get("notes") and bool(notes), actor, at, to))
    if got:
        best = next((g for g in got if g[0]), got[0])
        out.update(handed=True, status=best[3], who=best[1] or "a person", on=best[2])
    return out


def _handoff_words(hand: dict | None) -> str:
    """The sentence a Started no person set on the item adds to its basis (replay-fix-2a A2)."""
    hand = hand or {}
    if not hand.get("handed"):
        return "No person set its Started on this item: it is judged as To do"
    word = "Started" if hand.get("status") == "in_progress" else "Sent"
    if hand.get("who"):
        return (f"Its Started came with the claim's chase, which {hand['who']} marked {word} on {day(hand['on'])}: the chase's "
                "notes are here")
    return "Its Started came with the claim's chase, which a person worked before this answer: the chase's notes are here"


def _export_rows(conn: sqlite3.Connection, items: list[dict]) -> dict[str, list]:
    """The weekly exports' claim-status rows of each item's bill (every submission): submitted and denied dates."""
    out: dict[str, list] = {f["finding_id"]: [] for f in items}
    if not _table(conn, "ema_rows"):
        return out
    want: dict[str, list] = {}
    for f in items:
        b = bill_of(f.get("patient_control_number"))
        if b:
            want.setdefault(b, []).append(f["finding_id"])

    def rows():
        cols = "e.claim_id, e.claim_status, e.claim_submission_date, e.denial_date, e.service_date, e.cpt"
        if len(want) > ONE_PASS and not _indexed(conn, "ema_rows", "claim_id"):
            # the serverless image keeps no index on the exports' claim ids: one pass over them, never one for every bill (a run
            # of all the items spent 42 seconds of the 300 it has here, 22 Dec 2026). The same rows in the same order
            yield from ((bill_of(r[0]), *r) for r in conn.execute(f"SELECT {cols} FROM ema_rows e WHERE e.family = 'claim_status'"))
            return
        for part in _chunks(sorted(want)):
            _temp(conn, "st_eb", ["bill TEXT PRIMARY KEY", "hi TEXT"], [(b, b + "~") for b in part])
            yield from conn.execute(f"""SELECT b.bill, {cols} FROM temp.st_eb b JOIN ema_rows e ON e.claim_id >= b.bill AND e.claim_id < b.hi
                                        WHERE e.family = 'claim_status'""")
        _drop(conn, "st_eb")
    for b, cid, st, sub, den, svc, cpt in rows():
        if b not in want or bill_of(cid) != b:
            continue
        for fid in want[b]:
            out[fid].append({"claim_id": cid, "status": st, "submitted": (sub or "")[:10] or None, "denied": (den or "")[:10] or None,
                             "svc": (svc or "")[:10] or None, "cpt": cpt})
    return out


def _s837(conn: sqlite3.Connection, items: list[dict]) -> dict[str, list]:
    """The 837 sends of each remittance item's bill (every submission, every payer: claims_837, one row per claim in a
    file, BHT04 the day it went out): {finding id: [{'claim_id', 'date', 'freq', 'payer_id', 'payer', 'services': {(date,
    code)}}]}. Only items from a remittance (a denial the bill can be sent again after) are looked up."""
    out: dict[str, list] = {f["finding_id"]: [] for f in items}
    if not _table(conn, "claims_837"):
        return out
    want: dict[str, list] = {}
    for f in items:
        if f.get("payment_date") and f.get("signal") not in CLAIM_SIGNALS:
            b = bill_of(f.get("patient_control_number"))
            if b:
                want.setdefault(b, []).append(f["finding_id"])
    if not want:
        return out
    has_lines = _table(conn, "lines_837")
    # the claim's COB loop (2330B and AMT*D): the payer that answered before the one it went to, and what that payer paid
    # (settled.secondary_sends: a second payer's claim built from the first payer's answer); the authorization number it
    # carried (REF*G1), where the store keeps it (the dashboard's copy does not: 'auth' is then absent, never empty), and its
    # referral number (REF*9F, kept since the 837 reader's version 7: 'referral' with the claim's 'read_version')
    ccols = _cols(conn, "claims_837")
    cob = ", ".join(f"c.{c}" if c in ccols else "NULL" for c in ("other_payer_name", "other_paid_cents", "prior_auth", "referral",
                                                                 "read_version"))
    has_auth = "prior_auth" in ccols
    has_ref = "referral" in ccols
    # the place the claim gave the payer it went to (SBR01: P first, S or T a later one), where the store keeps it
    resp = "c.payer_resp" if "payer_resp" in ccols else "NULL"
    member = "c.subscriber_id" if "subscriber_id" in ccols else "NULL"
    lcols = _cols(conn, "lines_837") if has_lines else set()
    lmore = ", ".join(f"l.{c}" if c in lcols else "NULL" for c in ("modifiers", "units"))
    for part in _chunks(sorted(want)):
        _temp(conn, "st_8b", ["bill TEXT PRIMARY KEY", "hi TEXT"], [(b, b + "~") for b in part])
        sends: dict[str, dict] = {}
        members: dict[str, str] = {}
        for b, key, cid, bht, freq, pid, pname, oname, opaid, auth, ref, rv, place, mid in conn.execute(
                f"""SELECT b.bill, c.claim_837_key, c.patient_control_number, c.bht_created, TRIM(COALESCE(c.frequency_code, '')),
                          c.payer_id, c.payer_name, {cob}, {resp}, {member}
                   FROM temp.st_8b b JOIN claims_837 c ON c.patient_control_number >= b.bill AND c.patient_control_number < b.hi"""):
            if bill_of(cid) != b or not bht:
                continue
            sends[key] = {"bill": b, "key": key, "claim_id": cid, "date": str(bht)[:10], "freq": freq, "payer_id": pid, "payer": pname,
                          "services": set(), "other_payer": oname, "other_paid": opaid, "lines": [],
                          "resp": str(place or "").strip().upper(),
                          **({"auth": str(auth or "").strip()} if has_auth else {}),
                          **({"referral": str(ref or "").strip(), "read_version": int(rv or 0)} if has_ref else {})}
            members[key] = "".join(ch for ch in str(mid or "").upper() if ch.isalnum())
        for key, s in sends.items():
            # a claim that went to a second plan of an insurer: whether it carried another member id than that insurer's claim as the first
            # payer ('own_member'; None where the files do not tell). The ids themselves stay out of the facts
            firsts = [members[k] for k, x in sends.items() if x["bill"] == s["bill"] and x["resp"] == "P" and x["date"] <= s["date"] and members[k]
                      and _same_payer(_837_payer(x)[0], _837_payer(s)[0])] if s["resp"] in LATER_PLACES and members[key] else []
            s["own_member"] = members[key] not in firsts if firsts else None
        if has_lines and sends:
            for key, dos, code, mods, units in conn.execute(
                    f"""SELECT l.claim_837_key, l.service_date, l.procedure_code, {lmore} FROM temp.st_8b b
                       JOIN lines_837 l ON l.patient_control_number >= b.bill AND l.patient_control_number < b.hi"""):
                s = sends.get(key)
                if s is not None and code:
                    s["services"].add((str(dos or "")[:10], code))
                    # each line as sent (date, code, modifiers in order of no account, units): resend_unchanged compares them
                    s["lines"].append((str(dos or "")[:10], code, ",".join(sorted(m for m in str(mods or "").split(",") if m.strip())),
                                       _units(units)))
        for s in sends.values():
            for fid in want.get(s["bill"], []):
                out[fid].append(s)
    _drop(conn, "st_8b")
    return out


def _units(v: Any) -> str:
    """An 837 line's units as sent, as text that compares alike for the same number ('1' when none is given): the stored
    text itself when it is no number, so a file read wrong never stops the states and its lines still sort."""
    if v in (None, ""):
        return "1"
    try:
        return f"{float(v):g}"
    except (TypeError, ValueError) as exc:
        from . import runlog
        runlog.caught(exc, "states:units", level="warning")       # the scrubber keeps the value out of the log
        return str(v)


def _837_payer(s: dict) -> tuple[str, str]:
    """An 837 send's payer group and the company it stands for: the VA's network by its payer id (named after its
    administrator), else the payer name's group."""
    from .detect import VA_GROUP, VA_PAYER_IDS, payer_company
    if str(s.get("payer_id") or "").strip().upper() in VA_PAYER_IDS:
        return VA_GROUP[0], "va"
    g = _grp_kind(s.get("payer"))[0] if s.get("payer") else ""
    return g, payer_company(g)


_PLACED: dict = {}


def _placed(name: Any) -> bool:
    """Whether the payer name rules place a payer's name (codes.PAYER_RULES), rather than reading the name as its own group."""
    u = str(name or "").upper()
    if not u:
        return False
    if u not in _PLACED:
        if len(_PLACED) > 5000:
            _PLACED.clear()
        from .codes import PAYER_RULES
        _PLACED[u] = any(re.search(p, u) for p, _g, _k in PAYER_RULES)
    return _PLACED[u]


def _837_elsewhere(s: dict, mine: str) -> bool:
    """An 837 send whose payer the 837 names as a company other than `mine` (the answering payer's): its payer id is the
    VA's network's, or the name rules place its payer's name at another company (the patient's other plan, maybe). A name
    the rules do not place may be the answering payer's own name for itself. The name alone proves nothing: the rules
    place some payers' 837 names at another company than their 835s (a commercial company's Medicaid plan named as a state
    Medicaid on the claim, measured on the private copy of 24 Nov), so only _known_ids decides with it."""
    if not mine:
        return False
    company = _837_payer(s)[1]
    if not company or company == mine:
        return False
    return company == "va" or _placed(s.get("payer"))


def _one_company(a: Any, b: Any) -> bool:
    from .settled import same_company
    return same_company(a, b)


def _left_the_share(fx: dict) -> set:
    """The payers that left what this item asks its payer for, a second one: those whose standing answer had processed the service before it answered
    (first_payer_rows), and the one whose payment EMA alone shows (evidence 'second_share')."""
    groups = {row_group(x)[0] for x in first_payer_rows(fx, own_rows(fx)).values() if (x.get("paid") or 0) > 0 or put_on_patient(x)}
    share = _ev(fx["item"]).get("second_share")
    return (groups | {share.get("first_payer") if isinstance(share, dict) else None}) - {None}


def _files_to_it(fx: dict, mine: str) -> list[dict]:
    """The claim files of the item's claim whose payer number can be the answering payer's (`mine`: its company). Where it answered as a second payer, our
    claim to the payer that comes first is none: that payer passed the claim on by itself, as Medicare does, and the number on the file is its own. Read as
    the second insurer's, the next claim to Medicare stood as "Sent again electronically to" that insurer, and its refusal left the list to wait for an
    answer nobody had been asked for (1 Jan 2027). Medicaid passes no claim on, and a file under a state's name can be that of the plan that runs it."""
    pcn = fx["item"].get("patient_control_number")
    files = [s for s in fx.get("s837") or [] if s.get("claim_id") == pcn and s.get("payer_id")]
    first = lambda s: s.get("resp") == "P" and _837_elsewhere(s, mine)      # noqa: E731
    if not any(map(first, files)) or not as_second_payer(fx):
        return files
    came_first = {row_group(x)[0] for x in fx["r835"]["rows"] if x.get("status") in FIRST_PAYER_STATUS} \
        | {_grp_kind(ln.get("primary_payer"))[0] for ln in fx["ema"]["lines"]} | _left_the_share(fx)
    return [s for s in files if not (first(s) and _grp_kind(s.get("payer"))[1] != "medicaid"
                                     and any(_one_company(_837_payer(s)[0], g) for g in came_first if g))]


def _known_ids(fx: dict, raw: str | None, recv: str | None, mine: str, *, voids: bool) -> set | None:
    """The payer ids the answering payer is known by, read from the claim it received ([4] of the second check of 5 Dec
    2026): the sends of the item's claim id on or before the 835's received date (`raw`), or dated the day after it to the
    payer's company when answered_received reads that file as the claim received (`recv`). One of them is the claim the
    payer received: the latest whose payer the name rules do not place at another company, or the latest of all when they
    place every one elsewhere (the payer's received date is the proof, whatever its 837 name says). Its payer id is the
    payer's; another send's id is too unless the name rules place that send at another company (a bill to the patient's
    other plan before the payer received the claim). A send after the received date is no claim this payer received, so
    a bill to the other plan between the receipt and the answer gives no id. voids: whether a void (8) counts.
    None when the 835 gives no received date, or no send is on file by then: the caller keeps every send up to the answer."""
    if not (raw and recv):
        return None
    upto = [s for s in _files_to_it(fx, mine) if (voids or s.get("freq") != "8")
            and (s["date"] <= raw or (s["date"] <= recv and bool(mine) and _837_payer(s)[1] == mine))]
    if not upto:
        return None
    home = [s for s in upto if not _837_elsewhere(s, mine)]
    pick = max(home or upto, key=lambda s: s["date"])["payer_id"]
    return {s["payer_id"] for s in upto if s["payer_id"] == pick or not _837_elsewhere(s, mine)}


LATER_PLACES = ("S", "T")       # SBR01 of a claim to a payer after the first (the 837's: P first, S second, T third)


def _names_another_payer(f: dict) -> bool:
    """A reason or remark that says the claim is another payer's, or that another payer's answer is missing (N479, MA04:
    coordination of benefits): a bill to another payer, or in another place, is the work it asks for (K7). CO-24 too (the patient's
    Medicare Advantage plan), whose item's own step is a claim to that plan (29 Dec 2026)."""
    from .detect import COB_RARCS
    carcs = {c for c in re.split(r"[^A-Z0-9]+", str(f.get("carc") or "").upper()) if c}
    rarcs = {c for c in re.split(r"[^A-Z0-9]+", str(f.get("rarc") or "").upper()) if c}
    return bool(carcs & WRONG_PAYER_CARCS or rarcs & (WRONG_PAYER_RARCS | frozenset(COB_RARCS)))


def answered_file(fx: dict) -> dict | None:
    """The claim file (837) the item's answer is to: the newest one of its claim that gave its payer the claim by the day the payer had it (a file to
    another plan of the company that gave an answer of its own is that plan's), else the newest where every file of the claim went to a later payer (a
    file can name the second payer another way: a state's Medicaid for the plan that runs it). None: no file says."""
    f = fx["item"]
    from .detect import payer_company
    ans, pcn, group = str(f.get("payment_date") or "")[:10], f.get("patient_control_number"), f.get("payer_group")
    by = answered_received(fx, ans) or ans
    others = {row_group(x)[0] for x in fx["r835"]["rows"] if x["status"] != "22"} - {group, None}
    sent = sorted((s for s in fx.get("s837") or [] if s.get("claim_id") == pcn and s.get("freq") != "8" and s.get("resp") and s["date"] <= by),
                  key=lambda s: s["date"])
    named = [(s, _837_payer(s)) for s in sent]
    got = [s for s, (g, _c) in named if g == group] or [s for s, (g, c) in named if c == payer_company(group) and g not in others]
    return got[-1] if got else sent[-1] if sent and all(s["resp"] in LATER_PLACES for s in sent) else None


def refused_first(fx: dict) -> bool:
    """The item is a refusal its payer gave as the FIRST payer, for a reason that names no other payer: what the same
    company answers later as the second payer (the patient's second plan is often one of its own) says nothing about it.
    The place is the one the newest claim file of the claim gave that payer by the day it had the claim (SBR01: a file to
    another plan of the company that gave an answer of its own is that plan's), else a claim every file of which gives a
    later place, else EMA's second payer once another plan answered the service, else how the answer itself reads
    (as_second_payer)."""
    f = fx["item"]
    if f.get("signal") == "SECONDARY_NOT_BILLED" or f.get("category") not in ("denial", "bundling") or _names_another_payer(f):
        return False
    file, group = answered_file(fx), f.get("payer_group")
    if file:
        return file["resp"] not in LATER_PLACES
    others = {row_group(x)[0] for x in fx["r835"]["rows"] if x["status"] != "22"} - {group, None}
    if others and (f.get("payer_kind") == "medicaid"
                   or any(_grp_kind(ln.get("secondary_payer"))[0] == group and _grp_kind(ln.get("primary_payer"))[0] != group
                          for ln in fx["ema"]["lines"] if ln.get("secondary_payer"))):
        return False            # the claim went to the first payer alone, which passed it on; and Medicaid pays last, always
    return not as_second_payer(fx)


def second_plan_answer(x: dict) -> bool:
    """An 835 answer worked out after another payer's: its claim status says second or third payer, or CARC 23 (the first
    payer's part) stands on it."""
    return x.get("status") in SECOND_STATUS or any(c == "23" and g != "PR" for g, c, _a in list(x.get("adj") or []) + list(x.get("cadj") or []))


def _resends_837(fx: dict) -> list[dict]:
    """The bill sent again electronically after this item's remittance (the 837s; the catch-up trace's T-I4: 45 items on
    Work now were resends EMA's exports do not show), as work on the item: to the denying payer (the payer id of the
    send it answered, or the company the payer's name stands for), or to any payer after a reason that says the claim is
    another payer's (the calibration's fix 10). A send that did not carry the item's service, or a void, is not."""
    f = fx["item"]
    after = f.get("payment_date") or ""
    sends = fx.get("s837") or []
    if not after or not sends:
        return []
    from .detect import payer_company
    keys = set(_service_keys(f))
    mine = payer_company(f.get("payer_group"))
    elsewhere = _names_another_payer(f)         # (K7: a rebill to Medicare after N479)
    # the payer's first answer of the service with the same reason: a bill to another payer after it answers that denial
    # though the payer repeated it since (its answer to a resend of its own, K7)
    since = first_same_denial(fx) or after
    # C-3 (the fix round check of 4 Dec 2026): an ERA reaches the practice a day or three before the payment date it carries
    # (settled.SEND_LEAD_DAYS), so a corrected claim can go to the payer on that date or just before it. A send to the
    # denying payer from then on is the denial's work when the payer had not received it when it answered: dated after the
    # received date of the claim the answer answered (its 835's), or, with no received date on file, a replacement claim or
    # the service under a newer claim id (a claim of the same id sent as an original may be the one the payer answered)
    from .settled import SEND_LEAD_DAYS, same_company
    ans = str(after)[:10]
    recv = answered_received(fx, ans)
    lead = _add(ans, -SEND_LEAD_DAYS) or ans
    pcn = f.get("patient_control_number")
    # the independent check of 4 Dec 2026: in those days a send is the denial's work only when it went to the payer that
    # answered (the company the 835's payer stands for, or a payer id this claim went to before the answer could have been
    # made: on or before the received date, else before those days), so the same claim billed to the patient's other plan
    # is not; and, with no received date, a replacement claim of the answer's own claim id only when an earlier send of that
    # claim was still waiting for an answer (sent on or after the payer's last answer of it before this one), since the
    # replacement may be the very claim this answer answers
    # the 835's own received date; past it, only the send answered_received reads as the claim the payer received (dated
    # the day after, to the payer that answered) names a payer id it is known by (the independent check of 5 Dec 2026)
    raw = answer_receipt(fx, ans)[0]
    # the payer ids the answering payer is known by ([4] of the second check of 5 Dec 2026): read from the claim it
    # received (_known_ids), so a bill of the claim to the patient's other plan gives none; with no received date on file,
    # those of the sends of the claim id up to the answer
    known = _known_ids(fx, raw, recv, mine, voids=True)
    files = _files_to_it(fx, mine)
    answered = known if known is not None else {s["payer_id"] for s in files if s["date"] <= after}
    before = ((_known_ids(fx, raw, recv, mine, voids=False) or set()) if recv and raw else
              {x["payer_id"] for x in files if x["freq"] != "8" and x["date"] < lead})
    answered |= before          # the claim the payer received, though its 837 is dated the day after an answer that day
    last = max((str(x.get("date") or "")[:10] for x in fx["r835"]["rows"] if x.get("pcn") == pcn and x.get("status") != "22"
                and str(x.get("date") or "")[:10] < ans), default="")
    # the read of the whole list (24 Dec 2026): a patient's two plans can be one company's, and the bill to the second one,
    # for the share the first left, was read as the refused claim sent again and waited for. A claim that gives its payer a
    # later place is no resend of a claim refused by the first payer
    first_place = refused_first(fx)
    # the read of the whole list (24 Dec 2026): a claim Medicare returned as unprocessable (MA130) was never decided, and its
    # one remedy is a new claim. The practice's own new claim for it, sent since to the insurer that is first (the other
    # Medicare contractor, the plan the patient has), is that remedy done: it waits for that insurer, whatever the remarks say
    returned = unprocessable(f)
    # (30 Dec 2026: a second insurer refused again after the first one had processed the service. That refusal is of what was left, and the bill
    # the first one's answer came from is no work on it: the page told billers to work an older answer of the first insurer's)
    processed = [x for x in first_payer_rows(fx, own_rows(fx)).values() if (x.get("paid") or 0) > 0 or put_on_patient(x)]
    out = []
    for s in sends:
        if s["freq"] == "8":
            continue
        if keys and s["services"] and not (keys & s["services"]):
            continue
        if first_place and s.get("resp") in LATER_PLACES:
            continue
        grp, company = _837_payer(s)
        same = (s.get("payer_id") in answered) or (bool(company) and company == mine)
        if not same and not elsewhere and not (returned and s.get("resp") == "P" and company):
            continue
        if not same and any(s["date"] <= str(x["date"])[:10] and same_company(row_group(x)[0], grp) for x in processed):
            continue
        if same and recv and s["claim_id"] == pcn and s["date"] <= recv:
            continue        # the claim the payer received (dated the day after, answered that day: answered_received)
        if same and lead <= s["date"] <= ans and not ((bool(company) and company == mine) or s.get("payer_id") in before):
            # the claim billed to another payer in those days: a bill elsewhere (work only where the reason asks for one,
            # by the rule below), never a send to the payer that answered
            same = False
            if not elsewhere:
                continue
        if same and lead <= s["date"] <= ans:
            if recv:
                if s["date"] <= recv:
                    continue
            elif not (submission_no(s["claim_id"]) > submission_no(pcn)
                      or (s["freq"] == "7" and (s["claim_id"] != pcn
                                                or any(x["claim_id"] == pcn and x["freq"] != "8" and last <= x["date"] < s["date"]
                                                       for x in sends)))):
                continue
        elif s["date"] <= (after if same else min(after, since)):
            continue
        who = payer_words(f) if same else answer_words({"group": grp, "payer": s.get("payer")}, "another payer")
        row = {"date": s["date"], "kind": "resubmitted", "source": "837", "dated_by": "event", "confirmed": True,
               "claim_837_key": s.get("key"), "payer_group": f.get("payer_group") if same else grp,
               **({} if same else {"other_payer": True, "payer": who}), **({"before_answer": True} if s["date"] <= after else {}),
               "text": (f"Sent again electronically to {who} on {day(s['date'])} (837 claim file"
                        + (", a replacement claim" if s["freq"] == "7" else "") + ")") if same else
                       f"Billed to {who} on {day(s['date'])} (837 claim file)"}
        # it waits the payer's usual answer time after a send, as the 837s measure it (95th percentile), where known
        wait = _answer_wait(fx.get("ctx") or {}, row["payer_group"])
        if wait:
            row["wait_days"] = wait
        out.append(row)
    return out


def _sent_again_in_ema(fx: dict) -> list[dict]:
    """The refused or short-paid claim sent again, as EMA's own reports show it: its status went from Denied, Rejected, Resolved or Invalid
    back to Payment Pending or into a batch (ema_reports.sent_again; 29 Dec 2026). EMA keeps the number of a claim that goes out again, so
    nothing else in its reports says so, and until the claim file is loaded such a claim stood in Work now as one nobody had worked. Read
    from the A/R's own history (resent_on), from the A/R against an older Production report (that one still said Denied, and the first A/R
    to list the claim says Payment Pending), and from two Production reports ('resent' in ema_link_events). A later claim number of the
    bill to the same payer, out on the A/R, is the claim sent again too.

    Only the report dates it and nobody can confirm it, so it waits as any work seen in EMA does. No row where something else explains the
    change or it need not follow the answer the item is about: a claim file shows the send and its own day; the report that still said
    Denied is older than that answer (the claim may have gone before it); the payer answered between the two reports; or EMA posted a
    payment taken back between them, or may have (EMA opens a paid claim again by itself; one it held before the first of the two reports
    explains nothing after it). A second payer's refusal is read on its own claim, the A/R's Secondary line: Production's status is the
    first claim's."""
    f = fx["item"]
    pay = str(f.get("payment_date") or "")[:10]
    pcn = f.get("patient_control_number")
    if not pay or f.get("signal") == "SECONDARY_NOT_BILLED":
        return []
    from .ema_reports import claim_out, sent_again as went_out, status_class
    from .settled import POSTED_BEFORE_DAYS, _not_the_denier, same_company
    second = as_second_payer(fx) and not _first_in_ema(fx)
    keys = set(_service_keys(f))
    known_by = _add(pay, -POSTED_BEFORE_DAYS) or pay        # (EMA posts an answer up to so many days before the day it carries)
    lines = [ln for ln in fx["ema"]["lines"] if not keys or (ln.get("svc"), ln.get("cpt")) in keys]
    answers = [str(x["date"])[:10] for x in fx["r835"]["rows"] if x.get("date") and x["status"] != "22" and str(x["date"])[:10] > pay
               and same_company(row_group(x)[0], f.get("payer_group"))]
    # (the status is the whole claim's, so a payment taken back on any of its lines; a remittance that reversed an answer and gave a new one
    # took nothing back where it left the claim as much money as before)
    negs = [(str(p["posted"])[:10], p.get("trace_key") or "") for p in fx["ema"].get("link_negs") or [] if p.get("posted")]
    all_rows, left = fx["r835"].get("bill_rows") or fx["r835"]["rows"], {}
    for x in all_rows:
        left[x.get("tk")] = left.get(x.get("tk"), 0) + (x.get("paid") or 0)
    taken = [(str(x["date"])[:10], x.get("tk")) for x in all_rows if x.get("date") and x["status"] == "22" and left[x.get("tk")] < 0]

    def took(after: str, on: str) -> bool:
        """A payment taken back may explain EMA's change between its reports of `after` and `on`."""
        return any(after <= p <= on for p, _tk in negs) or any(
            known_by <= d <= on and not any(tk and k == tk and p < after for p, k in negs) for d, tk in taken)
    sends = [(s["date"], s.get("claim_id")) for s in fx.get("s837") or [] if s.get("freq") != "8"]
    out: list[dict] = []
    moved: list[tuple] = []

    def add(on: Any, was: Any, now: Any, after: Any, source: str) -> None:
        on, after = str(on or "")[:10], str(after or "")[:10]
        if not (on and after and known_by <= after < on) or any(after < d <= on for d in answers) or any(after <= d <= on for d, _c in sends):
            return
        if status_class(was) not in ("denied", "rejected", "not_sent", "void") and took(after, on):
            return
        rep = f"first seen on the Production report of {day(on)}" if source == "production" else f"first on the A/R of {day(on)}"
        moved.append((on, after, {"date": on, "kind": "resubmitted", "source": source, "dated_by": "first_seen", "confirmed": False,
                                  "text": f"EMA's claim status went from {was} back to {now}, {rep}: the claim was sent again"}))
    first_ar = str(fx["ctx"].get("first_ar") or "")[:10]
    listed = []             # (the days of the first A/R that listed the claim, already out)
    for a in fx["ar"]:
        later = 0 if second else submission_no(a.get("claim_id")) - submission_no(pcn)
        if later < 0 or not claim_out(a.get("status")) or (keys and (a.get("svc"), a.get("cpt")) not in keys) \
                or not str(a.get("party") or "").lower().startswith("insur") or _not_the_denier(a.get("ar_payer_group"), f) \
                or str(a.get("coverage") or "").lower().startswith("primary") == second:
            continue
        seen = str(a.get("hist_first_seen") or a.get("as_of") or "")[:10]
        if a.get("hist_resent_on"):
            add(a["hist_resent_on"], a.get("hist_resent_from"), a["status"], a.get("hist_resent_after"), "ar")
        elif later:
            if seen > max(first_ar, pay) and not any(c == a.get("claim_id") for _d, c in sends):
                out.append({"date": seen, "kind": "resubmitted", "source": "ar", "dated_by": "first_seen", "confirmed": False,
                            "text": f"EMA has a new claim for the visit to {payer_words(f)}, first on the A/R of {day(seen)}"})
        elif not second and claim_out(a.get("hist_first_status")):
            listed.append(seen)
            for ln in lines:
                if went_out(ln.get("status"), a["status"]):
                    add(seen, ln["status"], a["status"], ln.get("as_of"), "ar")
    now = sorted({ln["status"] for ln in lines if claim_out(ln.get("status"))})
    if now and not second:
        links = {ln.get("link") for ln in lines}
        for e in fx["ema"]["events"]:
            if e["kind"] == "resent" and (e.get("link") is None or e["link"] in links):
                was, _bar, after = str(e.get("value") or "").rpartition("|")
                on = str(e.get("first_seen") or "")[:10]
                sooner = min((d for d in listed if after < d < on), default=None)       # (the A/R showed it before Production did)
                add(sooner or on, was, now[0], after, "ar" if sooner else "production")
    # one send seen in both reports counts once, from the first that showed it: a change whose own reports lie across an earlier one's day
    # is that same send
    last = ""
    for on, after, row in sorted(moved, key=lambda m: (m[0], m[1], m[2]["source"])):
        if after >= last:
            out.append(row)
            last = on
    return out


def _answer_wait(ctx: dict, group: Any) -> int | None:
    """The payer group's answer time after a send, from the 837s (detect.ANSWER_DAYS_META): its own 95th percentile where
    20 answers are measured, else a group of the same family's, else all payers'; None when nothing is measured."""
    t = ctx.get("answer_837") or {}
    groups = t.get("groups") or {}
    g = groups.get(group or "")
    if g is None and group:
        g = next((v for k, v in groups.items() if _same_payer(k, group)), None)
    g = g or t.get("all")
    try:
        return int(g["p95"]) if g and g.get("p95") else None
    except (TypeError, ValueError):
        return None


def own_answer_days(conn: sqlite3.Connection, group: Any) -> int | None:
    """The payer group's own answer time after a send, where the claim files measure it (detect.ANSWER_DAYS_META); None where they do not."""
    g = ((_meta(conn, "detect:answer_days_837", {}) or {}).get("groups") or {}).get(group or "")
    return int(g["p95"]) if isinstance(g, dict) and g.get("p95") else None


def _context(conn: sqlite3.Connection, today: str) -> dict:
    """What every item's state shares: the reports' dates, freshness, the first report of each kind, the write-off policy."""
    ctx: dict = {"today": today, "prod_as_of": None, "prod_fresh": False, "ar_as_of": None, "first_prod": None, "first_ar": None,
                 "newest_835": None, "boxes": [], "group_last_835": {}, "ar_years": {}}
    if _table(conn, "ema_report_files"):
        for report, lo, hi in conn.execute("""SELECT report, MIN(as_of), MAX(as_of) FROM ema_report_files
                                              WHERE status IN ('current','partly_replaced','replaced','superseded') GROUP BY report"""):
            if report == "production":
                ctx["first_prod"], ctx["prod_as_of"] = lo, hi
            elif report == "ar_report":
                ctx["first_ar"], ctx["ar_as_of"] = lo, hi
        try:
            from . import ema_checks as ec
            fr = ec.freshness(conn, today)
            ctx["prod_as_of"] = fr.get("production_as_of") or ctx["prod_as_of"]
            ctx["prod_fresh"] = bool(fr.get("production_fresh"))
            ctx["ar_as_of"] = fr.get("ar_as_of") or ctx["ar_as_of"]
            ctx["boxes"] = fr.get("boxes") or []
            # the newest A/R of each service year (ema_ar keeps one snapshot a year): what it can tell of a service's
            # money after an answer (patient_side_in_ema)
            ctx["ar_years"] = fr.get("ar_years") or {}
        except Exception as exc:      # noqa: BLE001  (a store without the reports' catalog: no EMA freshness, read as not fresh)
            from . import runlog
            runlog.caught(exc, "states:freshness", level="warning")
    if _table(conn, "ema_link_events"):
        r = conn.execute("SELECT MIN(first_seen) FROM ema_link_events").fetchone()
        if r and r[0] and (not ctx["first_prod"] or r[0] < ctx["first_prod"]):
            ctx["first_prod"] = r[0]
    if _table(conn, "ema_ar_items") and "first_seen" in _cols(conn, "ema_ar_items"):
        r = conn.execute("SELECT MIN(first_seen) FROM ema_ar_items").fetchone()
        if r and r[0] and (not ctx["first_ar"] or r[0] < ctx["first_ar"]):
            ctx["first_ar"] = r[0]
    if _table(conn, "transactions"):
        ctx["newest_835"] = conn.execute("SELECT MAX(payment_date) FROM transactions WHERE COALESCE(superseded,0)=0").fetchone()[0]
        names: dict = {}
        for payer, newest in conn.execute("""SELECT payer_name, MAX(payment_date) FROM transactions WHERE COALESCE(superseded,0)=0
                                             GROUP BY payer_name"""):
            g = _grp_kind(payer)[0]
            if newest and (g not in names or newest > names[g]):
                names[g] = newest
        ctx["group_last_835"] = names
    ctx["policy"] = _meta(conn, "ema:writeoff_policy", {}) or {}
    ctx["skin_policy"] = skin_policy(conn)
    ctx["ema_names"] = _ema_names(conn)
    # each payer group's answer time after a send, from the 837s (detect.ANSWER_DAYS_META): how long a bill sent again waits
    ctx["answer_837"] = _meta(conn, "detect:answer_days_837", {}) or {}
    # the days the 837 feed on file runs from and to: only a feed that covers a stretch of time shows that no claim went
    # in it (correction_lost). The dashboard's copy holds only the items' own bills of the 837s: it reads the span the
    # analysis read (save_span_837), so its rules read the feed as the run did (the review of 11 Dec 2026, L3: the copy's
    # drawer never asked to check EMA's claim history first where the server's did, note_of_answered_send)
    ctx["span_837"] = span_837(conn)
    # how each second payer's payments reach the files (with a remittance or in EMA alone) and how long they take, measured
    # once a run from EMA's postings (second_payer.save)
    from . import second_payer
    ctx["second_pay"] = second_payer.ways(conn)
    # how long each payer's claims usually sit in EMA's print batch, measured once a run (silence.save)
    ctx["in_batch"] = silence.usual(conn)
    # guard A (remitwatch.settled): the owner's switches, and the days EMA posted a reason in bulk (no person's decision)
    from . import settled
    ctx["switches"] = settled.switches(conn)
    ctx["batch_days"], ctx["sweep_days"] = settled.bulk_days(conn)
    # guard JLM (remitwatch.stakes): the owner's floor for nothing at stake, and EMA's posting lag by payer group
    from . import stakes
    ctx.update(stakes.context(conn))
    return ctx


def _outcomes(conn: sqlite3.Connection, items: list[dict], today: str) -> dict:
    """line_outcomes for the items that have one (money items and EMA-only denials), with the store's own rules. As the run
    does (detect.Detector._outcome_items), never for an item EMA's own reports made (detect.EMA_NATIVE_SIGNALS): its lines
    are its own. A second payer's share of a claim EMA voided and entered again is worked on the new claim (the item's EMA
    claim), and an outcome finds its lines by the bill, whose claim in EMA is the voided one: the drawer then showed the
    voided claim's money, said the item was done and opened the voided claim (G1 of the review of part B)."""
    try:
        from . import ema_checks as ec
        from .detect import EMA_NATIVE_SIGNALS
        items = [f for f in items if f.get("signal") not in EMA_NATIVE_SIGNALS]
        if not items or not _table(conn, "ema_lines") or not _table(conn, "ema_link_map"):
            return {}
        return ec.line_outcomes(conn, items, code_once=_code_once_rule(conn), today=today)
    except sqlite3.Error:
        return {}


def _with_our_number(conn: sqlite3.Connection, items: list[dict]) -> list[dict]:
    """These copies of items, each that hangs on EMA's visit number alone with the number of the claim we sent for that visit, where one claim is
    meant (claim_numbers.by_link). EMA's Production report names no claim, and a refusal no payment and no A/R report ties to one of ours had
    none, so a claim sent again since and the payer's new answer went unseen until EMA's next report (1 Jan 2027: 106 open rows). Only what is
    read here has it: the stored item keeps the number, or none, the analysis gave it."""
    from . import claim_numbers
    bare = [f for f in items if f.get("ema_link") is not None and not f.get("patient_control_number")]
    got = claim_numbers.by_link(conn, [f["ema_link"] for f in bare]) if bare else {}
    for f in bare:
        f["patient_control_number"] = got.get(claim_numbers.visit_no(f["ema_link"]))
    return items


def facts_of(conn: sqlite3.Connection, items: list[dict], *, outcomes: dict | None = None, today: str | None = None,
             context: dict | None = None) -> dict[str, dict]:
    """Every fact the states (and the story) rest on, for each item: {'r835', 'ema', 'ar', 'ar_patient', 'patient_side',
    'rw', 'exports', 'outcome'}, gathered in chunks. outcomes: ema_checks.line_outcomes' answer for these items when the
    caller has it (the detection run); otherwise worked out here with the store's own rules."""
    t = _today(today)
    items = [dict(f) for f in items if f.get("finding_id")]
    if outcomes is None:
        outcomes = _outcomes(conn, items, t)        # (by the numbers the analysis gave, as the run works them out)
    items = _with_our_number(conn, items)
    ctx = context or _context(conn, t)
    r835 = _r835(conn, items)
    ema = _ema(conn, items, outcomes)
    links = {fid: v["links"] for fid, v in ema.items()}
    ar = _ar(conn, items, links)
    arp = _ar_patient(conn, ema)
    side = _patient_side(conn, items, ema)
    gone = _ar_gone(conn, items)
    rw = _rw(conn, items, ctx.get("moved"))
    ex = _export_rows(conn, items)
    s8 = _s837(conn, items)
    from . import stakes
    jl = stakes.facts(conn, items)          # guard JLM: the few facts its rules add (remitwatch.stakes.facts)
    try:
        # the 835 lines on the checks EMA posted to a denied service (paid_on_corrected_claim, the owner's order of 8 Dec 2026)
        pe = _paid_elsewhere(conn, items, ema)
    except sqlite3.Error as exc:
        from . import runlog
        runlog.caught(exc, "states:paid_elsewhere", level="warning")     # a read: without it the items keep their usual states
        pe = {f["finding_id"]: [] for f in items}
    known: dict[int, set] = {}
    return {f["finding_id"]: _plans_apart({"item": f, "outcome": outcomes.get(f["finding_id"]), "r835": r835[f["finding_id"]],
                                           "ema": ema[f["finding_id"]], "ar": ar[f["finding_id"]], "ar_patient": arp[f["finding_id"]],
                                           "patient_side": side[f["finding_id"]], "ar_gone": gone[f["finding_id"]],
                                           "rw": rw[f["finding_id"]],
                                           "exports": ex[f["finding_id"]], "s837": s8[f["finding_id"]], "jlm": jl[f["finding_id"]],
                                           "paid_elsewhere": pe[f["finding_id"]], "ctx": ctx}, known) for f in items}


def paid_up(conn: sqlite3.Connection, items: Iterable[dict], *, today: str | None = None) -> dict[str, dict]:
    """The items whose money has come in, whoever paid it, each with its proof (paid_proof): {finding id: proof}. The detection
    run asks it of the lines of a review of many visits, each as the item of its own it would be, before it makes the review
    (detect._paid_up_lines): the states judge an item, never the visits inside one."""
    t = _today(today)
    items = [dict(f) for f in items if f.get("finding_id")]
    ctx, out = _context(conn, t), {}
    kept = len(items) > ONE_PASS and _keep_persons(conn)
    try:
        for part in _chunks(items, 2000):
            for fid, fx in facts_of(conn, part, today=t, context=ctx).items():
                proof = paid_proof(fx)
                if proof:
                    out[fid] = proof
    finally:
        if kept:
            _drop(conn, PERSONS)
    return out


# ----------------------------------------------------------------------------------------------- the work on an item
def note_when(a: dict, first_ar: str | None) -> tuple[Any, str]:
    """When an A/R row's billing note was written, as the rules date every note: (day, dated_by). The date the note states
    ('note_date'); else the A/R its line's history saw the note change on, else the first A/R that showed the line
    ('first_seen'); 'first_report' when that was the very first A/R on file (its own date is unknown). One reading for
    _evidence and for the takeback a call is working (settled.takeback_call_pending)."""
    hist_first = a.get("hist_first_seen") or a.get("as_of")
    changed = a.get("hist_note_changed")
    when = a.get("note_date") or changed or hist_first
    by = "note_date" if a.get("note_date") else ("first_seen" if changed else
                                                ("first_report" if first_ar and hist_first and hist_first <= first_ar else "first_seen"))
    return when, by


def _evidence(fx: dict) -> list[dict]:
    """The dated work on one item, oldest first: {'date', 'kind', 'source', 'text', 'dated_by', 'wait_days', 'confirmed'}.
    dated_by: 'event' (RemitWatch's own record), 'first_seen' (the first EMA report that showed it, after the first one),
    'first_report' (it was already in the first report: its real date is unknown), 'note_date' (a date the note states),
    'payer' (the payer's received date)."""
    f = fx["item"]
    ctx = fx["ctx"]
    after = f.get("payment_date") or ""
    out: list[dict] = []
    # RemitWatch: statuses a person set, faxes sent
    for e in fx["rw"]["events"]:
        if e["kind"] == "manual" and e["to"] in ("appealed", "in_progress"):
            kind = "sent" if e["to"] == "appealed" else "started"
            who = e["actor"] or "a person"
            note = str(e.get("note") or "")
            if kind == "sent" and billed_patient_note(note):
                # "Billed the patient" (the owner's decision 2): the patient was billed for a patient-group denial
                rest = note[len(BILLED_PATIENT):].lstrip(" :").strip()
                out.append({"date": _pday(e["at"]), "at": e["at"], "kind": "billed", "patient": True, "source": "remitwatch",
                            "dated_by": "event", "confirmed": True,
                            "text": f"Patient billed by {who} on {day(e['at'])}" + (f": {rest}" if rest else "")})
                continue
            if kind == "sent" and note.startswith("Billed:"):
                # the page's Mark billed: the claim went to the next payer (or the patient), not an appeal to this one
                out.append({"date": _pday(e["at"]), "at": e["at"], "kind": "billed", "source": "remitwatch", "dated_by": "event",
                            "confirmed": True,
                            "text": f"Marked billed by {who} on {day(e['at'])}" + (f": {note[len('Billed:'):].strip()}" if note[7:].strip() else "")})
                continue
            text = f"Marked {'Sent' if kind == 'sent' else 'Started'} by {who} on {day(e['at'])}" + (f": {e['note']}" if e.get("note") else "")
            out.append({"date": _pday(e["at"]), "at": e["at"], "kind": kind, "source": "remitwatch", "text": text, "dated_by": "event",
                        "confirmed": kind == "sent"})
        elif e["kind"] == "packet":
            out.append({"date": _pday(e["at"]), "kind": "packet", "source": "remitwatch", "dated_by": "event", "confirmed": False,
                        "text": f"Appeal packet built on {day(e['at'])}" + (f" by {e['actor']}" if e.get("actor") else "")})
    if f.get("status") == "appealed" and f.get("appealed_at") and not any(x["kind"] == "sent" for x in out):
        out.append({"date": _pday(f["appealed_at"]), "kind": "sent", "source": "remitwatch", "dated_by": "event", "confirmed": True,
                    "text": f"Marked Sent on {day(f['appealed_at'])}"})
    for x in fx["rw"]["faxes"]:
        if (x.get("direction") or "out") != "out" or x.get("status") == "failed":
            continue
        when = fax_day(x.get("sent_at"), x.get("created_at"))
        if not when:
            continue
        purpose = (x.get("purpose") or "appeal").replace("_", " ")
        out.append({"date": when, "kind": "fax", "source": "remitwatch", "dated_by": "event", "confirmed": x.get("status") == "sent",
                    "text": f"Faxed to {x.get('payer_group') or 'the payer'} ({purpose}, level {x.get('level') or 1}) on {day(when)}"
                            + (f", fax line ending {x['number_tail']}" if x.get("number_tail") else "") + f": {x.get('status') or 'sent'}"})
    # EMA: claim actions and statuses that show work, dated by the first Production report that showed them
    first_prod = ctx.get("first_prod")
    for e in fx["ema"]["events"]:
        k = action_kind(e["value"]) if e["kind"] in ("action", "status") else None
        if e["kind"] == "status" and k not in ("reprocess", "records"):
            k = None
        if not k:
            continue
        seen = e.get("first_seen")
        first = bool(first_prod) and bool(seen) and seen <= first_prod
        out.append({"date": seen, "kind": k, "source": "production", "dated_by": "first_report" if first else "first_seen",
                    "confirmed": False, "action": e["kind"] == "action",
                    "text": f"EMA claim {'action' if e['kind'] == 'action' else 'status'} '{e['value']}'"
                    + (f", already set on the first Production report ({day(seen)}): its own date is unknown" if first
                       else f", first seen on the Production report of {day(seen)}")})
    # the A/R: claim actions and billing notes about an appeal, a call or a resubmission
    first_ar = ctx.get("first_ar")
    seen_notes, seen_follow = set(), set()
    for a in fx["ar"]:
        hist_first = a.get("hist_first_seen") or a.get("as_of")
        k = action_kind(a.get("action"))
        if k:
            # (the A/R that first showed this action: the line's first A/R only where the action came with the line, 29 Dec 2026)
            seen = a.get("hist_action_on") or hist_first
            first = bool(first_ar) and bool(seen) and seen <= first_ar
            out.append({"date": seen, "kind": k, "source": "ar", "dated_by": "first_report" if first else "first_seen",
                        "confirmed": False, "action": True, "text": f"A/R claim action '{a['action']}'" + (
                            f", already on the first A/R ({day(seen)})" if first else f", first on the A/R of {day(seen)}")})
        if a.get("has_note"):
            # note_kind: what the A/R reader read in the note (classify_note), NULL where it read nothing (a reader that
            # does not classify notes yet): such a note is work of a kind nobody knows, and a person reads it first
            raw = a.get("note_kind")
            known = raw is not None
            kinds = [x for x in str(raw or "").split(",") if x]
            work = [x for x in kinds if x in _NOTE_WORK]
            key = (a.get("item_key"), tuple(kinds), known)
            if key not in seen_notes:
                seen_notes.add(key)
                when, by = note_when(a, first_ar)
                dated = (f", dated {day(when)} in the note" if by == "note_date" else
                         f", already on the first A/R ({day(when)}): its own date is unknown" if by == "first_report" else
                         f", first on the A/R of {day(when)}")
                if work:
                    words = " and ".join(WORK_WORDS.get(x, x) for x in work)
                    out.append({"date": when, "kind": work[0], "kinds": work, "source": "ar", "dated_by": by, "confirmed": False,
                                "wait_days": a.get("note_wait"), "note_by": a.get("note_by"),
                                "text": f"A/R billing note about {words}" + dated
                                + (f"; it says to allow {a['note_wait']} days" if a.get("note_wait") else "")})
                if "no_appeal" in kinds or "write_off" in kinds:
                    what = "no_appeal" if "no_appeal" in kinds else "write_off"
                    # the note's every kind (a note that records work beside the decision is read by a person first; the
                    # keyword reader's mark of a decision alone), what read it, and its keyed hash, which names the note
                    # without its words (_decided, P2)
                    out.append({"date": when, "kind": "no_appeal", "decided": what, "source": "ar", "dated_by": by, "confirmed": False,
                                "note_kinds": kinds, "note_hash": a.get("note_hash"), "note_by": a.get("note_by"),
                                "text": f"A/R billing note records {WORK_WORDS[what]}" + dated})
                if "paid" in kinds:
                    # the note reader read that the payer paid: a person checks EMA first, never a closure (_decide)
                    out.append({"date": when, "kind": "note_paid", "source": "ar", "dated_by": by, "confirmed": False,
                                "text": "A/R billing note says the payer paid" + dated})
                if not known:
                    out.append({"date": when, "kind": "note", "source": "ar", "dated_by": by, "confirmed": False,
                                "text": "EMA has a billing note on this line" + dated})
        if a.get("follow_up"):
            # a follow-up date a person set in EMA: someone is working the claim and comes back to it that day
            fkey = (a.get("item_key"), a.get("follow_up"))
            if fkey not in seen_follow:
                seen_follow.add(fkey)
                # the day a person set it, for the scoreboard's Worked (work_days), never the newest pull's own day (which
                # moves with every pull while the date stays set): the A/R the line's history saw the date change on (its
                # newest worked mark, when that mark is a follow-up), else the line's first A/R when nothing changed on the
                # line since it came (the date came with the line), unless that was the first A/R of all (its own day is
                # unknown). Any other line gives no day: an earlier run kept the day it saw (detect.merge_work_days)
                how = str(a.get("hist_worked_how") or "").split(",")
                if a.get("hist_worked_on") and "follow_up" in how:
                    set_on = a.get("hist_worked_on")
                elif a.get("hist_first_seen") and not a.get("hist_worked_on") and not (first_ar and hist_first <= first_ar):
                    set_on = hist_first
                else:
                    set_on = None
                out.append({"date": a.get("as_of"), "kind": "follow_up", "source": "ar", "dated_by": "first_seen", "confirmed": False,
                            "set_on": set_on, "follow_up": str(a["follow_up"])[:10],
                            "text": f"EMA follow-up date set for {day(a['follow_up'])} (first on the A/R of {day(a.get('as_of'))})"})
    # the payer received a corrected or new claim for the same services after this item's remittance
    first_place, came_first = refused_first(fx), _left_the_share(fx)
    for x in fx["r835"]["rows"]:
        if not x.get("received") or not after or x["status"] == "22" or answers_a_void(fx, x):
            continue            # (the practice's own cancellation: nobody sent the claim again)
        if first_place and second_plan_answer(x) and _same_payer(row_group(x)[0], f.get("payer_group")):
            continue            # the patient's second plan with the same company: no claim sent again (refused_first)
        # the payer received the claim again after this item's remittance (a payer reprocessing on its own keeps the first
        # received date): a corrected or new claim somebody sent. Another payer counts only when it processed the claim as
        # primary (a rebill to the payer that pays first); a second payer's processing (crossover, OA-23) is not that work
        if (x["date"] or "") > after and x["received"] > after:
            same = _same_payer(row_group(x)[0], f.get("payer_group"))
            if not same and x["status"] not in ("1", "4", "19"):
                continue
            # (the payer that had left this share got the claim again: nothing went on to this one, which still has what it had. Medicare calling such a
            # claim a duplicate read as work on the second insurer's refusal (1 Jan 2027), and Medicare paying its own part again as the answer to it:
            # the row was closed with the share still unpaid (2 Jan 2027))
            if not same and any(_one_company(row_group(x)[0], g) for g in came_first):
                continue
            # (a cut or a refusal over the claim's codes is the first payer's to change: what the visit's second payer says of the claim,
            # whatever place its remittance names, is no answer to it: the read of 24 Dec 2026)
            if not same and f.get("category") == "bundling" and not (x.get("paid") or 0):
                from . import second_payer
                if second_payer.answers_second(fx, x):
                    continue
            who = payer_words(f, "The payer") if same else row_words(x)
            # traditional Medicare sent the claim on itself (a crossover): nobody rebilled it, and the words never say so
            xover = not same and _crossover(fx, x)
            out.append({"date": x["received"], "kind": "resubmitted", "source": "835", "dated_by": "payer", "confirmed": True,
                        "payer_group": row_group(x)[0], **({"crossover": True} if xover else {}),
                        "text": (f"{who or 'The payer'} received a {'corrected' if x.get('freq') == '7' else 'new'} claim on "
                                 f"{day(x['received'])} (its answer of {day(x['date'])})" if same else
                                 f"{payer_words(f, 'The payer')} itself sent the claim on to {who} (a crossover): it received the claim on "
                                 f"{day(x['received'])}" if xover else
                                 f"Rebilled to {who}: it received the claim on {day(x['received'])} (its answer of {day(x['date'])})")})
    for x in fx["exports"]:
        if x.get("submitted") and after and x["submitted"] > after and submission_no(x["claim_id"]) > submission_no(f.get("patient_control_number")):
            out.append({"date": x["submitted"], "kind": "resubmitted", "source": "claim_status", "dated_by": "event", "confirmed": True,
                        "text": f"EMA's claim-status export shows the claim sent again on {day(x['submitted'])}"})
    # the 837 claim files: the bill sent again electronically after this item's remittance (T-I4); and EMA's own reports, whose claim
    # status went back out to the payer (a claim file not loaded yet, a claim sent on paper)
    out += _resends_837(fx)
    out += _sent_again_in_ema(fx)
    uniq, seen = [], set()
    for e in sorted(out, key=lambda e: (e.get("date") or "", e["source"], e["kind"])):
        k = (e.get("date"), e["source"], e["kind"], e["text"])
        if k not in seen:
            seen.add(k)
            uniq.append(e)
    return uniq


VOID_DAYS = 5       # a payer has a claim file's void this soon


def answers_a_void(fx: dict, x: dict) -> bool:
    """Whether an 835 row answers the practice's own void of the claim: it says so (claim frequency 8), or, where the payer repeats no frequency, the
    claim it answers came in right behind a void of ours with no other send of that claim since."""
    said = str(x.get("freq") or "").strip()
    came = str(x.get("received") or "")[:10]
    if said or not came:
        return said == "8"
    mine = [(s["date"], s.get("freq") == "8") for s in fx.get("s837") or [] if s.get("claim_id") == x.get("pcn") and s.get("date")
            and s["date"] <= (_add(came, 1) or "") and (_add(s["date"], VOID_DAYS) or "") >= came]
    return bool(mine) and max(mine)[1]


def work_evidence(conn: sqlite3.Connection, item: dict, *, outcome: dict | None = None, today: str | None = None) -> list[dict]:
    """The dated work on one item, oldest first: RemitWatch's statuses, packets and faxes; EMA's claim actions and the
    statuses that show work ('Insurance Reprocessing'), dated by the first Production report that showed them; the
    A/R's claim actions and billing notes about an appeal, a call or a resubmission, dated by the note's own date, else
    by the first A/R pull that showed them (the very first pull dates every note already there, and says so); a corrected
    or new claim the payer received (the 835's received date), and a later submission in EMA's claim-status export."""
    fx = facts_of(conn, [item], outcomes={item.get("finding_id"): outcome} if outcome else None, today=today)
    return _evidence(fx[item["finding_id"]]) if item.get("finding_id") in fx else []


def work_days(ev: list[dict]) -> list[str]:
    """The days a person worked or decided the item, oldest first, from its dated work (_evidence, the rows the state is
    decided on): a status a person set in RemitWatch and a fax that went out through it, EMA's claim actions, the A/R's
    billing notes, follow-up dates and decisions, a bill sent again (the payer's received date, EMA's claim-status export,
    the 837s). Work already on the first report EMA sent has no day of its own (dated_by 'first_report') and a fax that did
    not go out is no work: neither gives a day. The detection run keeps these days on the item from every run (detect's
    work_days column), because the A/R holds only a line's newest note: the scoreboard counts the items worked week by
    week from them (results.year_figures). A follow-up date counts on the day it was set ('set_on'), never on the day of
    each A/R pull that still shows it."""
    out = set()
    for e in ev:
        if e.get("kind") not in WORKED_KINDS or e.get("dated_by") == "first_report" or e.get("crossover"):
            continue                # Medicare's own crossover is nobody's work (review 2, saved-4)
        if e.get("kind") == "fax" and not e.get("confirmed"):
            continue
        d = str((e.get("set_on") if e.get("kind") == "follow_up" else e.get("date")) or "")[:10]
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
            out.add(d)
    return sorted(out)


def _work_rows(fx: dict) -> list[dict]:
    """The dated work an item's state is decided on, oldest first: its evidence (_evidence), the payer's second decision of
    the service at the practice's request, the bill sent to the second payer and the new claim to the payer a denial points
    to that EMA's A/R shows (remitwatch.settled). The detection run keeps the days of work from these rows (work_days, in
    _decide), and work_days_on_file reads them the same way."""
    ev = _evidence(fx)
    from . import settled as G
    extra = G.redecision_rows(fx) + G.secondary_sends(fx) + G.new_claim_work(fx)
    if extra:
        ev = sorted(ev + extra, key=lambda e: (e.get("date") or "", e["source"], e["kind"]))
    return ev


def work_days_on_file(conn: sqlite3.Connection, item: dict, *, today: str | None = None) -> list[str] | None:
    """The days the item's evidence on file gives as a person's work or decision, by the rule the detection run keeps them
    by (work_days over _work_rows). "Put it back on the list" reads it (mistakes._take_back) once the report's lines are
    taken back, inside the request's own transaction, so nothing here may commit: no line outcome is worked out
    (ema_checks.line_outcomes brings EMA's report tables up to date, and that commits), so the item's EMA rows are found by
    its EMA claim number and its bill's mapped lines; and where the shared facts would first work out EMA's posting lag
    and save it (stakes.context: a store with EMA's checks and no lag kept, which no finished run leaves), None: not read."""
    fid = item.get("finding_id")
    if not fid:
        return []
    from .ema_checks import LAG_KEY
    lag = _meta(conn, LAG_KEY, None)
    if _table(conn, "ema_checks") and not (isinstance(lag, dict) and "p95" in lag):
        return None             # (ema_checks._lags would work it out and commit)
    fx = facts_of(conn, [item], outcomes={}, today=today).get(fid)
    return work_days(_work_rows(fx)) if fx else []


def crossover_days(ev: list[dict]) -> list[str]:
    """The days another payer received the claim on traditional Medicare's own crossover that are no day of any work: the
    detection run takes them out of the days an earlier run kept (detect.merge_work_days), since a crossover is nobody's
    work (review 2, saved-4)."""
    worked = set(work_days(ev))
    return sorted({str(e.get("date") or "")[:10] for e in ev if e.get("crossover") and e.get("date")} - worked)


# ------------------------------------------------------------------------------------------------- reading the facts
def standing_rows(rows: list[dict]) -> list[dict]:
    """The 835 adjudications still standing (neither a reversal nor reversed)."""
    return [x for x in rows if x["status"] != "22" and not x.get("reversed_by")]


def own_rows(fx: dict) -> list[dict]:
    """The item's own 835 lines: its line, else its claim's lines of its services."""
    f = fx["item"]
    rows = fx["r835"]["rows"]
    if f.get("line_key"):
        mine = [x for x in rows if x.get("line_key") == f["line_key"]]
        if mine:
            return mine
    if f.get("claim_key"):
        return [x for x in rows if x["claim_key"] == f["claim_key"]]
    return []


def answer_receipts(fx: dict, answer: str) -> list[tuple[str, set[str]]]:
    """Each received date the 835s give for the item's answers of `answer` (never after the answer), earliest first, with
    the frequencies (CLP09) of the claims answered with it ('' where the 835 gives none). The payer's other answers of the
    claim id that day count too: one payer can answer two submissions of the claim id on one day (the original and its
    replacement, each with its own received date, each an item of its own), and every claim it had received by the later
    date was answered then ([7] of the independent check of 5 Dec 2026)."""
    from .settled import same_company
    f = fx["item"]
    pcn, grp = f.get("patient_control_number"), f.get("payer_group")
    own = own_rows(fx)
    seen = {id(x) for x in own}
    rows = own + [x for x in fx["r835"]["rows"] if id(x) not in seen and pcn and x.get("pcn") == pcn
                  and str(x.get("date") or "")[:10] == answer and same_company(row_group(x)[0], grp)]
    by: dict[str, set[str]] = {}
    for x in rows:
        if str(x.get("date") or "")[:10] == answer and x["status"] != "22" and x.get("received"):
            by.setdefault(min(str(x["received"])[:10], answer), set()).add(str(x.get("freq") or "").strip())
    return sorted(by.items())


def answer_receipt(fx: dict, answer: str) -> tuple[str | None, set[str]]:
    """The latest received date the 835s give for the item's answers of `answer` (answer_receipts), or None when they give
    none, and the frequencies of the claims answered with it: every claim the payer had received by then was answered that
    day, so none of them is a send after the answer (the independent check of 5 Dec 2026, [7])."""
    got = answer_receipts(fx, answer)
    return got[-1] if got else (None, set())


def answered_received(fx: dict, answer: str) -> str | None:
    """The day the payer received the claim the item's answer of `answer` answered, as the 837s date that claim: the
    received date on its 835 (answer_receipts), or None when the 835 carries none. An 837 is dated by the day its file was
    made (BHT04), and in about one claim in forty on file (measured 4 Dec 2026) that day is the day after the payer's
    received date. So when the claim went to the payer that answered in a file dated the day after, that file is the claim
    the payer received, not one sent after it, and its date stands for the received date (the day after the answer itself
    when the payer answered on the day it received the claim), unless another file of the answered frequency to that payer
    may be the claim received: one dated on or before the received date and within a week of it (RECEIPT_LAG_DAYS), or an
    older one when the payer answered the day-after file on its own ([6] of the second check of 5 Dec 2026). Each answer
    of the day is read by itself (the original and its replacement answered on one day, each with its own received date:
    [7]), and the latest claim they answered is the one returned. The independent check of 5 Dec 2026: only a send to the
    payer that answered counts (the same company; a bill of the same claim to the patient's other plan is not the claim
    this payer received), and only one whose frequency fits the claim the 835 says it answered (CLP09; with none given,
    any): a replacement (7) is not the original (1) the payer answered, unless the claim id is a newer submission than
    another of the bill's on file (a payer may take a replacement under a new claim id for an original), and an original
    is not the replacement it answered. Dates two or more days apart are not read this way."""
    got = answer_receipts(fx, answer)
    if not got:
        return None
    f = fx["item"]
    from .detect import payer_company
    mine = payer_company(f.get("payer_group"))
    if not mine:
        return got[-1][0]
    pcn = f.get("patient_control_number")
    sends = fx.get("s837") or []
    to_payer = [s for s in sends if s.get("claim_id") == pcn and s.get("freq") != "8" and _837_payer(s)[1] == mine]
    newer = any(s.get("claim_id") != pcn and submission_no(s.get("claim_id")) < submission_no(pcn) for s in sends)

    def fits(s: dict, told: set[str]) -> bool:
        if not told:
            return True
        if s.get("freq") == "7":
            return "7" in told or newer
        return bool(told - {"7"})
    # each answer of the day by itself (the independent check of 5 Dec 2026, [7]: the original and its replacement answered
    # on one day, each with its own received date): the claim it answered is a send of its frequency on or before its
    # received date, else one dated the day after; the latest of them is the newest claim the payer had answered
    days = []
    for recv, freqs in got:
        told = freqs - {""}
        fit = [str(s.get("date") or "")[:10] for s in to_payer if fits(s, told)]
        sent = [str(s.get("date") or "")[:10] for s in to_payer]
        nxt = _add(recv, 1)
        prior = [d for d in fit if d <= recv]
        if nxt in fit and (not prior or (max(prior) < (_add(recv, -RECEIPT_LAG_DAYS) or recv)
                                         and not _answered_alone(fx, nxt, [d for d in sent if d > nxt]))):
            days.append(nxt)
        else:
            days.append(recv)
    return max(days)


# [6] of the independent check of 5 Dec 2026: on the archive (measured 5 Dec 2026), 95% of the answers whose claim's file
# is dated on or before the payer's received date were received within a week of the latest such file. An older send of
# the claim id is rarely the claim received that day; a send within a week may well be.
RECEIPT_LAG_DAYS = 7


def _answered_alone(fx: dict, day_: str, later: list[str]) -> bool:
    """Whether the payer (the item's company) answered a claim of the item's claim id that it received on or after `day_`
    and before the next send of the id to it (the first of `later`): the file dated `day_` was then a claim of its own,
    received after the answer being read, not the claim that answer answered."""
    f = fx["item"]
    pcn, grp = f.get("patient_control_number"), f.get("payer_group")
    if not pcn:
        return False
    from .settled import same_company
    hi = min(later) if later else None
    for x in fx["r835"]["rows"]:
        r = str(x.get("received") or "")[:10]
        if (x.get("pcn") == pcn and x.get("status") != "22" and r and r >= day_ and (hi is None or r < hi)
                and same_company(row_group(x)[0], grp)):
            return True
    return False


def saved_last_day(st: dict) -> str | None:
    """The last day detection saves (findings.closes_on, every figure's last_day): the item's last window, or the answer
    window of the answer it works when that keeps it open later (work_answered: after Medicare's own windows, the other
    payer's), or the later day it closed on (review 2, saved-3). While traditional Medicare's own window is the one to act
    by (medicare_open) it is the last day, even when the other payer's window runs later: the Work page's due date, at
    risk and the deadline alerts must show Medicare's day (a reopening closing in days, behind a dispute window of two
    years). An item C60 closed early (before its own last window) keeps its last window, as before (lost-ahead unit)."""
    days = [(st.get("last_window") or {}).get("date")]
    if st.get("rule") == "work_answered":
        days.append((st.get("answer_window") or {}).get("date"))
    if st.get("rule") in ("second_role_short", CORRECTED_SHORT_RULE):
        # what the payer still owes as secondary is worked until its own window to dispute that answer (decision 3): the
        # Due cell, at risk and the deadline alerts must show that day, not an older answer's (catch-up review D); so is
        # what the payer left of the corrected claim it paid short (8 Dec 2026)
        days.append(st.get("deadline"))
    if st.get("work_state") == "expired":
        days.append(st.get("closed_on"))
    days = [str(d)[:10] for d in days if d]
    return max(days) if days else None


def medicare_itself(f: dict) -> bool:
    """The item's payer is traditional Medicare (a Medicare contractor, Railroad Medicare), never a plan that only carries
    Medicare's filing indicator (codes.NOT_MEDICARE_ITSELF) or a Medicare Advantage plan."""
    return f.get("payer_kind") == "medicare" and bool(MEDICARE_ITSELF.match(str(f.get("payer_group") or "")))


def names_other_payer(fx: dict) -> bool:
    """A reason or remark the item's own payer gave says another payer is responsible (WRONG_PAYER_CARCS,
    WRONG_PAYER_RARCS): its top reason and remarks, and every adjustment and remark on its own remittance rows, any group."""
    f = fx["item"]
    carcs = {c for c in re.split(r"[^A-Z0-9]+", str(f.get("carc") or "").upper()) if c}
    rarcs = {c for c in re.split(r"[^A-Z0-9]+", str(f.get("rarc") or "").upper()) if c}
    for x in own_rows(fx):
        carcs |= {str(c).upper() for _g, c, _a in list(x.get("adj") or []) + list(x.get("cadj") or [])}
        rarcs |= {str(c).upper() for c in list(x.get("rmk") or []) + list(x.get("crmk") or [])}
    return bool(carcs & WRONG_PAYER_CARCS or rarcs & WRONG_PAYER_RARCS)


def crossover_moot(fx: dict) -> dict | None:
    """Traditional Medicare's own newest answer on the item's service paid nothing and denied it as filed too late (CO-29),
    no payment of Medicare's on the service still stands, and the payer it crossed the claim over to paid nothing since
    (sweep fix 3, D). That payer (a supplement) pays only on what Medicare allowed, and Medicare allows nothing on a claim
    filed late, so its answers after the crossover are no work of their own: the item is decided on Medicare's own answer
    and windows. Only a late filing: a supplement's answer with a reason of its own after any other Medicare denial (medical
    necessity, a records review) is still worked while its own window is open (the 29 Nov rule, K6). {'lead', 'rows':
    Medicare's answer (with the day it received the claim) and the other payer's newest answer}, else None."""
    f = fx["item"]
    if not medicare_itself(f):
        return None
    grp = f.get("payer_group")
    keys = set(_service_keys(f))
    rows = [x for x in standing_rows(fx["r835"]["rows"]) if x.get("line_key") and ((x["svc"], x["code"]) in keys or (x["svc"], x["ocode"]) in keys)]
    mine = [x for x in rows if _same_payer(row_group(x)[0], grp)]
    if not mine or any((x["paid"] or 0) > 0 for x in mine):
        return None
    last = max(mine, key=lambda x: (x["date"] or "", x.get("line_key") or ""))
    denial = sorted({f"{g}-{c}" for g, c, a in last["adj"] if a > 0 and g in ("CO", "PI", "OA") and c not in CONTRACTUAL_CARCS and c != "23"})
    if not any(d_.endswith("-29") for d_ in denial):
        return None
    others = [x for x in rows if not _same_payer(row_group(x)[0], grp) and (x["date"] or "") >= (last["date"] or "")]
    if any((x["paid"] or 0) > 0 for x in others):
        return None                 # the other payer paid since: money to reconcile, not a supplement following Medicare
    words = ", ".join(denial)
    recv = f", on a claim it received on {day(last['received'])}" if last.get("received") else ""
    out = [{"source": "835", "kind": "denial", "date": last["date"],
            "text": f"{grp} denied it on {day(last['date'])} ({words}){recv}, and paid nothing"}]
    if others:
        o = max(others, key=lambda x: (x["date"] or "", x.get("line_key") or ""))
        said = ", ".join(sorted({f"{g}-{c}" for g, c, a in o["adj"] if a})) or "$0"
        out.append({"source": "835", "kind": "answer", "date": o["date"],
                    "text": f"{row_words(o)} answered on {day(o['date'])} ({said}) after Medicare's crossover: it pays only on what "
                            "Medicare allowed"})
    lead = (f"{grp} denied it on {day(last['date'])} ({words}) and paid nothing; the payer it crossed the claim over to pays only on "
            "what Medicare allowed, so its answers are no work of their own")
    return {"lead": lead, "rows": out}


def follows_medicare(fx: dict, a: dict) -> bool:
    """Another payer's answer `a` (a _payer_answers_after row) that only follows traditional Medicare's own answer: the item
    is Medicare's own denial that names no other payer; `a` is that payer's remittance paying nothing with no reason but
    CARC 23 (the impact of the prior payer's adjudication); and that payer is Medicare's supplement: a supplement carrier,
    or a payer that paid this service as second payer no more than the share Medicare left on the patient. A supplement
    follows Medicare's coverage decision, so it owes nothing of its own while Medicare's denial stands (K6). A plan that
    never acted as one (a commercial plan answering OA-23) keeps its own answer to work (the 29 Nov rule, person-1)."""
    f = fx["item"]
    if not medicare_itself(f) or names_other_payer(fx) or a.get("source") != "835" or (a.get("paid") or 0) > 0:
        return False
    if _same_payer(a.get("group"), f.get("payer_group")):
        return False
    reasons = [str(c).split("-")[-1] for c in a.get("codes") or []]
    if not reasons or any(c != "23" for c in reasons):
        return False
    if a.get("kind") == "supplement":
        return True
    rows = fx["r835"]["rows"]
    left = max((sum(x for g, _c, x in r["adj"] if g == "PR") for r in rows if (r["paid"] or 0) > 0 and r["status"] != "22"
                and _same_payer(row_group(r)[0], f.get("payer_group"))), default=0)
    return left > 0 and any(r["status"] in SECOND_STATUS and 0 < (r["paid"] or 0) <= left + 100 and _same_payer(row_group(r)[0], a.get("group"))
                            for r in rows)


def _crossover(fx: dict, x: dict) -> bool:
    """Another payer's answer x came on traditional Medicare's own crossover, not on a bill the practice sent: the item's
    own remittance names a crossover carrier of x's payer, carries claim status 19, or a remark that fits x's payer (MA07
    a Medicaid plan, MA18 any other, N89 any), and no 837 sent the claim to x's payer between that remittance and the day
    x's payer received it."""
    f = fx["item"]
    if not medicare_itself(f):
        return False
    if submission_no(x.get("pcn")) > submission_no(f.get("patient_control_number")):
        return False                # a later submission is a claim the practice sent: a crossover carries Medicare's own claim
    own = own_rows(fx)
    grp, kind = row_group(x)
    marks = {str(c).upper() for r in own for c in list(r.get("rmk") or []) + list(r.get("crmk") or [])}
    named = [g for g, _k in {_grp_kind(r["crossover"]) for r in own if r.get("crossover")}]
    # claim status 19 says Medicare forwarded the claim, not to whom: where it named the carrier, only that carrier's answer
    fits = ((any(r.get("status") == "19" for r in own) and (not named or any(_same_payer(g, grp) for g in named)))
            or "N89" in marks or ("MA07" in marks and kind == "medicaid")
            or ("MA18" in marks and kind != "medicaid") or any(_same_payer(g, grp) for g in named))
    if not fits:
        return False
    from .detect import payer_company
    company = payer_company(grp)
    after, until = str(f.get("payment_date") or ""), str(x.get("received") or "")
    for s in fx.get("s837") or []:
        if after < str(s.get("date") or "") <= until and s.get("freq") != "8":
            g, c = _837_payer(s)
            if (company and c == company) or (g and _same_payer(g, grp)):
                return False
    return True


def code_once(fx: dict) -> bool:
    """The item's own claim carries its code once on its date, so a figure for that date and code (another submission's
    payment, EMA's line) is this line's own; a second unit or lesion billed on its own line makes it not. A line of the
    code billed at $0 (a placeholder or a piece the payer split off) is not a second service (C02, C27)."""
    own = own_rows(fx)
    if not own:
        return True
    ck, svc = own[0]["claim_key"], own[0]["svc"]
    n = len([x for x in fx["r835"]["rows"] if x["claim_key"] == ck and x.get("line_key") and x["svc"] == svc
             and (x.get("charge") or 0) != 0])
    # and the bill's claim file billed it no more often: a second lesion the payer denied as the first's duplicate on an
    # answer of its own is a second service, so a payment of the code that day on another answer is not this line's own
    # (guard-ML D1)
    return n <= 1 and _filed_units(fx, own[0]) <= max(n, abs(own[0].get("ounits") or own[0].get("units") or 1))


def rest_missing(fx: dict, stand: list[dict], once: bool, tot: dict) -> dict | None:
    """What a short payment's item still asks for once everybody's money on the service is counted (P5 and P6 of 22 Dec 2026), or
    None where nobody paid any of what is missing, or the data does not say. `stand`: the 835 answers still standing.

    The lines of the code the payer paid on the item's claim and day are weighed together, each held to the usual amount (two
    specimens on two lines: nothing says which of them another insurer's payment is for). Off what they are short of comes what
    came in beyond the share the payer left, the larger of two readings: on the 835s, what the next insurers paid with the copay
    the last of them leaves the patient (never more than the payer's own share: its contract binds the patient too); in EMA, what
    insurance and the patient paid once the line is closed there. A second plan with the same payer (claim status 2 or 3) is a
    next insurer like any other. What the payer allowed above its usual amount on another of the lines comes off too. What is left
    is asked for once, on the line with the most missing first; under the least a short payment is listed at (short_enough)
    nothing is asked for."""
    from .codes import MPPR_CODES
    from .detect import PRICING_MODIFIERS, short_enough
    f = fx["item"]
    usual, denier = f.get("expected_cents") or 0, f.get("payer_group") or _grp_kind(f.get("payer_name"))[0]
    # (a page reads the saved item again: from the size it had before this rule)
    full = int((_ev(f).get("rest_missing") or {}).get("size_before_cents") or f.get("shortfall_cents") or 0)
    o = next((x for x in stand if f.get("line_key") and x.get("line_key") == f["line_key"]), None)
    if usual <= 0 or full <= 0 or not o or (o.get("allowed") or 0) <= 0:
        return None

    def priced(x: dict) -> set:
        return set(re.findall(r"[A-Z0-9]{2}", str(x.get("modifiers") or "").upper())) & PRICING_MODIFIERS

    # an item for several units (units_short) is worth its price for the units billed: the payer may say it paid fewer (SVC07 beside
    # SVC05), or the claim file alone gives them
    several = _ev(f).get("units_billed")

    def units_of(x: dict) -> float:
        if several and x["line_key"] == o["line_key"]:
            return several
        return abs((x.get("ounits") if several else None) or x.get("units") or 1)

    code = o.get("ocode") or o["code"]
    service = [x for x in stand if x.get("line_key") and x["svc"] == o["svc"] and (x.get("ocode") or x["code"]) == code
               and (x.get("charge") or 0) != 0]
    # the claim's lines of the code, one the payer split into pieces of one line control number taken as one, and one a modifier
    # prices apart (the professional part, both sides) left out
    lines: dict[str, list] = {}
    for x in service:
        if x["claim_key"] == o["claim_key"] and (x.get("allowed") or 0) > 0 and priced(x) == priced(o):
            lines.setdefault(x.get("lcn") or x["line_key"], []).append(x)
    mine, second = o.get("lcn") or o["line_key"], o["status"] in SECOND_STATUS
    others, again = [], []
    for x in service:
        if x["claim_key"] != o["claim_key"]:
            theirs = not _same_payer(row_group(x)[0], denier) or (x["status"] in SECOND_STATUS and not second)
            (others if theirs else again).append(x)
    if again and len(lines) > 1:
        return None                     # the payer answered several lines more than once: which answer is for which is not known
    if not once and _filed_units(fx, o) > max(len(lines), sum(units_of(x) for xs in lines.values() for x in xs)):
        # the claim file billed the code more often than this answer carries it: another answer's money can be for that lesion
        others = [x for x in others if x.get("lcn") and x["lcn"] in lines]
    short, over, left, ours, theirs_in_ema, whole = {}, 0, 0, 0, 0, 0
    for k, xs in lines.items():
        allowed, paid, worth = sum(x["allowed"] or 0 for x in xs), sum(x["paid"] or 0 for x in xs), usual
        if k == mine:
            # (the item's own size knows what all this payer's answers allowed together: archive_rules._in_all)
            gap, allowed = full, max(usual - full, allowed)
            paid += sum(x["paid"] or 0 for x in again)
        elif code in MPPR_CODES:
            gap = 0                     # a procedure the payer cuts by its place among the day's has a price of its own on each line
        else:
            worth = round(usual * sum(units_of(x) for x in xs) / max(units_of(o), 1)) if len(xs) == 1 else usual
            gap = worth - allowed
            gap = 0 if gap > 0 and not short_enough(gap, worth) else gap
        # what a sequestration keeps (CARC 253) is allowed and paid to nobody: no part of the next payer's share
        kept = sum(a for x in xs + (again if k == mine else []) for _g, c, a in x["adj"] if c == "253" and a > 0)
        whole += worth
        short[k], over = max(gap, 0), over + max(-gap, 0)
        left += max(allowed - paid - kept, 0)
        ours += paid
        theirs_in_ema += max(allowed - kept, paid)
    answers: dict[str, list] = {}
    for x in others:
        answers.setdefault(x["claim_key"], []).append(x)
    # an insurer that paid more lines of the code than these (one this payer refused) says nothing about which: the smaller count
    got = sum(sum(sorted(x["paid"] for x in xs if (x["paid"] or 0) > 0)[:len(lines)]) for xs in answers.values())
    copay, last = 0, None
    if got > 0:
        last = max((x for x in others if (x["paid"] or 0) > 0 or _share_left(x)), key=lambda x: (x["date"] or "", x["line_key"] or ""))
        copay = min(sum(_share_left(x) for x in answers[last["claim_key"]]), left)
    by_835 = max(got + copay - left, 0) if got > 0 else 0
    by_ema = 0
    if tot["n"] and not tot["several"] and tot["balance"] <= 0 and (
            (once and len(lines) == 1) or tot["charges"] == sum(abs(x["charge"] or 0) for xs in lines.values() for x in xs)):
        by_ema = max(tot["ins_paid"] + tot["pat_paid"] + tot["balance"] - theirs_in_ema, 0)       # (a credit there goes back)
    came = max(by_835, by_ema)
    if came + over <= 0:
        return None
    need, asks = max(sum(short.values()) - came - over, 0), 0
    for k in sorted(short, key=lambda k: (-short[k], k)):
        take = min(short[k], need)
        need -= take
        asks = take if k == mine else asks
    return {"left_cents": asks if short_enough(asks, usual) else 0, "under_cents": asks, "size_before_cents": full, "lines": len(lines),
            "usual_cents": whole, "code": code, "ours": ours, "others": got, "copay": copay, "over": over, "last": last,
            "by": "835" if by_835 and by_835 >= by_ema else "ema" if by_ema else "lines", "rows": others}


def _rest_paid_words(f: dict, m: dict, tot: dict) -> str:
    """Who paid what was missing (rest_missing), in a biller's words: the payers and the dollars, and on how many lines."""
    on = f" on the claim's {m['lines']} lines of {m['code']}" if m["lines"] > 1 else ""
    if m["by"] == "835":
        x = m["last"]
        return (f"{f.get('payer_name') or 'the first payer'} paid {usd(m['ours'])} and {x['payer']} paid {usd(m['others'])} on "
                f"{day(x['date'])} (check ending {x['check_tail']})" + (f" and left the patient {usd(m['copay'])}" if m["copay"] else "") + on)
    if m["by"] == "ema":
        return f"EMA shows {usd(tot['ins_paid'])} from insurance and {usd(tot['pat_paid'])} from the patient" + (on or " on this line")
    return f"the payer allowed {usd(m['over'])} more than usual on another of the claim's {m['lines']} lines of {m['code']}"


def _filed_units(fx: dict, row: dict, lines: int = 2) -> float:
    """The units the bill's claim file (837) billed for the row's code, date and part (archive_rules.claim_file_units:
    by default only where one send billed it on lines of their own, `lines=1` whatever its lines), 0 where the claim file
    is not on file or no store is at hand."""
    conn = fx.get("_conn")
    code = row.get("ocode") or row.get("code")
    if conn is None or not code:
        return 0
    from .archive_rules import claim_file_units
    from .codes import component_of
    # the claim file's units per bill, kept for the run's items in their shared context (one store, one run)
    ctx = fx.get("ctx")
    cache = ctx.setdefault("_claim_file_units", {}) if isinstance(ctx, dict) else None
    return claim_file_units(conn, bill_of(row.get("pcn")), code, row.get("svc"), component_of(row.get("modifiers")), cache=cache,
                            lines=lines)


def _units_of_one(rows: Sequence[dict]) -> float:
    """The units these payments pay: those of the payer that paid the most of them. Two payers pay parts of the same units, whatever claim
    status each answered with, so theirs are never added up (detect.units_paid's rule)."""
    from .detect import MANY_PAYER_GROUPS
    got: dict[tuple, float] = {}
    for x in rows:
        g = row_group(x)[0]
        who = (g, x.get("payer") if g in MANY_PAYER_GROUPS else None)
        got[who] = got.get(who, 0) + abs(x.get("units") or 1)
    return max(got.values(), default=0)


def _code_once_rule(conn: sqlite3.Connection, fallback: Any = None):
    """ema_checks.line_outcomes' code_once for the outcomes this module works out itself: the claim carries the item's
    code once on its date, lines billed at $0 left out (as code_once above). Unit B's detection run passes its own."""
    cache: dict[str, Any] = {}

    def once(f: dict) -> bool:
        ck = f.get("claim_key")
        if not ck or not _table(conn, "lines"):
            return True
        if ck not in cache:
            if len(cache) > 20_000:
                cache.clear()
            from collections import Counter
            cache[ck] = Counter((r[0], r[1]) for r in conn.execute(
                "SELECT service_date, procedure_code FROM lines WHERE claim_key=? AND COALESCE(charge_cents, 0) <> 0", (ck,)))
        return cache[ck][(f.get("service_date"), f.get("procedure_code"))] <= 1
    return once


# how a work row is dated when an EMA report dates it (the report that first showed it): its own day is unknown, and that
# report's day is only the latest it could have been (_evidence)
REPORT_DATED = frozenset({"first_seen", "first_report"})


def _report_dated(e: dict | None) -> bool:
    """Whether a work row's date is only the day of the EMA report that first showed it (REPORT_DATED)."""
    return e is not None and e.get("dated_by") in REPORT_DATED


def _payer_answers_after(fx: dict, since: str | None, payers: Sequence[str] = (), only: bool = False, *,
                         exact: bool = True, late_by: str | None = None) -> list[dict]:
    """The payer's answers on the item's services after a date: 835 adjudications (a reversal included) and EMA's
    insurance postings ($0 answers included) and the payer's reasons. Only the item's payer's, and the payers named in
    `payers` (a payer the claim was rebilled to): a second payer's processing is not an answer to the work. only: the
    payers named alone (a claim billed to the second payer waits on that payer, never on the first one). exact: `since`
    is the work's own day. False when only an EMA report dates the work (REPORT_DATED): the work may be older than an 835
    dated before that report, so EMA's later posting of that 835 may be the payer's answer to it (the review of 13 Dec
    2026, G1). late_by: a later day the work followed the payer's answer of (a claim sent between the ERA's arrival and
    the payment date it carries, C-3): EMA's later posting of an 835 dated by then is that answer too (L1)."""
    if not since:
        return []
    f = fx["item"]
    groups = [g for g in ([] if only else [f.get("payer_group")]) + list(payers) if g]
    if only and not groups:
        return []

    from .settled import same_company

    def ours(group: Any) -> bool:
        # the same payer under any group of its company (a Medicare Advantage product answered under the company's own
        # group, K7)
        return not groups or not group or any(same_company(group, g) for g in groups)
    # a refusal given as the first payer is not answered by what the same company says as the second one (refused_first)
    first_place = not only and refused_first(fx)
    out = []
    for x in fx["r835"]["rows"]:
        if (x["date"] or "") > since and ours(row_group(x)[0]):
            if first_place and second_plan_answer(x) and same_company(row_group(x)[0], f.get("payer_group")):
                continue
            out.append({"date": x["date"], "source": "835", "paid": x["paid"] or 0, "status": x["status"], "payer": x["payer"],
                        "group": row_group(x)[0], "kind": row_group(x)[1], "claim_key": x.get("claim_key"),
                        "codes": [f"{g}-{c}" for g, c, _a in x["adj"] if g != "PR" or c not in PATIENT_SHARE]})
    # a payment a later check kept back in full: the payer's newest word on the service, as the reversal of that payment is. Its
    # remittance has no line for it (30 Dec 2026: such an item said that the payer had paid, and to close it)
    for x in recouped(f, fx["r835"]["rows"]):
        on = str(x.get("taken_on") or "")[:10]
        if on > since and ours(row_group(x)[0]) and not (first_place and second_plan_answer(x) and same_company(row_group(x)[0], f.get("payer_group"))):
            out.append({"date": on, "source": "835", "paid": 0, "status": "22", "payer": x["payer"], "group": row_group(x)[0], "kind": row_group(x)[1],
                        "claim_key": x.get("claim_key"), "codes": [], "kept": x["paid"]})
    remit_days = set()
    days_835 = sorted({x["date"] for x in fx["r835"]["rows"] if x["date"]})
    tks = {x.get("tk") for x in fx["r835"]["rows"] if x.get("tk")}
    # EMA's posting, after `since`, of a check the check match pairs with an 835 of the bill dated on or before `since`
    # ('trace_835': by its number, exactly or loosely) is that earlier answer posted late, never an answer after `since`,
    # and a reason EMA posted with it that day is that answer's (the review of 11 Dec 2026, L1: EMA's late posting of the
    # remittance a claim sent again followed read as the payer's answer to the claim sent again). Only when `since` is the
    # work's own day: work a report dates may be older than that 835, which may answer it (exact, G1)
    tk_day = {x["tk"]: str(x["date"] or "")[:10] for x in fx["r835"]["rows"] if x.get("tk")}
    upto = max(str(since)[:10], str(late_by or "")[:10])
    late_days: set = set()
    other_days: set = set()
    for p in fx["ema"]["pays"]:
        if p["posted"] and (p["cents"] or p["check"]):
            remit_days.add(p["posted"])
        if (p["posted"] or "") > since and (p["cents"] or p["check"]):
            t835 = p.get("trace_835") or p.get("trace_key")
            if exact and t835 in tk_day and tk_day[t835] <= upto:
                late_days.add(p["posted"])
                continue
            other_days.add(p["posted"])
            # EMA's posting of a remittance whose 835 is on file repeats that 835's answer (posted days or weeks later)
            if p.get("in_835") and (p.get("trace_key") in tks or any(0 <= (_days(d, p["posted"]) or 99) <= 14 for d in days_835)):
                continue
            # (a refusal given as the first payer: a posting of the plan EMA bills second, or of another plan of the company, is
            # no answer to it. The refusing payer's own, under a name EMA's claim does not hold, is: its takeback)
            if p.get("role") not in (None, "", "primary") and (not ours(p.get("group")) or (
                    first_place and (p["role"] == "secondary" or p.get("group") != f.get("payer_group")))):
                continue
            if only and not ours(p.get("group") or (_grp_kind(p["payer"])[0] if p["payer"] else None)):
                continue            # the first payer's own later payment is no answer of the payer the claim was billed to (D1)
            out.append({"date": p["posted"], "source": "production", "paid": p["cents"], "status": None, "payer": p["payer"],
                        "group": p.get("group") or _grp_kind(p["payer"])[0], "codes": []})
    for z in fx["ema"]["reasons"]:
        if z["grp"] in ("", "PR") or z.get("cls") in ("routine", "none", "patient", "ema_kind"):
            continue
        # a reason EMA posted on a day a remittance was posted is the payer's; one posted on another day is a person's
        # adjustment in EMA (a write-off), not an answer. A day EMA posted only earlier answers late gives none (L1)
        days = sorted(d for d in {z["first"], z["last"]} if d and d in remit_days and d > since
                      and (d in other_days or d not in late_days))
        if days:
            out.append({"date": days[-1], "source": "production", "paid": 0, "status": None, "payer": z["payer"],
                        "group": _grp_kind(z["payer"])[0] if z["payer"] else None, "codes": [f"{z['grp']}-{z['code']}"]})
    return sorted(out, key=lambda a: (a["date"] or "", a.get("status") != "22", a["paid"]))


def answer_did(a: dict) -> str:
    """What an answer of the payer (a _payer_answers_after row) did, in words."""
    if (a.get("paid") or 0) > 0:
        return f"paid {usd(a['paid'])}"
    if a.get("status") == "22":
        return f"took back the {usd(a['kept'])} it had paid" if a.get("kept") else "reversed its answer"
    return "answered " + (", ".join(a.get("codes") or []) or "with $0.00")


def _repeat_answer(fx: dict, before: str | None) -> dict | None:
    """The newest $0 answer of the item's services that repeats an earlier answer of the same claim (the same payer claim
    number, or the same claim id and received date) with the same reasons, dated on or before `before`: the payer
    re-adjudicated the claim (an appeal or a reprocessing request answered and upheld). As _payer_answers_after's rows,
    marked 'inferred'."""
    rows = [x for x in standing_rows(fx["r835"]["rows"]) if x.get("line_key") and (x["paid"] or 0) <= 0]
    # (what it put on the patient is no reason of a refusal, but a question filed under their group is one)
    why = lambda x: {(g, c) for g, c, _a in x["adj"] if g != "PR" or not put_on_patient(x)}      # noqa: E731
    best = None
    for r in rows:
        if before and (r["date"] or "") > before:
            continue
        rc = why(r)
        if not rc:
            continue
        for e in rows:
            if e is r or (e["date"] or "") >= (r["date"] or ""):
                continue
            same_claim = (bool(e.get("pccn")) and e.get("pccn") == r.get("pccn")) or (
                e["pcn"] == r["pcn"] and bool(e.get("received")) and e.get("received") == r.get("received"))
            if same_claim and why(e) == rc:
                if best is None or (r["date"] or "") > (best["date"] or ""):
                    best = r
                break
    if best is None:
        return None
    return {"date": best["date"], "source": "835", "paid": 0, "status": best["status"], "payer": best["payer"],
            "group": row_group(best)[0], "kind": row_group(best)[1], "inferred": True,
            "codes": [f"{g}-{c}" for g, c, _a in best["adj"] if g != "PR" or c not in PATIENT_SHARE]}


def _last_payer_activity(fx: dict, before: str | None = None) -> str | None:
    """The newest day the payer did anything on the item's services: an 835 answer, an insurance posting in EMA, or a
    reason EMA posted on a day a remittance was posted (a reason posted on another day is a person's write-off)."""
    f = fx["item"]
    remit_days = {p["posted"] for p in fx["ema"]["pays"] if p["posted"] and (p["cents"] or p["check"])}
    dates = [f.get("payment_date")]
    dates += [x["date"] for x in fx["r835"]["rows"]]
    dates += list(remit_days)
    dates += [d for z in fx["ema"]["reasons"] if z["grp"] not in ("", "PR") for d in (z["first"], z["last"]) if d in remit_days]
    dates = [d for d in dates if d and (before is None or d <= before)]
    return max(dates) if dates else None


def _deadline(f: dict) -> tuple[str | None, str | None]:
    """The item's last date to act and its basis: the deadline it carries, else the payer's appeal window from its
    remittance (an item with no deadline of its own, such as a non-covered denial), else the first-filing limit."""
    if returned.approved_of(f):
        return None, None       # approved again: its payment is to come, so nothing is left to dispute by a day
    if f.get("appeal_deadline"):
        return f["appeal_deadline"], f.get("deadline_basis") or "the item's deadline"
    from .codes import appeal_rule, filing_rule, rule_at, rule_facts, window_end
    grp, kind = f.get("payer_group"), f.get("payer_kind")
    if f.get("payment_date") and f.get("signal") not in CLAIM_SIGNALS:
        r = rule_at(f["payment_date"], appeal_rule(grp, kind, **rule_facts(f)))      # the window before an effective date, if earlier
        return _add(f["payment_date"], r["days"]), r["label"] + ("" if r["verified"] else " (not confirmed against the payer's manual)")
    if f.get("service_date"):
        r = filing_rule(grp, kind, **rule_facts(f))
        return window_end(f["service_date"], r) or _add(f["service_date"], r["days"]), r["label"]
    return None, None


def _later(*dates: Any) -> str | None:
    got = [str(d)[:10] for d in dates if d]
    return max(got) if got else None


# --------------------------------------------------------------------------- the last day the money can be asked for
# One definition for every page and figure that dates an item (Work's soon and closed ranges and its sorts, Today's
# "closes in 7 days" and "lost to deadlines", Results' "at risk in the next 14 days" and "given up", the insights): our
# own target date (appeal_deadline) until it passes, then the last day state_of keeps the item open by (closes_on: the
# run's last_window, which counts the payer's own limit, legal_deadline, and every later window). An item past our target
# and inside a later window is the "last chance" (CRITIQUE_biller change 3): it closes on that window, it is at risk
# until then, it is never counted lost before it passes, and once it passes it closed that day (review e-1, uiv-m-1).
# The Work row's Due column names the nearest later window the item is open under (late_until and late_kind, the run's
# res["late_window"]: "Reopen by <date>"), the next deadline to act by; the money's last day is still the last window.
def last_day(appeal: Any, legal: Any, today: str, closes: Any = None) -> str | None:
    """The last day for one item, from its dates and the practice's day: our target (appeal) until it passes, then the
    last day any of its windows stays open (closes: the run's states.last_window date, which counts the payer's own limit
    and every later window state_of keeps the item in Work now by; legal on a store from before closes_on), whether that
    day is still ahead (the last chance: at risk, closing soon) or passed (the day the money was lost)."""
    a = str(appeal)[:10] if appeal else None
    later = max((str(x)[:10] for x in (legal, closes) if x), default=None)
    return later if (a and a < today and later and later > a) else a


def last_day_sql(today: str, alias: str = "", has_legal: bool = True, has_closes: bool = False) -> str:
    """The same as SQL over the findings table (`alias.` before the columns when given). `today` is written into the SQL,
    so it must be a date; a store without legal_deadline (has_legal false) or without closes_on (has_closes false) dates
    by what it has. An empty target reads as none, as in last_day."""
    a = f"{alias}." if alias else ""
    target = f"NULLIF({a}appeal_deadline, '')"
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(today or "")):
        return target
    parts = ([f"COALESCE({a}legal_deadline, '')"] if has_legal else []) + ([f"COALESCE({a}closes_on, '')"] if has_closes else [])
    if not parts:
        return target
    later = parts[0] if len(parts) == 1 else f"MAX({', '.join(parts)})"
    return f"(CASE WHEN {target} < '{today}' AND {later} > {target} THEN {later} ELSE {target} END)"


def longer_words(key: str, until: Any) -> str:
    """A longer window (codes.LONGER_WINDOWS) as every page, the export and Ask say it: 'Past the 180 days Aetna gives most plans.
    If this plan is fully insured, Aetna gives 2 years: until Mar 3, 2027. Check the plan first.'"""
    from . import codes
    w = codes.LONGER_WINDOWS[key]
    return f"Past {w['past']}. If {w['if']}, {w['gives']}: until {day(until)}. Check {w['check']} first."


def longer_open(item: dict, today: str) -> dict | None:
    """The longer window detection kept beside the item (findings.longer_until and longer_kind: longer_applies says for which),
    while its last day is not past: {'until', 'kind', 'process', 'name', 'words', 'how'}, else None. Whatever the item's state: the letter's checks
    read it on an item a person Started."""
    from . import codes
    until, key = str(item.get("longer_until") or "")[:10], str(item.get("longer_kind") or "")
    w = codes.LONGER_WINDOWS.get(key)
    if not w or not until or until < today:
        return None
    return {"until": until, "kind": key, "process": w["process"], "name": w["name"], "words": longer_words(key, until), "how": w["how"]}


def longer_mark(item: dict, today: str) -> dict | None:
    """An expired item's mark: a longer window of its payer's may still cover it (longer_open), so a person checks the plan before
    the money is given up. The one reading of the lists, the drawer, the export and Ask (longer_sql is the same in SQL). `item`
    carries its state as the lists read it: once a person starts, sends, lets go or closes it, it is not expired, nor marked."""
    return longer_open(item, today) if item.get("work_state") == "expired" else None


def longer_step(mark: dict) -> str:
    """What to do on a marked item (longer_mark), its check first: 'Check the plan first. Past the 180 days Aetna gives most plans. If
    this plan is fully insured, Aetna gives 2 years: until Mar 3, 2027.' The drawer's next step, the export's What to do and Ask's."""
    from . import codes
    check = f"Check {codes.LONGER_WINDOWS[mark['kind']]['check']} first."
    return f"{check} {mark['words'].removesuffix(check).strip()}"


def under_longer(item: dict, today: str) -> dict:
    """The item as its letter reads it once a person has checked that the longer window covers it: past every window its remittance
    proves and inside the longer one (longer_open), it is open under that window, as the next analysis will store it after their
    Started (open_late with that window's day and kind). Any other item as it is."""
    got = longer_open(item, today)
    shut = str(item.get("closes_on") or item.get("appeal_deadline") or "")[:10]
    if not got or shut >= today:
        return item
    return dict(item, work_state="work_now", state_rule="open_late", late_until=got["until"], late_kind=got["process"], closes_on=got["until"])


def longer_taken(item: dict) -> bool:
    """Whether a person Started or Sent, since the newest analysis, an item that analysis had marked (longer_mark): with its words before
    them they checked the plan, so the send does not ask again, and until the next analysis (took_longer) its row is dated by that window.
    `item` carries its state as the lists read it: one still filed as expired was taken up by nobody, whatever its status says (a
    Started the run handed on from a claim's chase). Any other item Sent once its windows had closed went past that question."""
    if item.get("status") not in ("in_progress", "appealed") or not item.get("longer_until"):
        return False
    if item.get("state_rule") in LONGER_RULES:
        return item.get("work_state") != "expired"
    shut = str(item.get("closes_on") or item.get("appeal_deadline") or "")[:10]
    return item["status"] == "appealed" and bool(shut) and _pday(item.get("status_changed_at")) > shut


def longer_worked(item: dict) -> dict | None:
    """The longer window an item is worked under (took_longer as the analysis stored it, or under_longer): codes.LONGER_WINDOWS'
    entry with its last day ('until'), so that its letter says which window it goes under. None for any other item."""
    from . import codes
    w, until = codes.LONGER_WINDOWS.get(str(item.get("longer_kind") or "")), str(item.get("late_until") or "")[:10]
    if not w or not until or until != str(item.get("longer_until") or "")[:10]:
        return None             # (every other window the item holds ends before the longer one: _decide)
    return dict(w, until=until)


def longer_sql(state: str, today: str, cols: set[str]) -> str:
    """longer_mark as SQL over the findings table: `state` is the item's state as the lists read it (an expression), `cols` the table's
    columns (a store analysed before the mark holds none). `today` is written into the SQL, so it must be a date."""
    from . import codes
    if not {"longer_until", "longer_kind"} <= set(cols) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(today or "")):
        return "0"
    keys = ",".join(f"'{k}'" for k in sorted(codes.LONGER_WINDOWS))
    return f"({state} = 'expired' AND COALESCE(longer_until, '') >= '{today}' AND longer_kind IN ({keys}))"


def todo_sql(conn, today: str, alias: str = "") -> str:
    """'On Work now's to-do list' as SQL over the findings table, as the lists read it (api._state_sql's 'todo'), for the
    readers that count work by status: the state the newest run stored is Work now, or Waiting with its follow-up day
    come; or a person set the item's status after that run started (a To do or Started status is work now until the next
    run decides again). The caller keeps its own status condition (To do, Started). A store saved before states counts
    every such item, as the lists do. The weekly email and the deadline alert counted by status alone, so an item the
    rules had put in Waiting, Done or Expired was counted as due and still appealable (review E-3). `today` is written
    into the SQL, so it must be a date (else the follow-up part is left out)."""
    a = f"{alias}." if alias else ""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(findings)")}
    if "work_state" not in cols:
        return "1"
    parts = [f"COALESCE({a}work_state, 'work_now') = 'work_now'"]
    if "follow_up_on" in cols and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(today or "")):
        parts.append(f"(COALESCE({a}work_state, '') = 'waiting' AND COALESCE({a}follow_up_on, '') <> '' AND {a}follow_up_on <= '{today}')")
    if "status_changed_at" in cols and conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'detection_runs'").fetchone():
        anchor = conn.execute("SELECT MAX(started_at) FROM detection_runs").fetchone()[0]
        # the run's own timestamp, inlined only when it has a timestamp's shape (api._ANCHOR_RE)
        if isinstance(anchor, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[0-9T:.+Z -]{0,30}", anchor):
            parts.append(f"COALESCE({a}status_changed_at, '') > '{anchor}'")
    return "(" + " OR ".join(parts) + ")"


def _last_day_words(dbasis: str | None) -> dict:
    """What the later day beside our safe date is called: the payer's own limit where a source says it, a day it may still take the
    request until where the deadline's basis says no source confirms it (story._later_day says the same in the page's step)."""
    if "not confirmed" in str(dbasis or ""):
        return {"what": "the last day the payer may still take it", "basis": "the last day the payer may still take it, which no source confirms"}
    return {"what": "the payer's own limit", "basis": "the payer's own limit for the same request"}


def windows(f: dict, deadline: str | None = None, dbasis: str | None = None, fx: dict | None = None) -> list[dict]:
    """Every window the item can still be worked in, by date: {'what', 'date', 'basis', 'process', 'own'}. process: what
    the window is for ('appeal': a dispute or appeal to the payer, 'corrected': a corrected claim, 'reopening': a Medicare
    reopening of a clerical error, 'first_filing': a claim no payer has). own: the item's own deadline, or the payer's own
    limit for the same request (legal_deadline). The others:
      the payer's dispute window from the remittance, with its own limit (codes.appeal_rule, codes.legal_deadline), for
          every denial and short payment, a correct-and-resubmit item too (Humana's 18 months behind its 1-year corrected
          claim, C21 and C25); never for a claim forwarded to another carrier (CO-B11: the first payer denied nothing).
          A payer that counts from the original determination ("original", "initial" in its rule) counts from the first
          denial of the same service with the same reason (fx: the item's facts), never from a later repeat of it. Any
          other payer counts a denial from its newest whole-claim denial of the item's services since, the claim sent
          again and denied again, which the item carries (answered_again)
      the corrected-claim clock (codes.corrected_rule) where the route can be a corrected claim: an authorization number,
          a modifier, a code, missing information, whatever the item's own step adds to the claim
      a Medicare reopening, one year from the remittance, where the fix can be clerical (medicare_reopening): a code or
          modifier, a diagnosis (a medical-necessity denial, C24), a remark naming a missing or invalid code (C59), whatever
          the item's own step adds to the claim (answer_steps.clerical); never a medical-necessity decision made on the
          records or on Medicare's review of a claim it had paid (K6)
          (a claim Medicare returned as unprocessable has neither a dispute window nor a reopening: unprocessable)
      the first-filing limit of a claim no payer answered, and, for one sent on time, the time to send it again with proof
          of that send (codes.unanswered_until): none of the payer's own windows has started
    The item expires the day after the latest of them (no grace in the work queue). 'longer' on one of them: a longer window its
    rule names and the remittance cannot confirm (codes.longer_window). It is no window of the item and moves no date; decide
    marks an expired item with it."""
    from . import codes
    if deadline is None and dbasis is None:
        deadline, dbasis = _deadline(f)
    sig, cat = f.get("signal") or "", f.get("category") or ""
    grp, kind = f.get("payer_group"), f.get("payer_kind")
    carc = str(f.get("carc") or "")
    process = "first_filing" if sig in CLAIM_SIGNALS else ("corrected" if f.get("actionable") == "correct_and_resubmit" else "appeal")
    out: list[dict] = []
    if deadline:
        out.append({"what": "the item's deadline", "date": str(deadline)[:10], "basis": dbasis, "process": process, "own": True})
    if f.get("another_plans"):
        return out                      # (a claim another plan has to get: the refusing payer made no decision to dispute, decide)
    legal = str(f.get("legal_deadline") or "")[:10]
    # the payer's last day is another request's limit (detect._dated's legal_route, or for an item analysed before detection
    # kept it, the dispute window dispute_after_correction works out as detection does): a later window of its own route
    later = legal_route(f)
    disp = None if later else dispute_after_correction(f, deadline)
    if legal and (not deadline or legal > str(deadline)[:10]) and later:
        # the payer's last day is its corrected-claim limit past the appeal window, or its window to dispute the answer past
        # the corrected-claim limit (detect._dated): a later window of its own route, never more time for the item's own
        # request; that request's own last day, where later than the date shown, is the item's
        own = str(later.get("own_limit") or "")[:10]
        if own and (not deadline or own > str(deadline)[:10]):
            out.append({**_last_day_words(dbasis), "date": own, "process": process, "own": True})
        what = "the payer's dispute window" if later.get("process") == "appeal" else "the corrected-claim limit"
        out.append({"what": what, "date": legal, "basis": later.get("basis") or dbasis, "process": later["process"], "own": False})
    elif disp:
        # the day detection kept beside a corrected claim's limit is the payer's dispute window's, a later route, never the
        # corrected claim's own last day (the judge's reads of 11 Dec 2026: Humana's 18 months behind its corrected-claim year)
        r = codes.appeal_rule(grp, kind, **codes.rule_facts(f))
        out.append({"what": "the payer's dispute window", "date": disp, "basis": codes.rule_at(f.get("payment_date"), r)["label"],
                    "process": "appeal", "own": False})
    elif legal and (not deadline or legal > str(deadline)[:10]):
        out.append({**_last_day_words(dbasis), "date": legal, "process": process, "own": True})
    pay = f.get("payment_date")
    money = cat in MONEY or sig == "EMA_DENIED"
    forwarded = carc == "B11" or sig == "FORWARDED_TO_CARRIER"
    facts = codes.rule_facts(f)             # which plan of the group (the plan's or payer's name, the reason, paid or not)

    def named(rule: dict, start: Any) -> dict:
        got = codes.longer_window(rule, start, grp, kind, signal=sig, category=cat, service_date=f.get("service_date"), **facts)
        return {"longer": got} if got else {}

    def open_to(rule: dict, start: Any) -> dict:
        # a limit nobody confirmed is a guess: it closes nothing before a year from the day it counts from (usual_window)
        until = codes.unconfirmed_until(start, rule) if sig not in WINDOWED_CONTRACT else None
        return {"usual": until} if until else {}
    stay = _ev(f).get("stays") if sig == "SECONDARY_NOT_BILLED" else None
    if stay and out:
        # a second payer's share has its own day alone (OWN_RULES), that payer's limit for a claim it gets second; what keeps it open past
        # that day detection worked out with it (usual_limit.stays)
        out[0].update({"usual": stay["until"], "process": "first_filing", **({"had_it": True, "guess": stay["guess"]} if stay["why"] == usual_limit.HAD_IT else {})})
    if deadline and (sig in WINDOWED_CONTRACT or sig == "TAKEBACK"):
        # a contract question and a payment taken back have no dispute window of their own here: that rule set the item's day
        r = codes.appeal_rule(grp, kind, **facts)
        out[0].update({**named(r, pay), **open_to(r, pay)})
    if pay and money and sig not in CLAIM_SIGNALS and sig not in OWN_RULES and not forwarded:
        r = codes.appeal_rule(grp, kind, **facts)
        # a payer that takes no appeal of an ordinary denial (Kentucky Medicaid, 907 KAR 1:671) has no dispute window for it:
        # its corrected or new claim's limit is the window
        # A claim traditional Medicare returned as unprocessable has none either: no determination was made (unprocessable)
        no_appeal = (bool(r.get("no_appeal")) or unprocessable(f)) and sig != "TAKEBACK"
        start = first_denial(fx, r) if fx is not None else None
        start = start if start and start < str(pay)[:10] else pay
        # the claim sent again and denied again by a payer whose window runs from each remittance: from that answer, by the
        # rule of the product that gave it (DN3)
        again, ra = again_answer(fx, r, facts)
        start = again or start
        rw = ra if again else r
        d = None if no_appeal and rw is r else _later(codes.window_end(start, rw), codes.legal_deadline(start, rw))
        if d:
            at = start
            if sig == "EMA_DENIED" and deadline:
                # EMA alone shows this denial: its item counts from EMA's posting less the payer's usual delay
                # (ema_checks.denial_window), and so does a longer window, or the day shown would be too late
                at = min(str(start)[:10], _add(deadline, -int(codes.rule_at(start, rw)["days"])) or str(start)[:10])
            # the label of the rule the window was counted by (before an effective date, the one before it); 'again': the day
            # of the later answer it is counted from
            out.append({"what": "the payer's dispute window", "date": d, "process": "appeal", "own": False,
                        "basis": codes.rule_at(start, rw)["label"]
                        + (f". Counted from the payer's answer of {day(again)} to the claim sent again" if again else ""),
                        **({"again": again} if again else {}),
                        # (another product of the payer answered since: its rule is that product's, so nothing longer is read from it)
                        **(named(rw, at) if rw is r else {}), **open_to(rw, at)})
        cr = None
        unnamed = False
        if sig == "BUNDLED_IN_PART":
            from . import part_cut
            unnamed = part_cut.clerical(f)          # a modifier the claim lacked, or may have lacked: a corrected claim can add it
        elif kind != "medicare":
            from .answer_steps import clerical
            unnamed = clerical(f, fx)               # (the same of every line whose own step adds one)
        if kind != "medicare" and (no_appeal or f.get("actionable") == "correct_and_resubmit" or sig in CORRECTABLE_SIGNALS or carc in AUTH_CARCS
                                   or unnamed):
            cr = codes.corrected_rule(grp, kind, f.get("rarc"), sig, carc, **facts)
            if cr and fx is not None:
                from . import stakes
                if stakes.auth_on_claim(fx):
                    cr = None           # every claim sent carried an authorization number: a corrected claim adds nothing (P6)
            from . import surgery_package
            if cr and not no_appeal and not cr.get("resubmit_denials") and surgery_package.nothing_to_correct(f):
                cr = None               # nor for a visit whose claim names the other problem and carries its modifier (detect._dated)
        elif kind != "medicare" and (cat == "denial" or sig == "EMA_DENIED" or int(f.get("paid_cents") or 0) <= 0):
            # a payer that wants a denial its claim information caused corrected and sent again as a new claim before any review
            # (Indiana Medicaid, IHCP 'For Claim Denials'): that window is open whatever the item's route (deadlines review r2-6).
            # A whole-claim denial is a denial whatever its claim's paid amount reads
            cr = codes.corrected_rule(grp, kind, f.get("rarc"), sig, carc, **dict(facts, paid=False))
            cr = cr if cr and cr.get("resubmit_denials") else None
        if cr:
            d = _later(*codes.corrected_window(cr, f.get("service_date"), pay))
            if d:
                # (the limit counts from the visit for a payer that says so, and so does the year a guessed one leaves open)
                out.append({"what": "the corrected-claim limit", "date": d, "basis": cr["label"], "process": "corrected", "own": False,
                            **named(cr, pay), **open_to(cr, f.get("service_date") if cr.get("clock") == "dos" else pay)})
        if medicare_reopening(f, fx):
            # the year runs from the answer of the claim that is reopened: a modifier that belongs on the day's other claim is asked
            # for there (24 Dec 2026)
            other = None
            if sig == "BUNDLED_IN_PART":
                other = part_cut.reopened_from(f)
            out.append({"what": "a Medicare reopening", "date": _add(other or pay, REOPENING_DAYS), "process": "reopening", "own": False,
                        "basis": "Medicare reopening of a clerical error, within one year of the remittance (42 CFR 405.980)"
                                 + (f". The claim to reopen is the other one, answered on {day(other)}" if other else "")})
    if sig in CLAIM_SIGNALS and f.get("service_date"):
        r = codes.filing_rule(grp, kind, **facts)
        d = _later(codes.window_end(f["service_date"], r), codes.legal_deadline(f["service_date"], r)) or _add(f["service_date"], r["days"])
        out.append({"what": "the first-filing limit", "date": d, "basis": r["label"], "process": "first_filing", "own": False,
                    **named(r, f["service_date"]), **open_to(r, f["service_date"])})
        if sig == "NO_ANSWER" and _ev(f).get("proof_until"):
            # dated by its first-filing limit while that is ahead (unanswered.nearest_day): it stays open as long as before
            out.append({"what": codes.UNANSWERED_WHAT, "date": str(_ev(f)["proof_until"])[:10], "basis": codes.UNANSWERED_BASIS,
                        "process": "first_filing", "own": False})
        if sig == "NO_ANSWER" and _ev(f).get("file_by") and not _ev(f).get("never_reached") and not _ev(f).get("charged"):
            # it went out on time, by a send on file (detect._open_claim_dates keeps 'file_by' for no other claim), and reached
            # the payer as far as anyone knows
            d = codes.unanswered_until(f["service_date"], codes.appeal_rule(grp, kind, **facts))
            if d:
                out.append({"what": codes.UNANSWERED_WHAT, "date": d, "basis": codes.UNANSWERED_BASIS, "process": "first_filing", "own": False})
    seen, uniq = set(), []
    for w in sorted((w for w in out if w.get("date")), key=lambda w: (w["date"], not w["own"])):
        if (w["what"], w["date"]) not in seen:
            seen.add((w["what"], w["date"]))
            uniq.append(w)
    return uniq


def dispute_after_correction(f: dict, deadline: str | None = None) -> str | None:
    """The payer's dispute window's last day where detection kept it beside a corrected claim's own limit, else None.
    detect._dated dates a denial fixed by a corrected claim by the payer's corrected-claim limit and keeps the later day
    a dispute of the payer's answer stays open until as the item's legal_deadline ("After that, a dispute of the payer's
    answer stays open until ..."): Humana's 18 months from its answer behind its corrected claim's year from the service.
    That day is the dispute's, a later route, never the corrected claim's own limit: past the corrected claim's limit only
    a dispute is left (the judge's reads of 11 Dec 2026). Only as detection dates it: a correct-and-resubmit item from a
    remittance, a payer other than traditional Medicare (an unprocessable claim has no appeal rights, and its other windows
    are its own) that takes disputes of an ordinary denial (never Kentucky Medicaid, 907 KAR 1:671), a corrected-claim
    rule of the payer's own that closes before it, and the stored day exactly the dispute's from the remittance. Where
    detection kept the route of that day (legal_route), its record answers: the dispute window's day for a corrected
    claim's item, None for an appeal's item that keeps a corrected-claim limit; the reading below is for an item analysed
    before detection kept it."""
    from . import codes
    if deadline is None:
        deadline = f.get("appeal_deadline")
    later = legal_route(f)
    if later:
        return str(later["date"])[:10] if later.get("process") == "appeal" and (
            not deadline or str(later["date"])[:10] > str(deadline)[:10]) else None
    legal = str(f.get("legal_deadline") or "")[:10]
    pay = str(f.get("payment_date") or "")[:10]
    sig, kind, grp = f.get("signal") or "", f.get("payer_kind"), f.get("payer_group")
    if (not legal or not pay or f.get("actionable") != "correct_and_resubmit" or kind == "medicare" or sig in CLAIM_SIGNALS
            or sig in OWN_RULES or sig == "TAKEBACK" or (f.get("category") or "") not in MONEY):
        return None
    if deadline and legal <= str(deadline)[:10]:
        return None
    facts = codes.rule_facts(f)
    rule = codes.appeal_rule(grp, kind, **facts)
    if rule.get("no_appeal") or legal != (codes.legal_deadline(pay, rule) or codes.window_end(pay, rule)):
        return None
    cr = codes.corrected_rule(grp, kind, f.get("rarc"), sig, str(f.get("carc") or ""), **facts)
    corrected = _later(*codes.corrected_window(cr, f.get("service_date"), pay)) if cr else None
    return legal if corrected and corrected < legal else None


def legal_route(f: dict) -> dict | None:
    """Where an item keeps another request's limit as its last day (detect._dated's 'legal_route'), that limit's facts:
    {'process', 'date', 'own_limit': the item's own request's last day or None, 'basis'}; None for any other item. An appeal's
    item may keep its payer's corrected-claim limit (process 'corrected': a year from the date of service beside a few months
    to appeal), and a corrected claim's item its payer's window to dispute the answer (process 'appeal': 18 months from the
    remittance beside a year from the date of service). Past the appeal window only a corrected claim can go, and past the
    corrected-claim limit only a dispute (the judge read of 11 Dec 2026: "the payer's own limit ... send it now" with an
    appeal, and with a corrected claim)."""
    later = _ev(f).get("legal_route")
    if not isinstance(later, dict):
        return None
    fix = f.get("actionable") == "correct_and_resubmit"
    if not ((later.get("process") == "corrected" and not fix) or (later.get("process") == "appeal" and fix and not no_appeal(f))):
        return None
    # only while the item's last day is that limit (an item dated again since keeps its own reading)
    return later if f.get("legal_deadline") and str(f["legal_deadline"])[:10] == str(later.get("date") or "")[:10] else None


def takeback_routes(f: dict, deadline: str | None = None) -> dict | None:
    """What can still go for a payment the payer took back, where its rule takes a corrected or new claim past its window to
    dispute the takeback (Kentucky Medicaid, codes' takeback_step; the owner's decision of 22 Dec 2026, question 1):
    {'dispute': the day to dispute it by, 'dispute_last': the last day the payer hears a dispute, 'claim': the last day for
    the claim, 'basis': the rule that says so}. None for any other item, or while the two windows are not told apart (the
    dispute's outlasts the claim's: it is then the item's only window)."""
    later = legal_route(f) if f.get("signal") == "TAKEBACK" else None
    if not later or later.get("process") != "corrected":
        return None
    due = str(deadline or f.get("appeal_deadline") or "")[:10] or None
    return {"dispute": due, "dispute_last": _later(due, later.get("own_limit")), "claim": str(later["date"])[:10], "basis": later.get("basis")}


def _takeback_work(f: dict, today: str, deadline: str | None) -> str | None:
    """The work a takeback with two windows takes on `today`, in a sentence's words after what happened (takeback_routes):
    while the dispute is open, both requests with their days; past it, the claim alone and the day the dispute closed. None
    for a takeback with its payer's one window."""
    r = takeback_routes(f, deadline)
    if not r:
        return None
    if r["dispute"] and today <= r["dispute"]:
        return f": find out why, then dispute it by {day(r['dispute'])}, or send a corrected or new claim by {day(r['claim'])}"
    if r["dispute_last"] and today <= r["dispute_last"]:
        return (f": find out why, then dispute it now (its last day is {day(r['dispute_last'])}), or send a corrected or new claim by "
                f"{day(r['claim'])}")
    return (f". The window to dispute it closed on {day(r['dispute_last'])}: find out why, then send a corrected or new claim by "
            f"{day(r['claim'])}")


def taken_part_left(ev: dict) -> str:
    """What a payment taken back in part leaves of the payer's usual amount, in a sentence's words (evidence taken_part:
    detect._emit_taken_in_part). What is left counts from what the payment allowed, so the patient's share is in it, and so is
    what the payer's other payments of the service leave: each is named where there is any. So is what a larger recoupment took of
    the same payment, which has an item of its own."""
    more = int(ev.get("on_a_listing_cents") or 0)
    besides = f", before the {usd(more)} it took besides (an item of its own)" if more > 0 else ""
    if ev.get("second_payer"):
        # (a second payer owes the share the first one left: what is left is measured by that, never by a price of its own)
        return f"{usd(ev.get('left_cents'))} of the {usd(ev.get('share_cents'))} {group_words(ev.get('first_payer'), 'the first payer')} left the patient{besides}"
    in_it = [w for w, k in (("the patient's share", "patient_share_cents"), ("its other payment of the service", "other_left_cents"))
             if int(ev.get(k) or 0) > 0]
    return (f"{usd(ev.get('left_cents'))}{', with ' + ' and '.join(in_it) + ' in it,' if in_it else ''} of the {usd(ev.get('usual_cents'))} "
            f"it usually allows{besides}")


def taken_part_words(f: dict) -> str | None:
    """What the payer did with a payment it took back in part, as the item's state and its story say it: what was paid and when,
    how much was taken and when, what that leaves and what it usually allows. None for a payment taken back whole."""
    ev = _ev(f)
    if not ev.get("taken_part"):
        return None
    tb = ev.get("taken_back") or {}
    role = " as second payer" if ev.get("second_payer") else ""
    if kept_on_its_check(f):
        return (f"{whose(payer_words(f, 'The payer'))} remittance of {day(tb.get('date'))} says it paid {usd(ev.get('paid_cents'))}{role}, but it kept "
                f"{usd(ev.get('taken_cents'))} of that back on the same check, which leaves {taken_part_left(ev)}")
    return (f"{payer_words(f, 'The payer')} paid {usd(ev.get('paid_cents'))}{role} on {day((tb.get('paid') or {}).get('date'))} and took back "
            f"{usd(ev.get('taken_cents'))} of it on {day(ev.get('taken_on') or tb.get('date'))}, which leaves {taken_part_left(ev)}")


def kept_on_its_check(f: dict) -> bool:
    """Whether the very check that says it paid kept that money back (detect._kept_beside), so that none of it ever came. The insurer counts the
    claim as paid before, by a check nobody here knows of: that one is to be asked for first."""
    return f.get("signal") == "TAKEBACK" and bool((_ev(f).get("taken_back") or {}).get("same_check"))


# what a person does about a payment taken back, as the evidence names it: the claim sent again or billed to the right payer, and
# the takeback disputed. A call or a portal check has a rule of its own (settled.takeback_call_pending)
TAKEBACK_CLAIMS = ("resubmitted", "corrected", "secondary")
TAKEBACK_WORK = TAKEBACK_CLAIMS + ("appeal", "reprocess", "records", "sent", "fax")


def takeback_limit(f: dict, kind: str | None, today: str, deadline: str | None) -> str | None:
    """The day a service taken back can last be worked in the way `kind` works it: the claim's own limit for a claim sent again or
    billed to the right payer, and for anything else once the window to dispute the takeback has closed (takeback_routes); else
    the item's own deadline."""
    routes = takeback_routes(f, deadline)
    return routes["claim"] if routes and (kind in TAKEBACK_CLAIMS or today > str(routes["dispute_last"] or "")) else deadline


def _takeback_worked(res: dict, fx: dict, ev: list, manual: list, today: str, deadline: str | None, put) -> dict | None:
    """A payment taken back that somebody worked since: the claim went again (an 837, EMA's claim-status export, the payer's
    received date, a claim action or a billing note), or the takeback was disputed. The item waits for the payer's answer and is
    then a follow-up with it, as a denial's work is (_follow), never "find out why" once more: until this rule an item that asked
    for a corrected claim stayed in Work now for as long as that claim could go, sent or not (the review of release 3). Its newest
    dated work decides, a claim followed up inside the claim's own limit, a dispute inside the dispute's; a call after it holds
    the item as long as it would hold a denial. None where nothing was done since the day the payer took the money, and for work
    already on EMA's first report before that day."""
    f = fx["item"]
    took = str(f.get("payment_date") or "")[:10]
    seen = [e for e in _work_seen(f, ev, manual)[0] if not e.get("crossover")
            and (str(e.get("date") or "")[:10] >= took or e.get("before_answer"))]
    known = [e for e in seen if e["kind"] in TAKEBACK_WORK]
    if not known:
        return None
    last = max([e for e in known if e.get("dated_by") != "first_report"] or known, key=lambda e: (e.get("date") or "", e["source"]))
    later = [e for e in seen if (e.get("date") or "") > (last.get("date") or "") and e["kind"] == "call"]
    fus = max((e.get("follow_up") or "" for e in seen if e["kind"] == "follow_up"), default="") or None
    # EMA's posting of the takeback, often days after it, is money gone, never an answer to the claim sent since
    came = dict(fx, ema=dict(fx["ema"], pays=[p for p in fx["ema"]["pays"] if (p["cents"] or 0) >= 0]))
    return _follow(res, came, ev, last.get("date"), _WORK_OF.get(last["kind"], "appeal"), last["text"], today,
                   takeback_limit(f, last["kind"], today, deadline), confirmed=bool(last.get("confirmed")), conflict="", person=False,
                   put=put, ev_row=last, ema_follow=fus, later=later)


def row_legal(f: dict) -> str | None:
    """The payer's own limit for the item's own request, as a row names it beside our target (the Work row's Due cell, the
    export's File by, Ask's Due words): legal_deadline, or, where that column keeps another request's later limit
    (legal_route), the item's own request's last day (own_limit, None for none), as _decide reads it. An appeal past its own
    last day cannot go, whatever later limit a corrected claim keeps: the row read the corrected-claim limit as the appeal's
    and said "Appeal by Apr 1, 2027, last chance" while the drawer said Sep 12 (the release review, story_export-1). A row
    read without its evidence (a list's) already carries this day (row_legal_sql). The money's last day is still the later
    limit (closes_on, last_day). None on the question on a drug billed at a token charge: its pages are dated by the next of its
    claims to close (token_drug.next_day), and the limit it holds is its last claim's."""
    if f.get("signal") == token_drug.SIGNAL:
        return None
    later = legal_route(f)
    return (str(later.get("own_limit") or "")[:10] or None) if later else f.get("legal_deadline")


def row_legal_sql(alias: str = "") -> str:
    """row_legal as SQL over the findings table, for the lists and the exports, whose rows carry no evidence (`alias.` before
    the columns when given). Only a row whose evidence names a route is parsed. A payer that takes no appeal never has a
    dispute route stored (detect._dated), so legal_route's no_appeal test needs no SQL of its own. SQLite 3.40's functions
    only (json_extract, json_valid, instr)."""
    a = f"{alias}." if alias else ""
    r = f"json_extract({a}evidence, '$.legal_route"
    return (f"(CASE WHEN {a}signal = '{token_drug.SIGNAL}' THEN NULL WHEN instr({a}evidence, '\"legal_route\"') > 0 AND json_valid({a}evidence) "
            f"AND substr({r}.date'), 1, 10) = substr({a}legal_deadline, 1, 10) "
            f"AND (({r}.process') = 'corrected' AND COALESCE({a}actionable, '') <> 'correct_and_resubmit') "
            f"OR ({r}.process') = 'appeal' AND COALESCE({a}actionable, '') = 'correct_and_resubmit')) "
            f"THEN NULLIF(substr(COALESCE({r}.own_limit'), ''), 1, 10), '') ELSE {a}legal_deadline END)")


def post_payment_review(fx: dict | None) -> bool:
    """The item's own payer paid its line, then reversed that payment on or before the item's answer: the item is the
    payer's re-adjudication of a paid claim (a post-payment review), never a clerical error. False without the facts."""
    if not fx:
        return False
    f = fx["item"]
    pay, grp = str(f.get("payment_date") or "")[:10], f.get("payer_group")
    return any(x["status"] == "22" and (x["paid"] or 0) < 0 and pay and str(x["date"] or "")[:10] <= pay
               and _same_payer(row_group(x)[0], grp) for x in fx["r835"]["rows"])


def unprocessable(f: dict) -> bool:
    """Whether the item is a claim traditional Medicare returned as unprocessable, dated by its new claim's limit (detection
    reads MA130 on the line and on its claim: codes.CORRECTED_RULES). Medicare made no determination on such a claim (42 CFR
    405.926(s)): there is nothing to redetermine or reopen, only a new claim within a year of the service. The read of 24
    Dec 2026: a service refused that way seven times stood in Work now two months past that year, under a dispute window
    it never had."""
    return f.get("payer_kind") == "medicare" and "MA130" in str(f.get("deadline_basis") or "")


def medicare_reopening(f: dict, fx: dict | None = None) -> bool:
    """Whether a Medicare reopening of a clerical error (42 CFR 405.980, a year from the remittance) can fix the item: a code
    or modifier (MEDICARE_CLERICAL_SIGNALS, the claim-level CARCs, and every line whose own step adds one the claim lacked:
    answer_steps.clerical), a remark naming a missing or invalid code or diagnosis (CLERICAL_RARCS, C59), and a
    medical-necessity denial whose cause can be a wrong diagnosis (C24). Never a medical-
    necessity denial decided on the records (RECORDS_REVIEW_RARCS, RECORDS_REVIEW_CARCS) or on Medicare's review of a claim
    it had paid (post_payment_review): a reopening takes no records, so only the redetermination fits those (K6). Never a
    claim Medicare returned as unprocessable (unprocessable): it is corrected by a new claim alone."""
    from . import codes
    if f.get("payer_kind") != "medicare" or unprocessable(f):
        return False
    sig, carc = f.get("signal") or "", str(f.get("carc") or "")
    rarcs = {x.strip() for x in str(f.get("rarc") or "").split(",") if x.strip()}
    if fx is not None:
        rarcs |= {str(c).strip() for x in own_rows(fx) for c in x.get("rmk") or []}
    if sig == "DENIED_MEDICAL_NECESSITY":
        return not (rarcs & RECORDS_REVIEW_RARCS or carc in RECORDS_REVIEW_CARCS or post_payment_review(fx))
    if sig == "BUNDLED_IN_PART":
        from . import part_cut
        return part_cut.clerical(f)         # the pair billed with its modifier is a dispute, never a clerical error
    if sig in codes.MEDICARE_CLERICAL_SIGNALS or carc in codes.MEDICARE_CLERICAL_CARCS or rarcs & CLERICAL_RARCS:
        return True
    from .answer_steps import clerical
    return clerical(f, fx)                  # what the item's own step asks Medicare to add to the claim


def first_same_denial(fx: dict | None) -> str | None:
    """The day the item's own payer first answered its service with $0 and the item's reason (a standing line answer), or
    None: the denial the item repeats when the payer answered a resend the same way since."""
    if not fx:
        return None
    f = fx["item"]
    carc, pay = str(f.get("carc") or ""), str(f.get("payment_date") or "")[:10]
    if not carc or not pay:
        return None
    days = sorted(x["date"] for x in standing_rows(fx["r835"]["rows"]) if x.get("line_key") and (x["paid"] or 0) <= 0 and x["date"]
                  and x["date"] <= pay and _same_payer(row_group(x)[0], f.get("payer_group")) and any(c == carc for _g, c, _a in x["adj"]))
    return days[0] if days else None


def first_denial(fx: dict | None, rule: dict) -> str | None:
    """The first $0 answer of the item's service by the same payer, when the payer's window runs from the original
    determination (its rule says "original" or "initial"); else None. An answer counts when it gave the item's own reason,
    or when it answered the item's own claim (the same payer claim number, or the same claim id received the same day),
    whatever its reason: the payer's reprocessing of a claim it already answered is no new original determination (the
    judge's reads of 11 Dec 2026: a denial reprocessed under another reason was kept open for 18 months from the
    reprocessing). A claim the payer received again (a corrected claim answered as a claim of its own) is its own."""
    if not fx or not re.search(r"\b(original|initial)\b", str(rule.get("label") or ""), re.I):
        return None
    f = fx["item"]
    carc = str(f.get("carc") or "")
    pay = str(f.get("payment_date") or "")[:10]
    mine = own_rows(fx)
    numbers = {x["pccn"] for x in mine if x.get("pccn")}
    received = {(x["pcn"], x["received"]) for x in mine if x.get("pcn") and x.get("received")}

    def same_claim(x: dict) -> bool:
        return bool(x.get("pccn") and x["pccn"] in numbers) or (x.get("pcn"), x.get("received")) in received
    days = sorted(x["date"] for x in standing_rows(fx["r835"]["rows"]) if x.get("line_key") and (x["paid"] or 0) <= 0 and x["date"]
                  and x["date"] < pay and _same_payer(row_group(x)[0], f.get("payer_group"))
                  and (not carc or same_claim(x) or any(c == carc for _g, c, _a in x["adj"])))
    return days[0] if days else None


def answered_again(fx: dict | None, rule: dict) -> str | None:
    """The day the same payer last denied the item's services as a whole claim (claim status 4) after the item's own
    answer: the claim sent again, under the bill's next claim id or its own, and denied again (again_answer, which also
    gives the rule that answer is counted by). None when there is none."""
    return again_answer(fx, rule)[0]


_FROM_FIRST = re.compile(r"\b(original|initial)\b", re.I)


def again_answer(fx: dict | None, rule: dict, facts: dict | None = None) -> tuple[str | None, dict]:
    """The day the same payer last denied the item's services as a whole claim (claim status 4) after the item's own
    answer, and the appeal rule that answer's window is counted by: the claim sent again, under the bill's next claim id or
    its own, and denied again. Detection lists one payer's repeated denials of a bill once, on the item that already carries
    them (a whole claim's denial, or the line's own denial the new one is folded into: denied again as a line), and the
    payer's window runs from each remittance, so that answer opens a window of its own, as it does when the newest
    submission carries the claim. Without it the item expired by its first answer's window while the new one was open, and
    the audit counted the money nobody worked (DN3). Only an item whose own answer paid nothing on its service: a whole
    claim's denial (any answer of its services, lines or none), or a line's denial (a line of its service): a line the payer
    paid keeps its payment's window. The same payer is the item's payer group, or the payer id (else the payer's name) of
    the item's own answer, as detection groups a bill's denials (run_claim_rules): the same payer id answering as another of
    its products (a Medicare Advantage plan) is the same payer, and its answer is counted by that product's own rule (`rule`
    is the item's; `facts` the item's plan facts, codes.rule_facts), as the audit dates it. A reversal, another payer's
    answer and a claim the payer processed since (a line's own item carries that one, or a payment settles it) date nothing.
    None for a payer whose window runs from its original or initial determination (first_denial); for another product's
    answers whose rule does, the first of them. (None, rule) when there is none."""
    if not fx:
        return None, rule
    f = fx["item"]
    line = bool(f.get("line_key"))
    if f.get("signal") != "CLAIM_DENIED_UNPAID" and not (line and f.get("category") == "denial" and int(f.get("paid_cents") or 0) <= 0):
        return None, rule
    pay = str(f.get("payment_date") or "")[:10]
    rows = fx["r835"]["rows"]
    who = lambda x: x.get("payer_id") or x.get("payer")      # noqa: E731  (run_claim_rules' payer: its id, else its name)
    mine = {who(x) for x in rows if who(x) and ((line and x.get("line_key") == f["line_key"])
                                                or (not line and f.get("claim_key") and x.get("claim_key") == f["claim_key"]))}
    grp = f.get("payer_group")
    own, other = [], {}
    for x in rows:
        d = str(x.get("date") or "")[:10]
        if x["status"] != "4" or not d or d <= pay or not (x.get("line_key") or not line):
            continue
        g = row_group(x)[0]
        if _same_payer(g, grp):
            own.append(d)
        elif who(x) in mine:
            other.setdefault(row_group(x), []).append((d, x))
    if own and not _FROM_FIRST.search(str(rule.get("label") or "")):
        best = (max(own), rule)
    else:
        best = (None, rule)
    if other:
        from . import codes
        base = dict(codes.rule_facts(f) if facts is None else facts, plan=None)
        for (g, k), xs in other.items():
            x = max(xs, key=lambda t: t[0])[1]
            r = codes.appeal_rule(g, k, **dict(base, payer_name=x.get("payer"), payer_id=x.get("payer_id"), cfi=x.get("cfi")))
            if r.get("no_appeal"):
                continue                # that product takes no appeal of the denial: it opens no dispute window
            d = min(t[0] for t in xs) if _FROM_FIRST.search(str(r.get("label") or "")) else max(t[0] for t in xs)
            if best[0] is None or d > best[0]:
                best = (d, r)
    return best


def last_window(f: dict, deadline: str | None = None, dbasis: str | None = None, wins: list | None = None) -> dict | None:
    """The window that closes last (windows()), or None when the item has no date at all. The item's own deadline wins a
    tie, so the basis named is the one the item was dated by."""
    wins = windows(f, deadline, dbasis) if wins is None else wins
    if not wins:
        return None
    top = max(w["date"] for w in wins)
    return next((w for w in wins if w["date"] == top and w["own"]), None) or next(w for w in wins if w["date"] == top)


def _last_window(f: dict, deadline: str | None, fx: dict | None = None) -> str | None:
    """The last day any window is open (last_window's date), from the item's facts when given (medicare_reopening reads
    a post-payment review on them)."""
    w = last_window(f, deadline, f.get("deadline_basis"), windows(f, deadline, f.get("deadline_basis"), fx) if fx is not None else None)
    return w["date"] if w else deadline


def _search_ends(fx: dict) -> str | None:
    """The last day the payer that refused a claim as another plan's can still be asked about it (its last window of any kind): while nobody
    knows the right plan, the search for it ends there. Read from that payer's own day, whichever day a run has dated the item by since."""
    from .answer_steps import refusers_day
    own, words = refusers_day(fx["item"])
    at = dict(fx["item"], appeal_deadline=own, deadline_basis=words)
    # (a window nobody confirmed ends no search before its year: usual_limit)
    return max((d for d in (_last_window(at, own, fx), *(w.get("usual") for w in windows(at, fx=fx))) if d), default=None)


def likely_paid_hint(hint: dict | None) -> bool:
    """The archive rules found a payment they cannot prove pays this service (a 'likely' done, or a second payer that
    probably paid): the item is checked first and never appealed in bulk (orchestrator decision 4)."""
    return bool(hint) and ((hint.get("state_hint") == "done" and hint.get("strength") != "proven")
                           or hint.get("reclass") == "secondary_paid")


def medicare_held(f: dict, fx: dict, ev: list) -> str | None:
    """Why traditional Medicare's denial is not reopened by the Medicare rule of _follow although another payer answered:
    'decided' when a decision not to appeal is on file (EMA's billing note, from the remittance on: a person's decision,
    never overwritten by a rule), 'reprocessed' when Medicare reversed the line since its remittance (the denial no longer
    stands; amendment 14: a line the payer reprocessed is never appealed), 'likely_paid' when the archive found a payment
    it probably had (orchestrator decision 4). None when nothing holds it (review 2, saved-1)."""
    pay_day = f.get("payment_date") or ""
    grp = f.get("payer_group")
    if any(e.get("kind") == "no_appeal" and (e.get("date") or "") >= pay_day for e in ev):
        return "decided"
    if any(x["status"] == "22" and (x["date"] or "") > pay_day and _same_payer(row_group(x)[0], grp) for x in fx["r835"]["rows"]):
        return "reprocessed"
    if likely_paid_hint(_archive_hint(f)):
        return "likely_paid"
    return None


def _archive_hint(f: dict) -> dict | None:
    """What the 835 archive's rules (remitwatch.archive_rules, before save) said of the item: evidence['archive_rule']
    with a state_hint ('done', 'work_now', 'waiting') and a strength ('proven', 'likely'), or None."""
    a = _ev(f).get("archive_rule")
    if not isinstance(a, dict) or a.get("state_hint") not in ("done", "work_now", "waiting"):
        return None
    if not a.get("hint") and f.get("hint"):
        # the rule's sentence (archive_rules.apply_actions keeps it on the item's hint; an item saved before it was kept
        # with the label too): a state it decides shows the sentence, not the label alone
        a = dict(a, hint=f["hint"])
    return a


# what the archive rules prove settles a denial (archive_rules' reclass): the same payer paid the line before this answer
# of a copy (rule 1), the primary paid it and nothing is left of the share (rule 2), the practice voided the claim (rule 5),
# the practice's corrected claim left the line off or billed it again under another code that was answered (G)
SETTLED_BY_ARCHIVE = ("paid_before", "other_payer_paid", "voided", "dropped_on_correction", "recoded")


def settled_first(fx: dict, hint: dict | None) -> bool:
    """Whether the item's money is settled by a rule _decide applies after guard JLM's (remitwatch.stakes.decide): EMA
    shows the line settled with money on it (settled_in_ema: an insurer's payment, the patient's, or a CO denial the patient
    paid, which is refunded or appealed), or the 835 archive's rules prove the denial settled (a proven 'done' reading,
    _archive_done). Such an item is decided by the base's own order, never by JLM's rules (filed late, nothing at stake,
    the global answered, a post-op resend, Ready for Posting): a settled line is never lost, accepted or waiting for a
    posting, and the patient's money for a service the payer put on the practice is never left in the account (the JLM
    checker, 2 Dec 2026). JLM's rules decide every other item exactly as before. So is a service its corrected claim paid on
    a check EMA posted to it (paid_on_corrected_claim, 8 Dec 2026): paid in full it is done, in part listed for the rest,
    never lost to a deadline or found with nothing at stake on the denial's own reading. So is a claim no payer answered
    that the patient paid on EMA's patient side, with no claim (paid_on_patient_side, 11 Dec 2026)."""
    if hint and hint.get("state_hint") == "done" and hint.get("strength") == "proven":
        return True
    return settled_in_ema(fx) is not None or paid_on_corrected_claim(fx) is not None or paid_on_patient_side(fx) is not None


def _worked_here(fx: dict) -> bool:
    """A person worked the item in RemitWatch beyond its status: a note, an appeal date, a fax sent for it, a packet."""
    f = fx["item"]
    if f.get("notes") or f.get("appealed_at"):
        return True
    if any((x.get("direction") or "out") == "out" for x in fx["rw"]["faxes"]):
        return True
    return any(e["kind"] == "packet" for e in fx["rw"]["events"])


def _archive_done(res: dict, hint: dict, put, credit: int = 0) -> dict:
    """Done on the archive rules' proven reading, its decisive proof rows as the evidence; a credit EMA shows on the line is
    named as the claim's to refund or recoup."""
    rows = [{"source": r.get("source") or "835", "kind": r.get("kind") or "proof", "date": r.get("date"), "text": r.get("text")}
            for r in hint.get("proof") or [] if r.get("decisive")]
    res["appeal_block"] = "paid"
    basis = _hint_text(hint, 170 if credit else 240) or "The 835 archive shows it settled"
    if credit:
        basis = (f"{basis}. EMA shows a credit of {usd(credit)} on this line: a refund or recoupment of the claim (its credit "
                 "item), not work on this denial")
    return put("done", "archive_" + str(hint.get("reclass") or hint.get("rule") or "rule"), basis, rows)


def _ema_line_totals(fx: dict) -> dict:
    t = {"charges": 0, "ins_paid": 0, "contractual": 0, "noncontractual": 0, "pat_paid": 0, "pat_adj": 0, "balance": 0, "n": 0,
         "several": False, "facility": False}
    for ln in fx["ema"]["lines"]:
        t["n"] += 1
        t["charges"] += ln.get("charges") or 0
        t["ins_paid"] += ln.get("ins_paid") or 0
        t["contractual"] += ln.get("contractual") or 0
        t["noncontractual"] += ln.get("noncontractual") or 0
        t["pat_paid"] += ln.get("pat_paid_joined") or 0
        t["pat_adj"] += ln.get("pat_adj_joined") or 0
        t["balance"] += ln.get("balance") or 0
        t["several"] = t["several"] or ln.get("pat_join") == "several"
        t["facility"] = t["facility"] or bool(ln.get("facility"))
    return t


def charge_voided(ln: dict) -> bool:
    """Whether EMA took a line's charge back (its claim voided, or the code taken off it): net charges at or below $0 after a
    charge posting, read from the postings and never from EMA's status, as detection reads a void (Detector._snb_voided).
    A line with no charge posting on file (billed before the Production report begins) shows no void."""
    charges = ln.get("charges") or 0
    return charges < 0 or (charges == 0 and bool(ln.get("first_charge_posted")))


def own_twin(tw: dict) -> bool:
    """EMA's other claim for an item's patient, date and code is a claim of the practice's own (billed again, or a pathology service billed in its two
    parts on two claims), not the surgery center's: a remittance of the practice's, or its A/R, names the claim's bill, and nothing marks it the
    center's (its id, or its rows: ema_ledger._facility). The center's money goes to another payee, so none of its claims has a bill here."""
    from .ema_reports import is_facility_claim
    return bool(tw.get("bill")) and not tw.get("facility") and not is_facility_claim(tw.get("claim_id")) and not is_facility_claim(tw.get("bill"))


def _threshold(f: dict) -> int:
    from . import ema_checks as ec
    return ec._threshold(f)


# The PLB reasons the ledger reads as a takeback naming a claim (detect._build_ledger): an overpayment recovered (WO), a
# balance carried forward or recovered (FB) and Medicare's non-reimbursable withholding (J1); an adjustment (CS) or an
# authorized return (72) naming the claim nets with them, and never starts a takeback alone.
TAKEBACK_REASONS = ("WO", "FB", "J1")
TAKEBACK_NETS = ("WO", "FB", "J1", "CS", "72", "C5")


def taken_back_since(fx: dict, since: Any) -> bool:
    """A recoupment the 835s name for one of the bill's claims still takes money after `since`: the claim's WO, FB, J1,
    CS, 72 and C5 entries net to more than nothing and one of them, a WO, FB or J1 taking money, is dated on or after
    `since` (the ledger nets a claim's entries the same way: a balance carried forward and recovered later is no
    takeback; a refund the practice sent, booked against that balance, gives nothing back). A payment made before it may not stand (money-8: a WO, an FB or a J1 alike)."""
    since = str(since or "")[:10]
    per: dict[str, list] = {}
    for q in fx["r835"].get("plb") or []:
        if q.get("reason") in TAKEBACK_NETS:
            per.setdefault(q.get("claim_id") or "", []).append(q)
    for qs in per.values():
        if sum((q.get("cents") or 0) + (q.get("booked") or 0) for q in qs) > 0 and any(
                q["reason"] in TAKEBACK_REASONS and (q.get("cents") or 0) > 0 and str(q.get("date") or "")[:10] >= since for q in qs):
            return True
    return False


def _taken_unlisted(x: dict) -> bool:
    """A recoupment took money from this 835 payment (ledger_taken) and no item of its own carries that takeback."""
    return bool(x.get("taken")) and not x.get("taken_listed")


def still_paid(fx: dict, rows: list[dict]) -> list[dict]:
    """The answers of `rows` that stand (standing_rows), each with what is left of its payment. standing_rows knows the payer's reversals only;
    a recoupment (a WO, FB or J1 on a later check) takes money back too, and the detection run's ledger names what it took. A payment taken back
    in full pays nothing, one taken back in part pays the rest, where this item carries the takeback (evidence 'taken_back_lines') or no item
    does: the service's own answer is the only place it is worked. A takeback on an item of its own (a TAKEBACK item of the payment, or the
    recoupment's own listing) is worked there: the payment still answers this item, so the same money is never worked twice. What closes or
    sizes an item by a payment reads this one (30 Dec 2026: five services of one visit, $450, paid on a corrected claim and recouped since,
    stood as answered with a payment)."""
    f = fx["item"]
    gone = {x["line_key"] for x in recouped(f, rows)} | set(_ev(f).get("taken_back_lines") or [])
    return [dict(x, paid=(x["paid"] or 0) - x["taken"]) if _taken_unlisted(x) else x for x in standing_rows(rows) if x.get("line_key") not in gone]


def recouped(f: dict, rows: list[dict]) -> list[dict]:
    """The payments among `rows` that a later check took back in full, where the item `f` carries the takeback or no item does (still_paid)."""
    mine = set(_ev(f).get("taken_back_lines") or [])
    return [x for x in standing_rows(rows) if x.get("line_key") and (x.get("paid") or 0) > 0
            and (x["line_key"] in mine or _taken_unlisted(x) and x["taken"] >= x["paid"])]


# CARC 22 (this care may be covered by another payer) and 23 (the impact of the prior payer's adjudication) on an answer:
# the payer processed the claim after another payer's answer, whatever claim status it reports
AFTER_OTHER_CARCS = frozenset({"22", "23"})


def _after_other_payer(x: dict) -> bool:
    """This 835 answer was processed after another payer's (CARC 22 or 23 on its line or its claim, by the payer): a
    supplement answering with claim status 1 is paying its share as second payer, never another plan's payment as primary
    (fx-ledger-r1-3: 342 of the 820 paid supplement answers on the real copy that report claim status 1 carry OA-22 or
    OA-23). An answer that paid nothing says so under the patient's group too (PR-22), as detection reads it."""
    return any(c in AFTER_OTHER_CARCS and (g != "PR" or c == "22" and not x.get("paid")) for g, c, _a in list(x.get("adj") or []) + list(x.get("cadj") or []))


def _brought_in_all(before: list[dict], since: list[dict]) -> int:
    """What a payer's answers of a service brought together: what they paid, and what the newest leaves the patient. The share the
    first answers left still stands where the newest takes it off with their payment (archive_rules.share_named)."""
    from .archive_rules import share_named
    newest = max(since, key=lambda x: (x["date"] or "", x.get("line_key") or ""))
    got, left = sum(x["paid"] or 0 for x in before), sum(_share_left(x) for x in before)
    named = sum(a for _g, c, a in newest["adj"] if c in AFTER_OTHER_CARCS and a > 0)
    return got + sum(x["paid"] or 0 for x in since) + _share_left(newest) + (left if share_named(named, got, left) else 0)


def _share_left(x: dict) -> int:
    """What an 835 line leaves the patient: deductible, coinsurance and copay."""
    return sum(a for g, c, a in x["adj"] if g == "PR" and c in PATIENT_SHARE and a > 0)


def _zero_billed(item: dict) -> set[tuple]:
    """The (date, code) services a claim-level item bills at $0.00: its evidence lines in the [code, date, charge, ...] shape
    the never-answered claims carry, with a known charge of nothing (a post-operative visit beside the service). A line
    whose charge is unknown is not one."""
    out: set[tuple] = set()
    for ln in _list(_ev(item).get("lines")):
        if isinstance(ln, (list, tuple)) and len(ln) >= 3 and isinstance(ln[1], str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", ln[1][:10] or "") \
                and isinstance(ln[2], (int, float)) and not isinstance(ln[2], bool) and ln[2] == 0 and ln[0]:
            out.add((ln[1][:10], ln[0]))
        elif isinstance(ln, dict) and (ln.get("cpt") or ln.get("code")):
            ch = ln.get("charge_cents", ln.get("charges"))
            if isinstance(ch, (int, float)) and not isinstance(ch, bool) and ch == 0:
                out.add((ln.get("service_date") or ln.get("svc") or item.get("service_date"), ln.get("cpt") or ln.get("code")))
    return out


def _ema_pay_taken(fx: dict, p: dict) -> dict:
    """What the payer took back since of one insurance payment EMA posted, by the 835s: {'gone': cents no item of its own
    carries, 'listed': cents worked on an item of its own, 'rows': the 835 payment lines it posts, 'date': their remittance's
    date}. The 835 payment it posts (its check's remittance, the same code and date of service) is the ledger's to judge:
    what the payer's recoupments took of it (ledger_taken), listed or not; all of it when the payer reversed it. A payment no
    835 on file carries: a recoupment the 835s name for the claim after it was posted takes it all (taken_back_since), on
    no item of its own. EMA posts the payment and seldom a recoupment on another patient's check, so its line looks
    settled on money the payer took back (fx-ledger-r1-4)."""
    cents = int(p.get("cents") or 0)
    out = {"gone": 0, "listed": 0, "rows": [], "date": None}
    if cents <= 0:
        return out
    rows = [x for x in fx["r835"]["rows"] if x.get("line_key") and x["status"] != "22" and (x["paid"] or 0) > 0
            and p.get("cpt") in (x["code"], x["ocode"]) and (not p.get("svc") or not x["svc"] or x["svc"] == p["svc"])
            and ((p.get("trace_key") and x.get("tk") == p["trace_key"])
                 or (p.get("check") and x.get("trace") and _same_check(p["check"], x["trace"])))]
    if rows:
        out["rows"], out["date"] = rows, min(x["date"] or "" for x in rows) or None
        if any(x.get("reversed_by") for x in rows):
            out["gone"] = cents
            return out
        out["gone"] = min(cents, sum(min(x["taken"], x["paid"] or 0) for x in rows if _taken_unlisted(x)))
        out["listed"] = min(cents - out["gone"], sum(min(x["taken"], x["paid"] or 0) for x in rows if x.get("taken") and x.get("taken_listed")))
        return out
    if not p.get("in_835") and taken_back_since(fx, p.get("posted")):
        out["gone"] = cents
    return out


def _taken_note(rows: list[dict]) -> str:
    """The words a proof adds when a payment it counts was taken back since and that takeback is worked on an item: its own
    (a TAKEBACK item, or the recoupment's own listing: ledger_taken.listed 1), or the payer's own denial of the service,
    which the payment had answered (listed 2). The person checking the proof sees the takeback and where it is worked."""
    x = next((y for y in rows if y.get("taken") and y.get("taken_listed")), None)
    if not x:
        return ""
    where = "on the payer's own denial of the service" if x["taken_listed"] == 2 else "on its own takeback item"
    return f"; {_paid_by(x)} took {usd(min(x['taken'], abs(x['paid'] or 0)))} of it back later, worked {where}"


def as_second_payer(fx: dict) -> bool:
    """The item's own answer was given as the second payer: detection sized it as the share the first payer left (DN7, or
    second_payer.sent_share: the claim sent to it, or the first payer's remittance, names that share), its claim status says
    so (2, 3, 20, 21), it was worked out after another payer's (CARC 22 or 23), or EMA holds the payer as the claim's second
    and another as its first."""
    f = fx["item"]
    if any(isinstance(_ev(f).get(k), dict) for k in ("second_share", "asked_share")):
        return True
    if any(x["status"] in SECOND_STATUS or _after_other_payer(x) for x in own_rows(fx) if x["status"] != "22"):
        return True
    lines = [ln for ln in fx["ema"]["lines"] if ln.get("primary_payer") and ln.get("secondary_payer")]
    return bool(lines) and all(not _item_payer(f, ln["primary_payer"]) and _item_payer(f, ln["secondary_payer"]) for ln in lines)


def _item_payer(f: dict, who: Any) -> bool:
    """Whether this name of EMA's is the payer that gave the item's answer: its own name, or a name of its group."""
    name = str(f.get("payer_name") or "").strip().lower()
    return (bool(name) and str(who or "").strip().lower() == name) or _same_payer(_grp_kind(who)[0], f.get("payer_group") or _grp_kind(f.get("payer_name"))[0])


def _first_in_ema(fx: dict) -> bool:
    """EMA holds the payer of the item's answer as the claim's first payer and not as its second one too. A first payer that says another
    one comes before it (CO-22) reads like a second payer's answer (as_second_payer), but the claim it answered is the visit's first."""
    f, lines = fx["item"], [ln for ln in fx["ema"]["lines"] if ln.get("primary_payer")]
    return bool(lines) and all(_item_payer(f, ln["primary_payer"]) and not (ln.get("secondary_payer") and _item_payer(f, ln["secondary_payer"]))
                               for ln in lines)


def charged_once(fx: dict) -> bool:
    """EMA charged the item's service once that day: one line of it, whose charge is the item's own line's, on no more units.
    The practice did it once, so another 835 line of the code on the bill is the same service sent again, whatever its line
    control number (the read of 24 Dec 2026: a pathology slide sent twice in two days, both paid and the second payment taken
    back, stood in Work now as the claim's other slide)."""
    own = [x for x in own_rows(fx) if x.get("line_key") and x["status"] != "22"]
    lines = fx["ema"]["lines"]
    if len(own) != 1 or len(lines) != 1 or not (own[0].get("charge") or 0):
        return False
    units, mine = lines[0].get("units"), abs(own[0].get("ounits") or own[0].get("units") or 1)
    return (lines[0].get("charges") or 0) == abs(own[0]["charge"]) and (units is None or 0 < units <= mine)


def other_line(fx: dict, x: dict) -> bool | None:
    """Whether an 835 line of the item's code and day is another line than the item's own: True when it is on the item's own
    claim beside it, or both carry a line control number (EMA keeps it across submissions) and they differ; False when it
    is the item's own line, or the code is on the bill once that day (code_once); None when nothing says which of the code's
    lines it answers."""
    own = own_rows(fx)
    if not own:
        return False if code_once(fx) else None
    if any(x is y or (x.get("line_key") and x.get("line_key") == y.get("line_key")) for y in own):
        return False
    lcns = {y.get("lcn") for y in own if y.get("lcn")}
    if lcns and x.get("lcn") in lcns and x.get("pcn") == own[0].get("pcn"):
        return False
    if x.get("claim_key") == own[0].get("claim_key"):
        return True
    if code_once(fx):
        return False
    return True if lcns and x.get("lcn") else None


def ema_money(fx: dict) -> list[dict]:
    """Each insurance payment EMA posted on the item's lines, and what it is for the item's denial by the remittances on
    file: [{'kind', 'cents', 'payer', 'group', 'posted', 'check_tail', 'date', 'n'}] ('n': the payment's place in
    fx['ema']['pays']), kept on fx for the run. The kinds:
    'back': the payer took it back since (it reversed that answer, or a recoupment the 835s name took it): nothing is paid;
    'sister': its remittance paid another line of the same code that day, and not the item's own (EMA keeps one line for a
    claim's code and day, so the two show as one);
    'misposted': its remittance is on file, brought at least this money, and paid nothing on this service: EMA holds the
    money on the wrong line;
    'own': the item's payer's own payment of this very line on another answer;
    'next': the second payer's part, beside the first payer's denial;
    'first': the first payer's payment, beside the second payer's denial of what it left;
    'unknown': no remittance on file carries it, the one of its number brought less (a refusal's own $0 remittance: it cannot
    be where the money came from), or nothing says which line it paid: only a person can tell (settled_in_ema's question).
    The read of the first 200 rows of the billers' list (24 Dec 2026): 33 items asked a biller to 'find which payer paid' a
    line whose every payment was on a remittance RemitWatch holds."""
    if "_ema_money" in fx:
        return fx["_ema_money"]
    f = fx["item"]
    out: list[dict] = []
    fx["_ema_money"] = out
    denier = f.get("payer_group") or _grp_kind(f.get("payer_name"))[0]
    second, beside = as_second_payer(fx), _refused_beside(fx, _ema_line_totals(fx))
    bill = fx["r835"].get("bill_rows") or fx["r835"]["rows"]
    asked = _ev(f).get("asked_share")
    asked_on = str(asked.get("on") or "")[:10] if isinstance(asked, dict) and asked.get("by") == "837" else ""
    from .settled import same_company
    for n, p in enumerate(fx["ema"]["pays"]):
        cents = int(p.get("cents") or 0)
        if cents <= 0:
            continue
        group = p.get("group") or _grp_kind(p.get("payer"))[0]
        same = _same_payer(group, denier)
        m = {"n": n, "cents": cents, "payer": p.get("payer") or "", "group": group, "posted": p.get("posted"),
             "check_tail": p.get("check_tail"), "date": None, "in_835": bool(p.get("in_835"))}
        t = _ema_pay_taken(fx, p)
        back = min(cents, t["gone"] + t["listed"])
        if back > 0:
            if t["rows"]:
                m["payer"] = m["group"] = row_group(t["rows"][0])[0]
            out.append(dict(m, kind="back", cents=back, date=t["date"], back_on=_taken_on(fx, p, t["rows"])))
            cents -= back
            if cents <= 0:
                continue
            m["cents"] = cents
        remit = [x for x in bill if x.get("line_key") and x["status"] != "22"
                 and ((p.get("trace_key") and x.get("tk") == p["trace_key"])
                      or (p.get("check") and x.get("trace") and _same_check(p["check"], x["trace"])))]

        def of_line(x: dict, p: dict = p) -> bool:
            return p.get("cpt") in (x["code"], x["ocode"]) and (not p.get("svc") or not x["svc"] or str(x["svc"])[:10] == str(p["svc"])[:10])
        if not remit:
            # no remittance of that check number: the company's one remittance that paid this service exactly the amount EMA
            # posted is the one it posts (a check EMA keyed another way, or under the company's other plan)
            by: dict[Any, list[dict]] = {}
            for x in bill:
                if x.get("line_key") and x["status"] != "22" and of_line(x) and same_company(row_group(x)[0], group):
                    by.setdefault(x.get("tk"), []).append(x)
            fits = [xs for xs in by.values() if sum(x["paid"] or 0 for x in xs) == cents]
            remit = fits[0] if len(fits) == 1 else []
        svc = [x for x in remit if of_line(x)]
        paid = [x for x in svc if (x["paid"] or 0) > 0]
        m["date"] = min((x["date"] or "" for x in remit), default="") or None
        if remit:
            # the remittance's own payer: EMA may hold the check under the company's other plan
            m["payer"] = m["group"] = row_group((paid or svc or remit)[0])[0]
            same = _same_payer(m["group"], denier)
        elif same and asked_on and str(p.get("posted") or "9999")[:10] < asked_on:
            # posted before the claim that asked the item's payer for the share went out: the payer before it paid this, whatever
            # name EMA gives it (a state's Medicaid, and a Medicaid plan another company runs: the hand read of 29 Dec 2026)
            same = False
        if remit and not paid:
            brought = p.get("trace_cents")
            if brought is not None and brought < cents:
                out.append(dict(m, kind="unknown", payer=p.get("payer") or "", group=group, date=None))
            else:
                out.append(dict(m, kind="misposted"))
            continue
        if not same:
            # another payer's money: its part as second payer never answers the first payer's denial, and the first payer's
            # payment never answers the second payer's denial of what it left
            as_next = any(x["status"] in SECOND_STATUS or _after_other_payer(x) for x in paid) if paid else p.get("role") == "secondary"
            first = second or _paid_first(fx, m)
            kind = "first" if first and not as_next else "next" if as_next and not second else "unknown"
        elif not paid:
            # EMA names its payer, the item's own, and no remittance on file does: a part payment of the line (under what a
            # payment needs to settle the item) says who paid and what; more than that may have settled it, so a person looks
            kind = "own" if beside or (code_once(fx) and cents < _threshold(f)) else "unknown"
        else:
            says = [other_line(fx, x) for x in paid]
            kind = "own" if any(v is False for v in says) else "sister" if all(says) else "unknown"
        out.append(dict(m, kind=kind))
    return out


def _paid_first(fx: dict, m: dict) -> bool:
    """A payment on the item's lines by the payer EMA names first on them, posted before the item's own payer (another company)
    refused: the item is a later payer's refusal of what that payment left, whatever name EMA gives the later payer. A payment
    after the refusal may be the claim billed again to the right payer (paid_proof), so it says nothing here."""
    from .settled import same_company
    f = fx["item"]
    lines, day_ = fx["ema"]["lines"], f.get("payment_date") or ""
    return bool(lines) and bool(m.get("posted")) and bool(day_) and str(m["posted"])[:10] < str(day_)[:10] and all(
        ln.get("primary_payer") and same_company(_grp_kind(ln["primary_payer"])[0], m["group"])
        and not same_company(_grp_kind(ln["primary_payer"])[0], f.get("payer_group") or _grp_kind(f.get("payer_name"))[0]) for ln in lines)


def _refused_beside(fx: dict, tot: dict) -> bool:
    """A denial known to EMA alone whose refused money still stands on the line as that denial, beside what was paid: the
    charge is the payments, the reductions, the refused part and what is open, to the cent. So nothing paid on the line paid
    the refused part, and which payer paid the rest is no question."""
    f = fx["item"]
    if f.get("signal") != "EMA_DENIED" or tot["several"]:
        return False
    carc = str(f.get("carc") or "")
    refused = sum((z.get("contr") or 0) + (z.get("nonc") or 0) for z in fx["ema"]["reasons"]
                  if str(z.get("code") or "") == carc and z.get("grp") not in ("", "PR", None))
    whole = tot["ins_paid"] + tot["contractual"] + tot["noncontractual"] + tot["pat_paid"] + tot["pat_adj"] + tot["balance"]
    return tot["charges"] == whole and refused > 0 and refused >= (f.get("shortfall_cents") or 0)


def _first_cents(fx: dict) -> int:
    """What a dose's first claim, at a token charge, was billed at, where the item is the refusal of its claim at the drug's price
    (token_drug.corrected): money up to that is no payment of this one. 0 for any other item."""
    lines = set(_ev(fx["item"]).get("token_dose_lines") or ())
    return sum(x["charge"] or 0 for x in fx["r835"]["rows"] if x.get("line_key") in lines) if lines else 0


def paid_before_open(fx: dict) -> bool:
    """Whether 'EMA shows the line paid before this denial' is still a person's question: yes, unless the remittances say that
    the money was no payment of this denial (ema_money: taken back since, the code's other line's, on the wrong line, another
    payer's part; or the cents of a dose's first claim, _first_cents)."""
    o = fx.get("outcome") or {}
    if o.get("outcome") != "paid_before" or _refused_beside(fx, _ema_line_totals(fx)) or 0 < (o.get("paid_before") or 0) <= _first_cents(fx):
        return False
    got = ema_money(fx)
    return not got or any(m["kind"] in ("unknown", "own") for m in got)


def _taken_on(fx: dict, p: dict, rows: list[dict]) -> str | None:
    """The day the payer took a payment EMA posted back, when one day says so: its reversal's, else the newest recoupment
    the 835s name for the claim after it; None when none is dated."""
    keys = {x.get("reversed_by") for x in rows if x.get("reversed_by")}
    days = {str(x["date"])[:10] for x in fx["r835"]["rows"] if keys and x.get("date") and (x.get("line_key") in keys or x.get("claim_key") in keys)}
    if len(days) == 1:
        return days.pop()
    since = min((str(x["date"])[:10] for x in rows if x.get("date")), default=str(p.get("posted") or "")[:10])
    pcns = {x.get("pcn") for x in rows}
    took = [str(q["date"])[:10] for q in fx["r835"].get("plb") or [] if q.get("reason") in TAKEBACK_REASONS and (q.get("cents") or 0) > 0
            and str(q.get("date") or "")[:10] >= since and (not pcns or q.get("claim_id") in pcns)]
    return max(took) if took else None


def unexplained_money(fx: dict, tot: dict | None = None) -> tuple[int, list[dict]]:
    """What of the insurance money on the item's EMA lines no remittance on file explains (ema_money's 'unknown'), net of
    what EMA posted back, and the payments it is. EMA's own postings of a takeback come off the money taken back first. A
    total of EMA's with no payment behind it (an older report's line) is unexplained too."""
    tot = tot or _ema_line_totals(fx)
    got = ema_money(fx)
    unknown = [m for m in got if m["kind"] == "unknown"]
    back = sum(m["cents"] for m in got if m["kind"] == "back")
    listed = sum(int(p.get("cents") or 0) for p in fx["ema"]["pays"])
    minus = sum(-int(p.get("cents") or 0) for p in fx["ema"]["pays"] if int(p.get("cents") or 0) < 0)
    net = sum(m["cents"] for m in unknown) - max(0, minus - back) + max(0, tot["ins_paid"] - listed)
    return max(0, net), unknown


def takeback_not_posted(fx: dict, share: dict) -> dict | None:
    """The payment of the item's payer that the payer took back since (ema_money 'back') and EMA still shows on a line it has
    closed: {'cents', 'on'}. EMA then bills nobody, so what the payer put on the patient is billed only once the takeback is
    posted. None when EMA already shows the patient's part open or paid."""
    tot = _ema_line_totals(fx)
    if not tot["n"] or tot["balance"] + tot["pat_paid"] + 100 >= int(share.get("cents") or 0):
        return None
    ms = [m for m in ema_money(fx) if m["kind"] == "back"]
    if not ms:
        return None
    days = {m.get("back_on") for m in ms}
    return {"cents": sum(m["cents"] for m in ms), "on": next(iter(days)) if len(days) == 1 else None}


def _put_right(fx: dict, by: dict[str, list[dict]]) -> None:
    """A payer that put its payment of the service right (the first one undone, a new one printed beside it), where EMA holds the first payment and then only what
    lies between the two: together they are the new payment, which its standing answer shows, and they are told as that one. `by` (ema_money's payments by their
    kind) is changed in place."""
    keys = set(_service_keys(fx["item"]))

    def stands(g: str, cents: int) -> dict | None:
        return next((x for x in standing_rows(fx["r835"]["rows"]) if x.get("line_key") and row_group(x)[0] == g and (x.get("paid") or 0) > 0
                     and not x.get("taken") and x["paid"] == cents and (str(x.get("svc") or "")[:10], x.get("ocode") or x.get("code")) in keys), None)
    if as_second_payer(fx):
        # the payer that came first took its payment back and paid the very same again: on one check EMA's two postings make nothing, and the page told of
        # the payment taken back alone (two rows of 2 Jan 2027)
        mine = fx["item"].get("payer_group")
        for g in {m["group"] for m in by.get("back") or []} - {m["group"] for k in ("first", "own", "next") for m in by.get(k) or []}:
            both = [m for m in by["back"] if m["group"] == g]
            now = None if _same_payer(g, mine) else stands(g, sum(m["cents"] for m in both))
            if now:
                by["first"] = [*(by.get("first") or []), dict(both[0], kind="first", cents=now["paid"], date=now.get("date") or both[0]["date"])]
                by["back"] = [m for m in by["back"] if m["group"] != g]
    for kind in ("first", "own", "next"):
        for g in {m["group"] for m in by.get(kind) or []} & {m["group"] for m in by.get("back") or []}:
            both = [m for m in by["back"] + by[kind] if m["group"] == g]
            if len({m["n"] for m in both}) < len(both):
                continue            # (one payment of which a part was taken back: what is left of it is no second payment)
            now = stands(g, sum(m["cents"] for m in both))
            if now:
                one = next(m for m in by[kind] if m["group"] == g)
                by[kind] = [m for m in by[kind] if m["group"] != g] + [dict(one, cents=now["paid"], date=now.get("date") or one["date"])]
                by["back"] = [m for m in by["back"] if m["group"] != g]


def ema_money_words(fx: dict) -> str:
    """What the insurance money EMA shows on an unpaid line is, in one short sentence for a biller, or '' when EMA shows none
    or the remittances do not say (ema_money): without it, a line with a payment and $0 open in EMA reads as paid."""
    f = fx["item"]
    code = f.get("procedure_code") or "code"
    by: dict[str, list[dict]] = {}
    for m in ema_money(fx):
        by.setdefault(m["kind"], []).append(m)
    _put_right(fx, by)
    said: list[tuple[int, str]] = []
    for kind, ms in by.items():
        if not ms:
            continue
        cents = sum(m["cents"] for m in ms)
        who = " and ".join(sorted({m["payer"] or m["group"] or "the payer" for m in ms}))
        on = sorted({str(m["date"] or m["posted"] or "")[:10] for m in ms} - {""})
        when = f" on {day(on[0])}" if len(on) == 1 else ""
        if kind == "sister":
            said.append((cents, f"the {usd(cents)} EMA shows on it paid the other {code} of that day, not this one"))
        elif kind == "misposted":
            said.append((cents, f"the {usd(cents)} EMA shows on it is from {whose(who)} check{when}, which paid nothing on this service: "
                                "move it to its own line in EMA"))
        elif kind == "back":
            took = {m.get("back_on") for m in ms}
            since = f" on {day(next(iter(took)))}" if len(took) == 1 and None not in took else " since"
            said.append((cents, f"{who} paid {usd(cents)}{when} and took it back{since}"))
        elif kind == "own":
            said.append((cents, f"{who} paid {usd(cents)} of it{when}"))
        elif kind == "next":
            said.append((cents, f"the {usd(cents)} EMA shows on it is {whose(who)} part as second payer"))
        elif kind == "first":
            said.append((cents, f"{who} paid its {usd(cents)} as first payer, and this is the part it left"))
    return "; ".join(t for _c, t in sorted(said, key=lambda z: -z[0])[:2])


TO_PATIENT_CARC = "100"                                     # payment made to the patient, the insured or the responsible party
NOT_ASSIGNED_REMARK = "MA28"                                # the notice of a claim whose practice did not accept assignment


def never_billed_the_payers_part(f: dict, proof: dict) -> bool:
    """Whether the patient may never be billed for what the payer sent them itself: Medicare on an assigned claim (the patient owes the
    deductible and the coinsurance and no more, 42 CFR 424.55; it pays the patient there only because the claim said the patient had
    already paid), and Medicaid (payment in full). On a claim the practice did not accept assignment for (MA28) the patient owes it."""
    kind = f.get("payer_kind")
    return bool(proof.get("sent_cents")) and (kind == "medicaid" or (kind == "medicare" and not proof.get("not_assigned")))


def _paid_to_patient(fx: dict, answers: list[dict], tot: dict, others: Sequence[dict] = ()) -> dict | None:
    """The denying payer's later standing answers of the item's line that sent its payment to the patient (reason 100), which
    with what it paid the practice and the patient's own share reach what the service brings: the payer has paid it, and the
    patient holds the practice's money. Settled (moved_to_patient) where EMA's line is closed on the patient's payment of at
    least the payer's part sent to them; else what they were sent and their share is still open (moved_to_patient_open), less what the
    next payer has paid of that share since (`others`: the other payers' standing answers of the line; or its money on EMA's line, whose
    remittance may not be on file: the reads of 24 and 29 Dec 2026). Whom that may be asked of is decided by _decide ('sent_cents' the
    payer's part, 'share_cents' the patient's own, 'pat_paid' what EMA shows the patient paid on the line, None where it cannot tell;
    never_billed_the_payers_part). None when the answers sent the patient nothing, or too little."""
    x = max((y for y in answers if any(c == TO_PATIENT_CARC and a > 0 for _g, c, a in y["adj"])),
            key=lambda y: (y["date"] or "", y.get("line_key") or ""), default=None)
    if x is None:
        return None
    sent = sum(a for _g, c, a in x["adj"] if c == TO_PATIENT_CARC and a > 0)
    share, need = _share_left(x), int(fx["item"].get("expected_cents") or 0)
    if need > 0 and (sent + share + (x["paid"] or 0)) * 5 < need * 4:
        return None
    text = (f"{row_words(x)} answered it again on {day(x['date'])} and sent its {usd(sent)} to the patient"
            + (f", whose own share is {usd(share)}" if share else ""))
    next_paid = [y for y in others if (y["paid"] or 0) > 0 and (y["date"] or "") >= (x["date"] or "")]
    if share and next_paid:
        had = min(share, sum(y["paid"] for y in next_paid))
        share -= had
        text += f"; {row_words(next_paid[-1])} has paid " + ("it" if not share else f"{usd(had)} of it")
    elif share and tot["n"] and tot["ins_paid"] > (x["paid"] or 0):
        had = min(share, tot["ins_paid"] - (x["paid"] or 0))
        share -= had
        text += "; EMA shows " + (f"another insurer paid {'it' if not share else usd(had) + ' of it'}")
    base = {"cents": 0, "date": x["date"], "payer": x["payer"], "check_tail": x["check_tail"], "source": "835", "patient_cents": sent + share,
            "sent_cents": sent, "share_cents": share, "pat_paid": tot["pat_paid"] if tot["n"] and not tot["several"] else None,
            "not_assigned": NOT_ASSIGNED_REMARK in {str(c).upper() for c in list(x.get("rmk") or []) + list(x.get("crmk") or [])}}
    if tot["n"] and not tot["several"] and tot["balance"] <= 0 and tot["pat_paid"] + tot["pat_adj"] + 100 >= sent:
        return dict(base, rule="moved_to_patient", text=f"{text}; EMA shows {usd(tot['pat_paid'])} paid by the patient and the line closed")
    left = tot["balance"] if tot["n"] and not tot["several"] and tot["balance"] > 0 else max(0, sent + share - (tot["pat_paid"] if tot["n"] else 0))
    return dict(base, rule="moved_to_patient_open", patient_open=left, text=text)


def paid_proof(fx: dict) -> dict | None:
    """Proof the item's money arrived or was settled, or None: {'rule', 'cents', 'date', 'payer', 'text', 'source',
    'watch'}. In order: a later EMA payment no 835 carries (same payer, or another payer when EMA shows the line
    settled: rebilled and paid); a later 835 payment on the same service still standing; the payer reprocessed it to the
    patient's share; the line was paid before this denial (another plan's answer, a duplicate, or the denial of a
    replacement claim while the original payment stands); the allowed amounts on the date and code reach the usual rate
    (a line the payer split across claims); a claim no payer seemed to answer that EMA shows paid. A claim item with no
    date of its own is dated from the day EMA's report read its status. The claim to a next payer (another payer answered
    the claim first by the item's own day, or EMA's A/R shows the claim on its payer's Secondary coverage) is settled only
    by its own payer's payment, of at least half the share the first payer's answer left (else of what the A/R shows on
    the claim): never by the first payer's payment, on an 835 or in EMA, whatever its date. Dated only by EMA's status,
    its own payer's payment after the first payer's answer counts too."""
    f = fx["item"]
    o = fx.get("outcome") or {}
    sig, cat = f.get("signal"), f.get("category")
    mine = f.get("payment_date") or ""
    thr = _threshold(f) if cat in MONEY or sig == "EMA_DENIED" else 1
    tot = _ema_line_totals(fx)
    oc = o.get("outcome")
    fp = o.get("first_paid_after") or {}
    # the later EMA payments this branch and the next count, less what the payer took back of each since on the 835s (EMA
    # posts the payment and seldom the recoupment: a payment recouped since pays nothing, m1-fx-ledger-5)
    later_gone, later_rows = 0, []
    if oc in ("paid_after", "paid_after_other", "paid_after_partial"):
        for p in fx["ema"]["pays"]:
            if (p["posted"] or "") > mine and (p["cents"] or 0) > 0:
                t = _ema_pay_taken(fx, p)
                later_gone += t["gone"]
                later_rows += t["rows"]
    if oc == "paid_after" and (o.get("paid_after_same") or 0) - later_gone >= max(1, thr):
        net = (o.get("paid_after_same") or 0) - later_gone
        return {"rule": "paid_later_ema", "cents": net, "date": fp.get("date"), "payer": fp.get("payer"),
                "check_tail": fp.get("check_tail"), "source": "production",
                "text": f"Paid later: {usd(net)} by {fp.get('payer') or 'the payer'} on a check with no 835 "
                        f"({day(fp.get('date'))}" + (f", check ending {fp['check_tail']})" if fp.get("check_tail") else ")")
                        + _taken_note(later_rows)}
    # the same payer's later check with no 835, small because the rest is the patient's (a copay), and the patient paid it: the
    # two together reach what a later payment on an 835 needs with the patient's part (80%, as detect.later_payment), and EMA's
    # line is closed on them. The read of 24 Dec 2026: $14.99 and a $50.00 copay for a visit worth $60.00 stood in Work now
    if (oc in ("paid_after", "paid_after_partial") and cat in ("denial", "bundling") and tot["n"] and not tot["several"]
            and tot["balance"] <= 0 < tot["pat_paid"]):
        net, need = (o.get("paid_after_same") or 0) - later_gone, int(f.get("expected_cents") or 0)
        if net > 0 and need > 0 and code_once(fx) and (net + tot["pat_paid"]) * 5 >= need * 4:
            return {"rule": "paid_later_ema", "cents": net, "date": fp.get("date"), "payer": fp.get("payer"),
                    "check_tail": fp.get("check_tail"), "source": "production",
                    "text": f"Paid later: {usd(net)} by {fp.get('payer') or 'the payer'} on a check with no 835 ({day(fp.get('date'))}"
                            + (f", check ending {fp['check_tail']})" if fp.get("check_tail") else ")")
                            + f" and {usd(tot['pat_paid'])} by the patient, of the {usd(need)} this service usually brings; EMA shows the "
                            "line closed" + _taken_note(later_rows)}
    # another payer's later payment settles the line only when it paid as a payer that pays first (rebilled to the right
    # one); the second payer on file paying its share (the coinsurance) leaves the primary's denial standing. A short payment
    # is paid by the first payer already, so another payer's money settles it only where all of EMA's money on the line
    # reaches its usual amount (paid_in_full_ema below): its share, with the rest written down, pays nothing of the gap (the
    # owner's decision of 22 Dec 2026)
    later_roles = {p.get("role") for p in fx["ema"]["pays"] if (p["cents"] or 0) > 0 and (p["posted"] or "") > mine}
    reaches = not (cat in SHORT and (f.get("expected_cents") or 0) > 0) or (
        tot["ins_paid"] + tot["pat_paid"] >= int(0.99 * f["expected_cents"]))
    if (oc == "paid_after_other" and tot["n"] and tot["balance"] <= 0 and later_roles != {"secondary"} and reaches
            and (o.get("paid_after_other") or 0) - later_gone >= max(1, thr)):
        return {"rule": "rebilled_paid", "cents": o.get("paid_after_other") or 0, "date": fp.get("date"), "payer": fp.get("payer"),
                "check_tail": fp.get("check_tail"), "source": "production",
                "text": f"Rebilled to {fp.get('payer') or 'another payer'}, paid: {usd(o.get('paid_after_other'))} on {day(fp.get('date'))} "
                        + (f"(check ending {fp['check_tail']}, no 835)" if fp.get("check_tail") else "(no 835)") + "; EMA shows the line settled"}
    rows = fx["r835"]["rows"]
    share = _ev(f).get("second_share")
    if isinstance(share, dict):
        # a second payer's denial of the share the first payer left (detect DN7): the first payer's own answers, whenever it
        # gives them, pay or move its part of the service, never the share this payer denied
        rows = [x for x in rows if x.get("line_key") == f.get("line_key") or x["status"] in SECOND_STATUS
                or not _same_payer(row_group(x)[0], share.get("first_payer"))]
        # nor does what a second payer paid on another lesion denied, or answered, with this one (detect._share_by_line)
        others = set(share.get("other_lines") or ())
        rows = [x for x in rows if x.get("line_key") not in others]
    stand = still_paid(fx, rows)      # (a payment the payer recouped since pays nothing, or what is left of it)
    own = own_rows(fx)
    once = code_once(fx)
    # a code the bill's claim file billed on more units that day than the item's answer carries (a second lesion: D1) is
    # paid on another answer of the bill only once every unit the claim file billed is paid; so is a code the answer
    # carries on two lines (a line the payer repeated) that the claim file billed once: every line it billed counts here
    filed = _filed_units(fx, own[0], lines=1) if own and not once else 0
    filed_paid = bool(filed) and _units_of_one([x for x in stand if (x["paid"] or 0) > 0 and x["status"] in ("1", "19") and x["svc"] == own[0]["svc"]
                                                and (own[0].get("ocode") or own[0]["code"]) in (x["code"], x["ocode"])]) >= filed
    lcns = {x.get("lcn") for x in own if x.get("lcn")}
    if not lcns and own:
        # a re-adjudication often drops the line control number: the same claim's earlier answer of the code carries it
        o0 = own[0]
        lcns = {x["lcn"] for x in rows if x.get("lcn") and x["code"] == o0["code"] and x["status"] != "22" and (
            (bool(o0.get("pccn")) and x.get("pccn") == o0.get("pccn")) or
            (x["pcn"] == o0["pcn"] and bool(o0.get("received")) and x.get("received") == o0.get("received")))}
    # the units the item is about: every unit billed on its line, or, when the payer paid part of the line, the units it
    # denied (a frequency denial of a second fraction is settled by that fraction paid on a resubmission)
    billed_u = max([abs(x.get("ounits") or x.get("units") or 1) for x in own] or [1])
    paid_u = max([abs(x.get("units") or 0) for x in own if (x.get("paid") or 0) > 0 and x.get("ounits")] or [0])
    units = billed_u - paid_u if 0 < paid_u < billed_u else billed_u

    def same_line(x: dict) -> bool:
        """This 835 line is the item's own line answered again: its line control number, or the code billed once on the
        item's claim and date and answered on another submission of the bill covering the units."""
        covers = abs(x.get("units") or 1) >= units
        if lcns and x.get("lcn") in lcns and x["pcn"] == (own[0]["pcn"] if own else x["pcn"]):
            return covers
        return (once or filed_paid) and x["claim_key"] != f.get("claim_key") and covers
    # the detection run found fewer units paid than billed (its hint 'partly paid'): the 835 has decided it is short
    short_units = "partly_paid" in _ev(f)
    # a claim nobody answered (a never-answered claim's item): only a payment made after the claim went out answers it, and
    # every service it bills must be paid (a resend that added a service is not paid by the first send's payment: answers-5)
    whole_claim = sig in CLAIM_SIGNALS and not f.get("line_key")
    after = max(mine, str(_ev(f).get("sent") or "")[:10]) if whole_claim else mine
    dated_by_status = whole_claim and not after
    if dated_by_status:
        # a claim item with no date of its own (no remittance, no send on file) is dated from the day EMA's report read its
        # status: the claim was still rejected, or still in EMA's batch, that day, so a payment before it answered an
        # earlier send, never this one (NEW1 of the money-gaps catalog; detect reads a Rejected status so: _protos_answered),
        # unless it is a next payer's own payment after the first payer's answer (below)
        after = str(_ev(f).get("status_as_of") or "")[:10]
    later_paid = [] if short_units else [x for x in stand if (x["date"] or "") > after and (x["paid"] or 0) > 0 and same_line(x)]
    if cat in SHORT and (_ev(f).get("archive_rule") or {}).get("reclass") == "answered_again":
        # the payer's newer answer has an item of its own, which asks for what is still missing after both (archive_rules, P1 of
        # 22 Dec 2026): this one closes on that answer by its own rule (_archive_done), never as paid by it
        later_paid = []
    denier = f.get("payer_group") or _grp_kind(f.get("payer_name"))[0]
    # the claim to a next payer: another payer group answered the claim as first payer by the item's own day (a payment,
    # or a share it left to the patient), so the claim item is the second (or third) payer's claim for what that answer
    # left. Only its own payer's payment settles it: the first payer's payment, or that payer paying again later, never
    # answers the claim to the next payer (NEW1). An answer that payer reversed since made the claim a next payer's all the
    # same: its new answer after the item's day is still the first payer's money (the share is read from the answers that
    # stand, else from those reversed).
    # EMA's own A/R can say so too: a Secondary coverage row of the item's payer group on the claim. Then the first payer's
    # answer never settles it whatever its date (the 835 carries the transfer's date, often days after EMA posted the
    # payer's notice and read the claim to the next payer's status), nor does a first payer's payment only in EMA (a paper
    # check, no 835) show it paid (NEW1, round 3's review)
    second_cov = whole_claim and any(
        str(a.get("coverage") or "").strip().lower().startswith("secondary")
        and str(a.get("party") or "").strip().lower().startswith("insur") and _same_payer(a.get("ar_payer_group"), denier)
        for a in fx.get("ar") or [])

    def first_answer(x: dict) -> bool:
        return (x["status"] in ("1", "19") and (x["date"] or "") <= after and not _same_payer(row_group(x)[0], denier)
                and ((x["paid"] or 0) > 0 or any(a > 0 for _c, a in put_on_patient(x))))
    first_answers = ([x for x in stand if first_answer(x)] or [x for x in rows if first_answer(x)]) if whole_claim and after else []
    next_payer = bool(first_answers) or second_cov
    # the first payer's answer: on its 835, else, where EMA's A/R makes the claim a next payer's, EMA's posting of another
    # payer group's payment (the first payer's paper check)
    since = (min((x["date"] or "" for x in first_answers), default="") or
             min((p["posted"] for p in fx["ema"]["pays"] if second_cov and (p["cents"] or 0) > 0 and p.get("posted")
                  and not _same_payer(p.get("group") or _grp_kind(p["payer"])[0], denier)), default=""))
    if dated_by_status and next_payer and since and not short_units:
        # the claim to a next payer dated only by EMA's status: its own payer's payment after the first payer's answer is
        # its answer all the same (the claim reached that payer, by a crossover or an earlier send, and EMA never posted the
        # payment): sending it again would be a duplicate claim. The first payer's money still never counts (below), and a
        # payment from before the first payer's answer answered no share of it (P9 of round 3's review)
        later_paid = [x for x in stand if (x["paid"] or 0) > 0 and same_line(x) and (
            (x["date"] or "") > after or ((x["date"] or "") > since and _same_payer(row_group(x)[0], denier)))]
    if later_paid and cat in MONEY:
        paid = sum(x["paid"] or 0 for x in later_paid)
        # the payer that denied the claim sent to it as primary later paid the same line as the second payer, after the
        # primary's answer (OA-23): it only owed its second-payer part, whatever the amount (C64)
        second = [x for x in later_paid if x["status"] in SECOND_STATUS and any(g == "OA" and c == "23" for g, c, _a in x["adj"])
                  and _same_payer(row_group(x)[0], denier)]
        if cat not in SHORT and second and own and not any(x["status"] in SECOND_STATUS for x in own):
            x = second[0]
            return {"rule": "paid_as_secondary", "cents": sum(y["paid"] or 0 for y in second), "date": x["date"], "payer": x["payer"],
                    "check_tail": x["check_tail"], "source": "835",
                    "text": f"Paid as the second payer: {usd(sum(y['paid'] or 0 for y in second))} by {_paid_by(x)} on {day(x['date'])}, after the "
                            f"primary payer's answer (OA-23); this denial was of the claim sent to {denier} as if it were primary"
                            + _taken_note(second)}
        if cat in SHORT:
            # an underpayment or downcode is settled when the payer that paid short paid the shortfall later (95%), net of
            # its own payment a reversal took back (a reversal and the same amount paid again is no money), or when its
            # newest answer allowed the usual amount. A second payer's payment (its share of the coinsurance) never counts.
            mine_ = [x for x in later_paid if _same_payer(row_group(x)[0], denier) and x["status"] not in SECOND_STATUS]
            taken = sum(x["paid"] or 0 for x in own if x.get("reversed_by") and (x["paid"] or 0) > 0)
            net = sum(x["paid"] or 0 for x in mine_) - taken
            ps = _ev(f).get("paid_short")
            if isinstance(ps, dict):
                # a level denial detection sized at what a later payment left (paid_short, DN2): that payment is in its size
                # already, so only money beyond it pays the rest, as selfcheck.later_payments counts it. Else $44 of the
                # visit's $90 read as 95% of the $46 it left, and closed the item (DN2 review)
                net -= int(ps.get("paid_cents") or 0)
            # a line the payer put wholly on the patient (detect's build 1, paid $0): a later payment pays what the patient
            # owed of the allowed amount, and only what the payer allowed above the item's own allowed amount is the gap (the
            # check of 5 Dec, problem 1: paid again at the same allowed amount, the item said to mark it Paid)
            on_pt = bool(_ev(f).get("to_patient")) and not (f.get("paid_cents") or 0)
            if on_pt:
                net = max([x.get("allowed") or 0 for x in mine_] or [0]) - (f.get("allowed_cents") or 0)
            # an item the archive rules sized at what a later payment left (partly_topped_up): that payment is in its size
            # already, so the payments pay it only where they reach the whole gap it had. Else $10 of a $14 gap closed the
            # $4 it left as paid
            part = _ev(f).get("archive_rule") or {}
            gap = max(f.get("shortfall_cents") or 0, int(part.get("size_before_cents") or 0) if part.get("reclass") == "partly_topped_up" else 0)
            need = int(0.95 * gap)
            newest = max(mine_, key=lambda r: (r["date"] or "", r.get("line_key") or "")) if mine_ else None
            exp = f.get("expected_cents") or 0
            at_rate = bool(newest) and exp > 0 and (newest.get("allowed") or 0) >= int(0.99 * exp)
            if any(_after_other_payer(x) for x in mine_) and not any(_after_other_payer(x) for x in own):
                # an answer after the first one's payment (CARC 23) can be the second plan of a couple, with the same payer: it
                # pays the patient's share and names a price of its own. Only what the answers brought in all, beyond what the
                # first had allowed, pays what is missing
                before = [x for x in own if not x.get("reversed_by")]
                brought = _brought_in_all(before, mine_)
                net = min(net, brought - sum(max(x.get("allowed") or 0, (x["paid"] or 0) + _share_left(x)) for x in before))
                at_rate = at_rate and brought >= int(0.99 * exp)
            if mine_ and (net >= max(1, need) or at_rate):
                x = newest
                got = (f"Allowed {usd(net)} more on a later remittance: {_paid_by(x)} allowed {usd(x.get('allowed'))} and paid "
                       f"{usd(x.get('paid'))} on {day(x['date'])} (check ending {x['check_tail']})" if on_pt and net >= max(1, need) else
                       f"Paid again on a later remittance: {usd(net)} more by {_paid_by(x)} on {day(x['date'])} (check ending "
                       f"{x['check_tail']})" if net >= max(1, need) else
                       f"Paid at the usual rate on a later remittance: {_paid_by(x)} allowed {usd(x.get('allowed'))} on {day(x['date'])} "
                       f"(check ending {x['check_tail']}), at least the usual {usd(exp)}")
                return {"rule": "paid_later_835", "cents": max(0, net), "date": x["date"], "payer": x["payer"], "check_tail": x["check_tail"],
                        "source": "835", "text": got + _taken_note(mine_)}
        else:
            # a denial is settled by a later payment of the line as a payer that pays first; a second payer's payment of its
            # share (claim status 2, 3, 20, 21 from another payer, or another payer's answer processed after another payer's,
            # CARC 22 or 23 whatever its claim status: a supplement's share sent with claim status 1, fx-ledger-r1-3, as
            # detect.later_payment reads it; DN2 fourth review) never settles the primary's denial. With no expected
            # amount, a payment must reach half of what the payer allowed (else half the charge less its reductions)
            prim = [x for x in later_paid if not ((x["status"] in SECOND_STATUS or _after_other_payer(x))
                                                  and not _same_payer(row_group(x)[0], denier))
                    and not (next_payer and not _same_payer(row_group(x)[0], denier))]
            paid = sum(x["paid"] or 0 for x in prim)
            # the claim to a next payer with no expected amount: its payment must reach half of what the first payer's
            # answer left to the patient (the share that claim bills), not half of what the next payer allowed (NEW1). With
            # no first payer's answer by the item's day on an 835 (its payment only in EMA, or an 835 dated after), the share
            # is what EMA's A/R shows the claim to the next payer holding
            share = sum(a for x in first_answers for _c, a in put_on_patient(x) if a > 0) if next_payer else 0
            if second_cov and not first_answers:
                share = max(0, int(f.get("charge_cents") or 0))
            floor = thr if thr > 1 else max(1, share // 2) if share else _close_floor(own, prim)
            if whole_claim:
                # a service the claim bills at $0.00 (a post-operative visit no payer pays) needs no payment of its own
                # (T-N7; fx-ledger-r2-6)
                keys = set(_service_keys(f)) - _zero_billed(f)
                got = {(x["svc"], c) for x in prim for c in (x["code"], x["ocode"]) if c}
                if not keys <= got:
                    prim = []           # a service of the claim has no payment of its own since the send: not paid
            if prim and paid >= floor:
                x = prim[0]
                return {"rule": "paid_later_835", "cents": paid, "date": x["date"], "payer": x["payer"], "check_tail": x["check_tail"],
                        "source": "835", "text": f"Paid on a later remittance: {usd(paid)} by {_paid_by(x)} on {day(x['date'])} "
                                                 f"(check ending {x['check_tail']})" + _taken_note(prim)}
    # the payer answered the line again and sent its payment to the patient (reason 100, "payment made to the patient"): the
    # practice's money is with the patient
    if cat in ("denial", "bundling"):
        got = _paid_to_patient(fx, [x for x in stand if (x["date"] or "") > after and _same_payer(row_group(x)[0], denier) and same_line(x)], tot,
                               [x for x in stand if not _same_payer(row_group(x)[0], denier) and same_line(x)])
        if got:
            return got
    # paid under another claim id (the corrected claim) on a check EMA posted to this service's own line, at the payer's rate
    # for the item (the owner's order of 8 Dec 2026). Short of that rate it is no proof: _decide keeps the rest listed
    if cat in ("denial", "bundling"):
        cc = paid_on_corrected_claim(fx)
        if cc and cc["full"]:
            return {"rule": CORRECTED_RULE, "cents": cc["cents"], "date": cc["date"], "payer": cc["payer"], "check_tail": cc["check_tail"],
                    "source": "835", "watch": False, "text": cc["text"], "rows": cc["rows"], "posted": cc["posted"], "read": cc["read"]}
    # reprocessed to the patient: a reversal of the denial and a new answer with the patient's share and no payment
    if cat in ("denial", "bundling"):
        reproc = [x for x in stand if (x["date"] or "") > mine and (x["paid"] or 0) == 0 and x["status"] in ("1", "19")
                  and any(g == "PR" and c in PATIENT_SHARE and a > 0 for g, c, a in x["adj"])
                  and any(r["status"] == "22" and (r["date"] or "") > mine for r in rows)]
        if reproc:
            x = reproc[-1]
            pr = sum(a for g, c, a in x["adj"] if g == "PR" and c in PATIENT_SHARE)
            what = _pr_words(x["adj"])
            if not tot["n"] or tot["balance"] <= 0 or tot["several"]:
                return {"rule": "moved_to_patient", "cents": 0, "date": x["date"], "payer": x["payer"], "check_tail": x["check_tail"],
                        "source": "835", "patient_cents": pr,
                        "text": f"{row_words(x)} reversed the denial and reprocessed it on {day(x['date'])}: {usd(pr)} to the "
                                f"patient's {what}, nothing owed by the payer" + ("; EMA shows the patient paid" if tot["n"] and tot["balance"] <= 0
                                                                                  and tot["pat_paid"] else "")}
            return {"rule": "moved_to_patient_open", "cents": 0, "date": x["date"], "payer": x["payer"], "check_tail": x["check_tail"],
                    "source": "835", "patient_cents": pr, "patient_open": tot["balance"],
                    "text": f"{row_words(x)} reprocessed it on {day(x['date'])}: {usd(pr)} to the patient's {what}; "
                            f"EMA shows {usd(tot['balance'])} still open"}
    if oc == "patient" and tot["n"] and tot["balance"] <= 0:
        return {"rule": "moved_to_patient", "cents": 0, "date": o.get("outcome_on"), "payer": None, "source": "production",
                "text": f"Settled by the patient: EMA shows {usd(o.get('patient_after'))} paid by the patient after the denial and the line closed"}
    # forwarded to another carrier (CO-B11), and EMA shows the line paid and settled: the carrier paid (C08); its payment
    # can come before the remittance that says the claim was forwarded
    fwd = _forwarded(fx)
    if fwd and cat in MONEY and tot["n"] and tot["balance"] <= 0 and tot["ins_paid"] > 0:
        pays = [p for p in fx["ema"]["pays"] if (p["cents"] or 0) > 0]
        p = pays[-1] if pays else {}
        return {"rule": "forwarded_paid", "cents": tot["ins_paid"], "date": p.get("posted"), "payer": p.get("payer"),
                "check_tail": p.get("check_tail"), "source": "production",
                "text": f"Forwarded to {fwd['carrier']} and paid: EMA shows {usd(tot['ins_paid'])} from insurance on this line"
                        + (f" (posted {day(p.get('posted'))}, check ending {p.get('check_tail') or '?'}"
                           + ("" if p.get("in_835") else ", no 835") + ")" if p else "") + ", and the line settled"}
    # paid before this denial, by another plan or the same one (a duplicate, or the denial of a replacement claim)
    if cat in ("denial", "bundling") and not (f.get("paid_cents") or 0):
        # (the cents paid on a dose's first claim, at the token charge, are no payment of the claim at its price: token_drug.corrected)
        cents_only = set(_ev(f).get("token_dose_lines") or ())
        # (nor does a second payer's payment of a smaller share answer what the first payer leaves now: detect._answered_before)
        told = share.get("answered_before") if isinstance(share, dict) else None
        before = [x for x in stand if (x["date"] or "") < mine and (x["paid"] or 0) > 0 and (once or (lcns and x.get("lcn") in lcns))
                  and x.get("line_key") not in cents_only and not (told and not told["whole"] and x["date"] <= told["on"] and _same_payer(row_group(x)[0], denier))]
        carc = str(f.get("carc") or "")
        # a duplicate denial restating a payment EMA posted before it: the payer split the paid line into its payment and
        # its adjustments, each marked previously paid (B13 with PR-3, CO-45 and CO-253 lines adding up to the charge), C07
        if carc in DUP_CARCS and tot["n"] and tot["balance"] <= 0 and own:
            # each payment EMA posted, less what the payer took back of it since on the 835s and no item of its own carries
            # (EMA posts the payment and seldom the recoupment: fx-ledger-r1-4); a takeback worked on its own item is named
            prior = []
            for p in fx["ema"]["pays"]:
                if (p["posted"] or "") <= mine and (p["cents"] or 0) > 0 and (not p.get("group") or _same_payer(p.get("group"), denier)):
                    t = _ema_pay_taken(fx, p)
                    if p["cents"] - t["gone"] > 0:
                        prior.append(dict(p, cents=p["cents"] - t["gone"], taken_rows=t["rows"]))
            own_charge = sum(abs(x["charge"] or 0) for x in own if x.get("line_key"))
            pieces = [x for x in rows if x["claim_key"] == own[0]["claim_key"] and x.get("line_key") and x["svc"] == own[0]["svc"]
                      and x["status"] != "22"]
            hit = next((p for p in prior if p["cents"] == own_charge), None)
            if prior and (hit or (len(pieces) > 1 and sum(abs(x["charge"] or 0) for x in pieces) == tot["charges"])):
                p = hit or prior[-1]
                return {"rule": "paid_before_duplicate", "cents": p["cents"], "date": p["posted"], "payer": p["payer"],
                        "check_tail": p["check_tail"], "source": "production", "watch": False,
                        "text": f"Already paid: EMA shows {usd(p['cents'])} by {p['payer'] or 'the payer'} posted {day(p['posted'])} (check ending "
                                f"{p['check_tail'] or '?'}" + ("" if p["in_835"] else ", no 835") + "), before this duplicate denial, and the line "
                                "settled; the payer's later answer restates that payment" + _taken_note(p["taken_rows"])}
        replacement = any(x.get("freq") == "7" for x in own)
        as_primary = any(x["status"] in ("1", "4", "19") for x in own) or not own
        if before:
            x = max(before, key=lambda r: r["date"] or "")
            same = _same_payer(row_group(x)[0], denier)
            settled = not tot["n"] or tot["balance"] <= 0
            from . import second_payer
            # another plan's answer owes nothing only when it processed the claim as primary after another plan paid as
            # primary (two plans each taking itself for primary: the right one paid); a second payer's denial of the
            # coinsurance after the primary paid can still be owed. A payment processed after another payer's (CARC 22 or
            # 23, whatever its claim status) is a second payer's share, never a primary payment (fx-ledger-r1-3)
            if not same and settled and as_primary and x["status"] in ("1", "19") and not _after_other_payer(x):
                return {"rule": "paid_before_other_payer", "cents": x["paid"], "date": x["date"], "payer": x["payer"],
                        "check_tail": x["check_tail"], "source": "835",
                        "text": f"Already paid: {usd(x['paid'])} by {_paid_by(x)} on {day(x['date'])}, before this denial; "
                                + (second_payer.allows_less(fx, own, x) or f"{whose(payer_words(f))} denial is another plan's answer and owes nothing")
                                + _taken_note([x])}
            # a payment whose takeback is worked on an item of its own: EMA's open balance may be that takeback, posted (the
            # restatement of the payment is not the takeback's work: fx-ledger-r1-1)
            listed_back = bool(x.get("taken_listed")) and tot["balance"] <= min(x.get("taken") or 0, x["paid"] or 0)
            if same and (carc in DUP_CARCS or replacement) and (settled or listed_back):
                note = _taken_note([x])
                return {"rule": "replacement_denied_paid" if replacement else "paid_before_duplicate", "cents": x["paid"],
                        "date": x["date"], "payer": x["payer"], "check_tail": x["check_tail"], "source": "835", "watch": True,
                        "text": (f"Paid {usd(x['paid'])} on {day(x['date'])} on the original claim; the payer denied the replacement claim"
                                 + (note or " and has not taken the payment back: watch for a takeback") if replacement else
                                 f"Already paid {usd(x['paid'])} on {day(x['date'])} (check ending {x['check_tail']})"
                                 + (f", and left {usd(told['patient'])} on the patient" if told and told["patient"] else "")
                                 + "; this denial is of a duplicate" + note)}
            # the same payer paid this service before, the payment still stands (no reversal, no takeback naming the
            # claim) and brought at least what this line should: the later denial answers another copy of the claim (a
            # superseded original after the corrected claim was paid, C62), whatever its reason
            takeback = taken_back_since(fx, x["date"])
            # the same line: its line control number (EMA keeps it across submissions), or neither line has one and the
            # code is on the claim once; a second unit or lesion billed on its own line is never closed by the first one's
            # payment
            twin = [y for y in before if _same_payer(row_group(y)[0], denier)
                    and ((lcns and y.get("lcn") in lcns) or (not lcns and not y.get("lcn") and once) or (once and charged_once(fx)))]
            x = max(twin, key=lambda r: r["date"] or "") if twin else x
            # (never for a second payer's denial of the share the first payer left, DN7: what it had paid of the share by then is
            # under half of it, and the item is sized at what that payment left)
            if twin and settled and (x["paid"] or 0) >= thr and not takeback and not isinstance(share, dict):
                if x.get("back_on"):
                    return {"rule": "paid_before_same_payer", "cents": x["paid"], "date": x["date"], "payer": x["payer"],
                            "check_tail": x["check_tail"], "source": "835", "watch": True,
                            "text": f"Already paid: {usd(x['paid'])} by {x['payer']} on {day(x['date'])} (check ending {x['check_tail']}). The payer "
                                    f"took that payment back with this refusal, and by {day(x['back_on'])} it had sent the money again: nothing "
                                    "more is owed. Watch for a takeback"}
                return {"rule": "paid_before_same_payer", "cents": x["paid"], "date": x["date"], "payer": x["payer"],
                        "check_tail": x["check_tail"], "source": "835", "watch": True,
                        "text": f"Already paid: {usd(x['paid'])} by {x['payer']} on {day(x['date'])} (check ending {x['check_tail']}), and the "
                                "payment still stands; this later denial answers another copy of the claim, so nothing more is owed: "
                                "watch for a takeback"}
        left_to_it = _left_by_first(fx)
        if left_to_it:
            fx["paid_first_partial"] = left_to_it
            return None
        pb = o.get("paid_before_first") or {}
        if (o.get("paid_before") or 0) > 0 and tot["n"] and tot["balance"] <= 0 and pb:
            # what EMA counts as paid before, less what the payer took back of those payments since on the 835s and no item
            # of its own carries, where EMA never posted the takeback (its own posted takebacks are netted in its figures
            # already): EMA's line looks settled on money that is gone (fx-ledger-r1-4)
            gone, named = 0, []
            anchor = str(o.get("anchor") or mine)
            for p in fx["ema"]["pays"]:
                if (p["cents"] or 0) <= 0:
                    continue
                t = _ema_pay_taken(fx, p)
                if (str(t["date"] or "") <= mine) if t["rows"] else ((p["posted"] or "") < anchor):
                    gone += t["gone"]
                    named += t["rows"]
            posted_back = sum(-(p["cents"] or 0) for p in fx["ema"]["pays"] if (p["cents"] or 0) < 0)
            left = o["paid_before"] - max(0, gone - posted_back)
            left -= min(left, _first_cents(fx))
            if gone and left > 0:
                # the first payer's payment is gone, and what stands of EMA's money is the second payer's part beside it: that part
                # never paid the service (ema_money)
                left -= min(left, sum(m["cents"] for m in ema_money(fx) if m["kind"] == "next"))
            # (EMA posts an insurer's two plans under one name: the remittance of its check tells which one paid, _plans_apart)
            plan = next((p["other_plan"] for p in fx["ema"]["pays"] if p.get("other_plan") and (p["posted"], p.get("check_tail")) == (pb.get("date"), pb.get("check_tail"))), None)
            same = not plan and (_same_payer(_grp_kind(pb.get("payer"))[0], denier) if pb.get("payer") else True)
            # a second payer's refusal of the share is no other plan's answer: what the first payer paid does not pay it (the
            # read of 24 Dec 2026). Medicaid as the last payer pays only up to its own price, below what was paid: closed as before
            share_owed = not same and not as_primary and f.get("payer_kind") != "medicaid"
            if left > 0 and not share_owed and (not same or carc in DUP_CARCS or replacement):
                return {"rule": "paid_before_other_payer" if not same else "paid_before_duplicate", "cents": left,
                        "date": pb.get("date"), "payer": pb.get("payer"), "check_tail": pb.get("check_tail"), "source": "production",
                        "watch": same,
                        "text": f"Already paid: EMA shows {usd(left)} by {plan or pb.get('payer') or 'insurance'} on {day(pb.get('date'))}, "
                                "before this denial, and the line settled" + ("" if not same else "; this denial is of a duplicate")
                                + _taken_note(named)}
        # a Medicaid plan's denial of a service another payer had paid first, or a duplicate denial of one the same payer
        # had paid first: EMA's payments on the item's own lines, payer by payer (fix6)
        first = paid_first_elsewhere(fx)
        if first:
            return first
    # an underpayment whose allowed amounts on the date and code add up to the usual rate (a line split across claims)
    if cat in SHORT and (f.get("expected_cents") or 0) > 0:
        # the payer split the line across claims of one remittance (MA15): the pieces share the line control number
        pieces = [x for x in stand if x.get("line_key") and lcns and x.get("lcn") in lcns and (x["date"] or "") == mine]
        allowed = sum(x["allowed"] or 0 for x in pieces)
        nclaims = len({x["claim_key"] for x in pieces})
        # the pieces: across claims of one remittance (MA15), or lines of one claim that share the line control number
        # (a payer paying one service as two lines, C27)
        if len(pieces) > 1 and allowed >= int(0.99 * f["expected_cents"]):
            where = f"across {nclaims} claims" if nclaims > 1 else f"into {len(pieces)} lines of the claim"
            return {"rule": "paid_in_full_split", "cents": allowed, "date": mine, "payer": f.get("payer_name"),
                    "source": "835", "text": f"Paid in full: the payer split {f.get('procedure_code')} {where} on the remittance of {day(mine)}, "
                                             f"and their allowed amounts add up to {usd(allowed)}, the usual rate"}
        # everybody's money on the service together: a second payer that allowed more than the first pays the difference with its
        # share (the owner's decision of 22 Dec 2026: a short payment is listed only where nothing else paid the rest). Where a
        # part is still missing, _decide sizes the item at that
        rest = rest_missing(fx, stand, once, tot)
        if rest and rest["left_cents"]:
            fx["rest_missing"] = rest
        elif rest:
            x, ema = rest["last"] or {}, rest["by"] == "ema"
            whole = f"the usual allowed amount of {usd(rest['usual_cents'])}" + (f" for the {rest['lines']} lines" if rest["lines"] > 1 else "")
            return {"rule": {"835": "paid_in_full_835s", "ema": "paid_in_full_ema"}.get(rest["by"], "paid_in_full_split"),
                    "cents": tot["ins_paid"] if ema else rest["ours"] + rest["others"], "date": None if ema else x.get("date") or mine,
                    "payer": None if ema else x.get("payer") or f.get("payer_name"), "check_tail": None if ema else x.get("check_tail"),
                    "source": "production" if ema else "835",
                    "text": f"Paid in full: {_rest_paid_words(f, rest, tot)}, " + (
                        f"together all but {usd(rest['under_cents'])} of {whole}" if rest["under_cents"] else f"together at least {whole}")
                    + ("" if ema else _taken_note(rest["rows"]))}
        # (an item whose own answer allowed nothing, a denied level say, has no payment to add to: EMA's figures alone say)
        if once and tot["n"] and not tot["several"] and tot["balance"] <= 0 and tot["ins_paid"] + tot["pat_paid"] >= int(0.99 * f["expected_cents"]):
            return {"rule": "paid_in_full_ema", "cents": tot["ins_paid"], "date": None, "payer": None, "source": "production",
                    "text": f"Paid in full: EMA shows {usd(tot['ins_paid'])} from insurance and {usd(tot['pat_paid'])} from the patient on this "
                            f"line, at least the usual allowed amount of {usd(f['expected_cents'])}"}
    # a claim RemitWatch saw no answer to, that EMA shows paid
    if sig in CLAIM_SIGNALS and tot["n"]:
        sent = _ev(f).get("sent") or f.get("service_date") or ""
        # the claim to a next payer is paid only by that payer: EMA's posting of the first payer's payment never shows it
        # paid (NEW1)
        paid = [p for p in fx["ema"]["pays"] if (p["cents"] or 0) > 0 and (p["posted"] or "") >= sent
                and not (next_payer and not _same_payer(p.get("group") or _grp_kind(p["payer"])[0], denier))]
        cents = sum(p["cents"] for p in paid)
        if cents > 0 and tot["balance"] <= 0:
            p0 = paid[0]
            return {"rule": "claim_paid_in_ema", "cents": cents, "date": p0["posted"], "payer": p0["payer"], "check_tail": p0["check_tail"],
                    "source": "production", "text": f"Paid: EMA shows {usd(cents)} paid by {p0['payer'] or 'the payer'} from {day(p0['posted'])} "
                                                    f"(check ending {p0['check_tail']}{', no 835' if not p0['in_835'] else ''}), and the claim settled"}
    return None


def _pr_words(adj: list) -> str:
    kinds = {c for g, c, a in adj if g == "PR" and a > 0}
    words = [w for c, w in (("1", "deductible"), ("2", "coinsurance"), ("3", "copay")) if c in kinds]
    return " and ".join(words) or "share"


def credit_of(fx: dict) -> int:
    """A credit EMA shows on the item's line that insurance money made (over $1, and not patient money that cannot be
    split between two claims): the amount, as a positive number of cents, else 0."""
    tot = _ema_line_totals(fx)
    if tot["n"] and not tot["several"] and tot["balance"] < -100 and tot["ins_paid"] > 0 and -tot["balance"] <= tot["ins_paid"]:
        return -tot["balance"]
    return 0


def _forwarded(fx: dict) -> dict | None:
    """The item's own answer forwarded the claim to another carrier (CO-B11, or claim status 19 naming a crossover
    carrier on a $0 answer): {'carrier', 'date'}."""
    f = fx["item"]
    mine = f.get("payment_date") or ""
    if str(f.get("carc") or "") == "B11":
        own = [x for x in fx["r835"]["rows"] if (x["date"] or "") == mine]
        carrier = next((x.get("crossover") for x in own if x.get("crossover")), None)
        return {"carrier": carrier or "the proper payer", "date": mine}
    return None


def _close_floor(own: list[dict], pays: list[dict]) -> int:
    """What a later payment must reach to settle a denial whose expected amount is unknown: half of what the paying answer
    allowed, else half of the line's charge less its routine reductions. Never one cent: a second payer's coinsurance is
    not the payer paying (M4)."""
    allowed = max((x.get("allowed") or 0 for x in pays), default=0)
    if allowed > 0:
        return max(1, allowed // 2)
    x = own[0] if own else None
    if not x:
        return 1
    co = sum(a for g, c, a in x["adj"] if g == "CO" and c in CONTRACTUAL_CARCS)
    return max(1, ((x["charge"] or 0) - co) // 2)


# ------------------------------------------------------------------------------- paid first, by another payer or the same
# The payer-name rules' catch-all for a name with MEDICAID in it (codes.PAYER_RULES). EMA names a company's Medicaid plan
# "<company> Medicaid Community Plan" and the state's own program "Medicaid of <state>": both land in it, so the company a
# name begins with is what tells them apart. On real data a Medicare Advantage company's checks are posted under such a
# name, and read as the state's Medicaid they looked like the denying payer's own (fix6).
MEDICAID_CATCH_ALL = "Medicaid (other)"


def _ema_names(conn: sqlite3.Connection) -> dict[str, str]:
    """Which payer each EMA payer name stands for, by the remittances EMA posted under it: {EMA payer name: the 835 payer
    name of most of the checks EMA posted under that name that are exactly an 835's trace (ema_checks)}."""
    if not _table(conn, "ema_checks") or not _table(conn, "transactions") or "trace_key" not in _cols(conn, "ema_checks"):
        return {}
    per: dict[str, dict] = {}
    for name, payer, n in conn.execute("""SELECT c.payer, t.payer_name, COUNT(*) FROM ema_checks c
                                          JOIN transactions t ON t.transaction_key = c.trace_key
                                          WHERE c.match = 'exact' AND c.payer IS NOT NULL AND t.payer_name IS NOT NULL
                                          GROUP BY c.payer, t.payer_name"""):
        per.setdefault(name, {})[payer] = n
    return {name: max(c.items(), key=lambda kv: (kv[1], kv[0]))[0] for name, c in per.items()}


def _ema_payer_is_denier(fx: dict, p: dict) -> bool | None:
    """Whether a payment (or $0 answer) EMA posted is the denying payer's own: its check is one of that payer's remittances
    on the bill; else EMA posts that payer's remittances under its name (_ema_names); else its name says so (the name
    rules, a company's plan in the Medicaid catch-all keeping the company its name begins with). None when nothing names
    the payer. p: {'payer', 'check'}."""
    f = fx["item"]
    if p.get("other_plan"):
        return False
    denier = f.get("payer_group") or _grp_kind(f.get("payer_name"))[0]
    names = {x["payer"] for x in fx["r835"]["rows"] if x.get("payer") and _same_payer(row_group(x)[0], denier)}
    if f.get("payer_name"):
        names.add(f["payer_name"])
    chk = p.get("check")
    if chk:
        for x in fx["r835"]["rows"]:
            if x.get("trace") and _same_check(chk, x["trace"]):
                return x.get("payer") in names
    name = str(p.get("payer") or "")
    m = ((fx.get("ctx") or {}).get("ema_names") or {}).get(name)
    if m:
        return m in names or _same_payer(_grp_kind(m)[0], denier)
    g = _grp_kind(name)[0] if name else (p.get("group") or "")
    if not g:
        return None
    if g == MEDICAID_CATCH_ALL and _family(name) != _family(g):
        return _family(name) == _family(denier)
    return _same_payer(g, denier)


def _left_by_first(fx: dict) -> dict | None:
    """The services of a claim a Medicaid plan refused whole that the first payer priced and left to the patient, where EMA alone shows that
    payer's answer: Medicaid weighs that payer's money service by service, so what it paid for the claim's other services pays none of these
    (31 Dec 2026: visits wholly on the deductible were closed as already paid). {'paid', 'owed', 'worth', 'open' (cents), 'payer', 'date',
    'in_835', 'services': [(code, what the first payer paid of it)]}, as fx['paid_first_partial'], or None.
    Such a service brought less than half of Medicaid's own price of it (detect's 'each_worth'); Medicaid owes the rest of that price, at most
    what the first payer's price left of the charge. A $0 answer with no reduction under the contract says nothing was priced: that is the
    first payer's own refusal, never a share. What the patient paid is not owed."""
    f = fx["item"]
    worth = _ev(f).get("each_worth")            # (detection keeps it for a whole claim a Medicaid plan refused, and nothing else)
    if not isinstance(worth, dict):
        return None
    mine, out, total, first = str(f.get("payment_date") or "")[:10], [], 0, None
    for ln in fx["ema"]["lines"]:
        at_ = lambda x: (x["link"], x["svc"], x["cpt"]) == (ln["link"], ln["svc"], ln["cpt"])       # noqa: E731
        pays = [p for p in fx["ema"]["pays"] if at_(p) and _ema_payer_is_denier(fx, p) is False]
        if not pays:
            continue
        paid = sum(p["cents"] for p in pays)
        total, first = total + max(0, paid), first or pays[0]
        price = worth.get(f"{ln['cpt']} {ln['svc']}") or 0
        cut = sum(z["contr"] for z in fx["ema"]["reasons"] if at_(z) and (z["first"] or "") < mine)
        room = (ln.get("charges") or 0) - cut - paid - max(0, ln.get("pat_paid_joined") or 0)
        if ln["cpt"] not in ("G2211", "99024") and cut > 0 and 2 * paid < price and min(price - paid, room) > 100:
            out.append((ln["cpt"], max(0, paid), min(price - paid, room), price, ln.get("balance") or 0))
    if not out:
        return None
    return {"paid": total, "owed": sum(x[2] for x in out), "worth": sum(x[3] for x in out), "open": sum(x[4] for x in out), "payer": first["payer"],
            "date": first["posted"], "in_835": bool(first.get("in_835")), "services": [x[:2] for x in out]}


def paid_first_elsewhere(fx: dict) -> dict | None:
    """A denial the payments EMA posted before it already settle, as paid_proof's proof, or None (fix6):
    - a Medicaid plan denied a service whose first payer on EMA's claim is another plan, after a payer other than the
      Medicaid plan paid it: Medicaid pays after other insurance and only up to its own rate, and the member cannot be
      billed, so its denial leaves no money to recover (the rule EMA-only denials follow, ema_checks C5) ('paid_first_other_payer');
    - a duplicate denial (CO-18, B13) of a service the same payer paid first, whatever share of a second payer is still
      open on the line ('paid_before_duplicate').
    Counted: the payments on the item's own EMA lines (never the surgery center's; for a claim's item, a line whose charge
    is the claim's lines' to the cent; for a line's item, a code the claim carries once), payer by payer, posted before the
    item's remittance and net of that payer's later takebacks, and never a payment whose remittance was reversed. For a
    duplicate denial they reach half of what the item should bring. For a Medicaid denial they reach the whole of it:
    Medicaid owes up to its own rate less what the first payer paid, so a first payment under that rate leaves the rest
    owed, and the item stays work, its basis naming what is still Medicaid's to pay (fx['paid_first_partial'], money-9).
    A takeback the 835s name for the claim after the first payment keeps the item as work (the ledger's takeback reasons:
    WO, FB, J1, with CS and 72 netting, money-8). EMA's postings decide, never its claim status; a person's status decides
    before any of this."""
    f = fx["item"]
    if f.get("category") not in ("denial", "bundling") or (f.get("paid_cents") or 0) > 0 or f.get("signal") in EMA_ONLY:
        return None
    own = own_rows(fx)
    if any((x["paid"] or 0) > 0 for x in own if x["status"] != "22"):
        return None
    mine = str(f.get("payment_date") or "")[:10]
    denier = f.get("payer_group") or _grp_kind(f.get("payer_name"))[0]
    medicaid = f.get("payer_kind") == "medicaid" or "medicaid" in str(denier or "").lower()
    dup = str(f.get("carc") or "") in DUP_CARCS
    if not mine or not (medicaid or dup):
        return None
    keys = set(_service_keys(f))
    if f.get("line_key") and not code_once(fx):
        return None                 # EMA's line holds the code for another line of the claim as well
    lines = []
    for ln in fx["ema"]["lines"]:
        if (ln["svc"], ln["cpt"]) not in keys or ln.get("facility"):
            continue
        if not f.get("line_key"):
            charge = sum(x["charge"] or 0 for x in own if x.get("line_key") and x["status"] != "22" and x["svc"] == ln["svc"]
                         and ln["cpt"] in (x["code"], x["ocode"]))
            if charge and charge != (ln.get("charges") or 0):
                continue            # EMA's line holds this code for other claims' lines too
        lines.append(ln)
    if not lines:
        return None
    if medicaid and not dup and not all(_ema_payer_is_denier(fx, {"payer": ln.get("primary_payer")}) is False for ln in lines):
        return None                 # the Medicaid plan is the one EMA bills first (or EMA names no first payer)
    reversed_traces = [x["trace"] for x in fx["r835"]["rows"] if x.get("trace") and x.get("reversed_by")]
    counted: list[dict] = []
    for ln in lines:
        ps = [p for p in fx["ema"]["pays"] if p["link"] == ln["link"] and p["svc"] == ln["svc"] and p["cpt"] == ln["cpt"]
              and (p["cents"] or 0) != 0]
        for name in sorted({p["payer"] for p in ps}):
            mine_ps = [p for p in ps if p["payer"] == name]
            before = [p for p in mine_ps if (p["posted"] or "") < mine]
            pos = [p for p in before if p["cents"] > 0]
            if not pos or any(_same_check(p["check"], t) for p in pos for t in reversed_traces):
                continue
            who = _ema_payer_is_denier(fx, pos[0])
            if who is None or who != dup:
                continue            # a Medicaid denial counts another payer's money; a duplicate denial its own payer's
            kept = before + [p for p in mine_ps if (p["posted"] or "") >= mine and p["cents"] < 0]
            if sum(p["cents"] for p in kept) > 0:
                counted += kept
    total = sum(p["cents"] for p in counted)
    # a duplicate denial restates its payer's own payment: half of what the item should bring settles it. Medicaid as second
    # payer pays up to its own rate: the first payer's payments must reach the whole of what the item should bring
    worth = int(f.get("expected_cents") or f.get("shortfall_cents") or 0)
    need = _threshold(f) if dup else worth
    if need <= 1:
        # nothing says what the item should bring: half of what its own EMA lines charge
        need = max(1, sum(ln.get("charges") or 0 for ln in lines) // 2)
    # half of what the item should bring: a first payment under it never settles the denial. With nothing to say what the
    # item should bring, that is the floor of half its own EMA charges above (fx-ledger-r2-3: never _threshold's one cent)
    half = _threshold(f) if worth > 1 else need
    if total <= 0:
        return None
    pos = sorted((p for p in counted if p["cents"] > 0), key=lambda p: (p["posted"] or "", p["check"]))
    first = pos[0]
    if taken_back_since(fx, first["posted"]):
        return None                 # a takeback named for the claim since: the payment may not stand (money-8)
    if total < need:
        if dup or total < half:
            return None
        # the first payer paid part of what Medicaid allows: the rest of it is still Medicaid's to pay, up to what EMA shows
        # open on the line. Nothing of it open in EMA leaves nothing to recover, as when the first payment reached the rate
        open_ = sum(ln.get("balance") or 0 for ln in lines)
        owed = max(0, min(worth - total, open_))
        if owed > 0:
            fx["paid_first_partial"] = {"paid": total, "owed": owed, "worth": worth, "open": open_, "payer": first["payer"],
                                        "date": first["posted"], "in_835": bool(first.get("in_835"))}
            return None
    rows = [{"source": "production", "kind": "payment", "date": p["posted"], "payer": p["payer"], "cents": p["cents"],
             "check_tail": p["check_tail"], "in_835": bool(p.get("in_835")), "line": f"{p['cpt']} {p['svc']}",
             "text": (f"EMA posted {usd(p['cents'])} from {p['payer'] or 'insurance'} on {day(p['posted'])} for {p['cpt']} "
                      f"(check ending {p['check_tail'] or '?'}" + ("" if p.get("in_835") else ", no 835") + ")"
                      if p["cents"] > 0 else
                      f"EMA posted a takeback of {usd(-p['cents'])} by {p['payer'] or 'insurance'} on {day(p['posted'])} for {p['cpt']}")}
            for p in sorted(counted, key=lambda p: (p["posted"] or "", p["cpt"], p["check"]))]
    # the words stay under the 300 characters a stored basis keeps: the checks are in the rows
    open_ = sum(ln.get("balance") or 0 for ln in lines)
    paid = f"EMA posted {usd(total)} on {day(first['posted'])}" + ("" if first.get("in_835") else " (no 835)")
    if dup:
        text = (f"Already paid: EMA posted {usd(total)} from {first['payer'] or denier} on {day(first['posted'])}"
                + ("" if first.get("in_835") else " (no 835)") + ", before this duplicate denial: it restates that payment"
                + (f"; the second payer's share of {usd(open_)} is still open in EMA" if open_ > 0 else ""))
        rule = "paid_before_duplicate"
    else:
        text = (f"Already paid by {first['payer']}: {paid}, before this {denier} denial. As second payer, Medicaid pays only up to "
                "its own rate and the member cannot be billed: no money to recover"
                + (f"; {usd(open_)} is still open in EMA" if open_ > 0 else ""))
        rule = "paid_first_other_payer"
    return {"rule": rule, "cents": total, "date": first["posted"], "payer": first["payer"], "check_tail": first["check_tail"],
            "source": "production", "watch": True, "text": text, "rows": rows}


CONTRACTUAL_CARCS = frozenset({"45", "253", "144", "59", "131", "94", "237", "2", "23"})
COB_CARCS = frozenset({"22"})
CHECK_HINTS = ("Possibly paid", "Processed on claim", "Partly paid")
# work-now rules whose next step is a check before anything else: never a packet, a fax or a bulk appeal
CHECK_RULES = ("check_first", "settled_in_ema", "note_says_paid", "post_backed_out", "post_charge_voided", "patient_side_credit",
               SENT_TO_PATIENT_RULE)
# what an item whose billing note says the payer paid says (the note reader, the owner's decision of 2 Dec 2026)
NOTE_PAID_WORDS = "A note says it was paid; EMA does not show the payment yet: check EMA"
# appeal_block for a work-now item whose next step is not an appeal (unit B's bulk SQL reads appeal_block IS NULL): its
# route's reason, in unit C's BLOCK_WORDS
ROUTE_BLOCKS = {"decide": "check_first", "corrected": "corrected", "call": "call", "cob": "cob", "eob_first": "eob_first",
                "bill_secondary": "bill", "bill_patient": "bill", "post": "post", "refund": "credit", "contract": "owner",
                "policy": "owner", "fees": "fees", "repricing": "batch"}


def _same_check(a: Any, b: Any) -> bool:
    """Two check or trace numbers are one: equal letters and digits (leading zeros dropped), or the longer ends with the
    shorter of at least 8 (EMA keeps some check numbers cut short)."""
    x = re.sub(r"[^A-Za-z0-9]", "", str(a or "")).upper().lstrip("0")
    y = re.sub(r"[^A-Za-z0-9]", "", str(b or "")).upper().lstrip("0")
    if not x or not y:
        return False
    if x == y:
        return True
    s, longer = sorted((x, y), key=len)
    return len(s) >= 8 and longer.endswith(s)


def check_money(fx: dict) -> list[dict]:
    """The item's line check by check, the 835 against EMA: {'tk', 'trace_tail', 'date', 'payer', 'group', 'method',
    'net_835' (every answer of the line on that 835, reversals included), 'ema' (EMA's money posted under the same check),
    'ema_rows', 'reversal' (the 835 reverses an answer of the line)}. EMA's posting belongs to a check by the 835 the
    checks table matched it to (trace_key), else by the check's whole number, never by its last four characters."""
    by: dict = {}
    for x in fx["r835"]["rows"]:
        if not x.get("line_key"):
            continue
        d = by.setdefault(x.get("tk"), {"tk": x.get("tk"), "trace": x.get("trace"), "trace_tail": x.get("check_tail"),
                                       "date": x.get("date"), "payer": x.get("payer"), "group": row_group(x)[0],
                                       "method": x.get("method"), "net_835": 0, "ema": 0, "ema_rows": 0, "reversal": False})
        d["net_835"] += x["paid"] or 0
        d["reversal"] = d["reversal"] or x["status"] == "22"
    for p in fx["ema"]["pays"]:
        hit = by.get(p.get("trace_key")) if p.get("trace_key") else None
        if hit is None and p.get("check"):
            hit = next((d for d in by.values() if d.get("trace") and _same_check(p["check"], d["trace"])), None)
        if hit is not None:
            hit["ema"] += p["cents"] or 0
            hit["ema_rows"] += 1
    return sorted(by.values(), key=lambda d: (d["date"] or "", d["trace_tail"] or ""))


def _ema_takebacks(fx: dict) -> list[dict]:
    """EMA's takebacks (negative insurer postings) on the item's EMA claims, any line of them (_ema's 'link_negs'), else
    on the item's own lines."""
    negs = fx["ema"].get("link_negs")
    if negs is None:
        negs = [p for p in fx["ema"]["pays"] if (p["cents"] or 0) < 0]
    return negs


def plb_unbooked(fx: dict) -> list[dict]:
    """Takebacks (PLB WO or 72) whose reference names the item's claim that EMA shows no takeback for. What EMA holds under the
    number of the remittance that withheld says it first (_under_its_number): it agrees with that remittance, or EMA had the
    takeback there and it was taken off again (marked 'off'). Where it says neither, no negative posting on the item's EMA
    claims matches its amount within a cent, alone, summed by posting day (EMA often books one takeback as several rows of
    one day, over several lines) or all of them together (sweep fix 3, A). One the same remittance gave back is none
    (_kept_back)."""
    plb = _kept_back(fx["r835"].get("plb") or [])
    if not plb:
        return []
    neg = _ema_takebacks(fx)
    by_day: dict[str, int] = {}
    for n in neg:
        by_day[str(n.get("posted") or "")[:10]] = by_day.get(str(n.get("posted") or "")[:10], 0) + (n["cents"] or 0)
    booked = {abs(n["cents"] or 0) for n in neg} | {abs(c) for c in by_day.values()} | ({abs(sum(n["cents"] or 0 for n in neg))} if neg else set())
    out = []
    for p in plb:
        said = _under_its_number(fx, neg, plb, p)
        if said == "off":
            out.append(dict(p, off=True))
        elif not said and not any(abs(b - abs(c or 0)) <= 1 for b in booked for c in (p["cents"], p.get("took") or p["cents"])):
            out.append(p)
    return out


def _under_its_number(fx: dict, neg: list[dict], plb: list[dict], p: dict) -> str | None:
    """What EMA holds on the item's claims under the number of the remittance that withheld `p`, every posting there netted,
    against what that remittance paid the claim less what it withheld of it. 'booked': they agree (a takeback split over
    lines and checks; or one taken out of a payment of its own size, of which EMA has neither: nothing moved). 'off': EMA had
    a takeback there and holds none of it any more, so a person took the posting off again; that remittance is on file and
    withheld the money, so EMA's books are wrong whatever they show (29 Dec 2026: such a visit read as paid). None where they
    say neither, and on a remittance that reverses the claim itself: its own postings are that reversal's."""
    tk, trace = p.get("tk"), p.get("trace")
    its = [x for x in fx["r835"].get("bill_rows") or [] if tk and x.get("tk") == tk]
    if not tk or any(x.get("status") == "22" for x in its):
        return None
    here = lambda check, key: key == tk or bool(trace and _same_check(check, trace))        # noqa: E731
    paid = sum(x.get("paid") or 0 for x in its)
    held = sum(cents for check, key, cents in fx["ema"].get("link_nets") or [] if here(check, key))
    if abs(held - (paid - sum(abs(q["cents"] or 0) for q in plb if q.get("tk") == tk))) <= 1:
        return "booked"
    return "off" if held >= paid - 1 and any(here(n.get("check"), n.get("trace_key")) for n in neg) else None


def _kept_back(plb: list[dict]) -> list[dict]:
    """The takebacks (PLB WO or 72) naming the item's claim, each less what the very same remittance gave back for the claim (a
    WO, CS or 72 entry below $0 naming it): money taken and given back on one check never moved, so nothing is there to post
    (24 Dec 2026: the steps asked to post one). A takeback cut so keeps what was first taken ('took'), as EMA may have posted
    it. Money given back on another remittance stays an entry of its own (_plb_netted nets it by the payer)."""
    left = {i: int(p["cents"] or 0) for i, p in enumerate(plb)}
    for i, p in enumerate(plb):
        if p["reason"] not in ("WO", "CS", "72") or left[i] >= 0 or not p.get("tk"):
            continue
        for j, t in enumerate(plb):
            if t["reason"] in ("WO", "72") and left[j] > 0 and t.get("tk") == p["tk"]:
                part = min(left[j], -left[i])
                left[j], left[i] = left[j] - part, left[i] + part
    return [p if left[i] == int(p["cents"] or 0) else dict(p, cents=left[i], took=int(p["cents"] or 0))
            for i, p in enumerate(plb) if p["reason"] in ("WO", "72") and (abs(left[i]) > 1 or left[i] == int(p["cents"] or 0))]


def plb_unposted(fx: dict, checks: list[dict] | None = None) -> list[dict]:
    """The provider-level takebacks (PLB WO or 72) naming the item's claim that EMA never posted and no reversal of the
    same payer company accounts for: each a takeback of its own (unposted_takebacks, the story's balance line). Payer
    company by company (sweep fix 3, A): its PLBs on a check that carries its own reversal of the claim are that
    reversal's recoupment; on its other checks they are the negative balance a reversal carried forward (FB), recouped
    later and often in parts, as far as its reversals of the claim took back; a PLB of a negative amount gives money back
    and nets against its takebacks. Another company's reversal accounts for none of them: a supplement's recoupment
    beside Medicare's own reversal and reprocessing is a takeback of its own. What is left is listed newest first, the
    last one cut to what is left."""
    return _plb_netted(fx, check_money(fx) if checks is None else checks, plb_unbooked(fx))


def _plb_netted(fx: dict, checks: list[dict], plbs: list[dict]) -> list[dict]:
    """plb_unposted's netting of any provider-level takebacks naming the claim (`plbs`), payer company by company: what
    no reversal of the same company accounts for, newest first, the last one cut to what is left."""
    from .settled import same_company
    own = fx["r835"]["rows"] + list(fx["r835"].get("day_rows") or [])
    by_co: list[tuple[str, list]] = []
    for p in plbs:
        who = row_group(p)[0] if p.get("payer") else ""
        hit = next((ps for k, ps in by_co if who and k and same_company(k, who)), None)
        if hit is None:
            by_co.append((who, [p]))
        else:
            hit.append(p)
    out: list[dict] = []
    for who, ps in by_co:
        revs = [d for d in checks if d["reversal"] and who and same_company(who, d["group"])]
        rest = [p for p in ps if not any((p.get("tk") and p["tk"] == d["tk"])
                                         or (p.get("trace") and d.get("trace") and _same_check(p["trace"], d["trace"])) for d in revs)]
        took = sum(max(0, -sum(x["paid"] or 0 for x in own if x.get("tk") == d["tk"] and x["status"] == "22")) for d in revs)
        left = sum(p["cents"] or 0 for p in rest) - took
        for p in sorted((p for p in rest if (p["cents"] or 0) > 0), key=lambda p: (p["date"] or "", p["cents"]), reverse=True):
            if left <= 1:
                break
            part = min(p["cents"], left)
            out.append(p if part == p["cents"] else dict(p, cents=part))
            left -= part
    return out


def unposted_takebacks(fx: dict) -> dict:
    """Takebacks on the payer's 835 that EMA never posted on the item's line (EMA then shows money the payer took back):
    per check that carries a reversal of the line, EMA's money under that check less the 835's net under it; and each
    provider-level takeback (PLB WO or 72) naming the claim with no takeback in EMA, unless the same payer company's
    reversal accounts for it (a reversal and its PLB recoupment are one takeback, never counted twice; another payer's
    reversal on another check never hides it: sweep fix 3, A). {'cents', 'rows': [{'cents', 'date', 'payer',
    'check_tail', 'kind'}]}; nothing when EMA does not hold the line."""
    if not fx["ema"]["lines"]:
        return {"cents": 0, "rows": [], "cut": []}
    rows = []
    checks = check_money(fx)
    for d in checks:
        if d["reversal"] and d["ema"] - d["net_835"] > 0:
            rows.append({"cents": d["ema"] - d["net_835"], "date": d["date"], "payer": d["payer"], "check_tail": d["trace_tail"],
                         "kind": "reversal", "group": d["group"]})
    for p in plb_unposted(fx, checks):
        rows.append({"cents": abs(p["cents"] or 0), "date": p["date"], "payer": p.get("other_plan") or p["payer"], "check_tail": p["check_tail"], "kind": "plb",
                     "reason": p["reason"], **({"off": True} if p.get("off") else {})})
    rows, cut = _within_held(fx, checks, rows)
    return {"cents": sum(r["cents"] for r in rows), "rows": rows, "cut": cut}


def _co_of(name: Any, cos: list[dict]) -> dict | None:
    """The company of `cos` a payer group belongs to (settled.same_company), else None."""
    from .settled import same_company
    if not name or name == "Unknown":
        return None
    return next((c for c in cos if same_company(c["payer"], name)), None)


def _without_a_day(fx: dict, checks: list[dict]) -> list[dict]:
    """The bill's answers of the item's codes that give no day of service (many second insurers' do): the item's own rows leave them out, so a
    supplement that paid a claim three times and took one payment back read as takebacks alone (29 Dec 2026). Only where the bill has those
    codes on no other day than the item's: else nothing says which day such an answer is about."""
    keys = _service_keys(fx["item"])
    codes, days, taken = {c for _d, c in keys}, {d for d, _c in keys}, {d["tk"] for d in checks}
    mine = [x for x in fx["r835"].get("bill_rows") or [] if x.get("line_key") and {x.get("code"), x.get("ocode")} & codes]
    if any(x.get("svc") and x["svc"] not in days for x in mine):
        return []
    return [x for x in mine if not x.get("svc") and x.get("tk") not in taken]


def _payer_money(fx: dict, checks: list[dict]) -> list[dict]:
    """#675: each payer company's money on the item's services, [{'payer', 'paid', 'ema'}]: what its 835s leave it (every
    answer's net, reversals included, those that give no day of service too (_without_a_day), less its provider-level takebacks
    naming the claim that none of its reversals accounts for: plb_unposted's netting over every takeback, booked in EMA or not),
    and what EMA holds of its money (each
    posting under the company of the 835 check it was posted under, else of EMA's payer group or name; a takeback EMA
    posted under a number no 835 carries is left out: _ema_negs_elsewhere)."""
    cos: list[dict] = []

    def co(name: Any) -> dict | None:
        if not name or name == "Unknown":
            return None
        hit = _co_of(name, cos)
        if hit is None:
            hit = {"payer": name, "paid": 0, "ema": 0}
            cos.append(hit)
        return hit
    for d in checks:
        c = co(d["group"])
        if c is not None:
            c["paid"] += d["net_835"] or 0
    for x in _without_a_day(fx, checks):
        c = co(row_group(x)[0])
        if c is not None:
            c["paid"] += x["paid"] or 0
    every = [p for p in fx["r835"].get("plb") or [] if p["reason"] in ("WO", "72")]
    for p in _plb_netted(fx, checks, every):
        c = co(row_group(p)[0] if p.get("payer") else None)
        if c is not None:
            c["paid"] -= abs(p["cents"] or 0)
    by_tk = {d["tk"]: d for d in checks if d.get("tk")}
    away = {id(e["pay"]): e for e in _ema_negs_elsewhere(fx, checks)}
    for p in fx["ema"]["pays"]:
        d = by_tk.get(p.get("trace_key")) if p.get("trace_key") else None
        if d is None and p.get("check"):
            d = next((d for d in checks if d.get("trace") and _same_check(p["check"], d["trace"])), None)
        if d is None and (p["cents"] or 0) < 0 and id(p) not in away:
            continue        # money that went back outside the 835s (a refund the practice sent): not EMA's booking of a takeback
        names = ([d["group"]] if d is not None else [away[id(p)]["company"]] if id(p) in away
                 else [p.get("group"), _grp_kind(p.get("payer"))[0] if p.get("payer") else None])
        c = next((x for x in (_co_of(n, cos) for n in names) if x is not None), None)
        if c is not None:
            c["ema"] += p["cents"] or 0
    return cos


def _ema_negs_elsewhere(fx: dict, checks: list[dict]) -> list[dict]:
    """#675: EMA's takebacks (negative postings) on the item's lines under a check none of the item's 835 answers came on
    that an 835 carries: the check of a later recoupment naming the claim (a provider-level takeback, PLB WO or 72: its
    payer company is the recoupment's, 'recoup' True), or another check an 835 carries (EMA's payer group or name).
    [{'pay' (the posting), 'company' (a payer group name), 'recoup'}]. A negative posting under a number no 835 carries
    (a refund the practice sent, say) is none of them: it is money that went back outside the 835s, never a takeback of
    theirs EMA booked, and counting it would hide a payer that recovered the same money twice."""
    tks = {d["tk"] for d in checks if d.get("tk")}
    recoup = [q for q in fx["r835"].get("plb") or [] if q["reason"] in ("WO", "72") and (q["cents"] or 0) > 0]
    out = []
    for p in fx["ema"]["pays"]:
        if (p["cents"] or 0) >= 0 or (p.get("trace_key") and p["trace_key"] in tks):
            continue
        if p.get("check") and any(d.get("trace") and _same_check(p["check"], d["trace"]) for d in checks):
            continue
        under = next((q for q in recoup if (p.get("trace_key") and q.get("tk") == p["trace_key"])
                      or (p.get("check") and q.get("trace") and _same_check(p["check"], q["trace"]))), None)
        if under is not None and under.get("payer"):
            out.append({"pay": p, "company": row_group(under)[0], "recoup": True})
        elif p.get("in_835") or p.get("trace_key"):
            out.append({"pay": p, "company": p.get("group") or (_grp_kind(p["payer"])[0] if p.get("payer") else None), "recoup": False})
    return out


def ema_takebacks_elsewhere(fx: dict, checks: list[dict]) -> list[dict]:
    """#675: _ema_negs_elsewhere by the payer company of the item's 835 checks they belong to: [{'payer', 'cents' (above
    zero), 'recoup' (all of it under the checks of later recoupments naming the claim)}]. The story's balance line counts
    them against that company's reversals: a reversal recouped later is posted in EMA under the recoupment's check."""
    cos: list[dict] = []
    for d in checks:
        if d["group"] and d["group"] != "Unknown" and _co_of(d["group"], cos) is None:
            cos.append({"payer": d["group"], "cents": 0, "recoup": True})
    for e in _ema_negs_elsewhere(fx, checks):
        c = _co_of(e["company"], cos)
        if c is not None:
            c["cents"] -= e["pay"]["cents"] or 0
            c["recoup"] = c["recoup"] and e["recoup"]
    return [c for c in cos if c["cents"] > 0]


def _within_held(fx: dict, checks: list[dict], rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """#675 (sweep 3, the judged list of 4 Dec 2026): a payer's takebacks EMA never posted explain a credit only as far as
    EMA holds more of that payer's money than its 835s leave it (_payer_money). A takeback of a payment EMA never posted
    either (the duplicate it recouped, the answer whose repayment EMA never posted) took back nothing EMA holds, and a
    reversal the payer recouped by provider-level takebacks on later checks is posted in EMA as those recoupments. Where
    a company's takebacks are more than that, by more than $1, they are cut to it: first its provider-level takebacks EMA
    never booked, newest first (each still to post under the check that took it), then its reversals, newest first; the
    last one counted keeps its whole amount ('of_cents'). A company whose 835s leave it less than nothing on the item (its
    takebacks naming the claim are more than it ever paid on it: interest, another claim's recoupment, or an answer before
    the archive) counts no more than EMA holds of its money: EMA is never asked to post a payer below nothing on a claim,
    and the part counted says so ('capped': check the payer's notice for the rest). Returns (rows, cut): the rows, and for
    each company cut {'payer', 'paid', 'ema', 'took', 'counted'} (the proof rows of _cut_rows)."""
    if not rows:
        return rows, []
    money = _payer_money(fx, checks)
    revs = [d for d in checks if d["reversal"]]

    def company(r: dict) -> dict | None:
        return _co_of(r.get("group") or (_grp_kind(r.get("payer"))[0] if r.get("payer") else None), money)
    out, cut, done = [], [], set()
    for m in money:
        mine = [r for r in rows if id(r) not in done and company(r) is m]
        if not mine:
            continue
        done.update(id(r) for r in mine)
        if any(r.get("off") for r in mine):
            continue        # EMA had it on this claim, all of it: all of it goes back, whatever this one service of the claim still holds
        took = sum(r["cents"] for r in mine)
        room = max(0, m["ema"] - max(0, m["paid"]))
        if took <= room + 100:
            continue
        own_revs = [d for d in revs if _co_of(d["group"], [m]) is m]
        plbs = [p for p in plb_unbooked(fx) if (p["cents"] or 0) > 0 and p.get("payer") and _co_of(_grp_kind(p["payer"])[0], [m]) is m
                and not any((p.get("tk") and p["tk"] == d["tk"]) or (p.get("trace") and d.get("trace") and _same_check(p["trace"], d["trace"]))
                            for d in own_revs)]
        cands = [{"cents": p["cents"], "date": p["date"], "payer": p["payer"], "check_tail": p["check_tail"], "kind": "plb",
                  "reason": p["reason"]} for p in sorted(plbs, key=lambda p: (p["date"] or "", p["cents"]), reverse=True)]
        cands += sorted((r for r in mine if r["kind"] != "plb"), key=lambda r: r["date"] or "", reverse=True)
        left, kept = room, []
        for r in cands:
            if left <= 100:
                break
            part = min(r["cents"], left)
            kept.append(r if part == r["cents"] else dict(r, cents=part, of_cents=r["cents"], capped=m["paid"] < 0))
            left -= part
        out.append((mine, kept))
        cut.append({"payer": m["payer"], "paid": m["paid"], "ema": m["ema"], "took": took, "counted": sum(r["cents"] for r in kept)})
    if not cut:
        return rows, []
    dropped = {id(r) for mine, _k in out for r in mine}
    return [r for r in rows if id(r) not in dropped] + [r for _m, kept in out for r in kept], cut


def _cut_rows(fx: dict, tb: dict) -> list[dict]:
    """#675: the proof of each company whose takebacks were cut to what EMA holds of its money (_within_held)."""
    if not (tb or {}).get("cut"):
        return []
    where = "claim" if fx["item"].get("signal") == "CREDIT_BALANCE" else "line"
    as_of = next((ln.get("as_of") for ln in fx["ema"]["lines"] if ln.get("as_of")), None) or _ev(fx["item"]).get("ema_as_of")
    out = []
    for c in tb["cut"]:
        who = whose(group_words(c["payer"], "The payer"))
        tail = (f"only {usd(c['counted'])} of its {usd(c['took'])} in takebacks is still to post" if c["counted"] > 0 else
                f"none of its {usd(c['took'])} in takebacks is still to post")
        left = (f"{who} 835s take back {usd(-c['paid'])} more than they pay on this {where}, and" if c["paid"] < 0 else
                f"{who} 835s leave it {usd(c['paid'])} on this {where} and")
        out.append({"source": "835", "kind": "proof", "date": as_of, "cents": c["counted"],
                    "text": f"{left} EMA holds {usd(c['ema'])} of its money: {tail}"})
    return out


def takeback_rows(fx: dict, tb: dict, credit: int) -> list[dict]:
    """The proof of a credit that is only takebacks EMA never posted (credit_unposted_takeback): each takeback (payer, day,
    amount, check), the 835 payments of the same payer that the takeback undoes or replaces, and EMA's credit with the day
    its report reaches."""
    from .settled import same_company
    out: list[dict] = []
    whos = set()
    for r in tb.get("rows") or []:
        who = name_words(r.get("payer"), "The payer")
        whos.add(_grp_kind(r.get("payer"))[0] if r.get("payer") else "The payer")
        what = (f"a provider-level adjustment {r.get('reason') or 'WO'} naming this claim" if r.get("kind") == "plb" else "a reversal")
        check = f"check ending {r['check_tail']}, " if r.get("check_tail") else ""
        # #675: a takeback counted in part (what EMA still holds of the payer's money) says how much of it is still to post
        tail = f"{usd(r['cents'])} of it is still to post in EMA" if r.get("of_cents") else "EMA shows no takeback"
        out.append({"source": "835", "kind": "takeback", "date": r.get("date"), "cents": r["cents"],
                    "text": f"{who} took back {usd(r.get('of_cents') or r['cents'])} on {day(r.get('date'))} ({check}{what}); {tail}"})
    paid: dict = {}
    for x in fx["r835"]["rows"]:
        if x["status"] == "22" or (x["paid"] or 0) <= 0 or not any(same_company(w, row_group(x)[0]) for w in whos):
            continue
        k = x.get("tk") or x.get("claim_key")
        p = paid.setdefault(k, {"date": x["date"], "cents": 0, "payer": row_words(x), "check_tail": x.get("check_tail")})
        p["cents"] += x["paid"] or 0
    for p in sorted(paid.values(), key=lambda p: (p["date"] or "", p["check_tail"] or "")):
        out.append({"source": "835", "kind": "payment", "date": p["date"], "cents": p["cents"],
                    "text": f"{p['payer']} paid {usd(p['cents'])} on {day(p['date'])}" + (f" (check ending {p['check_tail']})" if p.get("check_tail") else "")})
    out += _cut_rows(fx, tb)
    as_of = next((ln.get("as_of") for ln in fx["ema"]["lines"] if ln.get("as_of")), None) or _ev(fx["item"]).get("ema_as_of")
    out.append({"source": "production", "kind": "credit", "date": as_of, "cents": credit,
                "text": f"EMA shows a credit of {usd(credit)}" + (f" (its report of {day(as_of)})" if as_of else "")})
    return out


# #677 (the owner's decision of 4 Dec 2026): the payer's answers after which a patient who paid for the service out of pocket
# settled it, as settled.settled_by_patient closes a denial the patient paid in full. The claim is not the payer's (another
# payer's, not its member, its coverage dates: WRONG_PAYER_CARCS) or the service is not covered (96 non-covered charges, 204
# not covered under the patient's current plan, 49 routine or preventive). A reason that puts the money on the practice (45,
# 16, 252, A1 and the rest) is never one of them: the patient may then be owed a refund
NOT_OURS_OR_NOT_COVERED = WRONG_PAYER_CARCS | frozenset({"96", "204", "49"})

# #677's exception (release check of 4 Dec 2026, F7): an answer that names another payer to bill (NM1*PR, the corrected
# priority payer) while that payer has not answered the claim. Built and switched off: the owner decided on 4 Dec 2026 that
# #677 closes such a credit too, as a denial the patient paid in full is closed, rather than list the patient's payment as
# a refund while the named payer has not answered. True turns the hold on: the service is then listed as it was before
# #677 until the named payer answers. A named Medicaid plan keeps the credit listed either way (_names_medicaid)
NAMED_PAYER_HOLDS = False
# payer groups that hold many payers or every name the rules place only roughly: a name in one is matched by its own words
_LOOSE_GROUPS = frozenset({"Unknown", "Medicare (other)", "Medicaid (other)"})


def _own_words(name: Any) -> str:
    return " ".join(re.findall(r"[A-Z0-9]+", str(name or "").upper()))


def _payer_answered(name: str, pid: str, rows: list[dict]) -> bool:
    """Whether the payer an 835 named to bill (`name`, `pid`: its name and its id, either may be missing) has answered the
    claim: one of `rows` (the bill's standing answers, every submission, paid or denied) comes from that payer's own id or
    its own name, or from its company and kind of plan (settled.same_company, and the kind codes.payer_group_kind gives:
    commercial, Medicare Advantage, Medicaid...) where the payer name rules know both names. A company's other plan is
    another payer: its commercial plan's answer is no answer of its Medicaid or Medicare Advantage plan (the release check
    of rv-fix). A name the rules do not know, or one only a group of many payers holds, is matched by its own words only,
    as detect._one_payer joins two sends: never by a first word it shares with another payer."""
    from .codes import normalize_payer
    from .detect import MANY_PAYER_GROUPS
    from .settled import same_company
    own, ident = _own_words(name), _own_words(pid)
    grp, kind = normalize_payer(name) if own else ("Unknown", "other")
    known = kind != "other" and grp not in _LOOSE_GROUPS and grp not in MANY_PAYER_GROUPS
    for y in rows:
        if ident and _own_words(y.get("payer_id")) == ident:
            return True
        if own and _own_words(y.get("payer")) == own:
            return True
        if not known or not y.get("payer"):
            continue
        yg, yk = normalize_payer(y["payer"])
        rg, rk = row_group(y)
        if yk != "other" and yg not in _LOOSE_GROUPS and yg not in MANY_PAYER_GROUPS and rk == kind and same_company(grp, rg):
            return True
    return False


def _named_payer_waits(fx: dict, mine: list[dict]) -> bool:
    """#677's exception (NAMED_PAYER_HOLDS): one of the answers to the service names a payer to bill (NM1*PR: its name, its
    id, or both) that has not answered the claim (_payer_answered: by its id, its name, or its company and kind of plan)."""
    if not NAMED_PAYER_HOLDS:
        return False
    rows = standing_rows(list(fx["r835"]["rows"]) + list(fx["r835"].get("day_rows") or ()))
    for x in mine:
        name, pid = str(x.get("corrected") or "").strip(), str(x.get("corrected_id") or "").strip()
        if (name or pid) and not _payer_answered(name, pid, rows):
            return True
    return False


def _names_medicaid(mine: list[dict]) -> bool:
    """One of the answers names a Medicaid plan to bill (NM1*PR, by a name the payer name rules place or a Medicaid brand:
    codes.names_medicaid_plan): the 835 says the patient is that plan's member, and what a Medicaid plan's member paid is a
    refund question (_patient_paid_may_settle)."""
    from .codes import names_medicaid_plan
    return any(names_medicaid_plan(x.get("corrected")) for x in mine)


def _not_ours_answers(fx: dict, ln: dict, standing: list[dict]) -> tuple[list[dict], set] | None:
    """#677: the standing 835 answers to an EMA line's service (its day and code) and their reasons ((group, code) pairs),
    when there is at least one, every one paid nothing, is no Medicaid plan's, and gives only reasons of
    NOT_OURS_OR_NOT_COVERED, none names a Medicaid plan to bill (_names_medicaid), and none names another payer to bill
    that has not answered the claim (_named_payer_waits); else None. Never under the owner's switch patient_paid_settles
    off or for a Medicaid plan's member (_patient_paid_may_settle: what such a member paid is a refund question)."""
    if not _patient_paid_may_settle(fx):
        return None
    mine = [x for x in standing if (x["svc"] or "")[:10] == ln["svc"] and ln["cpt"] in (x["code"], x["ocode"])]
    if not mine:
        return None
    said: set = set()
    for x in mine:
        if (x["paid"] or 0) != 0 or row_group(x)[1] == "medicaid":
            return None
        here = {(g, c) for g, c, a in x["adj"] if a}
        if not here or any(c not in NOT_OURS_OR_NOT_COVERED for _g, c in here):
            return None
        said |= here
    if _names_medicaid(mine) or _named_payer_waits(fx, mine):
        return None
    return mine, said


def _claim_side_settled(ln: dict) -> int | None:
    """The charge an EMA claim line holds on the claim's own link when that side is settled by itself: 0 for a line with no
    charge, no insurer money and no write-down (the charge was posted off the link only); the charge for a line whose own
    insurance money and reductions add up to it to the cent, none of them negative (the list fix of 11 Dec 2026: a payer
    paid the line in full less sequestration and EMA posted the same). None otherwise: something on the claim's side is
    open, or was taken back."""
    c, i, k, n = (int(ln.get(x) or 0) for x in ("charges", "ins_paid", "contractual", "noncontractual"))
    if c == i == k == n == 0:
        return 0
    if c > 0 and min(i, k, n) >= 0 and c == i + k + n:
        return c
    return None


def credit_off_claim(fx: dict) -> dict | None:
    """A credit only the patient's money makes on an EMA claim line whose own side is settled by itself (_claim_side_settled:
    no charge on the claim's link at all, or its own charge met to the cent by its insurance money and reductions), where
    EMA posted a charge for the service off the claim's link, beside that money (sweep fix 3, P2; the list fix of 11 Dec
    2026 for a line with a charge of its own): the line's balance takes the patient's money off but never adds the charge
    that money cancels. Every credit line is so, its patient money comes from the one claim line of the patient's day and
    code (pat_join 'one'), and those postings off the link carry the charge and net to $0 (charge = patient paid + patient
    adjustments); and either no cash was paid (adjustments only) or the payer's standing 835 answer put at least the
    patient's payment on the patient (PR, never PR-22, which holds it for another payer). Then there is no credit. Or (#677,
    the owner's decision of 4 Dec 2026) every standing answer to a service the patient paid for paid nothing and said the
    claim is not the payer's or the service is not covered (_not_ours_answers): the patient settled it ('rule'
    credit_settled_by_patient), as a denial the patient paid in full is (settled.settled_by_patient), under the same owner's
    switch and never for a Medicaid plan's member. A patient who paid for a service the payer put on the practice, or for a
    second charge of a service its payer paid in full, may be owed a refund: never here. {'text', 'rows', 'rule' when it is
    not credit_settled_off_claim}, else None."""
    f = fx["item"]
    lines = fx["ema"]["lines"]
    # (the claim's other lines may hold charges: a line with no credit makes none, and each credit line is read on its own)
    if f.get("signal") != "CREDIT_BALANCE" or not lines:
        return None
    standing = [x for x in standing_rows(fx["r835"]["rows"]) if x.get("line_key")]
    rows, parts, said = [], [], set()
    for ln in sorted(lines, key=lambda ln: -(ln.get("pat_charge_joined") or 0)):
        ch = int(ln.get("pat_charge_joined") or 0)
        pp, pa = int(ln.get("pat_paid_joined") or 0), int(ln.get("pat_adj_joined") or 0)
        own = _claim_side_settled(ln)
        if ln.get("pat_join") != "one" or ch <= 0 or own is None or ch - pp - pa != 0:
            return None
        if pp > 0:
            prs = [(x, sum(a for g, c, a in x["adj"] if g == "PR" and c != "22" and a > 0)) for x in standing
                   if (x["svc"] or "")[:10] == ln["svc"] and ln["cpt"] in (x["code"], x["ocode"])]
            best = max(prs, key=lambda t: (t[1], t[0]["date"] or ""), default=None)
            if best is not None and best[1] + 1 >= pp:
                x = best[0]
                codes = ", ".join(sorted({f"PR-{c}" for g, c, a in x["adj"] if g == "PR" and c != "22" and a > 0}))
                rows.append({"source": "835", "kind": "answer", "date": x["date"],
                             "text": f"{row_words(x)} put {usd(best[1])} of {ln['cpt']} on the patient ({codes}) on {day(x['date'])}"})
            else:
                nos = _not_ours_answers(fx, ln, standing)
                if nos is None:
                    return None
                mine, here = nos
                said |= here
                for x in sorted(mine, key=lambda x: x["date"] or ""):
                    codes = ", ".join(sorted(f"{g}-{c}" for g, c, a in x["adj"] if a))
                    rows.append({"source": "835", "kind": "answer", "date": x["date"],
                                 "text": f"{row_words(x)} paid nothing on {ln['cpt']} of {day(ln['svc'])} and said the claim is not "
                                         f"its own or the service is not covered ({codes}) on {day(x['date'])}"})
        parts.append((ln, ch, pp, pa, own))
        if own:
            # the claim's own side, settled by itself: the second charge below is the only one the patient's money meets
            ins, off = int(ln.get("ins_paid") or 0), int(ln.get("contractual") or 0) + int(ln.get("noncontractual") or 0)
            rows.append({"source": "production", "kind": "claim_line", "date": ln.get("as_of"),
                         "text": f"{ln['cpt']} of {day(ln['svc'])}: the claim's own line is settled by itself, its charge {usd(own)} = "
                                 f"insurance paid {usd(ins)} + {usd(off)} taken off as the payer's reductions"})
        rows.append({"source": "production", "kind": "off_claim", "date": ln.get("as_of"),
                     "text": f"{ln['cpt']} of {day(ln['svc'])}: EMA's postings without the claim's link carry "
                             + ("a second charge of " if own else "the charge ") + f"{usd(ch)}, "
                             f"the patient's payments of {usd(pp)} and adjustments of {usd(pa)}, and nothing is left"})
    ln, ch, pp, pa, own = parts[0]
    more = f" (and {len(parts) - 1} more line{'s' if len(parts) > 2 else ''} alike)" if len(parts) > 1 else ""
    if said:
        # the patient's money settled it (#677): the denial side's words (settled.settled_by_patient), the share taken off the
        # patient's balance named as there. The sentence is kept to the 300 characters a state's words keep (put), the more
        # lines last: the rows name every line
        adj = f"; {usd(pa)} was taken off the patient's balance with no reason on file" if pp + 100 < ch and pa > 0 else ""
        text = (f"Settled by the patient: EMA shows the patient paid {usd(pp)} of the {usd(ch)} charge, no insurance money and nothing "
                f"left; the payer said another payer covers it or it is not covered ({', '.join(sorted(f'{g}-{c}' for g, c in said))}), "
                f"so no refund is due{adj}{more}")
        return {"text": text, "rows": rows, "rule": "credit_settled_by_patient"}
    if own:
        # the list fix of 11 Dec 2026: the line's own charge is settled, and the credit is only the patient's side meeting a
        # second charge the line's balance never counts
        ins, off = int(ln.get("ins_paid") or 0), int(ln.get("contractual") or 0) + int(ln.get("noncontractual") or 0)
        text = (f"The claim's line is settled by itself (charge {usd(own)} = insurance paid {usd(ins)} + {usd(off)} taken off), and EMA "
                f"posted a second charge of {usd(ch)} for it without the claim's link: patient paid {usd(pp)} + patient adjustments "
                f"{usd(pa)} cancel it, nothing left{more}. There is no credit")
        return {"text": text, "rows": rows}
    text = (f"EMA holds this service's charge and the patient's payments on postings without the claim's link: charge {usd(ch)} = "
            f"patient paid {usd(pp)} + patient adjustments {usd(pa)}, nothing left{more}. There is no credit")
    return {"text": text, "rows": rows}


def credit_parts(f: dict, st: dict) -> tuple[int, int]:
    """#676: (the payer's part, the patient's part) of the credit an item says is owed back (st['credit_cents']); the two
    always add up to it. The patient's part is what they paid above their share (detection's figures, the 835s' where they
    size the credit), never more than the credit; the rest is the payer's. A part within the dollar goes with the other
    one, as detection never names anyone for less: a patient's few cents stay in the payer's refund, so the payer's card
    asks for what the next step says, and where the payer's part is all but gone (takebacks EMA never posted took it
    back) the credit is the patient's, so the payer is never asked for the patient's money. Where detection names
    nobody (who overpaid is not clear), all of it is the payer's to check, but for what it read as the patient's beside
    insurers it cannot tell apart; where it names the patient alone, all of it is the patient's. A state decided by whose
    money it is (24 Dec 2026) says both itself (goes_back, patient_back): what insurers have to ask for is in neither."""
    if st.get("goes_back") is not None:
        return sum(int(c or 0) for _n, c, _p in st["goes_back"]), int(st.get("patient_back") or 0)
    credit = max(0, int(st.get("credit_cents") or 0))
    e = _ev(f)
    who = e.get("overpaid_by")
    if who == "check who overpaid" and e.get("owed_to") and sum(int(x[1] or 0) for x in e["owed_to"]) + 100 < int(e.get("credit_cents") or 0):
        who = "an insurer and the patient"
    if f.get("signal") != "CREDIT_BALANCE" or who in (None, "", "check who overpaid", "nobody"):
        return credit, 0
    if who == "the patient":
        return 0, credit
    pat = min(credit, max(0, int(e.get("patient_over_cents") or 0)))
    if pat <= 100:
        return credit, 0
    if credit - pat <= 100:
        return 0, credit
    return credit - pat, pat


def credit_owed(f: dict, left: int, tb: dict | None = None) -> dict:
    """Whose money what is left of a credit is (24 Dec 2026, remitwatch.refunds): {'asks': [[payer, cents]], the insurers' own,
    which each has to ask for; 'back': [[payer or None, cents, plan]], a government program's, or a plan nobody can name yet;
    'patient': cents, the patient's own; 'gap': cents nobody is owed, EMA's own posting}. They add up to `left`, the credit less
    the takebacks EMA never posted (`tb`), which come off the part of the payer that took them back. Detection read each
    payer's plan (evidence owed_to); an item saved before it did is read by the payer it names. Where detection found that less
    was paid too much than EMA's credit says (evidence real_over: once.really_overpaid), each part is what it found, and the
    rest is the gap."""
    theirs, mine = credit_parts(f, {"credit_cents": left})
    e = _ev(f)
    gap, real = 0, e.get("real_over")
    if isinstance(real, dict):
        mine = min(left, int(real.get("patient_cents") or 0))
        theirs = min(left - mine, int(real.get("insurers_cents") or 0))
        gap = left - theirs - mine if left - theirs - mine > 100 else 0
    parts = e.get("owed_to")
    if not parts:
        who = e.get("overpaid_by")
        named = who not in (None, "", "check who overpaid", "the patient", "nobody")
        name = f.get("payer_name") or f.get("payer_group") or who
        parts = [[name if named else None, theirs, refunds.plan_of(name, f.get("payer_group"), f.get("payer_kind")) if named else refunds.UNKNOWN]]
    took: dict[str, int] = {}
    for x in (tb or {}).get("rows") or []:
        if x.get("payer"):
            from .once import _company_of
            comp = _company_of(x.get("group"), x["payer"])
            took[comp] = took.get(comp, 0) + int(x.get("cents") or 0)
    asks, back = refunds.split(parts, theirs, took)
    return {"asks": asks, "back": back, "patient": mine, "gap": gap}


def _credit_no_insurer_paid(e: dict, own: dict, tb: dict) -> int:
    """How much of the insurers' own part of a credit no insurer paid, in cents: EMA's posting made it (a contractual posted too
    high). Known only where the first payer is cleared by its own 835s and EMA (once.credit_overpayer): it paid what it owed and
    left a share, so the other insurers together paid too much only what they hold above that share, less what they took back
    since. 0 where that explains it to the dollar, or where it is not known."""
    ov, said = e.get("overpayer"), e.get("second_said") or {}
    if tb.get("cents") or not own["asks"] or own["back"] or not isinstance(ov, dict) or not isinstance(ov.get("holders"), dict):
        return 0
    if int(said.get("held_cents") or 0) - int(said.get("owed_cents") or 0) > 100:
        return 0                                       # its own answer says it paid more than it owed, whatever the share was
    over = max(0, sum(int(c or 0) for c in ov["holders"].values()) - int(ov.get("share_cents") or 0))
    gap = sum(c for _n, c in own["asks"]) - over
    return gap if gap > 100 and not own["patient"] else 0


def _second_said_rows(e: dict) -> list[dict]:
    """The proof that a second payer was paid too much by its own answer (evidence second_said, once.really_overpaid)."""
    x = e.get("second_said") or {}
    held, owed = int(x.get("held_cents") or 0), int(x.get("owed_cents") or 0)
    if not x.get("payer") or held - owed <= 100:
        return []
    under = f", part of it posted in EMA under {x['other_name']}" if x.get("other_name") else ""
    return [{"source": "835", "kind": "proof", "date": e.get("ema_as_of"), "cents": held - owed,
             "text": f"By its own answer {x['payer']} owed {usd(owed)} and left the patient {usd(x.get('left_cents') or 0)}; it paid {usd(held)}"
                     f"{under}: {usd(held - owed)} more"}]


def _real_rows(e: dict) -> list[dict]:
    """The proof of how much was really paid too much on a claim whose credit in EMA says more (evidence real_over,
    once.really_overpaid): what the first payer's newest answer pays and leaves, what the insurers and the patient paid beyond
    it, and each payment EMA holds here that its own 835 pays on another claim."""
    real = e.get("real_over")
    if not isinstance(real, dict):
        return []
    as_of, (ins, pat), owed = e.get("ema_as_of"), real.get("received_cents") or (0, 0), real.get("owed_cents")
    theirs, second = int(real.get("insurers_cents") or 0), e.get("second_said") or {}
    over = theirs + int(real.get("patient_cents") or 0)
    text = (f"The first payer's newest answer pays {usd(owed[0])} and leaves a share of {usd(owed[1])}. {second['payer']}, second, owed "
            f"{usd(second.get('owed_cents') or 0)} by its own answer and left the patient {usd(second.get('left_cents') or 0)}; it paid "
            f"{usd(second.get('held_cents') or 0)} and the patient {usd(pat)}: {usd(over) if over else 'nothing'} was paid too much"
            if owed and second.get("payer") else
            f"The first payer's newest answer pays {usd(owed[0])} and leaves a share of {usd(owed[1])}. The insurers paid "
            f"{usd(theirs) + ' more than that' if theirs else 'no more than that'}, and the patient paid {usd(pat)}: "
            f"{usd(over) if over else 'nothing'} was paid too much" if owed else
            f"What the insurers paid and did not take back comes to {usd(ins)}, and the patient paid {usd(pat)}: no more than "
            f"{usd(over)} can go back")
    rows = [{"source": "835", "kind": "proof", "date": as_of, "cents": over, "text": text}]
    return rows + [{"source": "production", "kind": "proof", "date": on or as_of, "cents": int(c or 0), "check_tail": tail_,
                    "text": f"EMA holds {usd(c)} from {who or 'an insurer'} on this claim (posted {day(on) if on else 'on a day EMA does not give'}"
                            + (f", check ending {tail_}" if tail_ else "") + "), and that check's own 835 pays another claim"}
                   for c, on, tail_, who in real.get("elsewhere") or []]


def _credit_money_rows(e: dict, whole: int) -> list[dict]:
    """The proof of a credit nothing is sent for: what each insurer holds on the claim in EMA and when it was last posted, then
    the sum: what came in against what the claim was owed."""
    as_of, back = e.get("ema_as_of"), e.get("payers_back") or {}
    rows = [{"source": "production", "kind": "proof", "date": on or as_of, "cents": int(c or 0),
             "text": f"EMA: {n or 'an insurer'} paid {usd(c)} on this claim" + (f" and took back {usd(back[n])}" if back.get(n) else "")}
            for n, c, on, *_ in e.get("payers") or [] if int(c or 0)]
    ins, pat, owed = (e.get(k) for k in ("insurance_paid_cents", "patient_paid_cents", "owed_after_write_downs_cents"))
    if None not in (ins, pat, owed):
        rows.append({"source": "production", "kind": "credit", "date": as_of, "cents": int(whole or 0),
                     "text": f"EMA: insurance paid {usd(ins)} and the patient {usd(pat)}, and the claim was owed {usd(owed)} after its "
                             f"write-downs: a credit of {usd(whole)}"})
    return rows


def patient_credit(f: dict, st: dict) -> bool:
    """#676: all of the credit an item says is owed back is the patient's (credit_parts): refunded to the patient (or
    applied to another balance they owe, with their agreement); no payer is asked or named, and no payer's deadline runs."""
    theirs, mine = credit_parts(f, st)
    return f.get("signal") == "CREDIT_BALANCE" and mine > 0 and not theirs


def _credit_left(fx: dict, credit: int) -> tuple[int, dict]:
    """The part of a credit EMA shows that is money owed back, and the takebacks EMA never posted: a credit the unposted
    takebacks cover (within $1) is no refund at all, only a posting to fix."""
    tb = unposted_takebacks(fx)
    if credit <= 0 or tb["cents"] <= 0:
        return credit, tb
    left = credit - tb["cents"]
    return (0 if left <= 100 else left), tb


def _own_part_rows(e: dict) -> list[dict]:
    """The proof of how much of a credit several insurers paid is the named payer's own (once.credit_split)."""
    x = e.get("own_part")
    if not isinstance(x, dict) or not x.get("payer"):
        return []
    held, paid = int(x.get("ema_cents") or 0), int(x.get("paid_cents") or 0)
    return [{"source": "production", "kind": "proof", "date": e.get("ema_as_of"), "cents": held - paid,
             "text": f"EMA holds {usd(held)} of {x['payer']}'s money on this claim, and its newest answer paid {usd(paid)}: {usd(held - paid)} more"}]


def _overpayer_rows(ov: Any, as_of: Any = None) -> list[dict]:
    """The proof of who a credit names (remitwatch.once.credit_overpayer, M2): EMA's first payer its own 835s and EMA's
    postings clear, and what each other insurer holds in EMA against the share the first payer left on the patient."""
    if not isinstance(ov, dict) or not isinstance(ov.get("settled"), dict) or not ov["settled"]:
        return []
    first, held = next(iter(ov["settled"].items()))
    rows = [{"source": "835", "kind": "proof", "date": ov.get("answered_on"), "cents": held,
             "text": f"{first} paid what its 835s say it owed, and EMA holds just that ({usd(held)}): it overpaid nothing"}]
    hold = ov.get("holders") if isinstance(ov.get("holders"), dict) else {}
    for who, c in hold.items():
        rows.append({"source": "production", "kind": "proof", "date": as_of, "cents": c,
                     "text": f"{who} holds {usd(c)} in EMA, against the {usd(ov.get('share_cents') or 0)} share {first} left on the patient"})
    return rows


def _medicare_kept_rows(e: dict) -> list[dict]:
    """#674: why Medicare's 60 days stand on a credit that names nobody (remitwatch.once.credit_medicare_beside): Medicare's
    money in EMA, beside a payer holding more, that its own 835s and EMA's postings cannot clear."""
    k = e.get("medicare_kept")
    if not isinstance(k, dict) or not k.get("payer"):
        return []
    c = int(k.get("ema_cents") or 0)
    return [{"source": "production", "kind": "proof", "date": e.get("ema_as_of"), "cents": c,
             "text": f"{k['payer']} holds {usd(c)} in EMA, and its 835s and EMA's postings cannot rule out that it paid too much: "
                     "its 60 days stand"}]


def _takeback_payers(tb: dict) -> dict[str, int]:
    """Each payer's part of the takebacks EMA never posted, by the payer's name in words (name_words)."""
    whos: dict[str, int] = {}
    for x in (tb or {}).get("rows") or []:
        w = name_words(x.get("payer"))
        whos[w] = whos.get(w, 0) + int(x.get("cents") or 0)
    return whos


def _takeback_many(tb: dict) -> bool:
    """True when the takebacks EMA never posted are more than one payer's (the words then name each payer's part)."""
    return len(_takeback_payers(tb)) > 1


def _takeback_part(tb: dict, left: int | None = None) -> str:
    """The sentence a credit's state adds for the takebacks EMA never posted, and with left the money then owed back."""
    tail = f"; the other {usd(left)} was overpaid." if left is not None else "."
    how = "posted in EMA and taken off again" if taken_off(tb) else "never posted in EMA"
    return f" Of it, {_takeback_words(tb)} {'were' if _takeback_many(tb) else 'was'} {how}{tail}"


def taken_off(tb: dict | None) -> bool:
    """True when every takeback still to post is one EMA had under its own check, whose posting a person took off again
    (_under_its_number)."""
    rows = (tb or {}).get("rows") or []
    return bool(rows) and all(r.get("off") for r in rows)


def never_posted(tb: dict) -> str:
    """'EMA never posted X', and of a posting taken off again (taken_off) that EMA had posted it."""
    return f"EMA had posted {_takeback_words(tb)} and the posting was taken off again" if taken_off(tb) else f"EMA never posted {_takeback_words(tb)}"


def _only_the_takeback(cents: int, where: str, tb: dict) -> str:
    """The reason of a credit that is nothing but takebacks EMA does not hold (credit_unposted_takeback)."""
    them = "them" if _takeback_many(tb) else "the takeback"
    if taken_off(tb):
        return (f"EMA shows a credit of {usd(cents)} on this {where} because the posting of {_takeback_words(tb)} was taken off again: post {them} "
                "again; nothing is owed back")
    return f"EMA shows a credit of {usd(cents)} on this {where} only because it never posted {_takeback_words(tb)}: post {them}; nothing is owed back"


def _takeback_words(tb: dict) -> str:
    whos = _takeback_payers(tb)
    if len(whos) > 1:
        # takebacks of more than one payer: each payer's part, never all of it under the newest one's name (M1, sweep 3)
        return f"takebacks of {usd(tb['cents'])} (" + ", ".join(f"{w} {usd(c)}" for w, c in sorted(whos.items(), key=lambda wc: (-wc[1], wc[0]))) + ")"
    r = max(tb["rows"], key=lambda x: x["date"] or "") if tb["rows"] else {}
    who = whose(name_words(r.get("payer")))
    return (f"{who} takeback of {usd(tb['cents'])}" + (f" (835 of {day(r.get('date'))}" + (f", check ending {r['check_tail']}" if r.get("check_tail") else "")
                                                         + ")" if r.get("date") else ""))


def _carc_group(fx: dict) -> str:
    """The group of the item's own reason on its remittance (CO, PR, OA, PI), '' when it cannot be told."""
    f = fx["item"]
    carc = str(f.get("carc") or "")
    if f.get("carc_group"):
        return str(f["carc_group"])
    for x in own_rows(fx):
        for g, c, _a in list(x["adj"]) + list(x["cadj"]):
            if c == carc:
                return g
    return ""


def patient_denial(f: dict) -> bool:
    """A patient-group denial the owner's decision 2 bills to the patient: archive rule 8's (on_patient: never CO-147, a contractual reason,
    never the patient's cost share, and never a fault of the claim)."""
    group = str(f.get("carc_group") or _ev(f).get("carc_group") or "").upper()
    carc = str(f.get("carc") or "")
    if (f.get("signal") or "") == "CLAIM_DENIED_UNPAID" and group == "PR" and carc and carc not in PATIENT_SHARE:
        # K11: a claim-level answer that put every line on the patient (PR-200 a lapse in coverage, PR-242, PR-27): rule 8. Not
        # PR-227: the plan waits for the patient's answer to its question, and pays once it has it (the read of 24 Dec 2026). Nor a fault of
        # the claim (PR-29, filed too late), which is nobody's to bill the patient for
        return on_patient.kind(carc) != "claim" and not only_asks([carc], str(f.get("rarc") or "").split(","))
    return (f.get("signal") or "") in PATIENT_DENIAL_SIGNALS and group == "PR" and on_patient.kind(carc) == "refused"


def _asked_of_the_patient(fx: dict) -> bool:
    """A refusal the payer filed under the patient's group that only asks for something (only_asks), or whose reason is a fault of the claim."""
    f = fx["item"]
    return _carc_group(fx) == "PR" and (only_asks([f.get("carc")], str(f.get("rarc") or "").split(",")) or on_patient.claims_fault([f.get("carc")]))


def _paid_by_the_patient(res: dict, share: dict, put: Any) -> dict:
    """Done: EMA shows that the patient paid all the payer put on them (share: patient_share)."""
    first = first_payer_text(share)
    text = f"Paid by the patient: EMA shows {usd(share['patient_paid'])} paid by the patient" + (f", {first} ({usd(share['cents'])})" if first else "")
    res["proof"] = {"rule": "patient_paid", "cents": 0, "date": None, "payer": None, "source": "production", "text": text}
    res["appeal_block"] = "paid"
    return put("done", "patient_paid", text, [{"source": "production", "kind": "proof", "text": text}] + first_payer_proof(share))


def _claim_on_patient(fx: dict) -> bool:
    from .settled import claim_on_patient
    return claim_on_patient(fx)


# what is done about a second payer's share it took back: why comes first (another plan may owe it), a bill to the patient after that
SHARE_BACK_WAYS = ": find out why, then bill the patient, or dispute the takeback"
SHARE_BACK_PAID = ": the patient has paid it, so send no bill"


def two_plans(f: dict) -> bool:
    """The item is the refusal of the patient's second plan of an insurer whose first plan answered before it (detect._second_plan): what
    that insurer answered as the payer that pays first is the other plan's, and settles nothing of the share this one was asked for."""
    share = _ev(f).get("second_share")
    return isinstance(share, dict) and bool(share.get("first_payer_group"))


def _second_plans(rows: list[dict]) -> set[str]:
    """The answers among a bill's 835 rows that a patient's second plan with an insurer gave (their line keys), as detection reads them
    (detect._two_plans_facts, codes.second_plans)."""
    from .codes import second_plans
    asked: dict[str, list] = {}
    for x in rows:
        if x["status"] in SECOND_STATUS and x.get("line_key") and x["svc"] and row_group(x)[1] != "medicare":
            asked.setdefault(x["svc"], []).append(x)
    if not asked:
        return set()
    by_key = {x["line_key"] or x["claim_key"]: x for x in rows}

    def stood(x: dict, on: str) -> bool:
        back = by_key.get(x.get("reversed_by") or "")
        return "" < (x["date"] or "") <= on and not (back and (back["date"] or "") <= on) \
            and not ((x["paid"] or 0) > 0 and (x.get("taken") or 0) >= x["paid"] and (x.get("taken_on") or "") <= on)
    return {x["line_key"] for svc, xs in asked.items() for x in second_plans(
        xs, [y for y in rows if y["svc"] == svc and y["status"] in ("1", "19") and y.get("line_key") and not _after_other_payer(y)
             and ((y["paid"] or 0) > 0 or row_group(y)[1] != "supplement" and _share_left(y) > 100)],
        group=lambda y: row_group(y)[0], claim=lambda y: y["claim_key"], day=lambda y: y["date"] or "", stood=stood)}


def _plans_apart(fx: dict, known: dict) -> dict:
    """The facts of an item of an insurer that has two plans of the patient on the bill: what the other plan answered, its reversals, what its checks
    kept back and EMA's postings of them carry that plan's name (`other_plan`), and row_group gives it as their group. So every rule reads them as another payer's,
    as it does where the two are two companies: no payment, answer or takeback of one plan settles, answers or reopens an item of the other. `plan`
    says which of the two the item is about, for the rules that lay one item beside another (once.listed_once).
    `known`: what _second_plans read of each bill's rows (one list for every item of the bill)."""
    from .codes import plan_words
    from .ema_checks import first_payers
    f, r = fx["item"], fx["r835"]
    grp, bill = f.get("payer_group"), r.get("bill_rows") or []
    share = _ev(f)["second_share"] if two_plans(f) else None
    if id(bill) not in known:
        known[id(bill)] = _second_plans(bill)
    seconds = known[id(bill)]
    if not grp or not (seconds or share):
        return fx
    of_it = [x for x in bill if row_group(x)[0] == grp]
    own = [x for x in of_it if x.get("line_key") and (x["line_key"] == f["line_key"] if f.get("line_key") else x["claim_key"] == f.get("claim_key"))]
    mine = bool(share) or any(x["line_key"] in seconds for x in own)            # the item is the second plan's
    others = {x["line_key"] or x["claim_key"]: x for x in of_it if x["claim_key"] != f.get("claim_key") and (
        x["status"] not in (*SECOND_STATUS, "22") if mine else x["line_key"] in seconds)}
    its = next((x.get("payer") for x in others.values()), None)
    name = share["first_payer"] if share else plan_words(grp, its, "first" if mine else "second", f.get("payer_name"))
    apart = {id(x): dict(x, other_plan=name) for x in of_it if (x["line_key"] or x["claim_key"]) in others or x.get("reverses") in others}
    rows = {k: [apart.get(id(x), x) for x in v] if k in ("rows", "bill_rows", "day_rows") else v for k, v in r.items()}
    checks = {x["tk"] for x in of_it if id(x) in apart} - {x["tk"] for x in of_it if id(x) not in apart}
    # (what a check kept back names a claim, never a plan: it is the plan's whose payments of that claim went that day)
    lost = {(x["pcn"], x.get("taken_on"), id(x) in apart) for x in of_it if x.get("taken")}
    rows["plb"] = [dict(p, other_plan=name) if (p.get("claim_id"), p.get("date"), True) in lost and (p.get("claim_id"), p.get("date"), False) not in lost
                   else p for p in r.get("plb") or []]

    def theirs(p: dict) -> bool:
        key = p.get("trace_835") or p.get("trace_key")
        if key in checks:               # (what it paid, or took back by a reversal)
            return _same_payer(p["group"], grp)
        return bool(share) and first_payers(dict(p, tk835=key), share, f.get("payment_date"))
    pays = [dict(p, group=name, other_plan=name) if theirs(p) else p for p in fx["ema"].get("pays") or []]
    return dict(fx, r835=rows, ema=dict(fx["ema"], pays=pays), plan="second" if mine else "first")


def second_share_back(f: dict) -> bool:
    """A second payer's share taken back in full (F1's money-2, routed to F5): a TAKEBACK item of a second payer's line
    (evidence second_payer), never a Medicaid plan's (its payment is payment in full: the share is not its member's). The
    patient is billed for it as for a patient-group denial: Billed the patient, then the patient's payment in EMA."""
    return (f.get("signal") or "") == "TAKEBACK" and bool(_ev(f).get("second_payer")) and f.get("payer_kind") != "medicaid"


def first_payer_answer(fx: dict) -> dict | None:
    """The first payer's standing answer of a second payer's line (its code and date): the newest standing answer by
    another payer on or before the second payer's own payment, with what it put on the patient. {'row', 'group', 'pr',
    'pr_codes', 'co_codes', 'paid'}, or None when no such answer is on file (the first payer's 835 never reached the
    store). What a second payer took back is the patient's to pay only as far as the first payer left it on the patient. One insurer can
    be both: its answer sent as first payer is then the first one."""
    f = fx["item"]
    rows = fx["r835"]["rows"]
    me = next((x for x in rows if x.get("line_key") and x["line_key"] == f.get("line_key")), None)
    if me is None:
        return None
    mine, svc, code = str(me.get("date") or "")[:10], str(me.get("svc") or "")[:10], me.get("code")
    who, second = str(me.get("payer") or "").strip().upper(), str(me.get("status") or "") in ("2", "3", "20", "21")
    # (a patient with two plans of one insurer: its answer as first payer comes under the same name. The hand read of 29 Dec 2026)
    prior = [x for x in standing_rows(rows) if x.get("line_key") and x["line_key"] != me["line_key"]
             and (str(x.get("payer") or "").strip().upper() != who or second and str(x.get("status") or "") in ("1", "19", "4")) and x.get("code") == code
             and str(x.get("svc") or "")[:10] == svc and str(x.get("date") or "")[:10] <= mine]
    if not prior:
        return None
    x = max(prior, key=lambda r: (str(r.get("date") or ""), r.get("line_key") or ""))
    pr = put_on_patient(x)
    refused = {f"{g}-{c}" for g, c, a in x.get("adj") or [] if a > 0 and (g == "CO" or g == "PR" and not pr)}
    return {"row": x, "group": x.get("other_plan") or _grp_kind(x.get("payer"))[0], "payer": x.get("payer"), "pr": sum(a for _c, a in pr),
            "pr_codes": sorted({f"PR-{c}" for c, _a in pr}), "co_codes": sorted(refused), "paid": int(x.get("paid") or 0)}


def _own_answer(fx: dict) -> list[dict]:
    """The lines of the answer a patient-group denial is about: the item's own, or every standing line of a claim refused as a whole (K11)."""
    f = fx["item"]
    own = [x for x in fx["r835"]["rows"] if x.get("line_key") and x["line_key"] == f.get("line_key") and x["status"] != "22"]
    if not own and not f.get("line_key") and f.get("claim_key") and (f.get("signal") or "") == "CLAIM_DENIED_UNPAID":
        own = [x for x in standing_rows(fx["r835"]["rows"]) if x.get("line_key") and x["claim_key"] == f["claim_key"]]
        off = _closed_alone(fx)
        own = [x for x in own if (x.get("code"), str(x.get("svc") or "")[:10]) not in off] or own
    return own


def patient_share(fx: dict) -> dict:
    """What a patient-group denial asks of the patient: every PR amount the payer set on the item's own line, never more
    than the charge less what any payer paid for the service (the standing payments of its other answers). {'cents', 'pr':
    [(group, code, cents)], 'charge', 'paid', 'patient_paid' (what EMA's line shows the patient paid, when the patient's
    money is not split across several lines), 'left' (cents less that: what is still to bill)}. With the item's own line
    not in the facts (a copy without it), the size the detection run gave it."""
    from .second_payer import first_in_ema
    f, own = fx["item"], _own_answer(fx)
    paid = sum(x["paid"] or 0 for x in still_paid(fx, fx["r835"]["rows"]) if x.get("line_key") and x["line_key"] != f.get("line_key")
               and (x["paid"] or 0) > 0)
    tot = _ema_line_totals(fx) if fx.get("ema") else None
    by_patient = max(tot["pat_paid"], 0) if tot and tot["n"] and not tot["several"] else 0
    if second_share_back(f):
        # the share the second payer paid and took back (its recoupment's cents): no PR adjustment of its own line says it
        tb = _ev(f).get("taken_back")
        cents = max(int((tb.get("cents") if isinstance(tb, dict) else None) or f.get("shortfall_cents") or 0), 0)
        return {"cents": cents, "pr": [], "charge": int(f.get("charge_cents") or 0), "paid": paid, "patient_paid": by_patient,
                "left": max(cents - by_patient, 0)}
    if not own:
        cents = max(int((_ev(f).get("patient_share") or {}).get("cents") or f.get("shortfall_cents") or 0), 0)
        return {"cents": cents, "pr": [], "charge": int(f.get("charge_cents") or 0), "paid": paid, "patient_paid": by_patient,
                "left": max(cents - by_patient, 0)}
    pr = [(g, c, a) for x in own for g, c, a in x["adj"] if g == "PR" and a]
    charge = sum(x["charge"] or 0 for x in own)
    # the payer that pays first processed the service before this answer (another company's plan; this one says another
    # payer is primary, PR-22, or that it does not cover the day): the patient owes what that payer left on them, never
    # more; what it took off as contractual is not the patient's to pay (sweep 3's judges: a plan's PR-22 on a whole claim
    # after Anthem processed the visit asked the patient for Anthem's contractual part)
    first = first_payer_rows(fx, own)
    asked = 0
    for x in own:
        on = sum(a for g, _c, a in x["adj"] if g == "PR" and a)
        fp = first.get(x["line_key"])
        asked += min(on, max(sum(a for g, _c, a in fp["adj"] if g == "PR" and a), 0)) if fp is not None else on
    cents = max(min(asked, charge - paid), 0)
    # a payer that answered the service after this one (the next payer: a supplement, a Medicaid plan) set the patient's
    # part itself: never more than the patient share it left; what it took off as contractual is not the patient's to pay
    # (review r1-5). A next payer that put nothing on the patient leaves the share as it is (its contractual answer is said
    # before billing: story._bill_patient_denial_step)
    nxt = next_payer_answer(fx)
    if nxt and nxt["pr"] > 0:
        cents = min(cents, nxt["pr"])
    # (an insurer that paid first by EMA alone: what it left, as where its remittance is on file)
    in_ema = first_in_ema(fx) if not first else None
    whole, cents = cents, min(cents, in_ema["left"]) if in_ema else cents
    out = {"cents": cents, "pr": pr, "charge": charge, "paid": paid, "patient_paid": by_patient, "left": max(cents - by_patient, 0)}
    if first and cents < max(min(sum(a for _g, _c, a in pr), charge - paid), 0):
        out["first"] = [_first_fact(first[x["line_key"]]) for x in own if x["line_key"] in first]
    if cents < whole:
        out["first_ema"] = in_ema
    return out


def share_to_bill(fx: dict) -> dict:
    """What is still to bill the patient of a share whose second payer took its payment back: {'cents' (the share), 'paid' (what EMA shows the
    patient paid of it), 'left'}. What they paid comes off it, beyond the part that was theirs whatever that payer did: a patient who paid at
    the desk before the insurer did was to be billed once more (2 Jan 2027, an invented case)."""
    f, ev = fx["item"], _ev(fx["item"])
    part, tb = bool(ev.get("taken_part")), ev.get("taken_back") or {}
    owed = int((f.get("shortfall_cents") if part else tb.get("cents")) or f.get("shortfall_cents") or 0)
    theirs = int(ev.get("patient_share_cents") or 0) if part else max(int((first_payer_answer(fx) or {}).get("pr") or 0) - owed, 0)
    paid = min(max(int(patient_share(fx).get("patient_paid") or 0) - theirs, 0), owed)
    return {"cents": owed, "paid": paid, "left": owed - paid}


def _closed_alone(fx: dict) -> set[tuple]:
    """Of a claim refused whole: the services the rules never ask for on their own (detect.NOT_PURSUED_ALONE: a G2211) that EMA has written
    off with nothing paid, {(code, day)}. No part of a bill to the patient, and no write-off to undo for one (the read of 29 Dec 2026: $26.53
    of an injection asked for as $55.72, with a step to put a G2211 back on the account)."""
    alone = {(p[0], str(p[1] or "")[:10]) for p in _ev(fx["item"]).get("not_pursued_alone") or [] if isinstance(p, (list, tuple)) and len(p) == 2}
    return {(ln.get("cpt"), str(ln.get("svc") or "")[:10]) for ln in (fx.get("ema") or {}).get("lines") or []
            if (ln.get("balance") or 0) <= 0 and (ln.get("ins_paid") or 0) <= 0
            and (ln.get("contractual") or 0) + (ln.get("noncontractual") or 0) > 0} & alone


# processed as the payer that pays first (19: and forwarded to the next payer)
FIRST_PAYER_STATUS = ("1", "19")


def first_payer_rows(fx: dict, own: list[dict]) -> dict:
    """The answer of the payer that pays first to each of the item's own lines: the newest standing processing as the first
    payer (status 1 or 19) of the line's code and date of service, by a payer of another company than the item's, dated
    before the item's own answer and outside its claim. {own line_key: that row}; a line with none is left out. One that only asked for
    something (asks_only) settled nothing the patient's part could be taken from."""
    from .settled import same_company
    f = fx["item"]
    mine = str(f.get("payment_date") or "")[:10]
    if not mine or not own:
        return {}
    grp = f.get("payer_group") or row_group(own[0])[0]
    names = {str(x.get("payer") or "").strip().upper() for x in own}
    prior = [x for x in standing_rows(fx["r835"]["rows"]) if x.get("line_key") and x.get("status") in FIRST_PAYER_STATUS
             and x["claim_key"] != f.get("claim_key") and str(x.get("date") or "")[:10] < mine
             and (x.get("other_plan") or str(x.get("payer") or "").strip().upper() not in names) and not same_company(row_group(x)[0], grp)
             and not asks_only(x)]
    out = {}
    for o in own:
        hits = [x for x in prior if x["line_key"] != o.get("line_key") and x.get("code") == o.get("code")
                and str(x.get("svc") or "")[:10] == str(o.get("svc") or "")[:10]]
        if hits:
            out[o["line_key"]] = max(hits, key=lambda r: (str(r.get("date") or ""), r.get("line_key") or ""))
    return out


def _first_fact(x: dict) -> dict:
    """The first payer's answer of one service, as the patient's bill and its proof say it."""
    pr = [(c, a) for g, c, a in x["adj"] if g == "PR" and a]
    co = [(g, c, a) for g, c, a in x["adj"] if g in ("CO", "OA", "PI") and a > 0]
    return {"group": row_group(x)[0], "payer": x.get("payer"), "date": str(x.get("date") or "")[:10], "code": x.get("code"), "paid": int(x.get("paid") or 0),
            "pr": max(sum(a for _c, a in pr), 0), "pr_codes": sorted({f"PR-{c}" for c, _a in pr}), "co": sum(a for _g, _c, a in co),
            "co_codes": sorted({f"{g}-{c}" for g, c, _a in co})}


def first_payer_text(share: dict) -> str:
    """'what Anthem / BCBS, which processed the claim first, left on the patient', or '' when the first payer's answer
    did not lower the patient's bill."""
    groups = sorted({answer_words(x) for x in share.get("first") or []}) or [x["name"] for x in [share.get("first_ema")] if x]
    if not groups:
        return ""
    return f"what {' and '.join(groups)}, which processed the claim first, left on the patient"


def first_payer_proof(share: dict) -> list[dict]:
    """The first payer's answer of each service, dated, as proof rows (835; EMA's own postings where no remittance of it is on file)."""
    in_ema = share.get("first_ema")
    out = [{"source": "ema", "kind": "first_payer", "date": in_ema["on"],
            "text": f"{in_ema['name']} paid {usd(in_ema['paid'])} first, by EMA (posted {day(in_ema['on'])}), and left {usd(in_ema['left'])}"}] if in_ema else []
    for x in share.get("first") or []:
        on = f"{usd(x['pr'])} on the patient" + (f" ({', '.join(x['pr_codes'])})" if x["pr_codes"] else "")
        off = f", {usd(x['co'])} taken off as contractual ({', '.join(x['co_codes'])})" if x["co"] > 0 else ""
        out.append({"source": "835", "kind": "first_payer", "date": x["date"],
                    "text": f"{answer_words(x)} processed {x['code']} first on {day(x['date'])}: paid {usd(x['paid'])}, {on}{off}"})
    return out


def next_payer_answer(fx: dict) -> dict | None:
    """The newest standing answer of the item's service (its code and date) by another line after the item's own answer:
    the next payer (a supplement, a Medicaid plan), with what it put on the patient and on the practice. {'row', 'pr',
    'co', 'paid', 'pr_codes', 'co_codes'}, or None."""
    f = fx["item"]
    mine, svc, code = str(f.get("payment_date") or "")[:10], str(f.get("service_date") or "")[:10], f.get("procedure_code")
    later = [x for x in still_paid(fx, fx["r835"]["rows"]) if x.get("line_key") and x["line_key"] != f.get("line_key")
             and x.get("status") != "22" and x.get("code") == code and str(x.get("svc") or "")[:10] == svc
             and str(x.get("date") or "")[:10] > mine
             # (a refusal as a copy of a claim answered before says nothing of the service, and one that only asks for something decides nothing)
             and not ((x.get("paid") or 0) <= 0 and x["adj"] and all(c in DUP_CARCS for _g, c, a in x["adj"] if a)) and not asks_only(x)]
    if not later:
        return None
    x = max(later, key=lambda r: (str(r.get("date") or ""), r.get("line_key") or ""))
    pr = [(c, a) for g, c, a in x["adj"] if g == "PR" and a > 0]
    co = [(c, a) for g, c, a in x["adj"] if g == "CO" and a > 0]
    return {"row": x, "pr": sum(a for _c, a in pr), "co": sum(a for _c, a in co), "paid": int(x.get("paid") or 0),
            "pr_codes": sorted({f"PR-{c}" for c, _a in pr}), "co_codes": sorted({f"CO-{c}" for c, _a in co})}


def patient_side_settled(tot: dict, owed: int, *, adjusted: bool) -> bool:
    """EMA shows the patient's side of the line settled what is owed: one line (the patient's money not split across
    several), the patient paid on it, and either the patient paid all of it, or the line closed with the patient's payments
    and (adjusted) the adjustments EMA took off the patient's balance covering all of it. A line closed by a non-contractual
    write-off is not the patient's side, however much the patient paid: that write-off needs a person's decision (the
    owner's rule 2; review r1-6)."""
    if not tot["n"] or tot["several"] or tot["pat_paid"] <= 0 or owed <= 0:
        return False
    if tot["pat_paid"] >= owed:
        return True
    return tot["balance"] <= 0 and adjusted and tot["pat_paid"] + tot["pat_adj"] >= owed


# The owner's decision 2, its follow-ups (plans/owner_notes_2026-11-26.md section 5, built as written there).
# A Medicaid member is never billed for a missing referral (PR-288): Medicaid's payment is payment in full, and the referral
# is the practice's to fix, so the work is a retroactive referral and a corrected claim, or Done when the plan will not take
# one. The member is a Medicaid member when the item's payer group is a Medicaid plan (its kind), or the remittance names
# one: the plan's name (the 835's contract class, as fix7c reads it) or the payer's name in any spelling the name rules read
# (codes.normalize_payer, 'Medcaid' too), each line's claim filing indicator read with the name (codes.payer_group_kind).
# When neither tells the program (a company's plan with no program in its name, no plan named, and a filing indicator
# that a company's Medicaid plan uses as well as its other plans: an HMO, 'other non-federal', 'mutually defined', none),
# a person checks the member's coverage before any bill goes out: never a bill on a guess.
UNTOLD_CFI = frozenset({"", "ZZ", "HM", "11"})
UNTOLD_KINDS = frozenset({"", "commercial", "other"})


def medicaid_member(fx: dict) -> str:
    """'yes' (the item's member is on a Medicaid plan), 'no', or 'unclear' (its remittance does not tell which of its
    company's plans the member is on)."""
    from .codes import names_medicaid_plan
    f = fx["item"]
    if f.get("payer_kind") == "medicaid":
        return "yes"
    own = [x for x in own_rows(fx) if x.get("status") != "22"]
    kinds = {str(f.get("payer_kind") or "")} | {row_group(x)[1] for x in own if x.get("payer")}
    if "medicaid" in kinds:
        return "yes"
    names = [f.get("plan"), f.get("payer_name")] + [x.get("payer") for x in own]
    if any(names_medicaid_plan(n) for n in names):
        return "yes"            # the word Medicaid, or a Medicaid brand (AETNA BETTER HEALTH, HEALTHY HORIZONS...)
    cfis = {str(x.get("cfi") or "").strip().upper() for x in own} or {str(f.get("claim_filing_indicator") or "").strip().upper()}
    if kinds <= UNTOLD_KINDS and not str(f.get("plan") or "").strip() and cfis <= UNTOLD_CFI:
        return "unclear"
    return "no"


def referral_member(fx: dict) -> str:
    """For a missing-referral denial (on_patient.REFERRALS) that the owner's decision 2 would bill: medicaid_member's answer; 'no' for
    any other patient-group denial (a Medicaid member's other reasons are billed as decided)."""
    f = fx["item"]
    return medicaid_member(fx) if str(f.get("carc") or "") in REFERRAL_CARCS else "no"


def next_payer_settled(fx: dict) -> dict | None:
    """A patient-group denial whose next payer (next_payer_answer: a supplement, a Medicaid plan) answered the service
    with a contractual adjustment only: nothing paid and nothing put on the patient, the service put on the practice under
    that payer's contract. Billing the patient would break that contract, so the item is done with that answer as its
    proof (the owner's decision 2, its follow-up: straight to Done with the reason shown). Its words name the member, not
    the patient, and say the other payer settled it, as Results reads a closure's basis (results._closure: "Settled by
    another payer"). The proof as paid_proof gives one ({'rule', 'cents', 'date', 'payer', 'check_tail', 'source',
    'text'}), or None."""
    nxt = next_payer_answer(fx)
    if not nxt or nxt["co"] <= 0 or nxt["pr"] > 0 or nxt["paid"] > 0:
        return None
    x = nxt["row"]
    # a contractual adjustment only (the owner's words): no other group beside it, and the amount shown is the net the
    # practice carries (a negative adjustment beside a positive one nets out), so the reason reconciles to the cent
    co = [(c, a) for g, c, a in x["adj"] if a and g == "CO"]
    net = sum(a for _c, a in co)
    if net <= 0 or any(a and g != "CO" for g, _c, a in x["adj"]):
        return None
    kind, name = row_group(x)[1], row_words(x, "The next payer")
    medicaid = " (a Medicaid plan: what it pays is payment in full)" if kind == "medicaid" else ""
    text = (f"{name} answered after it on {day(x.get('date'))} and put the service on the practice under its contract "
            f"({', '.join(sorted({f'CO-{c}' for c, _a in co}))}, {usd(net)}), paying nothing and leaving nothing to the member{medicaid}: "
            "settled by another payer, so the member is not billed")
    return {"rule": "next_payer_contractual", "cents": 0, "date": x.get("date"), "payer": x.get("payer"),
            "check_tail": x.get("check_tail"), "source": "835", "text": text}


def _owed(f: dict, fx: dict) -> int:
    """What the item is about, in cents: its shortfall, else its expected amount, else the line's charge less its routine
    reductions."""
    for v in (f.get("shortfall_cents"), f.get("expected_cents")):
        if v:
            return int(v)
    own = [x for x in own_rows(fx) if x.get("line_key")]
    if own:
        co = sum(a for g, c, a in own[0]["adj"] if g == "CO" and c in CONTRACTUAL_CARCS)
        return max(0, (own[0]["charge"] or 0) - co)
    return int(f.get("charge_cents") or 0)


def previously_paid(fx: dict, a: dict | None) -> dict | None:
    """K9 of the review of 2026-12-01: a payer's answer that pays nothing and says the claim or service was paid before
    (CARC B13) points at an earlier payment: EMA's posting of that payer's money on the line under a check, after the
    item's own remittance and no later than three days after the answer. With one found, the answer is the payer's own
    word that it paid, and the posting the money: the proof (rule paid_before_b13). None when the answer is no B13 or no
    such posting is on file (the answer is then worked as any other)."""
    if not a or (a.get("paid") or 0) > 0 or not any(str(c).upper().replace(" ", "").endswith("-B13") for c in a.get("codes") or ()):
        return None
    f = fx["item"]
    since, upto = str(f.get("payment_date") or "")[:10], _add(a.get("date"), 3) or ""
    grp = a.get("group") or f.get("payer_group")
    pays = [p for p in fx["ema"]["pays"] if (p["cents"] or 0) > 0 and p.get("check") and since < str(p["posted"] or "")[:10] <= upto
            and (_same_payer(p.get("group"), grp) or _same_payer(p.get("group"), f.get("payer_group")))]
    if not pays:
        return None
    cents = sum(int(p["cents"]) for p in pays)
    first = min(pays, key=lambda p: (p["posted"] or "", p["check"] or ""))
    payer = first.get("payer") or first.get("group") or grp or "The payer"
    text = (f"Paid before: {payer} answered on {day(a.get('date'))} that it paid this before (B13), and EMA shows its payment of "
            f"{usd(cents)} posted on {day(first['posted'])}")
    return {"rule": "paid_before_b13", "cents": cents, "date": first["posted"], "payer": payer, "source": "production", "text": text}


def paid_by_another_contractor(fx: dict) -> dict | None:
    """K9 of the review of 2026-12-01: a denial by one Medicare contractor of a service another Medicare contractor paid as
    the first payer on its own 835 (the same bill, code and date, a payment still standing, at least half of what the item
    is expected to bring): the claim went to the contractor that covers the service, and that one paid. The denial asks
    for nothing (rule paid_other_contractor); a takeback of the first contractor's payment EMA never posted is its credit
    item's posting, not this denial's work."""
    f = fx["item"]
    if f.get("category") not in ("denial", "bundling") or (f.get("paid_cents") or 0) > 0 or not medicare_itself(f):
        return None
    code, svc, mine = f.get("procedure_code"), str(f.get("service_date") or "")[:10], f.get("payer_group")
    need = int(math.ceil(0.5 * (f.get("expected_cents") or f.get("shortfall_cents") or 0)))
    best = None
    for x in still_paid(fx, fx["r835"]["rows"]):
        g, kind = row_group(x)
        if (kind != "medicare" or _same_payer(g, mine) or x.get("code") != code or str(x.get("svc") or "")[:10] != svc
                or str(x.get("status") or "") not in ("1", "19") or (x.get("paid") or 0) <= 0 or (x.get("paid") or 0) < need):
            continue
        if best is None or (x["date"] or "") < (best["date"] or ""):
            best = x
    if best is None:
        return None
    g = row_group(best)[0]
    text = f"Paid by {row_words(best)}, another Medicare contractor: {usd(best['paid'])} for this service on {day(best['date'])}"
    return {"rule": "paid_other_contractor", "cents": int(best["paid"]), "date": best["date"], "payer": g, "source": "835", "text": text}


def _mods_text(mods: Any) -> str:
    """A line's modifiers as the pages write them after its code (-25, -25-59), from the store's JSON list or plain text."""
    if not mods:
        return ""
    vals: Any = mods
    if isinstance(mods, str):
        try:
            vals = json.loads(mods) if mods.strip().startswith("[") else re.split(r"[^A-Za-z0-9]+", mods)
        except ValueError:
            vals = re.split(r"[^A-Za-z0-9]+", mods)
    if not isinstance(vals, (list, tuple)):
        vals = [vals]
    return "".join(f"-{str(m).strip().upper()}" for m in vals if str(m or "").strip())


def _denied_on(fx: dict) -> str | None:
    """The day of the payer's denial: its remittance's date, else (a denial only EMA saw) the day EMA first posted it."""
    f = fx["item"]
    d = str(f.get("payment_date") or "")[:10]
    if d:
        return d
    lines = fx["ema"]["lines"]
    d = str(_ev(f).get("first_denial_posted") or (lines[0].get("denial_first_posted") if lines else None) or "")[:10]
    return d or None


def paid_on_corrected_claim(fx: dict) -> dict | None:
    """The owner's order of 8 Dec 2026: work is listed only when something is left for the biller to do. A denied service
    the payer paid under another claim id, most often the corrected claim (a modifier added after a missing-modifier
    denial, the information or the authorization sent), on a check EMA posted to the service's own line: EMA posted an
    insurance payment to that line under a check number, an 835 on file carries that check (leading zeros ignored), and on
    it a line of another bill pays the same patient (a keyed name or a person key, never a name: _paid_elsewhere), the
    same date of service and the same procedure code (the code billed or the code paid; modifiers may differ, the same part
    of the service: codes.part_fits), with money, after the denial, by the payer that denied it (its company) in the role it
    denied it in (as the payer that pays first, unless its own answer was as the second payer: by its claim status, or
    processed after another payer's answer, CARC 22 or 23, whatever status it reports), still standing (a later reversal of
    it, of any standing copy of it, brings the item back) and on no other EMA claim by EMA's own maps. That line must be the
    payment EMA posted here: it paid exactly what EMA's postings under its check net to on this service (the link map's
    vote by amount), and it must be the only such line (two lines that fit, a father's and a son's of one name, or two
    checks, and it is not known which paid this service: no closure). EMA must still hold the money: its postings under
    that check net to it, and EMA took no insurance money back on the item's EMA claims under another check since it posted
    it. The item's service must be one unit of one EMA line, billed once that day, never billed again for the patient on
    another EMA claim (a second unit or lesion's payment is never this one's: _paid_elsewhere), and its own answer paid
    nothing. An item with no rate on file is not decided here: with nothing to measure the payment by, a token payment of
    a drug or a skin substitute would read as full. Never on EMA's status or balance alone: no posting under a check an 835
    carries, no closure.
    {'rule', 'full', 'cents' (what the 835 line paid, less what a recoupment no item of its own carries took), 'covered'
    (what the payer allowed there, else its payment and the patient's share; an answer processed after another payer's,
    whose allowed amount holds that payer's share too: its payment and the patient's share), 'rate' (the item's expected
    amount, the payer's own rate for it), 'rest', 'date', 'payer', 'check_tail', 'pcn' (the claim id it was paid under),
    'line_key', 'read' (when RemitWatch read that line's remittance), 'posted' (the day EMA posted the check to this
    service), 'row' (the 835 line), 'rows' (the proof), 'lead', 'text'}, or None. 'full': it brought the payer's rate for
    the item, within CORRECTED_SLACK_CENTS or 1 percent. Short of that it is no proof of payment: _decide keeps it listed
    for the rest (_corrected_short)."""
    f = fx["item"]
    cands = fx.get("paid_elsewhere") or []
    if not cands or not _paid_elsewhere_item(f):
        return None
    lines = fx["ema"]["lines"]
    if len(lines) != 1:
        return None
    ln = lines[0]
    if abs(ln.get("units") or 1) > 1 or not code_once(fx) or (fx.get("outcome") or {}).get("shared_line"):
        return None                 # EMA's figures for the code that day are not one service's: a second unit or lesion
    own = own_rows(fx)
    if any((x.get("paid") or 0) > 0 for x in standing_rows(own)):
        return None                 # its own answer paid part of it: the base's rules read what is left
    since = _denied_on(fx)
    if not since:
        return None
    rate = int(f.get("expected_cents") or 0)
    if rate <= 0:
        return None                 # no rate on file to measure the payment by: the base's rules decide
    from .codes import component_of, part_fits
    from .settled import same_company
    denier = f.get("payer_group") or _grp_kind(f.get("payer_name"))[0]
    want = component_of(f.get("modifiers") or next((x.get("modifiers") for x in own if x.get("line_key")), None))

    def as_second(x: dict) -> bool:
        """Answered as the second payer: by its claim status, or processed after another payer's answer whatever status it
        reports (_after_other_payer: a supplement paying its share with claim status 1)."""
        return str(x.get("status") or "") in SECOND_STATUS or _after_other_payer(x)

    def answer(c: dict) -> tuple:
        """One answer of the payer however many standing versions of its remittance carry it (Store.mark_superseded keeps
        two when each holds a claim the other lacks): the same check, claim id, payer's claim number, code, charge and
        payment."""
        return (c.get("check_ord"), c.get("pcn"), c.get("pccn"), c.get("code"), c.get("charge"), c.get("paid"))
    # the role the payer denied it in: as the payer that pays first, unless its own answer was as the second payer
    second = any(as_second(x) for x in own)
    gone = {answer(c) for c in cands if c.get("reversed")}         # a reversal of one copy of an answer reverses them all
    ok: dict[tuple, tuple] = {}
    for c in cands:
        if c.get("reversed") or str(c.get("status") or "") == "22" or answer(c) in gone or not c.get("same_patient") \
                or c.get("other_link"):
            continue
        if str(c.get("date") or "")[:10] <= since:
            continue                # an answer on or before the denial is no payment after it
        if not same_company(row_group(c)[0], denier):
            continue                # another payer's money is never the denying payer's answer to its corrected claim
        if as_second(c) != second:
            continue                # paid in another role (as the second payer after another plan's answer): not its rate's money
        if not part_fits(want, {component_of(c.get("modifiers"))}):
            continue                # one part of the service (a TC payment for a 26 denial, a 26 for the whole service)
        if int(c.get("paid") or 0) != int(c.get("ema_net") or 0) or c.get("ema_taken_back"):
            # not the payment EMA posted to this service (another lesion's or a relative's line of the same day and code
            # pays another amount), or EMA no longer holds it here: taken back under its check or since under another
            continue
        taken = int(c.get("taken") or 0) if c.get("taken") and not c.get("taken_listed") else 0
        net = int(c.get("paid") or 0) - taken
        if net > 0:
            ok.setdefault(answer(c), (c, net, taken))
    if len(ok) != 1:
        return None                 # no line, or more than one, is the payment EMA posted here: not known which paid it
    c, net, taken = next(iter(ok.values()))
    pr = sum(a for g, code, a in c.get("adj") or [] if g == "PR" and code in PATIENT_SHARE and a > 0)
    alw = int(c.get("allowed") or 0)
    # what the payer covered: its allowed amount, unless it answered after another payer (its allowed amount then holds that
    # payer's share too): then its own payment and the patient's share
    by_allowed = alw > 0 and not _after_other_payer(c)
    cov = max(0, (alw if by_allowed else int(c.get("paid") or 0) + pr) - taken)
    rest = max(0, rate - cov)
    full = rest <= max(CORRECTED_SLACK_CENTS, rate // 100)
    posts = c.get("posted") or []
    posted = min((str(p.get("posted") or "") for p in posts if (p.get("cents") or 0) > 0), default="") or None
    ema_cents = int(c.get("ema_net") or 0)
    ema_payer = next((p.get("payer") for p in posts if p.get("payer") and (p.get("cents") or 0) > 0), "") or "insurance"
    payer = c.get("payer") or denier or "The payer"
    code, svc, tail_ = c.get("code") or ln.get("cpt"), c.get("svc") or ln.get("svc"), c.get("check_tail") or "?"
    what = f"{code}{_mods_text(c.get('modifiers'))}"
    share = sum(a for g, _cd, a in c.get("adj") or [] if g == "PR" and a > 0)
    rows = [{"source": "835", "kind": "proof", "date": c.get("date"),
             "text": f"{payer} paid {usd(net)} for {what} of {day(svc)} on {day(c.get('date'))} under claim {c.get('pcn')} (check ending "
                     f"{tail_})" + (f": allowed {usd(c.get('allowed'))}" if c.get("allowed") else "")
                     + (f", {usd(share)} on the patient ({_pr_words(c.get('adj') or [])})" if share else "")
                     + (f"; {usd(taken)} of its payment taken back since" if taken else "") + _taken_note([c])},
            {"source": "production", "kind": "proof", "date": posted,
             "text": f"EMA posted {usd(ema_cents)} from {ema_payer} to {ln.get('cpt')} of {day(ln.get('svc'))} on {day(posted)} under the "
                     f"same check (check ending {tail_})" + (f", in {len(posts)} postings" if len(posts) > 1 else "")}]
    # the words stay short: a person's own state (Sent, Started) carries them after its own, inside the 300 characters a
    # basis keeps, so the person sees the payment to mark Paid
    if full:
        lead = (f"Paid on the corrected claim {c.get('pcn')}: {payer} paid {usd(net)} on {day(c.get('date'))} (check ending {tail_}), "
                f"and EMA posted it to this service on {day(posted)}")
        text = lead + _taken_note([c])
    else:
        came = "allowed on the corrected claim" if by_allowed else "paid on the corrected claim and put on the patient"
        rows.append({"source": "remitwatch", "kind": "rate", "date": None,
                     "text": f"{denier}'s rate for this item: {usd(rate)}; {came}: {usd(cov)}; left: {usd(rest)}"})
        lead = (f"Paid in part on the corrected claim {c.get('pcn')}: {payer} " + (f"allowed {usd(cov)}" if by_allowed else f"paid {usd(cov)}"
                                                                                     + (" with the patient's share" if pr else ""))
                + f" on {day(c.get('date'))} (check ending {tail_}, posted by EMA to this service on {day(posted)}), {usd(rest)} under its "
                f"rate of {usd(rate)}")
        text = lead + ": ask it for the rest"
    return {"rule": CORRECTED_RULE if full else CORRECTED_SHORT_RULE, "full": full, "cents": net, "covered": cov, "by_allowed": by_allowed,
            "rate": rate, "rest": 0 if full else rest, "date": c.get("date"), "payer": payer, "check_tail": c.get("check_tail"), "pcn": c.get("pcn"),
            "line_key": c.get("line_key"), "read": c.get("read"), "posted": posted, "row": c, "rows": rows, "lead": lead, "text": text}


def _corrected_held(cc: dict, work: list, decided: list) -> list[dict]:
    """The work and the decisions on file since the corrected claim's answer (_work_seen's rows): a decision not to appeal
    dated on or after that answer (by the note's own date or the first report that showed it), and work dated after it
    (never work dated only by the first report that showed it, nor Medicare's own crossover: the corrected claim itself is
    work of before its answer)."""
    since = str(cc.get("date") or "")[:10]
    if not since:
        return []
    return ([e for e in decided if str(e.get("date") or "")[:10] >= since]
            + [e for e in work if e.get("dated_by") != "first_report" and not e.get("crossover") and str(e.get("date") or "")[:10] > since])


def _corrected_short(res: dict, fx: dict, cc: dict, today: str, put, held: list | tuple = ()) -> dict | None:
    """paid_on_corrected_claim short of the payer's rate for the item. The safe choice (the owner's order of 8 Dec 2026):
    never closed as paid; what is left stays listed, sized to it (CORRECTED_REST: its shortfall, the payer's rate kept as its
    expected amount), the payment and EMA's posting as its evidence, until the window to dispute the corrected claim's own
    answer closes (counted from that answer, as a short payment as secondary is: _second_role_short). Its work is asking
    the payer to pay the corrected claim at its rate (route call), never a first-level appeal in bulk of the denial the
    corrected claim answered. Work or a decision on file since that answer (`held`: _corrected_held) holds the item as
    today's rules for work in flight and decisions say, worth the rest: None, after sizing it. Where the run also lists the
    corrected claim's own line as a short payment (an underpayment item of that line), the same rest is on both items
    until a rule lets one wait under the other (once.listed_once does not yet)."""
    from .codes import appeal_rule, legal_deadline, rule_facts
    f = fx["item"]
    ar_ = appeal_rule(f.get("payer_group"), f.get("payer_kind"), **rule_facts(f))
    closes = _later(_add(cc["date"], ar_["days"]), legal_deadline(cc["date"], ar_)) if cc.get("date") else None
    _size(res, cc["rest"], CORRECTED_REST)
    if held:
        return None
    if closes and today > closes:
        res["closed_on"], res["closed_basis"] = closes, ar_["label"]
        return put("expired", "expired", f"{cc['lead']}. The window to dispute that answer closed on {day(closes)}, with no work "
                   "pending", cc["rows"])
    res["appeal_block"] = "call"
    res["deadline"], res["deadline_basis"] = closes, f"{ar_['label']}, from the corrected claim's answer of {day(cc['date'])}"
    return put("work_now", CORRECTED_SHORT_RULE, cc["text"], cc["rows"])


def unposted_as_of(f: dict, today: str) -> str | None:
    """The day of the Production report a payment was found not posted on, once that report is too old to show that it still is
    not (ema_checks.PRODUCTION_FRESH_DAYS; detection then carries the item: _carry_unposted), else None."""
    from .ema_checks import PRODUCTION_FRESH_DAYS
    on = str(_ev(f).get("production_as_of") or "")[:10] if f.get("signal") == "REMIT_NOT_POSTED" else ""
    return on if on and (_days(on, today) or 0) > PRODUCTION_FRESH_DAYS else None


def overpaid_state(f: dict, today: str, res: dict, put) -> dict | None:
    """C04 of the review of 2026-12-01: a REMIT_NOT_POSTED item whose payment EMA holds, less money its claims show paid too
    much (ema_checks._overpaid_proto: the same lines paid twice with EMA holding the other payment, or a payment a person
    backed out of EMA with nothing open on the claim). Whose money it is decides (evidence owed_to, remitwatch.refunds, 24
    Dec 2026): an insurer's own is that insurer's to ask for, so nothing is left to do (refunds.asks_done); Medicare's and
    Medicaid's is a refund to send, listed at once, by 60 days from the day that was known; any other program's, or a plan
    nobody can name yet, waits OVERPAID_WAIT_DAYS from that day for the payer to take the money back (a takeback on a later
    remittance changes the judgement, and the item leaves), then is listed as a refund to decide. None for any other item."""
    e = _ev(f)
    if not e.get("overpaid"):
        return None
    cents = int(e.get("overpaid_cents") or f.get("shortfall_cents") or 0)
    payer = f.get("payer_name") or payer_words(f)
    how = [h for h in (e.get("overpaid_how") or []) if h in ("twice", "backed_out")]
    words = "; ".join({"twice": "it paid the same lines twice and EMA holds the other payment",
                       "backed_out": "a person backed it out of EMA and nothing is left open on the claim"}[h] for h in how)
    lead = f"Overpaid {usd(cents)} by {payer}" + (f": {words}" if words else "")
    on = str(e.get("overpaid_on") or f.get("payment_date") or "")[:10]
    row = [{"source": "835", "kind": "proof", "date": on or None, "text": lead}]
    res["appeal_block"] = "credit"
    parts = e.get("owed_to") or [[payer, cents, refunds.plan_of(f.get("payer_name"), f.get("payer_group"), f.get("payer_kind"))]]
    asks, back = refunds.split(parts, cents)
    if asks and not back:
        found = " and ".join({"twice": f"The same lines were paid twice ({usd(cents)}), and EMA holds the other payment",
                              "backed_out": f"A person backed {usd(cents)} of this payment out of EMA, with nothing left open on the claim"}[h]
                             for h in how) or f"{usd(cents)} of this payment is beyond what its claims were owed"
        return refunds.asks_done(res, put, found, asks, row)
    send = sum(c for _n, c, _p in back)
    if asks:
        res["insurer_asks"] = refunds.asked_of(asks)
        _size(res, send, "credit_to_return")
        row += refunds.asked_rows(asks, on or None)
    res["credit_cents"], res["goes_back"], res["patient_back"] = send, back, 0
    refunds.no_clock(res)           # the payer's window to dispute its payment is no day for money it paid too much
    also = refunds.beside_words(asks)
    plan = refunds.clock_of(back)
    due = refunds.due_on(plan, on)
    if due:
        since = "the day it was backed out of EMA" if how == ["backed_out"] else "the remittance that shows it"
        res["deadline"], res["deadline_basis"] = due, refunds.due_basis(plan, usd(sum(c for _n, c, p in back if p == plan)), since)
        return put("work_now", "overpaid_refund", f"{lead}. {plan.capitalize()} expects it back by {day(due)}: refund it, or post it again if "
                   f"it was owed (owner).{also}", row)
    follow = _add(on, OVERPAID_WAIT_DAYS) if on else None
    if follow and today < follow:
        return put("waiting", "overpaid_wait", f"{lead}. Nothing to post: it waits until {day(follow)} for {payer} to take it back.{also}",
                   row, follow)
    if any(p == refunds.UNKNOWN for _n, _c, p in back):
        return put("work_now", "overpaid_refund", f"{lead}, and {payer} has not taken it back in {OVERPAID_WAIT_DAYS} days. Check what kind of "
                   f"plan it is. {refunds.KIND_DECIDES}{also}", row)
    return put("work_now", "overpaid_refund", f"{lead}, and {payer} has not taken it back in {OVERPAID_WAIT_DAYS} days: refund it, "
               f"or post it again if it was owed (owner).{also}", row)


def _plan_on(fx: dict, name: Any, group: Any, kind: Any) -> str:
    """Whose money a payer's payments on an item's service are (remitwatch.refunds.plan_of): its name and kind, what its own
    remittances there file the claim as, and whether traditional Medicare paid it too."""
    from .once import _company_of
    comp = _company_of(group, name)
    rows = [x for x in fx["r835"]["rows"] if x.get("payer")]
    said = {(x.get("cfi"), None) for x in rows if _company_of(None, x["payer"]) == comp}
    medicare = any((x.get("paid") or 0) > 0 and _grp_kind(x["payer"])[1] == "medicare"
                   and MEDICARE_ITSELF.match(str(_grp_kind(x["payer"])[0] or "")) for x in rows)
    return refunds.plan_of(name, group, kind, sorted(said, key=str), medicare)


def _insurers_on_the_line(fx: dict) -> list[str] | None:
    """The insurers holding money on an item's own EMA lines, by name, where every one of them has to ask for its own money
    back (remitwatch.refunds) and no patient's money is on those lines: what EMA shows paid there beyond what was owed is
    theirs alone. None where any of it may be a government program's, a plan's nobody can name, or the patient's."""
    from .once import TOLERANCE_CENTS, _company_of, payer_label
    if _ema_line_totals(fx)["pat_paid"] > 0:
        return None
    held: dict[str, list] = {}
    for p in fx["ema"]["pays"]:
        n, g, k = payer_label(p.get("group"), p.get("payer"))
        x = held.setdefault(_company_of(p.get("group"), p.get("payer")), [n, g, k, 0])
        x[3] += int(p.get("cents") or 0)
    mine = [x for x in held.values() if x[3] > TOLERANCE_CENTS]
    if not mine or not all(x[0] and refunds.is_insurers(_plan_on(fx, x[0], x[1], x[2])) for x in mine):
        return None
    return sorted({str(x[0]) for x in mine})


def _credit_holds_all(fx: dict) -> bool:
    """Whether an item about several services has every one of them on an EMA line in credit (once._services: a line the rules
    never pursue on its own aside). Where one is not, the item is that service's work, never only the credit's."""
    from .once import _bill, _services
    f = fx["item"]
    need = _services(f, _ev(f))
    if len(need) < 2:
        return True
    b = _bill(f.get("patient_control_number"))
    keys = {(b, str(ln["svc"] or "")[:10], str(ln["cpt"])) for ln in fx["ema"]["lines"] if (ln.get("balance") or 0) < -100}
    return all(s & keys for s in need)


def backed_out_state(f: dict) -> tuple | None:
    """The judge read of 11 Dec 2026: a REMIT_NOT_POSTED item whose every claim it names (ema_checks' evidence
    'missing_claims', all of them) EMA posted in full under the payment's own check and a person later reversed there,
    with no 835 of the payer behind the reversal and the claim still open (ema_checks._person_back_out). Nothing was left
    unposted: a person took it back, perhaps for a refund to the payer, perhaps by mistake, and only EMA's history says
    which. So it is a check first (post_backed_out, route 'decide', Check first), never "post it" blind: (state, rule,
    basis, rows) for put(), or None for any other item. The claims named must hold the item's whole amount (an offset of
    another check, or another kind of shortfall, keeps it a payment to post, each claim named in its own step)."""
    e = _ev(f)
    ms = [m for m in e.get("missing_claims") or [] if isinstance(m, dict)]
    if not ms or int(e.get("missing_claims_n") or 0) != len(ms) or any(m.get("how") != "backed_out" for m in ms):
        return None
    cents = sum(int(m.get("cents") or 0) for m in ms)
    if abs(cents - int(f.get("shortfall_cents") or 0)) > 100:
        return None
    payer = f.get("payer_name") or payer_words(f)
    last = max(str(m.get("backed_out_on") or "") for m in ms)
    which = (f"claim {ms[0].get('claim')}" if len(ms) == 1 and ms[0].get("claim") else f"{len(ms)} claims")
    basis = (f"A person reversed {usd(cents)} of {whose(payer)} payment in EMA under its own check ({which}, last on {day(last)}), and no 835 "
             f"took it back: check for a refund to {payer} before posting it again")
    rows = [{"source": "production", "kind": "proof", "date": str(m.get("backed_out_on") or "") or None,
             "text": f"EMA: {usd(m.get('backed_out_cents'))} taken back under the payment's own check on claim {m.get('claim') or '?'}"}
            for m in ms]
    return ("work_now", "post_backed_out", basis, rows)


def voided_charge_state(f: dict) -> tuple | None:
    """The judge read of 11 Dec 2026: a REMIT_NOT_POSTED item whose every claim it names (ema_checks' evidence
    'missing_claims', all of them) has no EMA claim on file, and EMA voided its charge for each service the payment paid
    there (ema_checks._voided_charges). There is nothing in EMA to post the money to: whether the service was the
    practice's to bill is a person's decision (reinstate the charge and post every payment of it, or refund them), so it
    is post_charge_voided (route 'decide', Check first), never "post it": (state, rule, basis, rows) for put(), or None
    for any other item. The claims must hold the item's whole amount."""
    e = _ev(f)
    ms = [m for m in e.get("missing_claims") or [] if isinstance(m, dict)]
    if not ms or int(e.get("missing_claims_n") or 0) != len(ms) or any(m.get("how") != "voided" for m in ms):
        return None
    if abs(sum(int(m.get("cents") or 0) for m in ms) - int(f.get("shortfall_cents") or 0)) > 100:
        return None
    payer = f.get("payer_name") or payer_words(f)
    which = (f"claim {ms[0].get('claim')}" if len(ms) == 1 and ms[0].get("claim") else f"{len(ms)} claims")
    basis = (f"EMA voided its charge for the service {payer} paid ({which}): decide whether it was the practice's to bill, then "
             "reinstate the charge and post the payment, or refund it")
    rows = [{"source": "production", "kind": "proof", "date": str(m.get("last_posted") or "") or None,
             "text": f"EMA: the charge on EMA claim {m.get('ema_claim') or '?'} voided, for claim {m.get('claim') or '?'}"} for m in ms]
    return ("work_now", "post_charge_voided", basis, rows)


def _patient_paid_may_settle(fx: dict) -> bool:
    """Whether the patient's full payment may close an item no payer answered. One owner's switch governs every path that
    closes a service on the patient's payment (settled.SWITCHES patient_paid_settles, the path in settled.settled_by_patient
    too), and never for a Medicaid plan's member: what such a member paid is a refund question, so the item stays listed."""
    from . import settled
    f = fx.get("item") or {}
    return settled.switch_on(fx, "patient_paid_settles") and not (f.get("payer_kind") == "medicaid" or medicaid_member(fx) == "yes")


def paid_on_patient_side(fx: dict) -> dict | None:
    """The list fix of 11 Dec 2026: a claim no payer answered (CLAIM_SIGNALS, no payer's reason or answer on file) on which
    EMA holds no claim line of its own, whose every service EMA holds on the patient's side alone (fx['patient_side']:
    _patient_side): its charge posted there, nothing left open (the patient's payments and what was taken off their balance
    meet the charge), and the patient's payments at least what the payer would pay for it (_owed, within a dollar). That is
    settled_in_ema's claim no payer answered whose EMA line the patient closed, read where EMA holds no claim for the visit:
    the practice holds the money, and a payment from the payer now would go back to the patient. Less than that leaves the
    payer's share unanswered: the claim is chased as never answered. Under the owner's switch patient_paid_settles, never
    for a Medicaid plan's member (_patient_paid_may_settle). {'text', 'rows', 'proof', 'credit' (what the patient's money
    there comes to beyond the charge: _decide lists it as a check of the patient's account), 'paid', 'charge', 'adjusted',
    'what'}, else None."""
    f = fx["item"]
    side = fx.get("patient_side") or []
    if not side or f.get("signal") not in CLAIM_SIGNALS or f.get("carc") or own_rows(fx) or fx["ema"]["lines"]:
        return None
    if not _patient_paid_may_settle(fx):
        return None
    keys = {(str(s)[:10], str(c)) for s, c in _service_keys(f)}
    got = {(str(r.get("svc") or "")[:10], str(r.get("cpt") or "")): r for r in side}
    if not keys or not keys <= set(got):
        return None             # a service EMA holds nowhere: the payer may still owe it
    ch = pp = pa = 0
    rows = []
    for k in sorted(keys):
        r = got[k]
        c, p, a = int(r.get("charges") or 0), int(r.get("pat_paid") or 0), int(r.get("pat_adj") or 0)
        if c <= 0 or c - p - a > 0:
            return None         # no charge on the patient's side, or some of it still open there
        ch, pp, pa = ch + c, pp + p, pa + a
        left = c - p - a
        rows.append({"source": "production", "kind": "patient_side", "date": r.get("last_paid") or r.get("last_posted"),
                     "text": f"{k[1]} of {day(k[0])}: EMA holds it on the patient's side only, with no claim (its postings carry no "
                             f"claim link): the charge {usd(c)}" + (f" posted {day(r['first_charge_posted'])}" if r.get("first_charge_posted") else "")
                             + f", the patient's payments of {usd(p)}" + (f" (the last on {day(r['last_paid'])})" if r.get("last_paid") else "")
                             + f" and {usd(a)} taken off their balance: {usd(c)} = {usd(p)} + {usd(a)} + "
                             + (f"{usd(left)} open" if left >= 0 else f"a credit of {usd(-left)} to the patient")})
    owed = _owed(f, fx)
    if pp <= 0 or pp + 100 < owed:
        return None
    rows.append({"source": "remitwatch", "kind": "worth", "date": None,
                 "text": f"What the payer would pay for it, by the item's own figure: {usd(owed)}; the patient paid {usd(pp)}"})
    what = "this service" if len(keys) == 1 else f"its {len(keys)} services"
    text = (f"Settled by the patient: EMA holds {what} on the patient's side only, with no claim: the patient paid {usd(pp)} of the "
            f"{usd(ch)} charge" + (f" and {usd(pa)} was taken off their balance" if pa else "") + ", nothing open; no payer answered "
            "this claim, and a payment from the payer now would go back to the patient")
    proof = {"rule": PATIENT_SIDE_RULE, "cents": 0, "date": None, "payer": None, "source": "production", "text": text}
    # what the patient paid, and had taken off, beyond the charge: a credit the patient may be owed back (F6)
    credit = max(0, pp + pa - ch)
    return {"text": text, "rows": rows, "proof": proof, "credit": credit, "paid": pp, "charge": ch, "adjusted": pa, "what": what}


def settled_question(se: dict) -> str:
    """The basis of a line EMA shows settled with money no remittance on file explains (settled_in_ema): the payment, who made
    it, the day and the check's end, and what a person has to tell. A line with only a total in EMA names what it has."""
    who = se.get("who") or []
    tail_ = f"; the patient paid {usd(se['pat'])}" if se.get("pat") else ""
    if not who:
        return (f"EMA shows this line settled: insurance paid {usd(se['ins'])}, the patient paid {usd(se['pat'])}, {usd(se['open'])} "
                "open: find which payer paid and whether it settles this service")
    said = " and ".join(f"{usd(m['cents'])} from {m['payer'] or 'an insurer'} on {day(m['posted'])}"
                        + (f" (check ending {m['check_tail']})" if m.get("check_tail") else "") for m in who[:2])
    more = f" and {len(who) - 2} more" if len(who) > 2 else ""
    return (f"EMA shows this line settled with {said}{more}, and no remittance on file says what it paid{tail_}: look at that payment in "
            "EMA. If it paid this service, close this as Paid; if not, work the denial")


def _no_price_of_its_own(x: dict) -> bool:
    """Whether a line of a remittance the payer refused has no price a patient could have paid: a tracking code (a post-operative
    visit, 99024, or any line billed at a token charge of $1 or less), or an add-on (G2211 the usual one) refused as part of the
    visit (reason 97)."""
    from .codes import ADD_ON_CODES
    return x.get("code") == "99024" or int(x.get("charge") or 0) <= SLACK_CENTS or (
        x.get("code") in ADD_ON_CODES and any(c == "97" for _g, c, _a in x["adj"]))


def _own_share_paid(fx: dict, tot: dict) -> dict:
    """What a patient's payment on a refusal that is the practice's was for (24 Dec 2026), for settled_in_ema: {'back': what they
    paid for the refused service itself, theirs to get back unless they had agreed to pay for it, in cents}, or {'why', ...} where
    all they paid was theirs to pay. `tot`: _ema_line_totals.
    What they paid on a line the same answer left them a deductible, coinsurance or copay on is their own share, up to it.
    'visit_share': every line the answer refused has no price of its own (_no_price_of_its_own: an add-on refused as part of the
    visit, a tracking code billed at a cent), and the patient paid no more on the claim than the share it left them on the
    others: that is the visit's own copay, wherever EMA posted it. A dollar beyond it was paid for the refused line.
    'ema_price': EMA holds a later answer of the payer that no remittance on file carries (posting_of_835), and wrote each refused
    line down by the contract's routine reduction, and by nothing else, to exactly what the patient paid. A write-down posted
    before the refusal is an earlier answer's, which the refusal took back; one posted with the refusal's own check alone is no
    price the payer gave, nor is one for a reason of its own (CO-97 posted as contractual). Never for a refusal that leaves the
    service on the practice whatever the patient paid (settled.PRACTICE_LIABLE).
    'first_share': another payer had answered first and left them that much, all of it paid, so this payer, asked as the second, owes nothing more
    (30 Dec 2026: a refusal of such a claim asked whether the first plan's deductible goes back to the patient)."""
    from .settled import PRACTICE_LIABLE
    f, own = fx["item"], [x for x in own_rows(fx) if x.get("line_key")]
    claims = {x["claim_key"] for x in own}
    answer = [x for x in standing_rows(fx["r835"].get("bill_rows") or []) if x.get("line_key") and x["claim_key"] in claims]
    shares: dict[tuple, int] = {}
    turned, codes, share = [], set(), 0
    for x in answer:
        part = sum(a for g, c, a in x["adj"] if g == "PR" and c in SHARE_CODES and a > 0)
        if part:
            share += part
            codes.add(str(x["code"]))
            for code in {x["code"], x["ocode"]} - {None, ""}:
                shares[(str(x["svc"] or "")[:10], code)] = shares.get((str(x["svc"] or "")[:10], code), 0) + part
        elif (x["paid"] or 0) <= 0:
            turned.append(x)
    # what a payer that answered before this one left to them is theirs too (never beside the same money of this answer's own share)
    before = first_payer_rows(fx, own)
    theirs = {k: sum(a for c, a in put_on_patient(x) if c in SHARE_CODES) for k, x in before.items()}
    for o in own:
        for code in {o["code"], o["ocode"]} - {None, ""}:
            at = (str(o["svc"] or "")[:10], code)
            shares[at] = max(shares.get(at, 0), theirs.get(o["line_key"], 0))
    held = fx["ema"].get("claim_lines") or []
    paid = sum(ln["pat_paid"] for ln in held)
    if share and turned and all(_no_price_of_its_own(x) for x in turned) and held and tot["pat_paid"] <= paid <= share + 1:
        return {"why": "visit_share", "date": max(x["date"] or "" for x in own), "share": share, "codes": ", ".join(sorted(codes)),
                "refused": ", ".join(sorted({f"{x['code']} ({', '.join(sorted({f'{g}-{c}' for g, c, a in x['adj'] if a}))})" for x in turned}))}

    def left(ln: dict) -> int:
        return shares.get((str(ln.get("svc") or "")[:10], ln.get("cpt")), 0)
    lines = fx["ema"]["lines"]
    back = tot["pat_paid"] - sum(min(ln.get("pat_paid_joined") or 0, left(ln)) for ln in lines)
    refused = str(f.get("payment_date") or "")[:10]
    downs = [z for z in fx["ema"].get("reasons") or [] if (z.get("contr") or 0) > 0]
    paper = sorted(day_ for p in fx["ema"].get("pays") or [] if p.get("check") and not posting_of_835(p) and _same_payer(p.get("group"), f.get("payer_group"))
                   and (day_ := str(p.get("posted") or "")[:10]) >= refused)
    if back > 1 and str(f.get("carc") or "") not in PRACTICE_LIABLE and refused and paper and downs and all(
            z.get("cls") == "routine" and str(z.get("first") or "")[:10] >= refused for z in downs) and all(
            left(ln) or ((ln.get("contractual") or 0) > 0 and not ln.get("noncontractual") and not ln.get("pat_adj_joined") and (
                ln.get("pat_paid_joined") or 0) > 0 and abs((ln.get("charges") or 0) - ln["contractual"] - ln["pat_paid_joined"]) <= 1)
            for ln in lines):
        return {"why": "ema_price", "date": paper[0], "down": sum(ln.get("contractual") or 0 for ln in lines if not left(ln))}
    if back <= 1 and own and all(theirs.get(o["line_key"]) for o in own) and tot["pat_paid"] + 100 >= sum(theirs.values()):
        x = max(before.values(), key=lambda r: (str(r.get("date") or ""), r.get("line_key") or ""))
        return {"why": "first_share", "date": x["date"], "share": sum(theirs.values()), "first": row_words(x)}
    return {"back": back if back > 1 else 0}


def _outside_credit(fx: dict) -> dict:
    """An item about several services some of which are on an EMA line in credit, with the others' lines alone (24 Dec 2026): the
    credit balance item carries that line and all the money on it, so what the patient or an insurer paid there settles nothing
    of the services left, and is no part of what is asked about them (a visit the patient overpaid, beside a refused biopsy
    nobody paid: the biopsy is still the payer's to pay). Any other item as it is."""
    lines = fx["ema"]["lines"]
    if not any((ln.get("balance") or 0) < -100 for ln in lines) or _credit_holds_all(fx):
        return fx
    return dict(fx, ema=dict(fx["ema"], lines=[ln for ln in lines if (ln.get("balance") or 0) >= -100]))


def _price_left_on_patient(f: dict, fx: dict, tot: dict) -> dict | None:
    """A claim no remittance answered whose $0 answer is posted in EMA (ema_bare_zero), where what the patient paid or had taken off their
    balance is the payer's own price, to the dollar or at least 95% of it, and EMA calls every line Resolved/Paid: the plan put its price on
    the patient, and that was settled (the hand read of 24 Dec 2026). What EMA still shows open then is the contract's reduction,
    which nobody posted. settled_in_ema's answer {'kind': 'patient_paid', 'why': 'zero_posted', ...}, else None."""
    if f.get("signal") not in CLAIM_SIGNALS or f.get("carc") or own_rows(fx):
        return None
    zero, part, owed = _ev(f).get("ema_bare_zero"), tot["pat_paid"] + tot["pat_adj"], _owed(f, fx)
    if not isinstance(zero, dict) or tot["several"] or tot["facility"] or tot["ins_paid"] > 0 or not 0 < part <= owed + 100 \
            or (part + 100 < owed and part * 20 < owed * 19) or not all("PAID" in str(ln.get("status") or "").upper() for ln in fx["ema"]["lines"]):
        return None
    return {"ins": 0, "pat": tot["pat_paid"], "open": tot["balance"], "group": _carc_group(fx), "kind": "patient_paid", "why": "zero_posted",
            "adj": tot["pat_adj"], "zero": zero}


def settled_in_ema(fx: dict) -> dict | None:
    """A denial that EMA shows settled with money on the line, while the denying payer paid nothing on its 835 and no rule
    proves who paid: {'kind': 'insurer' (insurance money: find which payer paid), 'patient_pr' (the patient paid what was
    theirs to pay), 'patient_co' (the patient paid what the payer put on the practice: theirs to get back, unless they agreed),
    'ins', 'pat', 'open', 'group'}, else None. EMA's line, never its claim status (C02, H6). Insurance money whose payer and
    line the remittances on file give (ema_money: it paid the other line of the code, the payer took it back, it is another
    payer's part, EMA holds it on the wrong line) is no question: the denial is worked, with those words (ema_money_words).
    'who': the payments nobody can tell, for the question's words."""
    f = fx["item"]
    if f.get("category") not in ("denial", "bundling") or f.get("signal") in OWN_RULES or str(f.get("carc") or "") in COB_CARCS:
        return None             # a coordination-of-benefits denial is a task to find the first payer, whatever EMA shows
    if _left_by_first(fx):
        return None             # the money is the first payer's, for the claim's other services: the state's words say so
    fx = _outside_credit(fx)
    tot = _ema_line_totals(fx)
    if tot["n"] and tot["balance"] > 0:
        return _price_left_on_patient(f, fx, tot)       # (the one reading of a line EMA still shows money open on)
    if not tot["n"]:
        return None
    if (f.get("paid_cents") or 0) > 0 or any((x["paid"] or 0) > 0 for x in own_rows(fx) if x["status"] != "22"):
        return None
    if f.get("signal") == "EMA_DENIED" and (_ev(f).get("line_paid_with") or _ev(f).get("line_patient_part")):
        # a denial of a part, known to EMA alone: what the payer paid in the answer that refused the rest, and the patient's
        # part of the line, are named by the check itself (ema_checks.ema_denials). Who paid is known, and neither sum settles
        # the refused part: a denial to work, never 'find which payer paid' (the review of the small amounts, S5)
        with_, part = (sum(int(x or 0) for x in _ev(f).get(k) or []) for k in ("line_paid_with", "line_patient_part"))
        tot = dict(tot, ins_paid=max(0, tot["ins_paid"] - with_), pat_paid=max(0, tot["pat_paid"] - part))
    group = _carc_group(fx)
    # a patient-group denial (decision 2) is the patient's to pay in full, so what EMA took off the patient's balance
    # settles it with the patient's payment; any other denial is settled by the patient's payment alone
    adjusted = patient_denial(f)
    out = {"ins": tot["ins_paid"], "pat": tot["pat_paid"], "open": tot["balance"], "group": group,
           "adj": tot["pat_adj"] if adjusted and tot["pat_adj"] > 0 else 0}
    share = _ev(f).get("second_share")
    if isinstance(share, dict):
        # a second payer's denial of the share the first payer left (detect DN7): the first payer's money settled its own part, and
        # what the patient paid is off the item already, so only another insurer's money may have settled the share
        tot = dict(tot, ins_paid=tot["ins_paid"] - sum(p["cents"] or 0 for p in fx["ema"]["pays"]
                                                       if _same_payer(p.get("group"), share.get("first_payer"))))
    if tot["ins_paid"] > 0:
        if _refused_beside(fx, tot):
            return None
        loose, who = unexplained_money(fx)
        if loose > 0:
            return dict(out, kind="insurer", loose=min(loose, tot["ins_paid"]),
                        who=[{k: m.get(k) for k in ("payer", "cents", "posted", "check_tail", "in_835")} for m in who])
        if any(m["kind"] in ("sister", "own", "first") for m in ema_money(fx)):
            # the money is the code's other line's, or the line's own part payment, or the first payer's: what the patient paid
            # is their part of that, never of the denied money
            return None
    if isinstance(share, dict):
        return None
    owed = _owed(f, fx)
    if f.get("signal") in CLAIM_SIGNALS and not f.get("carc") and not own_rows(fx):
        # no payer's answer is on file (a claim no payer answered, or one that never reached the payer): no denial put
        # anything on the practice, so a patient's payment is never 'appeal it, or refund the patient' (K9 of the review of
        # 2026-12-01: two such claims were listed so). The patient's payment of at least what the payer would pay, with the
        # line closed, settles it: the practice holds the money, and a payer's payment now would go back to the patient.
        # Less than that leaves the payer's share unanswered: the claim is chased as never answered
        if not tot["several"] and tot["pat_paid"] > 0 and tot["pat_paid"] + 100 >= owed:
            return dict(out, kind="patient_paid", why="no_answer")
        return _price_left_on_patient(f, fx, tot)
    # (what a first payer left them is theirs whatever this payer's own price is: paid whole, it settles the line)
    if not tot["several"] and tot["pat_paid"] > 0 and (tot["pat_paid"] * 2 >= owed or (adjusted and tot["pat_paid"] + tot["pat_adj"] >= owed)
                                                       or _own_share_paid(fx, tot).get("why") == "first_share"):
        # the patient's payment is the patient's share when a later answer of the line put it on the patient (the payer
        # reprocessed it to the deductible), when this denial only repeats a claim already answered (a duplicate), or when
        # the payer's answer put nothing on the practice (group PR or OA, or only the patient's share and the contract
        # reduction), or when what they paid is the visit's own share or EMA's price after the refusal (_own_share_paid): only
        # another CO or PI denial the patient paid is money they may be owed back
        mine = str(f.get("payment_date") or "")[:10]
        code, svc = f.get("procedure_code"), str(f.get("service_date") or "")[:10]
        later = [x for x in standing_rows(fx["r835"]["rows"]) if x.get("line_key") and (x["date"] or "") > mine
                 and x.get("code") == code and (x.get("svc") or "")[:10] == svc and any(a > 0 for _c, a in put_on_patient(x))]
        if later:
            x = max(later, key=lambda r: (r["date"] or "", r.get("line_key") or ""))
            return dict(out, kind="patient_pr", why="later_pr", date=x["date"],
                        pr=", ".join(f"{g}-{c}" for g, c, a in x["adj"] if g == "PR" and a > 0))
        if str(f.get("carc") or "") in DUP_CARCS:
            return dict(out, kind="patient_pr", why="duplicate")
        own_adj = [(g, c) for x in own_rows(fx) for g, c, a in x["adj"] if a]
        if group in ("PR", "OA") or (not group and own_adj and all(g == "PR" or (g == "CO" and c in ("45", "253")) for g, c in own_adj)):
            return dict(out, kind="patient_pr", why="pr" if group in ("PR", "") else "oa")
        theirs = _own_share_paid(fx, tot)
        if theirs.get("why"):
            return dict(out, kind="patient_pr", **theirs)
        if not theirs["back"]:
            return None         # they paid the share the payer left them and nothing for the refused service: nobody settled that
        return dict(out, kind="patient_co", pat=theirs["back"], share=out["pat"] - theirs["back"])
    return None


def reversed_share(fx: dict, skip: list | tuple = (), cob: bool = False) -> dict | None:
    """A denial whose every service the payer's own earlier answer of the same claim (the same claim id and payer claim
    number), on or before this answer and since reversed, allowed and put wholly on the patient's deductible, coinsurance
    or copay, paying nothing; no later standing answer of that payer pays the service, and no payment came beside the
    reversal (sweep fix 3, P5). The payer's money for the service is then $0: the allowed amount is the patient's. Never a
    coordination-of-benefits denial (CO-22): finding the plan that pays first is a task of its own whatever the payer's
    earlier answer or EMA shows (C13, as settled_in_ema), but for the one the patient has paid whole (`cob`, _cob_paid_by_patient).
    {'share': the patient's cents, 'rows': the reversed answers and
    their reversals, 'skipped': the codes left out, 'keys': the (date, code) services it covers}, else None. `skip`: the codes part 1's P5 found billed again under
    another code and paid (res['recoded_part']): no longer owed here, so neither in the share nor needed for it."""
    f = fx["item"]
    if f.get("category") not in ("denial", "bundling") or f.get("signal") in OWN_RULES or (f.get("paid_cents") or 0) > 0 \
            or (str(f.get("carc") or "") in COB_CARCS) is not cob:
        return None
    own = own_rows(fx)
    every = set(_service_keys(f))
    skip = {str(c) for c in skip or () if c}
    keys = {k for k in every if k[1] not in skip}
    if not own or not keys:
        return None
    pcn, pccn = own[0].get("pcn"), str(own[0].get("pccn") or "").strip()
    if not pcn or not pccn:
        return None
    from .settled import same_company
    grp, mine = f.get("payer_group"), str(f.get("payment_date") or "")[:10]
    rows = fx["r835"]["rows"]
    ours = lambda x: same_company(row_group(x)[0], grp)      # noqa: E731
    hits, svcs = [], []
    for svc, code in sorted(keys):
        ok = []
        for x in rows:
            if not x.get("line_key") or x["status"] not in ("1", "19", "2") or not x.get("reversed_by") or (x["paid"] or 0) != 0:
                continue
            if x["pcn"] != pcn or str(x.get("pccn") or "").strip() != pccn or (x["svc"] or "")[:10] != svc or code not in (x["code"], x["ocode"]):
                continue
            if (x["date"] or "") > mine or not ours(x):
                continue
            alw = x.get("allowed") or 0
            share = sum(a for g, c, a in x["adj"] if g == "PR" and c in PATIENT_SHARE)
            if alw > 0 and abs(share - alw) <= 100 and not any(a and g == "PR" and c not in PATIENT_SHARE for g, c, a in x["adj"]):
                ok.append((x, share))
        if not ok:
            return None
        hits.append(max(ok, key=lambda t: (t[0]["date"] or "", t[0].get("line_key") or "")))
        svcs.append((svc, code))
    if any((x["paid"] or 0) > 0 and ours(x) and ((x["svc"] or "")[:10], x["code"]) in keys for x in standing_rows(rows) if x.get("line_key")):
        return None                 # the payer pays the service on an answer that stands: its own money, not the patient's
    revs = [x for x in rows if x["status"] == "22" and (x.get("line_key") or x.get("claim_key")) in {h[0]["reversed_by"] for h in hits}]
    tks = {x.get("tk") for x in revs}
    if any(x["status"] != "22" and (x["paid"] or 0) > 0 and x.get("tk") in tks and ours(x) for x in rows):
        return None                 # the reversal came with a payment on its own remittance: a reprocessing that paid
    out = []
    for x, share in hits:
        out.append({"source": "835", "kind": "answer", "date": x["date"],
                    "text": f"{row_words(x)} answered {x['code']} on {day(x['date'])}" + (f" (check ending {x['check_tail']})" if x.get("check_tail") else "")
                            + f": allowed {usd(x.get('allowed'))}, all of it on the patient ("
                            + ", ".join(f"PR-{c} {usd(a)}" for g, c, a in x["adj"] if g == "PR" and a) + "), paid $0"})
    for r in revs:
        out.append({"source": "835", "kind": "reversal", "date": r["date"],
                    "text": f"{row_words(r)} reversed that answer on {day(r['date'])}" + (f" (check ending {r['check_tail']})" if r.get("check_tail") else "")})
    return {"share": sum(s for _x, s in hits), "allowed": sum(x.get("allowed") or 0 for x, _s in hits),
            "co": sum(a for x, _s in hits for g, _c, a in x["adj"] if g == "CO" and a > 0),
            "words": _pr_words([a for x, _s in hits for a in x["adj"]]), "rows": out,
            "skipped": sorted({k[1] for k in every - keys}), "keys": svcs}


def _posted_off(fx: dict) -> dict | None:
    """The write-downs EMA posted on the item's lines on a day a remittance was posted on them (its posting rule, nobody's
    decision; settled.staff_writeoff reads a later one as a person's): {'cents', 'date', 'codes'}, else None."""
    ema = fx["ema"]
    remit = {p["posted"] for p in ema["pays"] if p.get("posted") and (p.get("cents") or p.get("check"))}
    at = [z for z in ema["reasons"] if z.get("grp") not in ("", "PR", None) and (z.get("contr") or 0) + (z.get("nonc") or 0) > 0
          and z.get("first") in remit]
    if not at:
        return None
    return {"cents": sum((z.get("contr") or 0) + (z.get("nonc") or 0) for z in at), "date": max(z["first"] for z in at),
            "codes": ", ".join(sorted({f"{z['grp']}-{z['code']}" for z in at}))}


def _side_of(adj: list) -> str:
    if any(g == "PR" and (a or 0) > 0 for g, a in adj):
        return "patient"
    if any(g in ("CO", "PI") and (a or 0) > 0 for g, a in adj):
        return "practice"
    return ""


def _standing_side(fx: dict, keys: list | tuple | None = None) -> str:
    """Whom the item's own answer, while it stands (its line or claim, neither reversed nor a reversal), leaves the service
    on: 'patient' when it puts an amount on the patient (a PR reason), 'practice' when its reasons are only the practice's
    or the payer's (CO or PI: a contractual denial, under which the patient owes nothing), '' when none of its own answers
    stands (the payer reversed its denial too) or it names no such reason.
    `keys`: the (date, code) services to read, each on its own standing line's reasons (a claim-level reason names no
    service: read for a service only when its line gives none, or no line of it stands); 'practice' when any of them stands
    on the practice (a contractual denial of one service is never billed beside another's share: review of the mend, V3),
    'patient' only when every one stands on the patient."""
    # (a question an insurer files under the patient's group leaves nothing on them: the service is the practice's to work)
    said = lambda x, of: [("CO" if g == "PR" and asks_only(x) else g, a) for g, _c, a in x.get(of) or []]      # noqa: E731
    stand = standing_rows(own_rows(fx))
    whole = _side_of([z for x in stand for z in said(x, "adj") + said(x, "cadj")])
    if not keys:
        return whole
    sides = []
    for svc, code in keys:
        mine = [x for x in stand if x.get("line_key") and (x.get("svc") or "")[:10] == str(svc or "")[:10]
                and code in (x.get("code"), x.get("ocode"))]
        if not mine:
            sides.append(whole)
            continue
        sides.append(_side_of([z for x in mine for z in said(x, "adj")]) or _side_of([z for x in mine for z in said(x, "cadj")]))
    if "practice" in sides:
        return "practice"
    return "patient" if sides and all(x == "patient" for x in sides) else ""


def qmb_share(fx: dict) -> dict | None:
    """A $0 denial of a Medicare or Medicare Advantage service whose claim's paid lines carry N781 or N782 (the patient is
    a Medicaid or Qualified Medicare Beneficiary: do not bill, review the patient's liability): {'cents', 'ratio', 'paid',
    'allowed', 'codes'}, else None. Overturned, the denial brings only what the payer pays of its allowed amount: the
    patient's coinsurance cannot be billed to the patient (the judge's reads of 11 Dec 2026: a Humana Medicare Advantage
    visit listed at the plan's whole allowed amount, EMA having taken the patient's coinsurance off the paid lines). Its
    size is the payer's rate (the item's expected amount) times the share of the allowed amount the payer paid on those
    paid lines of the same claim (sequestration out too), counted on the allowed amount less the deductible (PR-1) and the
    copay (PR-3) those lines carried: each is taken once (a deductible met on the paid line, a copay for the visit), so the
    denied line, overturned, pays the payer's share of its whole rate (the review of 11 Dec 2026, H1: a paid line that met
    the deductible had cut the size by the deductible's part). None when no such line, when another payer paid on them (a
    second payer may cover the patient's share), or when the payer paid all it allowed less them."""
    f = fx["item"]
    if f.get("payer_kind") not in ("medicare", "medicare_advantage"):
        return None
    if f.get("category") in ("underpayment", "downcoding"):
        return _qmb_short(fx)
    if f.get("category") not in ("denial", "bundling") or int(f.get("paid_cents") or 0) > 0:
        return None
    base = int(f.get("expected_cents") or 0) or int(f.get("shortfall_cents") or 0)
    own = own_rows(fx)
    claims = {x.get("claim_key") for x in own if x.get("claim_key")}
    if base <= 0 or not claims:
        return None
    bill = [x for x in standing_rows(list(fx["r835"]["rows"]) + list(fx["r835"].get("day_rows") or [])) if x.get("line_key")]
    qmb = [x for x in bill if x.get("claim_key") in claims and x not in own and (x.get("paid") or 0) > 0
           and QMB_RARCS & {str(c).strip().upper() for c in list(x.get("rmk") or []) + list(x.get("crmk") or [])}]
    if not qmb:
        return None
    paid_lines = {(x.get("svc"), x.get("code")) for x in qmb}
    if any((x.get("svc"), x.get("code")) in paid_lines and x.get("claim_key") not in claims and (x.get("paid") or 0) > 0
           and not _same_payer(row_group(x)[0], f.get("payer_group")) for x in bill):
        return None             # another payer paid on those services: the patient's share may be covered as second payer

    return _payers_share(base, qmb, qmb)


def _qmb_allowed(x: dict) -> int:
    """What the payer allowed on a paid line, a deductible or a copay on it left out: each is taken once (QMB_ONCE_PR), never part of the
    share the payer keeps."""
    once = sum(int(a or 0) for g, c, a in x.get("adj") or [] if g == "PR" and str(c) in QMB_ONCE_PR)
    if x.get("allowed"):
        return int(x["allowed"]) - once
    # the allowed amount from the answer itself: the payment, the patient's share and the sequestration
    return int(x.get("paid") or 0) + sum(int(a or 0) for g, c, a in x.get("adj") or [] if g == "PR" or (g == "CO" and c == "253")) - once


def _payers_share(base: int, lines: list[dict], named: list[dict]) -> dict | None:
    """`base` at the share of its allowed amount the payer paid on `lines`; None where it paid all of it. `named`: the lines whose remarks
    say the patient is a Qualified Medicare Beneficiary."""
    paid, allowed = sum(int(x.get("paid") or 0) for x in lines), sum(_qmb_allowed(x) for x in lines)
    if allowed <= 0 or paid <= 0 or paid >= allowed:
        return None
    ratio = paid / allowed
    codes = sorted({str(c).strip().upper() for x in named for c in list(x.get("rmk") or []) + list(x.get("crmk") or [])} & QMB_RARCS)
    return {"cents": int(round(base * ratio)), "ratio": ratio, "paid": paid, "allowed": allowed, "codes": codes}


def _qmb_short(fx: dict) -> dict | None:
    """qmb_share for a payment that is short, a visit answered at a lower level or a line cut in part: the patient's 20 percent of what is
    missing cannot be billed to a Qualified Medicare Beneficiary, so the item is worth what the payer itself would pay of it, at the
    share it paid of the line's own allowed amount (a Medicare Advantage plan's 2 percent sequestration off too, where the line shows
    it): the read of 24 Dec 2026. None without the remark on the line or its claim, where the line was paid nothing, or where another
    payer paid on the service (a second payer may cover the patient's share)."""
    f = fx["item"]
    own = [x for x in standing_rows(own_rows(fx)) if x.get("line_key") and (x.get("paid") or 0) > 0]
    claims = {x.get("claim_key") for x in own if x.get("claim_key")}
    if not own or not claims:
        return None
    bill = [x for x in standing_rows(list(fx["r835"]["rows"]) + list(fx["r835"].get("day_rows") or [])) if x.get("line_key")]
    named = [x for x in own + bill if x.get("claim_key") in claims
             and QMB_RARCS & {str(c).strip().upper() for c in list(x.get("rmk") or []) + list(x.get("crmk") or [])}]
    if not named:
        return None
    mine = {(x.get("svc"), x.get("code")) for x in own}
    if any((x.get("svc"), x.get("code")) in mine and x.get("claim_key") not in claims and (x.get("paid") or 0) > 0
           and not _same_payer(row_group(x)[0], f.get("payer_group")) for x in bill):
        return None
    # (an item the run has sized so already keeps the whole gap beside it: read again from its own size, the share was taken twice)
    gap = int((_ev(f).get(QMB_PART) or {}).get("size_before_cents") or f.get("shortfall_cents") or 0)
    base = gap
    if f.get("signal") == "BUNDLED_IN_PART":
        from . import part_cut
        base += int(part_cut.of(f).get("withheld") or 0)        # (the 2 percent is in the payer's share already: taken off once)
    got = _payers_share(base, own, named) if base > 0 else None
    return dict(got, size_before_cents=gap) if got else None


def _size(res: dict, cents: int, by: str) -> None:
    """A state's own size for the item (P5, B: a share, never the payer's rate). The share already leaves out the services
    part 1's P5 found billed again under another code and paid (both pass res['recoded_part']'s codes as `skip`), so the
    run takes nothing more off for them (res['recoded_part'] 'in_size'): the share and a recoded service's whole rate are
    not the same unit (review B8)."""
    res["size_cents"], res["size_by"] = max(int(cents), 0), by
    rp = res.get("recoded_part")
    if rp and rp.get("codes"):
        res["recoded_part"] = dict(rp, in_size=True)


# ------------------------------------------------------------------------------------------ the patient's side in EMA
# The owner's order of 8 Dec 2026 (the first claim a biller opened said "bill the patient" for a patient EMA had already
# billed). Before a rule of the bill-the-patient category (BILL_PATIENT_RULES) puts an item in Work now, or a
# patient-group denial stays there as EMA's settled line, what EMA's own reports hold is read, in this order, each with its
# dated proof: an insurance payment after the denial that leaves nothing open with nothing written off beside it (settled,
# done); the patient's payment (the rules that bill already take it off: done, or the rest); the patient's share written
# off in EMA (not Work now: a person's decision, or with no decision counted with the money given up without one, the
# owner's rule 2); EMA's newest A/R holding the balance on the patient's own account (billed in EMA, done); EMA's line
# closed, a Production report of a day after the answer showing it, with nothing for the service on its newest A/R
# (settled in EMA, done). Only money EMA still holds on the insurance side is the work; where the reports cannot tell, the
# item is decided as before. EMA's claim status word never decides any of it.
SLACK_CENTS = 100           # a dollar: what EMA's rounding and a cent-level posting leave either way


def bill_owed(fx: dict, res: dict) -> int:
    """What a bill to the patient asks: the size its rule set (the share less what EMA shows the patient paid: patient_share,
    patient_open, reversed_share), else the patient's share the rule weighed, else the item's own share."""
    if res.get("size_cents") is not None and res.get("size_by") in ("patient_share", "patient_open", "reversed_share"):
        return int(res["size_cents"])
    sh = res.get("patient_share")
    if isinstance(sh, dict) and sh.get("left") is not None:
        return int(sh["left"])
    return int(patient_share(fx).get("left") or 0)


def bill_since(fx: dict) -> str:
    """The day the money was put on the patient: the item's payment date, the payer's answer (a second payer's share taken
    back is dated on the takeback's day: detect._emit_taken_back)."""
    return str(fx["item"].get("payment_date") or "")[:10]


def _remit_days(fx: dict) -> set[str]:
    """The days a remittance was posted on the item's lines in EMA (a payment, or a $0 answer under a check)."""
    return {str(p["posted"])[:10] for p in fx["ema"]["pays"] if p.get("posted") and (p.get("cents") or p.get("check"))}


def paid_after(fx: dict, since: str) -> list[dict]:
    """EMA's insurance postings on the item's lines after `since` (the day the money was put on the patient), other than
    the item's own remittance (its 835's check): payments, and takebacks as negative amounts. A payment whose own remittance is on file came
    on that remittance's day, however late EMA posted it: the first payer's, posted after the next one had refused the share, is none since."""
    f = fx["item"]
    own_tk = f.get("transaction_key")
    own = {x.get("trace") for x in own_rows(fx) if x.get("trace")}
    return [p for p in fx["ema"]["pays"] if int(p.get("cents") or 0) and since and str(p.get("posted") or "")[:10] > since
            and not (int(p["cents"]) > 0 and "" < str(p.get("trace_date") or "")[:10] <= since)
            and not (own_tk and p.get("trace_key") == own_tk) and not any(_same_check(p.get("check"), c) for c in own)]


def write_offs(fx: dict) -> list[dict]:
    """EMA's adjustments on the item's lines that took money off rather than reduced the charge by contract: every reason
    but a payer's routine contractual reduction (CO-45 and the like): a patient-group reason EMA posted as an adjustment,
    EMA's own kinds (Courtesy, Small Balance), a payer's denial reason."""
    return [z for z in fx["ema"]["reasons"] if (z.get("contr") or 0) + (z.get("nonc") or 0) > 0 and z.get("cls") != "routine"]


def _ar_cents(a: dict) -> int:
    """What an A/R row holds open: its current balance; a row of an export with more aging buckets holds their open total
    (the export's exposure) when it carries no denial amount (a denied line's exposure is its denial amount once nothing
    is open: ema_reports.iter_ar); a credit holds nothing."""
    if str(a.get("balance_type") or "").strip().lower() == "credit":
        return 0
    bal, exp = a.get("balance"), a.get("exposure")
    if bal is None:
        return max(int(exp or 0), 0)
    if exp is not None and not a.get("denial") and int(exp) > int(bal or 0):
        return int(exp)
    return max(int(bal or 0), 0)


def ar_sides(fx: dict, since: str) -> dict:
    """What EMA's newest A/R holds for the item's services once the money was put on the patient: {'as_of': the A/R's day,
    or None when no A/R of the service's year is as of `since` or later (the A/R cannot tell what happened after), 'patient':
    the rows with a balance on the patient's own account, 'insurance': the rows of the service with a balance on a payer's
    claim}. A row of another service of the claim is not this one's."""
    f = fx["item"]
    keys = {(str(ln.get("svc") or "")[:10], str(ln.get("cpt") or "")) for ln in fx["ema"]["lines"]}
    keys |= {(str(s or "")[:10], str(c or "")) for s, c in _service_keys(f)}
    svc = str(f.get("service_date") or "")[:10] or min((k[0] for k in keys if k[0]), default="")
    snap = ((fx.get("ctx") or {}).get("ar_years") or {}).get(svc[:4]) or {}
    as_of = str(snap.get("as_of") or "")[:10]
    out: dict = {"as_of": None, "patient": [], "insurance": []}
    if not since or not as_of or as_of < since:
        return out
    out["as_of"] = as_of
    # (ema_ar keeps one snapshot of a service year: every row of the service is of that A/R's day)
    for a in fx.get("ar") or []:
        if (str(a.get("party") or "").lower().startswith("insur") and (str(a.get("svc") or "")[:10], str(a.get("cpt") or "")) in keys
                and _ar_cents(a) > 0):
            out["insurance"].append(a)
    out["patient"] = [a for a in fx.get("ar_patient") or [] if _ar_cents(a) > 0]
    return out


def _ar_row(a: dict, side: str) -> dict:
    """An A/R row as proof: the day of the A/R, the side, what it holds."""
    who = ("on the patient's own account" if side == "patient" else
           f"on the insurance side ({a.get('coverage') or 'coverage not named'}" + (f", claim status {a['status']}" if a.get("status") else "") + ")")
    return {"source": "ar", "kind": f"ar_{side}", "date": str(a.get("as_of") or "")[:10] or None,
            "text": f"EMA's A/R of {day(a.get('as_of'))} holds {usd(_ar_cents(a))} for {a.get('cpt') or 'the service'} on "
                    f"{day(a.get('svc'))} {who}"}


def patient_side_in_ema(fx: dict, res: dict, owed: int, put, held: list | tuple = (), medicaid: bool = False,
                        settled_only: bool = False, back: dict | None = None, goes_again: bool = False) -> tuple[dict | str | None, list[dict]]:
    """What EMA's reports say of a bill to the patient before it is put in Work now (the order above). `owed`: what the
    bill asks (the patient's share less what EMA shows the patient paid). `held`: work or a decision on file after the answer
    (guard A's exits for a person's write-off). `medicaid`: a Medicaid member's missing referral, fixed with the plan: only
    an insurance payment settles it here. `settled_only`: EMA's settled line of a patient-group denial (settled_in_ema): only
    what settles it is read. `back`: a second payer's share it paid and took back (_share_back_in_ema). `goes_again`: a visit its payer
    still takes again (answer_steps.exam_again): only an insurance payment and a person's write-off settle it. Returns (the state, or 'keep'
    for the bill as it stands because the owner or a person's exit holds, or None for the bill as it stands; the A/R rows its
    Work now carries as proof)."""
    tot = _ema_line_totals(fx)
    ctx = fx.get("ctx") or {}
    since = bill_since(fx)
    remit = _remit_days(fx)
    # the write-offs posted once the money was on the patient (an earlier answer's are that answer's, never this share's)
    # of a share its payer took back whatever its class: a contractual reason posted since closes the line as a write-off does
    wo = [z for z in (write_offs(fx) if not back else [z for z in fx["ema"]["reasons"] if (z.get("contr") or 0) + (z.get("nonc") or 0) > 0])
          if since and str(z.get("first") or "")[:10] >= since]
    one = bool(tot["n"]) and not tot["several"]
    closed = bool(tot["n"]) and tot["balance"] <= 0
    pat_adj = max(tot["pat_adj"], 0) if one else 0
    # with no posting of the line's adjustments on file, EMA's own summary of the line is all there is: undated, nobody named
    undated = max(tot["noncontractual"], 0) if one and not fx["ema"]["reasons"] else 0
    # what was written off the line once the money was on the patient, whoever did it (a cent-level rest is no write-off)
    taken = sum((z.get("contr") or 0) + (z.get("nonc") or 0) for z in wo) + undated + pat_adj
    # a write-off posted after the answer on a day no remittance was posted is a person's doing (settled.staff_writeoff),
    # unless EMA posted the same reason that day on many patients' lines (settled.bulk_days: nobody's decision on the item)
    batch = ctx.get("batch_days") or set()
    by_person = [z for z in wo if str(z["first"])[:10] > since and str(z["first"])[:10] not in remit
                 and (str(z["first"])[:10], z.get("grp"), z.get("code")) not in batch]
    # 1: an insurance payment after the denial left nothing open, with nothing written off beside it (a share written off
    # beside a payment is that write-off's, step 3). A Medicaid member is never billed: any payment that closes the line
    # settles it
    off: list = []          # (what EMA took off a share its payer took back, with nobody's decision: part of the proof)
    if back:
        got, off = _share_back_in_ema(fx, res, tot, back, wo, by_person, pat_adj, since, remit, put, held)
        if got:
            return got, []
    else:
        later = paid_after(fx, since)
        net = sum(int(p["cents"]) for p in later)
        if closed and net > 0 and (taken <= SLACK_CENTS or medicaid):
            return _settled_by_insurance(fx, res, tot, later, net, since, put), []
        if medicaid:
            return None, []
        if goes_again:
            if one and closed and owed > SLACK_CENTS and (by_person or pat_adj > 0 and not wo and not undated):
                return _share_written_off(fx, res, tot, wo, by_person, pat_adj, undated, min(owed, taken), since, remit, put, held), []
            return None, _taken_off(wo)
        # 3: the patient's share written off in EMA (2, the patient's payment, is the bill's own rule: `owed` leaves it out)
        if one and closed and owed > SLACK_CENTS and taken > SLACK_CENTS:
            got = _share_written_off(fx, res, tot, wo, by_person, pat_adj, undated, min(owed, taken), since, remit, put, held)
            return got, []
    ar = ar_sides(fx, since)
    rows = off + [_ar_row(a, "patient") for a in ar["patient"]] + [_ar_row(a, "insurance") for a in ar["insurance"]]
    on_patient = sum(_ar_cents(a) for a in ar["patient"])
    # 4: the balance on the patient's own account on EMA's newest A/R, none of it on a payer's claim: billed in EMA. What it
    # must hold is the bill, or, when payments alone (no write-off) brought the line below it since, what the line has open
    left = max(tot["balance"], 0) if one else 0
    need = min(max(owed, 0), left) if (0 < left and taken <= SLACK_CENTS) else max(owed, 0)
    if not settled_only and ar["patient"] and not ar["insurance"] and on_patient + SLACK_CENTS >= need:
        return _billed_in_ema(fx, res, ar, rows, min(max(owed, 0), on_patient) or on_patient, since, put), []
    # 5: EMA's line closed, a charge on it and EMA's Production report of a day after the answer (so the line shows what
    # happened since), and its newest A/R holds nothing for the service on either side: settled in EMA. Never a share its payer took
    # back while the payer can still be asked, or while EMA has not posted the takeback: nobody paid it
    if (ar["as_of"] and closed and tot["charges"] > 0 and str(ctx.get("prod_as_of") or "")[:10] >= since
            and not ar["patient"] and not ar["insurance"] and (not back or back["posted"] and not back["open"])):
        return _settled_in_ema_line(fx, res, tot, ar["as_of"], since, put), []
    # 6: money still on the insurance side (or the reports cannot tell): the bill stands, the A/R rows among its proof
    if ar["insurance"]:
        a = max(ar["insurance"], key=lambda r: (_ar_cents(r), str(r.get("as_of") or "")))
        res["ar_side"] = {"side": "insurance", "as_of": str(a.get("as_of") or "")[:10], "cents": sum(_ar_cents(r) for r in ar["insurance"]),
                          "coverage": a.get("coverage"), "status": a.get("status"), "patient_cents": on_patient}
    return None, rows


def _taken_off(wo: list[dict]) -> list[dict]:
    """The rows of what EMA took off a line with nobody's decision."""
    return [{"source": "production", "kind": "write_off", "date": str(z["first"])[:10],
             "text": f"EMA took {usd((z.get('contr') or 0) + (z.get('nonc') or 0))} off on {day(z['first'])} ("
                     f"{z['grp'] + '-' + z['code'] if z.get('grp') else z.get('code') or 'no reason given'}), with no person's decision on file: nobody paid it"}
            for z in wo]


def _share_back_in_ema(fx: dict, res: dict, tot: dict, back: dict, wo: list[dict], by_person: list[dict], pat_adj: int, since: str,
                       remit: set, put, held: list | tuple) -> tuple[dict | str | None, list]:
    """Step 0, for a share its second payer paid and took back (`back`: the cents it took, the whole share, the day EMA posted the takeback,
    whether the payer can still be asked): (the state or 'keep', [the rows of what EMA took off]). EMA's line shows nothing open there
    without anybody having paid: while EMA has not posted the takeback the payment still stands on it, and the posting of the takeback itself
    takes the share off (OA-23, nothing left to pay). Both read as settled in EMA until 2 Jan 2027, a surgery's share among them. What settles
    it is the patient's payment, or a write-off a person posted since (`by_person`, of `wo`); what EMA's posting took off is work while the
    payer can be asked, and afterwards money given up with nobody's decision."""
    from . import settled as G
    if not back["posted"] or not tot["n"] or tot["several"] or tot["balance"] > 0:
        return None, []
    if tot["pat_paid"] + SLACK_CENTS >= back["share"] > 0:
        res["appeal_block"] = "paid"
        text = (f"Paid by the patient: EMA shows {usd(tot['pat_paid'])} paid by them for this share, and nothing open on the line since it posted the "
                f"takeback on {day(back['posted'])}")
        return put("done", "patient_paid", text, [{"source": "production", "kind": "proof", "text": text}, G._reconcile(tot)]), []
    cents = lambda zs: sum((z.get("contr") or 0) + (z.get("nonc") or 0) for z in zs)      # noqa: E731
    if cents(by_person) + pat_adj + SLACK_CENTS >= back["cents"]:
        return _share_written_off(fx, res, tot, wo, by_person, pat_adj, 0, back["cents"], since, remit, put, held), []
    if wo and not back["open"]:
        return _share_written_off(fx, res, tot, wo, [], 0, 0, min(back["cents"], cents(wo)), since, remit, put, held), []
    return None, _taken_off(wo)


def _settled_by_insurance(fx: dict, res: dict, tot: dict, later: list[dict], net: int, since: str, put) -> dict:
    """Step 1: insurance money posted after the denial, and EMA's line has nothing open. The payments are the proof, with
    EMA's line reconciled to the cent; the words name the payer (another payer's money is "settled by another payer")."""
    from . import settled as G
    f = fx["item"]
    grp = f.get("payer_group")
    pos = [p for p in later if int(p["cents"]) > 0]
    first = min(pos, key=lambda p: (str(p.get("posted") or ""), p.get("check") or ""))
    other = any(not G.same_company(p.get("group") or _grp_kind(p.get("payer"))[0], grp) for p in pos if p.get("payer") or p.get("group"))
    who = " and ".join(sorted({p.get("payer") or "insurance" for p in pos}))
    lead = "Settled by another payer after the denial" if other else "Paid after the denial"
    text = (f"{lead}: EMA shows {usd(net)} paid by {who} from {day(first.get('posted'))}, after {whose(grp or 'the payer')} answer of "
            f"{day(since)}, and nothing open on the line: nothing to bill")
    rows = []
    for p in later:
        c = int(p["cents"])
        tail_ = f"check ending {p.get('check_tail') or '?'}" + ("" if p.get("in_835") else ", no 835")
        rows.append({"source": "production", "kind": "payment" if c > 0 else "takeback", "date": str(p.get("posted") or "")[:10] or None,
                     "text": (f"EMA posted {usd(c)} from {p.get('payer') or 'insurance'} on {day(p.get('posted'))} ({tail_})" if c > 0 else
                              f"EMA posted {usd(-c)} taken back by {p.get('payer') or 'insurance'} on {day(p.get('posted'))} ({tail_})")})
    rows.append(G._reconcile(tot))
    res["proof"] = {"rule": "insurance_paid_after_denial", "cents": 0, "date": first.get("posted"), "payer": first.get("payer"),
                    "check_tail": first.get("check_tail"), "source": "production", "text": text}
    res["appeal_block"] = "paid"
    return put("done", "insurance_paid_after_denial", text, rows)


def _share_written_off(fx: dict, res: dict, tot: dict, wo: list[dict], by_person: list[dict], pat_adj: int, undated: int, cents: int,
                       since: str, remit: set, put, held: list | tuple) -> dict | str:
    """Step 3: EMA's line closed with the patient's share taken off. Who and when as EMA's rows say: a write-off posted on a
    day no remittance was posted (or taken off the patient's balance) is a person's decision not to bill the patient, on the
    owner's report of staff write-offs, unless guard A's exits hold (the owner's switch, the owner's To do or Pursue, a bulk
    posting, work after it: 'keep'). One EMA's posting rule made the day it posted a remittance, or one EMA's summary shows
    with no posting on file (`undated`: no person's decision is on file either), is nobody's decision: done, and carried on
    the item (res['written_off']) so the money given up without a decision counts it (the owner's rule 2), unless the owner
    chose Pursue for its pattern ('keep')."""
    from . import settled as G
    f = fx["item"]
    grp = payer_words(f)
    batch = (fx.get("ctx") or {}).get("batch_days") or set()
    dated = sorted(wo, key=lambda z: (str(z.get("first") or ""), z.get("grp") or "", z.get("code") or ""))
    rows = []
    for z in dated:
        d = str(z.get("first") or "")[:10]
        what = f"{z['grp']}-{z['code']}" if z.get("grp") else (z.get("code") or "no reason given")
        where = ("the day a remittance was posted on this line" if d in remit else
                 "in a posting of the same reason on many patients' lines that day" if (d, z.get("grp"), z.get("code")) in batch else
                 "on a day no remittance was posted on this line")
        rows.append({"source": "production", "kind": "write_off", "date": d or None,
                     "text": f"Written off in EMA on {day(d)}: {usd((z.get('contr') or 0) + (z.get('nonc') or 0))} ({what}), {where}"})
    if undated > 0:
        rows.append({"source": "production", "kind": "write_off", "date": None,
                     "text": f"Written off in EMA: {usd(undated)} as a non-contractual adjustment (EMA's report on file does not date it "
                             "or say who posted it)"})
    if pat_adj > 0:
        rows.append({"source": "production", "kind": "write_off", "date": None,
                     "text": f"Taken off the patient's balance in EMA: {usd(pat_adj)} (EMA's report does not date it)"})
    rows.append(G._reconcile(tot))
    codes = ", ".join(sorted({f"{z['grp']}-{z['code']}" if z.get("grp") else str(z.get("code") or "an adjustment") for z in wo}
                             | ({"non-contractual"} if undated > 0 else set())
                             | ({"taken off the patient's balance"} if pat_adj > 0 else set())))
    if by_person or (pat_adj > 0 and not dated and not undated):
        when = max(str(z["first"])[:10] for z in by_person) if by_person else None
        if not G.switch_on(fx, "staff_writeoffs") or (when and _later_write_off_held(fx, when, held)):
            return "keep"
        res["appeal_block"] = "paid"
        text = (f"A person wrote the patient's share off in EMA on {day(when)} ({codes}, {usd(cents)}), on a day no remittance was "
                f"posted, after {whose(grp)} answer of {day(since)}, and the line closed: a person's decision not to bill the patient, on "
                "the owner's report of staff write-offs" if when else
                f"A person took the patient's {usd(cents)} off the patient's balance in EMA and the line closed: a person's decision "
                "not to bill the patient, on the owner's report of staff write-offs")
        return put("done", "patient_share_written_off", text, rows)
    on = max((str(z["first"])[:10] for z in dated if z.get("first")), default=None)
    if G._owner_pursues(fx, wo) or G._manual_since(fx, on or since):
        return "keep"           # the owner's Pursue for its pattern, or a person's To do since: their decision to work it
    _size(res, cents, "share_written_off")
    res["written_off"] = {"cents": int(cents), "on": on, "when": "at_posting", "kind": "patient_share"}
    res["appeal_block"] = "settled_in_ema"
    bulk = any((str(z.get("first") or "")[:10], z.get("grp"), z.get("code")) in batch for z in dated)
    when = ("" if not on else f" on {day(on)}, in a posting of the same reason on many patients' lines that day" if bulk else
            f" on {day(on)}, the day it posted a remittance on this line")
    who = "EMA's posting rule wrote" if on else "EMA shows"
    off = "off" if on else "written off, with no person's decision on file"
    text = (f"{who} the patient's {usd(cents)} {off}{when} ({codes}), after {whose(grp)} answer of {day(since)}: nobody decided it, so "
            "it is counted with the money given up without a decision, not worked here")
    return put("done", "share_written_off_in_ema", text, rows)


def _billed_in_ema(fx: dict, res: dict, ar: dict, rows: list[dict], worth: int, since: str, put, left_by: str | None = None) -> dict:
    """Step 4: EMA's newest A/R holds the balance on the patient's own account and none of it on a payer's claim: the
    patient was billed in EMA, whose statements collect it. Done, the A/R rows and their day as proof, worth what moved to
    the patient (`worth`: the bill, at most what the patient's account holds for the service). `left_by`: the first payer that left
    it on the patient, where the item is the second payer's refusal of it (second_payer.nothing_more)."""
    f = fx["item"]
    held = sum(_ar_cents(a) for a in ar["patient"])
    _size(res, max(int(worth), 0), "patient_share")
    res["appeal_block"] = "settled_in_ema"
    text = (f"Billed to the patient in EMA: EMA's A/R of {day(ar['as_of'])} holds {usd(held)} for this service on the patient's own "
            f"account and none on a payer's claim, after {whose(payer_words(f))} answer of {day(since)} put it on the "
            "patient; EMA's statements collect it, nothing to bill from here")
    if left_by:
        text = _fit(*(f"Billed to the patient in EMA: {left_by} left {usd(worth)} on the patient, {payer_words(f)} refused it as second payer on "
                      f"{day(since)}{said}, and EMA's A/R of {day(ar['as_of'])} holds {usd(held)} on the patient's own account and none on a "
                      "payer's claim: EMA's statements collect it" for said in (f" ({_carcs_text(fx)})", "")))
    res["proof"] = {"rule": "patient_billed_in_ema", "cents": 0, "date": ar["as_of"], "payer": None, "source": "ar", "text": text}
    return put("done", "patient_billed_in_ema", text, rows)


def _settled_in_ema_line(fx: dict, res: dict, tot: dict, as_of: str, since: str, put) -> dict:
    """Step 5: EMA's line has nothing open, and EMA's newest A/R, of a day after the answer, holds nothing for the service on
    the insurance side or the patient's: settled in EMA. Done, EMA's postings on the line, the line reconciled to the cent
    and the A/R's day as proof (EMA's claim status word never decides it)."""
    from . import settled as G
    rows = [{"source": "production", "kind": "payment", "date": str(p.get("posted") or "")[:10] or None,
             "text": f"EMA posted {usd(p['cents'])} from {p.get('payer') or 'insurance'} on {day(p.get('posted'))}"}
            for p in fx["ema"]["pays"] if int(p.get("cents") or 0)]
    rows += [{"source": "production", "kind": "adjustment", "date": str(z.get("first") or "")[:10] or None,
              "text": f"EMA took {usd((z.get('contr') or 0) + (z.get('nonc') or 0))} off on {day(z.get('first'))} "
                      f"({z['grp'] + '-' + z['code'] if z.get('grp') else z.get('code') or 'no reason given'})"}
             for z in fx["ema"]["reasons"] if (z.get("contr") or 0) + (z.get("nonc") or 0)]
    rows.append(G._reconcile(tot))
    rows.append({"source": "ar", "kind": "ar_none", "date": as_of,
                 "text": f"EMA's A/R of {day(as_of)} holds nothing for this service, on the insurance side or the patient's"})
    res["appeal_block"] = "settled_in_ema"
    text = (f"Settled in EMA: EMA's line has nothing open (charge {usd(tot['charges'])}, insurance {usd(tot['ins_paid'])}, the patient "
            f"{usd(tot['pat_paid'])}, taken off {usd(tot['contractual'] + tot['noncontractual'] + tot['pat_adj'])}) and its A/R of "
            f"{day(as_of)} holds nothing for it on either side, after {whose(payer_words(fx['item']))} answer of "
            f"{day(since)}: nothing to bill")
    res["proof"] = {"rule": "patient_settled_in_ema", "cents": 0, "date": as_of, "payer": None, "source": "production", "text": text}
    return put("done", "patient_settled_in_ema", text, rows)


def _later_write_off_held(fx: dict, when: str | None, held: list | tuple) -> bool:
    """Guard A's exits (settled.staff_writeoff) for EMA's reading of a later write-off as a person's: the owner's switch of
    staff write-offs off; a person's status set on or after it (the owner's To do); the owner's Pursue on the Write-off
    policy page for its pattern; a bulk posting that day (settled.bulk_days: nobody's decision on the item); work on file
    after it (the work reopened it). Any of them: the write-off decides nothing here (review B1, B2)."""
    from . import settled
    if not settled.switch_on(fx, "staff_writeoffs"):
        return True
    wday = str(when or "")[:10]
    if not wday:
        return True             # no day to weigh it by: never read as a person's
    if settled._manual_since(fx, wday):
        return True
    late = [z for z in fx["ema"]["reasons"] if str(z.get("first") or "")[:10] == wday and z.get("grp") not in ("", "PR", None)
            and (z.get("contr") or 0) + (z.get("nonc") or 0) > 0]
    if settled._owner_pursues(fx, late):
        return True
    batch = (fx.get("ctx") or {}).get("batch_days") or set()
    if any((z.get("first"), z.get("grp"), z.get("code")) in batch for z in late):
        return True
    return any(e.get("date") and e.get("dated_by") != "first_report" and not e.get("crossover") and str(e["date"])[:10] > wday
               for e in held)


def _cob_paid_by_patient(fx: dict, res: dict, put) -> dict | None:
    """A refusal that says another plan pays first (CO-22) of a service the same payer had priced and put wholly on the patient, an answer it
    took back since, where EMA shows that the patient paid it: the practice holds its whole price, so finding the other plan is no
    money to chase (two rows of the read of the whole list, 24 Dec 2026, a year after the visit). Done, with that answer and what EMA
    shows; a payment of the other plan would go back to the patient, and the words say so. One line set on file, or nothing is told."""
    rs = reversed_share(fx, cob=True)
    tot = _ema_line_totals(fx) if rs else None
    if not rs or not tot["n"] or tot["several"] or tot["facility"] or tot["pat_paid"] + 100 < rs["share"]:
        return None
    res["appeal_block"] = "paid"
    text = (f"Paid by the patient: the payer first allowed {usd(rs['allowed'])} and put all of it on the patient's {rs['words']}, and EMA shows "
            f"{usd(tot['pat_paid'])} paid by them. It took that answer back and says another plan pays first ({_carcs_text(fx)}): if one ever pays, "
            "that money is the patient's")
    return put("done", "payer_share_was_patients", text, [*rs["rows"], {"source": "production", "kind": "proof", "date": None,
                                                                       "text": f"EMA shows {usd(tot['pat_paid'])} paid by the patient"}])


def _reversed_share_state(fx: dict, res: dict, put, held: list | tuple = (), size_only: bool = False) -> dict | None:
    """P5's state (reversed_share), after guard A, the once rules and guard JLM have spoken. A Medicaid plan's member
    (payer_kind, or the plan the remittance names: medicaid_member) is never billed, nor the share read as the member's:
    today's rules decide.
    The mend of 3 Dec 2026 (the independent check and the real data, where all four bills it made stood under a CO
    denial): the patient owes the share only while an answer of the payer that stands puts it on the patient. When the
    payer's own answer that stands is a contractual denial (CO, PI: _standing_side 'practice'), the patient owes nothing
    under it: never a bill, never done on the patient's money (what the patient paid may be owed back: patient_paid_co).
    The work is the payer's (the claim processed again as its first answer did, or the appeal its reason asks for) and
    today's rules decide it, worth the share (res['size_cents'], size_by 'reversed_share_practice'), never the payer's
    rate: the patient's to pay once the payer's answer puts it back, owed back to the patient while the denial stands.
    Otherwise (the standing answer puts it on the patient, or nothing of the payer's own stands): done
    (payer_share_was_patients) when EMA shows nothing open and the patient's money covers the share, or EMA reads its
    write-off as posted after the payer's answer (a person's) and none of guard A's exits holds (_later_write_off_held;
    guard A's own staff write-off has already spoken). A bill to the patient only while the standing answer is the patient's, EMA holds one line
    set of the claim (never a bill on a guess), no insurance money is posted on it and more than $1 is left: bill_patient,
    sized at the share left, kept out of every appeal, its step putting the share back on the line first
    (res['reversed_share'] holds what the story's step names). Work or a decision on file after the answer (`held`) holds
    the item as today's rules for work in flight say, worth the share, never put back on Work now.
    The second check of the mend (3 Dec 2026): the standing side is read per service (V3); done whenever the patient's
    money covers the share, whatever EMA still shows open beyond it (the first answer's reduction EMA never posted: no
    one's to collect), never handed to rule 8 to bill the rest of the charge (V1); an insurer's money on the line decides
    before any bill and is never handed to rule 8 either: done when it and the patient's money cover the share, else a
    check of which payer paid (V2); a missing-referral denial of a member whose plan the remittance does not name goes to
    rule 8's coverage check before any bill (V4). `size_only` (a billing note read as paid): the share sizes the item and
    nothing more; the note's own state decides (V5)."""
    f = fx["item"]
    if f.get("payer_kind") == "medicaid" or medicaid_member(fx) == "yes":
        return None
    skip = tuple((res.get("recoded_part") or {}).get("codes") or ())
    rs = reversed_share(fx, skip=skip)
    if not rs:
        return None
    tot = _ema_line_totals(fx)
    one = bool(tot["n"]) and not tot["several"]
    pat = max(tot["pat_paid"], 0) + max(tot["pat_adj"], 0) if one else 0
    ins = max(tot["ins_paid"], 0) if one else 0
    side = _standing_side(fx, rs.get("keys"))
    if side == "practice":
        # what the work is worth is the share, whatever the patient paid: once the payer processes the claim again as its
        # first answer did, the share is the patient's (what the patient paid is kept, the rest billed); while the denial
        # stands, the patient owes nothing under it (what the patient paid may be owed back)
        _size(res, rs["share"], "reversed_share_practice")
        return None
    left = max(rs["share"] - pat, 0)
    if size_only:
        if left > 100 and not (one and not tot["facility"] and pat + ins + 100 >= rs["share"]):
            _size(res, left, "reversed_share")
        return None
    lead = (f"The payer's own first answer allowed {usd(rs['allowed'])} and put all of it on the patient's {rs['words']}; it "
            "reversed that answer when the claim came again. The payer owes nothing for this service")
    rows = list(rs["rows"])
    open_ = max(tot["balance"], 0)
    if tot["n"]:
        as_of = next((ln.get("as_of") for ln in fx["ema"]["lines"] if ln.get("as_of")), None)
        rows.append({"source": "production", "kind": "ema", "date": as_of,
                     "text": f"EMA shows {usd(tot['charges'])} charged, " + (f"{usd(tot['ins_paid'])} paid by insurance, " if tot["ins_paid"] else "")
                             + f"{usd(tot['pat_paid'])} paid by the patient, "
                             f"{usd(tot['contractual'] + tot['noncontractual'] + tot['pat_adj'])} taken off, {usd(open_)} open"})
    beyond = ("nothing open" if open_ <= 100 else
              f"EMA still shows {usd(open_)} open, which the patient does not owe (the payer's first answer took {usd(rs['co'])} off "
              "under its contract): take it off in EMA")
    if one and not tot["facility"] and pat + 100 >= rs["share"]:
        res["appeal_block"] = "paid"
        return put("done", "payer_share_was_patients", f"{lead}, and EMA shows the patient's share paid or taken off the patient's "
                   f"balance; {beyond}", rows)
    if one and not tot["facility"] and ins and pat + ins + 100 >= rs["share"]:
        # an insurer paid the share (the patient's other plan, or the payer itself on a check no 835 carries): the practice holds
        # what the first answer allowed, and no one owes more
        res["appeal_block"] = "paid"
        return put("done", "payer_share_was_patients", f"{lead}, and EMA shows the patient's share paid ({usd(ins)} by insurance, "
                   f"{usd(pat)} by the patient); {beyond}", rows)
    closed = one and not tot["facility"] and tot["balance"] <= 100
    o = fx.get("outcome") or {}
    when = o.get("written_off_on") or o.get("outcome_on")
    if closed and o.get("written_off_when") == "later" and not _later_write_off_held(fx, when, held):
        # a write-off posted after the day EMA posted the payer's answer is a person's doing (ema_checks' own reading), even
        # where guard A's staff write-off does not take it (a day a remittance was posted too): the share was taken off by a
        # person, unless one of guard A's exits holds (the owner's decision, a bulk posting, work after it)
        res["appeal_block"] = "paid"
        rows.append({"source": "production", "kind": "write_off", "date": when,
                     "text": f"Written off in EMA on {day(when)}, after the day EMA posted the payer's answer: a person's doing"
                             + (f" ({usd(o.get('written_off'))})" if o.get("written_off") else "")})
        return put("done", "payer_share_was_patients", f"{lead}, and a person took it off in EMA on {day(when)}, after the payer's "
                   "answer: nothing open", rows)
    if left <= 100:
        return None             # nothing left to bill (a surgery center's line: its own rules decide)
    _size(res, left, "reversed_share")
    if side != "patient" or not one:
        # no answer that stands puts it on the patient; or EMA holds no line set of the claim (what the patient paid cannot
        # be seen): never a bill on a guess
        return None
    if held:
        return None
    if ins:
        # an insurer's money is on the line and does not cover the share: which payer paid, and what its answer left on the
        # patient, decides before any bill (never handed to rule 8, which would bill the charge)
        res["appeal_block"] = "settled_in_ema"
        res["settled"] = {"kind": "reversed_share", "ins": ins, "pat": pat, "open": open_}
        return put("work_now", "settled_in_ema", f"{lead}; EMA shows {usd(ins)} from an insurer on the line, "
                   f"{usd(pat)} from the patient and {usd(open_)} open: find which payer paid and what its answer left on the patient "
                   f"before billing the patient any of the {usd(left)} share left", rows)
    if referral_member(fx) == "unclear":
        return None             # a missing referral, and the remittance does not name the member's plan: rule 8's coverage check first
    off = _posted_off(fx) if tot["n"] and tot["balance"] < left else None
    res["appeal_block"] = "patient_share"
    res["reversed_share"] = {"left": left, "share": rs["share"], "allowed": rs["allowed"], "co": rs["co"], "words": rs["words"],
                             "posted_off": off}
    tail = f" (EMA's posting rule wrote it off on {day(off['date'])}, {off['codes']}, with nobody's decision)" if off else ""
    return put("work_now", "bill_patient", f"{lead}: bill the patient {usd(left)}{tail}", rows)


# a second payer's denial that asks for the first payer's payment information (sweep fix 3, B): another plan pays first
# (CARC 22), information or an attachment the payer asked for is missing (226, 252), the primary's payment or EOB is
# missing (RARC MA04, N4, N479), documentation is missing (N706)
PRIMARY_INFO_CARCS = PAPER_CARCS | {"22"}
PRIMARY_INFO_RARCS = frozenset({"MA04", "N4", "N479", "N480", "N706"})
OTHER_ANSWER_RARCS = PRIMARY_INFO_RARCS - {"N706"}         # (of them, the ones that name the other insurer's payment or its EOB)
# the reasons that say only that something is missing, or that the remark says why (A1): with a remark that names a paper, the answer asks
# the practice for it, whatever group its dollars are under
ASKING_CARCS = PAPER_CARCS | {"16", "22", "A1"}
# "not covered", where its remark says that the other insurer's answer is missing: one plan paid such a visit in full once it had it (1 Jan 2027)
NOT_COVERED_CARC = "96"


# ... and those that ask for something whatever the remark: another insurer pays first (22), the patient has a question to answer (227), or the
# visit is taken for an injury another kind of insurance pays for, which only the patient can say (19 to 21)
PATIENT_ASKS = frozenset({"22", "227"}) | INJURY_CARCS
# the remarks that say the plan waits for the patient or the subscriber: a question it sent them (N179), their other insurance (N197), the form that
# shows whether the patient is an eligible dependent (N375). Beside one of them "not our member" and "not an eligible dependent" are no last word
PATIENT_ANSWER_RARCS = frozenset({"N179", "N197", "N375"})
NOT_A_MEMBER_CARCS = frozenset({"31", "32", "33"})


def only_asks(carcs: Any, remarks: Any) -> bool:
    """Whether an answer decides nothing about the service: every reason of it asks for something, by itself (PATIENT_ASKS), by a remark that
    names a paper (asks_for_paper) or by one that says the plan waits for the patient (PATIENT_ANSWER_RARCS). Such dollars are nobody's yet, though
    the insurer files them under the patient's group (PR)."""
    codes = {str(c).split("-")[-1].strip().upper() for c in carcs or [] if c}
    said = {str(r).strip().upper() for r in remarks or []}
    if bool(codes) and codes <= PATIENT_ASKS | ASKING_CARCS | NOT_A_MEMBER_CARCS and said & PATIENT_ANSWER_RARCS:
        return True
    if codes == {NOT_COVERED_CARC}:
        return bool(said & OTHER_ANSWER_RARCS)
    return bool(codes) and (codes <= PATIENT_ASKS or asks_for_paper(codes - PATIENT_ASKS, remarks))


def asks_only(x: dict) -> bool:
    """Whether a remittance's answer to a service (a row of fx["r835"]["rows"]) paid nothing and only asks for something (only_asks), whatever group
    its reasons are filed under. It decided nothing: the patient owes nothing by it, the practice has given nothing up, and no other insurer can go
    by it. So is a fault of the claim filed under the patient's group (PR-29, on_patient.claims_fault): the practice's to work, as under CO."""
    from .detect import IGNORE_CARCS
    if (x.get("paid") or 0) != 0:
        return False
    said = [(g, str(c)) for g, c, a in x.get("adj") or () if a] or [(g, str(c)) for g, c, a in x.get("cadj") or () if a]
    theirs, other = {c for g, c in said if g == "PR"}, {c for g, c in said if g != "PR" and c not in IGNORE_CARCS}
    return only_asks(theirs | other, [*(x.get("rmk") or ()), *(x.get("crmk") or ())]) or (not other and on_patient.claims_fault(theirs))


def put_on_patient(x: dict, of: str = "adj") -> list[tuple[str, int]]:
    """[(reason, cents)] of what a remittance's answer put on the patient: every amount under their group (PR), but none where the answer only asks
    for something (asks_only). `of`: "cadj" for what stands on the claim itself."""
    said = [(str(c), a) for g, c, a in x.get(of) or () if g == "PR" and a]
    return [] if said and asks_only(x) else said


def asks_for_paper(carcs: Any, remarks: Any) -> bool:
    """Whether an answer asks for a paper (another insurer's EOB, the record) and refuses the service for nothing else: never a service the
    payer left to the patient, even with its dollars under PR (29 Dec 2026: PR-A1 with N480, "the other insurer's EOB cannot be read", was
    read as a bill to the patient for the whole charge)."""
    from .answer_steps import DOCUMENT_RARCS
    codes = {str(c).split("-")[-1].strip().upper() for c in carcs or [] if c}
    return bool(codes) and codes <= ASKING_CARCS and bool({str(r).strip().upper() for r in remarks or []} & (DOCUMENT_RARCS | PRIMARY_INFO_RARCS))


def only_asked(conn: sqlite3.Connection) -> dict[str, tuple[str, int]]:
    """{line key: (reason, cents)} of every remittance line its payer paid nothing on and filed under the patient's group (PR) for reasons that only
    ask for something (only_asks), with no share of the patient's beside them and no refusal under another group: a refusal, as the same answer
    under CO is. A reason written on the claim itself, on no line, stands under the claim's key. Detection reads its lines one by one
    (Detector._line_carcs, _claims_reason); this is the same reading for the checks that go over the whole archive in SQL (the payers' records of
    later payments, the money account, the weekly self-audit)."""
    if not all(_table(conn, t) for t in ("claims", "lines", "adjustments")):
        return {}
    from .detect import COST_SHARE, IGNORE_CARCS
    asks = sorted(PATIENT_ASKS | ASKING_CARCS | NOT_A_MEMBER_CARCS | {NOT_COVERED_CARC} | on_patient.CLAIMS)
    said: dict[str, list] = {}
    remarks: dict[str, set] = {}
    conn.execute("DROP TABLE IF EXISTS temp.st_asks")
    try:
        conn.execute("CREATE TEMP TABLE st_asks (lk TEXT PRIMARY KEY, ck TEXT)")
        named = f"a.group_code = 'PR' AND COALESCE(a.amount_cents, 0) <> 0 AND a.reason_code IN ({','.join('?' * len(asks))})"
        conn.execute(f"""INSERT OR IGNORE INTO temp.st_asks SELECT l.line_key, l.claim_key FROM lines l WHERE COALESCE(l.paid_cents, 0) = 0
                         AND l.line_key IN (SELECT a.line_key FROM adjustments a WHERE {named})""", asks)
        conn.execute(f"""INSERT OR IGNORE INTO temp.st_asks SELECT c.claim_key, c.claim_key FROM claims c WHERE COALESCE(c.paid_cents, 0) = 0
                         AND c.claim_key IN (SELECT a.claim_key FROM adjustments a WHERE a.line_key IS NULL AND {named})""", asks)
        claim = dict(conn.execute("SELECT lk, ck FROM temp.st_asks").fetchall())
        for lk, g, rc, cents in conn.execute("""SELECT COALESCE(a.line_key, a.claim_key), a.group_code, a.reason_code, COALESCE(a.amount_cents, 0)
                                                FROM adjustments a WHERE COALESCE(a.line_key, a.claim_key) IN (SELECT lk FROM temp.st_asks)"""):
            said.setdefault(lk, []).append((g, str(rc or ""), int(cents)))
        if claim and _table(conn, "remarks"):
            for lk, ck, code in conn.execute("""SELECT line_key, claim_key, code FROM remarks WHERE line_key IN (SELECT lk FROM temp.st_asks)
                                                OR line_key IS NULL AND claim_key IN (SELECT ck FROM temp.st_asks)
                                                OR claim_key IN (SELECT lk FROM temp.st_asks)"""):
                remarks.setdefault(lk or ck, set()).add(code)
                if ck in claim:             # (a reason on the claim itself: what its lines remark explains it)
                    remarks.setdefault(ck, set()).add(code)
    finally:
        conn.execute("DROP TABLE IF EXISTS temp.st_asks")
    out = {}
    for lk, rows in said.items():
        under = {rc: cents for g, rc, cents in rows if g == "PR" and cents}
        if under and not set(under) & set(COST_SHARE) and not any(g in ("CO", "PI", "OA") and rc not in IGNORE_CARCS for g, rc, _c in rows) \
                and (on_patient.claims_fault(under) or only_asks(under, remarks.get(lk, set()) | remarks.get(claim[lk], set()))):
            top = max(sorted(under), key=under.get)
            out[lk] = (top, under[top])
    return out


def second_payer_share(fx: dict, skip: list | tuple = ()) -> dict | None:
    """A denial by a payer that answered this bill as second payer on its own 835 (claim status 2 or 20, or a corrected
    priority payer it named), where EMA's primary for the lines is another company that paid first, its payment known
    only from EMA (posted before the denial under a check no 835 carries: the archive's other_payer_paid_first reads the
    payments on 835s). What the second payer can owe is the share the first payer left: EMA's charges less the first
    payer's payments and the write-downs posted under its name before this answer, less what the patient paid (sweep fix 3,
    B). Only a denial that asks for the first payer's payment information (PRIMARY_INFO_CARCS, PRIMARY_INFO_RARCS): one for a
    reason of the second payer's own is worked as that reason says. None when the second payer has since paid or put the
    service on the patient (its later answer decides; a payment of its own EMA posted after the denial under a check no 835
    carries is that answer too, review B7 and the second check's V6), or a surgery center's line. `skip`: the codes part 1's P5 found billed again under another code
    and paid (res['recoded_part']): no longer owed here, so the share leaves out their EMA lines, payments, write-downs and
    patient money (review B8; 'skipped' names the ones left out). {'left', 'first', 'paid', 'written', 'rows', 'skipped'}."""
    f = fx["item"]
    if f.get("category") not in ("denial", "bundling") or f.get("signal") in OWN_RULES or f.get("signal") in EMA_ONLY:
        return None
    said = {str(c).strip().rsplit("-", 1)[-1].upper() for c in f"{f.get('carc') or ''},{f.get('rarc') or ''}".split(",") if str(c).strip()}
    if not said & (PRIMARY_INFO_CARCS | PRIMARY_INFO_RARCS):
        return None
    from .settled import same_company
    grp, mine = f.get("payer_group"), str(f.get("payment_date") or "")[:10]
    rows = fx["r835"]["rows"]
    ours = [x for x in rows if same_company(row_group(x)[0], grp)]
    second = [x for x in ours if x["status"] in ("2", "20") or str(x.get("corrected") or "").strip()]
    if not second or not mine:
        return None
    lines = fx["ema"]["lines"]
    if not lines or any(ln.get("facility") for ln in lines):
        return None
    prim = {str(ln.get("primary_payer") or "").strip() for ln in lines}
    if len(prim) != 1 or not next(iter(prim)):
        return None
    first = next(iter(prim))
    fgrp = _grp_kind(first)[0]
    if same_company(fgrp, grp):
        return None             # the denying payer is EMA's primary: its own rates size its denial
    if any((p["cents"] or 0) > 0 and not p.get("in_835") and (p.get("posted") or "") > mine and same_company(_grp_kind(p["payer"])[0], grp)
           for p in fx["ema"]["pays"]):
        # the second payer's own payment, posted in EMA under a check no 835 carries after its denial: its answer decides (a
        # payment posted before the denial is no later answer: the denial that came after it still asks for the first payer's)
        return None
    paid = [p for p in fx["ema"]["pays"] if (p["cents"] or 0) != 0 and (p["posted"] or "") < mine and same_company(_grp_kind(p["payer"])[0], fgrp)]
    if sum(p["cents"] for p in paid) <= 0 or any(p.get("in_835") for p in paid):
        return None
    skip = {str(c) for c in skip or () if c}
    keep = lambda r: str(r.get("cpt") or "") not in skip      # noqa: E731
    kept = [ln for ln in lines if keep(ln)]
    if not kept:
        return None             # every service was billed again under another code and paid: recoded_on_837 decides
    codes = {str(ln.get("cpt") or "") for ln in kept}
    # an answer of the second payer on a service part 1 found billed again under another code (its new code's payment) is
    # that recode's answer, not one on the services still owed here
    on_kept = lambda x: not skip or not x.get("line_key") or x["code"] in codes or x.get("ocode") in codes      # noqa: E731
    if any(((x["paid"] or 0) > 0 or any(a > 0 for _c, a in put_on_patient(x))) and (x["date"] or "") > mine and on_kept(x)
           for x in standing_rows(ours)):
        return None             # the second payer paid, or put the service on the patient, since: its answer decides
    written = sum((z["contr"] or 0) + (z["nonc"] or 0) for z in fx["ema"]["reasons"]
                  if keep(z) and same_company(_grp_kind(z["payer"])[0], fgrp) and (z["first"] or "") < mine)
    got = sum(p["cents"] for p in paid if keep(p))
    charges = sum(ln.get("charges") or 0 for ln in kept)
    pat_paid = sum(ln.get("pat_paid_joined") or 0 for ln in kept)
    left = max(0, charges - got - written - max(pat_paid, 0))
    skipped = sorted({str(ln.get("cpt") or "") for ln in lines} - codes)
    x = max(second, key=lambda x: (x["date"] or "", x.get("line_key") or ""))
    how = f"named {x['corrected']} as the payer that pays first" if str(x.get("corrected") or "").strip() else "processed it as second payer"
    p0 = min(paid, key=lambda p: (p["posted"] or "", p["check"]))
    out = [{"source": "835", "kind": "answer", "date": x["date"], "text": f"{row_words(x)} {how} on {day(x['date'])}"},
           {"source": "production", "kind": "payment", "date": p0["posted"],
            "text": f"EMA posted {usd(got)} from {first} on {day(p0['posted'])} (check ending {p0['check_tail'] or '?'}, no 835), "
                    f"{usd(written)} written down under its name, {usd(pat_paid)} paid by the patient: {usd(left)} left of the charge"
                    + (f" (leaving out {', '.join(skipped)}, billed again under another code and paid)" if skipped else "")}]
    return {"left": left, "first": first, "paid": got, "written": written, "rows": out, "skipped": skipped}


def _second_payer_share_state(fx: dict, res: dict, put, past_all: bool, held: list | tuple = (), size_only: bool = False) -> dict | None:
    """B's state (second_payer_share): nothing left of the share: done; else work now, sized at the share the first payer
    left, the next step the claim again with the first payer's EOB (a corrected claim). Work or a decision on file after the
    denial (`held`: the corrected claim sent, a call, a note) holds the item as today's rules for work in flight say, worth
    the share (res['size_cents']), never put back on Work now to send the claim again. Past every window the usual expiry
    decides. `size_only` (a billing note read as paid): the share sizes the item and the note's own state decides (V5)."""
    sp = second_payer_share(fx, (res.get("recoded_part") or {}).get("codes") or ())
    if not sp or past_all:
        return None
    if size_only:
        if sp["left"] > 100:
            _size(res, sp["left"], "second_payer_share")
        return None
    f = fx["item"]
    who = payer_words(f)
    if sp["left"] <= 100:
        res["appeal_block"] = "paid"
        return put("done", "second_payer_share_none", f"{sp['first']} paid first and the patient paid the rest: nothing is left of the "
                   f"share {who} could owe as second payer", sp["rows"])
    _size(res, sp["left"], "second_payer_share")
    if held:
        return None             # the claim was sent again (or other work is on file): it waits as work in flight, at the share
    res["appeal_block"] = "corrected"
    res["second_share"] = {"first": sp["first"], "paid": sp["paid"], "left": sp["left"]}
    return put("work_now", "second_payer_share", f"{sp['first']} paid first ({usd(sp['paid'])}, EMA only): {who} can owe only the share "
               f"{sp['first']} left, {usd(sp['left'])}. Send {who} the claim again with {sp['first']}'s EOB attached (it asked for the "
               "primary's payment information)", sp["rows"])


def _pending_action(fx: dict) -> str | None:
    """EMA's current claim action on the item's line when it shows work at the payer (an appeal, a corrected claim,
    records, a reprocessing request): the newest Production report's, else the newest A/R row's."""
    acts = [ln.get("action") for ln in fx["ema"]["lines"] if ln.get("action")]
    if not acts and fx["ar"]:
        newest = max(fx["ar"], key=lambda a: a.get("as_of") or "")
        acts = [newest.get("action")] if newest.get("action") else []
    return next((a for a in acts if action_kind(a) in PENDING_ACTIONS), None)


def answer_row(fx: dict) -> dict | None:
    """The item's own answer as a proof row: its 835 lines of the item's payment date (reasons, remarks, what was paid), or
    None when no 835 of that day is on file."""
    answer = str(fx["item"].get("payment_date") or "")[:10]
    own = [x for x in own_rows(fx) if str(x.get("date") or "")[:10] == answer and x["status"] != "22"] if answer else []
    if not own:
        return None
    said = sorted({f"{g}-{c}" for x in own for g, c, _a in x["adj"] if g != "PR" or c not in PATIENT_SHARE})
    rmk = sorted({str(c) for x in own for c in x.get("rmk") or [] if c})
    paid = sum(int(x.get("paid") or 0) for x in own)
    return {"source": "835", "kind": "answer", "date": answer,
            "text": f"answer of {day(answer)}: " + (", ".join(said) or "no reason given") + (f" {' '.join(rmk)}" if rmk else "")
                    + (f", {usd(paid)} paid" if paid > 0 else ", $0 paid")}


def corrected_denied_again(fx: dict) -> dict | None:
    """The item's own answer is the payer's answer to a claim the practice sent after the payer first denied the service,
    and it repeats that denial (the same reason, nothing paid): {'first', 'sent', 'freq', 'answer', 'codes', 'rows'}, else
    None. The 837s carry the send: to the payer's company, after its first answer, and the claim the item's answer answered
    (by its 835's received date, else before SEND_LEAD_DAYS ahead of the answer); nothing of the bill went after the answer.
    The work was done and the denial upheld (the judge's reads of 11 Dec 2026: a visit with modifier 24 denied as inside a
    procedure's global period, M144; a corrected claim six weeks later; the payer reversed its answer and denied it again
    the same way, and the item read "nobody has worked it" and offered to fix and resubmit). What is left is a person's
    decision, whether to dispute it, never the same claim again. Only a send that fixed the item's own line is that work:
    its line (date, code, modifiers, units) changed from the claim the payer first answered, or a corrected claim (7) that
    changed no line the 837s show (its fix is in what they do not compare, the diagnoses say); never a corrected claim that
    changed only another line, a claim sent again unchanged, or one whose first send is not on file to compare."""
    f = fx["item"]
    answer = str(f.get("payment_date") or "")[:10]
    carc = str(f.get("carc") or "")
    if not answer or not carc or int(f.get("paid_cents") or 0) > 0:
        return None
    from .detect import payer_company
    from .settled import SEND_LEAD_DAYS, same_company
    grp = f.get("payer_group")
    keys = set(_service_keys(f))
    mine = [x for x in fx["r835"]["rows"] if same_company(row_group(x)[0], grp) and x["status"] != "22" and x.get("date")
            and (x.get("svc"), x.get("code")) in keys]
    earlier = sorted(str(x["date"])[:10] for x in mine if str(x["date"])[:10] < answer and (x.get("paid") or 0) <= 0
                     and any(c == carc for _g, c, _a in x["adj"]))
    now = [x for x in mine if str(x["date"])[:10] == answer and (x.get("paid") or 0) <= 0 and any(c == carc for _g, c, _a in x["adj"])]
    if not earlier or not now:
        return None
    first = earlier[0]
    company = payer_company(grp)
    sends = [s for s in fx.get("s837") or [] if s.get("freq") != "8"]
    if not company or any(s["date"] > answer for s in sends):
        return None             # a claim of the bill went after the answer: its own rules follow it
    recv = answered_received(fx, answer)
    upto = recv or _add(answer, -SEND_LEAD_DAYS) or answer
    ours = [s for s in sends if _837_payer(s)[1] == company and first < s["date"] <= upto]
    if not ours:
        return None
    sent = max(ours, key=lambda s: s["date"])
    # the work is a claim that fixed the item's own line (the review of 11 Dec 2026, M1): its line changed from the claim the
    # payer first answered, or a corrected claim (7) changed no line the 837s show (its fix is in what they do not compare:
    # the diagnoses, a note). A corrected claim that changed only another line of the claim, or a claim sent again unchanged,
    # never fixed this one, and neither can be told without the claim the payer first answered on file
    frecv = answered_received(fx, first)
    ffloor = _add(first, -SEND_LEAD_DAYS) or first
    before = [s for s in sends if _837_payer(s)[1] == company and s.get("lines") and (s["date"] <= frecv if frecv else s["date"] < ffloor)]
    if not before or not sent.get("lines"):
        return None
    was = max(before, key=lambda s: s["date"])
    days = {(str(d or "")[:10], c) for d, c in keys}

    def part(s: dict, own: bool) -> list:
        return sorted(ln for ln in s["lines"] if ((ln[0], ln[1]) in days) == own)
    if part(was, True) == part(sent, True) and (sent.get("freq") != "7" or part(was, False) != part(sent, False)):
        return None
    codes = sorted({f"{g}-{c}" for x in now for g, c, _a in x["adj"] if g != "PR" or c not in PATIENT_SHARE}
                   | {str(r) for x in now for r in x.get("rmk") or [] if r})
    what = "corrected claim" if sent.get("freq") == "7" else "claim sent again"
    rows = [{"source": "835", "kind": "answer", "date": first, "text": f"answer of {day(first)}: the first denial of the service ({grp}, {carc})"},
            {"source": "837", "kind": "sends", "date": sent["date"], "text": f"the {what} of {day(sent['date'])} (837 claim file to {grp})"}]
    own = answer_row(fx)
    if own:
        rows.append(own)
    return {"first": first, "sent": sent["date"], "freq": sent.get("freq") or "", "answer": answer, "codes": codes, "rows": rows,
            "what": what}


def reprocess_answered(fx: dict, work: list[dict], pending: str | None, lastw: str | None) -> dict | None:
    """EMA's claim action asks the payer to reprocess or adjust the claim ('Adjustment Request', 'Claim Reprocessing'),
    with no date of its own (already on the first report that showed it), and the payer's reprocessing is the item's own
    answer: {'basis', 'rows', 'work', 'owed_back'}, else None. The answer's 835 says the payer received the claim again
    after an earlier answer of the service (its received date is after that answer), and the action's own follow-up date
    in EMA (the A/R row that carries it) passed before the item's last window closed, with nothing since: no later answer,
    no claim of the bill sent after the answer (the judge's reads of 11 Dec 2026: Medicare paid a service twice, reprocessed
    both claims on request and denied them for documentation, B12; the request's follow-up date came and went months before
    the redetermination window closed, and the item said to call Medicare a year on). The request was answered, and the
    answer's windows closed: lost to the deadline. A request whose follow-up date is still ahead, or came after every window
    closed, an appeal, records or a corrected claim keep their rules. 'owed_back': another payer's payment of the service
    as second payer that still stands while the payer's own payments were taken back (a supplement's share of a payment
    that no longer stands), for the owner's refund decision."""
    f = fx["item"]
    answer = str(f.get("payment_date") or "")[:10]
    if action_kind(pending) != "reprocess" or not lastw or not answer or int(f.get("paid_cents") or 0) > 0:
        return None
    if not work or not all(e.get("source") in ("production", "ar") and e.get("dated_by") == "first_report" and e["kind"] == "reprocess"
                           for e in work):
        return None
    from .settled import same_company
    grp = f.get("payer_group")
    keys = set(_service_keys(f))
    mine = [x for x in fx["r835"]["rows"] if same_company(row_group(x)[0], grp) and (x.get("svc"), x.get("code")) in keys]
    recv = answer_receipt(fx, answer)[0]
    earlier = [x for x in mine if x["status"] != "22" and recv and str(x.get("date") or "")[:10] < recv]
    if not recv or not earlier:
        return None             # the item's answer is no reprocessing: no earlier answer before the claim it answered came
    follow = sorted({str(a.get("follow_up") or "")[:10] for a in fx["ar"] if action_kind(a.get("action")) == "reprocess"
                     and a.get("follow_up") and str(a["follow_up"])[:10] < lastw})
    if not follow:
        return None
    codes = sorted({f"{g}-{c}" for x in mine if str(x.get("date") or "")[:10] == answer and x["status"] != "22"
                    for g, c, _a in x["adj"] if g != "PR" or c not in PATIENT_SHARE})
    # nothing since: no answer of the claim on a remittance, no insurance money posted on the line from any payer, no other
    # reason EMA posted from a remittance, and no claim of the bill sent. A takeback of the payments the reprocessing took
    # back, posted in EMA after it (the recoupment's offsets), is no new answer
    later = _payer_answers_after(fx, answer)
    if any(a["source"] == "835" for a in later) or any(a.get("codes") and not set(a["codes"]) <= set(codes) for a in later):
        return None
    if any((p.get("cents") or 0) > 0 and str(p.get("posted") or "")[:10] > answer for p in fx["ema"]["pays"]):
        return None
    if any(s["date"] > answer for s in fx.get("s837") or [] if s.get("freq") != "8"):
        return None
    first = min(earlier, key=lambda x: str(x.get("date") or ""))
    said = ", ".join(codes) or "paid nothing"
    end = (f"Its follow-up date of {day(follow[-1])} passed with a window still open and no appeal on file; the last window closed on "
           f"{day(lastw)}: lost to the deadline")
    basis = _fit(f"EMA's '{pending}' was most likely answered: {grp or 'the payer'} received the claim again on {day(recv)}, after its "
                 f"answer of {day(first.get('date'))}, and answered on {day(answer)} ({said}). {end}",
                 f"EMA's '{pending}' was most likely answered: the payer received the claim again on {day(recv)} and answered on "
                 f"{day(answer)} ({said}). {end}",
                 f"'{pending}' answered by the reprocessing of {day(answer)} ({said}). {end}")
    rows = [x for x in [answer_row(fx)] if x] + [{"source": "ar", "kind": "follow_up", "date": follow[-1],
                                                  "text": f"EMA follow-up date of {day(follow[-1])} on the claim action '{pending}'"}]
    rows += sorted(work, key=lambda e: str(e.get("date") or ""))
    taken = [x for x in mine if (x.get("paid") or 0) > 0 and x["status"] != "22" and x.get("reversed_by")]
    second = [x for x in fx["r835"]["rows"] if not same_company(row_group(x)[0], grp) and x["status"] in SECOND_STATUS
              and not x.get("reversed_by") and (x.get("paid") or 0) > 0 and (x.get("svc"), x.get("code")) in keys]
    owed = None
    if taken and second:
        x = max(second, key=lambda x: str(x.get("date") or ""))
        owed = {"payer": row_group(x)[0], "cents": int(x["paid"]), "date": str(x.get("date") or "")[:10]}
        rows.append({"source": "835", "kind": "owed_back", "date": owed["date"],
                     "text": f"{row_words(x)} paid {usd(owed['cents'])} on {day(owed['date'])} as second payer on this service; "
                             f"{payer_words(f)}'s own payment was taken back since"})
    return {"basis": basis, "rows": rows, "work": max(work, key=lambda e: str(e.get("date") or "")), "owed_back": owed}


def correction_lost(fx: dict, work: list[dict], lastw: str | None, lastw_basis: str | None, today: str) -> dict | None:
    """P1 (the sweep of 2 Dec 2026): the item's only work is EMA's claim action for a corrected claim, already on the first
    report that showed it (its own date unknown), and every window has closed. The 837s say whether a corrected claim
    reached the payer after its answer: none went (no send of the bill to the payer's company after that answer), or the
    payer answered the newest one. Either way the action is no claim still at the payer, and the money was lost to the
    deadline. Only while the 837 feed on file runs from before the answer to the last window (a claim sent on paper or
    through a portal leaves no 837, and a feed that ends early cannot show that none went), and only with no answer from
    the payer, no new send and no person's To do since the report that first showed the action: worked once is never done.
    An appeal, records or a reprocessing request filed in time waits for its answer: never decided here.
    The mend of 3 Dec 2026 (the independent check): "after its answer" is after the claim the answer answered, the one the
    payer had received by the answer's received date (the 835's): an ERA reaches the practice a day or three before the
    payment date it carries (settled.SEND_LEAD_DAYS), so a corrected claim can go out on that date or before it. With no
    received date on file, a send from SEND_LEAD_DAYS before the answer on may be one. The answer that answered the earlier
    claim is no answer to it: an answer of the send is one of a claim the payer received on or after it (a duplicate
    rejection may come before the item's own answer), or, with no received date, one dated after the item's own answer
    too. And "none went" needs the bill's own claim to the payer among the 837s on file: a bill sent on paper or through a
    portal shows nothing.
    Returns {'basis', 'rows', 'work'} or None."""
    f = fx["item"]
    answer = str(f.get("payment_date") or "")[:10]
    if not answer or not lastw or today <= lastw or not work:
        return None
    if not all(e.get("source") in ("production", "ar") and e.get("dated_by") == "first_report" and e["kind"] in ("corrected", "resubmitted")
               for e in work):
        return None
    if action_kind(_pending_action(fx)) != "corrected":
        return None
    lo, hi = fx["ctx"].get("span_837") or (None, None)
    if not lo or not hi or lo > answer or hi < lastw:
        return None
    anchor = max(str(e.get("date") or "")[:10] for e in work) or answer
    if _payer_answers_after(fx, anchor, exact=False):
        return None             # the payer answered since the report that first showed the action: that answer is worked
    if any(e["kind"] == "manual" and e.get("to") == "open" and _pday(e.get("at")) >= anchor for e in fx["rw"]["events"]):
        return None             # a person set it To do since: their decision
    from .detect import payer_company
    mine = payer_company(f.get("payer_group"))
    sends = fx.get("s837") or []
    # the claim the item's answer answered: the one the payer had received by the answer's received date
    recv = answered_received(fx, answer)
    # the payer ids the payer is known by, from the claim it received (_known_ids: never a bill to the patient's other
    # plan, [4] of 5 Dec 2026); with no received date on file, those of the sends of the claim id up to the answer
    known = _known_ids(fx, answer_receipt(fx, answer)[0], recv, mine, voids=True)
    answered = known if known is not None else {s["payer_id"] for s in _files_to_it(fx, mine) if s["date"] <= answer}
    # every send of the bill to the payer, whatever services it carried (a corrected claim may bill the service under
    # another code): a void is no claim
    ours = sorted((s for s in sends if s.get("freq") != "8" and ((s.get("payer_id") in answered)
                                                                  or (bool(mine) and _837_payer(s)[1] == mine))), key=lambda s: s["date"])
    grp = payer_words(f)
    from .settled import SEND_LEAD_DAYS, same_company
    floor = _add(answer, -SEND_LEAD_DAYS) or answer
    later = [s for s in ours if (s["date"] > recv if recv else s["date"] >= floor)]
    if not later and not ours:
        return None             # the bill's own claim is not among the 837s on file: a corrected claim would not be either
    rows: list[dict] = []
    if later:
        newest = later[-1]
        recv_of = {x.get("claim_key"): str(x.get("received") or "")[:10] for x in fx["r835"]["rows"] if x.get("claim_key")}
        freq_of = {x.get("claim_key"): str(x.get("freq") or "").strip() for x in fx["r835"]["rows"] if x.get("claim_key")}
        # [5] of the independent check of 5 Dec 2026: the day-after quirk on the answer side (answered_received). The payer
        # may give the day before the file's date as the day it received the corrected claim: read so only when that day is
        # after the claim the item's answer answered (after the answer itself, with no received date on file), no other send
        # to the payer since that claim is dated on or before it, and the answer's frequency (CLP09) fits the newest send's
        eve = _add(newest["date"], -1)
        eve_ok = bool(eve) and (eve > recv if recv else eve > answer) and not any(s["date"] <= eve for s in later)

        def fits_newest(freq: str) -> bool:
            if not freq:
                return True
            if newest.get("freq") == "7":
                return freq == "7" or submission_no(newest.get("claim_id")) > submission_no(f.get("patient_control_number"))
            return freq != "7"

        def answers_it(day_: Any, received: Any, freq: Any = "") -> bool:
            # an answer of that claim: of a claim the payer received on or after the send (its 835's received date), whenever
            # it came (a duplicate rejection may come before the item's own answer), or the day before it ([5]); with no
            # received date, only one dated after the item's own answer too (that answer, and any before it, may be the
            # earlier claim's)
            r = str(received or "")[:10]
            if not r:
                return str(day_ or "")[:10] > answer
            return r >= newest["date"] or (eve_ok and r == eve and fits_newest(str(freq or "").strip()))
        got = [a for a in _payer_answers_after(fx, newest["date"])
               if (answers_it(a.get("date"), recv_of.get(a.get("claim_key")), freq_of.get(a.get("claim_key")))
                   if a.get("source") == "835" else answers_it(a.get("date"), None))]
        if not got:
            # the corrected claim may bill the service under another code: the payer's answer of the bill's other lines
            # of the same date after it answers that claim
            got = [{"date": x["date"], "source": "835", "paid": x.get("paid") or 0, "status": x.get("status"),
                    "codes": [f"{g}-{c}" for g, c, _a in x["adj"] if g != "PR" or c not in PATIENT_SHARE]}
                   for x in sorted(fx["r835"].get("day_rows") or [], key=lambda x: (x.get("date") or "", x.get("line_key") or ""))
                   if (x.get("date") or "") > newest["date"] and same_company(row_group(x)[0], f.get("payer_group"))
                   and answers_it(x.get("date"), x.get("received"), x.get("freq"))]
        if not got:
            return None         # a corrected claim the payer has not answered may still be at the payer
        a = got[0]
        how = f"the payer answered the newest one, sent on {day(newest['date'])}, on {day(a['date'])}"
        what = answer_did(a)
        sent = f"837 claim files of this bill to {grp}: sent on " + ", ".join(day(s["date"]) for s in ours[-6:])
        rows.append({"source": "837", "kind": "sends", "date": newest["date"], "text": sent})
        rows.append({"source": a["source"], "kind": "answer", "date": a["date"], "text": f"answer of {day(a['date'])}: {what}"})
        lead = f"The payer answered the corrected claim: EMA's claim action says one was sent, and {how}"
    else:
        sent = f"837 claim files of this bill to {grp}: sent on " + ", ".join(day(s["date"]) for s in ours[-6:])
        if recv and recv > answer:
            # the payer answered the claim the day it received it, and that claim's file is dated the day after
            # (answered_received): the proof names that file, never "none after the answer" beside a send dated after it
            sent += (f"; none after the one dated {day(recv)}, the claim the payer answered on {day(answer)} (its file is "
                     f"dated the day after the payer received it)")
            lead = (f"No corrected claim reached the payer: EMA's claim action says one was sent, but no 837 of the bill went to "
                    f"{grp} after the claim the payer answered on {day(answer)} (its file is dated {day(recv)}, the day after "
                    f"the payer received it)")
        else:
            sent += f"; none after the answer of {day(answer)}"
            lead = (f"No corrected claim reached the payer: EMA's claim action says one was sent, but no 837 of the bill went to "
                    f"{grp} after its answer of {day(answer)}")
        rows.append({"source": "837", "kind": "sends", "date": ours[-1]["date"],
                     "text": sent + f" (the 837s on file run from {day(lo)} to {day(hi)})"})
    own = answer_row(fx)
    if own:
        rows.insert(0, own)
    rows += sorted(work, key=lambda e: str(e.get("date") or ""))
    rows.append(_window_row(lastw, lastw_basis))
    return {"basis": f"{lead}, and every window closed on {day(lastw)}: lost to the deadline", "rows": rows,
            "work": max(work, key=lambda e: str(e.get("date") or ""))}


# words a period follows without ending the sentence ("ch. 12 sec. 40.2", "e.g. a modifier")
_ABBREV = frozenset({"ch", "sec", "secs", "no", "nos", "vs", "e.g", "i.e", "approx", "p", "pp", "para", "art", "fig", "inc", "co", "corp",
                     "st", "dr", "mr", "mrs", "ms", "jr", "sr", "cf", "al", "dept", "vol", "rev", "ref", "u.s"})


def unstopped(text: str) -> str:
    """A sentence as the end of another one: its last full stop off, also where it stands inside a closing bracket ("... check it with
    them.)": five steps ended ".)." once that remark was added to them, 29 Dec 2026)."""
    text = str(text or "").strip().rstrip(".")
    return text[:-2] + ")" if text.endswith(".)") else text


def sentence_end(text: str, semicolon: bool = True) -> int | None:
    """Where a text's first sentence ends: the index of its '.' (or its first ';' when semicolon), or None when it is one
    sentence. A period after an abbreviation (ch. 12, sec. 40.2, e.g.) or before a lower-case word or a number ends nothing."""
    for m in re.finditer(r"(?<=[a-z0-9)])([.;]) ", text):
        if m.group(1) == ";":
            if semicolon:
                return m.start()
            continue
        w = re.search(r"([A-Za-z.]+)$", text[:m.start()])
        if w and w.group(1).lower().strip(".") in _ABBREV:
            continue
        nxt = text[m.end():m.end() + 1]
        if nxt and not (nxt.isupper() or nxt in "(\"'"):
            continue
        return m.start()
    return None


def _short_label(basis: Any, n: int = 120) -> str:
    """A window's basis cut to its first clause, for sentences that name it."""
    b = str(basis or "").strip()
    cut = sentence_end(b)
    b = b[:cut] if cut is not None else b.rstrip(".")
    return b if len(b) <= n else b[:n].rsplit(" ", 1)[0] + "..."


def _policy_words(key: str) -> str:
    """An owner's write-off policy key in words: 'group|||reason' is the payer's reason on every code, 'group|code|mod|reason'
    one code (and modifier)."""
    parts = (str(key or "").split("|") + ["", "", "", ""])[:4]
    grp, code, mod, reason = parts
    who = whose(grp)
    what = f"{reason} denials" if reason else "write-offs"
    return f"{who} {what} " + (f"of {code}{('-' + mod) if mod else ''}" if code else "on every code")


def _keep_persons(conn: sqlite3.Connection) -> bool:
    """For a run of many items (states_of) in a store with no index on the lines' dates of service (the serverless image): each
    claim by the core of its patient's member id, so that _same_patient_rows reads the patient's own claims, where it read every
    line of the store for each item (107 seconds of the 300 a run has there, 22 Dec 2026). The caller drops the table (PERSONS)
    when it is done. False, and nothing kept, where the store has the index or holds no member ids."""
    if "patient_id" not in _cols(conn, "claims") or not _table(conn, "lines") or _indexed(conn, "lines", "service_date"):
        return False
    from .codes import register_member_core
    register_member_core(conn)
    _drop(conn, PERSONS)
    conn.execute(f"CREATE TEMP TABLE {PERSONS} (core TEXT, claim INTEGER, PRIMARY KEY (core, claim)) WITHOUT ROWID")
    conn.execute(f"""INSERT INTO temp.{PERSONS} SELECT rw_member_core(patient_id), rowid FROM claims
                     WHERE rw_member_core(patient_id) IS NOT NULL""")
    return True


def _same_patient_rows(conn: sqlite3.Connection, claim_key: Any, sql: str, params: tuple) -> list[tuple]:
    """The rows `sql` gives for the patient of the 835 claim `claim_key`, by detection's own rule for "this patient"
    (detect.patient_keys: the member id by its core, codes.member_core, so one written with the payer's plan prefix and one
    without are one id; and the last and first name, so a family on one subscriber id is not one patient). `sql` takes the
    member id's core as its last parameter (compared as rw_member_core(c.patient_id) = ?, which narrows the rows first) and
    ends its columns with c.patient_id, c.patient_last, c.patient_first, which are checked and left off; it names the claims `c`
    and the lines `l` and ends with its conditions (_keep_persons' claims are one more). [] when the claim names no patient a key
    can be made of (no member id, one too short to tell people apart, or no name)."""
    from .codes import member_core, register_member_core
    from .detect import patient_keys
    if not claim_key or not {"patient_id", "patient_last", "patient_first"} <= _cols(conn, "claims"):
        return []
    me = conn.execute("SELECT patient_id, patient_last, patient_first FROM claims WHERE claim_key = ?", (claim_key,)).fetchone()
    key = patient_keys(*me)[0] if me else None
    if not key:
        return []
    register_member_core(conn)
    params += (member_core(me[0]),)
    if conn.execute("SELECT 1 FROM sqlite_temp_master WHERE name = ?", (PERSONS,)).fetchone():
        # (in the order of a read of every line, so the answer is the same to the row)
        sql, params = sql + f" AND c.rowid IN (SELECT claim FROM temp.{PERSONS} WHERE core = ?) ORDER BY l.rowid", params + params[-1:]
    return [r[:-3] for r in conn.execute(sql, params) if patient_keys(*r[-3:])[0] == key]


def same_day_lines(conn: sqlite3.Connection, f: dict) -> list[dict]:
    """The other procedures of the item's patient on its date of service, as the 835s answered them (the item's bill, and
    the patient's other claims that day, the same person as detection tells one (_same_patient_rows: the member record by
    its core, and the name); standing answers, the best allowed amount of each code): what a multiple-procedure reduction
    ranks the item's code against. The member record is only matched, never shown."""
    svc, code = f.get("service_date"), f.get("procedure_code")
    if not svc or not _table(conn, "claims") or not _table(conn, "lines"):
        return []
    lcols, ccols = _cols(conn, "lines"), _cols(conn, "claims")
    allowed = "l.allowed_cents" if "allowed_cents" in lcols else "NULL"
    rows = []
    b = bill_of(f.get("patient_control_number"))
    if b:
        rows += conn.execute(
            f"""SELECT c.patient_control_number, c.claim_status_code, l.procedure_code, {allowed}, l.paid_cents, l.charge_cents, 1
                FROM claims c JOIN transactions t ON t.transaction_key = c.transaction_key JOIN lines l ON l.claim_key = c.claim_key
                WHERE c.patient_control_number >= ? AND c.patient_control_number < ? AND COALESCE(l.service_date, c.statement_from) = ?
                  AND COALESCE(t.superseded, 0) = 0""", (b, b + "~", svc)).fetchall()
    if "patient_id" in ccols and f.get("claim_key") and "service_date" in lcols:
        rows += _same_patient_rows(
            conn, f["claim_key"],
            f"""SELECT c.patient_control_number, c.claim_status_code, l.procedure_code, {allowed}, l.paid_cents, l.charge_cents, 0,
                       c.patient_id, c.patient_last, c.patient_first
                FROM lines l JOIN claims c ON c.claim_key = l.claim_key JOIN transactions t ON t.transaction_key = c.transaction_key
                WHERE l.service_date = ? AND COALESCE(t.superseded, 0) = 0 AND rw_member_core(c.patient_id) = ?""", (svc,))
    best: dict[str, dict] = {}
    for pcn, st_, cd, al, paid, chg, same_bill in rows:
        if (same_bill and bill_of(pcn) != b) or str(st_) == "22" or not cd or cd == code:
            continue
        cur = best.get(cd)
        if cur is None or (al or 0) > (cur["allowed"] or 0):
            best[cd] = {"code": cd, "allowed": al, "paid": paid, "charge": chg}
    return sorted(best.values(), key=lambda d: -(d["allowed"] or 0))


def units_short(f: dict) -> dict | None:
    """A line of several units paid short (detect._settle_several_units): the units billed, the whole units allowed (None where the
    amount is no whole number of them at the price), the payer's price a unit, whether the line's charge caps what is due, what is still
    due where another payment covered part of the difference (else None), and the most units of the code it has paid on one line on file
    where that is fewer than billed; `held`: the units the payer's system held on the one line, where its amount is that many (9.99:
    plan_price.units_held). None for every other item: those speak of one unit."""
    ev = _ev(f)
    billed, price, paid, most = (ev.get(k) for k in ("units_billed", "unit_price_cents", "units_allowed", "most_units_paid"))
    if f.get("signal") != "UNDERPAID_VS_OWN_RATE" or not isinstance(billed, int) or not isinstance(price, int):
        return None
    due, left = f.get("expected_cents") or 0, f.get("shortfall_cents") or 0
    limit = ev.get("unit_limit")
    if isinstance(limit, int) and 0 < limit < billed:
        # the payer allows at most that many units of the code in a day (plan_price.unit_limit): nothing past them is asked for
        return {"billed": billed, "allowed": paid if isinstance(paid, int) else None, "price": price, "capped": limit * price > due,
                "rest": None, "most": None, "limit": limit, "held": None}
    return {"billed": billed, "allowed": paid if isinstance(paid, int) else None, "price": price, "capped": billed * price > due,
            "rest": left if 0 < left < due - (f.get("allowed_cents") or due) else None,
            "most": most if isinstance(most, int) and most < billed else None, "held": ev.get("units_priced")}


def whose_price(f: dict) -> str:
    """Whose price a short payment is held to, before the amount: 'its plan's own' where the plan pays a price of its own
    (plan_price.lower), else 'its usual', the payer's. One is never called the other (25 Dec 2026)."""
    return "its plan's own" if isinstance(_ev(f).get("plan_price_cents"), int) else "its usual"


def units_ask(f: dict) -> str | None:
    """What to ask the payer for on such a line: 'pay the 2 units of 17003 it left out, at its usual $5.00 a unit ($10.00)'. A line
    wholly on the patient asks to allow them: who pays them is the new answer's to say. Where another payment covered part of the
    difference, the money still due: it is no longer the price of the units first left out."""
    u, code = units_short(f), f.get("procedure_code")
    if not u:
        return None
    at, cap = f"at {whose_price(f)} {usd(u['price'])} a unit", ", up to the line's charge" if u["capped"] else ""
    verb = "allow" if _ev(f).get("to_patient") else "pay"
    if u["rest"]:
        return f"{verb} the {usd(u['rest'])} still due on the {u['billed']} units of {code} billed, {at}{cap}"
    if u["held"]:
        return f"reprocess the line for all {u['billed']} units of {code}, not {u['held']}, {at} ({usd(f.get('shortfall_cents'))} more{cap})"
    if u["allowed"] is None and u.get("limit"):
        return f"reprocess {u['limit']} units of {code}, the most it allows in a day, {at} ({usd(f.get('expected_cents'))}{cap})"
    if u["allowed"] is None:
        return f"reprocess all {u['billed']} units of {code} {at} ({usd(f.get('expected_cents'))}{cap})"
    if u.get("limit"):
        n = max(u["limit"] - u["allowed"], 0)
        return (f"{verb} {n} more unit{'' if n == 1 else 's'} of {code}, up to the {u['limit']} it allows in a day, {at} "
                f"({usd(f.get('shortfall_cents'))}{cap})")
    n = u["billed"] - u["allowed"]
    return f"{verb} the {n} unit{'' if n == 1 else 's'} of {code} it left out, {at} ({usd(f.get('shortfall_cents'))}{cap})"


def physician_ask(f: dict) -> str | None:
    """What to ask the payer for on a physician's line paid the lower price for PAs and NPs, where its remittance names no clinician
    and the claim as sent names a physician (detect._physicians_at_np_price). None for every other item."""
    if f.get("signal") != "UNDERPAID_VS_OWN_RATE" or _ev(f).get("clinician_by_837") != "physician":
        return None
    return f"reprocess {f.get('procedure_code')} at its price for a physician ({usd(f.get('expected_cents'))}): the claim as sent names one"


def units_most(f: dict) -> str | None:
    """'the most units of 17003 it has paid on one line on file is 10', where that is fewer than this line billed: the plan may have
    a limit on units a day."""
    u = units_short(f)
    return f"the most units of {f.get('procedure_code')} it has paid on one line on file is {u['most']}" if u and u["most"] else None


def cut_twice(f: dict) -> str | None:
    """'17000 was paid at 25% of its usual price; as a second procedure it is due 50%': a later procedure the remittance shows
    paid well under the share a later one is paid (detect's MPPR_EXCESS). None for every other item."""
    ev = _ev(f)
    paid, due = ev.get("pct_of_usual"), ev.get("policy_pct")
    if f.get("signal") != "MPPR_EXCESS" or not isinstance(paid, (int, float)) or not isinstance(due, (int, float)) or not 0 < paid < due:
        return None
    return f"{f.get('procedure_code')} was paid at {paid:.0%} of its usual price; as a second procedure it is due {due:.0%}"


def short_check(conn: sqlite3.Connection | None, fx: dict) -> dict | None:
    """Why a short payment may be right: a higher-valued procedure the same day (the payer pays the second procedure at a
    reduced rate) or a surgery-center day (the payer pays its lower facility rate for the professional service), or why
    it is not (the day's highest-valued procedure was cut as if it were a second one: top_cut; a second one was paid under its own
    share: cut_twice). {'kind': 'reduced' | 'top_cut' | 'cut_twice', 'text'} or None, a top_cut with 'how' ('first', the dearest of several;
    'only'; 'add_on') and 'others', the day's other procedures, for the letter (answer_letters.day_order). Memoized on the facts; the same-day lines are looked up only where a cut of about half, or a facility
    day, makes a reduction possible. A line of several units (units_short) is of a code no multiple-procedure rule cuts, so a dearer
    procedure of the day explains nothing there, and a facility's rate explains no whole number of units left out."""
    if "_short_check" in fx:
        return fx["_short_check"]
    from . import part_cut
    from .codes import ADD_ON_CODES
    f = fx["item"]
    out = None
    if f.get("category") in SHORT and (f.get("expected_cents") or 0) > 0:
        exp, allowed = f.get("expected_cents") or 0, f.get("allowed_cents")
        ratio = (allowed / exp) if allowed is not None and exp else None
        tot = _ema_line_totals(fx)
        facility = tot["several"] or not all(map(own_twin, fx["ema"]["twins"])) or (f.get("pos_class") or "") == "facility"
        visit = str(f.get("procedure_code") or "").startswith("99")
        half = ratio is not None and 0.4 <= ratio <= 0.6
        units, twice = units_short(f), cut_twice(f)
        if units and (units["allowed"] is not None or not visit):
            pass
        elif twice:
            # the remittance itself shows it paid under a second procedure's share: the day explains the share, not the rest
            out = {"kind": "cut_twice", "text": twice}
        elif _ev(f).get("default_share") or _ev(f).get("facility_price") or _ev(f).get(part_cut.SAID_WHY):
            pass                # (its amount says what went wrong, plan_price.why_short: no procedure of the day explains it)
        elif half and f.get("procedure_code") in ADD_ON_CODES:
            out = {"kind": "top_cut", "how": "add_on", "others": [], "text": (f"{f.get('procedure_code')} is an add-on code, which takes no second-procedure reduction, "
                                               "and it was still paid at about half")}
        elif visit:
            # a visit is not reduced as a second procedure; on a surgery-center day the payer pays its lower facility rate. (Not where
            # the payer lowered the level itself, by another code or with 150 or 186: the place explains no level, and the step is the
            # note's. The read of 24 Dec 2026, eight rows.)
            if facility and f.get("category") != "downcoding":
                out = {"kind": "reduced", "text": (f"this looks like a surgery-center day (EMA ties this patient, date and code to a second "
                                                   f"claim, or the place of service is a facility), where {payer_words(f)} "
                                                   "pays its lower facility rate, so the difference may be smaller than shown")}
        elif conn is not None and (facility or half):
            from .detect import is_surgical
            day = same_day_lines(conn, f)
            # only a procedure the rule cuts can be the day's dearer one: an add-on code (17312, 17314, 17003), a pathology read
            # and a visit take no place in the day's order, and never make this one the second (24 Dec 2026)
            others = [d for d in day if is_surgical(d["code"])]
            # (and the ones detection found on another claim of the day whose answer is not on file: two pages called such a surgery "the
            # only procedure of the day", 29 Dec 2026)
            others += [{"code": x["code"], "allowed": None, "unseen": True} for x in _ev(f).get("same_day") or [] if isinstance(x, dict) and x.get("code")
                       and x.get("allowed_cents") is None and is_surgical(x["code"]) and x["code"] not in {d["code"] for d in day}]
            apart = [d["code"] for d in day if not is_surgical(d["code"])]
            higher = [d for d in others if (d["allowed"] or 0) > exp]
            if higher and (facility or half):
                h = higher[0]
                text = (f"{h['code']} was billed the same day and is valued higher (allowed {usd(h['allowed'])}), so the payer pays "
                        f"{f.get('procedure_code')} as a second procedure, usually at half its rate")
                if facility:
                    text += ("; and this looks like a surgery-center day (EMA ties this patient, date and code to a second claim, or "
                             "the place of service is a facility), where the payer pays its lower facility rate")
                out = {"kind": "reduced", "text": text}
            elif others and half and all((d["allowed"] or 0) < exp for d in others):
                low = ", ".join(f"{d['code']} (" + ("its answer is not on file" if d.get("unseen") else "refused" if not d["allowed"] and not d["paid"]
                                                    else f"allowed {usd(d['allowed'])}") + ")" for d in others[:3])
                out = {"kind": "top_cut", "how": "first", "others": others, "text": (f"{f.get('procedure_code')} was the highest-valued procedure of the day (the others: {low}) "
                                                   "and was still paid at about half: only the lower-valued procedures take that reduction")}
            elif not others and half and is_surgical(f.get("procedure_code")):
                beside = f" ({', '.join(dict.fromkeys(apart))} beside it {'takes' if len(set(apart)) == 1 else 'take'} no such reduction)" if apart else ""
                out = {"kind": "top_cut", "how": "only", "others": [], "text": (f"{f.get('procedure_code')} was the only procedure of the day a second-procedure "
                                                   f"reduction can apply to{beside} and was still paid at about half")}
    fx["_short_check"] = out
    return out


def timely_proof(f: dict, fx: dict) -> dict:
    """For a timely-filing denial: the first day the payer received any claim of this bill (the 835's received dates), the
    first submission EMA's claim-status export shows, and the first-filing limit from the date of service."""
    from .codes import filing_rule, legal_deadline, rule_facts, window_end
    recv = sorted(x["received"] for x in fx["r835"]["rows"] if x.get("received"))
    sub = sorted(x["submitted"] for x in fx["exports"] if x.get("submitted"))
    r = filing_rule(f.get("payer_group"), f.get("payer_kind"), **rule_facts(f))
    svc = f.get("service_date")
    limit = _later(window_end(svc, r), legal_deadline(svc, r)) if svc else None
    first = min([d for d in (recv[:1] + sub[:1]) if d] or [None]) if (recv or sub) else None
    return {"received": recv[0] if recv else None, "submitted": sub[0] if sub else None, "limit": limit, "label": r["label"],
            "in_time": bool(first and limit and first <= limit)}


def no_appeal(f: dict) -> bool:
    """The item's payer takes no appeal of an ordinary claim denial (Kentucky Medicaid, 907 KAR 1:671): it is worked by a
    corrected or new claim inside the filing limit, never an appeal. A takeback is a determination the payer does hear."""
    return bool(no_appeal_step(f))


def no_appeal_step(f: dict) -> str | None:
    """For an item whose payer takes no appeal of an ordinary claim denial, the words of the work it takes instead ('send a
    corrected or new claim within 12 months of the date of service (907 KAR 1:673); Kentucky Medicaid takes no appeal ...'),
    from the payer's rule; None for every other item. The next step says this wherever it would say 'appeal' (deadlines
    review r2-2)."""
    from .codes import appeal_rule, rule_facts
    if f.get("signal") == "TAKEBACK":
        return None
    r = appeal_rule(f.get("payer_group"), f.get("payer_kind"), **rule_facts(f))
    return (r.get("no_appeal_step") or "send a corrected or new claim inside the filing limit; this payer takes no appeal of an "
            "ordinary claim denial") if r.get("no_appeal") else None


def early_late_filing(fx: dict) -> dict | None:
    """A late-filing write-off the practice posted in EMA while the payer's filing limit for the service is still open:
    {'limit', 'basis'} (that limit and its rule), else None. EMA's outcome reads a CO-29 write-off after another denial
    as the line lost to late filing (ema_checks: lost_to_timely_filing), whose step is proof of timely filing or letting
    it go. That holds when a payer said so; but when no remittance of the item's services says CO-29 (on the line or the
    claim) and the payer's own filing limit for the service is still ahead (the practice's day, ctx 'today'), nothing was
    filed late: the write-off is the practice's own, made early, and the denial is worked by its own fix (the judge's
    reads of 11 Dec 2026: Medicare returned a visit as unprocessable, MA130, and EMA wrote it off as late filing months
    before Medicare's year from the service ran out). A limit the payer's own rule does not confirm counts only to the
    shortest common limit (codes.filing_rule's 'earliest'). None without a day, a date of service or a limit.

    With that limit passed or not known, the payer's own answer says the same: it took the claim and refused it for another
    reason, and its window to answer that refusal is open: {'limit': None, 'until': that window's day} (the read of 24 Dec
    2026, rows 121 and 134: a visit refused as bundled, written off by the practice as filed late, was told to prove it was
    filed in time). 'until' is None where only a limit nobody confirmed has ended: the refusal stays open for its year (usual_limit)."""
    from . import codes
    f = fx["item"]
    o = fx.get("outcome") or {}
    today = str((fx.get("ctx") or {}).get("today") or "")[:10]
    svc = str(f.get("service_date") or "")[:10]
    if o.get("outcome") != "lost_to_timely_filing" or not today or not svc or str(f.get("carc") or "") == "29" \
            or f.get("signal") == "DENIED_TIMELY_FILING":
        return None
    if any(c == "29" for x in fx["r835"]["rows"] for _g, c, _a in list(x.get("adj") or []) + list(x.get("cadj") or [])):
        return None                 # a payer said late filing: its own rules (proof of timely filing) decide
    r = codes.filing_rule(f.get("payer_group"), f.get("payer_kind"), **codes.rule_facts(f))
    limit = _later(codes.window_end(svc, r), codes.legal_deadline(svc, r))
    if not r.get("verified"):
        limit = _add(svc, r["earliest"]) if r.get("earliest") else None
    if limit and today <= limit:
        return {"limit": limit, "basis": r["label"], "until": None}
    until = _later(str(f.get("appeal_deadline") or "")[:10] or None, str(f.get("legal_deadline") or "")[:10] or None)
    refused = f.get("payment_date") and f.get("carc") and own_rows(fx)       # (its own answer on file, with a reason that is not 29)
    if until and today <= until and refused:
        return {"limit": None, "basis": None, "until": until}
    if refused and any(str(w.get("usual") or "") >= today for w in windows(f, fx=fx)):
        return {"limit": None, "basis": None, "until": None}
    return None


def paid_as_billed(f: dict) -> dict | None:
    """A modifier denial detection gives a dispute because its payer paid its other lines denied the same way as billed
    (detect.Detector.paid_as_billed, evidence 'paid_as_billed'): that record, else None. Its route is the appeal asking for
    the line as billed, never the corrected claim its signal names (the judge read of 11 Dec 2026)."""
    pab = _ev(f).get("paid_as_billed")
    return pab if f.get("actionable") == "appeal" and isinstance(pab, dict) and pab.get("n") else None


# The state rules under which route_of works a denial by the later window it is open under (no earlier rule of route_of
# takes them): open_late, and the rules a person's action or a date gives an item whose work is still the denial's own (a
# person's Started or reopen, a follow-up date with nothing sent since the answer, a claim sent again unchanged, Medicare's
# own denial another payer answered). Past a corrected claim's limit its work is the dispute, past the window to appeal a
# corrected claim. The run stores that window's kind beside the rule (findings.late_kind), and every reader of the item's
# kind of work, packet, What to do and fax reads it under these rules, as the step does (insights.work_type and kind_sql,
# appeals.late_fix and late_dispute, api._letter_kind, today.js signalKindFor through the brief's late_kind_rules). The
# review of 14 Dec 2026 (M1): a person's Started past a corrected claim's limit kept the dispute in its step, while its
# packet, kind, export and fax went back to the corrected claim the payer no longer takes. None is a rule of WORK_AGAIN.
# One more is read with them, though its route is the decision itself (decide): a decision not to appeal that a person
# confirms (decided_no_appeal). What is left if the decision does not stand is the later window's work, so its kind, its
# day and its sentence (insights.decided_no_appeal_step) are that window's: it kept "Appeal with the visit note" and
# "appeal by" the corrected-claim limit months after the window to appeal closed (the gate review, r1left-3).
LATE_KIND_RULES = ("open_late", usual_limit.RULE, "person_started", "person_reopened", NOTHING_SENT_RULE, RESEND_UNCHANGED_RULE,
                   "medicare_open", "decided_no_appeal")


def route_of(fx: dict, st: dict, conn: sqlite3.Connection | None = None) -> str:
    """The kind of work the item takes, from its state and facts: appeal, corrected, call, post, bill_patient,
    bill_secondary, refund, contract, policy, fees, eob_first, cob, rate, repricing, decide, wait, nothing. The one place it is
    decided: the story's next step follows it, and a work-now item whose route is not an appeal carries an appeal_block
    (ROUTE_BLOCKS) so a bulk appeal never takes it."""
    f = fx["item"]
    state = st.get("work_state")
    sig, cat = f.get("signal") or "", f.get("category") or ""
    rule = st.get("rule") or ""
    if state in ("done", "accepted", "expired"):
        return "nothing"
    if state == "waiting":
        return "wait"
    if state == "cant_check":
        return "call"
    if rule in ("credit_unposted_takeback", "credit_posting_gap"):
        return "post"
    if rule in ("credit_refund", "possible_overpayment", "overpaid_refund") or sig == "CREDIT_BALANCE" or cat == "refund":
        return "refund"
    if rule in BILL_PATIENT_RULES:
        return "bill_patient"
    if rule == "second_payer_share":
        return "corrected"
    if rule == "rebill_covering_payer":
        return "cob"
    if sig == "SECONDARY_NOT_BILLED" and rule in ("open", "open_late", usual_limit.RULE, "stored", "second_needs_new_answer", "person_started",
                                                   "person_reopened", "second_claim_not_seen", "second_rejected"):
        # a stored state on the dashboard's copy keeps the signal's own work, and so does a person's Started or Reopen: the
        # bill is still the work (found with the review of 13 Dec 2026: it fell through to an appeal of the first payer,
        # which paid; the release review's states-2 for the Reopen)
        return "bill_secondary"
    if rule in CALL_RULES or (rule in returned.ASKED and returned.approved_of(f)):
        return "call"
    if st.get("new_claim"):
        return "corrected"              # (the service goes out again as a new claim: answer_steps.goes_again. Nothing to appeal)
    if rule in DECIDE_RULES:
        return "decide"
    if rule in ("post_payment", "ready_for_posting") or sig == "REMIT_NOT_POSTED":
        return "post"
    if sig == "EMA_DENIAL_AS_CONTRACTUAL":
        return "policy"
    if sig in BATCH:
        return "repricing"
    if sig in CONTRACT:
        return "contract"
    if sig in FEES:
        return "fees"
    if sig in ("NO_ANSWER", "DENIED_DUPLICATE_UNPAID"):
        return "decide" if twin_lines.of(f) else "call"     # (a copy of its own claim's other line: the note first, no payment to find)
    if sig in ("REJECTED_PRE_PAYER", "NOT_SENT"):
        return "corrected"
    carc = str(f.get("carc") or "")
    if sig == "EMA_DENIED":
        # the reason EMA posted names a missing authorization or referral: its fix is finding one, or one after the fact, and
        # the payer's EOB adds nothing to that (the judge's reads of 11 Dec 2026: a VA referral denial told to get the EOB
        # and appeal with the record). Any other reason is read on the EOB first
        return "decide" if carc in AUTH_CARCS else "eob_first"
    from . import second_payer
    if second_payer.looked_again(f) and second_payer.duplicate(fx):
        return "call"                   # (it points to its answer to another remittance, as a duplicate's refusal does)
    if carc in COB_CARCS or second_payer.sent_back(fx):
        return "cob"
    o = fx.get("outcome") or {}
    if paid_before_open(fx) or (o.get("outcome") == "lost_to_timely_filing" and not early_late_filing(fx)):
        return "decide"
    if str(f.get("hint") or "").startswith(CHECK_HINTS):
        return "decide"
    if sig == "BUNDLED_IN_PART":
        return "decide"                 # the note says whether the two services were separate, before anything is sent (part_cut)
    late = st.get("late_window") or {}
    auth = sig == "DENIED_AUTH" or carc in AUTH_CARCS
    if late.get("process") == "reopening":
        return "decide"                 # only a clerical error can be reopened: the step asks which it was
    if late.get("process") == "corrected" and not auth:
        return "corrected"
    if late.get("process") == "appeal" and f.get("actionable") == "correct_and_resubmit" and not no_appeal(f):
        return "appeal"                 # the corrected-claim limit passed; the payer's dispute window is still open
    if cat in SHORT:
        chk = short_check(conn, fx)
        if chk and chk["kind"] == "reduced":
            return "decide"
    if sig == "DENIED_TIMELY_FILING" or carc == "29":
        return "decide" if not timely_proof(f, fx)["in_time"] else ("corrected" if no_appeal(f) else "appeal")
    if auth:
        return "decide"                 # find the authorization first (amendment 8.2: these are 0-1% ever paid on a blind appeal)
    if sig in ("DENIED_NONCOVERED", "DENIED_OTHER", "CODE_CHANGED", "CLAIM_DENIED_UNPAID", "DENIED_MISSING_PRIMARY", "DENIED_PROVIDER",
               "DENIED_ENROLLMENT"):
        return "decide"
    if f.get("actionable") == "correct_and_resubmit" or (sig == "DENIED_MISSING_MODIFIER" and not paid_as_billed(f)):
        return "corrected"
    if sig in ("UNDERPAID_VS_OWN_RATE", "MPPR_EXCESS", "SECOND_RATE") or (cat in SHORT and not sig.startswith("DOWNCODE")):
        return "rate"
    return "corrected" if no_appeal(f) else "appeal"


def decide(fx: dict, today: str, conn: sqlite3.Connection | None = None) -> dict:
    """The item's state (_decide) with the route its next step takes, and, for a work-now item whose route is not an
    appeal, the appeal_block that keeps it out of a bulk appeal."""
    share = fx["item"].get("signal") == "SECONDARY_NOT_BILLED"
    if share:
        # only the rows that stand on this service, and never the first payer's own work (the read of 24 Dec 2026)
        from . import second_payer
        second_payer.own_facts(fx)
    elif fx["item"].get("category") in ("denial", "bundling") and fx["item"].get("line_key"):
        # a second payer's own refusal, beside EMA's "corrected claim" mark of the first payer's claim, which has paid
        from . import second_payer
        second_payer.refusal_facts(fx)
    from . import answer_steps
    by = answer_steps.send_by(fx["item"], fx, today)
    if by:
        ends = _search_ends(fx) or ""
        if by["date"] > ends if by["over"] else by["plan"] or by.get("again") or today <= ends:
            # a claim another plan has to get is dated by that plan's own day (or the next one plans commonly set), as its page is: the appeal
            # of the payer that said the claim is not its own is no window of it (29 Dec 2026). While nobody knows the plan, that payer's
            # last window still ends the search; and a named plan's day closes the claim once it is over, where it is the later of the two
            fx["item"] = dict(fx["item"], appeal_deadline=by["date"], deadline_basis=by["basis"], legal_deadline=None, another_plans=True)
    res = _decide(fx, today)
    res["send_by"] = by if by and not by["over"] else None
    if fx.get("plan"):
        res["plan"] = fx["plan"]
    if share:
        # a share a second payer owes, "nothing came from it", where no file could show its payment yet
        second_payer.unseen(fx, res, today)
        second_payer.rejected(fx, res)
    elif fx["item"].get("signal") == "DENIED_DUPLICATE_UNPAID":
        # a second payer's "duplicate" of a share it never paid, or one EMA has moved to the patient since
        from . import second_payer
        second_payer.refused_again(fx, res)
    elif fx["item"].get("category") in ("denial", "bundling"):
        # a second payer's refusal with nothing left to collect from it: paid on the claim's other line, or on the patient's account
        from . import second_payer
        second_payer.nothing_more(fx, res)
        second_payer.refused_again(fx, res)         # (or one that only points to its earlier answer, as a duplicate's does)
    if fx["item"].get("payer_kind") == "medicaid" and fx["item"].get("category") in ("denial", "bundling"):
        # Medicaid as the last payer refused the claim, then processed it and owes nothing more
        from . import second_payer
        second_payer.processed_since(fx, res)
    _insurers_beside(fx, res, today)
    _global_part(fx, res)
    _skin_policy(fx, res)
    if res.get("longer_window") and not longer_applies(fx, res):
        res["longer_window"] = None
    if res.get("work_state") == "work_now" and res.get("rule") == "bill_patient_denial":
        first = ask_before_bill(fx, res.get("patient_share"))
        if first:
            res["ask_first"], res["bills_patient"] = first, False       # (no red box says to bill a patient before that is looked at)
    elif res.get("work_state") == "work_now" and str(res.get("state_basis") or "").endswith(SHARE_BACK_WAYS):
        res["ask_first"], res["bills_patient"] = {"ask": "takeback"}, False
        due = share_to_bill(fx)
        if due["paid"] and due["left"] <= SLACK_CENTS:
            res["state_basis"] = res["state_basis"][:-len(SHARE_BACK_WAYS)] + SHARE_BACK_PAID
    elif res.get("work_state") == "waiting" and res.get("size_cents") is None and patient_denial(fx["item"]):
        # (sent to the payer again: what it may still pay is what the insurer before it left, never the whole visit)
        share = patient_share(fx)
        if share.get("first") or share.get("first_ema"):
            _size(res, share["left"], "patient_share")
    # listed because nothing came back, where EMA's reports end before the day the answer was due: not known yet
    silence.hold(fx, res, today)
    if (fx["item"].get("status") or "open") in ("open", "in_progress", "appealed"):
        # what the trace checked and found on an open item, whatever rule decided it (remitwatch.hindsight.summary): the
        # run keeps it on the item and the drawer shows it, so a person can hand-check it
        from . import hindsight
        res["trace"] = hindsight.summary(fx)
        if res.get("rule") == silence.RULE:
            # (the day its wait ended: held or not, it never starts another without something new, hindsight._follow_day)
            res["trace"]["due"] = res["silence"]["due"]
    if res.get("work_state") == "work_now":
        res["new_claim"] = answer_steps.goes_again(fx["item"], fx, today)
        route = route_of(fx, res, conn)
        res["route"] = route
        if res.get("appeal_block") is None and route in ROUTE_BLOCKS and not res.get("person"):
            res["appeal_block"] = ROUTE_BLOCKS[route]
    else:
        res["route"] = route_of(fx, res, conn)
    res["state_basis"] = usual_limit.closed_words(res.get("state_basis") or "", res.get("last_window"))
    own_end = res.pop("own_end", None)
    if own_end and res.get("last_window") and res.get("work_state") in ("done", "accepted"):
        # nothing more goes out for a finished item: its last day stays the one its own windows gave, guessed or not (usual_limit)
        res["last_window"], res["late_window"] = own_end, None
    return res


def _insurers_beside(fx: dict, res: dict, today: str) -> None:
    """A credit a person marked Sent (a refund on its way): what insurers paid too much beside it stays in their one total, and the
    item at what was sent, so no dollar is on two lists (24 Dec 2026, remitwatch.refunds)."""
    f = fx["item"]
    if f.get("signal") != "CREDIT_BALANCE" or f.get("status") != "appealed" or res.get("work_state") not in ("work_now", "waiting"):
        return
    rw = fx.get("rw") or {}
    auto = _decide(dict(fx, item=dict(f, status="open"),
                        rw=dict(rw, events=[e for e in rw.get("events") or [] if e.get("kind") != "manual"], report=None)), today)
    if auto.get("insurer_asks") and auto.get("rule") != refunds.INSURER_ASKS and auto.get("size_cents") is not None:
        res["insurer_asks"] = auto["insurer_asks"]
        _size(res, auto["size_cents"], auto.get("size_by"))


def _global_part(fx: dict, res: dict) -> None:
    """JLM follow-up 2: a claim the global service answered only in part on another claim (remitwatch.stakes' global_part:
    88305-26 answered, 88312-26 not) stays on the state the usual rules gave it, for the codes still owed. What it is worth
    is what those codes are worth ('global_part', which the detection run stores as its size: detect._set_states), and the
    answer that covers the others is among its evidence, so a person sees why the claim is worth less than its lines.
    Nothing changes on an item that is done."""
    gp = (fx.get("jlm") or {}).get("global_part")
    if not gp or res.get("work_state") == "done":
        return
    from . import stakes
    res["global_part"] = gp
    first = (gp.get("parts") or [{}])[0]
    res["evidence"] = list(res.get("evidence") or []) + [{"source": "835", "kind": "proof", "date": first.get("date"),
                                                           "text": stakes.global_part_words(gp)}]


# ------------------------------------------------------------------------------- the owner's skin substitute policy
def skin_policy(conn: sqlite3.Connection) -> dict:
    """The owner's skin substitute policy as it stands: {'on', 'by', 'at', 'default', 'history': [{'on', 'by', 'at'}, ...]}
    (oldest change first). With no record saved it is off, as the owner decided on 29 Nov 2026 ('default': True): skin
    substitute items are worked like any other, with their label (skin_kind), until the owner turns the policy on."""
    rec = _meta(conn, SKIN_KEY, None)
    if not isinstance(rec, dict) or not isinstance(rec.get("on"), bool):
        return {"on": False, "by": "", "at": "", "default": True, "history": []}
    hist = [h for h in rec.get("history") or [] if isinstance(h, dict)]
    return {"on": rec["on"], "by": str(rec.get("by") or ""), "at": str(rec.get("at") or ""), "default": False, "history": hist}


def skin_on_at(pol: dict, d: Any) -> bool:
    """Whether the owner's skin substitute policy was in force on the practice's day `d`: never before the owner decided it
    (SKIN_DECIDED), and off until the owner switches it on (the owner's decision of 29 Nov 2026), then as the newest switch
    made on or before that day left it (a switch counts on the practice's own calendar: one made at 10 PM Eastern is that
    day's)."""
    d = str(d or "")[:10]
    if not d or d < SKIN_DECIDED:
        return False
    on = False
    for h in sorted((h for h in pol.get("history") or [] if isinstance(h, dict)), key=lambda h: str(h.get("at") or "")):
        if _pday(h.get("at")) <= d:
            on = bool(h.get("on"))
    return on


def _pattern_codes(item: dict) -> set[str]:
    """Every code an item with no line and no date of service names: its own codes, its evidence's 'codes' (a list, or a
    repricing request's codes as keys) and the code of each claim a repricing request lists ([claim, date, code, ...]; a
    routine-rate review's claims carry no code: its one code is its procedure_code)."""
    ev = _ev(item)
    out = {c for c in _item_codes(item) if isinstance(c, str) and c.strip()}
    listed = ev.get("codes")
    out |= {c for c in (listed if isinstance(listed, dict) else _list(listed)) if isinstance(c, str) and c.strip()}
    for row in _list(ev.get("claims")):
        if isinstance(row, (list, tuple)) and len(row) >= 6 and isinstance(row[2], str) and row[2].strip():
            out.add(row[2])
    return out


SKIN_KINDS = ("product", "application")


def skin_kind(item: dict) -> str | None:
    """The Skin substitute label (the owner's decision of 29 Nov 2026), the one rule every host and page uses: 'product'
    when the item's own billed code is a skin substitute product (codes.skin_substitute_kind), 'application' when it is an
    application code (15271 to 15278), with or without a product on the bill; an item with no line of its own (a whole-claim
    item, a routine-rate review, a repricing request) when any code it stands for is one (_pattern_codes, its services),
    'product' first. Every category and every state: a label only, it decides nothing (no state, count, figure, ranking or
    decision reads it). detect stores it as findings.skin_kind ('' for none); the API derives it the same way for a row
    saved before that column."""
    from .codes import skin_substitute_kind
    if item.get("line_key"):
        own = item.get("billed_code") or item.get("original_procedure_code") or item.get("procedure_code")
        return skin_substitute_kind(own)
    found = {skin_substitute_kind(c) for c in _pattern_codes(item) | {str(c) for _s, c in _service_keys(item) if c}}
    return next((k for k in SKIN_KINDS if k in found), None)


# The label's words follow the work (review r-1 of 29 Nov 2026). The owner's words ("let it go if it is not worth chasing")
# are for chasing a skin substitute's money. What the practice owes back or must post is never the owner's to let go (the
# policy never covers it: SKIN_OWE_RULES, SKIN_NOT_RECOVERY), and a bill with other services beside the skin substitute is
# money still worth chasing (skin_scope). Words only: no state, count, figure, ranking or decision reads these.
SKIN_OWED_SIGNALS = frozenset({"CREDIT_BALANCE", "REMIT_NOT_POSTED"})


def _skin_label_codes(item: dict) -> list[str]:
    """The codes the label reads (skin_kind): a line item's own billed code; an item with no line, every code it stands for."""
    if item.get("line_key"):
        own = item.get("billed_code") or item.get("original_procedure_code") or item.get("procedure_code")
        return [str(own)] if own else []
    return sorted({c for c in _pattern_codes(item) | {str(c) for _s, c in _service_keys(item) if c} if re.search(r"[A-Za-z0-9]", c)})


def service_family(item: dict) -> str:
    """The item's service family (the owner's goal of 5 Dec 2026: the dashboard shows skin substitutes and radiation as parts
    of their own), the one rule every host uses: 'skin_substitute' whenever the Skin substitute label is set (skin_kind), so
    the two never disagree; else 'radiation' when any code the label reads (_skin_label_codes) is a radiation code
    (codes.is_radiation_code); else 'other', for an item with no code too. A label only, as skin_kind is: no state, outcome,
    closure, ranking or decision reads it. detect stores it as findings.service_family; a row saved before that column has
    NULL there, which the pages show as "Not labeled yet" until the next analysis (never guessed)."""
    from .codes import is_radiation_code
    if skin_kind(item):
        return "skin_substitute"
    return "radiation" if any(is_radiation_code(c) for c in _skin_label_codes(item)) else "other"


def skin_code(item: dict) -> str | None:
    """The skin substitute code a labeled item's words name: its own billed code, or for an item with no line the first code
    it stands for of the kind its label shows (a whole-claim item may list a visit first)."""
    from .codes import skin_substitute_kind
    codes = _skin_label_codes(item)
    for want in SKIN_KINDS:
        hit = next((c for c in codes if skin_substitute_kind(c) == want), None)
        if hit:
            return hit.strip().upper()
    return None


def skin_owed(item: dict) -> bool:
    """Whether a labeled item's work is money the practice owes back or must post: a refund to a payer or a patient or a
    payment to post in EMA (its state's rule, SKIN_OWE_RULES), a credit balance, a payment not posted, a refund item. Its
    label says to work it as usual, never to let it go."""
    return ((item.get("state_rule") or "") in SKIN_OWE_RULES or (item.get("signal") or "") in SKIN_OWED_SIGNALS
            or (item.get("category") or "") == "refund")


def skin_mixed(item: dict) -> bool:
    """Whether an item with no line of its own stands for other services beside its skin substitute (a whole-claim denial of
    a visit and a product, a repricing request over several codes): among the codes skin_kind reads, one is a skin
    substitute's and one is not. Its label says the other services are still worth chasing. A line item is one code."""
    from .codes import skin_substitute_kind
    if item.get("line_key"):
        return False
    kinds = [skin_substitute_kind(c) for c in _skin_label_codes(item)]
    return any(kinds) and not all(kinds)


def skin_scope(fx: dict) -> dict | None:
    """Whether the owner's skin substitute policy covers the item's money: {'products', 'applications', 'text'}, or None.
    A line item goes by the code it billed; a claim-level item only when every code it is about is covered (a visit beside
    the product is money still worth chasing); a rate pattern, which has no line and no date of service, only when every
    code it names is a product (_pattern_codes). A product is HCPCS Q4100 to Q4999 or A2000 to A2999; an application code
    (CPT 15271 to 15278) only where its bill (any submission) carries a product line on the same date of service, as the
    bill's 835 lines, its 837 sends, EMA's lines of its claim or the item's own codes show."""
    from .codes import is_skin_substitute_application as is_app
    from .codes import is_skin_substitute_product as is_prod
    f = fx["item"]

    def up(c: Any) -> str:
        return str(c or "").strip().upper()
    if f.get("line_key"):
        code = up(f.get("billed_code") or f.get("original_procedure_code") or f.get("procedure_code"))
        keys = [(f.get("service_date"), code)] if code else []
    else:
        keys = [(s, up(c)) for s, c in _service_keys(f)]
        if not keys:
            # a pattern stands for many claims and carries no line or date of service of its own (detect: a routine-rate
            # review is one code's, its procedure_code; a repricing request lists its codes and its claims, [claim, date,
            # code, ...]). A product's pattern is the product's money; an application code's never is: each of its bills
            # would need its own product line on the same day, so it stays with the ordinary rules
            codes = {up(c) for c in _pattern_codes(f)}
            if codes and all(is_prod(c) for c in codes):
                keys = [(None, c) for c in sorted(codes)]
    if not keys or not all(is_prod(c) or is_app(c) for _s, c in keys):
        return None
    apps = sorted({(str(s or "")[:10], c) for s, c in keys if is_app(c)})
    products = sorted({c for _s, c in keys if is_prod(c)})
    beside: list[str] = []
    if apps:
        billed = set(keys) | {(s, up(c)) for s, c in fx["r835"].get("bill_services") or []} \
            | {(s, up(c)) for s, c in (fx.get("ema") or {}).get("claim_services") or []} \
            | {(s, up(c)) for send in fx.get("s837") or [] for s, c in send.get("services") or ()}
        by_day: dict[str, set] = {}
        for s, c in billed:
            if is_prod(c):
                by_day.setdefault(str(s or "")[:10], set()).add(c)
        if any(not by_day.get(d) for d, _c in apps):
            return None
        beside = sorted({c for d, _c in apps for c in by_day[d]})
    words = []
    if products:
        words.append(f"skin substitute product {', '.join(products)}")
    if apps:
        words.append(f"application {', '.join(sorted({c for _d, c in apps}))} on a bill that carries {', '.join(beside)} the same day")
    return {"products": products, "applications": sorted({c for _d, c in apps}), "beside": beside, "text": "; ".join(words)}


def _skin_policy(fx: dict, res: dict) -> None:
    """The owner's skin substitute policy over the state the rules gave (it never decides a state of its own beyond taking
    the money out of the work): an item whose money it covers (skin_scope) and whose work is getting money back (never a
    credit, a takeback, a posting, a fee or a refund owed: SKIN_NOT_RECOVERY, SKIN_OWE_RULES) is accepted with SKIN_RULE
    when it is still open (work now, waiting on a payer, or can't be checked: never done or accepted) and no person worked
    or decided it (a status a person set, a hide, a let go, a fax sent through RemitWatch, or work and decisions recorded in
    EMA, on the A/R or by a bill sent again: _work_seen). An item the policy held whose last window closed while the policy
    was in force (skin_on_at) stays let go by it, whatever the switch says now: the owner let it go, so its window closing
    is no deadline missed (never 'lost to deadlines'); one whose window closed before the owner decided, while the policy
    was off, or that had already expired before this run (lost to its deadline then), keeps its Expired. Whatever its
    state, a covered item's write-off in EMA made on a day the policy was in force carries owner_policy: that write-off is
    the policy's (results, selfcheck), and one made on any other day stays where it was counted."""
    pol = (fx.get("ctx") or {}).get("skin_policy") or {}
    f = fx["item"]
    if (f.get("signal") or "") in SKIN_NOT_RECOVERY or (f.get("category") or "") not in MONEY:
        return              # (the four claim pages' money: the Worklist's own scope, so its count is the policy's)
    if res.get("rule") in SKIN_OWE_RULES or int(res.get("credit_cents") or 0) > 0 or res.get("takeback"):
        return
    scope = skin_scope(fx)
    if not scope:
        return
    wo_on = str(f.get("written_off_on") or "")[:10]
    if int(f.get("written_off_cents") or 0) > 0 and skin_on_at(pol, wo_on):
        res["owner_policy"] = SKIN_POLICY       # written off while the policy was in force: the policy's, whatever comes later
    # the state the item had before this run (detect's save passes it as _prev_work_state; a stored row carries work_state):
    # an item already expired was lost to its deadline then (the registry counted it), never the policy's afterwards
    before = f["_prev_work_state"] if "_prev_work_state" in f else f.get("work_state")
    lapsed = res.get("work_state") == "expired" and skin_on_at(pol, res.get("closed_on")) and before != "expired"
    if not pol.get("on") and not lapsed:
        return
    if (res.get("work_state") not in SKIN_OPEN_STATES and not lapsed) or res.get("person") \
            or (f.get("status") or "open") not in ("open", "in_progress"):
        return
    rw = fx.get("rw") or {}
    manual = [e for e in rw.get("events") or [] if e.get("kind") == "manual"]
    if manual and (manual[-1].get("to") or "") == (f.get("status") or "open"):
        return              # the status it has is the one a person set (To do included): theirs
    if any(x.get("direction") == "out" for x in rw.get("faxes") or []):
        return              # a fax sent or going out for it through RemitWatch: a person's work on it
    # an appeal or a corrected claim sent, a call, a billing note, a follow-up date or a decision a person recorded (in EMA,
    # on the A/R, by a bill sent again): theirs, never the owner's policy's
    work, decided = _work_seen(f, _evidence(fx), manual)
    if [e for e in work if not e.get("crossover")] or decided:
        return                      # Medicare's own crossover is nobody's work (review 2): the policy still holds the item
    when = _pday(pol.get("at")) or SKIN_DECIDED
    if lapsed:
        when = str(res["closed_on"])[:10]
        text = (f"The owner's skin substitute policy covers it ({scope['text']}): its last window closed on {day(when)} while "
                "the policy was in force")
    else:
        text = (f"The owner's skin substitute policy covers it ({scope['text']}): on since {day(when)}"
                + (f", set by {pol.get('by')}" if pol.get("by") and pol.get("by") != SKIN_BY else ""))
    res.update(work_state="accepted", rule=SKIN_RULE, state_basis=SKIN_BASIS, follow_up_on=None, appeal_block=None, proof=None,
               evidence=[{"source": "remitwatch", "kind": "policy", "date": when, "text": text}])
    res["skin_scope"] = scope


# The check-first states whose check leads somewhere other than the item's own first step: a patient's credit (a refund to the
# patient, never the payer), a payment a person reversed in EMA (post it again only if no refund went to the payer) and a payment
# whose EMA charge was voided (reinstate and post, or refund). A person's Started on one is the check under way: the item keeps the check (_started_check), never the signal's
# own step at full dollars (the release review's critic-3). A check whose finding leads to the item's own work keeps the
# Started as the way to it (hindsight's put-back item: "a person who finds nothing settled it presses Started"). Money paid too
# much, and the posting of it, keep whose money it is, their amount and what insurers have to ask for beside it the same way (24
# Dec 2026, remitwatch.refunds: a Started credit went back to EMA's whole credit, the insurers' part in it a second time)
STARTED_KEEPS_CHECK = frozenset({"post_backed_out", "post_charge_voided", *refunds.REFUND_RULES, *refunds.POSTING_RULES})


def _answered_since(fx: dict, day_: str | None) -> bool:
    """Whether any payer answered the item's service (its code and date), or took an answer back, on or after a day."""
    f = fx["item"]
    return bool(day_) and any(x.get("line_key") and x.get("code") == f.get("procedure_code") and str(x.get("date") or "")[:10] >= str(day_)[:10]
                              and str(x.get("svc") or "")[:10] == str(f.get("service_date") or "")[:10] for x in fx["r835"]["rows"])


def ask_before_bill(fx: dict, share: dict | None = None) -> dict | None:
    """What is looked at before a bill goes to the patient for a service a payer put on them, by the reason of the answer the bill is from
    (`share`, patient_share's, whose answer may be another payer's than the item's): {"ask": "as_second", "name", "paid", "left"} the payer came second and
    answered as if nobody had paid yet (second_payer.answered_as_first), {"ask": "diagnoses", "order"} a problem visit refused as
    a routine exam (answer_steps.routine_to_check), "plan" no coverage that day or not its member, "network" not given by a network clinician, "authorization"
    no authorization, or one turned down, "coverage" a missing referral where the remittance does not say whether the member is on a Medicaid plan, "second"
    another insurer EMA holds behind this one, which has not answered (second_payer.unasked: {"name", ...}). None: the bill is the work.
    The state's words (bill_words), the red BILL THE PATIENT box and the item's page (story._bill_patient_denial_step) all read it here, so
    none of them says to bill a patient while another says to look first (29 Dec 2026)."""
    from .answer_steps import routine_to_check
    from .second_payer import answered_as_first, unasked
    f = fx["item"]
    why = str(((share or {}).get("by") or {}).get("carc") or f.get("carc") or "")
    before_it = None if (share or {}).get("by") else answered_as_first(fx, _own_answer(fx))
    if before_it:
        return {"ask": "as_second", **before_it}
    exam = routine_to_check(fx, why)
    if exam is not None:
        # ("settled": why a visit that was routine leaves no bill behind)
        tot, nxt = _ema_line_totals(fx), next_payer_settled(fx)
        settled = (f"{row_words(next_payer_answer(fx)['row'], 'the next insurer')} put it on the practice under its contract" if nxt else
                   "EMA has closed the line with nothing open" if tot["n"] and not tot["several"] and tot["balance"] <= 0 else None)
        return {"ask": "diagnoses", **exam, **({"settled": settled} if settled else {})}
    if why in on_patient.NOT_ITS_MEMBER:
        return {"ask": "plan"}
    if why == "242":
        return {"ask": "network"}
    if why in NO_AUTHORIZATION or why == "243":
        return {"ask": "authorization"}
    if referral_member(fx) == "unclear":
        return {"ask": "coverage"}
    behind = None if (share or {}).get("by") else unasked(fx)
    return {"ask": "second", **behind} if behind else None


def cover_said(f: dict, codes: Iterable[Any], words: str) -> str:
    """The start of a sentence about a plan that did not cover the service because it was not the patient's plan, by the reason it gave."""
    who, said = payer_words(f, "The payer"), {str(c) for c in codes}
    if "31" in said:
        return f"{who} does not know the patient by the member number sent ({words})"
    if "109" in said:
        return f"{who} said that another plan covers this service ({words})"
    return f"{who} said the patient's coverage was not in effect ({words})"


def bill_words(first: dict | None, amount: str) -> str:
    """The end of a state's sentence about a bill to the patient: the bill, or what comes before it (ask_before_bill) and when it goes."""
    return {"as_second": (f"{(first or {}).get('name')} had paid first, so ask it to work the claim again as the second insurer first; bill the patient {amount} "
                          "only once it has answered and left it to the patient"),
            "diagnoses": "check its diagnoses first. If it was routine, " + (f"let it go: {first['settled']}" if (first or {}).get("settled") else
                                                                            f"bill the patient {amount}"),
            "plan": f"find the plan that covered the day and send it the claim; bill the patient {amount} only if none did",
            "network": f"check first whether the clinician was in the plan's network that day; bill the patient {amount} only if not",
            "authorization": f"look for its authorization first; bill the patient {amount} only if there is none",
            "coverage": f"check the member's coverage first; bill the patient {amount} only if they are not on a Medicaid plan",
            "second": ((f"ask {first['name']} about the claim sent to it on {day(first['sent'])} first" if (first or {}).get("sent") else
                        f"send the claim to {(first or {}).get('name')} first")
                       + f"; bill the patient {amount} only once it has answered and left it to the patient"),
            }.get((first or {}).get("ask") or "", f"bill the patient {amount}")


def _untouched(fx: dict, today: str) -> dict:
    """The state the automatic rules give the item as if no person had ever set its status."""
    rw = fx.get("rw") or {}
    return _decide(dict(fx, item=dict(fx["item"], status="open"),
                        rw=dict(rw, events=[e for e in rw.get("events") or [] if e.get("kind") != "manual"], report=None)), today)


def _started_check(fx: dict, today: str) -> dict | None:
    """The state the automatic rules give an item a person Started, read as To do as the person's newest To do left it (their
    status lines up to that To do, none after it; with no To do, none at all), when it is a check of STARTED_KEEPS_CHECK in
    Work now (its words, its size, its proof rows), or money an insurer has to ask for (refunds.INSURER_ASKS, which _decide says
    beside the Started); else None, and the person's Started decides as before. Nothing of the
    person's is overwritten: the item stays Started, in Work now, and says so. A person's Sent or Billed, or a fax sent
    through the app, after their newest To do (any, with no To do) ends the check (the docs: it holds until the person
    sends the corrected claim or the appeal and marks it Sent): the person's Started works that line, never the check
    again at $0 (the review of 14 Dec 2026, N1). After means later in the person's history, a status line recorded after the
    To do in the same second too (the review's G1); a fax by its day. One on or before that To do is work the person set
    aside, as the To do reading sets it aside (_work_seen), so the Started keeps the check the To do showed (the second
    review of 14 Dec 2026, N3: a Sent anywhere in the history ended the check, and Sent, To do, Started went from the check
    at $0 to the payer's work at full dollars with nothing new)"""
    f = fx["item"]
    rw = fx.get("rw") or {}
    events = rw.get("events") or []         # ordered by their moments (_rw)
    cut = max((i for i, e in enumerate(events) if e.get("kind") == "manual" and e.get("to") == "open"), default=-1)
    todo = str(events[cut].get("at") or "") if cut >= 0 else ""

    def after_todo(e: dict) -> bool:
        # a fax carries only its day (as does a Sent kept on the item alone): after the To do's day, as _work_seen reads it
        return not todo or str(e.get("date") or "") > _pday(todo)
    # a person's Sent or Billed is a status line of its own: after the To do where it comes after it in the history (_rw orders
    # the lines by their moment, then as they were recorded), so a Sent recorded in the To do's own second still ends the check
    # (the review's G1: a moment compared by its text set aside a Sent recorded in the same second, after the To do)
    if any(e.get("kind") == "manual" and e.get("to") == "appealed" for e in events[cut + 1:]):
        return None
    if any(e["kind"] in ("sent", "fax", "billed") and e["source"] == "remitwatch" and not e.get("at") and after_todo(e)
           for e in _evidence(fx)):
        return None
    auto = _decide(dict(fx, item=dict(f, status="open"), started=True,
                        rw=dict(rw, events=[e for i, e in enumerate(events) if e.get("kind") != "manual" or i <= cut], report=None)),
                   today)
    if auto.get("work_state") == "work_now" and auto.get("rule") in STARTED_KEEPS_CHECK or auto.get("rule") == refunds.INSURER_ASKS:
        return auto             # (money an insurer has to ask for: _decide says so beside the person's Started)
    if auto.get("rule") == "bill_patient_denial" and (auto.get("patient_share") or {}).get("by"):
        return auto             # (a share another payer's answer left on the patient: the bill is the work, whoever refused the service first)
    return None


def took_longer(fx: dict, closed: str) -> bool:
    """Whether a person took the item up after the last window its remittance proves had closed (`closed`): Started or Sent
    after that day, once they checked that the payer's longer window covers it (codes.LONGER_WINDOWS). That window is then one of the
    item's, so its day to act by, its letter and its figures follow it. A Started from before says nothing about it, and neither does
    one on an item whose page never named that window: worked by somebody before, or analysed before the mark was made. Its
    letter would tell the payer what nobody checked, so it keeps its own days and its send asks (api.appeals_send)."""
    f = fx["item"]
    if f.get("status") not in ("in_progress", "appealed"):
        return False
    # what the newest analysis before their press left on the item (detect's save passes it; a stored row carries it): the mark, or
    # that window already taken up. An item Sent goes past the question its send asks, wherever that window was beside it
    was = {k: f["_prev_" + k] if "_prev_" + k in f else f.get(k) for k in ("work_state", "longer_until", "closes_on")}
    until = str(was["longer_until"] or "")[:10]
    if not until or not (f["status"] == "appealed" or was["work_state"] == "expired" or str(was["closes_on"] or "")[:10] >= until):
        return False
    last = next((e for e in reversed(fx["rw"]["events"]) if e["kind"] == "manual"), None)
    on = _pday(last["at"]) if last and last.get("to") == f["status"] else _pday(f["appealed_at"]) if f.get("appealed_at") else ""
    return bool(on) and on > closed


def longer_applies(fx: dict, res: dict) -> bool:
    """Whether the longer window beside an item (_decide's longer_window) stays on it. On an item filed as expired it does while nobody
    worked, decided or settled it: that is the mark the lists show. On one a person Started before its windows closed it stays too,
    unmarked, so that its letter can still go once they have checked the plan (api.appeals_send), and on one they took up since
    (took_longer). On one open only past a limit nobody confirmed (usual_limit) it stays beside it as well, for its step to say."""
    if res["longer_window"].get("taken"):
        return True             # its letter names the window it goes under (longer_worked)
    if res.get("person"):
        return res.get("rule") == "person_started"
    if res.get("rule") not in (*LONGER_RULES, usual_limit.RULE) or res.get("settled") or res.get("appeal_block") == "cob":
        return False            # (cob: the claim was another payer's to pay, and that payer's own limit closed)
    ev = [e for e in _work_rows(fx) if not note_of_answered_send(fx, e)]
    work, decided = _work_seen(fx["item"], ev, [e for e in fx["rw"]["events"] if e["kind"] == "manual"])
    return not work and not decided


# the rules that file an item as expired because its windows closed, never for work that came to nothing
LONGER_RULES = ("expired", "auth_on_claim")


def _decide(fx: dict, today: str) -> dict:
    from . import codes
    f = fx["item"]
    ctx = fx["ctx"]
    sig, cat, st = f.get("signal") or "", f.get("category") or "", f.get("status") or "open"
    grp = f.get("payer_group")
    beside: list[dict] = []         # an unread note or a passed follow-up day beside a visit the surgery's payment holds
    ev = _work_rows(fx)
    # an A/R note of a resubmission with no date of its own that the 837s show is the claim the payer already answered holds
    # nothing (note_of_answered_send): the denial's own work decides, and the note's reading goes with whatever state does
    stale = [(e, n) for e in ev for n in [note_of_answered_send(fx, e)] if n]
    if stale:
        ev = [e for e in ev if not any(e is x for x, _n in stale)]
    from . import settled as G
    res: dict = {"work_state": None, "follow_up_on": None, "state_basis": None, "evidence": [], "rule": None, "person": False,
                 "proof": None, "deadline": None, "deadline_basis": None, "work": None, "answered": None, "appeal_block": None,
                 "credit_cents": 0, "closed_on": None, "closed_basis": None, "last_window": None, "late_window": None,
                 "route": None, "takeback": None, "settled": None, "work_days": work_days(ev), "crossover_days": crossover_days(ev),
                 "longer_window": None}
    deadline, dbasis = _deadline(f)
    res["deadline"], res["deadline_basis"] = deadline, dbasis
    wins = windows(f, deadline, dbasis, fx)
    lastw_ = last_window(f, deadline, dbasis, wins)
    lastw = lastw_["date"] if lastw_ else None
    more = max((w["longer"] for w in wins if w.get("longer")), key=lambda x: x["date"], default=None)
    if more and lastw and more["date"] > lastw:
        if took_longer(fx, lastw):
            wins = wins + [dict(more, what="the payer's longer window", own=False, basis=codes.LONGER_WINDOWS[more["key"]]["name"])]
            lastw_ = last_window(f, deadline, dbasis, wins)
            lastw = lastw_["date"]
            res["longer_window"] = dict(more, taken=True)
        elif today <= more["date"]:
            res["longer_window"] = more
    beyond = usual_limit.window(wins, today, lastw, corrects=f.get("actionable") == "correct_and_resubmit") if lastw and today > lastw else None
    if beyond:
        # past every window it has, and the limit that closed them is a guess: nothing is given up on it (usual_limit)
        res["own_end"] = lastw_
        wins = wins + [beyond]
        lastw_, lastw = beyond, beyond["date"]
    res["last_window"] = lastw_
    legal = str(f.get("legal_deadline") or "")[:10]
    later_route = legal_route(f)
    if later_route:
        # its last day is another request's limit, a later window (windows): the corrected-claim limit past an appeal's
        # window, or the dispute window past a corrected claim's limit. The item's own request's last day is the item's own
        legal = str(later_route.get("own_limit") or "")[:10]
    res["legal_deadline"] = legal if legal and (not deadline or legal > str(deadline)[:10]) else None
    if res["legal_deadline"] and not later_route and dispute_after_correction(f, deadline):
        # an item analysed before detection kept that route: the later day is the payer's dispute window all the same
        # (windows: a later window, not the item's own); past the corrected claim's limit the item is open only under it,
        # and its work is the dispute (route_of, story)
        res["legal_deadline"] = None
    own_last = _later(deadline, res["legal_deadline"])
    if own_last and today > own_last and lastw and lastw >= today and not lastw_["own"]:
        # past the item's own deadline and the payer's own limit, inside a later window: which one, and what it is for
        late = next((w for w in wins if w["date"] >= today and not w["own"]), lastw_)
        if f.get("actionable") != "correct_and_resubmit" and late["process"] != "appeal":
            # an appeal's item the payer denied again since (the claim sent again: again_answer) opened a window to appeal of
            # its own: while it is open the item is still its appeal, never sent only as a corrected claim (or a reopening)
            # whose limit closes first; once it has closed too, the words name the day it closed, never the first answer's
            new = next((w for w in wins if w.get("again")), None)
            if new and new["date"] >= today:
                late = new
            elif new and new["date"] > own_last:
                late = dict(late, appeal_closed=new["date"])
        res["late_window"] = dict(late, payer=limit_payer(fx)) if late.get("ended") else late
    past_all = bool(lastw) and today > (_add(lastw, EXPIRE_GRACE_DAYS) or lastw)

    handed: list = []           # a Started the run handed on (below): the sentence its basis ends with, and its row
    noted: list = []            # what a rule adds to whichever state decides the item (P5's partial recode): words, rows
    ema_read: list = []         # the bill to the patient EMA's reports were read for (once: their own states come back here)
    share_back: dict = {}       # a second payer's share it paid and took back: what EMA's books may settle it by (_share_back_in_ema)
    goes: dict = {}             # a visit taken for a routine exam that its payer still takes again (answer_steps.exam_again)
    if stale:
        res["note_answered"] = {k: v for k, v in stale[-1][1].items() if k != "row"}
    kept = [n["row"] for _e, n in stale]    # rows every state carries as proof (the stale note's reading)

    def put(state: str, rule: str, basis: str, rows: list | None = None, follow: str | None = None, size: int | None = None) -> dict:
        """Every state of the item comes through here. A bill to the patient (BILL_PATIENT_RULES), and a patient-group
        denial EMA shows settled (settled_in_ema), is first read against what EMA's reports hold (patient_side_in_ema): it
        is Work now only while EMA still holds the money on the insurance side or its reports cannot tell. Never where a
        person's status decides the item. `size`: the bill's own size (the share it asks), set before that reading."""
        if size is not None:
            _size(res, size, "patient_share")
        if state == "work_now" and not res.get("person") and not ema_read and (
                rule in BILL_PATIENT_RULES or (rule == "settled_in_ema" and (patient_denial(f) or _claim_on_patient(fx)))):
            ema_read.append(rule)
            seen, decided_ = _work_seen(f, ev, manual)
            medicaid = ((rule == "bill_patient" and f.get("payer_kind") == "medicaid")
                        or (rule == "bill_patient_denial" and referral_member(fx) == "yes"))

            def instead(state_: str, rule_: str, basis_: str, rows_: list | None = None, follow_: str | None = None) -> dict:
                # what EMA showed decides; the bill's own proof (the answer that put the money on the patient) follows it
                return _put(state_, rule_, basis_, list(rows_ or []) + list(rows or []), follow_)
            got, more = patient_side_in_ema(fx, res, share_back["cents"] if share_back else bill_owed(fx, res), instead,
                                            held=[e for e in seen if not e.get("crossover")] + decided_, medicaid=medicaid,
                                            settled_only=rule == "settled_in_ema", back=share_back or None, goes_again=bool(goes))
            if isinstance(got, dict):
                return got
            rows = list(rows or []) + more
        return _put(state, rule, basis, rows, follow)

    def _put(state: str, rule: str, basis: str, rows: list | None = None, follow: str | None = None) -> dict:
        if noted:
            tail = f". {noted[0]}"
            basis = basis.rstrip(" .")[:max(300 - len(tail), 0)] + tail
            rows = list(rows or []) + list(noted[1])
        if handed:
            tail = f". {handed[0]}"
            basis = basis.rstrip(" .")[:max(300 - len(tail), 0)] + tail
            rows = list(rows or []) + [handed[1]]
        if kept:
            rows = list(rows or []) + kept
        res.update(work_state=state, rule=rule, state_basis=basis[:300], follow_up_on=follow)
        res["evidence"] = list(rows or [])
        if state == "work_now" and rule in BILL_PATIENT_RULES:
            # the list's BILL THE PATIENT (remitwatch.flags, the owner's order of 8 Dec 2026): a patient who may be billed.
            # Never a Medicaid member's missing referral (the plan's payment is payment in full: the work is a retroactive
            # referral and a corrected claim) nor a Medicaid plan's own patient share (no bill beyond the copay the state
            # plan allows: the work is a posting), nor where something else comes before the bill (ask_before_bill: decide)
            res["bills_patient"] = not ((rule == "bill_patient" and f.get("payer_kind") == "medicaid")
                                        or (rule != "bill_patient" and referral_member(fx) == "yes"))
        else:
            res.pop("bills_patient", None)
        return res

    def expired(lead: str | None = None, rows: list | None = None) -> dict:
        res["closed_on"] = lastw
        res["closed_basis"] = (lastw_ or {}).get("basis") or dbasis
        what = _short_label(res["closed_basis"])
        return put("expired", "expired", (lead.rstrip(".") + ". " if lead else "") + f"The last window closed on {day(lastw)}"
                   + (f" ({what})" if what else "") + ", with no work pending", rows)
    proof = paid_proof(fx) if (cat in MONEY or sig in EMA_ONLY) and sig not in OWN_RULES else None
    credit = credit_of(fx) if cat in MONEY and sig not in OWN_RULES else 0
    res["proof"], res["credit_cents"] = proof, credit
    rest = fx.get("rest_missing") if not proof else None
    if rest:
        # others paid part of what a short payment is short of: the item is worth the rest, whatever rule decides its state
        _size(res, rest["left_cents"], REST_MISSING_SIZE)
        res["rest_missing"] = {k: rest[k] for k in ("size_before_cents", "left_cents")}
    qmb = qmb_share(fx) if sig not in OWN_RULES else None
    if qmb:
        # a Qualified Medicare Beneficiary's denial is worth the payer's share only, whatever rule decides its state; a rule
        # of its own that sizes the item (a share to bill) sizes it after this
        _size(res, qmb["cents"], QMB_SIZE)
        res["qmb"] = qmb
    reproc = any(x["status"] == "22" and (x["date"] or "") > (f.get("payment_date") or "") for x in fx["r835"]["rows"])
    hint = _archive_hint(f)
    # ------------------------------------------------------------------ a person's status wins
    events = fx["rw"]["events"]
    manual = [e for e in events if e["kind"] == "manual"]
    last_manual = manual[-1] if manual else None
    who = (last_manual or {}).get("actor") or "a person"
    when = (last_manual or {}).get("at") or f.get("status_changed_at")
    conflict = f" {proof['text']}: mark it Paid." if proof and proof.get("rule") not in ("moved_to_patient_open",) else ""
    rep = fx["rw"].get("report")
    if rep and st in ("resolved", "appealed") and not f.get("auto_note"):
        # a person's report that it was listed by mistake ("Already worked or paid?"): their decision, as a Paid or a Sent
        # is (the report set one of the two; a payment the run closed it on since is the run's Paid, decided below)
        return _reported(res, fx, rep, today, put, past_all, expired)
    if st == "resolved":
        res["person"] = not f.get("auto_note")
        if f.get("auto_note"):
            return put("done", "auto_closed", str(f["auto_note"]), [{"source": "remitwatch", "kind": "auto_note", "text": f["auto_note"]}])
        rec = f" (recovered {usd(f['recovered_cents'])})" if f.get("recovered_cents") else ""
        done_note = str((last_manual or {}).get("note") or "") if (last_manual or {}).get("to") == "resolved" else ""
        if done_note.startswith(DONE_NOTE) and not f.get("recovered_cents"):
            # a person's Done (the owner's decision 2): done by that person, nothing recovered, never a payment
            rest = done_note[len(DONE_NOTE):].lstrip(" :").strip()
            text = f"Marked done by {who} on {day(when)}" + (f": {rest}" if rest else "")
            return put("done", "person_done", text, [{"source": "remitwatch", "kind": "status", "text": text}])
        return put("done", "person_paid", f"Marked Paid by {who} on {day(when)}{rec}",
                   [{"source": "remitwatch", "kind": "status", "text": f"Marked Paid by {who} on {day(when)}{rec}"}])
    if st in ("dismissed", "lost"):
        res["person"] = True
        hidden = next((e for e in reversed(events) if e["kind"] in ("hidden", "unhidden", "manual")), None)
        if hidden and hidden["kind"] == "hidden":
            said = str(hidden.get("note") or "")
            if said.startswith(OWNER_RULE_NOTE):
                # the owner's rule for a code from every payer (actions.rule_event_note): its line says what the rule is and
                # the owner's words, never one payer's name
                return put("accepted", "hidden_rule", f"Hidden by the rule for every payer: {said}",
                           [{"source": "remitwatch", "kind": "hidden", "text": said}])
            return put("accepted", "hidden_rule", f"Hidden by the rule for {grp or 'this payer'}: {hidden.get('note') or 'not expected to pay these'}",
                       [{"source": "remitwatch", "kind": "hidden", "text": hidden.get("note") or "hidden by a rule"}])
        word = "Marked Lost" if st == "lost" else "Let go"
        note = f": {last_manual['note']}" if last_manual and last_manual.get("note") else (f": {f['notes']}" if f.get("notes") else "")
        return put("accepted", "person_lost" if st == "lost" else "person_let_go", f"{word} by {who} on {day(when)}{note}",
                   [{"source": "remitwatch", "kind": "status", "text": f"{word} by {who} on {day(when)}{note}"}])
    again = sent_again(f)
    if again and (today <= again["due"] or again["feed_behind"]) and (st != "in_progress" or not person_started(events) or again["on"] >= str(when or "")[:10]):
        # the claim went out again since (detect._sent_again_waits): the payer owes the next word, not the practice, until it is time to
        # see that it arrived: after the claim's own last day no new one can go (margin_cap, as after an appeal sent close to its day)
        look = margin_cap(LAST_DAY if again["feed_behind"] else again["due"], again["on"], deadline, filed=True, dated=True)
        rows = [{"source": again["source"], "kind": "resubmitted", "date": again["on"], "text": again["row"]}]
        if today <= look:
            res["person"] = st == "in_progress" and person_started(events)
            return put("waiting", SENT_AGAIN_RULE, again["text"], rows, follow=min(look, again["due"]) if today <= again["due"] else min(look, _add(today, 7)))
        if st == "open" and not any(str(e.get("date") or "")[:10] >= again["on"] for e in _work_seen(f, ev, manual)[0]):
            # (what somebody did since, a look on the portal above all, decides as any work does, below)
            res["work"] = dict(rows[0], dated_by="payer" if again["source"] == "837" else "first_seen", confirmed=again["source"] == "837")
            put("work_now", "follow_up_due", f"{again['row']}. See that {again['payer']} has it: after {day(deadline)} no new claim can go", rows, follow=look)
            return silence.mark(res, "follow_up_due", look, again["row"])
    if st in ("in_progress", "appealed") and hint and hint.get("reclass") == "reprocessed_on_patient" and hint.get("strength") == "proven" \
            and _answered_since(fx, _pday(when)):
        # what the payer was asked for is what it has now allowed, all of it on the patient: nothing is left to ask, whoever started it
        return dict(_archive_done(res, hint, put), person=True)
    if st == "in_progress" and person_started(events):
        res["person"] = True
        base = f"Started by {who} on {day(when)}"
        started_rows = [e for e in ev if e["kind"] == "started"][-1:]
        chk = _started_check(fx, today)
        if chk is not None and chk.get("rule") == refunds.INSURER_ASKS:
            # money an insurer has to ask for, that somebody started on (24 Dec 2026): their work stays in front of whoever does it,
            # with whose money it is. It is on their list alone, never in the insurers' one total as well
            refunds.no_clock(res)
            res["asks_only"] = chk.get("insurer_asks")
            body = (chk.get("state_basis") or "").rstrip(" .")
            return put("work_now", "person_started", _fit(*(f"{lead}. {body}." for lead in (base, f"Started by {who}", "Started"))),
                       list(chk.get("evidence") or []) + started_rows)
        if chk is not None:
            # a check whose outcome is not the item's own first step (STARTED_KEEPS_CHECK): the person's Started is the check
            # under way, so the item keeps the check's words, route and size, the Started named on top (the release review's
            # critic-3: the next run showed the signal's own step, an appeal or a payment to post, at full dollars)
            chk.update(person=True, appeal_block=None)
            # the Started on top in as few words as leave the check's own words whole (state_basis keeps 300 characters): its
            # person and day, else its person, else the word alone; past that the end is cut between two words, never inside
            # one (the review of 14 Dec 2026, N2: the pre-op check lost "new problem" from the end of its step)
            body, tail = (chk.get("state_basis") or "").rstrip(" ."), (f".{conflict}" if conflict else "")
            chk["state_basis"] = _fit(*(f"{lead}. {body}".rstrip(" .") + tail for lead in (base, f"Started by {who}", "Started")))
            chk["evidence"] = list(chk.get("evidence") or []) + started_rows
            return chk
        # a takeback whose claim the payer approved again: what is asked is its payment, whoever started on it (returned.approved_state)
        got = returned.approved_state(f, today, res, put, since=str(when or "")[:10])
        if got:
            return got
        said = returned.missing(f)
        return put("work_now", "person_started", _fit(*(f"{lead}. {said}" for lead in (base, f"Started by {who}", "Started"))) if said else
                   base + (f".{conflict}" if conflict else ""), started_rows)
    if st == "in_progress":
        # Started by the run, not a person (detect.save's via_bill: the payer's answer to a claim a person was chasing starts
        # Started, a new matter). Nobody decided anything on this item: the automatic states decide it as if it were To do
        # (expired past every window, waiting on a person's EMA follow-up, done when paid before), its label stays Started,
        # and its basis says where the Started came from (replay-fix-2a A2)
        hand = fx["rw"].get("handoff")
        text = _handoff_words(hand)
        handed[:] = [text, {"source": "remitwatch", "kind": "handoff", "date": _pday((hand or {}).get("on") or (hand or {}).get("at")),
                            "text": text}]
        st = "open"
    if st == "appealed":
        res["person"] = True
        sent = [e for e in ev if e["kind"] in ("sent", "fax", "billed") and e["source"] == "remitwatch"]
        anchor = max((e["date"] for e in sent if e.get("date")), default=None) or _pday(f.get("appealed_at") or f.get("status_changed_at"))
        if sig == "SECONDARY_NOT_BILLED":
            return _billed_second(res, fx, ev, anchor, who, today, put)
        newest = _newest_work(sent)
        bill = G.share_to_bill(fx)              # (the share another payer's answer left: the bill is for that, not for this refusal)
        if newest is not None and newest.get("patient"):
            if bill or patient_denial(f) or second_share_back(f) or _claim_on_patient(fx) or not _answered_since(fx, newest.get("date")):
                return _billed_patient(res, fx, newest, who, today, put, bill)
            # the answer the bill came from was taken back or replaced since. Nothing was asked of any payer, so none is waited for: what
            # the answers on file say now decides, as on an item nobody touched
            return dict(_untouched(fx, today), person=True)
        if bill and _answered_since(fx, anchor):
            # the claim went to the right payer, and it answered: what it left on the patient is billed, and nobody chases the payer that refused
            got = G.applied_to_share(fx, put)
            if got:
                return got
        work = "sent_claim" if (f.get("actionable") == "correct_and_resubmit") else "sent"
        got = _follow(res, fx, ev, anchor, work, f"Marked Sent by {who} on {day(anchor)}", today, deadline, confirmed=True,
                      conflict=conflict, person=True, put=put)
        said = returned.missing(f)
        if said and got.get("rule") in ("work_waiting", "follow_up_due"):
            # (approved again, and its payment asked for: nothing was appealed, and no day to appeal stands on it)
            refunds.no_clock(got)
            got["state_basis"] = _fit(f"{got['state_basis']}. {said}", got["state_basis"])
        return got
    # ------------------------------------------------------------------ a person reopened what RemitWatch closed on its own
    # (needs_B 0a.2): the person's 'open' wins over the payment that closed it (detection passes it as rejected_payment,
    # or it is the same proof again); the item stays work now with that payment named, never done and never kept out as
    # paid. A payment that came after the reopen closes it as usual.
    o_ = fx.get("outcome") or {}
    rejected = o_.get("rejected_payment") if o_.get("person_reopened") else None
    reopen_at = _pday((last_manual or {}).get("at"))           # the practice's day: a payment dated the next day is newer
    reopen_moment = _moment((last_manual or {}).get("at"))
    # a closure by the corrected claim's payment (paid_on_corrected_claim) is a state, never a status: the item stays To do,
    # so the drawer's Reopen of it (and Back to To do) is recorded as a change from To do to To do
    by_corrected = (proof or {}).get("rule") == CORRECTED_RULE
    auto_reopened = (st == "open" and last_manual is not None and last_manual.get("to") == "open"
                     and (last_manual.get("from") in ("resolved", "dismissed", "lost") or (by_corrected and last_manual.get("from") == "open")))
    # a payment that came after the person's reopen is new money: the usual rules decide. An 835 counts by when its file
    # was read, never by the payment date it carries: a remittance read on Nov 24 for an EFT dated Nov 25 was on file when
    # the person reopened that evening, and is the payment they rejected. EMA dates a posting the day it is made, so a
    # posting dated after the reopen's day was made after it. The corrected claim's 835 line is another bill's: it counts too
    newer = bool(reopen_at) and (any((x["paid"] or 0) > 0 and _came_after(x.get("read"), x["date"], reopen_moment, reopen_at)
                                     for x in standing_rows(fx["r835"]["rows"]) if x.get("line_key") and x.get("code") == f.get("procedure_code"))
                                 or any((p["cents"] or 0) > 0 and (p["posted"] or "") > reopen_at for p in fx["ema"]["pays"])
                                 or (by_corrected and _came_after(proof.get("read"), proof.get("date"), reopen_moment, reopen_at)))
    if (rejected or (auto_reopened and proof)) and not newer:
        res["person"] = True
        r_ = rejected if isinstance(rejected, dict) else {}
        what = (f"EMA shows {usd(r_.get('cents'))} by {r_.get('payer') or 'a payer'} on {day(r_.get('date'))}" if r_ else
                (proof or {}).get("text") or "a payment RemitWatch read as this line's")
        res["proof"], res["appeal_block"] = None, None
        return put("work_now", "person_reopened", f"Reopened by {who} on {day(reopen_at or when)} after RemitWatch closed it: {what}; "
                   "the person said it does not pay this line, so it is worked as open", [])
    # ------------------------------------------------------------------ no longer listed (a person's status above wins)
    if f.get("stale"):
        return put("done", "stale", "No longer listed: the rules that raised it no longer find it on the newest data; its notes are kept")
    # ------------------------------------------------------------------ automatic states
    if cat in MONEY or sig in EMA_ONLY:
        # P5 (the sweep): a whole-claim denial some of whose services the practice billed again under another code that the
        # payer paid: whatever decides the rest, its words name them, and the run sizes it without their money
        part = G.recoded_note(fx)
        if part:
            noted[:] = [part["text"], part["rows"]]
            res["recoded_part"] = {"cents": part["cents"], "codes": part["codes"]}
    if sig in INFO_ONLY:
        return put("accepted", "info_only", "For information: nothing to recover")
    if sig == "EMA_DENIAL_AS_CONTRACTUAL":
        pol, words = _c7_policy(f, ctx)
        if pol:
            return put("accepted", "policy", f"The owner's write-off policy accepts {words}" + (
                f" (set by {pol.get('by')} on {day(pol.get('at'))})" if pol.get("by") else ""))
    # an item that stands for many claims is dated as a one-off item of its claims is (release check F1): past the date it
    # shows (the last of its claims' due dates) and inside the payer's own last day, its words name that day to act by,
    # as a one-off's do (9e4ea8e)
    act_by = (res["legal_deadline"] if deadline and today > str(deadline)[:10] and res["legal_deadline"]
              and res["legal_deadline"] >= today else None)
    if sig in CONTRACT:
        if sig in CLAIMS_CONTRACT and past_all:
            # every claim it stands for is past its window, and nobody worked it (a person's Started or Sent is decided
            # above): no claim of it can be raised any more
            return expired("Every claim it lists is past its filing window")
        res["appeal_block"] = "owner"
        due = str(_ev(f).get("waits_until") or "") if sig == token_drug.SIGNAL else ""
        if due >= today:
            # every claim of the question went out again at the drug's price: nothing to ask before the payer's answer is due
            return put("waiting", token_drug.WAITING, f"Its claims went out again at the drug's price. The answer of {grp or 'the payer'} is expected by "
                       f"{day(due)}; without one on file by then it comes back", follow=due)
        return put("work_now", "owner_decision", "A contract or billing-policy question for the owner, not a claim to appeal"
                   + (f"; {_act_by_words(deadline, act_by)}" if act_by and sig in CLAIMS_CONTRACT else ""))
    if sig in BATCH:
        if past_all:
            return expired()
        res["appeal_block"] = "batch"
        return put("work_now", "repricing", f"{grp or 'The payer'} priced the services listed on its earlier fee schedule after its new "
                   "rates took effect: one repricing request covers every claim still inside its window"
                   + (f"; {_act_by_words(deadline, act_by)}" if act_by else ""))
    if sig in FEES:
        if sig == "TAKEBACK":
            # each dollar once (remitwatch.once): a takeback that is part of a correction (K10), or a second payer's share
            # taken back after the first payer's final answer left nothing on the patient (C12), is no work
            # nor is the payment of a service the practice has since billed again in its two parts
            from . import once as O, stakes
            got = O.takeback_settled(fx, res, put) or O.second_share_correct(fx, res, put) or stakes.takeback_of_the_whole(fx, res, put)
            if got:
                return got
        tb = _ev(f).get("taken_back") if sig == "TAKEBACK" else None
        called = payer_words(f, "The second payer" if _ev(f).get("second_payer") else "The payer")
        if isinstance(tb, dict) and tb.get("date"):
            # a service the recoupment left unpaid (detect._taken_back_items): its own payment came back to the payer. Paid
            # again since on a check no 835 on file carries (EMA posted it after the takeback), and what came back is still
            # there: done. What came back is those payments less what was taken from the line since, never what EMA still
            # holds of the payment the payer took (EMA may never have posted the takeback, or the payer took only part of a
            # payment). A biller often posts an 835's recoupment late, after the paper check (takebacks-4), so a negative
            # posting of an 835's check goes by that 835's date, never by the day EMA posted it: on or before the takeback it
            # is the takeback this item measures (or an earlier one) and never counts; after it, a new taking that always
            # does. Any other negative (off the 835s, or its 835's date unknown) counts once posted after the first payment
            # back, or after the takeback once the takeback's own 835 postings cover what it took (it cannot be the takeback
            # posted by hand then; before that it may be, so it is left out). A check is an 835's as the check match reads it,
            # not only by its exact number (the release review's states-1): a payment of an 835 keyed with dashes is that
            # 835's, never paid again (posting_of_835: nor a misnumbered or damaged one, which never closes an item), and a
            # negative keyed so goes by that 835's date (trace_date, by its number exactly or loosely)
            pays = fx["ema"]["pays"]
            # (its own check kept the money back because the payer counts an earlier check: a payment of this payer's under a check that no
            # remittance on file carries is that one, whenever EMA posted it)
            before = kept_on_its_check(f)
            again = [p for p in pays if (p["cents"] or 0) > 0 and not posting_of_835(p) and ((p["posted"] or "") > str(tb["date"])
                                                                                                  or before and _same_payer(p.get("group"), f.get("payer_group")))]
            first = (again[0]["posted"] or "") if again else ""
            tb_day = str(tb["date"])[:10]
            dated = [p for p in pays if (p["cents"] or 0) < 0 and p.get("trace_date")]
            undated = [p for p in pays if (p["cents"] or 0) < 0 and not p.get("trace_date")]
            own = -sum(p["cents"] for p in dated if str(p["trace_date"])[:10] <= tb_day)
            back = (sum(p["cents"] or 0 for p in again)
                    + sum(p["cents"] for p in dated if str(p["trace_date"])[:10] > tb_day)
                    + sum(p["cents"] for p in undated if (p["posted"] or "") > first
                          or (own >= int(tb.get("cents") or 0) and (p["posted"] or "") > tb_day))
                    if again else 0)
            # (a payment taken back in part asks for what the service is short by, which may be less than was taken)
            asked = int(f.get("shortfall_cents") or 0) if _ev(f).get("taken_part") else int(tb.get("cents") or 0)
            if again and back >= 0.95 * asked:
                p0 = again[0]
                res["appeal_block"] = "paid"
                lead = "Paid by an earlier check" if before and first <= tb_day else "Paid again after the takeback"
                text = (f"{lead}: EMA shows {usd(back)} from {p0['payer'] or 'insurance'} "
                        f"posted {day(p0['posted'])} (check ending {p0['check_tail'] or '?'}, no 835)")
                return put("done", "repaid_after_takeback", text, [{"source": "production", "kind": "proof", "date": p0["posted"], "text": text}])
            got = G.service_left_off(fx, put)
            if got:
                return got
            # the claim went again since, or the takeback was disputed: it waits on the payer, then is a follow-up with it
            got = _takeback_worked(res, fx, ev, manual, today, deadline, put)
            if got:
                return got
            # #706 (b): a call or portal check about the line after the takeback (EMA's billing note), the line Payment Pending
            # in EMA's A/R since: the takeback is being worked with the payer, so it waits on its answer, then is a follow-up
            # (due two weeks before the deadline at the latest, as _follow's: margin_cap; past the window to dispute, the
            # deadline is the claim's own limit where the payer still takes one)
            got = G.takeback_call_pending(fx, today, put, lost=lambda row: _past_every_window(res, fx, row, today),
                                          deadline=takeback_limit(f, None, today, deadline))
            if got:
                return got
            # an entry of the payer's that gave money back and names no claim: it can be this one's, and the item says so
            said = returned.maybe_words(f)
            if said:
                noted[:] = [said, []]
            # the claim was approved again and the money has not come: wait for it, then ask for it. Nothing is left to dispute
            got = returned.approved_state(f, today, res, put) or (returned.never_taken_state(f, res, put) if past_all else None)
            if got:
                return got
            from . import answer_steps
            if _ev(f).get("second_payer") and (past_all or not answer_steps.copy_of_taken(f, fx)):
                # a second payer's share taken back in full (F1's money-2; routed to F5): the coinsurance it had paid is the
                # patient's again unless the takeback is disputed, and no payer's window closes a patient's share (as decision
                # 2's patient-group denials, below): bill the patient, or dispute the takeback while its window is open. A
                # Medicaid plan's share is never its member's (payment in full): the work stays the takeback's own. Only as
                # far as the first payer's standing answer left it on the patient: a first payer that denied the service
                # (a contractual reason) or whose answer is not on file leaves the takeback's own work, never a bill on a guess.
                # One taken back in part (detect._share_short) is an item only where that answer leaves it open
                part = taken_part_words(f)
                owed = int(f.get("shortfall_cents") or 0) if part else int(tb.get("cents") or 0)
                says = kept_on_its_check(f) and f"{whose(called)} remittance of {day(tb['date'])} says it paid "
                unit = tb.get("other_unit")         # (its payment for another unit of the service, another lesion, stands)
                unit = f" (its payment of {day(unit['date'])} is for another {f.get('procedure_code')} of that day)" if unit else ""
                paid = part or (f"{says}the patient's share as second payer ({usd(owed)}), but it kept that money back on the same check{unit}" if says else
                                f"{called} paid the patient's share as second payer ({usd(owed)}), then took "
                                f"it back on {day(tb['date'])}{unit}")
                if f.get("payer_kind") != "medicaid":
                    first = first_payer_answer(fx)
                    lead = part or (f"{says}{usd(owed)} as second payer, but it kept that money back on the same check" if says else
                                    f"{called} paid {usd(owed)} as second payer, then took it back on {day(tb['date'])}")
                    if part or first is not None and first["pr"] >= owed > 0:
                        res["appeal_block"] = "bill"
                        if ctx.get("prod_as_of") and not _ema_line_totals(fx)["n"] and not _covered(ctx, f.get("service_date")):
                            # (as a service the payer put on the patient, below: whether they were billed, or paid, shows in EMA alone)
                            return put("cant_check", "cant_check_patient", _fit(
                                f"{lead}, but EMA's Production reports do not cover this date of service, so RemitWatch cannot see whether the "
                                "patient paid it, was billed or had it written off: check the patient's account in EMA before billing",
                                f"{lead}, but EMA's Production reports do not cover this date of service: check the patient's account in EMA before billing"))
                        share_back.update(cents=owed, open=not past_all, posted=answer_steps.takeback_posted(f, fx),
                                          share=max(int(_ev(f).get("share_cents") or 0) - int(_ev(f).get("left_cents") or 0), 0) if part else first["pr"])
                        return put("work_now", "bill_patient", paid + (f": bill the patient (the window to dispute the takeback closed on "
                                                                         f"{day(lastw)})" if past_all else SHARE_BACK_WAYS))
                    if first is None:
                        why = "; the first payer's answer is not on file, so whether the patient owes it cannot be checked"
                    else:
                        said = ", ".join(first["pr_codes"]) or (f"it answered {', '.join(first['co_codes'])}" if first["co_codes"] else "")
                        why = f"; the first payer ({answer_words(first)}) left {usd(first['pr'])} on the patient" + (f" ({said})" if said else "")
                    if past_all:
                        return expired(lead + why)
                    res["appeal_block"] = "fees"
                    return put("work_now", "fees", lead + why + ": find out why, then dispute or bill the right payer")
                if not past_all:
                    res["appeal_block"] = "fees"
                    can = _takeback_work(f, today, deadline)
                    if can:
                        return put("work_now", "fees", f"{paid}. A Medicaid member is not billed for it{can}, or find the plan that covered the day")
                    return put("work_now", "fees", paid + ": a Medicaid member is not billed for it; find out why, then dispute the takeback "
                               "or find the plan that covered the day")
        if sig == "FEE_SKIM":
            got = G.fees_stopped(fx, today, put)
            if got:
                return got
        if past_all:
            return expired()
        res["appeal_block"] = "fees"
        if isinstance(tb, dict) and tb.get("date"):
            can, part = _takeback_work(f, today, deadline), taken_part_words(f)
            if part:
                # (the payer still pays the rest, so there is no other payer to bill)
                return put("work_now", "fees", part + (can or ": find out why, then dispute it if the cut is wrong"))
            lead = (f"{whose(called)} remittance of {day(tb['date'])} says it paid this, but it kept the money back on the same check"
                    if kept_on_its_check(f) else f"Paid, then taken back by {payer_words(f)} on {day(tb['date'])}") + returned.part_words(f)
            said = None if can else answer_steps.takeback_basis(f, fx, lead)
            if said:
                res["takeback_why"] = said[1]
                return put("work_now", "fees", _fit(said[0]))
            return put("work_now", "fees", lead + (f"{can}, or bill the right payer" if can else
                                                   ": find out why, then dispute or bill the right payer"))
        return put("work_now", "fees", "A takeback to match to the payer's overpayment letter, and to dispute if it was not owed"
                   if sig == "TAKEBACK" else "A payment fee the payer's vendor took: ask for standard EFT with no fee")
    if sig == "REMIT_NOT_POSTED":
        own_off = posted_net_of_own_offset(f)
        if own_off:
            # what the remittance added to its lines it took back itself, and EMA holds the rest (sweep fix 2, P4)
            return put("done", "posted_net_of_own_offset", own_off[0], own_off[1])
        if _ev(f).get("informational"):
            # an informational remittance (BPR04 'NON' or a $0 deposit) reported it paid and no money came with it or after
            # it (C54): money to ask the payer for, never a posting
            res["appeal_block"] = "call"
            return put("work_now", "payment_never_arrived", "The payer's informational remittance reported this paid, but no payment "
                       f"came with it or after it: ask {payer_words(f)} for it")
        op = overpaid_state(f, today, res, put)
        if op:
            # C04: what is left is money paid too much (twice, or backed out of EMA by a person): whose it is decides what is
            # left to do. Never "post it"
            return op
        bo = backed_out_state(f) or voided_charge_state(f)
        if bo:
            # the judge read of 11 Dec 2026: a person reversed the payment's money in EMA under its own check, the claim still
            # open and no 835 behind the reversal (check for a refund first), or EMA voided the charge the payment paid
            # (decide: reinstate it and post, or refund): route 'decide', Check first
            return put(*bo)
        res["appeal_block"] = "post"
        old, e = unposted_as_of(f, today), _ev(f)
        ms = [m for m in e.get("missing_claims") or [] if isinstance(m, dict)]
        what = ("EMA shows part of this payment taken out twice: reverse the second entry" if e.get("short") and ms and all(
                    m.get("how") == "out_twice" for m in ms) and int(e.get("missing_claims_n") or 0) == len(ms) else
                "EMA holds less of this payment than the 835 paid" if e.get("short") else "The 835 paid this and EMA never posted it")
        return put("work_now", "post_payment", what + (f" as of {day(old)}, the newest Production report on file" if old else ""))
    if sig == "CREDIT_BALANCE":
        e = _ev(f)
        res["appeal_block"] = "credit"
        off = credit_off_claim(fx)
        if off:
            # sweep fix 3 (P2): the charge EMA posted off the claim's link cancels the patient's money: no credit at all
            res["appeal_block"], res["credit_cents"] = "paid", 0
            # #677: or the patient's payment settled a service the payer said was not its own or not covered
            return put("done", off.get("rule", "credit_settled_off_claim"), off["text"], off["rows"])
        whole = int(e.get("credit_cents") or f.get("shortfall_cents") or 0)
        left, tb = _credit_left(fx, whole)
        if tb["cents"] and not left:
            res["takeback"], res["credit_cents"] = tb, 0
            # #674: nothing is owed back, so no clock or last day stands (Medicare's 60 days, the Work page's due date): the
            # posting has no deadline of its own
            res["deadline"] = res["deadline_basis"] = res["last_window"] = res["late_window"] = res["legal_deadline"] = None
            return put("work_now", "credit_unposted_takeback", _only_the_takeback(whole, "claim", tb), takeback_rows(fx, tb, whole))
        # Medicare's and Medicaid's 60 days from finding it, only when detection set that clock (a Medicare its own 835s and
        # EMA clear has none: M2), never the payer's appeal window
        clock = refunds.clock_of(e.get("owed_to")) or ("medicare" if not e.get("owed_to") and f.get("payer_kind") == "medicare" else None)
        due = f" {clock.capitalize()} expects it back by {day(f['appeal_deadline'])}." if clock and f.get("appeal_deadline") else ""
        # C03 (remitwatch.once): a credit the payers' 835s sized: nothing owed back is a posting to fix; else each part named
        from . import once as O
        got = O.credit_decided(e, whole, res, put, due, rows=_credit_money_rows(e, whole))
        if got is None:
            # #700: a credit EMA's own posting of an answer's reason 23, 18 or B13 explains: a posting to fix, no clock
            got = O.credit_posted_decided(e, whole, res, put)
        if got:
            # #675: why the payer's takebacks explain none (or only part) of the credit stays in the proof
            got["evidence"] = list(got.get("evidence") or []) + _cut_rows(fx, tb)
            return got
        res["credit_cents"], res["takeback"] = left, (tb if tb["cents"] else None)
        own = credit_owed(f, left, tb)
        # what of the credit nobody paid too much (25 Dec 2026, once.really_overpaid): EMA's own posting, beside what goes back
        made, goes = own["gap"], own["patient"] or own["back"]
        gap = (0 if goes or tb["cents"] else made) if made else _credit_no_insurer_paid(e, own, tb)
        if gap:
            # EMA's own posting beside (or instead of) what insurers paid too much: the posting is the work (24 Dec 2026)
            rest = own["asks"] if made else refunds.less(own["asks"], gap)
            refunds.no_clock(res)
            res["credit_cents"], res["gap_cents"] = 0, gap
            res["insurer_asks"] = refunds.asked_of(rest) if rest else None
            _size(res, gap, "posting_to_fix")
            return put("work_now", "credit_posting_gap", (
                f"EMA shows a credit of {usd(whole)} on this claim, and {usd(gap)} of it is EMA's own posting, which differs from the payers' "
                f"835s: fix it; nobody is owed that.{refunds.beside_words(rest)}" if rest else
                f"EMA shows a credit of {usd(whole)} on this claim, but nobody paid too much, by the payers' 835s and the patient's payments: it "
                "is EMA's own posting. Fix it; nobody is owed it" if made else
                f"EMA shows a credit of {usd(whole)} on this claim, but no insurer paid too much, by the payers' 835s and what EMA holds of "
                "their money: it is EMA's own posting. Fix it; nobody is owed it"),
                _overpayer_rows(e.get("overpayer"), e.get("ema_as_of")) + _real_rows(e) + refunds.asked_rows(rest, e.get("ema_as_of")))
        asks, asked = own["asks"], sum(c for _n, c in own["asks"])
        send = left - asked - made
        if made:
            res["gap_cents"] = made
        if asked:
            res["insurer_asks"] = refunds.asked_of(asks)
        if asked and send <= 100 and not tb["cents"]:
            # an insurer's own money: nothing is sent, and nothing is left to do (24 Dec 2026)
            return refunds.asks_done(res, put, f"EMA shows a credit of {usd(whole)} on this claim", asks,
                                     _credit_money_rows(e, whole) + _overpayer_rows(e.get("overpayer"), e.get("ema_as_of"))
                                     + _second_said_rows(e) + _cut_rows(fx, tb))
        if (asked or made) and send <= 100:
            # the takeback EMA never posted is work, whatever the insurers paid beside it: the posting alone is listed
            refunds.no_clock(res)
            res["credit_cents"] = 0
            _size(res, tb["cents"] + made, "takeback_to_post")
            text = (f"{never_posted(tb)}: post {'them' if _takeback_many(tb) else 'the takeback'}{' again' if taken_off(tb) else ''}."
                    + (f" Another {usd(made)} of its {usd(whole)} credit is EMA's own posting: fix it too." if made else "")
                    + (" Nothing is owed back." if made and not asks else "")
                    + refunds.beside_words(asks))
            return put("work_now", "credit_unposted_takeback", text,
                       takeback_rows(fx, tb, whole) + _real_rows(e) + refunds.asked_rows(asks, e.get("ema_as_of")) + _credit_money_rows(e, whole))
        if tb["cents"] and left != whole or asked or made:
            # M1 (sweep 3, 3 Dec 2026): the list carries the money owed back, EMA's credit less the takebacks it never posted
            # (the amount these words and the next step name) and less what insurers have to ask for, never EMA's whole credit
            _size(res, send, "credit_to_return" if asked or made else "credit_after_takebacks")
        res["credit_cents"], res["goes_back"], res["patient_back"] = send, own["back"], own["patient"]
        payer = e.get("overpaid_by")
        payer = None if payer in (None, "", "check who overpaid") else payer_words(f) if payer == f.get("payer_group") else payer
        part = _takeback_part(tb, None if made else left) if tb["cents"] else ""       # (with a gap the words name what goes back)
        # #676: the patient's money goes back to them, never recouped; only a payer's part is refunded or recouped
        theirs, mine = sum(c for _n, c, _p in own["back"]), own["patient"]
        if asked and theirs:
            # the insurers whose money it is are named beside it, never as who is refunded
            back = [x for x in own["back"] if x[0]]
            payer = refunds.names_of(back) + (" and the patient" if mine else "") if back else None
        unsure = [x for x in own["back"] if x[0] and x[2] == refunds.UNKNOWN]
        # beside EMA's own posting the words name the part that goes back, never the whole credit
        his, its = (f"{usd(mine)} ", f"{usd(theirs)} ") if made else ("", "")
        head = (f"EMA shows a credit of {usd(whole)} on this claim: the patient paid {his}more than their share; refund it to them (owner)."
                if mine and not theirs and e.get("patient_share_835_cents") is not None else
                # no 835 sets the patient's share: EMA's figures name the patient, the payer's answer confirms it
                f"EMA shows a credit of {usd(whole)} on this claim: the patient paid {his}more than EMA leaves them owing (no 835 sets "
                "their share); check their share, then refund it to them (owner)." if mine and not theirs else
                f"EMA shows a credit of {usd(whole)} on this claim: the patient paid {usd(mine)} more than their share; refund it to them "
                f"(owner). An insurer paid the other {usd(theirs)} too much: check who overpaid, and what kind of plan it is."
                if mine and not payer else
                f"EMA shows a credit of {usd(whole)} on this claim: {payer} paid more than they were owed; decide the payer's refund or "
                "recoupment and refund the patient (owner)." if mine else
                # its remittances do not say what kind of plan it is, and that decides whether anything is sent
                f"EMA shows a credit of {usd(whole)} on this claim: {payer} paid {its}more than it was owed. Check what kind of plan it is. "
                + refunds.KIND_DECIDES
                if payer and unsure else
                f"EMA shows a credit of {usd(whole)} on this claim: {payer} paid {its}more than it was owed; decide refund or recoupment (owner)."
                if payer else f"EMA shows a credit of {usd(whole)} on this claim. Who paid more than they were owed is not clear: check "
                "who overpaid, then decide refund or recoupment (owner).")
        also = refunds.beside_words(asks)
        fix = f" The other {usd(made)} is EMA's own posting: fix it; nobody is owed it." if made else ""
        if fix and len(f"{head}{part}{also}{fix}{due}") > 300:
            fix = f" {usd(made)} is EMA's own posting."
        due = f"{fix}{due}"
        if tb["cents"] and len(f"{head}{part}{also}{due}") > 300:
            # the reason line is cut at 300 characters: the amounts and Medicare's date stay whole, and each payer's part of
            # the takebacks stays in the proof rows and the next step
            part = (f" Of it, {usd(tb['cents'])} {'are takebacks' if _takeback_many(tb) else 'is a takeback'} EMA "
                    + ("no longer holds" if taken_off(tb) else "never posted")
                    + ("." if made else f"; the other {usd(left)} was overpaid."))
            if len(f"{head}{part}{also}{due}") > 300:
                head, due = head + due, ""
        if also and len(f"{head}{part}{also}{due}") > 300:
            also = f" Another {usd(asked)} is an insurer's to ask for."
            if len(f"{head}{part}{also}{due}") > 300:
                head, part, also, due = head + due, part, also, ""
        rows = (_overpayer_rows(e.get("overpayer"), e.get("ema_as_of")) + _medicare_kept_rows(e) + _own_part_rows(e)
                + (_real_rows(e) or _second_said_rows(e))
                + (takeback_rows(fx, tb, whole) if tb["cents"] else _cut_rows(fx, tb))
                + refunds.asked_rows(asks, e.get("ema_as_of")))
        return put("work_now", "credit_refund", f"{head}{part}{also}{due}".rstrip(), rows)
    if sig == "SECONDARY_NOT_BILLED":
        acct = share_paid_by_account(fx)
        if acct:
            # the share was never the patient's to bill a second payer for: the spending account paid it (sweep fix 2, P3)
            res["proof"] = acct
            return put("done", acct["rule"], acct["basis"], acct["rows"])
        got = _second_payer_paid(fx)
        if got:
            res["proof"] = got
            return put("done", got["rule"], got["text"], [{"source": got["source"], "kind": "proof", "date": got.get("date"), "text": got["text"]}])
    # the payer that denied it as primary paid as secondary less than it owes for the service in that role (the owner's
    # decision 3 of 2026-11-26): what is left stays listed, that answer as its proof, until the window to dispute the
    # answer closes. The detection run works it out again each time, so a later payment of the rest closes it there
    sr = _ev(f).get("second_role")
    if isinstance(sr, dict) and int(sr.get("left_cents") or 0) > 0 and cat in MONEY:
        return _second_role_short(res, f, sr, today, put)
    # the archive rules found the payer paid this line twice: a possible overpayment to settle, never more to ask for (C05)
    if hint and (hint.get("reclass") == "overpaid" or (hint.get("possible_overpayment_cents") or 0) > 0):
        res["appeal_block"] = "credit"
        over = res["credit_cents"] = int(hint.get("possible_overpayment_cents") or 0)
        plan = _plan_on(fx, f.get("payer_name") or grp, grp, f.get("payer_kind"))
        refunds.no_clock(res)       # the item's day to appeal is for money it is owed, never for money paid too much
        if refunds.is_insurers(plan):
            # an insurer's own money: that insurer asks for it (24 Dec 2026)
            from .once import payer_label
            return refunds.asks_done(res, put, f"Its remittances pay this service twice{f' ({usd(over)} too much)' if over else ''}",
                                     [[payer_label(grp, f.get("payer_name"))[0], over]],
                                     [{"source": "835", "kind": "proof", "date": f.get("payment_date"), "text": _hint_text(hint)}])
        # Medicare's and Medicaid's day counts from the newest of its payments, the remittance that shows it
        due = refunds.due_on(plan, max((str(p.get("date") or "")[:10] for p in hint.get("proof") or [] if isinstance(p, dict)), default=""))
        words = _hint_text(hint) or "Paid twice by this payer: a possible overpayment"
        if due:
            res["deadline"], res["deadline_basis"] = due, refunds.due_basis(plan, usd(over), "the remittance that shows it")
            dated = f"{words.rstrip(' .')}. {plan.capitalize()} expects it back by {day(due)}."
            words = dated if len(dated) <= 300 else words
        return put("work_now", "possible_overpayment", words)
    if proof and not credit and proof["rule"] != "moved_to_patient_open":
        res["appeal_block"] = "paid"
        # the payments themselves when the proof lists them (they add up to its amount), else the proof's one line
        rows = list(proof.get("rows") or []) or [{"source": proof["source"], "kind": "proof", "date": proof.get("date"), "text": proof["text"]}]
        return put("done", proof["rule"], proof["text"], rows)
    # the 835 archive proves this denial settled (archive_rules, proven): the same payer paid the line before this answer of
    # a copy, the primary paid it and nothing is left of the share, or the practice voided the claim. That holds whatever
    # EMA shows beside it: a credit on the line is a refund or recoupment of the claim (its own credit item), and the line
    # settled in EMA, a billing note or the payer's receipt of the void is no work left on this denial. An item a person
    # worked in RemitWatch (a note, a fax, a packet) is decided as below: it stays listed with the proof named on it.
    if hint and hint.get("strength") == "proven" and hint.get("state_hint") == "done" and hint.get("reclass") in SETTLED_BY_ARCHIVE \
            and cat in ("denial", "bundling") and not (f.get("paid_cents") or 0) and not _worked_here(fx):
        return _archive_done(res, hint, put, credit)
    oc = paid_by_another_contractor(fx) if not _worked_here(fx) else None
    if oc:
        # K9: another Medicare contractor paid this service: nothing to ask of the one that denied it
        res["proof"], res["appeal_block"] = oc, "paid"
        return put("done", oc["rule"], oc["text"], [{"source": "835", "kind": "proof", "date": oc["date"], "text": oc["text"]}])
    if credit and not _credit_holds_all(fx):
        # the credit is on some of the item's services only (a claim denied whole, one of its services overpaid): the others'
        # money is still to get back, so the item is decided as that work, worth the services outside the credit
        # (once._beside_credit)
        res["beside_credit"], res["credit_cents"], credit = True, 0, 0
    if credit:
        res["appeal_block"] = "credit"
        left, tb = _credit_left(fx, credit)
        if tb["cents"] and not left:
            res["takeback"], res["credit_cents"] = tb, 0
            return put("work_now", "credit_unposted_takeback", _only_the_takeback(credit, "line", tb), takeback_rows(fx, tb, credit))
        res["credit_cents"], res["takeback"] = left, (tb if tb["cents"] else None)
        theirs = _insurers_on_the_line(fx) if not tb["cents"] else None
        if theirs:
            # insurers' own money, and nobody else's: nothing is left to get here and nothing to send (24 Dec 2026). The claim's
            # credit balance item carries the amount in the one total; this item adds none
            refunds.no_clock(res)
            many = len(theirs) > 1
            return put("done", refunds.INSURER_ASKS, f"EMA shows a credit of {usd(credit)} on this line: {refunds.names_of([[n, 0] for n in theirs])} "
                       f"paid more than the line was owed. Nothing to send: {'each' if many else 'it'} has to ask for it, or take it out of a later "
                       f"payment. {refunds.WHEN_IT_DOES}", _cut_rows(fx, tb))
        part = _takeback_part(tb) if tb["cents"] else ""
        return put("work_now", "credit_refund", f"EMA shows a credit of {usd(credit)} on this line: insurance paid {usd(left)} more than the "
                   f"line was owed; decide refund or recoupment (owner).{part}", _cut_rows(fx, tb))
    o = fx.get("outcome") or {}
    if o.get("outcome") == "written_off_by_policy":
        pol = (ctx.get("policy") or {}).get(o.get("pattern") or "") or {}
        return put("accepted", "policy", f"The owner's write-off policy accepts {_policy_words(o.get('pattern') or '')}"
                   + (f" (set by {pol.get('by')} on {day(pol.get('at'))})" if pol.get("by") else ""))
    # guard A (remitwatch.settled), in this order: the payer's own processing put the service on the patient's share; EMA
    # took the charge off the claim; the practice billed the date again under another code that was paid; a paper answer
    # EMA posted; a write-off a person posted in EMA after the payer's last answer; the patient paid the whole charge
    if cat in MONEY or sig in EMA_ONLY:
        from . import second_payer as P2
        got = (P2.visit_closed(fx, _work_seen(f, ev, manual)[0], put) or
               G.applied_to_share(fx, put) or G.share_already_answered(fx, put) or G.copy_on_another_claim(fx, put) or
               G.charge_reversed(fx, put) or G.recoded_on_837(fx, put) or G.paper_answer(fx, put)
               or G.staff_writeoff(fx, _work_seen(f, ev, manual)[0], today, put, lastw) or G.settled_by_patient(fx, put)
               or G.patient_side_write_off(fx, _work_seen(f, ev, manual)[0], today, put, lastw))
        if got:
            return got
        # each dollar once (remitwatch.once): the visit paid on another claim of the same day and clinician (K16)
        from . import once as O
        got = O.visit_paid_elsewhere(fx, put)
        if got:
            return got
        # guard JLM (remitwatch.stakes.decide), in this order: the global service answered a part billed again; a post-op
        # visit's resend with 24 denied again; a timely-filing denial filed late; EMA's Ready for Posting; nothing at stake
        # (what the store cannot show waits for _cant_check, after expiry). Never where the money is settled: the base's
        # settlement rules below decide those (settled_first), so a line EMA shows settled, a CO denial the patient paid
        # or a denial the 835 archive proves settled is never called lost, accepted or waiting (JLM follow-up 1)
        if not settled_first(fx, hint):
            from . import stakes
            got = stakes.decide(fx, today, put, res, past_all)
            if got:
                return got
    # a billing note read as saying the payer paid (the note reader, the owner's decision of 2 Dec 2026), written from the
    # payer's answer on (note_says_paid, below)
    said_paid = [e for e in ev if e["kind"] == "note_paid" and (e.get("date") or "") >= (f.get("payment_date") or "")]
    # sweep fix 3 (P5): the payer's own answer of this claim, since reversed, put all it allowed on the patient's share:
    # the payer owes nothing for the service, so it is the patient's while an answer that stands puts it there (done when
    # the patient paid it or a person took it off), never an appeal. (B): a second payer's denial asking for the first
    # payer's payment is worth the share it left. Both after guard A, the once rules and guard JLM (what EMA shows settled,
    # a person's write-off, the charge taken off, the service recoded, nothing at stake decide first), and never over a
    # note read as paid (a person checks EMA first) (the mend of 3 Dec 2026, review B3, B6)
    if cat in ("denial", "bundling"):
        # work or a decision already on file after the answer holds the item as today's rules for work in flight say (never
        # back on Work now for work done), at the share these rules size; Medicare's own crossover is nobody's work. Under a
        # note read as paid the two rules size the item and decide nothing: the note's state comes below, and a note's words
        # decide the next step, never what the work can bring (the second check of the mend, V5)
        seen, decided_ = _work_seen(f, ev, manual)
        held = [e for e in seen if not e.get("crossover")] + decided_
        got = ((_cob_paid_by_patient(fx, res, put) if not said_paid else None) or _reversed_share_state(fx, res, put, held, size_only=bool(said_paid))
               or _second_payer_share_state(fx, res, put, past_all, held, size_only=bool(said_paid)))
        if got:
            return got
    if reproc:
        res["appeal_block"] = "reprocessed"
    if proof and proof["rule"] == "moved_to_patient_open":
        res["appeal_block"] = "reprocessed"
        pr, left = int(proof.get("patient_cents") or 0), int(proof.get("patient_open") or 0)
        ask = left if 0 < left < pr else pr
        share = f" ({usd(pr)})" if pr else ""
        if ask and f.get("payer_kind") != "medicaid":
            # worth what the bill asks: the share, at most what EMA shows still open (sweep 3's judges: a $4.95 share with $0.67
            # open was listed and ranked at the denial's $156.64). A Medicaid member is not billed beyond the copay (the step).
            # Sized before the bill is put, so EMA's reading of the patient's side weighs what it asks (patient_side_in_ema)
            _size(res, ask, "patient_open")
        rows_ = [{"source": "835", "kind": "proof", "text": proof["text"]}]
        if not _ema_line_totals(fx)["n"] and not _covered(ctx, f.get("service_date")):
            # with no EMA line and no report that covers the visit nobody can see here whether the patient has paid the practice since:
            # its dollars show, never a bill on a guess (as a service the payer put on the patient, below; the read of 29 Dec 2026). Only a
            # payment sent to the patient comes here without EMA's line: a share put on them is open only where EMA's line says so
            why = "no EMA report covers the visit" if ctx.get("prod_as_of") else "no EMA Production report is on file"
            if res.get("size_cents") is not None:
                res["size_by"] = SENT_SIZE              # (the same dollars whoever holds them, never the refusal's price)
            return put("cant_check", "cant_check_patient", _fit(
                f"Whether the patient paid the practice cannot be seen: {proof['text']}, and {why}. Look for the patient's payment in EMA first",
                f"Whether the patient paid the practice cannot be seen: {proof['text']}, and {why}"), rows_)
        if never_billed_the_payers_part(f, proof) and f.get("payer_kind") == "medicare":
            res["size_by"] = SENT_SIZE
            if proof.get("pat_paid") is not None and proof["pat_paid"] <= 0:        # (EMA's own line answers what the biller would look for)
                return put("work_now", SENT_TO_PATIENT_RULE, _fit(
                    f"{proof['text']}. EMA shows no payment by the patient for it: the practice manager decides whether to ask them",
                    f"{proof['text']}. EMA shows no payment by the patient for it"), rows_)
            return put("work_now", SENT_TO_PATIENT_RULE, _fit(
                f"{proof['text']}. Find the patient's payment for it in EMA: Medicare's part is not the patient's to pay",
                f"{proof['text']}. Find the patient's payment for it in EMA"), rows_)
        return put("work_now", "bill_patient", f"{proof['text']}: " + (f"bill the patient the {usd(ask)} still open (their share was {usd(pr)})"
                                                                      if ask < pr else f"bill the patient their share{share}"), rows_)
    fwd = _forwarded(fx)
    if fwd and cat in MONEY:
        follow = _add(fwd["date"], FORWARD_WAIT_DAYS)
        basis = f"Forwarded to {fwd['carrier']} on {day(fwd['date'])}"
        if follow and follow >= today:
            res["appeal_block"] = "waiting"
            return put("waiting", "forwarded", basis + f": expect its payment; check on {day(follow)} if none comes", follow=follow)
        if past_all:
            return expired(basis + "; nothing came from it")
        tot = _ema_line_totals(fx)
        carrier_835 = (ctx.get("group_last_835") or {}).get(_grp_kind(fwd["carrier"])[0]) if fwd.get("carrier") else None
        if not carrier_835 and not (tot["n"] and _covered(ctx, f.get("service_date"))):
            why = ("EMA's Production reports do not cover this date of service" if ctx.get("prod_as_of") else "no EMA Production report is on file")
            return put("cant_check", "cant_check_carrier", f"{basis}: no 835 from {fwd['carrier']} is on file and {why}, so no source can "
                       f"show whether it paid. Check {whose(fwd['carrier'])} portal or EMA by hand", follow=follow)
        put("work_now", "forwarded_late", basis + f": nothing has come by {day(follow)}; ask {fwd['carrier']} for it", follow=follow)
        return silence.mark(res, "forwarded_late", follow, basis)
    # the corrected claim paid the service on a check EMA posted to it, short of the payer's rate for the item (the owner's
    # order of 8 Dec 2026; at the rate paid_proof closed it above): the rest stays listed, sized to it, that payment its
    # evidence, before EMA's settled line would ask a person to find which payer paid. Work or a decision on file since the
    # corrected claim's answer is decided below as any work and decision is, worth the rest; the payer that paid is known,
    # so EMA's settled line is no question of which payer paid
    short = None
    if cat in ("denial", "bundling"):
        cc = paid_on_corrected_claim(fx)
        if cc and not cc["full"]:
            got = _corrected_short(res, fx, cc, today, put, _corrected_held(cc, *_work_seen(f, ev, manual)))
            if got:
                return got
            short = cc
    # a claim no payer answered that EMA holds only on the patient's side, with no claim, and the patient paid it (the list
    # fix of 11 Dec 2026): settled by the patient, as the claim whose EMA line the patient closed is just below
    ps = paid_on_patient_side(fx) if short is None else None
    if ps and ps["credit"] > 100:
        # the patient paid more than the charge there: no payer owes the claim, and the patient may be owed the difference
        # back. A check of the patient's account (refund or apply the credit), at $0 from the payer, never closed with the
        # credit in one proof row only (the review of 11 Dec 2026, F6)
        _size(res, 0, PATIENT_CREDIT_SIZE)
        refunds.no_clock(res)       # no payer's window is a day for the patient's own money
        # (a basis is cut at 300 characters: the step first, then what EMA holds)
        text = (f"A credit of {usd(ps['credit'])} on the patient's side: refund it or apply it to another balance. EMA holds "
                f"{ps['what']} on the patient's side only, with no claim: payments {usd(ps['paid'])}"
                + (f" and {usd(ps['adjusted'])} taken off" if ps["adjusted"] else "")
                + f", against the {usd(ps['charge'])} charge; no payer answered this claim, and none owes it")
        return put("work_now", PATIENT_SIDE_CREDIT_RULE, text, ps["rows"])
    if ps:
        res["proof"], res["appeal_block"] = ps["proof"], "paid"
        return put("done", PATIENT_SIDE_RULE, ps["text"], ps["rows"])
    # EMA shows the line settled with money on it while the denying payer paid nothing and no rule proves who paid
    if short is None and cat in ("denial", "bundling") and _outside_credit(fx) is not fx:
        res["beside_credit"] = True     # worth the services outside the credit (once._beside_credit), an insurer's or the patient's
    se = settled_in_ema(fx) if short is None else None
    if se:
        res["settled"] = se
        if se["kind"] == "patient_paid" and _patient_paid_may_settle(fx):
            text = (f"Settled by the patient: EMA shows {usd(se['pat'])} paid by the patient and the line closed, and no payer answered "
                    "this claim; a payment from the payer now would go back to the patient")
            if se.get("why") == "zero_posted":
                grp_ = payer_words(f)
                parts = ([f"{usd(se['pat'])} paid by the patient"] if se["pat"] else []) + ([f"{usd(se['adj'])} taken off their balance"] if se.get("adj") else [])
                text = (f"Settled with the patient: EMA posted {whose(grp_)} answer on {day(se['zero'].get('on'))} at $0 and left "
                        f"{usd(se['pat'] + (se.get('adj') or 0))} on the patient, the payer's usual price ({' and '.join(parts)}); "
                        + (f"the {usd(se['open'])} still open is the contract's reduction, which nobody posted" if se.get("open") else "nothing is open"))
            pr = {"rule": "patient_paid_no_answer", "cents": 0, "date": None, "payer": None, "source": "production", "text": text}
            res["proof"], res["appeal_block"] = pr, "paid"
            return put("done", "patient_paid_no_answer", text, [{"source": "production", "kind": "proof", "text": text}])
        if se["kind"] == "patient_pr":
            paid = (f"EMA shows {usd(se['pat'])} paid by the patient and {usd(se['adj'])} taken off the patient's balance, and the line closed"
                    if se.get("adj") else f"EMA shows {usd(se['pat'])} paid by the patient and the line closed")
            text = {"later_pr": f"Settled by the patient: the payer's later answer of {day(se.get('date'))} put this service on the patient "
                                f"({se.get('pr')}), and {paid}",
                    "duplicate": f"Settled by the patient: {paid}; this denial ({_carcs_text(fx)}) repeats a claim the payer already answered",
                    "visit_share": f"Settled by the patient: {paid}. That is this visit's own copay or deductible: the payer's answer of "
                                   f"{day(se.get('date'))} left {usd(se.get('share'))} to the patient on {se.get('codes')} and refused only "
                                   f"{se.get('refused')}, so nothing goes back",
                    "ema_price": f"Settled by the patient: {paid}. After the payer's denial ({_carcs_text(fx)}), EMA holds its answer of "
                                 f"{day(se.get('date'))}, not on a remittance here: {usd(se.get('down'))} written down by contract, "
                                 "exactly that left to the patient, so nothing goes back",
                    "first_share": f"Settled by the patient: {paid}. That is what {se.get('first')} left to them on {day(se.get('date'))} "
                                   f"({usd(se.get('share'))}), so nothing is left for {payer_words(f)} to pay",
                    "oa": f"Settled by the patient: {paid}; the payer's answer ({_carcs_text(fx)}) put nothing on the practice"}.get(
                se.get("why") or "", f"Settled by the patient: {paid}, and the payer put this service on the patient ({_carcs_text(fx)})")
            pr = {"rule": "moved_to_patient", "cents": 0, "date": se.get("date"), "payer": None, "source": "production", "text": text}
            res["proof"], res["appeal_block"] = pr, "paid"
            return put("done", "moved_to_patient", pr["text"], [{"source": "production", "kind": "proof", "text": pr["text"]}])
        if se["kind"] == "patient_co":
            # the patient's own money, never money a payer owes: off the billers' list, on the refunds list at what they paid, with
            # no payer's window as its day (24 Dec 2026, remitwatch.refunds; until then 'appeal it, or refund the patient')
            res["appeal_block"] = "patient_paid"
            _size(res, se["pat"], PATIENT_PAID_SIZE)
            refunds.no_clock(res)
            more = f"{usd(se['pat'])} beyond the {usd(se['share'])} the payer left to them," if se.get("share") else usd(se["pat"])
            return put("work_now", "patient_paid_co", f"The patient paid {more} for a service the payer's denial ({_carcs_text(fx)}) puts on "
                       f"the practice. {refunds.PATIENT_AGREED}")
        if past_all:
            return expired(f"EMA shows this line settled: insurance paid {usd(se['ins'])}, {usd(se['open'])} open")
        res["appeal_block"] = "settled_in_ema"
        return put("work_now", "settled_in_ema", settled_question(se))
    # a billing note read as saying the payer paid (said_paid, above): a note's words never close an item, only a payment on
    # file does, and the rules above found none. A person checks EMA before any other work (no appeal goes in bulk)
    if said_paid and (cat in MONEY or sig in EMA_ONLY):
        res["appeal_block"] = "note_paid"
        return put("work_now", "note_says_paid", NOTE_PAID_WORDS, [max(said_paid, key=lambda e: e.get("date") or "")])
    # the work seen on the item (RemitWatch's own marks only when no person set the item back to To do since)
    work_ev, decided = _work_seen(f, ev, manual)
    if sig == "SECONDARY_NOT_BILLED":
        # only work that reached the second payer counts: the first payer answering again is not that work
        second = _ev(f).get("second_payer")
        work_ev = [e for e in work_ev if e["kind"] in ("secondary", "sent", "fax", "call", "billed", "note", "follow_up")
                   or (e["kind"] == "resubmitted" and second and _same_payer(e.get("payer_group"), second))
                   or (e.get("action") and (e.get("date") or "") >= (f.get("payment_date") or ""))]
    if decided and (cat in MONEY or sig in EMA_ONLY):
        d = max(decided, key=lambda e: e.get("date") or "")
        dday = str(d.get("date") or "")[:10]
        # work after the decision reopens it; Medicare's own crossover is nobody's work, so it never does (review 2). A
        # person's To do on or after it (the drawer's Reopen) is that person's newer decision: worked as any item is
        todo = max((_pday(e["at"]) for e in manual if e.get("to") == "open"), default="")
        if not [e for e in work_ev if (e.get("date") or "") > dday and e["kind"] not in ("note", "follow_up")
                and not e.get("crossover")] and not (todo and dday and todo >= dday):
            return _decided(res, fx, d, ev, today, deadline, lastw_, put)
    if sig == "SECONDARY_NOT_BILLED":
        # the second payer answered though its answer brought this line no money, or EMA lists a claim to it that no claim file
        # shows was sent (the read of 24 Dec 2026): decided on that, never as "never billed"
        from . import second_payer
        got = second_payer.answered(res, fx, work_ev, today, put, past_all) or second_payer.not_sent(res, fx, work_ev, put, past_all)
        if got:
            return got
    if sig == "SECONDARY_NOT_BILLED" and not [e for e in work_ev if e["kind"] not in ("note", "follow_up")]:
        # P3 (the sweep): EMA's A/R shows the share on the second payer's own claim, Payment Pending: billed, it waits for
        # that payer's answer, then is a follow-up with it (settled.second_pending_in_ema). Work on file decides as before
        got = G.second_pending_in_ema(fx, work_ev, today, put, lost=lambda row: _past_every_window(res, fx, row, today))
        if got:
            return _second_nothing_due(res, fx, got, put)
        if not work_ev and not past_all and not second_payer.rejected_on(fx):       # (billed, and rejected: work at once)
            got = second_bill_wait(res, fx, today, deadline, put)
            if got:
                return got
    # (the day the A/R first showed the newest claim to another payer: work seen before it, a claim sent again to the payer that refused
    # it once more, say, is not what the item waits on; what a person marked in RemitWatch decides always)
    made = max((str(e["date"]) for e in G.new_claim_work(fx)), default="")
    if cat in ("denial", "bundling") and not [e for e in work_ev if e["kind"] not in ("note", "follow_up") and (
            e["source"] == "remitwatch" or str(e.get("date") or LAST_DAY)[:10] >= made)] \
            and not (hint and hint["state_hint"] == "done" and hint.get("strength") == "proven" and not credit):
        # #706 (a): the answer said another payer is the one to bill, and EMA's A/R shows a new claim for the service to
        # another payer as the one that pays first, Payment Pending: the denial's work is on file, so it waits on that payer,
        # then is a follow-up with it (settled.new_claim_pending_in_ema; due two weeks before the deadline at the latest, as
        # _follow's: margin_cap). Work on file decides as before, and so does a settlement the 835 archive proves (below)
        got = G.new_claim_pending_in_ema(fx, work_ev, today, put, lost=lambda row: _past_every_window(res, fx, row, today),
                                         deadline=deadline)
        if got:
            return got
    if work_ev and hint and hint["state_hint"] == "done" and hint.get("strength") == "proven" and not credit and not f.get("shortfall_cents"):
        # the archive proves the payer's later answer settled the line, and nothing of it is owed (the item is worth $0.00): the claim
        # somebody sent again got that answer, so no work is left on it (it stood on Work now with "work its answer", at nothing)
        return _archive_done(res, hint, put)
    if work_ev and (cat in MONEY or sig in EMA_ONLY):
        # sweep fix 3 (D): the only work is Medicare's own crossover, after Medicare's own newest answer paid nothing and
        # denied the service: the other payer's answers to that crossover are no work, and the item is decided on Medicare's
        # own answer and windows. Once they have all closed it expired (while one is open, _follow works it as Medicare's
        # own denial, medicare_open)
        known = [e for e in work_ev if e["kind"] not in ("note", "follow_up")]
        moot = crossover_moot(fx) if past_all and known and all(e.get("crossover") for e in known) else None
        if moot:
            basis = (lastw_ or {}).get("basis") or dbasis
            return expired(moot["lead"], moot["rows"] + [
                {"source": "codes", "kind": "window", "date": lastw,
                 "text": f"Medicare's last window closed on {day(lastw)}" + (f" ({_short_label(basis)})" if basis else "")}])
    if work_ev and (cat in MONEY or sig in EMA_ONLY) and not [e for e in work_ev if e["kind"] not in ("note", "follow_up")]:
        was = dict(res)
        got = _note_or_follow(res, fx, work_ev, today, put, expired, past_all)
        if got.get("rule") not in ("note_unread", "follow_up_due", NOTHING_SENT_RULE) or not _the_surgerys_own(fx):
            return got
        # a visit the surgery's own payment holds is owed nothing, whatever a note nobody has read says and though a follow-up day has
        # passed with nothing sent since: it is closed below with its proof and the note beside it (24 Dec 2026)
        res.clear()
        res.update(was)
        beside, work_ev = work_ev, []
    if work_ev and (cat in MONEY or sig in EMA_ONLY):
        known = [e for e in work_ev if e["kind"] not in ("note", "follow_up")]
        fus = [e for e in work_ev if e["kind"] == "follow_up"]
        ema_follow = max((e.get("follow_up") or "" for e in fus), default="") or None
        # work with a known date first: an undated note or action (dated only by the first report that showed it) most
        # often records the same work a payer's received date or a person's mark dates exactly
        # a crossover is Medicare's own act, nobody's work: the item's own work (a note, a call, a redetermination) comes
        # first, and the crossover is the work only when nothing else is known
        if not past_all and likely_paid_hint(hint) and all(e.get("crossover") for e in known):
            # the archive found a payment this service probably had already (orchestrator decision 4: a likely payment is
            # checked first, never appealed in bulk), and the only work is Medicare's own crossover, nobody's: the check comes
            # first, as with no crossover at all (review 2, saved-1)
            res["appeal_block"] = "likely_paid"
            return put("work_now", "check_first", _hint_text(hint) or "The 835 archive shows it was probably paid already")
        mine = [e for e in known if not e.get("crossover")] or known
        dated = [e for e in mine if e.get("dated_by") != "first_report"]
        last = max(dated or mine, key=lambda e: (e.get("date") or "", e["source"]))
        # K7, K4: a person's work first shown on a report after the dated work (its own date unknown: the report dates it)
        # holds the item as long as it would hold on its own: the later of the app's follow-up and the person's
        later = [e for e in mine if e.get("dated_by") == "first_report" and (e.get("date") or "") > (last.get("date") or "")
                 and _WORK_FAMILY.get(e["kind"]) != _WORK_FAMILY.get(last["kind"])]
        work = {"appeal": "appeal", "records": "records", "reprocess": "reprocess", "corrected": "corrected", "resubmitted": "resubmitted",
                "secondary": "secondary", "call": "call", "sent": "sent", "fax": "fax", "billed": "secondary"}.get(last["kind"], "appeal")
        text = last["text"]
        if all(e.get("dated_by") == "first_report" for e in known) and past_all:
            pending = _pending_action(fx)
            if not pending:
                return expired(f"{last['text']}; nothing shows that work was done in time or is still pending", [last])
            # P1 (the sweep): a corrected claim the action names that the 837s show never reached the payer after its
            # answer, or that the payer answered, is no work at the payer: lost, with the 837s as proof (a follow-up date a
            # person set in EMA that is still ahead keeps it, as any person's work does)
            lost = (correction_lost(fx, known, lastw, (lastw_ or {}).get("basis") or dbasis, today)
                    if not (ema_follow and ema_follow >= today) else None)
            if lost:
                res["appeal_block"] = None
                res["closed_on"], res["closed_basis"] = lastw, (lastw_ or {}).get("basis") or dbasis
                res["work"] = lost["work"]
                return put("expired", "work_unanswered_expired", lost["basis"], lost["rows"])
            # a reprocessing request the payer's reprocessing answered (the item's own answer), whose follow-up date came and
            # went while a window was open: lost to the deadline, never a call a year on (the judge's reads of 11 Dec 2026)
            got = (reprocess_answered(fx, known, pending, lastw)
                   if not (ema_follow and ema_follow >= today) else None)
            if got:
                res["appeal_block"] = None
                res["closed_on"], res["closed_basis"] = lastw, (lastw_ or {}).get("basis") or dbasis
                res["work"] = got["work"]
                if got["owed_back"]:
                    res["owed_back"] = got["owed_back"]
                return put("expired", "reprocess_answered_expired", got["basis"], got["rows"])
            # EMA's claim action still shows the work at the payer, and no answer to it is on file: follow it up, never
            # expire it while it may be pending
            text = f"{last['text']}; EMA's claim action still shows '{pending}' and every window has closed (the last on {day(lastw)})"
        na = last.get("new_answer") if sig == "SECONDARY_NOT_BILLED" and last.get("kind") == "secondary" else None
        if na and not _payer_answers_after(fx, na["date"], [last.get("payer_group")], only=True):
            # P4 (the sweep): the first payer answered again after the bill to the second payer went, and the patient's share
            # changed: the second payer holds the old answer. Work now: send it the new one (never 'never billed')
            to = last.get("payer_group") or "the second payer"
            res["work"], res["appeal_block"] = last, "call"
            first = first_words(f, "the first payer")
            rows_ = [last, {"source": "835", "kind": "answer", "date": na["date"],
                            "text": f"answer of {day(na['date'])}: the patient's share {usd(na['share_cents'])}, was {usd(na['was_cents'])}"}]
            shut = _past_every_window(res, fx, last, today)
            if shut:
                # the mend of 3 Dec 2026: once the item's windows and the second payer's own limit for the claim have closed,
                # nothing came from that payer since the new answer: lost to the deadline, as any follow-up (never work now
                # for years)
                res["appeal_block"] = None
                res["closed_on"], res["closed_basis"] = shut
                return put("expired", "work_unanswered_expired", f"Too late to send {to} the new answer: the last window closed on "
                           f"{day(shut[0])}, lost to the deadline; nothing came from {to} after {first} answered again on "
                           f"{day(na['date'])} (the patient's share now {usd(na['share_cents'])}, was {usd(na['was_cents'])}), and its "
                           f"bill of {day(last['date'])} carries the old answer", rows_ + [_window_row(*shut)])
            return put("work_now", "second_needs_new_answer", f"The second payer needs the new answer: billed to {to} on {day(last['date'])} "
                       f"(837 claim file), then {first} answered again on {day(na['date'])} and the patient's share is now "
                       f"{usd(na['share_cents'])} (it was {usd(na['was_cents'])}); send {to} that new answer", rows_)
        got = _follow(res, fx, ev, last.get("date"), work, text, today, deadline, confirmed=bool(last.get("confirmed")),
                      conflict="", person=False, put=put, ev_row=last, ema_follow=ema_follow, later=later)
        if sig == "SECONDARY_NOT_BILLED" and work in ("secondary", "sent", "fax"):
            return _second_nothing_due(res, fx, got, put)
        return got
    if hint and hint["state_hint"] == "done" and hint.get("strength") == "proven" and not credit:
        tot = _ema_line_totals(fx)
        if _worked_here(fx) and cat in ("denial", "bundling") and tot["n"] and tot["balance"] <= 0 and tot["ins_paid"] > 0:
            # a person's note, fax or packet is on the item, and EMA shows its line settled with an insurer's money: it stays
            # listed with the proof named, for that person to close (the payment is no longer a question of its own:
            # settled_in_ema reads who paid from the remittances)
            res["appeal_block"] = "paid"
            return put("work_now", "settled_in_ema", _hint_text(hint, 190) + ". Someone worked this item here: check it, then close it as Paid",
                       [{"source": r.get("source") or "835", "kind": r.get("kind") or "proof", "date": r.get("date"), "text": r.get("text")}
                        for r in hint.get("proof") or [] if r.get("decisive")])
        return _archive_done(res, hint, put)
    if hint and hint["state_hint"] == "waiting":
        since = max((str(r.get("date") or "")[:10] for r in hint.get("proof") or [] if r.get("date")), default="") or f.get("payment_date")
        follow = _add(since, _wait_of(fx, "claim", None)) if since else None
        basis = _hint_text(hint) or "The payer reversed its answer and has not answered again"
        if past_all and not (follow and follow >= today):
            # P: no new answer came, and every window of the item has closed: lost to the deadline
            return expired(basis)
        if follow and follow >= today:
            res["appeal_block"] = "waiting"
            return put("waiting", "archive_waiting", basis + f"; check on {day(follow)} if no new answer comes", follow=follow)
        put("work_now", "follow_up_due", basis + f"; no new answer by {day(follow)}: ask the payer where it stands", follow=follow)
        return silence.mark(res, "follow_up_due", follow, basis)
    # a patient-group denial (the owner's decision 2 of 2026-11-26): the payer put the service on the patient, so the work is
    # billing the patient, which no payer's window closes (as a payer's reprocessing to the patient's share, above)
    if _asked_of_the_patient(fx):
        share = patient_share(fx)
        if share["patient_paid"] >= share["cents"] > 0:
            # (whatever it asked, the patient paid the practice all the payer put on them: nothing is left to get)
            res["patient_share"] = share
            return _paid_by_the_patient(res, share, put)
    if patient_denial(f) or G.claim_on_patient(fx):
        # a visit taken for a routine exam though its own claim names a problem, while the payer still takes it again (2 Jan 2027: Medicare Kentucky
        # had refused all 73 visits billed with counselling first, and paid or allowed every one sent again with the problem first). A second
        # insurer that followed the refusal, and what EMA's posting rule wrote off, are nobody's decision on it
        from . import answer_steps
        goes.update(answer_steps.exam_again(fx, today) or {})
        # decision 2's follow-ups (fx-people): a next payer that put the service on the practice settles it (done, its
        # answer the proof); a Medicaid member's missing referral is fixed with the plan, never billed (below)
        settled = next_payer_settled(fx) if not goes else None
        if settled:
            res["proof"] = settled
            return put("done", settled["rule"], settled["text"], [{"source": "835", "kind": "proof", "date": settled["date"],
                                                                   "text": settled["text"]}])
        share = patient_share(fx)
        if share["cents"] > 0:
            res["patient_share"] = share
            got = G.patient_share_written_off(fx, share["cents"], put, work_ev)
            if got:
                return got
            if share["patient_paid"] >= share["cents"]:
                return _paid_by_the_patient(res, share, put)
            res["appeal_block"] = "bill"
            words = ", ".join(sorted({f"{g}-{c}" for g, c, _a in share["pr"]})) or f"PR-{f.get('carc')}"
            member = referral_member(fx)
            if member == "yes":
                # never billed: the work is a corrected claim with a retroactive referral, which the plan's windows close
                lead = (f"{payer_words(f, 'The payer')} put this service on the patient ({words}: no referral on file), but "
                        "the member is on a Medicaid plan, whose payment is payment in full: never a bill to the patient")
                if past_all:
                    return expired(lead)
                # worth what the plan pays once the referral is on the claim (its rate, archive rule 8's evidence), never the
                # charge it put on the member: the work is with the plan, as detect._payer_work_size sizes a patient-group
                # denial whose work is with the payer (the judge's reads of 11 Dec 2026)
                rate = int(_ev(f).get("payer_rate_cents") or 0)
                if rate > 0:
                    _size(res, min(rate, share["cents"]), MEDICAID_REFERRAL_SIZE)
                return put("work_now", "bill_patient_denial", lead + "; get a retroactive referral and send it to the plan")
            lapse = [c for _g, c, _a in share["pr"]]
            took = takeback_not_posted(fx, share)
            if took:
                res["takeback"] = took
            from . import second_payer
            behind = None if took else second_payer.unasked(fx)
            if lapse and all(c in COVERAGE_LAPSE_CODES for c in lapse) and not took and not G.covering_payer(fx) and not behind:
                # the owner's decision of 7 Dec 2026: no coverage on the date is the patient's, and nothing can be recovered
                # from a payer; EMA bills the patient as any patient balance. Never Work now and never "can't check" (no
                # payer is asked anything). A plan EMA holds as the claim's primary payer still gets the claim (below)
                text = (f"{payer_words(f, 'The payer')} said the patient had no coverage on the date of service ({words}, "
                        f"{usd(share['cents'])}): the patient owes it, and EMA bills it as any patient balance; nothing to recover "
                        "from a payer")
                res["proof"] = {"rule": "patient_no_coverage", "cents": 0, "date": f.get("payment_date"),
                                "payer": f.get("payer_group"), "source": "835", "text": text}
                res["appeal_block"] = "patient_no_coverage"
                # sized at what the payer put on the patient, as a bill to the patient is (never the denial's modelled rate):
                # the money the item is about, moved to the patient
                _size(res, share["cents"], "patient_share")
                return put("done", "patient_no_coverage", text,
                           [{"source": "835", "kind": "proof", "date": f.get("payment_date"), "text": text}] + first_payer_proof(share))
            if not _ema_line_totals(fx)["n"] and not _covered(ctx, f.get("service_date")):
                # RemitWatch sees the patient's side of a service only on EMA's line for it. With no line and no Production
                # report covering the date of service it cannot tell whether the patient paid, was billed or had the share
                # written off: a can't-check with its dollars (the owner's rule 3), never a bill on a guess. A person checks
                # the patient's account in EMA, then presses Billed the patient or Done. Its age is not decided here: the
                # payer's windows never close a patient's share, and an age limit is the owner's call
                why = ("EMA's Production reports do not cover this date of service" if ctx.get("prod_as_of") else
                       "no EMA Production report is on file")
                return put("cant_check", "cant_check_patient", f"{payer_words(f, 'The payer')} put this service on the patient "
                           f"({words}, {usd(share['cents'])}), but {why}, so RemitWatch cannot see whether the patient paid it, was "
                           "billed or had it written off: check the patient's account in EMA before billing")
            ask = (f"the {usd(share['left'])} left (EMA shows {usd(share['patient_paid'])} of {usd(share['cents'])} paid by the patient)"
                   if share["patient_paid"] > 0 else usd(share["cents"]))
            if member == "unclear":
                return put("work_now", "bill_patient_denial", f"{payer_words(f, 'The payer')} put this service on the patient "
                           f"({words}: no referral on file), and its remittance does not say whether the member's plan is a "
                           f"Medicaid plan: check the member's coverage before any bill goes out (a Medicaid member is never "
                           f"billed for it; any other member is billed {ask})")
            cover = G.covering_payer(fx)
            if cover:
                # J: the claim went to a plan that no longer covered the patient while EMA holds the plan that did: that plan
                # is billed, never the patient (rule 8 bills the patient only when no payer covered the day)
                res["appeal_block"] = "cob"
                end, ebasis, stated = G.payer_limit(fx, cover)
                if stated and end and today > (_add(end, EXPIRE_GRACE_DAYS) or end):
                    # ... inside that plan's own limit: once it closed, the claim can no longer reach it (lost). The denying
                    # plan's own windows keep nothing open: the work was never a dispute with the plan that did not cover.
                    # Only a limit the plan's own rule states: the common limit guessed for a plan the table does not know
                    # (a federal employee plan runs to the end of the next year) never makes a claim a loss
                    res["closed_on"], res["closed_basis"] = end, ebasis
                    return put("expired", "expired", f"{cover_said(f, lapse, words)} while EMA holds {cover} as the claim's primary payer, and the last "
                               f"day to send the claim to {cover} was {day(end)} ({_short_label(ebasis)}), with no bill to it on file")
                from .answer_steps import send_by, sent_to
                by = send_by(f, fx, today)
                if sent_to(fx, cover):
                    # the refused claim itself went to the plan EMA holds, and its processor answered (the read of 24 Dec 2026)
                    return put("work_now", "rebill_covering_payer", f"{cover_said(f, lapse, words)}, and the claim had gone to {cover}, the only plan "
                               "EMA holds: find the plan that was active that day and bill it; do not bill the patient while another payer covered the day")
                return put("work_now", "rebill_covering_payer", f"{cover_said(f, lapse, words)}, but EMA holds {cover} as the claim's primary payer: send "
                           f"the claim to {cover} inside its filing limit" + (f" ({day(by['date'])})" if by and by["own"] else "")
                           + "; do not bill the patient while another payer covered the day")
            if behind and lapse and all(c in on_patient.NOT_ITS_MEMBER for c in lapse):
                # the same where EMA holds that other plan as the patient's second insurer, which has not answered: with no cover from the
                # first one it is the plan to bill (1 Jan 2027: 9 of 11 such visits were paid by it). One the first payer sent the claim on to
                # has its usual days to answer
                res["appeal_block"] = "cob"
                wait = second_payer.sent_on_wait(fx, today)
                if wait:
                    return put("waiting", second_payer.SENT_ON, wait[0], [wait[1]], follow=wait[2])
                return put("work_now", "rebill_covering_payer", f"{cover_said(f, lapse, words)}, and EMA holds {behind['name']} as the patient's second "
                           "insurer, which has not answered: find out whether it covered the day and send it the claim; do not bill the patient before "
                           "it has answered")
            # the item is worth what the bill asks: the share less what EMA shows the patient paid, never the denial's whole
            # dollars nor the payer's rate (sweep 3's judges: the list and the ranking showed one figure, the step another)
            _size(res, share["left"], "patient_share")
            first = first_payer_text(share)
            held = (f"; EMA still shows the {usd(took['cents'])} it took back" + (f" on {day(took['on'])}" if took.get("on") else "")
                    + ": post that first") if took else ""
            before = ask_before_bill(fx, share)
            said = (f"{payer_words(f, 'The payer')} " + ("took this visit as a routine exam" if (before or {}).get("ask") == "diagnoses" else
                                                                 "put this service on the patient") + f" ({words}): {bill_words(before, ask)}")
            got = put("work_now", "bill_patient_denial", said + held + (f", {first}" if first else ""), first_payer_proof(share))
            # (the first payer sent the claim on to a second insurer: that insurer answers first, unless EMA has settled it)
            wait = second_payer.sent_on_wait(fx, today) if got.get("work_state") == "work_now" else None
            if wait and (before or {}).get("ask") == "diagnoses":
                # a problem visit refused as a routine exam (PR-49): its diagnoses are looked at now, whoever answers next (the read of
                # 24 Dec 2026); only the bill to the patient waits for that insurer
                res["bill_after"] = {"to": wait[3], "by": wait[2]}
                return put("work_now", "bill_patient_denial", f"{said} once {wait[3]} has answered (by {day(wait[2])})", [wait[1]])
            return put("waiting", second_payer.SENT_ON, wait[0], [wait[1]], follow=wait[2]) if wait else got
    # past every window: nothing can be recovered (no grace in the work queue)
    if past_all and (cat in MONEY or sig in EMA_ONLY):
        return expired()
    # the archive rules found a payment the archive cannot prove pays this service: check it before anything else
    # (orchestrator decision 4: a 'likely' done never closes an item, and it is never appealed in bulk)
    if likely_paid_hint(hint):
        res["appeal_block"] = "likely_paid"
        return put("work_now", "check_first", _hint_text(hint) or "The 835 archive shows it was probably paid already")
    # no source can show the answer
    cc = _cant_check(fx, today)
    if cc:
        return put("cant_check", cc[0], cc[1])
    again = corrected_denied_again(fx) if cat in ("denial", "bundling") else None
    from . import surgery_package
    # (a person's To do on it, or their Started, put it back on the list: it stays there, with what to check)
    put_back = _put_back(fx)
    pack = surgery_package.of(f) if not put_back else {}
    pack = pack if pack.get("closes") else {}
    if again and not pack:
        # the practice's corrected claim (or the claim sent again) was the work, and the item's own answer denied it again the
        # same way: worked, the denial upheld. A person decides whether to dispute it (route_of: decide), never "nobody has
        # worked it" nor the same fix again (the judge's reads of 11 Dec 2026)
        res["again"] = {k: v for k, v in again.items() if k != "rows"}
        text = _fit(f"The {again['what']} of {day(again['sent'])} was denied again the same way on {day(again['answer'])} "
                    f"({', '.join(again['codes'])}), as {grp or 'the payer'} first denied it on {day(again['first'])}: worked, and the "
                    "denial upheld. A person decides whether to dispute it",
                    f"The {again['what']} of {day(again['sent'])} was denied again the same way on {day(again['answer'])}: worked, and "
                    "the denial upheld. A person decides whether to dispute it")
        return put("work_now", CORRECTED_AGAIN_RULE, text, again["rows"])
    # (a claim sent again and refused again the same way was answered: nothing is at the payer to wait for)
    touched = _touched(fx, res, today, put) if not (pack and again) else None
    if touched is not None:
        return touched
    if pack:
        # refused as part of a surgery, and the claim's own word makes the visit that surgery's (surgery_package._closes): aftercare
        # inside its follow-up period, or the decision for a small procedure. Nothing is owed; the item says how a person puts it
        # back when the note shows another problem. A visit that only names what the surgery treated stays open below, whatever
        # planned that surgery before: insurers paid 277 of 709 of them later (30 Dec 2026)
        res["appeal_block"] = "decided"
        return put("done", surgery_package.RULE, surgery_package.basis(f, pack), surgery_package.rows(f, pack) + ((again or {}).get("rows") or []) + beside)
    late = res.get("late_window")
    if late and late.get("ended"):
        return put("work_now", "open_late" if late.get("had_it") else usual_limit.RULE, f"{usual_limit.said(late)} " + _open_basis(fx, late=True))
    if late:
        return put("work_now", "open_late", f"Past its deadline of {day(own_last)}, but {late['what']} is open until {day(late['date'])} "
                   f"({_short_label(late['basis'])}): " + _lower(_open_basis(fx, late=True)))
    if deadline and today > str(deadline)[:10] and res["legal_deadline"] and res["legal_deadline"] >= today:
        # past the date shown and inside the payer's own last day (VA Community Care's 12 months beside the 90 days nobody
        # has confirmed): the words name the day still open, never the one gone (catch-up review D's 14 VA items)
        return put("work_now", "open", _open_basis(fx, act_by=res["legal_deadline"]))
    return put("work_now", "open", _open_basis(fx))


def _decided(res: dict, fx: dict, d: dict, ev: list, today: str, deadline: str | None, lastw_: dict | None, put) -> dict:
    """P2 (the sweep of 2 Dec 2026): EMA's billing note records a person's decision not to appeal, written from the payer's
    answer on, with no work, send or To do since. That person's decision: accepted (decided_no_appeal), off the billers'
    Work now, the denial and the note as proof; counted every week with the staff's decisions, by payer and reason, with
    what can still be recovered while the window is open (settled.staff_figure), never as given up without a decision. A
    payer's answer since the note is worked (worked once is never done). Read by a person first, on Work now, as before: a
    note that records work beside the decision (records sent, a call, a resubmission, a follow-up), and a note that records
    a write-off, since only EMA's posting of a write-off is one (the note reader's rule of 2 Dec 2026; a posted write-off is
    accepted by guard A's staff write-off rule, before this).
    The mend of 3 Dec 2026 (the independent check): accepted only on the keyword reader's own reading of a choice not to
    appeal and nothing else (NOTE_DECISION_ONLY: never a fact about the payer such as "no appeal rights", a "not yet", or a
    note with work beside it), which the AI's reading of the same note, where it reads one, can only take away (note_reader
    keeps the mark only when it read that decision alone): the AI never decides a state. And only while nothing else on file
    from the note's day on speaks of work (another note, a claim action, a follow-up date set in EMA, a send) and EMA's claim
    action shows none at the payer. A note read before the mark existed carries none: a person reads it first."""
    f = fx["item"]
    dday = str(d.get("date") or "")[:10]
    answers = _payer_answers_after(fx, dday, exact=not _report_dated(d)) if dday else []
    if answers:
        return _follow(res, fx, ev, dday, "call", d["text"], today, deadline, confirmed=False, conflict="", person=False, put=put,
                       ev_row=d)
    what = d.get("decided") or "no_appeal"
    res["appeal_block"] = "decided"

    def alone(e: dict) -> bool:
        return e.get("decided") == "no_appeal" and set(e.get("note_kinds") or []) == {"no_appeal", NOTE_DECISION_ONLY}
    beside = [e for e in ev if (e.get("date") or "") >= dday and not e.get("crossover") and not alone(e)
              and (e["kind"] in WORK_KINDS or e["kind"] in ("no_appeal", "note_paid"))]
    if not alone(d) or beside or _pending_action(fx):
        return put("work_now", "decided_no_appeal", f"EMA's billing note records {WORK_WORDS[what]}"
                   + (f" (first on the A/R of {day(dday)})" if dday else ""), [d])
    by = d.get("dated_by")
    when = (f"billing note dated {day(dday)}" if by == "note_date" else
            f"billing note already on the first A/R, {day(dday)}" if by == "first_report" else f"billing note first on the A/R of {day(dday)}")
    lead = "A person decided in EMA not to appeal"
    lastw = (lastw_ or {}).get("date")
    if lastw and lastw >= today:
        tail_ = f"; {whose(payer_words(f))} window closes on {day(lastw)} if that decision changes"
    elif lastw:
        tail_ = f"; every window closed on {day(lastw)}"
    else:
        tail_ = ""
    own = answer_row(fx)
    return put("accepted", "decided_no_appeal", f"{lead} ({when}){tail_}", ([own] if own else []) + [d])


def _reported(res: dict, fx: dict, rep: dict, today: str, put, past_all: bool, expired) -> dict:
    """The state of an item a person reported listed by mistake (remitwatch.mistakes): done, by their word; or, for
    "Already worked, waiting on the payer", waiting until the follow-up day they chose, then back on Work now that day,
    unless a payer answer dated after the report's day has come (a payment, a denial, a reversal: the payer answered the
    work, and a new denial is listed as an item of its own), when it stays off the lists as done with that answer named.
    Past every window with no answer, it is expired as any follow-up nobody made. Its basis never holds the person's note."""
    from . import mistakes as m
    res["person"] = True
    reason, at = str(rep.get("reason") or ""), rep.get("at")
    rday = _pday(at)
    base = m.basis_text(rep.get("who"), at, reason)
    row = {"source": "remitwatch", "kind": "status", "date": rday, "text": base}
    if reason != m.WAITING:
        return put("done", m.RULE_DONE, base, [row])
    # a reversal alone is the payer taking its answer back, not an answer to the work: the follow-up day still decides
    answers = [a for a in _payer_answers_after(fx, rday) if a.get("status") != "22"]
    if answers:
        a = answers[-1]
        res["answered"] = a
        what = f"paid {usd(a['paid'])}" if (a["paid"] or 0) > 0 else "answered " + (", ".join(a["codes"]) if a["codes"] else "with $0.00")
        text = f"{base}; the payer answered on {day(a['date'])} ({what})"
        return put("done", m.RULE_ANSWERED, text, [row, {"source": a["source"], "kind": "answer", "date": a["date"],
                                                          "text": f"answer of {day(a['date'])}: {what}"}])
    follow = str(rep.get("follow_up_on") or "")[:10] or None
    res["work"] = {"date": rday, "kind": "follow_up", "text": base, "follow_up": follow}
    if follow and follow > today:
        res["appeal_block"] = "waiting"
        return put("waiting", m.RULE_WAITING, m.waiting_basis(base, follow, False), [row], follow=follow)
    if past_all:
        return expired(m.waiting_basis(base, follow, True).rsplit(": follow up", 1)[0], [row])
    res["appeal_block"] = "call"
    return put("work_now", m.RULE_DUE, m.waiting_basis(base, follow, True), [row], follow=follow)


def _touched(fx: dict, res: dict, today: str, put) -> dict | None:
    """The net under every named rule above, as the last fallback (remitwatch.hindsight.decide): an item that would be
    untouched Work now ('open' or 'open_late') but shows activity of a handled-evidence kind since its listing evidence
    closes as settled with EMA's proof, is Work now at once with a payer's answer dated on or after that activity (worked
    once is never done), or else waits for that answer and comes back on its day. None leaves it to the fallbacks below."""
    from . import hindsight
    return hindsight.decide(fx, res, today, put)


def _work_seen(f: dict, ev: list, manual: list) -> tuple[list, list]:
    """The work and the decisions recorded on the item that the rules read (_evidence's rows): (work, decided). Work on or
    after the item's remittance (WORK_KINDS); EMA's work already on the first report counts whatever its date (its own
    date is unknown), but a billing note or follow-up date first seen before the remittance is about something earlier.
    RemitWatch's own marks count only when no person set the item back to To do since. decided: a billing note recording
    a decision not to appeal or a write-off, from the remittance on. One definition for the rules (_decide) and for the
    owner's skin substitute policy, which never takes an item a person worked or decided (_skin_policy)."""
    reopened = max((_pday(e["at"]) for e in manual if e.get("to") == "open"), default="")
    pay_day = f.get("payment_date") or ""
    work = [e for e in ev if e["kind"] in WORK_KINDS and ((e.get("date") or "") >= pay_day
                                                         or (e["kind"] in ("appeal", "corrected", "records", "reprocess", "secondary",
                                                                           "call", "resubmitted") and e.get("dated_by") == "first_report"))]
    work += [e for e in ev if e.get("before_answer") and e not in work]
    work = [e for e in work if not (e["source"] == "remitwatch" and reopened and (e.get("date") or "") <= reopened)]
    decided = [e for e in ev if e["kind"] == "no_appeal" and (e.get("date") or "") >= pay_day]
    return work, decided


def nothing_sent_since(fx: dict, until: str | None) -> dict | None:
    """A follow-up date that passed on a claim whose fix only an 837 delivers, with no claim of the bill sent since the
    payer's answer: {'answer', 'feed_to', 'row'}, else None. Traditional Medicare's answer that the claim is unprocessable
    (MA130: no appeal rights) is fixed by a new claim through the clearinghouse, so the 837s show whether one went. When
    the 837 feed on file runs from before the answer through the follow-up date (`until`), carries the bill's claim the
    payer answered, and holds no claim of the bill after the claim the payer answered (as correction_lost reads "after its
    answer": after the claim's received date, else from SEND_LEAD_DAYS before the payment date), nothing is at the payer
    to follow up (the judge's reads of 11 Dec 2026). Another payer's fix can go through its portal, which leaves no 837:
    never read this way."""
    f = fx["item"]
    answer = str(f.get("payment_date") or "")[:10]
    if (not until or not answer or f.get("payer_kind") != "medicare" or f.get("actionable") != "correct_and_resubmit"
            or "MA130" not in str(f.get("deadline_basis") or "")):
        return None
    lo, hi = (fx.get("ctx") or {}).get("span_837") or (None, None)
    if not lo or not hi or lo > answer or hi < str(until)[:10]:
        return None
    sends = [s for s in fx.get("s837") or [] if s.get("freq") != "8"]
    if not any(s.get("claim_id") == f.get("patient_control_number") and s["date"] <= answer for s in sends):
        return None             # the bill's own claim is not among the 837s on file: a new claim would not be either
    from .settled import SEND_LEAD_DAYS
    recv = answered_received(fx, answer)
    floor = _add(answer, -SEND_LEAD_DAYS) or answer
    if any((s["date"] > recv if recv else s["date"] >= floor) for s in sends):
        return None             # a claim of the bill went out after the one the payer answered: its own rules follow it
    text = f"the 837s on file run from {day(lo)} to {day(hi)} and hold no claim of this bill sent after the payer's answer of {day(answer)}"
    return {"answer": answer, "feed_to": hi, "row": {"source": "837", "kind": "sends", "date": hi, "text": text}}


def referral_denial(f: dict) -> bool:
    """An authorization denial whose reason names a referral (REFERRAL_CARCS, or the signal DENIED_REFERRAL)."""
    return str(f.get("carc") or "") in REFERRAL_CARCS or f.get("signal") == "DENIED_REFERRAL"


def resend_lacks(f: dict) -> str:
    """What a claim sent again unchanged after the item's denial carried none of, in the words of the state and the step."""
    return "no referral or authorization number" if referral_denial(f) else "no authorization number"


def resend_rejected(fx: dict, row: dict | None) -> str | None:
    """The day of EMA's A/R that shows the claim sent again (`row`: its 837) as Rejected, or None: it never got to the payer, or the payer's
    door turned it away, so nobody will answer it and a call finds nothing (the second comparison of the pages with the hand read, 24 Dec
    2026: four refusals to be corrected said "Follow up" for months). Every A/R line of the payer's place on the claim says so, on
    an A/R of a later day than the send. Not for a missing authorization or referral, whose resend has rules of its own."""
    f = fx["item"]
    if not row or row.get("source") != "837" or row.get("kind") not in ("resubmitted", "corrected") or row.get("other_payer") or not row.get("date") \
            or f.get("category") not in ("denial", "bundling") or f.get("signal") in CLAIM_SIGNALS or authorization_denial(f):
        return None
    place = "SECONDARY" if isinstance(_ev(f).get("second_share"), dict) else "PRIMARY"
    said = [a for a in fx.get("ar") or [] if str(a.get("coverage") or place).upper() == place and a.get("as_of")]
    if not said or any("REJECT" not in str(a.get("status") or "").upper() for a in said):
        return None
    on = min(str(a["as_of"])[:10] for a in said)
    return on if on > str(row["date"])[:10] else None


def resend_unchanged(fx: dict, row: dict | None) -> dict | None:
    """A claim sent again to the denying payer after an authorization or referral denial (AUTH_CARCS) that carries nothing
    the denial asked for: {'answered', 'resent', 'row'}, else None. The 837s show the resend went as an original again
    (frequency 1) with the same lines as the claim the payer answered (dates, codes, modifiers, units) and the same
    authorization number, none (the judge's reads of 11 Dec 2026: a Medicaid plan's missing referral, the claim sent again
    unchanged a fortnight later, followed up by a call months on; a call cannot fix a referral the claim never carried),
    and no referral number (REF*9F). A referral denial's resend must have been read since the 837 reader keeps that number
    (x12_837.REFERRAL_SINCE): one read before may have carried the referral, unread until its file is read again (the
    review of 11 Dec 2026, M2: such a resend read as carrying nothing). The step still says to check the plan's portal for a
    referral put on file before the resend. Only on a store that keeps both numbers (the dashboard's copy keeps neither:
    COPY_BLIND_RULES); a resend to another payer, a corrected claim (7) or a changed line is real work and keeps its rules.

    A refusal whose fix shows on the claim's own lines, or that only a dispute answers (copy_fixes_nothing), is read the
    same way by its lines alone (the read of the whole list, 24 Dec 2026: a visit refused inside a surgery's payment, the
    same claim sent again as an original, and months later "ask whether it was received")."""
    f = fx["item"]
    if not row or row.get("source") != "837" or row.get("kind") != "resubmitted" or row.get("other_payer") or row.get("before_answer"):
        return None
    auth = authorization_denial(f)
    if not (auth or copy_fixes_nothing(f)):
        return None
    sends = {s.get("key"): s for s in fx.get("s837") or [] if s.get("key")}
    resent = sends.get(row.get("claim_837_key"))
    answer = str(f.get("payment_date") or "")[:10]
    if not resent or resent.get("freq") not in ("1", "") or not resent.get("lines") or not answer:
        return None
    if auth and ("auth" not in resent or resent.get("referral")):
        return None             # it carried a referral number: what a referral denial asks for, maybe an authorization's too
    from .x12_837 import REFERRAL_SINCE
    if auth and referral_denial(f) and ("referral" not in resent or int(resent.get("read_version") or 0) < REFERRAL_SINCE):
        return None             # read before the reader kept REF*9F: whether it carried the referral is not known
    from .settled import SEND_LEAD_DAYS
    recv = answered_received(fx, answer)
    floor = _add(answer, -SEND_LEAD_DAYS) or answer
    pcn = f.get("patient_control_number")
    first = [s for s in sends.values() if s.get("claim_id") == pcn and s.get("freq") != "8" and s.get("payer_id") == resent.get("payer_id")
             and (s["date"] <= recv if recv else s["date"] < floor)]
    if not first:
        return None
    answered = max(first, key=lambda s: s["date"])
    if sorted(answered.get("lines") or []) != sorted(resent["lines"]):
        return None
    if auth and (answered.get("auth") != resent.get("auth") or resent.get("auth")):
        return None
    text = (f"837 claim files of this bill: the claim the payer answered, sent {day(answered['date'])}, and the one sent again on "
            f"{day(resent['date'])} as an original with the same " + (f"lines and {resend_lacks(f)}" if auth else COPY_SAME))
    tail = (f"It went as an original again with the same lines and {resend_lacks(f)}, so it carries nothing the denial asked for: get "
            "the authorization or referral, then send a corrected claim with its number" if auth else
            f"It went as an original again with the same {COPY_SAME}, so it fixes nothing: work the refusal itself")
    return {"answered": answered["date"], "resent": resent["date"], "tail": tail,
            "row": {"source": "837", "kind": "sends", "date": resent["date"], "text": text}}


COPY_SAME = "codes, modifiers and units"


def authorization_denial(f: dict) -> bool:
    """A refusal for a missing authorization or referral, whose fix is a number the claim carries."""
    return str(f.get("carc") or "") in AUTH_CARCS or f.get("signal") in ("DENIED_AUTH", "DENIED_REFERRAL")


def copy_fixes_nothing(f: dict) -> bool:
    """A refusal the same claim sent again cannot answer: its fix would show on the lines (a modifier, the units), or it
    takes a dispute (COPY_FIXES_NOTHING)."""
    carcs = {c for c in re.split(r"[^A-Z0-9]+", str(f.get("carc") or "").upper()) if c}
    rarcs = {c for c in re.split(r"[^A-Z0-9]+", str(f.get("rarc") or "").upper()) if c}
    return (f.get("signal") in COPY_FIXES_NOTHING or bool(carcs & COPY_FIXES_NOTHING_CARCS)
            or bool(rarcs & COPY_FIXES_NOTHING_RARCS and carcs & {"4", "16"}))


def note_of_answered_send(fx: dict, e: dict) -> dict | None:
    """An A/R billing note that records a resubmission and nothing else, whose own date is unknown (already on the first
    A/R), when the 837s show it is the claim the payer's answer already answered: {'answer', 'sent', 'feed_to', 'row'},
    else None. The 837 feed on file must run from before the item's answer to the A/R that first showed the note, carry the
    bill's claim the payer answered (sent by the answer's received date, else before SEND_LEAD_DAYS ahead of the answer),
    and hold no claim of the bill to any payer sent after it. The note then most likely records the send that answer
    answered (the judge's reads of 11 Dec 2026: half the denied claims whose A/R note says resubmitted were answered five
    days after their last send, with nothing sent since), and holds nothing: the denial's own work is due. A call, an
    appeal or records in the note, a dated note, and a resubmission an 837 shows after the answer keep their rules. A fix
    sent through the payer's portal leaves no 837: the step says to check EMA's claim history for one (story)."""
    if not (e.get("source") == "ar" and not e.get("action") and e.get("dated_by") == "first_report"
            and [str(k) for k in (e.get("kinds") or [e.get("kind")])] == ["resubmitted"]):
        return None
    f = fx["item"]
    answer = str(f.get("payment_date") or "")[:10]
    seen = str(e.get("date") or "")[:10]
    lo, hi = (fx.get("ctx") or {}).get("span_837") or (None, None)
    if not answer or not seen or not lo or not hi or lo > answer or hi < seen:
        return None
    pcn = f.get("patient_control_number")
    sends = [s for s in fx.get("s837") or [] if s.get("freq") != "8"]
    from .settled import SEND_LEAD_DAYS
    recv = answered_received(fx, answer)
    floor = _add(answer, -SEND_LEAD_DAYS) or answer
    answered = [s["date"] for s in sends if s.get("claim_id") == pcn and (s["date"] <= recv if recv else s["date"] < floor)]
    if not answered:
        return None             # the claim the payer answered is not among the 837s on file: a later one would not be either
    if any((s["date"] > recv if recv else s["date"] >= floor) for s in sends):
        return None             # a claim of the bill went out after the one the payer answered: the note may be about it
    sent = max(answered)
    text = (f"A/R billing note about the resubmitted claim, with no date of its own (already on the first A/R, {day(seen)}): most "
            f"likely the claim of {day(sent)} the payer answered on {day(answer)}. The 837s on file run to {day(hi)} and hold no "
            "claim of this bill sent after it")
    return {"answer": answer, "sent": sent, "feed_to": hi, "row": {"source": "837", "kind": "sends", "date": sent, "text": text}}


def _put_back(fx: dict) -> bool:
    """A person put the item back on the list: their To do on it, or their Started."""
    return bool(fx.get("started")) or any(e.get("kind") == "manual" and e.get("to") == "open" for e in (fx.get("rw") or {}).get("events") or [])


def _the_surgerys_own(fx: dict) -> bool:
    """A refused visit or strap that a surgery's own payment holds by the claim's own word (surgery_package._closes); not one a person
    put back."""
    from . import surgery_package
    return not _put_back(fx) and bool(surgery_package.of(fx["item"]).get("closes"))


def _note_or_follow(res: dict, fx: dict, work_ev: list, today: str, put, expired, past_all: bool, *, then: str = "",
                    extra: Sequence[dict] = (), hold_by: str | None = None) -> dict:
    """An item whose only work is a billing note RemitWatch cannot read (an A/R reader that does not classify notes) or
    a follow-up date a person set in EMA: never 'nobody has worked it'. A follow-up date still ahead holds the item until
    that day; one that passed is a follow-up due; a note alone is read first, and never appealed in bulk. `then`: the
    words of the work the note's reading leads to, after a note's own words (Medicare's open denial, _medicare_open);
    `extra`: that work's evidence rows, kept beside the note's; `hold_by`: the last day of the window that work is open
    under, before which a note's month ends at the latest (margin_cap: Medicare's last window, the review of 11 Dec 2026,
    M3: a note written a week before it closed held the item Waiting until after it had)."""
    notes = [e for e in work_ev if e["kind"] == "note"]
    fus = [e for e in work_ev if e["kind"] == "follow_up"]
    note = max(notes, key=lambda e: e.get("date") or "") if notes else None
    fu = max(fus, key=lambda e: (e.get("follow_up") or "", e.get("date") or "")) if fus else None
    bits = []
    if note:
        bits.append(note["text"])
    if fu:
        bits.append(f"a follow-up date of {day(fu['follow_up'])} set in EMA" if note else f"EMA has a follow-up date of {day(fu['follow_up'])} on it")
    lead = " and ".join(bits)
    rows = [e for e in (note, fu) if e]
    anchor = max((e.get("date") or "" for e in rows), default="") or None
    rows += list(extra)

    def told(words: str) -> str:
        return _fit(f"{words}. {then}", words) if then else words
    # a follow-up date is dated by the A/R that showed it, and so is a note that states no date of its own (G1)
    exact = not any(_report_dated(e) for e in (note, fu) if e and (e.get("date") or "") == anchor)
    answers = _payer_answers_after(fx, anchor, exact=exact) if anchor else []
    if answers:
        a = answers[-1]
        res["answered"] = a
        res["appeal_block"] = "answered"
        what = answer_did(a)
        return put("work_now", "work_answered", f"{lead}; the payer answered on {day(a['date'])} ({what}): read the note, then work its answer",
                   rows + [{"source": a["source"], "kind": "answer", "date": a["date"], "text": f"answer of {day(a['date'])}: {what}"}])
    pay_day = str(fx["item"].get("payment_date") or "")[:10]
    # only a note whose own date is known (its date, or an A/R after the first that first showed it): one already on the
    # first A/R may be older than the denial
    held = (_add(note["date"], NOTE_HOLD_DAYS) if note and note.get("date") and note.get("dated_by") != "first_report" and pay_day
            and note["date"] > pay_day else None)
    if held and hold_by:
        held = margin_cap(held, note["date"], hold_by)
    if held and held >= today and not (fu and fu["follow_up"] >= held) and fx["item"].get("signal") not in CLAIM_SIGNALS:
        # C20: a note written after the denial is a person's work of a kind RemitWatch cannot read: it waits a month from the
        # note's date for that work to show, then a person reads the note first
        res["appeal_block"] = "waiting"
        res["work"] = note
        return put("waiting", "note_waiting", told(f"{lead}, written after the payer's answer: a person is working it; read the note "
                                                   f"first. It waits until {day(held)}"), rows, follow=held)
    if fu and fu["follow_up"] >= today:
        res["appeal_block"] = "waiting"
        res["work"] = fu
        return put("waiting", "ema_follow_up", f"{lead}: a person is working it in EMA; it waits until that day", rows, follow=fu["follow_up"])
    if past_all:
        return expired(lead, rows)
    res["work"] = fu or note
    quiet = nothing_sent_since(fx, fu["follow_up"]) if fu else None
    if quiet:
        # the payer answered and no claim went out since (the 837s run past the follow-up date): nothing is at the payer to
        # follow up, so the item stays the denial's own work, a new claim (the judge's reads of 11 Dec 2026). route_of gives
        # it the denial's route (this rule is no call)
        return put("work_now", NOTHING_SENT_RULE, f"{lead}; that day passed, but no claim went out after {whose(payer_words(fx['item']))} answer of "
                   f"{day(quiet['answer'])} (the 837s on file run to {day(quiet['feed_to'])}): nothing is at the payer to follow up; send "
                   "the new claim it asks for", rows + [quiet["row"]], follow=fu["follow_up"])
    if fu:
        res["appeal_block"] = "note" if note else "follow_up"
        put("work_now", "follow_up_due", f"{lead}; that day passed with no answer from the payer on file: read the claim's notes in "
            "EMA, then follow up", rows, follow=fu["follow_up"])
        return silence.mark(res, "follow_up_due", fu["follow_up"], lead, silence.DAY)
    res["appeal_block"] = "note"
    return put("work_now", "note_unread", told(f"{lead}: read it before working (RemitWatch cannot read what it says)"), rows)


def _billed_patient(res: dict, fx: dict, billed: dict, who: str, today: str, put, share: dict | None = None) -> dict:
    """A patient-group denial a person marked "Billed the patient" (the owner's decision 2): it waits for the patient's
    payment in EMA and is done when EMA shows it (patient_side_settled: the patient paid what was billed, or the line closed
    on the patient's side, never by a write-off); with it not paid by PATIENT_WAIT_DAYS after the billing it is work again
    (send another statement, or mark it Done). The person's status stands throughout. `share`: what the bill is for, where another
    payer's answer left it on the patient (settled.share_to_bill), else what the item's own payer put on them."""
    f = fx["item"]
    anchor = billed.get("date")
    share = share or patient_share(fx)
    tot = _ema_line_totals(fx)
    lead = billed.get("text") or f"Patient billed by {who} on {day(anchor)}"
    rows = [billed]
    paid = tot["pat_paid"] if tot["n"] else 0
    res["patient_share"] = share
    if patient_side_settled(tot, share["cents"], adjusted=True):
        closed = (f" and {usd(tot['pat_adj'])} taken off the patient's balance, and the line closed" if tot["pat_adj"] > 0 else " and the line closed")
        text = f"Paid by the patient: EMA shows {usd(paid)} paid by the patient" + ("" if tot["balance"] > 0 else closed)
        res["proof"] = {"rule": "patient_paid", "cents": 0, "date": None, "payer": None, "source": "production", "text": text}
        res["appeal_block"] = "paid"
        return put("done", "patient_paid", f"{text} ({_lower(lead)})", rows + [{"source": "production", "kind": "proof", "text": text}])
    follow = _add(anchor, PATIENT_WAIT_DAYS) if anchor else None
    res["work"] = billed
    if tot["n"] and tot["balance"] <= 0 and (tot["noncontractual"] or 0) > 0 and paid < share["cents"]:
        # EMA closed the line by writing the rest off as non-contractual: a write-off with no owner (the owner's rule 2), on
        # Work now at what is left, never closed as paid by the patient (review r1-6)
        res["appeal_block"] = "bill"
        left = max(share["cents"] - paid, 0)
        return put("work_now", "patient_unpaid", f"{lead}; EMA shows {usd(tot['noncontractual'])} written off on this line with no decision "
                   f"recorded" + (f" and {usd(paid)} paid by the patient" if paid > 0 else "") + f": the {usd(left)} left is a write-off "
                   "without an owner. Reverse it and send the patient a statement, or mark it Done with the reason", rows, follow=follow)
    so_far = (f"; EMA shows {usd(paid)} of {usd(share['cents'])} paid so far" if paid > 0 else
              "; EMA shows no line for this service, so the patient's payment cannot be seen here" if not tot["n"] else "")
    if follow and follow >= today:
        res["appeal_block"] = "waiting"
        return put("waiting", "billed_patient", f"{lead}; it waits for the patient's payment in EMA, checked again on {day(follow)}{so_far}",
                   rows, follow=follow)
    res["appeal_block"] = "bill"
    if not tot["n"]:
        # the patient's payment cannot be seen here: never "nothing paid", and never another statement on a guess
        return put("work_now", "patient_unpaid", f"{lead}; no payment from the patient can be seen by {day(follow)}{so_far}: check the "
                   "patient's account in EMA, then send another statement or mark it Done", rows, follow=follow)
    short = "not all of it paid" if paid > 0 else "nothing paid by the patient"
    return put("work_now", "patient_unpaid", f"{lead}; {short} by {day(follow)}{so_far}: send another statement, or mark it Done",
               rows, follow=follow)


def _second_role_short(res: dict, f: dict, sr: dict, today: str, put) -> dict:
    """What the payer still owes as secondary (detect.py's settled-as-secondary closure or archive rule 3 measured it):
    work now, to ask the payer for the rest, until its window to dispute that answer closes (counted from the answer)."""
    from .codes import appeal_rule, legal_deadline, rule_facts
    text = str(sr.get("text") or "The payer paid as secondary less than it owes for the service in that role")
    row = {"source": "835", "kind": "proof", "date": sr.get("date"), "text": text}
    # the plan's own facts (its name, the plan, the reason): a Kentucky Medicaid plan's window is the plan's, not the group's
    # default (catch-up review D)
    ar_ = appeal_rule(f.get("payer_group"), f.get("payer_kind"), **rule_facts(f))
    closes = _later(_add(sr.get("date"), ar_["days"]), legal_deadline(sr.get("date"), ar_)) if sr.get("date") else None
    if closes and today > closes:
        res["closed_on"], res["closed_basis"] = closes, ar_["label"]
        return put("expired", "expired", f"{text.rstrip('.')}. The window to dispute that answer closed on {day(closes)}, with no work "
                   "pending", [row])
    res["appeal_block"] = "call"
    res["deadline"], res["deadline_basis"] = closes, f"{ar_['label']}, from the answer as secondary of {day(sr.get('date'))}"
    return put("work_now", "second_role_short", text, [row])


def _billed_second(res: dict, fx: dict, ev: list, anchor: str | None, who: str, today: str, put) -> dict:
    """A SECONDARY_NOT_BILLED item a person marked billed (the page's Mark billed sets Sent): the second payer's payment
    closes the loop (the person's status stands, the item says to mark it Paid), else it waits on the SECOND payer's
    answer, never the first payer's (H4). Where the detection run measured the second payer's answer against what was
    billed (evidence second_answer: it paid less than it owes, or answered without paying; paid in full, the run closes
    the item as Paid itself), the rest is worked from that answer (replay-fix-2a A4)."""
    f = fx["item"]
    e = _ev(f)
    second = e.get("second_payer") or "the second payer"
    owed = int(f.get("shortfall_cents") or 0)
    billed = next((x for x in reversed(ev) if x["kind"] in ("billed", "sent") and x["source"] == "remitwatch"), None)
    lead = f"Billed to {second} by {who} on {day(anchor)}"
    rows = [billed] if billed else []
    from . import second_payer
    old = second_payer.answered_early(fx)
    if old and old.get("as_first") and str(old["on"])[:10] > str(anchor or "")[:10]:
        # (it took that claim for one nobody had paid yet: its answer is of a visit nobody left a share of, so it is asked once more)
        again = second_payer.new_answer_needed(res, fx, put)
        if again:
            return again
    sa = e.get("second_answer") if isinstance(e.get("second_answer"), dict) else None
    if sa and int(sa.get("left_cents") or 0) > 100:
        paid, left, codes = int(sa.get("paid_cents") or 0), int(sa["left_cents"]), [str(c) for c in sa.get("codes") or []]
        payer = sa.get("payer") or second
        what = (f"paid {usd(paid)}" if paid > 0 else ("answered " + (", ".join(codes) if codes else "with $0.00"))) \
            + (f"; the patient paid {usd(sa['patient_since_cents'])} more" if sa.get("patient_since_cents") else "")
        res["work"] = billed or {"date": anchor, "kind": "billed", "text": lead}
        res["answered"] = {"date": sa.get("date"), "source": "835" if sa.get("source") == "835" else "production", "paid": paid,
                           "status": None, "payer": payer, "group": payer,
                           "codes": codes or ([f"paid {usd(paid)}"] if paid > 0 else [])}
        res["appeal_block"] = "answered"
        to_patient = int(sa.get("to_patient_cents") or 0)
        if to_patient > 100:
            # it paid nothing and put the share on the patient too: it owes nothing, and asking it why is no work. The share is
            # the patient's, as after a second payer that never pays on this patient's claims (_second_nothing_due)
            res["appeal_block"] = "bill"
            whose = f" ({sa['to_patient_share']})" if sa.get("to_patient_share") else ""
            return put("work_now", "second_pays_nothing", f"{lead}; {payer} answered on {day(sa.get('date'))}: it paid nothing and left "
                       f"{usd(to_patient)} to the patient{whose}. Move it to the patient in EMA and send one statement",
                       rows + [{"source": res["answered"]["source"], "kind": "answer", "date": sa.get("date"),
                                "text": f"answer of {day(sa.get('date'))}: paid nothing, {usd(to_patient)} put on the patient{whose}"}],
                       size=to_patient)
        return put("work_now", "work_answered", f"{lead}; {payer} answered on {day(sa.get('date'))} ({what}): {usd(left)} of the "
                   + (f"{usd(sa.get('owed_cents'))} it owes is left" if paid > 0 else f"{usd(sa.get('billed_cents') or sa.get('owed_cents'))} "
                      "billed to it is open") + ", work its answer",
                   rows + [{"source": res["answered"]["source"], "kind": "answer", "date": sa.get("date"),
                            "text": f"answer of {day(sa.get('date'))}: {what}"}])
    got = _second_payer_paid(fx)
    if got:
        res["proof"], res["appeal_block"] = got, "paid"
        return put("work_now", "person_billed_paid", f"{lead}; {got['text']}: mark it Paid",
                   rows + [{"source": got["source"], "kind": "proof", "date": got.get("date"), "text": got["text"]}])
    res["work"] = billed or {"date": anchor, "kind": "billed", "text": lead}
    res["appeal_block"] = "waiting"
    answers = [a for a in _payer_answers_after(fx, anchor, [second], only=True)] if anchor and second else []
    if answers:
        a = answers[-1]
        # an answer to the whole claim with no service lines carries its money on the claim alone: never "answered with $0"
        whole = 0 if a["paid"] else max((x.get("claim_paid") or 0 for x in fx["r835"]["rows"] if not x["line_key"]
                                         and a.get("claim_key") and x["claim_key"] == a["claim_key"]), default=0)
        if whole > 0:
            a = dict(a, paid=whole, whole_claim=True)
        res["answered"], res["appeal_block"] = a, "answered"
        what = (f"paid {usd(a['paid'])}" + (" for the whole claim, with no service lines" if whole > 0 else "") if a["paid"] > 0 else
                ("answered " + (", ".join(a["codes"]) if a["codes"] else "with $0.00")))
        return put("work_now", "work_answered", f"{lead}; {second} answered on {day(a['date'])} ({what}): "
                   + ("post it in EMA" if whole > 0 else "work its answer"),
                   rows + [{"source": a["source"], "kind": "answer", "date": a["date"], "text": f"answer of {day(a['date'])}: {what}"}])
    from .codes import normalize_payer
    wait = response_days(fx["_conn"], normalize_payer(second)[0], "secondary") if fx.get("_conn") is not None else \
        DEFAULT_RESPONSE_DAYS + CLAIM_TRANSIT_DAYS
    follow = _add(anchor, wait) if anchor else None
    share = f" ({usd(owed)})" if owed else ""
    if follow and follow >= today:
        return put("waiting", "work_waiting", f"{lead}; follow up with {second} on {day(follow)} if it has not paid{share}", rows, follow=follow)
    res["appeal_block"] = "call"
    return put("work_now", "follow_up_due", f"{lead}; nothing from {second} by {day(follow)}{share}: ask {second} whether it received the claim",
               rows, follow=follow)


SECOND_LEVEL = ", its second level,"
SECOND_AFTER = ("appeal", "reprocess", "sent", "fax")       # the requests whose answer is the payer's first level (never a corrected claim's)


def second_level(st: dict) -> str | None:
    """The last day of the payer's own second level, where it is the window an answer to the practice's request opened (_follow)."""
    aw = st.get("answer_window") or {}
    return aw.get("date") if str(aw.get("what") or "").endswith(SECOND_LEVEL) else None


def answer_window_words(ag: str | None, aw: dict | None) -> tuple[str, str]:
    """How another payer's answer window is named (_follow's answer_window): (while open, a clause that ends before its
    date; once closed, a subject). A payer whose window is for a corrected or new claim (one that takes no appeal of a
    claim denial, Kentucky Medicaid; an answer a corrected claim fixes) is never said to be disputed (review 2, mw2-1)."""
    who = ag or "the payer"
    if "corrected claim" in str((aw or {}).get("what") or ""):
        return f"a corrected claim can be sent to {who} until", f"the window to send {who} a corrected claim"
    return f"{whose(who)} answer can be disputed until", f"{whose(who)} window to dispute that answer"


def _said(a: dict) -> str:
    """What a payer's answer did, in a few words: paid $X, answered its codes, or paid nothing (never "$0.00")."""
    return (f"paid {usd(a['paid'])}" if (a.get("paid") or 0) > 0 else
            (f"answered {', '.join(a['codes'])}" if a.get("codes") else "paid nothing"))


def _fit(*candidates: str, limit: int = 300) -> str:
    """The first candidate (fullest first) that fits the state's words (state_basis keeps 300 characters); the last one,
    cut between two words, when none does (the candidates are written so that one fits: the last is the shortest)."""
    for c in candidates:
        if len(c) <= limit:
            return c
    return candidates[-1][:limit].rsplit(" ", 1)[0]


def _window_kind(w: dict) -> str:
    """What a window is for: 'appeal', 'reopening' (a clerical error only), 'new' (a new claim, Medicare's MA130),
    'corrected' or 'first_filing'. The item's own deadline carries its route's process; its basis says which for Medicare."""
    process, basis = w.get("process"), str(w.get("basis") or "").lower()
    if process == "corrected":
        return ("new" if "new claim" in basis else "appeal" if "redetermination" in basis else
                "reopening" if "reopening" in basis else "corrected")
    return process if process in ("reopening", "first_filing") else "appeal"


WINDOW_ACT = {"appeal": "its window to appeal is open until", "reopening": "a reopening of a clerical error is open until",
              "new": "a new claim can be sent until", "corrected": "a corrected claim can be sent until",
              "first_filing": "the claim can still be filed until"}
WINDOW_THEN = {"appeal": "an appeal", "reopening": "a reopening of a clerical error", "new": "a new claim",
               "corrected": "a corrected claim", "first_filing": "a first filing"}


def _medicare_open(res: dict, fx: dict, a: dict, ag: str, text: str, closes: str | None, mw: dict, today: str, put,
                   rows: list, notes: Sequence[dict] = ()) -> dict:
    """Work now as traditional Medicare's own answer (_follow): another payer (ag, its name) answered (a) after Medicare's
    crossover or the claim sent to it, and Medicare's last window (mw) is still open. Routed like Medicare's denial
    (route_of reads no rule of this one), with no appeal block of its own. The words name the window to act by first, as
    an item open under its own date says it (the item's own deadline while it is open, then the later window it is open
    under, late_window), by what it is for, and Medicare's last window after it; the other payer's window while it is
    open too. A payment Medicare made short is never called a denial. `notes`: billing notes on the line no reader could
    classify, from Medicare's answer on: a person's work of a kind nobody knows, which may be the reopening or the
    redetermination already sent. Such a note is read first and never appealed in bulk, as a note is on any item
    (_note_or_follow), with Medicare's denial and its window as the work after it (the judge's reads of 11 Dec 2026)."""
    f = fx["item"]
    res["appeal_block"] = None
    res["medicare_window"] = {"date": mw["date"], "basis": mw.get("basis"), "what": mw.get("what"), "process": mw.get("process")}
    said = _said(a)
    paid = int(f.get("paid_cents") or 0)
    stands = f"Medicare's payment of {usd(paid)} still stands" if paid > 0 else "Medicare's denial still stands"
    own = [w for w in windows(f, res.get("deadline"), res.get("deadline_basis"), fx) if w["own"] and w["date"] >= today]
    near = own[0] if own else (res.get("late_window") or mw)
    act = f"{WINDOW_ACT[_window_kind(near)]} {day(near['date'])}"
    if mw.get("date") and mw["date"] > near["date"]:
        act += f", then {WINDOW_THEN[_window_kind(mw)]} until {day(mw['date'])}"
    open_, _closed = answer_window_words(ag, res.get("answer_window"))
    tail = f"; {open_} {day(closes)}" if closes and today <= closes else ""
    if notes:
        return _note_or_follow(res, fx, list(notes), today, put, None, False, then=f"{stands}: {act}", extra=rows, hold_by=mw["date"])
    head, short, core = f"{text}; {ag} {said} on {day(a['date'])}", f"{ag} {said} on {day(a['date'])}", f". {stands}: {act}"
    # the other payer's open window comes before the crossover's sentence (that sentence is the evidence row's own words):
    # a window nothing else in the drawer names is never cut first (review 2, mw2-2)
    return put("work_now", "medicare_open", _fit(head + core + tail, short + core + tail, head + core, short + core), rows)


# the work that is itself what has to reach the payer in time (a call, a portal check and a note ask it for nothing that counts)
FILED = ("appeal", "records", "corrected", "resubmitted", "reprocess", "secondary")


def _filed(work: str, f: dict) -> bool:
    """Whether the work is itself what had to go by the item's last day. A claim sent again to original Medicare is not: Medicare takes
    no corrected claims, and one sent again holds no window open."""
    return work in FILED and not (work in ("corrected", "resubmitted") and medicare_itself(f))


def margin_cap(follow: str | None, anchor: str | None, deadline: str | None, ema_follow: str | None = None, *, filed: bool = False,
               dated: bool = False) -> str | None:
    """The follow-up day of work nobody can confirm (a billing note, a claim EMA's A/R shows): it falls due at least
    FOLLOW_UP_MARGIN days before the item's deadline, never before the work's own day (anchor), so a wait never takes an
    item from Waiting straight past its window. A later follow-up date a person set in EMA (ema_follow), up to the day the
    wait runs to, is that person's and keeps its day: they come back to the claim then (the read of 24 Dec 2026: an appeal
    of unknown date with a follow-up date six weeks ahead was listed as overdue). One reading for _follow and #706's waits on
    another payer's claim and on a call about a takeback (settled.new_claim_pending_in_ema, settled.takeback_call_pending:
    the review of 7 Dec 2026, K706-1).
    `dated`: a later report first showed the work, or it carries its own day (never the first report on file, which shows work of any
    age). With `filed` (_filed) it is what had to go by the deadline: first seen close to it, it is followed up FOLLOW_UP_LEAST days later
    while the deadline is still ahead then, and otherwise once the payer's usual time has passed. Billers work what closes soonest
    first, and each of those came back the day after it was seen, as if nobody had touched it (29 Dec 2026)."""
    cap = _add(deadline, -FOLLOW_UP_MARGIN) if deadline else None
    if not (follow and cap and cap < follow) or (dated and str(anchor or "")[:10] > str(deadline)[:10]):
        return follow           # (nothing to keep open, or the deadline had passed before the work: no wait can cost it)
    if ema_follow and cap < ema_follow <= follow:
        return ema_follow
    soon = _add(anchor, FOLLOW_UP_LEAST) if filed and dated and anchor else None
    if soon and cap < soon:
        return min(soon, follow) if soon < str(deadline)[:10] else follow
    return max(cap, anchor or cap)


def _with_its_payer(fx: dict, ev_row: dict | None) -> bool:
    """Whether a biller found the claim at its payer: nobody answered it, and EMA's claim action records a call or portal check of a known day
    ("Claim In Process", "Pending Remit Information"). That payer has the claim, so its first-filing limit is met: it cuts no wait short and
    closes nothing (29 Dec 2026: three such claims came back the day after the call). A note about a call may say the opposite, work the
    first report already held may be of any age, and a claim EMA holds as rejected, unsent or voided is with nobody: by the newest report
    that lists it, because the older one still says Rejected of a claim that has gone out again since."""
    if fx["item"].get("signal") != "NO_ANSWER" or not ev_row or ev_row.get("kind") != "call" or not ev_row.get("action") \
            or ev_row.get("dated_by") == "first_report":
        return False
    said = [(str(x.get("as_of") or "")[:10], x["status_class"]) for x in [*fx["ema"]["lines"], *fx["ar"]] if x.get("status_class")]
    newest = max((on for on, _word in said), default="")
    return not any(on == newest and word in ("rejected", "not_sent", "void") for on, word in said)


def _asked_before(fx: dict, ev: list) -> bool:
    """A request the payer still owes an answer to stands beside a call: an appeal, records or a claim sent again (_filed), as EMA's claim
    action, a claim file or RemitWatch's own record shows it. The call asks about it, so it closes nothing (29 Dec 2026: with a call
    recorded, five appeals that had gone in time read as lost to the deadline). One the payer has answered since is none, nor one a
    person took back."""
    f = fx["item"]
    manual = [e for e in fx["rw"]["events"] if e["kind"] == "manual"]
    asked = [e for e in _work_seen(f, ev, manual)[0] if e["kind"] in ("sent", "fax") or _filed(e["kind"], f)]
    return any(not _payer_answers_after(fx, str(e.get("date") or "")[:10], exact=not _report_dated(e)) for e in asked)


def _follow(res: dict, fx: dict, ev: list, anchor: str | None, work: str, text: str, today: str, deadline: str | None, *,
            confirmed: bool, conflict: str, person: bool, put, ev_row: dict | None = None, ema_follow: str | None = None,
            later: list | None = None) -> dict:
    """Waiting on work seen on `anchor`: until the payer's answer time has passed (the note's own "allow N days" when
    it says; a later follow-up date a person set in EMA when there is one), then work now; at once when the payer
    answered since (paid: the answer to close on; anything else: the answer to work); and when the work's own date is
    unknown (it was already in the first report) and nothing came from the payer for longer than its answer time before
    that report, the follow-up is due now. Work nobody can confirm falls due at least two weeks before the deadline."""
    f = fx["item"]
    grp, kind = f.get("payer_group"), f.get("payer_kind")
    conn_free_wait = _wait_of(fx, work, ev_row)
    rows = [ev_row] if ev_row else [e for e in ev if e.get("source") == "remitwatch" and e["kind"] in ("sent", "fax")][-1:]
    res["work"] = ev_row or {"date": anchor, "kind": work, "text": text}
    res["appeal_block"] = "waiting"
    from . import settled as G
    # C-3 (below): a send dated before the item's own answer followed that answer, whose ERA came before its payment date
    c3 = bool(anchor and ev_row and ev_row.get("before_answer") and ev_row.get("source") == "837" and not ev_row.get("other_payer"))
    late_by = str(f.get("payment_date") or "")[:10] if c3 else None
    if anchor and ev_row and (ev_row.get("other_payer") or (ev_row.get("kind") == "secondary" and f.get("signal") == "SECONDARY_NOT_BILLED")) \
            and ev_row.get("payer_group"):
        # K7: a bill to another payer waits on that payer's answer alone, under any group of its company and any claim id
        # of the bill (an Anthem Medicare Advantage bill answered under Anthem's own group); the first payer answering a
        # copy again is no answer to it. The second payer's bill too (C06): the first payer's answer it was built from,
        # dated after it when the ERA came before the payment date, never answers it (P4 of the sweep)
        to = ev_row["payer_group"]
        grps = [to] + sorted({row_group(x)[0] for x in fx["r835"]["rows"] if G.same_company(row_group(x)[0], to)} - {to})
        answers = _payer_answers_after(fx, anchor, grps, only=True, exact=not _report_dated(ev_row), late_by=late_by)
    else:
        answers = _payer_answers_after(fx, anchor, [ev_row["payer_group"]] if ev_row and ev_row.get("payer_group") else [],
                                       exact=not _report_dated(ev_row), late_by=late_by) if anchor else []
    if c3:
        # C-3: a send to the payer dated before the item's own answer (the ERA came before its payment date). That answer,
        # and any answer of a claim the payer had received by the send, answers the earlier claim, never the send: an
        # answer of the send is one of a claim the payer received on or after it (its 835's received date), or, with no
        # received date, one dated after the item's own answer
        own_day = str(f.get("payment_date") or "")[:10]
        recv_of = {x.get("claim_key"): str(x.get("received") or "")[:10] for x in fx["r835"]["rows"] if x.get("claim_key")}
        answers = [a for a in answers if (recv_of[a["claim_key"]] >= str(anchor)[:10] if a.get("source") == "835" and recv_of.get(a.get("claim_key"))
                                          else str(a.get("date") or "")[:10] > own_day)]
    # K4: a duplicate-claim rejection (CO-18, OA-18) of a resend is no answer on the merits: the claim's own answer is
    # still to come
    copies = [x for x in answers if x.get("codes") and all(str(c).split("-")[-1] in DUP_CARCS for c in x["codes"])
              and (x.get("paid") or 0) <= 0 and work in ("resubmitted", "corrected")]
    answers = [x for x in answers if x not in copies]
    first = bool(ev_row) and ev_row.get("dated_by") == "first_report"
    if not answers and first and not person and work in ("appeal", "reprocess", "records", "corrected", "resubmitted", "call"):
        # work whose date is unknown, and the payer answered the same claim again with the same reason before the report
        # that first showed the work: most likely its answer to that work (an appeal upheld), C26. Not while EMA's claim
        # action still shows the work at the payer: the person's own record says it is in process (K7)
        rep = _repeat_answer(fx, anchor)
        if rep and not _pending_action(fx):
            answers = [rep]
    if answers and not person and not (ev_row or {}).get("crossover"):
        # K7: the payer paid the item's own service since the work (a corrected claim with fewer units, a rebill): done
        got = G.paid_on_work(fx, anchor, text, rows, put)
        if got:
            return got
    if answers:
        a = answers[-1]
        if medicare_itself(f) and not person and not _same_payer(a.get("group"), grp) and not names_other_payer(fx):
            # traditional Medicare answered the claim again itself (a reversal, a reprocessing) before the other payer's
            # answer came: Medicare's own newest answer is what stands, never the other payer's. Only a remittance of its own
            # (an 835) is a new answer: EMA's posting of the answer already on file is none (review 2, beyond-2); and a denial
            # that names another payer keeps working that payer's answer (design point 5; review 2, beyond-3)
            own_ = [x for x in answers if _same_payer(x.get("group"), grp) and x.get("source") == "835"]
            a = own_[-1] if own_ else a
        from . import second_payer
        blind = second_payer.never_saw_the_share(fx, a)
        if not blind:
            res["answered"] = a
        if not person:
            # K7, K11: the answer put the service on the patient (every reason group PR, none the patient's share): rule 8
            got = None if blind else G.patient_answer(fx, a, text, rows, put)
            if got:
                return got
            # K7: a person's work first shown after this answer (its report dates it) holds the item while it would wait
            held = [(e, _add(e["date"], _wait_of(fx, _WORK_OF.get(e["kind"], "call"), e))) for e in later or []
                    if (e.get("date") or "") > str(a.get("date") or "")]
            held = [(e, d_) for e, d_ in held if d_ and d_ >= today]
            if held:
                e, d_ = max(held, key=lambda h: h[1])
                res["appeal_block"] = "waiting"
                return put("waiting", "work_waiting", f"{text}; the payer answered on {day(a['date'])}, and {e['text'][0].lower()}{e['text'][1:]} "
                           f"after it: follow up on {day(d_)} if the payer has not answered", rows + [e], follow=d_)
            # K7: a follow-up date a person set in EMA after this answer holds the item until that day
            fus = [e for e in ev if e.get("kind") == "follow_up" and str(e.get("follow_up") or "") >= today
                   and str(e.get("set_on") or e.get("date") or "") > str(a.get("date") or "")]
            if fus:
                e = max(fus, key=lambda e: e["follow_up"])
                res["appeal_block"] = "waiting"
                return put("waiting", "ema_follow_up", f"{text}; the payer answered on {day(a['date'])}, and a person set a follow-up date of "
                           f"{day(e['follow_up'])} in EMA after that answer: it waits until that day", rows + [e], follow=e["follow_up"])
        again = second_payer.new_answer_needed(res, fx, put) if blind else None
        if again:
            return again                        # (the second payer never looked at the share: it is asked to work the claim once more)
        # the payer answered the work already done: its answer is worked from the item's panel (a second level, the new
        # reason), never sent again as a first-level appeal in bulk
        res["appeal_block"] = "answered"
        held = returned.followed(fx, a)
        if held:
            own = returned.approved_state(f, today, res, put)
            if own:
                return own                      # this is the item of that very payment: it asks for the money itself
            res["proof"] = None                 # (no money came with the approval: nothing here says "Paid")
            said = f"the payer approved it on {day(a['date'])} and holds {usd(held['taken'])} of the payment back"
            return put("done", returned.FOLLOWED, f"{text}; {said}: that money is followed on its own item (money taken back), nothing is left to do here", rows + [
                {"source": a["source"], "kind": "answer", "date": a["date"], "text": f"answer of {day(a['date'])}: {said}"}])
        what = answer_did(a)
        lead = (f"{text}. The payer answered the same claim again on {day(a['date'])} with the same reason ({', '.join(a['codes'])}): most "
                "likely its answer to that work, upheld" if a.get("inferred") else f"{text}; the payer answered on {day(a['date'])} ({what})")
        # the answer's own window: the newest answer to the work is a denial; a person works it from that answer's date
        if a.get("status") != "22":
            ag = a.get("group") or (_grp_kind(a["payer"])[0] if a.get("payer") else None) or grp
            aname = answer_words(dict(a, group=ag)) if a.get("payer") or ag != grp else payer_words(f)      # (as a biller calls it)
            ak = a.get("kind") or (_grp_kind(a["payer"])[1] if a.get("payer") else None) or kind
            from .codes import appeal_rule, corrected_rule, corrected_window, legal_deadline, rule_at, rule_facts, unconfirmed_until, window_end
            # another payer's answer is dated by that payer's own facts: its name gives the plan's state and rules (a Kentucky
            # Medicaid plan, a Kentucky managed care plan's 120 days), never the item's first payer's (catch-up review D)
            facts = rule_facts(f) if _same_payer(ag, grp) else ({"payer_name": a["payer"]} if a.get("payer") else {})
            ar_ = appeal_rule(ag, ak, **facts)
            no_appeal = bool(ar_.get("no_appeal"))
            closes = None if no_appeal else _later(window_end(a["date"], ar_), legal_deadline(a["date"], ar_))
            label, what_w = rule_at(a["date"], ar_)["label"], f"the window to dispute {whose(aname)} answer"
            by_rule, from_, goes = ar_, a["date"], "appeal"     # the rule that day is from, the day it counts from and what goes by it
            # an answer a corrected claim can fix (an authorization or referral, missing information) keeps the corrected
            # claim's own clock (C14: a referral-absent answer, a Medicaid plan's 365 days from the date of service); a payer
            # that takes no appeal of a denial (Kentucky Medicaid) is answered by a corrected or new claim only
            fixable = [cc for cc in (str(x).split("-")[-1] for x in a.get("codes") or []) if cc in AUTH_CARCS or cc == "16" or cc in PAPER_CARCS]
            cr = (corrected_rule(ag, ak, f.get("rarc"), None, fixable[0] if fixable else None, **facts)
                  if (fixable or no_appeal) and ak != "medicare" else None)
            if cr:
                cl = _later(*corrected_window(cr, f.get("service_date"), a["date"]))
                if cl and cl > (closes or ""):
                    closes, label, what_w = cl, cr["label"], f"the window to send {aname} a corrected claim"
                    by_rule, from_, goes = cr, f.get("service_date") if cr.get("clock") == "dos" else a["date"], "corrected"
            ar_ = dict(ar_, label=label)
            # a payer whose own rule gives its second level fewer days (Aetna: the appeal of its reconsideration decision, 60): that day
            # counts while it is ahead. Passed, the item keeps its first window, so that no item leaves the list for it (24 Dec 2026), and its
            # page says that the day has passed (story._call_step)
            second = _add(a["date"], ar_["second_days"]) if ar_.get("second_days") and work in SECOND_AFTER and not (a.get("paid") or 0) else None
            if second and closes and today <= second < closes:
                closes, what_w = second, f"the window to appeal {whose(aname)} answer{SECOND_LEVEL}"
            elif second and closes and second < closes:
                res["second_passed"] = second
            res["answer_window"] = {"date": closes, "basis": label, "what": what_w}
            still = unconfirmed_until(from_, by_rule) if closes and today > closes else None
            if closes and (res.get("late_window") or {}).get("unconfirmed"):
                # the newest answer has a day of its own: that one counts, not the year a guess left for the first answer
                res["last_window"], res["late_window"] = res.get("own_end") or res.get("last_window"), None
            if still:
                # past the day that answer could be worked by, and nobody has confirmed the limit: nothing is given up on it yet (usual_limit)
                res["late_window"] = usual_limit.beyond(still, closes, goes, payer=aname)
                res["answer_window"].update(date=still, basis=usual_limit.BASIS)
                closes = still
            other = bool(ag) and bool(grp) and not _same_payer(ag, grp)
            lastw = _later(_last_window(f, deadline, fx), (res.get("last_window") or {}).get("date"))
            answer_row = {"source": a["source"], "kind": "answer", "date": a["date"], "text": f"answer of {day(a['date'])}: {what}"}
            # traditional Medicare's own denial still stands (the owner's decision 2 of 29 Nov 2026): Medicare denied it for a
            # reason that names no other payer, and another payer answered since (Medicare's crossover, or the claim sent to
            # that payer). While Medicare's last window is open (the item's own last_window, the day the store keeps as
            # closes_on) that answer never closes it: the item is worked as Medicare's denial. Medicare Advantage and every
            # other first payer keep C60 below (ask the owner before widening it)
            # a decision not to appeal, Medicare's reversal or the archive's likely payment keeps the old path (medicare_held)
            mw = (res.get("last_window") or {}) if (other and not person and medicare_itself(f) and not names_other_payer(fx)
                                                    and str(f.get("signal") or "") not in OWN_RULES
                                                    and not medicare_held(f, fx, ev)) else {}
            mlast = mw.get("date")
            if mlast and today <= mlast:
                # a billing note on the line no reader could classify, from Medicare's answer on (_work_seen's reading of a
                # note), is read before Medicare's denial is worked
                unread = [e for e in ev if e.get("kind") == "note" and (e.get("date") or "") >= str(f.get("payment_date") or "")]
                return _medicare_open(res, fx, a, aname, text, closes, mw, today, put, rows + [answer_row], unread)
            # a payer Medicare crossed the claim to (a supplement) that answered only by following Medicare's own answer
            # (OA-23, the prior payer's adjudication: nothing paid, no reason of its own) has nothing of its own to dispute:
            # its answer opens no window, so once Medicare's last window has closed nothing is left (K6: a supplement's
            # 20% reversed after Medicare's records review, listed for two years as "work its answer")
            end = mlast or lastw
            if not person and end and today > end and follows_medicare(fx, a):
                res["appeal_block"] = None
                res["closed_on"], res["closed_basis"] = end, mw.get("basis") or (res.get("last_window") or {}).get("basis") or ar_["label"]
                said = _said(a)
                tail = f"only following Medicare's answer, so it has nothing of its own to dispute. Medicare's last window closed on {day(end)}"
                return put("expired", "expired", _fit(f"{text}; {aname} {said} on {day(a['date'])}, {tail}, with no work pending",
                                                      f"{aname} {said} on {day(a['date'])}, {tail}, with no work pending",
                                                      f"{aname} {said} on {day(a['date'])}, {tail}"), rows + [answer_row])
            # expired when that window closed and the item's own windows have too, or the answer came from another payer (the
            # claim was rebilled to the right one: the first denial no longer matters), C60; Medicare's own denial above once
            # its last window has closed too, on the later of the two. A person's Sent keeps it.
            # P: a resend or corrected claim the payer denied again for the same reason, or as filed too late, once the
            # original denial's own windows have closed: nothing is left to dispute (a new claim's late-filing denial opens
            # no real appeal)
            again = {str(c).split("-")[-1] for c in a.get("codes") or []} & {str(f.get("carc") or ""), "29"}
            if not person and lastw and today > lastw and work in ("resubmitted", "corrected") and again and (a.get("paid") or 0) <= 0 \
                    and not (mlast and today <= mlast):
                res["appeal_block"] = None
                res["closed_on"], res["closed_basis"] = lastw, (res.get("last_window") or {}).get("basis") or ar_["label"]
                return put("expired", "work_unanswered_expired", f"{lead}, the same denial again; the original denial's last window "
                           f"closed on {day(lastw)}, with no work pending", rows + [answer_row])
            if not person and closes and today > closes and ((other and not mlast) or (lastw and today > lastw) or bool(mlast)):
                res["appeal_block"] = None
                _open, shut = answer_window_words(aname, res.get("answer_window"))
                shut = shut[0].upper() + shut[1:]
                shut_on = usual_limit.closed_words(f"closed on {day(closes)}", res["late_window"] if still else None)
                if mlast and mlast > closes:
                    res["closed_on"], res["closed_basis"] = mlast, mw.get("basis") or ar_["label"]
                    said = _said(a)
                    end = f"Medicare's last window closed on {day(mlast)}, with no work pending"
                    return put("expired", "expired", _fit(
                        f"{text}; {aname} {said} on {day(a['date'])}. {shut} {shut_on}, and {end}",
                        f"{aname} {said} on {day(a['date'])}. {shut} {shut_on}, and {end}",
                        f"{aname} {said} on {day(a['date'])}. {end[0].upper()}{end[1:]}"), rows + [answer_row])
                res["closed_on"], res["closed_basis"] = closes, usual_limit.BASIS if still else ar_["label"]
                return put("expired", "expired", f"{lead}. {shut} {shut_on}, with no work pending", rows + [answer_row])
        b13 = previously_paid(fx, a)
        if b13:
            # K9: the answer says the payer paid this before, and EMA shows that payment: nothing is left to work
            res["proof"], res["appeal_block"] = b13, "paid"
            return put("done", b13["rule"], b13["text"], rows + [
                {"source": a["source"], "kind": "answer", "date": a["date"], "text": f"answer of {day(a['date'])}: {what}"},
                {"source": "production", "kind": "proof", "date": b13["date"], "text": b13["text"]}])
        if a.get("status") == "22" and not person:
            # P: the newest answer reversed an earlier one; once the item's own windows and the window to dispute that
            # reversal have closed, nothing is left
            from .codes import appeal_rule, unconfirmed_until, window_end
            lw_ = _later(_last_window(f, deadline, fx), (res.get("last_window") or {}).get("date"))
            rr = appeal_rule(a.get("group") or grp, a.get("kind") or kind)
            year = unconfirmed_until(a["date"], rr)
            closes_r = _later(window_end(a["date"], rr), year)          # (a limit nobody confirmed ends nothing: usual_limit)
            if lw_ and today > lw_ and closes_r and today > closes_r:
                res["appeal_block"] = None
                res["closed_on"], res["closed_basis"] = max(lw_, closes_r), (res.get("last_window") or {}).get("basis")
                the_last = usual_limit.closed_words(f"the last on {day(res['closed_on'])}", usual_limit.beyond(year, lw_, "appeal") if year == res["closed_on"] else None)
                return put("expired", "work_unanswered_expired", f"{lead}; every window to dispute it closed ({the_last}), with no work pending",
                           rows + [{"source": a["source"], "kind": "answer", "date": a["date"], "text": f"answer of {day(a['date'])}: {what}"}])
        return put("work_now", "work_answered", f"{lead}: work its answer" + (f".{conflict}" if conflict else ""),
                   rows + [{"source": a["source"], "kind": "answer", "date": a["date"], "text": f"answer of {day(a['date'])}: {what}"}])
    follow = _add(anchor, conn_free_wait) if anchor else None
    if ema_follow and (not follow or ema_follow > follow):
        follow = ema_follow             # a later follow-up date a person set in EMA
    for e in later or []:
        # K7: a person's work a later report first showed waits from that report
        d_ = _add(e.get("date"), _wait_of(fx, _WORK_OF.get(e["kind"], "call"), e))
        if d_ and (not follow or d_ > follow):
            follow, ema_follow = d_, d_
    found = _with_its_payer(fx, ev_row)
    if not confirmed and not found:
        follow = margin_cap(follow, anchor, deadline, ema_follow, filed=_filed(work, f), dated=not first)
    elif work == "resubmitted" and medicare_itself(f) and not (ev_row or {}).get("other_payer"):
        # original Medicare: a claim sent again is no appeal and holds no window open, so its wait ends while what replaces it can still
        # go (29 Dec 2026: a refusal waited until the day after its appeal window closed). Once that day has passed nothing can, and it
        # waits for its answer. (An appeal that went in time, a commercial plan's corrected claim, and the claim sent to the insurer it
        # belongs to are themselves the request)
        ends = _last_window(f, deadline, fx)
        if ends and today <= ends:
            follow = margin_cap(follow, anchor, ends, ema_follow)
    # K7: work whose own date is unknown (already on the first report) waits from the report that first showed it, as any
    # work does: a quiet payer before that report is no reason to call at once (the old work_stale)
    turned = resend_rejected(fx, ev_row)                  # (a person's own mark brings no row of a claim file)
    if follow and follow >= today and not turned:
        return put("waiting", "work_waiting", f"{text}; follow up on {day(follow)} if the payer has not answered" + (f".{conflict}" if conflict else ""),
                   rows, follow=follow)
    if not person:
        shut = (None if work in ("appeal", "records", "sent", "fax") or found or (work == "call" and _asked_before(fx, ev))
                else _past_every_window(res, fx, ev_row, today))
        if shut:
            # P: no answer came to a resend, a corrected claim or a call, every window has closed and EMA shows nothing still
            # at the payer: lost to the deadline (counted with the expired items), never a follow-up years on. An appeal or
            # records filed in time still wait for their answer whatever the filing windows say
            lw, lw_basis = shut
            res["appeal_block"] = None
            res["closed_on"], res["closed_basis"] = lw, lw_basis
            return put("expired", "work_unanswered_expired", f"{text}; no answer from the payer is on file, and the last window closed on "
                       f"{day(lw)}, with nothing pending at the payer", rows, follow=follow)
        tot = _ema_line_totals(fx)
        if tot["facility"] and not fx["r835"]["rows"] and not any(str(p.get("posted") or "") > str(anchor or "") for p in fx["ema"]["pays"]):
            # K7: the surgery center's facility claim: its remittances go to another payee and EMA posted nothing since the
            # work, so no source can show the payer's answer to it
            return put("cant_check", "cant_check_facility", f"{text}; the surgery center's facility claim: its remittances go to another "
                       "payee and EMA shows nothing posted since, so no source can show the payer's answer. Check the facility's EOB "
                       "or the payer's portal", rows, follow=follow)
    same = resend_unchanged(fx, ev_row) if not person else None
    if same:
        # the claim was sent again with nothing the authorization or referral denial asked for: a call about it fixes
        # nothing, so the denial's own work is due (route_of: the authorization's decision), with the 837s as proof
        res["appeal_block"] = None
        tail = f". {same['tail']}"
        put("work_now", RESEND_UNCHANGED_RULE, _fit(f"{text}; no answer by {day(follow)}{tail}", f"{text}{tail}"),
            rows + [same["row"]], follow=follow)
        return silence.mark(res, RESEND_UNCHANGED_RULE, follow, text)
    mine = [x for x in copies if _same_payer(x.get("group"), grp)] if not person and not (ev_row or {}).get("other_payer") else []
    if mine:
        # the payer did answer the claim sent again: it refused it as a copy of the one it had refused (the read of the whole
        # list, 24 Dec 2026). By its usual day nothing better came, so the first refusal stands and is worked
        c = mine[-1]
        res["appeal_block"] = None
        said = f"{grp} refused it as a duplicate on {day(c['date'])}, so its first refusal stands: work that one"
        return put("work_now", RESEND_UNCHANGED_RULE, _fit(f"{text}; {said}", said[0].upper() + said[1:]),
                   rows + [{"source": c["source"], "kind": "answer", "date": c["date"],
                            "text": f"answer of {day(c['date'])}: {', '.join(c['codes'])}, a duplicate of the claim it had refused"}],
                   follow=follow)
    if turned:
        res["appeal_block"], res["resend_rejected"] = None, turned
        said = f"EMA's A/R of {day(turned)} shows it as Rejected, so {grp or 'the payer'} will not answer it: work the refusal itself"
        return put("work_now", RESEND_UNCHANGED_RULE, _fit(f"{text}; {said}", said),
                   rows + [{"source": "ar", "kind": "answer", "date": turned, "text": f"EMA's A/R of {day(turned)}: the claim is Rejected"}])
    res["appeal_block"] = "call"
    by = next((str(d)[:10] for d in (deadline, _last_window(f, deadline, fx)) if d and str(d)[:10] >= today), None)
    nothing = (f"it holds no window open, so act by {day(by)}" if by and follow and str(follow)[:10] <= str(anchor or "")[:10] else
               f"no answer from the payer by {day(follow)}: follow up")      # (due the day it was seen: no answer was late, the last day is near)
    put("work_now", "follow_up_due", f"{text}; {nothing}" + (f".{conflict}" if conflict else ""), rows, follow=follow)
    # (work only an A/R shows: a note, a claim action. When its next look is due is the app's own reckoning, no answer owed by a day)
    return silence.mark(res, "follow_up_due", follow, text, silence.CHECK if (ev_row or {}).get("source") == "ar" else silence.ANSWER)


def _past_every_window(res: dict, fx: dict, row: dict | None, today: str) -> tuple[str, str | None] | None:
    """The day every window closed and its words, once today is past it and EMA's claim action shows no work still at the
    payer: the item's last window (and its payer's own limit, legal_deadline) and, for work at another payer (a bill to it
    after a reason that names it, the second payer's bill or its claim in EMA: settled.other_payer_window of `row`), that
    payer's own limit for the claim, whichever is later. None while any is open. One reading for _follow's follow-ups and
    for the second payer's work states (second_needs_new_answer, settled.second_pending_in_ema: the mend of 3 Dec 2026,
    which found them on Work now years after every window had closed)."""
    from . import settled as G
    lw = (res.get("last_window") or {}).get("date")
    basis = (res.get("last_window") or {}).get("basis")
    # guard A (P): a bill to another payer is pending at that payer, so its own limit for the claim must close too
    other_end, other_basis = G.other_payer_window(fx, row)
    if lw and other_end and other_end > lw:
        lw, basis = other_end, other_basis
    legal = res.get("legal_deadline")
    if lw and today > lw and (not legal or today > legal) and not _pending_action(fx):
        return lw, basis
    return None


def _window_row(day_: str, basis: str | None) -> dict:
    return {"source": "remitwatch", "kind": "window", "date": day_,
            "text": f"the last window closed on {day(day_)}" + (f" ({_short_label(basis)})" if basis else "")}


# work of one family recorded twice is one piece of work: a note about the resubmitted claim records the resend the 837
# dates, a call or portal note records the request the payer's received date dates
_WORK_FAMILY = {"resubmitted": "claim", "corrected": "claim", "secondary": "claim", "billed": "claim", "reprocess": "request",
                "call": "request", "appeal": "appeal", "sent": "appeal", "fax": "appeal", "records": "records"}
_WORK_OF = {"appeal": "appeal", "records": "records", "reprocess": "reprocess", "corrected": "corrected", "resubmitted": "resubmitted",
            "secondary": "secondary", "call": "call", "sent": "sent", "fax": "fax", "billed": "secondary"}


def _wait_of(fx: dict, work: str, ev_row: dict | None) -> int:
    f = fx["item"]
    stated = (ev_row or {}).get("wait_days")
    if stated:
        return int(stated)
    conn = fx.get("_conn")
    if conn is not None:
        return response_days(conn, f.get("payer_group"), work, f.get("payer_kind"))
    t = fx["ctx"].get("response") or {}
    g = (t.get("groups") or {}).get(f.get("payer_group") or "")
    base = int(g["p90"]) if g and (g.get("n") or 0) >= MIN_ANSWERS else (int(t["all"]["p90"]) if t.get("all") else DEFAULT_RESPONSE_DAYS)
    if work in ("corrected", "resubmitted", "sent_claim", "secondary"):
        return base + CLAIM_TRANSIT_DAYS
    if work in ("appeal", "records", "reprocess", "sent", "fax"):
        return max(base, APPEAL_WAIT.get(f.get("payer_kind") or "other", APPEAL_WAIT["other"]))
    if work in ("call", "follow_up"):
        return max(base, CALL_WAIT_DAYS)
    return base


SENT_AGAIN_RULE = "claim_sent_again"
LAST_DAY = "9999-12-31"         # no day at all: a wait on files that have not come has no end of its own


def sent_again(f: dict) -> dict | None:
    """The send that waits for its answer on a claim no payer answered, never sent or refused before the payer (its
    evidence's 'resent': detect._sent_again_waits; 'ema' where only EMA's reports show it: detect._out_in_ema), in words: {'on', 'due',
    'payer', 'text', 'row', 'source'}. None where there is none."""
    ev = _ev(f)
    r = ev.get("resent")
    if f.get("signal") not in CLAIM_SIGNALS or not isinstance(r, dict) or not r.get("on") or not r.get("due"):
        return None
    payer = r.get("payer") or payer_words(f)
    was = f", after EMA called it {r['was']} ({day(r['after'])})" if r.get("was") and r.get("after") else ""
    as_ = "" if r.get("same_claim") else f" as claim {r.get('claim')}"
    by, before = r.get("by"), day(_add(str(r["on"])[:10], -1))
    row = {"ema": f"EMA shows it sent to {payer} on {day(r['on'])}{as_}",
           "bill": f"EMA shows it billed to {payer} on {day(r['on'])}{as_}",
           # (EMA gives no day for that send: it went out after the visit's last send or answer)
           "after": f"EMA shows it sent to {payer} again after {before}{as_}"}.get(by, f"the claim files show it sent to {payer} on {day(r['on'])}{as_}")
    behind = bool(r.get("feed_behind"))
    if r.get("ema"):
        # (EMA's reports give no day for a claim that goes out: the first one that shows it does)
        rep = {"ar": "A/R", "production": "Production report"}.get(r["ema"], "claim status export")
        gone = (f"EMA has a new claim for this visit ({r.get('claim')}), first on the {rep} of {day(r['on'])}" if as_ else
                f"EMA's claim status went from {r.get('was')} to {r.get('now')}, first on the {rep} of {day(r['on'])}")
        return {"on": str(r["on"])[:10], "due": str(r["due"])[:10], "payer": payer, "row": gone, "feed_behind": behind, "source": r["ema"],
                "text": f"{gone}: {payer} " + (f"had until {day(r['due'])} to answer, and the files on hand stop before that day" if behind
                                               else f"has until {day(r['due'])} to answer")}
    return {"on": str(r["on"])[:10], "due": str(r["due"])[:10], "payer": payer, "row": row, "feed_behind": behind, "source": "837",
            "text": (f"Sent again after {before}" if by == "after" else f"Sent again on {day(r['on'])}") + f"{as_}{was}: {payer} " + (
                f"had until {day(r['due'])} to answer, and its remittances on file stop before that day" if behind else
                f"has until {day(r['due'])} to answer")}


def _cant_check(fx: dict, today: str) -> tuple[str, str] | None:
    """Why no source can show this item's answer, or None. A claim no payer answered when neither the payer's 835s nor
    EMA's postings reach the day its answer was due; a claim EMA's own books hold nothing for; a surgery-center (facility)
    claim with no remittance and no EMA posting at all (its money goes to another payee). Never one EMA's last word says did
    not reach the payer."""
    f = fx["item"]
    ctx = fx["ctx"]
    sig = f.get("signal")
    ev = _ev(f)
    none = ev.get("ema_nothing")
    if sig == "NO_ANSWER" and isinstance(none, dict):
        # EMA's books hold nothing for the claim (detect._ema_holds_nothing): no charge, no posting and no open balance, though
        # its reports reach well past the send. Nothing says it is owed and nothing says it was settled: never money to chase
        # in Work now, never closed. The one thing that settles it is EMA's own record of the claim
        return ("cant_check_not_in_ema", f"EMA's books hold nothing for this claim: its Production report ({day(none.get('production'))}) and its A/R "
                f"({day(none.get('ar'))}) show no charge, no posting and no open balance for this patient that day, and no remittance answers it. "
                "Look it up in EMA")
    # (EMA's last word says it never reached the payer: rejected, invalid or left in a batch, nothing sent since; or EMA has no claim for
    # the charge any more. No source is missing: there is no answer to look for, and its own step is to fix it or create it, and send it)
    never_sent = sig in CLAIM_SIGNALS and bool(unanswered.batch_of(f) or unanswered.held_word(f) or unanswered.in_ema_now(f))
    if sig == "NO_ANSWER" and not never_sent:
        due = ev.get("answer_due") or _add(ev.get("sent") or f.get("service_date"), 30)
        lasts = ctx.get("group_last_835") or {}
        grp = f.get("payer_group") or ""
        last835 = lasts.get(grp) or max((d for g, d in lasts.items() if grp and _family(g) == _family(grp)), default=None) \
            or ev.get("payer_last_remittance")
        # (EMA's own report shows it: a recent one, or one of any age that runs to the day the answer was due, as every other answer that
        # never came is read: silence.py. 57 claims of payers with no remittance stood here though it showed them open for months)
        prod_ok = _covered(ctx, f.get("service_date")) and (ctx.get("prod_fresh") or bool(due and (silence.reaches(fx) or "") >= due))
        if due and (not last835 or last835 < due) and not prod_ok:
            why = []
            why.append(f"no 835 from {payer_words(f, 'this payer')} after {day(last835)}" if last835 else
                       f"no 835 from {payer_words(f, 'this payer')} on file")
            why.append("EMA's Production report does not cover this date of service" if ctx.get("prod_as_of") and not _covered(ctx, f.get("service_date"))
                       else (f"EMA's Production report is from {day(ctx.get('prod_as_of'))}" if ctx.get("prod_as_of") else "no EMA Production report on file"))
            return ("cant_check_no_source", "No source can show the payer's answer: " + "; ".join(why) + ". Check the payer's portal.")
    tot = _ema_line_totals(fx)
    if tot["facility"] and not fx["r835"]["rows"] and not fx["ema"]["pays"] and not any(z["grp"] not in ("", "PR") for z in fx["ema"]["reasons"]) \
            and sig in ("NO_ANSWER", "EMA_DENIED") and not never_sent:
        return ("cant_check_facility", "The surgery center's facility claim: its remittances go to another payee, and EMA shows nothing "
                                       "posted. Check the facility's EOB.")
    # guard JLM (remitwatch.stakes.cant_check), after the base's own reasons and, like them, after expiry and every rule that
    # decides an item: a shared claim id's line no bill carries; an EMA denial needing an authorization, a twin visit's
    # notes or a level denial's record that the store does not hold
    from . import stakes
    return stakes.cant_check(fx)


def _covered(ctx: dict, svc: Any) -> bool:
    for b in ctx.get("boxes") or []:
        if b.get("scope") == "posted":
            continue
        if svc and (b.get("svc_lo") or "") <= str(svc) <= (b.get("svc_hi") or ""):
            return True
    return any(b.get("scope") == "posted" for b in ctx.get("boxes") or [])


def _hint_text(hint: dict, n: int = 240) -> str:
    """The archive rule's label and sentence as one basis ("Already paid by this payer, denied again: ..."), cut at the
    last sentence end before n characters (never mid-sentence), the payer's name kept as written."""
    label, text = str(hint.get("label") or "").strip(), str(hint.get("hint") or "").strip()
    out = f"{label}: {_lower(text)}" if label and text else (label or text)
    if len(out) > n:
        cut = max(out.rfind(". ", 0, n), out.rfind("; ", 0, n))
        out = out[:cut] if cut > len(label) else out[:n].rsplit(" ", 1)[0]
    return out.rstrip(" .;")


# the words that start a sentence the states continue after a colon: only these lose their capital (a payer's name never)
_SENTENCE_WORDS = ("The", "This", "That", "A", "An", "Not", "No", "Nothing", "Paid", "Put", "Already", "Settled", "Forwarded", "Moved",
                   "Marked", "Every", "Past", "Its", "It", "EMA's")


def _lower(t: str) -> str:
    w = str(t or "").split(" ", 1)[0]
    if w in _SENTENCE_WORDS and w != "EMA's":
        return t[:1].lower() + t[1:]
    return t


def posted_net_of_own_offset(f: dict) -> tuple[str, list] | None:
    """Sweep fix 2, P4: a REMIT_NOT_POSTED item whose payment added money to its own lines (a negative CAS) and took it back
    on the same remittance (PLB), with EMA holding what the payer kept (ema_checks._own_offsets, its evidence 'own_offset'):
    nothing to post. (basis, proof rows): the 835's add-on and the claims paid, the PLB and the deposit, each EMA posting."""
    o = _ev(f).get("own_offset")
    if not isinstance(o, dict) or int(o.get("cents") or 0) <= 0:
        return None
    x, on = int(o["cents"]), o.get("payment_date")
    cas = [c for c in o.get("cas") or [] if isinstance(c, (list, tuple)) and len(c) >= 4]
    plb = [p for p in o.get("plb") or [] if isinstance(p, (list, tuple)) and len(p) >= 2]
    ema = [e for e in o.get("ema") or [] if isinstance(e, (list, tuple)) and len(e) >= 3]
    codes = ", ".join(sorted({str(c[2]) for c in cas}))
    reasons = ", ".join(sorted({str(p[0]) for p in plb})) or "an adjustment"
    added = (f"; {usd(sum(int(c[3]) for c in cas))} of it the payer added to the lines ("
             + ", ".join(f"{c[0]} {c[2]} -{usd(c[3])}" for c in cas) + ")") if cas else ""
    cash = lambda c: usd(c) if c else "$0"      # noqa: E731  (zero as $0)
    rows = [{"source": "835", "kind": "proof", "date": on,
             "text": f"The 835 of {day(on)} paid {cash(o.get('claims_paid'))} on its claims{added}"},
            {"source": "835", "kind": "proof", "date": on,
             "text": f"On the same remittance the payer took {usd(x)} back (PLB {reasons}"
                     + (", naming this payment's own claim" if not cas else "") + f"): the deposit was {cash(o.get('deposit_cents'))}"}]
    rows += [{"source": "production", "kind": "payment", "date": e[0],
              "text": f"EMA posted {usd(e[2])} on {day(e[0])} under a check ending {tail(e[1]) or '?'}"} for e in ema]
    held = sum(int(e[2] or 0) for e in ema)
    first = min((str(e[0]) for e in ema if e[0]), default=None)
    lead = (f"EMA posted the {usd(held)} the payer kept" + (f" on {day(first)}" if first else "")
            + (" under another check" if o.get("unmatched") else "")) if ema else "EMA holds what the payer kept"
    if not cas:
        return (f"{lead}. The {usd(x)} the remittance took back from this payment's own claim on the same remittance (PLB "
                f"{reasons}, naming that claim): nothing to post", rows)
    return (f"{lead}. The {usd(x)} the remittance added to the line ({codes}) it took back on the same remittance (PLB "
            f"{reasons}): nothing to post", rows)


SHARE_CODES = ("1", "2", "3")
SHARE_NAMES = {"1": "deductible", "2": "coinsurance", "3": "copay", "187": "spending account share"}


def second_payer_named(fx: dict) -> tuple[str, str | None]:
    """The second payer by its own name, for words that tell a person whom to bill, call or not call: (the name, the group
    of many insurers it is one of, or None). The item's group names it, except a group of many insurers (a Medigap carrier,
    a self-funded plan's administrator, a Medicaid plan the group does not name: fax.shared_group), where EMA's own
    secondary payer of the visit does: never "do not call Medicare Supplement carriers" (the review of 11 Dec 2026, F7)."""
    second = _ev(fx["item"]).get("second_payer") or "the second payer"
    from . import fax, second_payer
    sent_to = second_payer.two_named(_ev(fx["item"]))
    if sent_to:
        return sent_to[0], None         # the first payer sent the claim to this insurer, whichever one EMA lists
    blue = second_payer.blue_plan(_ev(fx["item"]))
    if blue:
        return blue, None               # (another Blue plan than the group's: a company of its own)
    if fax.shared_group(second):
        named = next((ln.get("secondary_payer") for ln in fx["ema"]["lines"] if ln.get("secondary_payer")
                      and str(ln.get("secondary_payer")).strip().lower() not in ("none", "-", "")), None)
        # (EMA names none, or holds nothing of the bill: the insurer the first payer's remittance says it sent the claim on to)
        named = named or _ev(fx["item"]).get("second_name") or _ev(fx["item"]).get("forwarded_to")
        if named:
            return " ".join(str(named).split()), second
        return group_words(second), None    # (nobody names it: what kind of payer it is)
    return second, None


def limit_payer(fx: dict) -> str:
    """The payer whose limit dates the item, by its name in a sentence: the second payer of a share to bill, else the item's own."""
    f = fx["item"]
    return second_payer_named(fx)[0] if f.get("signal") == "SECONDARY_NOT_BILLED" else payer_words(f)


def first_payer_left(f: dict, when: str | None = None, share: str | None = None, of: bool = False) -> str:
    """What the first payer did with a second payer item's service, for every sentence that says it: 'paid $90.00 on Apr 1,
    2026 and left $30.00', or, for a service it paid nothing on and put wholly on the patient (evidence wholly_on_patient: a
    deductible, detect._snb_whole), 'put the whole allowed amount on the patient on Apr 1, 2026: $120.00'. Where a part of that
    was paid since, by the patient or by the first payer itself (evidence first_paid_since), the whole share, that payment and
    what is still open: '... on Apr 1, 2026 ($120.00) and paid $90.00 since; $30.00 is still open'. Never that it paid $0 and left
    something. `when`: its day, in words. `share`: the kind of share, named with its amount ('$120.00 (deductible)', or with
    `of`, '$120.00 of deductible')."""
    ev = _ev(f)
    # (an item sized at Medicaid's own price asks for less than the share: what is still open is the share, share_left_cents)
    owed, on = int(ev.get("share_left_cents") or f.get("shortfall_cents") or 0), when or day(f.get("payment_date"))
    since = int((ev.get("first_paid_since") or {}).get("cents") or 0)
    kind = "" if not share else f" of {share}" if of else f" ({share})"
    if not ev.get("wholly_on_patient"):
        newest, paid = ev.get("newest_answer") or {}, int(f.get("paid_cents") or 0)
        # (its lines were answered on more than one day: the remittance of that day holds its own part, and says so where that is what is open)
        own = bool(newest) and owed <= newest["left"] and newest["paid"] > 0
        by = f"{usd(newest['paid'])} on" if own else f"{usd(paid)} in all by" if newest and paid != newest["paid"] else f"{usd(paid)} on"
        return f"paid {by} {on}" + (f" and {usd(since)} more since," if since else "") + f" and left {usd(owed)}{kind}"
    whole = int(ev.get("patient_share_cents") or 0)
    if owed >= whole:
        return f"put the whole allowed amount on the patient on {on}: {usd(owed)}{kind}"
    return (f"put the whole allowed amount on the patient on {on} ({usd(whole)}{f', {share}' if share and not of else kind})"
            + (f" and paid {usd(since)} since" if since else "") + f"; {usd(owed)} is still open")


def medicaid_price_words(ev: dict, who: str = "it") -> str:
    """What a Medicaid plan as the second payer pays of a service the first payer put wholly on the patient, for every sentence
    that asks it: its own price, usually so much where its own remittances say (evidence medicaid_price_cents), else not on file
    here. Of a share left beside the first payer's payment, what that payment left of its price (medicaid_second.LESS_PAID). '' for
    any other second payer's item."""
    less = bool(ev.get("medicaid_less_paid"))
    if ev.get("second_payer_kind") != "medicaid" or not (ev.get("wholly_on_patient") or less):
        return ""
    price = int(ev.get("medicaid_price_cents") or 0)
    if less:
        return (f"{who} pays up to its own price less what the first insurer paid, about {usd(price)} here" if price else
                f"{who} pays up to its own price less what the first insurer paid, and its price for this code is not on file, so less may come")
    return (f"{who} pays up to its own price, usually {usd(price)} for this service" if price else
            f"{who} pays up to its own price, which for this code is not on file, so less may come")


# a second payer that paid nothing on the patient's earlier bills (detect._snb_second_history): at least this many answers,
# every one $0, on bills that left the same kind of share as the item's, the first and the last at least a year apart (one
# deductible year's $0 answers say nothing of the next; three bills six weeks apart across a year's end are two calendar
# years and one deductible season: the review of 11 Dec 2026, F4)
SECOND_NOTHING_MIN = 3
SECOND_NOTHING_SPAN_DAYS = 365


def second_pays_nothing(f: dict) -> dict | None:
    """The second payer's earlier answers for this patient when every one paid $0 and put the share on the patient (the
    evidence second_history: at least SECOND_NOTHING_MIN bills that left the patient a share of the item's kind, each
    answered by putting that whole share on the patient, the first and the last at least SECOND_NOTHING_SPAN_DAYS apart, and
    nothing paid on the bills it answered that left another kind), else None. The judges' read of 11 Dec 2026: a second
    payer whose answers came under another payer's name had paid $0 on every one of the patient's earlier claims and left
    the share to the patient; chasing it again was no work. A $0 answer that wrote the share off as contractual (the patient
    may not be billed) or asked for the first payer's payment (the claim is to be sent again) is no such answer: the
    follow-up stands (the second review of 11 Dec 2026, R2-2; evidence written before left_n was kept counts none). Never a
    Medigap carrier (it pays the coinsurance Medicare leaves by design: its $0 is a lapse or a misread answer for the payer
    to explain) nor a group of many insurers (its group's answers on the patient's earlier bills may be another insurer's):
    the review of 11 Dec 2026, F4. Never Medicaid: its member cannot be billed, whatever it answered before."""
    e = _ev(f)
    h = e.get("second_history")
    if not isinstance(h, dict) or not h.get("share") or int(h.get("n") or 0) < SECOND_NOTHING_MIN \
            or int(h.get("paid_cents") or 0) != 0 or int(h.get("other_paid_cents") or 0) != 0 \
            or int(h.get("left_n") or 0) != int(h.get("n") or 0):
        return None
    span = _days(h.get("first"), h.get("last"))
    if span is None or span < SECOND_NOTHING_SPAN_DAYS:
        return None
    from . import fax
    if e.get("second_payer_kind") in ("supplement", "medicaid") or fax.shared_group(e.get("second_payer")):
        return None
    return h


def _second_nothing_due(res: dict, fx: dict, got: dict, put) -> dict:
    """A second payer billed for the share whose answer is due and has not come (follow_up_due), when its earlier answers
    for this patient all paid $0 (second_pays_nothing): calling it is no work. The share is the patient's: move it to the
    patient and send one statement (BILL_PATIENT_RULES: EMA's reports are read first, so a balance EMA already holds on the
    patient's account is done). The same for a deductible its plan left to the patient on another bill of the year
    (second_payer.deductible_due). Any other state stands as given."""
    f = fx["item"]
    h = second_pays_nothing(f) if f.get("signal") == "SECONDARY_NOT_BILLED" else None
    if f.get("signal") == "SECONDARY_NOT_BILLED" and got.get("work_state") == "work_now" and got.get("rule") == "follow_up_due":
        from . import second_payer
        skips = second_payer.deductible_due(res, fx, got, put)
        if skips:
            return skips
        if not any(e.get("source") == "837" or e.get("kind") == "sends" for e in got.get("evidence") or []):
            # (its A/R shows the claim pending, and no claim file one sent since the first payer paid)
            again = second_payer.new_answer_needed(res, fx, put)
            if again:
                return again
    if not h or got.get("work_state") != "work_now" or got.get("rule") != "follow_up_due" or f.get("payer_kind") == "medicaid":
        return got                  # (a Medicaid member is never billed beyond what the state plan allows)
    second = second_payer_named(fx)[0]
    owed = int(f.get("shortfall_cents") or 0)
    follow, said = got.get("follow_up_on"), (got.get("nothing_by") or {}).get("said")
    rows = list(got.get("evidence") or []) + [{
        "source": "835", "kind": "history", "date": h.get("last"),
        "text": f"{whose(second)} answers to this patient's {h['n']} earlier bills ({day(h.get('first'))} to {day(h.get('last'))}"
                + (f", under the name {', '.join(h.get('under') or [])}" if h.get("under") else "") + "): each paid $0.00 and put "
                "the share on the patient"}]
    res["appeal_block"] = "bill"
    put("work_now", "second_pays_nothing", f"Bill the patient {usd(owed)}: nothing came from {second}"
        + (f" by {day(follow)}" if follow else "") + f", and its answers to this patient's {h['n']} earlier bills since "
        f"{day(h.get('first'))} each paid $0 and left the share to the patient. Do not call {second}", rows, size=owed)
    return silence.mark(res, "second_pays_nothing", follow, said or f"{second} has the claim for this share")


def _first_share_day(fx: dict) -> str:
    """The day the first payer first left the patient's share of the item's service on its bill: the earliest of its answers
    to the service (claim status 1 or 19, any payer group of its company, reversed since or not) that put a deductible,
    coinsurance or copay on the patient, else the item's own payment date (the newest such answer, detection's). A
    reprocessing of the claim after that answer is no new start for billing the second payer: EMA's posting of the first
    answer sent it (the review of 11 Dec 2026, F1)."""
    f = fx["item"]
    own = str(f.get("payment_date") or "")[:10]
    code, svc, grp = f.get("procedure_code"), str(f.get("service_date") or "")[:10], f.get("payer_group")
    days = [str(x.get("date") or "")[:10] for x in fx["r835"]["rows"]
            if x.get("line_key") and x.get("status") in ("1", "19") and x.get("code") == code and str(x.get("svc") or "")[:10] == svc
            and x.get("date") and _same_payer(row_group(x)[0], grp)
            and any(g == "PR" and c in SHARE_CODES and (a or 0) > 0 for g, c, a in x.get("adj") or [])]
    return min([d for d in days if d] + ([own] if own else []), default="")


def first_answer_in_ema(fx: dict, tot: dict) -> bool:
    """Whether EMA has posted the first payer's answer to a second payer item's service (`tot`: _ema_line_totals), for the reason and
    for the step that says to post it: its payment, or, where it paid nothing and put the service on the patient (evidence
    wholly_on_patient), its own $0 row or the write-down posted with it, for there is no payment to see."""
    return tot["ins_paid"] > 0 or (bool(_ev(fx["item"]).get("wholly_on_patient")) and (bool(fx["ema"]["pays"]) or tot["contractual"] > 0))


def second_bill_wait(res: dict, fx: dict, today: str, deadline: str | None, put) -> dict | None:
    """A second payer never billed whose first payer paid less than SECOND_BILL_DAYS ago, with no work on file and no
    crossover: the practice bills the second payer when EMA posts the first payer's payment, so nothing says yet that the
    bill was missed (the judges' read of 11 Dec 2026: an item listed five days after Medicare paid, before EMA had even
    posted the payment). It waits until SECOND_BILL_DAYS after that payment (the first payer's first answer that left the
    share: _first_share_day), then is work now (bill it) as before. The wait ends FOLLOW_UP_MARGIN days before the item's
    deadline (the second payer's filing limit) at the latest, as every wait on work nobody can confirm does (margin_cap):
    a share the first payer left late in the second payer's window is work at once, never held past it (the review of 11
    Dec 2026, F1). A crossover is listed only after its carrier's usual time (detect), and any work on file, EMA's claim to
    the second payer and a person's status decide before this. The basis says whether EMA has posted the first payer's
    payment yet (posting it is what sends the second claim). None when the wait has passed, and when EMA's posting wrote
    the share off (detection's ema_wrote_off_share: its balance closed with nothing from the patient or a second payer):
    the posting that sends the second claim has happened and closed the share instead, so nothing will bill the second
    payer, and the write-off has no owner. Work now at once (reverse the write-off, bill it), as before this wait (the
    release review's patient-1)."""
    f = fx["item"]
    ev = _ev(f)
    if f.get("signal") != "SECONDARY_NOT_BILLED" or ev.get("crossover") or ev.get("ema_wrote_off_share"):
        return None
    paid_on = _first_share_day(fx)
    follow = margin_cap(_add(paid_on, SECOND_BILL_DAYS), paid_on, deadline) if paid_on else None
    if not follow or today >= follow:
        return None
    first = first_words(f)
    second = second_payer_named(fx)[0]
    share = int(f.get("shortfall_cents") or 0)
    tot = _ema_line_totals(fx)
    whole = bool(ev.get("wholly_on_patient"))
    posted = "" if not tot["n"] else "; EMA has posted it" if first_answer_in_ema(fx, tot) else \
        "; EMA has not posted it yet, and posting it sends the second claim"
    own = str(f.get("payment_date") or "")[:10]
    again = f" (and again on {day(own)})" if own and own != paid_on else ""
    row = {"source": "835", "kind": "answer", "date": paid_on,
           "text": f"{first} {first_payer_left(f, day(paid_on) + again, ev.get('share'))}"}
    res["appeal_block"] = "waiting"
    when = (f"The second payer is billed within {SECOND_BILL_DAYS} days of that {'answer' if whole else 'payment'}: check on "
            f"{day(follow)} that {second} was billed" if follow == _add(paid_on, SECOND_BILL_DAYS) else
            f"{whose(second)} filing limit is {day(deadline)}: check on {day(follow)}, two weeks before it, that {second} was billed")
    did = (f"{first} {first_payer_left(f, day(paid_on) + again, ev.get('share'))}, for {second}" if whole else
           f"{first} paid on {day(paid_on)}{again}, leaving {usd(share)} for {second}")
    return put("waiting", "second_bill_wait", f"Not due yet: {did}{posted}. {when}", [row], follow=follow)


def share_paid_by_account(fx: dict) -> dict | None:
    """Sweep fix 2, P3: a SECONDARY_NOT_BILLED item whose own first-payer line, a payment that still stands, put the
    patient's share (PR-1, 2, 3) on the patient and set it off again with PR-187: the patient's spending account paid it
    through the payer, so nothing is left to bill a second payer for. Done, the 835 its proof: {'rule', 'basis', 'rows',
    'date', 'source', 'text', 'cents'}. None when the line's share nets to more than $1, when its payment was taken back, or
    when a later processing of the service by the same payer leaves a share (that one is the work)."""
    f = fx["item"]
    lk = f.get("line_key")
    if not lk:
        return None
    rows = standing_rows(fx["r835"]["rows"])
    own = next((x for x in rows if x.get("line_key") == lk), None)
    if own is None or (own.get("paid") or 0) - int(own.get("taken") or 0) <= 0:
        return None             # no payment of the line stands (reversed, or taken back by a recoupment): nothing proven
    adj = own.get("adj") or []
    share = [(rc, a) for g, rc, a in adj if g == "PR" and rc in SHARE_CODES and a > 0]
    off = -sum(a for g, rc, a in adj if g == "PR" and rc == "187" and a < 0)
    gross = sum(a for _rc, a in share)
    net = sum(a for g, rc, a in adj if g == "PR" and rc in SHARE_CODES + ("187",))
    if gross <= 100 or off <= 0 or net > 100:
        return None
    grp = row_group(own)[0] or f.get("payer_group") or "The first payer"
    for x in rows:
        if x is own or x.get("code") != own.get("code") or str(x.get("svc") or "")[:10] != str(own.get("svc") or "")[:10]:
            continue
        if (x.get("date") or "") > (own.get("date") or "") and (x.get("paid") or 0) > 0 and _same_payer(row_group(x)[0], grp) \
                and sum(a for g, rc, a in x.get("adj") or [] if g == "PR" and rc in SHARE_CODES + ("187",)) > 100:
            return None         # the payer answered the service again and left a share: that answer is the work
    paid, allowed = int(own.get("paid") or 0), own.get("allowed")
    lead = f"{grp} paid {usd(paid)}" + (" = allowed" if allowed is not None and int(allowed) == paid else
                                         f" of {usd(allowed)} allowed" if allowed else "")
    shares = ", ".join(f"PR-{rc} {usd(a)}" for rc, a in share)
    text = (f"{lead}; {shares} offset by PR-187 -{usd(off)}: the patient's spending account paid the share through the payer "
            f"(835 of {day(own.get('date'))}, check ending {own.get('check_tail') or '?'})")
    words = " and ".join(sorted({SHARE_NAMES[rc] for rc, _a in share}))
    basis = (f"Nothing to bill a second payer: {grp}'s 835 of {day(own.get('date'))} put the patient's {words} ({usd(gross)}) on the "
             "patient and took it off again with PR-187, as the patient's spending account paid it through the payer; nothing is "
             "left on the patient")
    return {"rule": "share_paid_by_account", "basis": basis, "cents": 0, "date": own.get("date"), "source": "835", "text": text,
            "payer": grp, "rows": [{"source": "835", "kind": "proof", "date": own.get("date"), "text": text}]}


def _from_second(f: dict, group: Any, second: Any) -> bool:
    """Whether money EMA posted under payer group `group` is a second payer item's second payer's. A Medicaid plan is named by
    its own remittances' group (Humana Medicaid) while EMA's payer name for it may read as the company's (Humana Healthy
    Horizons: Humana): the company's money on the claim is that plan's, for the company is never the first payer
    (detection leaves such a bill out: snb_same_payer)."""
    if _same_payer(group, second):
        return True
    if _ev(f).get("second_payer_kind") != "medicaid" or not group or _same_payer(group, f.get("payer_group")):
        return False
    from .settled import same_company
    return same_company(group, second)


def _second_payer_paid(fx: dict) -> dict | None:
    """A SECONDARY_NOT_BILLED item the second payer (or the patient) settled: EMA shows its payment after the first payer's
    remittance for at least half of what was owed."""
    from .second_payer import answered_on, from_the_first
    f = fx["item"]
    e = _ev(f)
    owed = int(f.get("shortfall_cents") or 0)
    second = e.get("second_payer")
    since = f.get("payment_date") or ""
    if owed <= 0:
        return None
    # (what EMA posted late of a remittance from before the first payer's answered less than this share: second_payer.answered_on)
    pays = [p for p in fx["ema"]["pays"] if (p["cents"] or 0) > 0 and answered_on(p) >= since
            and second and _from_second(f, p.get("group") or row_group({"payer": p.get("payer")})[0], second) and not from_the_first(fx, p)]
    cents = sum(p["cents"] for p in pays)
    if cents * 2 >= owed:
        p0 = pays[0]
        return {"rule": "second_payer_paid", "cents": cents, "date": p0["posted"], "payer": p0["payer"], "check_tail": p0["check_tail"],
                "source": "production", "text": f"Paid by {answer_words(dict(p0, group=second))}: EMA shows {usd(cents)} from it from {day(p0['posted'])} (check ending "
                                                f"{p0['check_tail'] or '?'}), against the {usd(owed)} "
                                                + ("left of its own price" if e.get("medicaid_price_cents") and e.get("medicaid_less_paid") else
                                                   "it usually allows" if e.get("medicaid_price_cents") else "the first payer left")}
    got = _second_paid_on_claim(fx, second, since) if second else None
    if got:
        return got
    tot = _ema_line_totals(fx)
    if tot["n"] and tot["pat_paid"] * 2 >= owed and tot["balance"] <= 0:
        return {"rule": "moved_to_patient", "cents": 0, "date": None, "payer": None, "source": "production",
                "text": f"Settled by the patient: EMA shows {usd(tot['pat_paid'])} paid by the patient and the line closed"}
    return None


def _second_paid_on_claim(fx: dict, second: Any, since: str) -> dict | None:
    """The second payer's payment EMA posted on another line of the item's claim (sweep 3's judges: a supplement paid a whole
    claim's coinsurance in one posting on one line). It settles this line's share only when the lines it was posted on carry
    a credit at least as large as what this line still shows open, the payment covers that beside what those lines needed
    from the second payer themselves (ema_checks.next_payer_need), and the claim as a whole has nothing open. A posting
    before the first payer's answer, another payer's money, a credit on a line the second payer never paid, or its payment
    of the other line's own share beside the first payer's duplicate, is no such proof. Worth what this line shows open,
    never the whole posting."""
    from .ema_checks import next_payer_need
    from .second_payer import answered_on, from_the_first
    e = fx["ema"]
    lines = e.get("claim_lines") or []
    own = {(ln["link"], ln["svc"], ln["cpt"]) for ln in e["lines"]}
    pays = [p for p in e.get("claim_pays") or [] if p["cents"] > 0 and answered_on(p) >= since
            and _from_second(fx["item"], p.get("group") or row_group({"payer": p.get("payer")})[0], second) and not from_the_first(fx, p)]
    if not (pays and lines and own):
        return None
    on = {(p["link"], p["svc"], p["cpt"]) for p in pays}
    mine = sum(max(0, ln["balance"]) for ln in lines if (ln["link"], ln["svc"], ln["cpt"]) in own)
    credit = -sum(min(0, ln["balance"]) for ln in lines if (ln["link"], ln["svc"], ln["cpt"]) in on)
    whole = sum(ln["balance"] for ln in lines)
    cents = sum(p["cents"] for p in pays)
    if mine <= 0 or credit < mine or whole > 0:
        return None
    # the first payer's own answers to the bill's services, as (day, status, charge, paid, the share it left)
    said: dict[tuple, list] = {}
    for x in fx["r835"].get("bill_rows") or []:
        if x["line_key"] and _same_payer(row_group(x)[0], fx["item"].get("payer_group")):
            share = sum(a for g, rc, a in x["adj"] if g == "PR" and rc in SHARE_CODES + ("187",))
            said.setdefault((x["svc"], x["ocode"] or x["code"]), []).append((x["date"], x["status"], x["charge"], x["paid"], share))
    need = sum(next_payer_need(said.get((ln["svc"], ln["cpt"]), ()), ln["pat_paid"], ln["written"]) for ln in lines
               if (ln["link"], ln["svc"], ln["cpt"]) in on)
    if cents - need < mine:
        return None
    p0 = pays[0]
    codes = sorted({str(p["cpt"]) for p in pays if p.get("cpt")}) or ["other"]
    where = (f"posted on the claim's {codes[0]} line. That line's" if len(codes) == 1 else
             f"posted on the claim's {', '.join(codes)} lines. Those lines'")
    text = (f"Paid by {answer_words(dict(p0, group=second))}: EMA shows {usd(cents)} from it from {day(p0['posted'])} (check ending {p0['check_tail'] or '?'}), "
            f"{where} credit of {usd(credit)} covers the {usd(mine)} this line still shows open, and the claim has nothing open")
    return {"rule": "second_payer_paid", "cents": mine, "date": p0["posted"], "payer": p0["payer"], "check_tail": p0["check_tail"],
            "source": "production", "text": text, "posted_on": codes}


def _c7_policy(f: dict, ctx: dict) -> tuple[dict | None, str]:
    """The owner's 'accept' for a C7 item (a payer group x reason): the group-wide pattern 'group|||reason', or every top
    code's pattern 'group|code||reason' accepted."""
    pol = ctx.get("policy") or {}
    e = _ev(f)
    grp, reason = f.get("payer_group") or "", str(e.get("reason") or f.get("carc") or "")
    wide = pol.get(f"{grp}|||{reason}")
    if wide and wide.get("decision") == "accept":
        return wide, _policy_words(f"{grp}|||{reason}")
    codes = [c for c, _v in e.get("top_codes") or []]
    got = [pol.get(f"{grp}|{c}||{reason}") for c in codes]
    if codes and all(g and g.get("decision") == "accept" for g in got):
        return got[0], f"{whose(grp)} {reason} denials of " + ", ".join(codes)
    return None, ""


def _carcs_text(fx: dict, posted: bool = False) -> str:
    """The item's reasons with their groups, as its own remittance gives them (CO-97, not 97). The reason the item is worked by
    comes first, also where EMA's outcome names only another one of the line (CO-119 with CO-97 beside it: a page that argued
    the units while its why line said the service was bundled). A code only EMA posted is EMA's, never the payer's answer: thirteen
    pages said "answered CO-96, CO-15" of a line the payer had refused with CO-96 alone (29 Dec 2026). `posted`: what EMA wrote off
    under, every code it posted."""
    f = fx["item"]
    said = [str(c) for c in (fx.get("outcome") or {}).get("carcs") or []]
    carc = str(f.get("carc") or "")
    g = _carc_group(fx)
    if said and not posted:
        mine = {f"{a[0]}-{a[1]}" for x in own_rows(fx) for a in [*(x.get("adj") or []), *(x.get("cadj") or [])]}
        given = [c for c in said if c in mine]
        said = given if given or (mine and carc) else said
    if said:
        own = [] if not carc or any(c.split("-")[-1] == carc for c in said) else [f"{g}-{carc}" if g else carc]
        return ", ".join(own + said)
    return f"{g}-{carc}" if g and carc else (f"reason {carc}" if carc else "the denial")


def _open_basis(fx: dict, late: bool = False, act_by: str | None = None) -> str:
    """The basis of an automatic Work now: what the item is and what EMA did with it, and the date to act by (not when
    the item is open only under a later window: that window's date leads the basis then). act_by: the payer's own last
    day, when the date the item shows has passed and that day has not: it is the date to act by, with the one gone."""
    f = fx["item"]
    o = fx.get("outcome") or {}
    deadline, _b = _deadline(f)
    oc = o.get("outcome")
    words = {"auto_written_off": "EMA's posting rule wrote it off the day the remittance posted; nobody worked it",
             "written_off_while_pending": "EMA wrote it off the day it posted, while the payer was still waiting for information",
             "lost_to_timely_filing": "written off for late filing after an earlier denial",
             "written_off_at_posting": "written off in EMA the day the remittance posted",
             "contractual_at_posting": "written off as contractual in EMA the day the remittance posted",
             "written_off_later": "a person wrote it off in EMA later, on a day with no remittance",
             "contractual_later": "written off as contractual in EMA later",
             "paid_after_partial": "EMA shows part of it paid since",
             "paid_after_other": "another payer paid part of it since",
             "paid_before": "EMA shows the line paid before this denial: check whether the denial still matters",
             "open": "EMA shows it open", "action": "EMA shows a claim action on it"}
    second = second_payer_named(fx)[0]      # (one insurer to call, never a group of many: "ask Medicare Supplement carriers")
    from . import second_payer, settled as G
    two_named = second_payer.two_named_words(f, _ev(f)) if f.get("signal") == "SECONDARY_NOT_BILLED" else None
    # #706 (a): a new claim to the payer the denial points to that EMA's A/R shows is a day of work, though no rule holds
    # the item: its words name the claim, its payer and its status, never 'nobody has worked it' (the review of 7 Dec 2026,
    # K706-3)
    claimed = G.new_claim_words(fx)
    # sent again and refused the same way, or paid and then taken back (the read of 24 Dec 2026: "nobody has worked it" on a
    # claim refused three times, and on a line the payer had paid)
    from .answer_steps import again_words, answered_before, back_words, moved_in_ema
    again = None if claimed else back_words(f, fx) or again_words(f, fx) or moved_in_ema(f, fx)
    since = answered_before(f, fx)          # (an earlier answer of the payer's: what nobody did is after the last one)
    if oc == "lost_to_timely_filing" and early_late_filing(fx):
        words[oc] = "EMA wrote it off as filed late, though no remittance says so"
    ev = _ev(f)
    # (a claim its payer answered in part, NA1 and NA9: the lines it left unanswered are what no answer is on file for)
    of = f" for {', '.join(ev['codes'])}" if ev.get("answered_in_part") and ev.get("codes") else ""
    from . import ema_only
    how = ema_only.unpaid_how(f)            # (an answer EMA holds with no reason beside it: what it shows, never "denied")
    if how in ("taken_off", "taken_back") and oc in ("contractual_at_posting", "contractual_later"):
        oc = None                           # (its words say it)
    head = {"NO_ANSWER": f"No answer from the payer on file{of}", "REJECTED_PRE_PAYER": "Never reached the payer",
            "NOT_SENT": "Never left EMA", "EMA_DENIED": ema_only.BASIS.get(how, "Denied in EMA, no remittance on file"),
            "SECONDARY_NOT_BILLED": two_named or f"Nothing from {second} on file: " + (
                f"the first payer sent it the claim, so ask {second} for its answer on the share" if ev.get("crossover") else
                "bill it for the share the first payer left")
            + (" (the whole allowed amount)" if ev.get("wholly_on_patient") else "")
            + (f"; {medicaid_price_words(ev)}" if medicaid_price_words(ev) else "")}.get(
        f.get("signal") or "", f"Not paid; {claimed or again}" if claimed or again else
        "Not paid and nobody has worked it" + (" since the last answer" if since else ""))
    head = unanswered.head(f) or head       # (a claim that never reached its payer says so: EMA's print batch, rejected, invalid)
    from . import cancelled
    withdrawn = cancelled.words(f)
    if withdrawn:
        head = f"Not paid: {withdrawn}, and nothing was billed in its place"
    tail_ = f"; {words[oc]}" if oc in words and not (oc == "paid_before" and not paid_before_open(fx)) else ""
    tail_ += _money_tail(fx)
    if (claimed or again or since) and oc == "auto_written_off":
        tail_ = "; EMA's posting rule wrote it off the day the remittance posted"
    rest = _ev(f).get("rest_denied")
    if isinstance(rest, dict) and int(rest.get("cents") or 0) > 0:
        # paid in part after the denial, and the rest denied again (detect.rest_denied): the rest is the work, and its next
        # step is the one its reason calls for (a corrected claim for missing information or coding, else an appeal)
        why = ", ".join(rest.get("reasons") or [])
        step = {"correct_and_resubmit": "correct the claim and send it again for the rest",
                "appeal": "appeal the rest"}.get(str(f.get("actionable") or ""), "check why, and appeal the rest if it is owed")
        head = (f"Paid {usd(rest.get('paid'))} on {day(rest.get('date'))}, and {usd(rest.get('denied') or rest['cents'])} of it "
                f"denied again" + (f" ({why})" if why else "") + f": {step}")
    part = fx.get("paid_first_partial")
    if part and part.get("services"):
        # the first payer paid the claim's other services and left these to the patient (_left_by_first)
        from .followup import _and
        none, some = [c for c, paid in part["services"] if not paid], [f"only {usd(paid)} of {c}" for c, paid in part["services"] if paid]
        what = _and((["nothing of " + _and(none)] if none else []) + some)
        when = f" ({day(part['date'])}" + ("" if part.get("in_835") else ", no 835") + ")"
        tail_ = (f"; {part['payer'] or 'the first payer'} paid " + (f"{usd(part['paid'])} first{when}, {what}" if part["paid"] else f"{what}{when}")
                 + f": Medicaid owes up to {usd(part['owed'])} as second payer")
    elif part:
        # the first payer paid part of what Medicaid allows (paid_first_elsewhere): the rest is still Medicaid's to pay
        tail_ = (f"; {part['payer'] or 'the first payer'} paid {usd(part['paid'])} first ({day(part['date'])}"
                 + ("" if part.get("in_835") else ", no 835") + f"), under the {usd(part['worth'])} this service should bring: "
                 f"Medicaid owes up to {usd(part['owed'])} as second payer ({usd(part['open'])} open in EMA)")
    owed = fx.get("rest_missing")
    if owed:
        # (a short payment others paid part of: who paid what, and what is left to ask for)
        tail_ += f"; {_rest_paid_words(f, owed, _ema_line_totals(fx))}, so {usd(owed['left_cents'])} is still missing"
    gp = (fx.get("jlm") or {}).get("global_part")
    if gp:
        # the global service answered some of the claim's codes on another claim (JLM follow-up 2): the rest is the work
        from . import stakes
        tail_ += "; " + stakes.global_part_words(gp)
    hint = _archive_hint(f)
    if hint and f.get("signal") not in CLAIM_SIGNALS and _hint_text(hint) and not withdrawn:
        # the 835 archive's reading of the item (a likely 'done' is never done without a person: check it first)
        tail_ = "; " + _hint_text(hint) + ("; check it before working the item" if hint["state_hint"] == "done" else "") + tail_
    if act_by and not late:
        return head + tail_ + f"; {_act_by_words(deadline, act_by)}"
    return head + tail_ + (f"; act by {day(deadline)}" if deadline and not late else "")


def _money_tail(fx: dict) -> str:
    """What the insurance money EMA shows on an open denial's line is (ema_money_words), for its basis: only a denial paid
    nothing, and never beside the archive's own words of a line paid beside it."""
    f = fx["item"]
    if f.get("category") not in ("denial", "bundling") or (f.get("paid_cents") or 0) > 0 or "another line was paid" in _hint_text(_archive_hint(f) or {}):
        return ""
    said = ema_money_words(fx)
    return f"; {said}" if said else ""


def _act_by_words(deadline: str | None, act_by: str) -> str:
    """The day to act by of an open item past the date it shows and inside the payer's own last day (9e4ea8e): that day,
    and that the earlier date has passed. One sentence for a one-off item (_open_basis) and for an item that stands for
    many claims (release check F1)."""
    return f"act by {day(act_by)}, the payer's own last day (the earlier date, {day(deadline)}, has passed)"


# --------------------------------------------------------------------------------------------------------- public API
# More items than this, and more than one in a hundred, that the rules trip over are a fault of the rules, not of one claim's records: the
# step fails as a whole, and safe mode keeps the last good list
ODD_ITEMS = 25
# a state for an item the rules tripped over (detect._odd_items)
ODD_RULE = "cant_check_odd"
ODD_WORDS = ("RemitWatch could not work this claim out: something in its records is not as the rules expect. Look it up in EMA and work it by "
             "hand. The fault is in the log for the people who look after RemitWatch.")


def not_one_items(exc: BaseException) -> bool:
    """Whether an error is the host's or the store's own (no memory, a locked or damaged store), which passing one item by never mends."""
    return isinstance(exc, (MemoryError, sqlite3.OperationalError)) or type(exc) is sqlite3.DatabaseError


class Odd(dict):
    """The items the rules tripped over, {finding id: the error}: told to the caller, and never more than a few of many (ODD_ITEMS)."""

    def __init__(self, of: int):
        super().__init__()
        self.most = max(ODD_ITEMS, of // 100)

    def put(self, fid: str, exc: Exception) -> None:
        if not_one_items(exc) or len(self) >= self.most:
            raise exc
        self[fid] = exc


def facts_apart(conn: sqlite3.Connection, items: list[dict], *, odd: Odd | None, **kw: Any) -> dict[str, dict]:
    """facts_of for many items, where one claim whose records break it never costs the others their facts (the past-date reruns of 1 Jan 2027:
    one claim of 15,000 left every item without a state): the items are halved until the odd one stands alone, which goes to `odd`."""
    try:
        return facts_of(conn, items, **kw)
    except Exception as exc:        # noqa: BLE001  (raised again unless one item alone is the cause, which the caller logs)
        if odd is None or not_one_items(exc):
            raise
        if len(items) == 1:
            odd.put(items[0]["finding_id"], exc)
            return {}
        half = len(items) // 2
        return {**facts_apart(conn, items[:half], odd=odd, **kw), **facts_apart(conn, items[half:], odd=odd, **kw)}


def states_of(conn: sqlite3.Connection, items: Iterable[dict], *, outcomes: dict | None = None, today: str | None = None,
              facts: dict | None = None, moved: dict[str, str] | None = None, odd: Odd | None = None) -> dict[str, dict]:
    """The state of many items at once: {finding id: state_of's answer}. items: finding rows (dicts); outcomes:
    ema_checks.line_outcomes' answer when the caller has it (the detection run passes its own); moved: _rw's; odd: takes the items the
    rules trip over, which are left out of the answer (without it such an item raises, as on its own page). Gathered 500 at a time."""
    t = _today(today)
    items = [dict(f) for f in items if f.get("finding_id")]
    ctx = _context(conn, t)
    ctx["moved"] = moved
    ctx["response"] = response_table(conn)
    out: dict[str, dict] = {}
    kept = len(items) > ONE_PASS and _keep_persons(conn)
    try:
        return _states_of(conn, items, outcomes, t, facts, ctx, out, odd)
    finally:
        if kept:
            _drop(conn, PERSONS)


def _states_of(conn: sqlite3.Connection, items: list[dict], outcomes: dict | None, t: str, facts: dict | None, ctx: dict,
               out: dict[str, dict], odd: Odd | None = None) -> dict[str, dict]:
    for part in _chunks(items, 2000):
        fx_all = facts or facts_apart(conn, part, odd=odd, outcomes=outcomes, today=t, context=ctx)
        for f in part:
            fx = fx_all.get(f["finding_id"])
            if fx is None:
                continue
            fx["_conn"] = conn
            try:
                out[f["finding_id"]] = _public(decide(fx, t, conn))
                if f.get("signal") == "EMA_DENIED" or f.get("category") in ("denial", "bundling"):
                    # the reasons of the denial's own standing answers: once.listed_once lets a denial wait under a credit the
                    # patient settled (#677) only when every one of them is NOT_OURS_OR_NOT_COVERED (release check F7b)
                    out[f["finding_id"]]["own_reasons"] = sorted({str(c) for x in standing_rows(own_rows(fx))
                                                                  for _g, c, a in x["adj"] if a and c})
                if fx.get("paid_first_partial"):
                    # what the second payer still owes after a first payer's partial payment, for the size the detection run
                    # stores (detect._set_states; F1's routed need, money-9's second half)
                    out[f["finding_id"]]["paid_first_partial"] = dict(fx["paid_first_partial"])
            except Exception as exc:        # noqa: BLE001  (raised again, or kept apart for the caller to log)
                if odd is None:
                    raise
                odd.put(f["finding_id"], exc)
                out.pop(f["finding_id"], None)
            finally:
                fx.pop("_conn", None)
    return out


def state_of(conn: sqlite3.Connection, item: dict, *, outcome: dict | None = None, today: str | None = None) -> dict:
    """The state of one item: {'work_state', 'follow_up_on', 'state_basis', 'evidence': [...]} and, for the story,
    'rule' (what decided it), 'label', 'person' (a person's status decided it), 'proof' (for done), 'deadline' and its
    basis, 'work' (the newest work seen), 'answered' (the payer's answer since), 'appeal_block' (why a bulk appeal must
    leave it out: paid, credit, reprocessed or waiting; None when it may go), 'credit_cents'. item: a finding row (dict).
    outcome: its ema_checks.line_outcomes value when the caller has it."""
    fid = item.get("finding_id") or "item"
    item = dict(item, finding_id=fid)
    return states_of(conn, [item], outcomes={fid: outcome} if outcome else None, today=today)[fid]


def _public(res: dict) -> dict:
    res["label"] = LABELS.get(res.get("work_state") or "", "")
    return res


def stored_state(item: dict) -> dict | None:
    """The state the detection run stored on the item (work_state, follow_up_on, state_basis), or None."""
    if item.get("work_state") in STATES:
        return {"work_state": item["work_state"], "follow_up_on": item.get("follow_up_on"), "state_basis": item.get("state_basis"),
                "label": LABELS[item["work_state"]]}
    return None
