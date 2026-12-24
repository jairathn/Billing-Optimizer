"""Ask's tool for the Insurers page (remitwatch/api_chat.py registers it): what each insurer and plan pays for each code, whether that
is under Medicare's fee or the practice's own contract, who pays the least for a code, which insurer to start with, what changed since
the year before, what each clinician is paid for a code at each office, and the payments behind a price. And the map's other pages: the
contracts on file, the prices that moved and the new plans, the clinicians a plan may not have set up, and the surgery center's fees.

Every figure is worked out by the page's own readers (insurer_map_read) over one state of the store, so Ask and the page can never
disagree. Money is given in dollars and a percent as the page draws it. A reader's sentence (no map yet, a map that is behind, the
other site) is passed on as it is. A document's `insurers` block (written) is the same views again, every row of them, written into the
file by the server: the model never copies a figure into a report. The meeting sheet is one more view there, for a paper to hand over.

Nothing the page shows is held back (the owner, 22 Dec 2026: "a chatbot with full data access"). So each price says how many payments
it rests on, how many of them were that amount, and whether fewer than MIN_PATIENTS patients are behind it, and a code whose payments
do not agree gives the amounts that were paid. Only a code with too few payments for any price is counted and not described. A plan
with few patients has no name in the map itself, so it has none here. Never given: a claim's id, the map's own ids, and what a person
wrote beside a contract (its note, and the name of the file it came from), which may name anyone. The page keeps the owner's password; Ask answers everyone signed in (the owner's decision of 7 Dec 2026: Ask is not locked to owners)."""
from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import date
from typing import Any, Callable, Iterator

from . import activity, codes, contracts, detect, insurer_center, insurer_key, insurer_map as im, insurer_map_read as read, insurer_moves, insurer_signs, runtime
from .api_chat import DOC_CELLS, MAX_LIST, MAX_ROWS, ToolError, _api, _dollars, _fold, _given, _takes, _text

PAGE = "Insurers"
TAKES = {"list": ("insurer", "show", "order", "against", "percent"), "plan": ("insurer", "code", "service", "against", "percent"),
         "code": ("code", "insurer", "part", "place", "clinician"), "changes": ("insurer", "code", "service"),
         "who": ("insurer", "code", "part", "place", "year"), "payments": ("insurer", "code", "part", "place", "clinician", "year"),
         "prices": ("insurer", "service", "show", "order", "against", "percent"), "contracts": ("insurer", "code"),
         "moves": ("insurer", "code", "service"), "signs": ("insurer",), "center": ("insurer", "code", "year")}
# what a document's block takes beside those: the meeting sheet's half for the insurer; and prices there is every one of them as one table, plan by plan
MADE = {"sheet": ("insurer",), "prices": ("insurer", "service", "against", "percent", "show")}
NEEDS = {"plan": ("insurer",), "code": ("code",), "who": ("insurer", "code"), "payments": ("insurer", "code"), "sheet": ("insurer",)}
SUCH_AS = {"insurer": "the name of an insurer or a plan, or part of it", "code": "such as 99213"}
# the list's orders, each the way round the question means it: the field, and 1 for the lowest first
ORDERS = {"money": ("year_allowed_cents", -1), "gain": ("gain_cents", -1), "percent": ("pct", 1), "change": ("change", 1)}
AGAINST = {"medicare": "Medicare's fee", "others": "your other insurers", "contract": "your contract"}
PARTS = {k or "whole": words for k, words in im.PARTS.items()}
# the most rows one answer holds. What is left out is always counted beside them
MOST_PLANS, MOST_INSURERS, MOST_ROWS, MOST_CHANGES, MOST_APART = 40, 25, 40, 25, 10       # (MOST_APART: drugs, and codes with no one price)
MOST_PRICES = 25
MOST_CONTRACTS, MOST_SIGNS, MOST_AT_CENTER = 25, 20, 25
HIGHEST = 10            # of a code's rows, those kept for the highest prices, when there are more than MOST_ROWS
SEVERAL = 5             # plans answered at once, where a name fits several and one code or service is asked for
NAMED = 10              # plans named in one sentence or list of names, and three times as many insurers

# sentences of the page itself (PAGE_WORDS: static/insurers.js has them word for word), then this tool's own
PRICE = "A price is what the insurer allows for one unit of a code: its own part plus the patient's."
ENOUGH = (f"A price is compared only when at least {im.FEW_LINES} payments back it and at least {im.PRICE_SHARE:.0%} of them are the same "
          "amount.")
COMPARED_ONCE = f"A price is compared once at least {im.FEW_LINES} payments back it."
NO_PROMISE = "It is a measure of the months shown, not a promise about next year."
FULL_PRICE = ("We read it on payments at full price only: the insurer paying first, the first procedure of the day, no modifier that changes "
              "the price.")
CONTRACT = "This is a contract question. None of it can be appealed."
NOT_ALL = "No practice gets all of this. Use it to choose where to start."
NO_FEES = "Your contract's own fees are not on file, so this page cannot say whether it paid what it agreed to."
OWN_CHARGE = "No code is compared with more than your own average charge for it."
OR_OWN_CHARGE = ", or your own average charge where that is lower"
NOTHING_MOVED = f"No price that can be compared with last year's moved by {im.CHANGE_MIN:.0%} or more"
EVERY_YEAR = "These add up every year on file."
ONE_LIST = "Plans on one price list share a row. A plan whose own payments show another price has its own."
NONE_PAID = "No insurer of this kind paid you in these months."
NO_OFFICE = "Office not known"
TWO_YEARS = f"That takes {im.PRICE_LINES} payments in both years."
PAGE_WORDS = (PRICE, ENOUGH, NO_PROMISE, FULL_PRICE, CONTRACT, NOT_ALL, NO_FEES, OWN_CHARGE, OR_OWN_CHARGE, NOTHING_MOVED, EVERY_YEAR,
              ONE_LIST, NONE_PAID, "Nothing is known yet of", "other: too little of what it paid has", "others: too little of what they paid has",
              "No plan can be compared yet", COMPARED_ONCE, TWO_YEARS, "No payment at full price is on file for",
              "Every insurer you can negotiate with pays at least", "as far as its prices can be read", "No insurer has paid you for", NO_OFFICE)
GAIN = ("gain is what these months' services would allow at what they are compared with, less what they allow at the prices now. Only the insurers you "
        "can negotiate with have one, so a total or a ranking of gains is of those alone: say so, and name a plan under the comparison that it leaves "
        "out. Never give a gain without its two parts where they stand beside it: gain_from_the_insurer and gain_from_patients are split as these "
        "months' payments on those codes were, so say that the split is an estimate.")
FEW_PATIENTS = f"fewer than {im.MIN_PATIENTS} patients: for inside use, the meeting sheet leaves it out"
COMPARED = ("compared_with says what a percent and a gain are against: write those words beside them, your own charge too where they name it. A person "
            "never reads 'comparison' or 'comparison price'.")
THIN = f"pct_rests_on is what a percent is read on: say it where that is one code or fewer than {im.PRICE_LINES} payments."
SHARE_OF = ("of_your_money_pct is of all the money allowed in these months, the government's plans and those too small to name included. What an "
            "insurer paid is another figure (the imap_uses table, by query).")
LIST_PRICE = im.PRICE_FROM["list"]
ALLOWED = "Write that an insurer allows or allowed a price, never that it paid it: its own payment is less by the patient's part."
SAY_ON = (f"Say a price that rests on fewer than {im.PRICE_LINES} payments with its count. allowed_exactly_this_on counts the payments of the price's "
          f"whole year of services (with price_moved: those since that month), and for a price read '{LIST_PRICE}' those of every plan on the list: never "
          "give them as the plan's payments in these months (units_in_these_months are).")
NO_ONE_PRICE = "no_one_price: the payments do not agree on an amount, so give what was allowed and on how many payments, never one price."
ONE_WAY = "prices are of the way named in billed_as alone: other_ways_billed has the lowest and the highest of each other way, so say which way a price is of."
FLAT = ("one_flat_pct_of_medicares_fee: most of the plan's codes are paid at about that share of Medicare's fee, as a contract at a percent of "
        "Medicare would pay them. It is read from payments and proves no contract.")
OTHER_PAYMENTS = "The code's other payments are in the lines table (query)."
# against the practice's own contract: how a payment is held to it (the words of its page), and what may be said of it
CHECKED_SO = ("Each payment at full price is checked against the contract's fee for its code, part and place, or against your own charge where "
              "that is lower: no insurer pays more than you charge. It is as agreed when what was allowed for one unit is within 1% of that.")
ITS_DAYS = "Only payments for services inside the contract's dates count, and they reach at most 24 months back."
NOT_OFFSET = "What was paid over a fee is never taken off what was short."
NO_CONTRACT_HERE = "No contract of yours is on file for it, so this page cannot say whether it paid what it agreed to."
SHORT_IS = ("short_of_your_contract is what the payments under a fee were short of it, in all and not in a year: never call it a gain. Say on how many "
            "payments it was read and of which days (your_contracts has them), and that the fee is to be checked in the contract before the insurer "
            "is asked for the rest. short_payments are the Worklist's own items, found without the contract.")
NEVER_SAID = ("Where a note says that no contract is on file for a plan, or that none of its payments can be compared yet, never call the plan underpaid "
              "nor paid right: say that it cannot be told.")
ON_CONTRACT = ("A contract of yours is on file for a plan asked about: against='contract' says whether each payment was what it agreed to, and "
               "view='contracts' has its fees and days.")
MOVED_SO = (f"month is the first month of service at the price since. A move shows once at least {insurer_moves.SIDE_LINES} payments on each side of it are "
            "at one amount.")
A_YEAR = ("a_year is what one year of these services comes to at the price since, less what it does at the one before, the patients' part included: "
          "below zero it costs the practice.")
OF_THESE_MONTHS = ("in_these_months is what the services of the months on file come to at the price since, less what they do at the one before, the "
                   "patients' part included: below zero it costs the practice. It is of these months alone, so say how many they are.")
NOT_WHY = ("A payment shows what was paid, not why. A change here can be a new list of prices, a contract that ended, or a mistake. Ask the insurer "
           "before you treat it as your new price.")
NO_REASON = NOT_WHY + " Never say which of these it was."
ASKS_FOR_IT, FEW_SINCE = "the worklist asks for the difference", "few: a change, or a mistake?"
ABOUT_MOVES = {"up": "Check that your own charge is still above each new amount, so that it does not hold the payment down.",
               "medicare": ("These prices moved by about the same percent as Medicare's own fee from one year to the next, as a price does that is set as a share "
                            "of that fee."),
               "apart": ("Drugs and skin substitutes are priced by the product, and radiation is counted apart. None of this is in the figures above.")}
MOVES_FAILED, NEXT_TRIES = "The newest analysis could not work out the price changes", "The next one tries again."
NO_MOVE, NO_NEW = "No price that can be told moved in these months.", "No plan with 11 patients or more paid you for the first time in the last months."
NEW_IS = ("These plans paid you for the first time in the last months. It may be a plan you know under a new name. A plan with fewer than 11 patients is "
          "not named here.")
TOO_SHORT = "A plan can be told to be new once 12 full months of payments are on file."
WHOSE_MOVE = ("payments_before, payments_since and the dollars are those of the plans a row names, added up. Where an insurer or a plan was asked for, "
              "moved_alike_at names its price list's other plans whose price moved the same way: none of their payments or dollars is counted.")
WHOSE_MOVE_THERE = "Payments and dollars are those of the plans a row names, added up."
SIGNS_ARE = ("A plan that has a clinician wrong on its list refuses their claims until someone calls. These are the refusals that speak of a "
             "clinician or of the plan's network, and what the plan paid since.")
ONLY_THE_PLAN = ("Only the plan can say whether a clinician is on its list, and since when. The remittances say what it refused, why, and what it paid. "
                 "Nothing on this page changes your worklist.")
LOOKS_LIKE = ("So say that the plan's answers look like it, never that a clinician is not set up, and give what to ask on the call. charged is the "
              "full charge: about_worth is what the services would be allowed at the plan's own price or its price list's.")
CENTER_FROM = ("The center's own bills are paid to another payee, so their remittances do not come to RemitWatch. These figures are from EMA's "
               "books: its Production report.")
CENTER_PRICE = ("A price is what the first insurer allowed for one unit: its own part plus the patient's, on lines it paid and did not take back.")
CENTER_ENOUGH = "A price needs at least 5 lines, and at least 60% of them at the same amount."
CENTER_CONTRACT = "This is a contract question: none of it can be appealed."
CENTER_BRINGS = "What Medicare's fee would bring is what the year's services would have been allowed at it, less what they were."
CENTER_DIFFERENCE = ("more_for_the_years_services_at_it is that difference, never what the services come to, and so are the more and the less of an insurer: "
                     "below zero, Medicare's fee would bring less.")
CENTER_WHY = ("RemitWatch cannot say why it is open, because the center's remittances do not come to it. They would with the center's 835 files in the "
              "Dropbox folder RemitWatch reads, or with a TriZetto login of the center's own: ask whoever set up your remittance files. Until then "
              "this is worked in EMA. It makes no item on the Worklist.")
CENTER_CANNOT = ("Why a bill was denied, or why a balance is still open: the reasons are on the center's remittances, and those do not come here. What "
                 "the center's contracts say: these are the prices the insurers paid, not the prices they agreed to.")
NO_CENTER_NAME = "No insurer has enough patients at the center in this year to be shown."
NO_CENTER_UNDER = "No insurer named here that you can negotiate with pays under Medicare's fee over all its codes"
NO_CENTER_LEAD = "No insurer you can negotiate with can be compared yet"
NO_CENTER_NAMED_LEAD, NO_CENTER_COMPARED = "No insurer named here that you can negotiate with can be compared yet", "No insurer can be compared yet"
NONE_COUNTED_OPEN = "Nothing that is counted here is open"
NO_SIGN, NO_SIGN_MEANS = "No sign of it", ": nothing here says that a plan has one of your clinicians wrong."
DOUBT = "Most of them were another amount. The fees may be another plan's, or its dates may be wrong."
NOT_CHECKED = "No payment can be checked against it yet: none is on file at full price for a service inside its dates and a code it has a fee for."
FITS_NONE = "no plan on file fits it any more, so it is compared with nothing"
NONE_ON_FILE = "No contract is on file yet"
WITH_ONE = ("With one, the page says, payment by payment, whether you were paid what was agreed. For that it needs the contract's fee schedule: the "
            "insurer sends it when you ask for it, or its provider portal has it.")
NO_CHECK_YET, NO_CHECK_WHY = "No payment can be checked against a contract yet", "No contract in use has a fee for what these plans paid inside its dates."
NONE_UNDER, NONE_UNDER_WHY = "No payment was under your contracts", "Every payment that could be checked was as agreed or over it."
ASK_FOR_REST = "check the fee before you ask the insurer to pay the rest."
OF_ITS_DAYS = "The percent and the money short are of payments for services inside each contract's dates, at most 24 months back."
# the other pages' own sentences, by the file that has each word for word (tests/test_ask_insurers.py)
OTHER_WORDS = {
    "contracts.js": (CHECKED_SO, ITS_DAYS, NOT_OFFSET, NO_CONTRACT_HERE, DOUBT, NOT_CHECKED, FITS_NONE, NONE_ON_FILE, WITH_ONE, NO_CHECK_YET, NO_CHECK_WHY,
                     NONE_UNDER, NONE_UNDER_WHY, ASK_FOR_REST, OF_ITS_DAYS),
    "insurer_moves.js": (NOT_WHY, ASKS_FOR_IT, FEW_SINCE, *ABOUT_MOVES.values(), MOVES_FAILED, NEXT_TRIES, NO_MOVE, NO_NEW, NEW_IS, TOO_SHORT),
    "insurer_signs.js": (SIGNS_ARE, ONLY_THE_PLAN, NO_SIGN, NO_SIGN_MEANS),
    "insurer_center.js": (CENTER_FROM, CENTER_PRICE, CENTER_ENOUGH, CENTER_BRINGS, CENTER_CONTRACT, CENTER_WHY, CENTER_CANNOT, NO_CENTER_NAME, NO_CENTER_UNDER,
                          NO_CENTER_LEAD, NO_CENTER_NAMED_LEAD, NO_CENTER_COMPARED, NONE_COUNTED_OPEN)}
# (beside what a clinician was paid at one office: the page shows such an amount in grey and marks nothing as under the price)
ABOUT_HALF = "every payment there was about half of the price, as insurers pay for a second procedure of the day"
HOW = {"list": (GAIN, OWN_CHARGE, COMPARED, THIN, SHARE_OF, NO_PROMISE, NOT_ALL, CONTRACT, NO_FEES, ENOUGH),
       "plan": (PRICE, ALLOWED, SAY_ON, NO_ONE_PRICE, FLAT, ENOUGH, GAIN, OWN_CHARGE, COMPARED, THIN, NO_PROMISE, CONTRACT, NO_FEES,
                "Short payments can be appealed, and they are not part of the gain."),
       "code": (PRICE, ALLOWED, SAY_ON, NO_ONE_PRICE, FLAT, ONE_LIST, ONE_WAY,
                "What a contract of the practice's pays for the code is in view='contracts' with that code."),
       "changes": (PRICE, ALLOWED, f"A price is listed when it moved by {im.CHANGE_MIN:.0%} or more since the year before.", TWO_YEARS,
                   "compares has the two years of service: give those as the period. months_of_payments is only what allowed_in_these_months covers.",
                   f"One read '{LIST_PRICE}' moved on the payments of every plan on that list: its_own_payments has the plan's own in each year, "
                   "so say where it had none.",
                   "Say which insurers were compared, and how many of their own prices had no year before (no_year_before): nothing is known of those "
                   "either. nothing_known_of are the insurers with too few payments in one of the two years: write that the two years cannot be "
                   "compared, never that there was no change or that last year has nothing. Say of them one_amount_all_year: how many of their prices "
                   "were the same on every payment of this year, so that a cut inside it would show.",
                   "For the month a price moved in and what that is worth, use view='moves'."),
       "who": (PRICE, ALLOWED, FULL_PRICE, "allowed_most_often is on on_payments of the of_payments of that clinician there.",
               "Second procedures of a day, paid at about half, are left out of it. Where a clinician has no others there, paid_about_half says so: never "
               "call that clinician paid under the price.", OTHER_PAYMENTS),
       "payments": (PRICE, FULL_PRICE, "These are the payments it is read on.", OTHER_PAYMENTS),
       "prices": (PRICE, ALLOWED, SAY_ON, NO_ONE_PRICE, GAIN, OWN_CHARGE, COMPARED, NO_PROMISE, CONTRACT, NO_FEES),
       "contracts": (CHECKED_SO, ITS_DAYS, NOT_OFFSET, "short is what the payments under it were short, in all and not in a year. Say how many payments "
                     "were checked and of which days, and that the fee is to be checked in the contract before the insurer is asked for the rest.",
                     "A contract's figures are of every plan it is for: for one plan's own, view='plan' with against='contract'.",
                     "A contract says nothing of the codes it has no fee for. Say that a fee is missing only of those that no other contract in use has one for.",
                     "Never call a plan underpaid by a contract, nor paid right, where none is in use for it or no payment could be checked."),
       "moves": (PRICE, ALLOWED, MOVED_SO, A_YEAR, WHOSE_MOVE, NO_REASON, "Of a price with fewer payments nothing is known: never say that it stayed."),
       "signs": (SIGNS_ARE, ONLY_THE_PLAN, LOOKS_LIKE),
       "center": (CENTER_FROM, CENTER_PRICE, CENTER_ENOUGH, CENTER_BRINGS, CENTER_DIFFERENCE, CENTER_CONTRACT, CENTER_CANNOT)}
HOW_CONTRACT = {"list": (CHECKED_SO, ITS_DAYS, NOT_OFFSET, SHORT_IS, NEVER_SAID, SHARE_OF),
                "plan": (PRICE, ALLOWED, SAY_ON, NO_ONE_PRICE, CHECKED_SO, ITS_DAYS, NOT_OFFSET, SHORT_IS, NEVER_SAID),
                "prices": (PRICE, ALLOWED, SAY_ON, NO_ONE_PRICE, CHECKED_SO, ITS_DAYS, NOT_OFFSET, SHORT_IS, NEVER_SAID)}

PROPS: dict[str, dict] = {
    "view": {"type": "string", "enum": list(TAKES),
             "description": "list (the default): every plan, and the insurer to start with. plan: one plan's prices, code by code. code: one "
                            "code at every insurer, the lowest price first. changes: the prices cut or raised since the year before. who: "
                            "one code at one plan, by clinician and office. payments: the payments behind that price, the newest first. "
                            "prices: the prices of every plan together, the lowest percent of Medicare's fee first. contracts: the practice's "
                            "contracts on file. moves: prices that moved in the last 12 months, and new plans. signs: clinicians a plan may not "
                            "have set up. center: the surgery center's fees and what is open there."},
    "insurer": {"type": "string", "description": "An insurer's or a plan's name, or part of it: Humana, Aetna Medicare Advantage, BCBS PPO. "
                                                 "plan, who and payments need it; without it the other views answer for every insurer. "
                                                 "Where it fits several plans, view=plan gives each one's figures."},
    "code": {"type": "string", "description": "A billing code, five characters with no modifier: 17311, J3301. code, who and payments need "
                                              "it; in plan, changes, contracts, moves and center it narrows the answer to that code."},
    "service": {"type": "string", "enum": list(activity.FAMILY_LABEL.values()),
                "description": "plan, changes, moves and prices: one kind of service, where a question names no code (a biopsy, a visit)."},
    "against": {"type": "string", "enum": list(AGAINST),
                "description": "list, plan and prices: what the prices are compared with. medicare (the default): Medicare's fee; others: the "
                               "middle price of the practice's other insurers of the same kind; contract: the practice's own contract, payment "
                               "by payment, for whether an insurer paid what it agreed to and how much it is short."},
    "percent": {"type": "integer", "description": f"With against=medicare: the percent of Medicare's fee to compare with, {im.PCT_RANGE[0]} "
                                                  f"to {im.PCT_RANGE[1]} (100 is the default)."},
    "show": {"type": "string", "enum": list(im.SHOW),
             "description": "list and prices: the insurers the practice can negotiate with (negotiable, the list's default), those whose "
                            "prices the government sets (government), or all (the default of prices, and where an insurer is named)."},
    "order": {"type": "string", "enum": list(ORDERS),
              "description": "list and prices: money (the most allowed first, the list's default), gain (the most to gain first), percent (the "
                             "lowest percent of the comparison first, the default of prices) or change (the deepest cut first)."},
    "part": {"type": "string", "enum": list(PARTS), "description": "code, who, payments: the whole service, the reading only (26) or the "
                                                                   "technical part only (TC). Left out: as the practice bills it most."},
    "place": {"type": "string", "enum": list(im.PLACES), "description": "code, who, payments: where it is done; center is a surgery center's "
                                                                        "own fee. Left out: where the practice bills it most."},
    "clinician": {"type": "string", "enum": list(im.CLINICIANS),
                  "description": "code, payments: the type of clinician, whose prices differ: physician, pa_np (a PA or NP), any (a drug, a "
                                 "supply or a test) or unnamed. Left out: the type the practice bills it under most; payments: every type."},
    "year": {"type": "string", "description": "who, payments, center: the year of service, 2026. Left out: the year the prices are read in."},
}
TOOLS = [
    {"name": "insurers",
     "description": "What each insurer and plan pays the practice for each code, read from its own remittances: the Insurers page's own "
                    "figures over the last full months of payments, with the months, and how many payments each price rests on. Use it "
                    "first for any question on what an insurer pays, its prices or a contract. "
                    "view='list' (the default): every plan with what it allowed, what its prices come to as a percent of Medicare's fee, "
                    "how they moved since last year, what the same services would allow at that fee, and the insurer to start with. "
                    "Use it for which insurer to renegotiate first, and order='percent' for who pays the least overall. view='plan': one "
                    "plan's prices against Medicare's fee or the middle of the other insurers, for whether it pays under Medicare for a "
                    "code or a kind of service (service='Biopsies'). view='code': one code at every insurer, for who pays the least or "
                    "the most for it. view='changes': every price that was cut or raised since the year before. view='who': what each "
                    "clinician is paid for a code at each office by one plan. view='payments': the payments behind that price: day of "
                    "service, day paid, clinician, office, units, charge, allowed, paid, the patient's part. view='prices': the prices of every "
                    "plan together, for which codes are paid worst and by whom. "
                    "Did an insurer pay what our contract says, how much is it short, on which codes: view='list' (every insurer), 'plan' or "
                    "'prices' with against='contract'. view='contracts': the contracts on file, whom each is for, its days and what it pays "
                    "for a code, which end soon and which plans have none; what a contract says is on file only where the practice added it. "
                    "view='moves': which plans changed their prices, in which month, from what to what and what that is worth a year; and "
                    "which plans are new. view='signs': which clinicians a plan may not have set up, whether it still happens, how much was "
                    "refused and what to ask. view='center': the surgery center's fees against Medicare's by insurer and code, and what is "
                    "open there. For the averages by payer group (Average paid by payer and code), use rates.",
     "input_schema": {"type": "object", "properties": PROPS, "additionalProperties": False}},
]


# ------------------------------------------------------------------------------------------------------------- what is asked for
def _choice(args: dict, key: str, words: dict[str, str]) -> str | None:
    """An input that is one of `words` ({its value: the page's words for it}), by either and however it is written; None when not sent."""
    if args.get(key) in (None, ""):
        return None
    want = _fold(_text(args[key], 60, key))
    for value, label in words.items():
        if want in (_fold(value), _fold(label)):
            return value
    raise ToolError(f"{key} is one of: " + "; ".join(words if key == "view" else PROPS[key]["enum"]) + ".")


def _percent(v: Any) -> int:
    low, high = im.PCT_RANGE
    if isinstance(v, str) and re.fullmatch(r"\s*[0-9]{1,3}\s*%?\s*", v):
        v = int(v.strip(" \t\n%"))
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not low <= v <= high or v != int(v):
        raise ToolError(f"percent is a whole number from {low} to {high}: the percent of Medicare's fee to compare with.")
    return int(v)


def _year(v: Any) -> str | None:
    year = _text(v, 40, "A year")
    if year and not re.fullmatch(r"20[0-9]{2}", year):
        raise ToolError("year is a year of service in four digits, such as 2026.")
    return year or None


def _asked(args: dict, takes: dict[str, tuple] = TAKES) -> tuple[str, dict]:
    """The view, and each input as the readers take it. All of it is checked before the store is read, and none of it is repeated in a
    refusal: what a person typed may hold anything."""
    view = _choice(args, "view", dict.fromkeys(takes, "")) or "list"
    if "show" not in takes[view] and _choice(args, "show", im.SHOW) == "all":        # (every other view is of all insurers: that is what it asks for)
        args = {k: v for k, v in args.items() if k != "show"}
    _given(args, view, takes)
    code = _text(args.get("code"), 12, "A code").upper()
    if code and not re.fullmatch(r"[A-Z0-9][0-9]{3}[A-Z0-9]", code):        # (the page's own rule: IM_CODE)
        raise ToolError("A code is five characters with no modifier, such as 99213, J3301 or 0054T. part asks for a modifier 26 or TC.")
    against, percent, part = _choice(args, "against", AGAINST) or "medicare", args.get("percent"), _choice(args, "part", PARTS)
    if against != "medicare" and percent not in (None, ""):
        raise ToolError(f"percent is of Medicare's fee: leave it out with against={against}.")
    asked = {"insurer": _text(args.get("insurer"), 200, "An insurer's name"), "code": code,
             "service": _choice(args, "service", activity.FAMILY_LABEL), "base": (against, 100 if percent in (None, "") else _percent(percent)),
             "show": _choice(args, "show", im.SHOW),
             "order": _choice(args, "order", dict.fromkeys(ORDERS, "")) or ("percent" if view == "prices" else "money"),
             "part": "" if part == "whole" else part, "place": _choice(args, "place", im.PLACES),
             "clinician": _choice(args, "clinician", im.CLINICIANS), "year": _year(args.get("year"))}
    for needs in NEEDS.get(view, ()):
        if not asked[needs]:
            raise ToolError(f"The {view} view needs {needs}: {SUCH_AS[needs]}.")
    return view, asked


def _wanted(asked: dict) -> Callable[[str], bool]:
    """Whether a code is what was asked for: the one code, the codes of one kind of service, or every code."""
    return lambda code: asked["code"] in ("", code) and asked["service"] in (None, activity.service_family(code))


def _what(asked: dict) -> str:
    return asked["code"] or activity.FAMILY_LABEL.get(asked["service"], "")


AT_THEM = " at the plans that name fits"


def _of_these(ids: list[str] | None, asked: dict) -> str:
    """What a sentence on something that is not there is true of: the code or service, and the plans, that were asked for. Without it "No price moved" was
    said of everybody where one insurer was asked about."""
    what = _what(asked)
    return (f" for {what}" if what else "") + ("" if ids is None else AT_THEM)


# --------------------------------------------------------------------------------------------------------- the plans a name fits
# words that say what kind of plan it is: they choose among an insurer's plans and never stand for its name
KINDS = frozenset("medicare advantage ma medicaid medigap supplement commercial fep federal employee program bluecard tricare va managed care "
                  "part ppo hmo pos epo indemnity exchange".split())
NO_NAME = frozenset("the a an and or of for on plan plans insurance insurer insurers product products".split())
# how an insurer's own name is written, beside its plans': Anthem Blue Cross is no question about Blue Access
ITS_NAME = re.compile(r"\b(?:blue\s*cross|blue\s*shield|health\s*care|health|group|company|co|inc|llc|corp(?:oration)?|benefits?|services?)\b", re.I)
SHORT_FOR = {"medicare_advantage": "MA", "supplement": "Medigap"}      # as people say a line of business, beside its own words


def _split(text: str) -> list[str]:
    """The words of a name in lower case, without a possessive: Aetna's PPO is aetna, ppo."""
    return re.findall(r"[^\W_]+", re.sub(r"['\u2019]s\b", "", text.lower()))


def _insurer(text: str) -> str:
    """The insurer a name says, by the payer names' own rules."""
    return insurer_key.family_of(codes.payer_group_kind(text, None)[0], text)


def _holds(words: set[str], w: str) -> bool:
    return w in words or len(w) > 2 and any(x.startswith(w) for x in words)


class _Names:
    """The plans on file as a person may name them, the most allowed first. `label`: {plan id: its name on the page (the practice's own for it
    where it gave one), with its price list where two plans have the same name}. A label can be asked back."""

    def __init__(self, conn):
        self.allowed: Counter = Counter({plan: cents or 0 for plan, cents in conn.execute(
            "SELECT plan_id, SUM(year_allowed_cents) FROM imap_uses GROUP BY plan_id")})
        self.rows = sorted(read._plans(conn), key=lambda p: (-self.allowed[p["plan_id"]], p["name"], p["plan_id"]))
        alike = Counter(p["name"] for p in self.rows)
        for p in self.rows:
            on = f", price list {p['list_name']}" if p["list_name"] else ", on several price lists"
            p["label"] = p["name"] + (on if alike[p["name"]] > 1 else "")
            # its own words, and with them those of the name the practice gave it: that one may be another insurer's (`matching`)
            p["its_words"] = set(_split(" ".join(filter(None, (p["app_name"], p["short_name"], p["insurer"], p["ptype"], insurer_key.LOB_WORDS.get(p["lob"]),
                                                               SHORT_FOR.get(p["lob"]), *json.loads(p["payer_names"]))))))
            p["words"] = p["its_words"] | set(_split(p["own_name"] or ""))
        alike, seen = Counter(p["label"] for p in self.rows), Counter()
        for p in self.rows:
            seen[p["label"]] += 1
            if alike[p["label"]] > 1:
                p["label"] += f" ({seen[p['label']]} of {alike[p['label']]})"
        self.label = {p["plan_id"]: p["label"] for p in self.rows}

    def _called(self, typed: str, *fields: str) -> list[str]:
        """The plans called exactly that in the first of the fields that has one."""
        want = _fold(typed)
        return next((of for field in fields if want and (of := [p["plan_id"] for p in self.rows if p[field] and _fold(p[field]) == want])), [])

    def _said(self, typed: str) -> tuple[str | None, list[str]]:
        """The insurer on file a name says, whole or in some words of it (UHC Choice Plus: the payer names' own rules know UHC alone), and the name's
        words without an insurer's general ones."""
        parts, on_file = _split(typed)[:12], {p["insurer"] for p in self.rows}
        runs = (" ".join(parts[i:i + n]) for n in range(len(parts) - 1, 0, -1) for i in range(len(parts) - n + 1))
        family = next((f for text in (typed, *runs) if (f := _insurer(text)) in on_file), None)
        return family, [w for w in _split(ITS_NAME.sub(" ", typed)) if w not in NO_NAME]

    def matching(self, typed: str) -> list[str]:
        """The plans a name fits: those called exactly that, else an insurer's, else the insurer's by the plan's own words (Aetna Maple), else
        those that hold every word of it. A word counts by its start (two letters are a whole word: MA is no MAPLE), and a payer's other names
        stand for its insurer (UHC, BCBS). An insurer's name, alone or with a kind of plan (Humana PPO), is that insurer's before it is a name the
        practice gave a plan of another: a paper for Humana may not hold the prices of the Aetna plan that is called so (also_called)."""
        if called := self._called(typed, "label", "name", "app_name", "short_name", "insurer"):
            return called
        words, (family, said) = [w for w in _split(typed) if w not in NO_NAME], self._said(typed)
        # what the name says beside the insurer's own: the plan's words, which the plan has to hold. Where none of the insurer's plans holds
        # them they are passed over, as they were for every one of its plans before ("Aetna Maple" fitted all of Aetna's)
        kinds, own = [w for w in said if w in KINDS], [w for w in said if w not in KINDS and _insurer(w) != family]

        def fit(wanted: Callable[[dict], list[str] | None], of: str = "words") -> list[str]:
            return [p["plan_id"] for p in self.rows if (want := wanted(p)) is not None and all(_holds(p[of], w) for w in want)]
        if family and not own and fit(lambda p: kinds if p["insurer"] == family else None):
            return fit(lambda p: kinds if p["insurer"] == family else words, "its_words")
        return (self._called(typed, "own_name")
                or fit(lambda p: kinds + own if own and p["insurer"] == family else None)
                or fit(lambda p: words if own and p["own_name"] else None)
                or fit(lambda p: kinds if p["insurer"] == family else words or None))

    def also_called(self, typed: str, ids: list[str]) -> str | None:
        """That the practice calls a plan of another insurer by the name asked for: the answer is not of it, and says so."""
        found, words = {p["insurer"] for p in self.rows if p["plan_id"] in ids}, self._said(typed)[1] or _split(typed)
        others = [p["plan_id"] for p in self.rows if p["own_name"] and p["insurer"] not in found and all(_holds(p["words"], w) for w in words)]
        if len(others) > 1:
            return f"You call plans of other insurers by that name too: {self.named(others)}. They are not in these figures. Ask for one by its whole name."
        return (f"You call another insurer's plan by that name too: {self.named(others)}. It is not in these figures. Ask for it by that whole name."
                if others else None)

    def called_so_here(self, typed: str, plan_id: str) -> dict | None:
        """The plan, where it was found by the practice's own name for it alone and that name says another insurer on file."""
        family, p = self._said(typed)[0], next(p for p in self.rows if p["plan_id"] == plan_id)
        whole = _fold(typed) in {_fold(p[field]) for field in ("label", "name", "app_name", "short_name") if p[field]}
        return p if p["own_name"] and not whole and family not in (None, p["insurer"]) else None

    def named(self, ids: list[str], most: int = NAMED) -> str:
        more = f"; and {len(ids) - most:,} more" if len(ids) > most else ""
        return "; ".join(self.label[i] for i in ids[:most]) + more

    def beside(self, ids: list[str]) -> dict | None:
        """The other plans of the insurers a name fits: what the answer is not about."""
        insurers = {p["insurer"] for p in self.rows if p["plan_id"] in ids}
        others = [p["plan_id"] for p in self.rows if p["insurer"] in insurers and p["plan_id"] not in ids]
        return {"plans": len(others), "names": [self.label[i] for i in others[:NAMED]]} if others else None

    def unknown(self) -> str:
        """The same words for a name that is nowhere and for a plan too small to be named: that it is there may not be said."""
        insurers, most = list(dict.fromkeys(p["insurer"] for p in self.rows)), 3 * NAMED
        return (f"No insurer or plan of that name is on the Insurers page, which never names one with fewer than {im.MIN_PATIENTS} patients. "
                f"The insurers it names: {'; '.join(insurers[:most]) or 'none yet'}{'; and more' if len(insurers) > most else ''}.")


# ------------------------------------------------------------------------------------------------------- the figures as given
def _kept(**fields) -> dict:
    """The fields that have something to say."""
    return {k: v for k, v in fields.items() if v is not None}


def _usd(cents: int | None) -> float | None:
    return None if cents is None else _dollars(cents)


def _pct(x: float | None) -> int | None:
    """A whole percent, a half up, as the page rounds it (Math.round)."""
    return None if x is None else math.floor(100 * x + 0.5)


def _share(x: float | None) -> int | str | None:
    """The same of a share, where the page writes a sliver as '<1%'."""
    return "under 1" if x is not None and 0 < x < 0.005 else _pct(x)


def _way(r: dict) -> str:
    """How a code is billed, in the page's words: Office, PA or NP."""
    return ", ".join(filter(None, (im.PLACES[r["place"]], im.PARTS[r["part"]] if r["part"] else "", im.CLINICIANS[r["clinician"]])))


def _apart(rows: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    """The rows whose payments tell a price, those that were paid several amounts, and those with too few payments for either."""
    none = [r for r in rows if r["price_from"] == "none"]
    return [r for r in rows if read._told(r)], [r for r in rows if not read._told(r) and r not in none], none


def _checked_or_told(rows: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    """The same against a contract, which is held to each payment: a row it was checked on stands with the prices, one price or not."""
    told, several, none = _apart(rows)
    checked = [r for r in rows if r["contract_lines"]]
    return [r for r in rows if r in checked or r in told], [r for r in several if r not in checked], [r for r in none if r not in checked]


def _first(name: str, rows: list, most: int, draw: Callable, unit: str, cents: str = "") -> dict:
    """The first rows of a list, and beside them how many more there are: a list is never cut in silence."""
    rest = rows[most:]
    left = {unit: len(rest)} | ({"allowed": _usd(sum(r[cents] for r in rest))} if cents else {})
    return {name: [draw(r) for r in rows[:most]]} | ({name + "_left_out": left} if rest else {})


def _or_charge(against: dict, n: int | None) -> str | None:
    """The words for what a percent and a gain are against, where some of the prices are held to the practice's own charge."""
    return f"{_compared_with(against)}, or your own charge where that is lower ({_n(n, 'price')})" if n else None


def _gain(r: dict) -> dict:
    """A gain, and whose money it would be: "$4,212 to gain from Aetna" was written of a sum the patients would pay a fifth of."""
    if r["gain_cents"] is None:
        return {}
    return {"gain": _usd(r["gain_cents"]), "gain_from_the_insurer": _usd(r["insurer_part_cents"]),
            "gain_from_patients": _usd(r["gain_cents"] - r["insurer_part_cents"])}


def _held_to(r: dict) -> dict:
    """A plan's, an insurer's or everybody's payments against the practice's own contracts: what those a contract covers were allowed of what it
    agreed, and what the ones under it were short. Nothing where none could be checked."""
    return {} if r["gain_cents"] is None else _kept(
        allowed_pct_of_your_contract=_share(r.get("pct")), checked_on=_rests_on(r), short_of_your_contract=_usd(r["gain_cents"]),
        over_your_contract=_usd(-r["above_cents"]) if r.get("above_cents") else None)


def _figures(r: dict, against: dict) -> dict:
    """The money of a plan, of an insurer or of all of them together, as its row on the page has it."""
    if against["kind"] == "contract":
        return _kept(
            allowed=_usd(r["year_allowed_cents"]), of_your_money_pct=_share(r["share"]),
            paid_with_no_allowed_amount=_usd(r.get("no_allowed_cents")) or None, **_held_to(r), short_payments=r["open_n"] or None,
            short_dollars=_usd(r["open_cents"]) if r["open_n"] else None, short_payments_waiting=r["waiting_n"] or None, note=r.get("note"))
    return _kept(
        allowed=_usd(r["year_allowed_cents"]), of_your_money_pct=_share(r["share"]),
        paid_with_no_allowed_amount=_usd(r.get("no_allowed_cents")) or None, pct_of_comparison=_share(r.get("pct")),
        pct_rests_on=_rests_on(r),
        pct_of_your_other_insurers=None if against["kind"] == "others" else _share(r.get("others_pct")),        # (else it is the one before)
        change_since_last_year_pct=_pct(r.get("change")), **_gain(r),
        compared_with=_or_charge(against, r["at_charge_n"]), short_payments=r["open_n"] or None,
        short_dollars=_usd(r["open_cents"]) if r["open_n"] else None, short_payments_waiting=r["waiting_n"] or None, note=r.get("note"))


def _rests_on(r: dict) -> str | None:
    """What a plan's or an insurer's percent is read on: '1 code (99213), 12 payments'. None where there is no percent."""
    if r.get("pct") is None:
        return None
    one = f" ({r['compared_code']})" if r["compared_code"] else ""
    return f"{_n(r['compared_codes'], 'code')}{one}, {_n(r['compared_lines'], 'payment')}"


def _thin(r: dict) -> str | None:
    """The same in a report, where it is one code's or a few payments' alone: a percent of a hundred codes looks no different."""
    little = r["pct"] is not None and (r["compared_codes"] == 1 or r["compared_lines"] < im.PRICE_LINES)
    return f"Its percent rests on {_rests_on(r)}" if little else None


def _at_it(r: dict) -> int | None:
    """How many of the payments behind a price were that amount. Those of a price list are of every plan on it."""
    return None if r["price_share"] is None else math.floor(r["price_share"] * r["price_lines"] + 0.5)


def _seen_on(r: dict) -> str:
    """The payments a price is read on and what they are of: a whole year's services, and for a list's price every plan on it. In one value, since
    a bare count was read as the plan's own payments in these months."""
    return (_n(r["price_lines"], "payment") + (f" for services since {_month(r['moved_month'])}" if r["moved_month"]
                                               else f" for services of {r['price_year']}" if r["price_year"] else "")
            + (", of every plan on the price list it shares" if r["price_from"] == "list" else ""))


def _month(month: str) -> str:
    """2026-07 as the pages write it: Jul 2026."""
    return f"{date.fromisoformat(month + '-01'):%b %Y}"


def _older(r: dict, year: str | None) -> str | None:
    """Of a price of the year before: that it is, and that Medicare's fee beside it is of that year too."""
    last = r["price_year"]
    return None if last in (year, None) else f"{last}, with Medicare's fee of {last} beside it: too few payments for services of {year} tell a price"


def _of_medicares(r: dict, cents: int) -> float | None:
    """An amount of a row with no one price as a share of Medicare's fee, so that it can be told from the prices that have one. None where the page
    would not compare it: no fee, or so far from it that the amount is of another thing (MEDICARE_BAND)."""
    of, (low, high) = read._share(cents, r["medicare_cents"]) if r["medicare_cents"] else None, im.MEDICARE_BAND
    return of if of is not None and low <= of <= high else None


def _price(r: dict, year: str | None) -> dict:
    """What every row says of its price, as the page has it: the amount, or what was allowed where there is no one price; what that rests on;
    Medicare's fee and the year before."""
    amounts, same = r["amounts"], _at_it(r)

    def of_fee(cents: int) -> dict:
        return _kept(pct_of_medicares_fee=_share(_of_medicares(r, cents)))
    if read._told(r):
        allowed = {"price": _usd(r["price_cents"]), "allowed_exactly_this_on": f"{same:,} of {_seen_on(r)}"}
    elif amounts:
        allowed = {"no_one_price": {"amounts": [{"dollars": _usd(a["per_cents"]), "payments": a["lines"]} | of_fee(a["per_cents"])
                                                for a in amounts["rows"]]} | _kept(
            other_amounts=amounts["n"] - len(amounts["rows"]) or None,
            half_of_the_payments_between=[_usd(amounts["middle_from_cents"]), _usd(amounts["middle_to_cents"])]), "read_on": _seen_on(r)}
    else:
        allowed = {"no_one_price": {"allowed_most_often": _usd(r["price_cents"]), "on_payments": same} | of_fee(r["price_cents"]),
                   "read_on": _seen_on(r)}
    return allowed | _kept(
        price_read_in=_older(r, year), read_from=im.PRICE_FROM[r["price_from"]] if read._told(r) else None,
        price_moved={"since": r["moved_month"], "before": _usd(r["moved_from_cents"])} if r["moved_month"] else None,
        few_patients=FEW_PATIENTS if r["few_patients"] else None, medicares_fee=_usd(r["medicare_cents"]),
        medicares_fee_is=im.MEDICARE_FROM["paid"] if r["medicare_from"] == "paid" else None, price_the_year_before=_usd(r["last_cents"]),
        change_pct=_pct(r["change"]))


# ---------------------------------------------------------------------------------------------------------------------- the views
def _listed(conn, ids: list[str] | None, asked: dict) -> tuple[dict, list, list, list, list]:
    """The page's list, and of what was asked for: its plans and its insurers in the order asked for (one with no such figure comes last),
    the plans that paid nothing in these months and those that pay second."""
    d = read.list_answer(conn, *asked["base"], show=asked["show"] or ("negotiable" if ids is None else "all"))
    field, sign = ORDERS[asked["order"]]

    def in_order(rows: list[dict]) -> list[dict]:
        return sorted(rows, key=lambda r: (r[field] is None, sign * (r[field] or 0)))

    def fits(p: dict) -> bool:
        return ids is None or p["plan_id"] in ids
    # (an insurer's sum over plans the name left out would only puzzle: the page's own search shows the plans alone)
    return (d, in_order([p for i in d["insurers"] for p in i["plans"] if fits(p)]),
            in_order([i for i in d["insurers"] if all(map(fits, i["plans"]))]), *([p for p in d[k] if fits(p)] for k in ("quiet", "second")))


def _list_view(conn, names: _Names, ids: list[str] | None, asked: dict) -> dict:
    d, plans, whole, quiet, second = _listed(conn, ids, asked)
    against, listed = d["against"], _lists_change(conn, im.info(conn)["price_year"])

    def plan(p: dict) -> dict:
        return {"plan": names.label[p["plan_id"]], "insurer": p["insurer"], **_figures(p, against), **_kept(
            change_since_last_year_is=listed(p["plan_id"], p), holds_small_plans=p["folded"] or None)}
    out = {"against": against}
    if ids is None:
        out |= {"start_with": _start_with(d, names), "shown": im.SHOW[d["show"]]}
    out |= _first("plans", plans, MOST_PLANS, plan, "plans", "year_allowed_cents")
    if whole:
        out |= _first("insurers", whole, MOST_INSURERS, lambda i: {"insurer": i["name"], "plans": len(i["plans"]), **_figures(i, against)},
                      "insurers", "year_allowed_cents")
    if ids is None:
        out |= {"together": _figures(d["together"], against) | _kept(by_kind=_by_kind(plans, against)),
                "paid_nothing_in_these_months": {"plans": len(quiet)} | _kept(
                    names=[names.label[p["plan_id"]] for p in quiet[:NAMED]] or None),
                "pay_second": {"plans": len(second), "paid": _usd(sum(p["year_paid_cents"] for p in second))}}
        return out | _kept(words=None if plans else NONE_PAID)
    out |= _kept(by_kind=_by_kind(plans, against))
    if quiet:
        out |= _first("paid_nothing_in_these_months", quiet, NAMED,
                      lambda p: {"plan": names.label[p["plan_id"]], "last_payment": p["last_month"]}, "plans")
    if second:
        out |= _first("pay_second", second, NAMED,
                      lambda p: {"plan": names.label[p["plan_id"]], "lines": p["year_lines"], "paid": _usd(p["year_paid_cents"])}, "plans")
    return out | _kept(words=None if plans or quiet or second else "None of the plans that name fits is of the kind shown. show=all has all.")


KIND_WORDS = {"commercial": "Commercial", "medicare_advantage": "Medicare Advantage", "medicaid": "Medicaid", "medicare": "Medicare",
              "supplement": "Medicare supplement", "tricare": "TRICARE", "va": "VA", "other": "Another kind", None: "Small plans of several kinds"}


def _by_kind(plans: list[dict], against: dict) -> list[dict] | None:
    """What the plans shown come to by kind of plan, since an insurer's commercial contract and its Medicare Advantage one are two talks;
    None where they are all of one kind."""
    of: dict[str | None, list[dict]] = defaultdict(list)
    for p in plans:
        of[p["kind"] or None].append(p)
    sums = {kind: read._total(rows, "year_allowed_cents", "gain_cents", "insurer_part_cents") for kind, rows in of.items()}
    return [{"kind": KIND_WORDS[kind], "plans": len(of[kind]), "allowed": _usd(t["year_allowed_cents"])}
            | (_gain(t) if against["kind"] != "contract" else _kept(short_of_your_contract=_usd(t["gain_cents"])))
            for kind, t in sorted(sums.items(), key=lambda k: -k[1]["year_allowed_cents"])] if len(of) > 1 else None


def _start_with(d: dict, names: _Names) -> dict:
    """The page's own card: the insurer's plans with the most to gain, and the plan with the largest part of it; where none pays under
    the comparison, those that pay the least of it."""
    lead, at, contract = d["lead"], _compared_with(d["against"]), d["against"]["kind"] == "contract"
    if not lead:
        return {"words": f"{NO_CHECK_YET}. {NO_CHECK_WHY}" if contract else f"No plan can be compared yet. {COMPARED_ONCE}"}
    who = plan = names.label[lead["plan_id"]]
    if lead["plans_n"] > 1:
        who = (lead["insurer"] + ("' " if lead["insurer"][-1:] in "sS" else "'s ")
               + ("Medicare Advantage" if lead["payer_kind"] == "medicare_advantage" else "commercial") + " plans")
    if contract:
        beside = (f" Nothing is said of {_n(lead['unread_n'], 'other')}: no contract in use covers what {'it' if lead['unread_n'] == 1 else 'they'} paid."
                  if lead["unread_n"] else "")
        if lead["kind"] == "none" or not (lead["gain_cents"] or 0) > 0:
            return {"words": f"{NONE_UNDER}. {NONE_UNDER_WHY}{beside}"}
        return {"with": who, "allowed_pct_of_your_contract": _share(lead["pct"]), "short_of_your_contract": _usd(lead["gain_cents"])} | (
            {} if who == plan else {"plans_added_up": lead["plans_n"], "largest_part": {"plan": plan, "short_of_your_contract": _usd(lead["plan_gain_cents"])}}
        ) | {"words": f"See which codes, and {ASK_FOR_REST}{beside}"}
    if lead["kind"] == "none":
        unread, held = lead["unread_n"], OR_OWN_CHARGE if lead["at_charge_n"] else ""
        return {"words": f"Every insurer you can negotiate with pays at least {at}{held}, as far as its prices can be read. The lowest "
                         f"{'is' if who == plan else 'are'} {who}, at {_share(lead['pct'])}%."
                         + (f" Nothing is known yet of {unread} {'other: too little of what it paid has' if unread == 1 else 'others: too little of what they paid has'}"
                            " a price." if unread else "")}
    return {"with": who, "pct_of_comparison": _share(lead["pct"]), "gain": _usd(lead["gain_cents"]),
            "gain_from_the_insurer": _usd(lead["insurer_part_cents"]), "gain_from_patients": _usd(lead["patient_part_cents"])} | _kept(
                compared_with=_or_charge(d["against"], lead["at_charge_n"])) | (
        {} if who == plan else {"plans_added_up": lead["plans_n"], "largest_part": {"plan": plan, "gain": _usd(lead["plan_gain_cents"])}}
    ) | {"words": CONTRACT}


def _compared_with(against: dict) -> str:
    return ("the middle of " if against["kind"] == "others" else "") + against["words"]


def _plan_view(conn, names: _Names, ids: list[str], asked: dict) -> dict:
    """One plan's page, whole or for one code or service; or that code or service at each plan a name fits."""
    wanted, what, own = _wanted(asked), _what(asked), _own_payments(conn)

    def page(plan_id: str, most: int) -> tuple[dict, dict]:
        d = read.plan_answer(conn, plan_id, *asked["base"])
        return d, {"plan": names.label[plan_id], "insurer": d["plan"]["insurer"], "patients": d["plan"]["patients"],
                   **_prices(d, wanted, what, most, own)}
    if len(ids) == 1:
        d, prices = page(ids[0], MOST_ROWS)
        if not any(prices.get(k) for k in ("prices", *APART, "too_few_payments_for_a_price")):
            prices["words"] = _nothing(conn, names, ids, what)
        elif d["against"]["kind"] == "contract" and not d["contracts"]:
            prices["words"] = NO_CONTRACT_HERE
        return {"against": d["against"], **_about(conn, d, names), **prices}
    having = _paid_for(conn, ids, asked)
    if not having:
        return {"plans": [], "words": _nothing(conn, names, ids, what)}
    got, more = [page(i, MOST_ROWS // min(len(having), SEVERAL)) for i in having[:SEVERAL]], having[SEVERAL:]
    return {"against": got[0][0]["against"], "plans": [prices for _d, prices in got], "together": _together(conn, having, asked)} | _kept(
        plans_left_out={"plans": len(more), "names": [names.label[i] for i in more[:NAMED]]} if more else None,
        plans_not_paid_for_it=len(ids) - len(having) or None)


def _paid_for(conn, ids: list[str], asked: dict) -> list[str]:
    """Of the plans a name fits, those that paid for the code or service asked for."""
    wanted = _wanted(asked)
    paid = {plan for plan, code in conn.execute("SELECT DISTINCT plan_id, code FROM imap_cells") if wanted(code)}
    return [i for i in ids if i in paid]


def _together(conn, plans: list[str], asked: dict) -> dict:
    """What the code or the service asked for comes to at all of these plans, those left out of the answer included: nobody adds up rows then."""
    m, wanted, base = read._Map(conn), _wanted(asked), (*asked["base"], None)
    cells, gain, part = {i: [c for c in m.cells[i] if wanted(c["code"])] for i in plans}, None, 0
    if base[0] == "contract":           # (what is short of a contract is owed, whoever sets the plan's prices)
        checked = [t for of in cells.values() for c in of if (t := m.book.row(c))]
        return {"plans": len(plans), "payments_checked": sum(t.lines for t in checked)} | (
            {"under_your_contract": sum(t.under_n for t in checked), "short_of_your_contract": _usd(sum(t.short_cents for t in checked))} if checked else {})
    for i in (i for i in plans if m.plans[i]["negotiable"] == "yes"):
        allowed, paid, _pct_of, gains, _on = m._measured(cells[i], base)
        if gains:           # (split as the plan's own page splits its gain: as its payments on those codes were)
            gain, part = (gain or 0) + sum(gains), part + (im.rounded(sum(gains) * paid, allowed) if allowed else 0)
    every = [c for of in cells.values() for c in of]
    return {"plans": len(plans), "units_in_these_months": sum(c["year_units"] for c in every),
            "allowed_in_these_months": _usd(sum(c["year_allowed_cents"] for c in every)), **_gain({"gain_cents": gain, "insurer_part_cents": part})}


def _several(ids: list[str] | None, view: str, asked: dict) -> bool:
    """An insurer's name, or another that fits several plans, where one plan's prices were asked for with no code: no plan's page is meant."""
    return view == "plan" and not _what(asked) and bool(ids) and len(ids) > 1


def _of_years(conn, questions: list[dict]) -> str:
    """The years of service a price list's contract questions are of. The page's sentence is of all of them together: beside one question of this
    year alone, "every year on file" was read as that question's."""
    years = {y for (y,) in conn.execute(f"SELECT year FROM findings WHERE finding_id IN ({', '.join('?' * len(questions))})",
                                        [f["finding_id"] for f in questions])}
    return f"Of services of {years.pop()} alone." if len(years) == 1 and None not in years else EVERY_YEAR


def _lists_change(conn, year: str | None) -> Callable[[str, dict], str | None]:
    """The words beside a plan's change since last year where the plan has no payment of its own for services of last year: its prices of both years
    are then its price list's, seen on the payments of other plans, and nobody can say that this plan raised or cut them."""
    if not year:
        return lambda plan_id, r: None
    last = str(int(year) - 1)
    had = {plan for plan, in conn.execute("""SELECT DISTINCT c.plan_id FROM imap_lines i JOIN imap_cells c ON c.cell_id = i.cell_id
                                             WHERE i.priced = 1 AND i.year = ?""", (last,))}
    return lambda plan_id, r: (f"Its price list's: this plan has no payment of its own for services of {last}."
                               if r["change"] is not None and plan_id not in had else None)


def _about(conn, d: dict, names: _Names) -> dict:
    """What a plan's page says above its codes. Its figures are of all its services, whatever code or service was asked for."""
    p, shared, questions, contract = d["plan"], d["shares_with"], d["questions"], d["against"]["kind"] == "contract"
    return _kept(
        paid_under_the_names=d["payer_names"] or None, holds_small_plans=p["folded"] or None, your_contracts=[_contract(c, " here") for c in d["contracts"]] or None,
        price_list_shared_with={"plans": len(shared), "names": [names.label[x["plan_id"]] for x in shared[:NAMED]]} if shared else None,
        the_whole_plan=_figures(p, d["against"]) | _kept(
            pct_read_on_pct_of_its_services=None if p["pct"] is None else _share(p["compared_share"]),
            other_insurers_compared=None if contract else p["others_n"],
            medicares_change_pct=_pct(p["medicare_change"]), one_flat_pct_of_medicares_fee=_share((d["spread"] or {}).get("flat")),
            gain_where_it_pays_less=None if contract else _usd(p["below_cents"]), gain_where_it_pays_more=None if contract else _usd(p["above_cents"]),
            contract_questions={"questions": len(questions), "dollars": _usd(sum(f["cents"] for f in questions)),
                                "words": _of_years(conn, questions)} if questions else None,
            change_since_last_year_is=_lists_change(conn, d["price_year"])(p["plan_id"], p), rate_cut_alert_open=True if d["cut"] else None))


def _off_list(r: dict) -> int | None:
    """How far a plan's own price is from that of the price list it shares, in whole percents. (A code's rows are not held to their list.)"""
    listed = r.get("list_cents") if r["price_from"] == "plan" else None
    return _pct((r["price_cents"] - listed) / listed) or None if listed else None


APART = ("no_one_price", "drugs_skin_substitutes_and_radiation")          # the lists beside a plan's prices


NO_FEE_OF_YOURS = "no fee of yours is on file for it"


def _by_contract(r: dict) -> dict:
    """What the practice's own contract pays for a row today, where it has a fee for it, and how the payments were held to the fee of their own day. A fee
    that is in force no more is told as that, and the one the payments were held to where it is another: else "$99.00, and 23 short" would be read of
    payments that were due $90.00."""
    last = f"no fee today: the last one was {_money(r['contract_cents'])}, until {r['contract_until']}" if r["contract_until"] else None
    return _kept(your_contract_pays=last or _usd(r["contract_cents"]), payments_checked_against_it=r["contract_lines"] or None,
                 their_fee_was=_usd(r["contract_held_cents"]), under_your_contract=r["contract_under_n"] if r["contract_lines"] else None,
                 short_of_your_contract=_usd(r["contract_short_cents"]) if r["contract_under_n"] else None)


def _price_row(r: dict, year: str | None, own: dict[str, int] | None, contract: bool = False) -> dict:
    """A plan's price for one code, billed one way, against what it is compared with. `own`: the plan's own payments, beside its price list's price.
    `contract`: it is compared with the practice's own contract."""
    if contract:
        return _kept(
            code=r["code"], service=r["family"], billed_as=_way(r), units_in_these_months=r["units"], allowed_in_these_months=_usd(r["allowed_cents"]),
            # (a contract is held to every payment, those too few to tell a price too)
            **(_price(r, year) if r["price_from"] != "none" else {"price": "too few payments to tell one"}), its_own_payments=own,
            **({"your_contract_pays": NO_FEE_OF_YOURS} | _by_contract(r)), allowed_pct_of_your_contract=_share(r["pct"]), note=r["note"])
    fee = r["medicare_cents"] if r["against_cents"] not in (None, r["medicare_cents"]) else None        # (else pct_of_comparison is of it)
    return _kept(
        code=r["code"], service=r["family"], billed_as=_way(r), units_in_these_months=r["units"], allowed_in_these_months=_usd(r["allowed_cents"]),
        **_price(r, year), its_own_payments=own, **_by_contract(r), against_its_price_list_pct=_off_list(r), compared_with_dollars=_usd(r["against_cents"]),
        pct_of_comparison=_share(r["pct"]), pct_of_medicares_fee=_share(read._share(r["price_cents"], fee)) if fee else None,
        middle_of_your_other_insurers=_usd(r["others_cents"]),
        other_insurers_with_a_price=r["others_n"] or None, gain=_usd(r["gain_cents"]), note=r["note"])


def _prices(d: dict, wanted: Callable[[str], bool], what: str, most: int, own: Callable[[str, dict], dict | None]) -> dict:
    """A plan's prices, the largest gain first; its codes with no one price, by what was allowed; and how many have too few payments."""
    def price(r: dict) -> dict:
        return _price_row(r, d["price_year"], own(d["plan"]["plan_id"], r), d["against"]["kind"] == "contract")
    rows, apart = ([r for r in d[k] if wanted(r["code"])] for k in ("rows", "apart"))
    contract = d["against"]["kind"] == "contract"
    told, several, none = _checked_or_told(rows) if contract else _apart(rows)
    kept_apart = [r for r in apart if r["price_from"] != "none" or contract and r["contract_lines"]]
    few = none + [r for r in apart if r not in kept_apart]
    out = _first("prices", told, most, price, "prices", "allowed_cents")
    for name, of in zip(APART, (several, kept_apart)):
        if of:
            out |= _first(name, of, min(most, MOST_APART), price, "codes", "allowed_cents")
    words = None if told or several or kept_apart else _too_few(what, few) if few else _no_payment(what)
    return out | _kept(too_few_payments_for_a_price=_few(few, codes=len(few)), words=words)


def _no_payment(what: str) -> str:
    return (f"No payment for {what} by the plan you asked for is in these figures." if what
            else "No payment that a price can be read on, by the plan you asked for, is in these figures.")


def _unread(conn, ids: list[str] | None) -> dict[str, int]:
    """{plan: what it paid in these months}, of the plans asked about whose remittances give no allowed amount (the page's note no_allowed):
    no price of theirs is known, which is not the same as nothing paid."""
    got = conn.execute(f"""SELECT plan_id, SUM(CASE WHEN use = 'no_allowed' THEN year_paid_cents ELSE 0 END) AS paid,
                                  SUM(CASE WHEN use IN ({", ".join("?" * len(im.YEAR_USES))}) THEN year_allowed_cents ELSE 0 END)
                           FROM imap_uses WHERE plan_id <> ? GROUP BY plan_id ORDER BY paid DESC, plan_id""", (*im.YEAR_USES, im.NO_PLAN))
    return {plan: paid for plan, paid, allowed in got if paid and not allowed and (ids is None or plan in ids)}


def _nothing(conn, names: _Names, ids: list[str], what: str) -> str:
    """Why the plans asked about have no row: none was paid for it, or what was paid tells no price."""
    unread = list(_unread(conn, ids))
    if not unread:
        return _no_payment(what)
    why = (f"The remittances of {names.named(unread)} give no allowed amount, so no price there can be read. What was paid"
           f"{f' for {what}' if what else ''} is in the lines table (query).")
    return why if len(unread) == len(ids) else f"{_no_payment(what)} {why}"


NOT_ONE_UNIT = "as several units at once, at a reduced share or wholly to the patient"


def _too_few(what: str, rows: list[dict]) -> str:
    """Why these rows tell no price: how many payments could tell one, and where to find those and the others."""
    at, units, allowed = (sum(r[k] for r in rows) for k in ("price_lines", "units", "allowed_cents"))
    said = f"Too few payments at full price for one unit{f' of {what}' if what else ''} to tell a price"
    if at:
        return f"{said}: {at:,} on file. The payments view lists them, one plan and one code at a time. {OTHER_PAYMENTS}"
    return (f"{said}: none on file. The {_n(units, 'unit')} paid ({_money(allowed)} allowed) went {NOT_ONE_UNIT}: they are in the lines table (query).")


def _few(rows: list[dict], **count) -> dict | None:
    """The rows with too few payments for a price: how many, and what is on file of them all the same."""
    if not rows:
        return None
    at = sum(r["price_lines"] for r in rows)
    return count | {"units": sum(r["units"] for r in rows), "allowed": _usd(sum(r["allowed_cents"] for r in rows)),
                    "payments_a_price_is_read_on": at} | ({} if at else {"words": f"Paid for all the same: {NOT_ONE_UNIT}."})


def _at_code(conn, ids: list[str] | None, asked: dict) -> tuple[dict, list[dict]]:
    """A code's page, and its rows of the plans asked for."""
    d = read.code_answer(conn, *(asked[k] for k in ("code", "part", "place", "clinician")))
    return d, [r for r in d["rows"] if ids is None or not set(ids).isdisjoint(p["plan_id"] for p in r["plans"])]


def _code_view(conn, names: _Names, ids: list[str] | None, asked: dict) -> dict:
    d, rows = _at_code(conn, ids, asked)
    told, several, none = _apart(rows)

    def price(r: dict) -> dict:
        on = [names.label[p["plan_id"]] for p in r["plans"]]
        return {"plans": on[:NAMED]} | _kept(
            more_plans=len(on) - NAMED if len(on) > NAMED else None, insurer=r["insurer"], **_price(r, d["price_year"]),
            pct_of_medicares_fee=_share(r["pct"]), units_in_these_months=r["units"], allowed_in_these_months=_usd(r["allowed_cents"]))
    # (the lowest and the highest are both asked for, so what does not fit is left out between them)
    shown = told if len(told) <= MOST_ROWS else told[:MOST_ROWS - HIGHEST] + told[-HIGHEST:]
    unread = _unread(conn, ids)
    if told or several or ids and len(unread) == len(ids):          # (of those that give no allowed amount, what is said beside them)
        words = None
    elif none:
        words = _too_few(d["code"], none)
    elif d["rows"]:         # (paid for by insurers that were not asked about)
        words = _no_payment(d["code"] + " billed this way")
    else:
        words = f"No insurer has paid you for {d['code']} billed this way."
    return {"against": d["against"], "code": d["code"], "service": d["family"], "billed_as": _way(d),
            "medicares_published_fee": [{"state": m["state"], "dollars": _usd(m["cents"])} for m in d["medicare"]],
            "prices": [price(r) for r in shown]} | (
        _first("no_one_price", several, MOST_APART, price, "rows", "allowed_cents") if several else {}) | _kept(
        prices_left_out={"prices": len(told) - len(shown), "words": f"between the lowest {MOST_ROWS - HIGHEST} and the highest {HIGHEST}"}
        if len(shown) < len(told) else None,
        too_few_payments_for_a_price=_few(none, plans=sum(len(r["plans"]) for r in none)),
        one_flat_pct_of_medicares_fee=_flat(conn, names, ids, rows) if ids else None,
        no_price_known_of=_no_price_known(names, unread) if unread else None, too_small_to_name=_too_small(conn) if ids is None else None,
        other_ways_billed=_other_ways(conn, d, ids, asked) or None, words=words)


def _other_ways(conn, d: dict, ids: list[str] | None, asked: dict) -> list[dict]:
    """The code as it is billed otherwise, to the plans asked about: what was allowed, and the lowest and the highest price there. "The lowest price"
    of one way alone was given as the code's."""
    out = []
    for way in (w for w in d["choices"] if _way(w) != _way(d)):
        rows = _at_code(conn, ids, asked | {k: way[k] for k in ("part", "place", "clinician")})[1]
        prices = [r["price_cents"] for r in rows if read._told(r)]
        if rows:
            out.append({"billed_as": _way(way), "allowed_in_these_months": _usd(sum(r["allowed_cents"] for r in rows))} | _kept(
                lowest_price=_usd(min(prices)) if prices else None, highest_price=_usd(max(prices)) if prices else None))
    return out


def _too_small(conn) -> dict | None:
    """What stands behind every code beside the plans that are named: the map keeps no code of a plan with fewer patients than MIN_PATIENTS."""
    lines, allowed = conn.execute(f"""SELECT SUM(year_lines), SUM(year_allowed_cents) FROM imap_uses
                                      WHERE plan_id = ? AND use IN ({", ".join("?" * len(im.YEAR_USES))})""", (im.NO_PLAN, *im.YEAR_USES)).fetchone()
    return {"payments_for_every_code_together": lines, "allowed": _usd(allowed),
            "words": f"Plans with fewer than {im.MIN_PATIENTS} patients are not named or ranked here. Whether they paid for this code is in the lines "
                     "table (query)."} if lines else None


def _no_price_known(names: _Names, unread: dict[str, int]) -> dict:
    """The plans that can be nobody's lowest or highest price, since theirs is not known."""
    return {"plans": len(unread), "names": [names.label[i] for i in list(unread)[:NAMED]], "paid_in_all": _usd(sum(unread.values())),
            "words": "Their remittances give no allowed amount, so no price of theirs can be read. Whether they paid for this code is in the "
                     "lines table (query)."}


def _flat(conn, names: _Names, ids: list[str], rows: list[dict]) -> list[dict] | None:
    """The one share of Medicare's fee that a plan's codes are paid at, where there is one, as the plan's own page gives it: what one code
    is paid can then be told from what the plan pays them all."""
    here, m = {p["plan_id"] for r in rows for p in r["plans"]}, read._Map(conn)
    spreads = {i: read._spread(m, m.services(i)) for i in ids if i in here}
    return [{"plan": names.label[i], "pct": _share(s["flat"])} for i, s in spreads.items() if s and s["flat"]][:NAMED] or None


def _moved(conn, names: _Names, ids: list[str] | None, asked: dict) -> tuple[read._Map, list[dict], list[dict]]:
    """What changed at every plan: the map, the prices that can be compared with the year before, and those that moved, the most allowed
    first. The page has this table on one plan's page only, and reading every plan's page would take minutes: the rule of that table
    (plan_answer's `changes`) is applied here to the same rows, read once. tests/test_ask_insurers.py holds the two to the same answer."""
    m, wanted = read._Map(conn), _wanted(asked)
    both = [c for plan_id in (list(names.label) if ids is None else ids) for c in m.services(plan_id)
            if c["price_cents"] and c["last_cents"] and wanted(c["code"])]
    moved = [c for c in both if abs(c["price_cents"] - c["last_cents"]) >= im.CHANGE_MIN * c["last_cents"]]
    return m, both, sorted(moved, key=lambda c: -c["year_allowed_cents"])


def _none_moved(both: list[dict], these: str) -> str:
    return f"{NOTHING_MOVED}{these}. {TWO_YEARS}" if both else f"No price{these or ' here'} can be compared with last year's. {TWO_YEARS}"


def _own_payments(conn) -> Callable[[str, dict], dict[str, int] | None]:
    """For a plan's code row whose price is its price list's: the plan's own payments at full price in the price's year and the year before. The
    list's price is seen on the payments of every plan on it, so a plan can show a change with none of its own last year. The physicians'
    hold those that name no clinician of a known type, as their price does (read._Map.amounts)."""
    held: Counter = Counter()
    for *paid, n in conn.execute("""SELECT c.plan_id, c.code, c.part, c.place, c.clinician, i.year, COUNT(*)
                                    FROM imap_lines i JOIN imap_cells c ON c.cell_id = i.cell_id WHERE i.priced = 1 GROUP BY 1, 2, 3, 4, 5, 6"""):
        held[tuple(paid)] = n

    def of(plan_id: str, r: dict) -> dict[str, int] | None:
        if r["price_from"] != "list":
            return None
        types = ("physician", "unnamed") if r["clinician"] == "physician" else (r["clinician"],)
        return {year: sum(held[plan_id, *read._way(r)[:3], who, year] for who in types) for year in (str(int(r["price_year"]) - 1), r["price_year"])}
    return of


def _known_of(m: read._Map, names: _Names, ids: list[str] | None, asked: dict, both: list[dict]) -> tuple[dict, dict | None]:
    """Whose prices could be compared with last year's, and whose nobody can: every insurer that paid in these months, or each plan a
    name fits. "Nothing moved" is said of the first alone."""
    key = "insurer" if ids is None else "plan"

    def who(plan_id: str) -> str:
        return m.plans[plan_id]["insurer"] if ids is None else names.label[plan_id]
    wanted, unread = _wanted(asked), _unread(m.conn, ids)
    rows = [c for i in (names.label if ids is None else ids) for c in m.services(i) if wanted(c["code"]) and c["year_lines"] > 0]
    told, paid = {c["plan_id"] for c in both}, {c["plan_id"] for c in rows} | set(unread)
    compared = list(dict.fromkeys(who(i) for i in names.label if i in told))
    # (Medicare's own fees are published for both years: they are never "not known")
    unknown = [w for w in dict.fromkeys(who(i) for i in names.label if i in paid and m.plans[i]["kind"] != "medicare") if w not in compared]
    # (of the insurers that were compared, the prices nobody could compare: read as "all of Aetna was checked" without them)
    held = {c["cell_id"] for c in both}
    alone = [c for c in rows if c["cell_id"] not in held and who(c["plan_id"]) in compared]
    return ({"plans": len(told), "prices": len(both), "of_prices": len({c["cell_id"] for c in (*rows, *both)})}
            | ({"insurers" if ids is None else "names": compared[:3 * NAMED]} if compared else {})
            | ({"no_year_before": {"prices": len(alone), "codes": sorted({c["code"] for c in alone})[:3 * NAMED]}} if alone else {}),
            {f"{key}s": len(unknown), "names": unknown[:3 * NAMED]} | _kept(one_amount_all_year=_one_amount(m, [
                c for c in rows if c["plan_id"] not in told and who(c["plan_id"]) in unknown])) if unknown else None)


def _one_amount(m: read._Map, cells: list[dict]) -> dict | None:
    """Of prices with no year before to be held to: how many were one amount on every payment of this year, and between which months of service. A
    cut inside the year would have made two amounts of one."""
    year = im.info(m.conn)["price_year"]
    # (of a price that moved, the payments since are at one amount: the change before them is the very thing this is asked for)
    same = {c["cell_id"] for c in cells if c["price_year"] == year and read._told(c) and c["price_share"] == 1 and c["price_lines"] > 1 and not c["moved_month"]}
    months = [(first, last) for cell, first, last in m.conn.execute(
        """SELECT i.cell_id, MIN(substr(l.service_date, 1, 7)), MAX(substr(l.service_date, 1, 7)) FROM imap_lines i JOIN lines l ON l.line_key = i.line_key
           WHERE i.priced = 1 AND i.year = ? GROUP BY i.cell_id""", (year,)) if cell in same] if same else []
    return {"prices": len(same), "of_prices": len(cells)} | ({"services_from": min(a for a, _b in months), "services_to": max(b for _a, b in months)}
                                                             if months else {}) if same else None


def _two_years(year: str | None) -> str | None:
    """What a price of the changes is held to: whole years of service, never the months of payments the money beside it is of."""
    return f"services of {int(year) - 1} with services of {year}" if year else None


def _changes_view(conn, names: _Names, ids: list[str] | None, asked: dict) -> dict:
    m, both, moved = _moved(conn, names, ids, asked)
    year, own = im.info(conn)["price_year"], _own_payments(conn)
    compared, unknown = _known_of(m, names, ids, asked, both)

    def change(c: dict) -> dict:
        return _kept(
            plan=names.label[c["plan_id"]], insurer=m.plans[c["plan_id"]]["insurer"], code=c["code"], service=read._family(c["code"]),
            billed_as=_way(c), price_the_year_before=_usd(c["last_cents"]), price_now=_usd(c["price_cents"]), moved_since=c["moved_month"],
            price_read_in=_older(c, year), change_pct=_pct(read._change(c["price_cents"], c["last_cents"])),
            medicares_change_pct=_pct(read._change(c["medicare_cents"], c["medicare_last_cents"])),
            allowed_in_these_months=_usd(c["year_allowed_cents"]), price_now_read_on=_seen_on(c), read_from=im.PRICE_FROM[c["price_from"]],
            its_own_payments=own(c["plan_id"], c),
            few_patients=FEW_PATIENTS if c["few_patients"] else None)
    cuts, raises = ([c for c in moved if (c["price_cents"] < c["last_cents"]) == cut] for cut in (True, False))
    unread = ids and len(_unread(conn, ids)) == len(ids)
    return _kept(compares=_two_years(year), compared=compared, nothing_known_of=unknown) | {
        "plans_that_cut": len({c["plan_id"] for c in cuts}), "plans_that_raised": len({c["plan_id"] for c in raises}),
        **_first("cuts", cuts, MOST_CHANGES, change, "prices", "year_allowed_cents"),
        **_first("raises", raises, MOST_CHANGES, change, "prices", "year_allowed_cents")} | _kept(
        words=None if moved else _nothing(conn, names, ids, _what(asked)) if unread else _none_moved(both, _of_these(ids, asked)))


def _one_plan(conn, names: _Names, ids: list[str], asked: dict) -> tuple[str, str, str] | None:
    """The one plan asked about, and the part and place the code was paid by: as asked, else the way it allowed the most. None where it
    paid nothing for it. Of the plans a name fits, only those that paid for the code are asked about."""
    ways = [w for w in read._rows(conn, "SELECT plan_id, part, place, clinician, year_allowed_cents FROM imap_cells WHERE code = ?", (asked["code"],))
            if w["plan_id"] in ids and all(asked[k] in (None, w[k]) for k in ("part", "place", "clinician"))]
    having = [i for i in ids if any(w["plan_id"] == i for w in ways)]
    if len(having) > 1:
        raise ToolError(f"That name fits {len(having):,} plans that paid for {asked['code']}: {names.named(having)}. Ask again with one of them.")
    allowed: Counter = Counter()
    for w in ways:
        allowed[w["part"], w["place"]] += w["year_allowed_cents"]
    return (having[0], *min(allowed, key=lambda way: (-allowed[way], way))) if having else None


def _of_one_plan(d: dict, names: _Names) -> dict:
    """What the two views of one plan and one code start with. `d` is who_answer's: the plan's price in the year asked for."""
    prices = {im.CLINICIANS[k]: _usd(cents) for k, cents in d["prices"].items() if cents is not None}
    return {"plan": names.label[d["plan_id"]], "code": d["code"], "service": d["family"],
            "billed_as": ", ".join(filter(None, (im.PLACES[d["place"]], im.PARTS[d["part"]] if d["part"] else ""))),
            "year_of_service": d["year"]} | _kept(
        other_years_on_file=[y for y in d["years"] if y != d["year"]] or None, the_plans_price=prices or None, its_price_moved_in=d["moved_month"],
        words=None if d["rows"] else f"No payment at full price is on file for {d['year']}.")


def _who_view(conn, names: _Names, ids: list[str], asked: dict) -> dict:
    one = _one_plan(conn, names, ids, asked)
    if not one:
        return {"who": [], "words": _nothing(conn, names, ids, asked["code"])}
    d = read.who_answer(conn, one[0], asked["code"], *one[1:], asked["year"])

    def paid(cell: tuple[dict, str, dict]) -> dict:
        r, office, c = cell
        return _kept(
            clinician=r["name"], type=im.CLINICIANS.get(r["clinician"]), office=office or NO_OFFICE, allowed_most_often=_usd(c["per_cents"]),
            on_payments=c["lines"], of_payments=c["all_lines"], under_the_plans_price=_usd(c["under_cents"]),
            paid_about_half=ABOUT_HALF if _about_half(c) else None, open_item=c["finding_id"],
            all_paid_before_the_price_moved_in=c["until"], price_then=_usd(c["price_cents"]) if c["until"] else None)
    cells = [(r, office, c) for r in d["rows"] for office, c in zip(d["offices"], r["cells"]) if c]
    return _of_one_plan(d, names) | _first("who", cells, MOST_ROWS, paid, "rows") | {
        "amounts": [{"dollars": _usd(a["per_cents"]), "payments": a["lines"], "first_visit_month": a["from"], "last_visit_month": a["to"]}
                    for a in d["amounts"]]}


def _about_half(c: dict) -> bool:
    """Whether all that a clinician was paid at one office for a code was about half of the price, as second procedures of a day are. The page then marks
    nothing as under the price, however far under it the amount is (insurer_map_read._who_cell)."""
    price = c["price_cents"]
    return c["under_cents"] is None and price is not None and detect.short_enough(price - c["per_cents"], price)


def _payments_view(conn, names: _Names, ids: list[str], asked: dict) -> dict:
    one = _one_plan(conn, names, ids, asked)
    if not one:
        return {"payments": [], "words": _nothing(conn, names, ids, asked["code"])}
    d = read.lines_answer(conn, one[0], asked["code"], *one[1:], asked["clinician"], asked["year"])
    shown = d["rows"][:MAX_LIST]
    older = d["lines"] - d["archived"] - len(shown)
    return _of_one_plan(read.who_answer(conn, one[0], asked["code"], *one[1:], d["year"]), names) | {
        "payments_in_all": d["lines"], "payments": [_payment(r) for r in shown]} | _kept(
        payments_left_out={"payments": older, "words": "older ones; a document's insurers block writes every one"} if older else None,
        in_the_archive=d["archived"] or None)


def _payment(r: dict) -> dict:
    """One payment, with no id of its claim."""
    return _kept(service_day=r["service_date"], paid_on=r["payment_date"], clinician=r["clinician"] or None, office=r["office"] or NO_OFFICE,
                 units=r["units"],
                 charge=_usd(r["charge_cents"]), allowed=_usd(r["allowed_cents"]), paid=_usd(r["paid_cents"]), patients_part=_usd(r["patient_cents"]))


def _all_prices(conn, names: _Names, ids: list[str] | None, asked: dict) -> tuple[read._Map, tuple, str, list[dict], list[dict]]:
    """Every price of the plans asked for, from one reading of the map (reading each plan's page would take minutes): the map, the comparison, whose
    prices are shown, the plans with the most money first, and their code rows, those with too few payments for a price too."""
    m, wanted, show = read._Map(conn), _wanted(asked), asked["show"] or "all"
    plans = [p for p in (m.plans[i] for i in (names.label if ids is None else ids))
             if show == "all" or (p["negotiable"] == "yes") == (show == "negotiable")]
    return m, (*asked["base"], None), show, plans, [c for p in plans for c in m.cells[p["plan_id"]] if wanted(c["code"])]


# a price's own field for each order, and why a price has none
NOT_HELD = "no payment that a contract in use covers"
PRICE_ORDERS = {"percent": ("pct", 1, "no percent: a drug, a skin substitute or radiation, a code Medicare has no fee for, or one you never pursue"),
                "gain": ("gain_cents", -1, "no gain: nothing to compare the price with, or an insurer you cannot negotiate with"),
                "change": ("change", 1, "no price of the year before"), "money": ("allowed_cents", -1, "")}


def _prices_view(conn, names: _Names, ids: list[str] | None, asked: dict) -> dict:
    """The prices of every plan together, in the order asked for. "For which codes is it worst" took a call for each plan, and a code with no one
    price was lost in sorting them by hand: those are here too, each amount with its percent of Medicare's fee."""
    m, base, show, plans, cells = _all_prices(conn, names, ids, asked)
    year, own, (field, sign, why) = im.info(conn)["price_year"], _own_payments(conn), PRICE_ORDERS[asked["order"]]
    if contract := base[0] == "contract":
        m.book.work([p["plan_id"] for p in plans])          # (all of them at once: one by one it is a query for each)
        why = NOT_HELD if asked["order"] in ("percent", "gain") else why
    rows = [m.code_row(c, base) | {"plan_id": c["plan_id"]} for c in cells]

    def price(r: dict) -> dict:
        return {"plan": names.label[r["plan_id"]], "insurer": m.plans[r["plan_id"]]["insurer"], **_price_row(r, year, own(r["plan_id"], r), contract)}

    def lowest(r: dict) -> float:
        """Where a row with no one price stands among its like: at what most of its payments were allowed."""
        return _of_medicares(r, r["amounts"]["rows"][0]["per_cents"] if r["amounts"] else r["price_cents"]) or 99
    told, several, none = _apart(rows)
    if contract:
        told, several, none = _checked_or_told(rows)
    listed = sorted((r for r in told if r[field] is not None), key=lambda r: (sign * r[field], -r["allowed_cents"]))
    # (drugs have a table of their own on the page, and no fee of Medicare's that an amount of theirs could be a percent of)
    several = sorted((r for r in several if r["group"] == "services"), key=lambda r: (lowest(r), -r["allowed_cents"]))
    rest = len(told) - len(listed)
    return {"against": read._against(m, base), "shown": im.SHOW[show], "plans": len({r["plan_id"] for r in (*told, *several, *none)})} | _first(
        "prices", listed, MOST_PRICES, price, "prices", "allowed_cents") | _kept(
        not_in_this_order={"prices": rest, "words": why} if rest else None) | (
        _first("no_one_price", several, MOST_APART, price, "codes", "allowed_cents") if several else {}) | _kept(
        too_few_payments_for_a_price=_few(none, codes=len(none)),
        words=None if listed or several else f"{NO_CHECK_YET}. {NO_CHECK_WHY}" if contract else "No price that was asked for is in these figures.")


# ---------------------------------------------------------------------------------------------- the contracts the practice has on file
CONTRACT_STATES = {"now": "In use", "ahead": "Starts {starts}: no payment is checked against it until then", "draft": "Draft: no page compares with it",
                   "past": "Ended {ends}: later payments are checked against nothing"}
STATE_COUNTS = {"now": "in_use", "ahead": "start_later", "draft": "drafts", "past": "ended"}


def _covers(c: dict, p: dict) -> bool:
    """Whether a contract, as contracts_answer has it, is for a plan on file (contracts.Contract.holds)."""
    if c["scope"] == "insurer":
        return (c["insurer"], c["lob"]) == (p["insurer"], p["lob"])
    key = "plan_id" if c["scope"] == "plan" else "list_id"
    return c[key] is not None and c[key] == p[key]


def _contracts_of(conn, names: _Names, ids: list[str] | None) -> tuple[dict, list[dict]]:
    """Every contract on file, and of them those for a plan the name fits. One that fits no plan any more goes by its insurer's name."""
    d, plans = contracts.contracts_answer(conn), [p for p in names.rows if ids is None or p["plan_id"] in ids]
    insurers = {p["insurer"] for p in plans}
    return d, [c for c in d["contracts"] if ids is None or (any(_covers(c, p) for p in plans) if c["plans_n"] else c["insurer"] in insurers)]


def _contract_prices(c: dict) -> str:
    return c["prices_words"] + "".join(f", {contracts._said_pct(x['pct'])} for {x['codes']}" for x in c.get("except") or ())


def _contract_for(c: dict) -> str:
    return ("the price list " if c["scope"] == "list" else "") + c["scope_words"]


def _elsewhere(c: dict, here: str = "") -> str:
    """The payments a contract has a fee for too, and another one checks because it counts first, as the contracts' page says them (contracts.js
    ctElsewhere): a wide contract beside a plan's own would read as if nothing it has a fee for was ever paid. `here`: of one plan's payments."""
    names, n, more = [x["name"] for x in c["elsewhere"]], sum(x["lines"] for x in c["elsewhere"]), "more " if c["check"] else ""
    if not n:
        return ""
    first = " and ".join(filter(None, (", ".join(names[:-1]), names[-1])))
    return (f"{_n(n, more + 'payment')} it has a fee for{here} {'is' if n == 1 else 'are'} checked against {first}, which "
            f"{'counts' if len(names) == 1 else 'count'} first." + ("" if more else f" No other payment{here} can be checked against it yet."))


def _contract(c: dict, here: str = "") -> dict:
    """A contract as its page says it: whom it is for, its days, what it pays, and how the payments compare with it. That a person wrote a note beside
    it is not said, nor the file it came from: both can name anyone."""
    k, state, days = c["check"], c["contract_state"], None
    if state == "now" and c["ends"]:
        days = (date.fromisoformat(c["ends"]) - date.fromisoformat(runtime.practice_today())).days
    other = _elsewhere(c, here)
    none = FITS_NONE if c.get("plans_n") == 0 else NOT_CHECKED if state != "ahead" and not other else None
    return _kept(
        contract=c["name"], insurer=c.get("insurer"), covers=_contract_for(c), state=CONTRACT_STATES[state].format(**c), first_day=c["starts"],
        last_day=c["ends"] or "none given", days_left=days, prices=_contract_prices(c),
        pa_or_np_is_paid_pct_of_a_fee=c["pa_np_pct"] if c.get("pa_np_pct") not in (None, 100) else None,
        # (a draft holds nothing yet, so its figures stand apart: beside the others they would be added up with them)
        **({"how_it_would_fit": _checked(k)} if k and state == "draft" else _checked(k) if k else {}), payments_another_contract_checks=other or None,
        words=None if k else none)


def _checked(k: dict) -> dict:
    """How a contract's payments compare with it: ContractCheck."""
    return {"payments_checked": k["lines"], "services_from": k["from"], "services_to": k["to"], "as_agreed": k["at_n"], "under_it": k["under_n"],
            "short": _usd(k["short_cents"])} | _kept(
        over_it=k["over_n"] or None, over=_usd(k["over_cents"]) if k["over_n"] else None, codes_checked=k["codes"], not_counted=_halves(k) or None,
        paid_codes_it_has_no_fee_for={"codes": k["without_codes"], "allowed": _usd(k["without_cents"])} if k["without_codes"] else None,
        doubt=DOUBT if 2 * k["at_n"] < k["lines"] else None)


def _halves(k: dict) -> str:
    """The second procedures of a day a check leaves out, as the contracts' page says them (contracts.js ctHalves), so that nobody takes them for
    short payments."""
    n = k["half_n"]
    return (f"{_n(n, 'more payment')} {'was' if n == 1 else 'were'} for a procedure done beside another one that day, and came to about half its usual "
            f"price, as insurers pay a second procedure. {'It is' if n == 1 else 'They are'} not counted here.") if n else ""


def _contract_code(names: _Names, r: dict) -> dict:
    """One way of billing under a contract: its fee, what was allowed most often, and the payments that were as agreed, under it and over it."""
    on = [names.label[p["plan_id"]] for p in r["plans"]]
    return _kept(
        code=r["code"], service=r["family"], billed_as=_way(r), contract_pays=_usd(r["fee_cents"]), allowed_most_often=_usd(r["usual_cents"]),
        payments_checked=r["lines"], as_agreed=r["at_n"], under_it=r["under_n"] or None, short=_usd(r["short_cents"]) if r["under_n"] else None,
        over_it=r["over_n"] or None, over=_usd(r["over_cents"]) if r["over_n"] else None, plans=on[:NAMED],
        more_plans=len(on) - NAMED if len(on) > NAMED else None)


def _no_fee(r: dict) -> dict:
    """What was paid of a code a contract has no fee for, and whether another one in use has: only where none has is a fee missing."""
    n, other = r["lines"], r["elsewhere_n"]
    return {"code": r["code"], "billed_as": _way(r), "payments": n, "allowed": _usd(r["allowed_cents"])} | _kept(
        another_contract_in_use_has_a_fee="yes" if other >= n else f"for {other:,} of {_n(n, 'payment')}" if other else None)


def _agreed(conn, c: dict, code: str) -> dict:
    """What a contract pays for one code, paid already or not: its fees as they are on file, or its percent of Medicare's fee."""
    this = contracts._one(conn, c["contract_id"])
    if c["contract_kind"] == "percent":
        return {"it_pays": f"{contracts._said_pct(this.pct(code))} of Medicare's " + (
            f"{c['medicare_year']} fee" if c["medicare_year"] else "fee of the year of service")}
    fees = sorted((place, part, cents) for (at, part, place), cents in this.fees.items() if at == code)
    return {"its_fees": [{"billed_as": ", ".join(filter(None, (im.PLACES[place] if place else "Everywhere", im.PARTS[part] if part else ""))),
                          "dollars": _usd(cents)} for place, part, cents in fees]} if fees else {"words": f"It has no fee for {code}."}


def _contract_rows(conn, c: dict, ids: list[str] | None, code: str) -> tuple[list[dict], dict]:
    """A contract's rows for the plans and the code asked about, the most short first, and its page."""
    d = contracts.contract_answer(conn, c["contract_id"])
    return [r for r in d["rows"] if code in ("", r["code"]) and (ids is None or any(p["plan_id"] in ids for p in r["plans"]))], d


def _uncovered(names: _Names, ids: list[str] | None, on_file: list[dict]) -> dict[str, list[dict]]:
    """The plans no contract in use is for, the most allowed first, by why: none was ever added, it has ended, or it is a draft or starts later. Of those
    whose prices the government sets there is none to have."""
    out: dict[str, list[dict]] = {"none": [], "ended": [], "not_yet": [], "government": []}
    for p in (p for p in names.rows if ids is None or p["plan_id"] in ids):
        states = {c["contract_state"] for c in on_file if _covers(c, p)}
        if "now" not in states:
            out["not_yet" if states & {"ahead", "draft"} else "ended" if states else "government" if p["negotiable"] == "no" else "none"].append(p)
    return out


UNCOVERED = {"none": "plans_with_no_contract", "ended": "plans_whose_contract_has_ended", "not_yet": "plans_whose_contract_is_a_draft_or_starts_later"}


def _contracts_view(conn, names: _Names, ids: list[str] | None, asked: dict) -> dict:
    """What is on file, with its check; for an insurer, a code or the only contract there is, its codes too; and the plans that have none."""
    d, mine = _contracts_of(conn, names, ids)
    states, code = Counter(c["contract_state"] for c in mine), asked["code"]
    out = {"on_file": {name: states[k] for k, name in STATE_COUNTS.items() if states[k]}, **_first("contracts", mine, MOST_CONTRACTS, _contract, "contracts")} \
        if mine else {}
    checks = [c["check"] for c in mine if c["check"] and c["contract_state"] != "draft"]            # (a payment is checked against one of them alone)
    if checks:
        out["together"] = {"payments_checked": sum(k["lines"] for k in checks), "as_agreed": sum(k["at_n"] for k in checks),
                           "under_it": sum(k["under_n"] for k in checks), "short": _usd(sum(k["short_cents"] for k in checks))}
    opened = mine[:SEVERAL] if ids is not None or code or len(mine) == 1 else []
    most, by_code = MOST_ROWS // max(1, len(opened)), []
    for c in opened:
        rows, page = _contract_rows(conn, c, ids, code)
        bare = [r for r in page["without"] if code in ("", r["code"])]
        by_code.append({"contract": c["name"]} | (_agreed(conn, c, code) if code else {})
                       | (_first("codes", rows, most, lambda r: _contract_code(names, r), "rows") if rows else {}) | _kept(
            paid_without_a_fee=[_no_fee(r) for r in bare[:NAMED]] or None,
            paid_without_a_fee_left_out=(page["without_n"] if not code else len(bare)) - NAMED if len(bare) > NAMED else None,
            codes_paid_with_no_fee_in_any_contract_in_use=page["nowhere_n"] if bare and not code else None,
            another_contract_counts_first=[o["name"] for o in page["others"] if o["first"]] or None))
    out |= _kept(by_code=by_code or None, contracts_not_opened=len(mine) - len(opened) if opened and len(mine) > len(opened) else None)
    for why, plans in _uncovered(names, ids, d["contracts"]).items():
        if plans and why in UNCOVERED:
            out[UNCOVERED[why]] = {"plans": len(plans), "allowed_in_these_months": _usd(sum(names.allowed[p["plan_id"]] for p in plans)),
                                   "names": [names.label[p["plan_id"]] for p in plans[:NAMED]]}
        elif plans:
            out["plans_whose_prices_the_government_sets"] = len(plans)
    return out | _kept(removed_from_file=d["removed_n"] or None, words=None if mine else f"{NONE_ON_FILE}. {WITH_ONE}" if not d["contracts"] else
                       "No contract of yours is on file for the plans that name fits, so nobody can say whether they paid what they agreed to.")


# ----------------------------------------------------------------------------------------------------- prices that moved, new plans
MOVES = {"down": "cuts", "up": "raises", "medicare": "moved_as_medicares_fee_did", "apart": "drugs_skin_substitutes_and_radiation"}
NONE_NEW = "None of the plans that name fits is new."


def _move_key(r: dict) -> tuple:
    """What two plans' changes of a price must share to stand in one row of the page: the service, the month and the kind of change, and both prices."""
    return (*read._way(r), r["month"], bool(r["inside"]), r["before_cents"], r["now_cents"])


def _moves_of(conn, ids: list[str] | None, asked: dict) -> tuple[dict, dict[str, list[dict]]]:
    """The page's rows of what was asked for, by kind, the most dollars a year first, each with the plans it is of: the page names a price list where several
    plans moved alike, and imap_moves says which of its plans did. Their payments and dollars are the page's, all the plans' added up. Where plans were
    asked for they are those plans' own, and `alike` are the others of the row: one plan was given the money of its whole price list."""
    d, wanted, at = read.moves_answer(conn), _wanted(asked), {}
    rows = [r | {"kind": kind, "insurer": g["insurer"], "group": [p["plan_id"] for p in g["plans"]], "of": []}
            for kind in MOVES for g in d[kind] for r in g["rows"] if wanted(r["code"])]
    for r in rows:
        for plan_id in r["group"]:
            at[(plan_id, r["kind"], *_move_key(r))] = r
    cells = {c["cell_id"]: c for c in read._rows(conn, "SELECT * FROM imap_cells WHERE cell_id IN (SELECT cell_id FROM imap_moves)")}
    for m in insurer_moves.told(conn):
        x = cells[m["cell_id"]] | m
        # (Medicare's own fee can move another way at some of the plans, so the same change stands with those that moved as it did and with those that
        # did not: a plan is of the row of its kind)
        if r := at.get((x["plan_id"], read._move_kind(x, x), *_move_key(x))):
            r["of"].append(x)
    out: dict[str, list[dict]] = {kind: [] for kind in MOVES}
    items = read._Map(conn) if ids is not None and any(r["asked"] for r in rows) else None
    for r in rows:
        own = [x for x in r["of"] if ids is None or x["plan_id"] in ids]
        if ids is not None and not own:
            continue
        if ids is not None:
            r |= {k: sum(x[k] for x in own) for k in ("lines_before", "lines_now", "year_cents")} | {
                "few_patients": all(x["few_patients"] for x in own),
                "medicare_change": read._change(*read._fees(own[0], r["month"][:4])),       # (it can be another one at each plan of the row)
                "asked": r["asked"] and any(x["moved_month"] == x["month"] and items.asked(x) for x in own)}
        on, every = {x["plan_id"] for x in own}, {x["plan_id"] for x in r["of"]}
        out[r["kind"]].append(r | {"on": [i for i in r["group"] if i in on], "alike": [i for i in r["group"] if i in every - on]})
    for of in out.values():
        of.sort(key=lambda r: (-abs(r["year_cents"]), r["insurer"], *read._way(r), r["month"]))
    return d, out


AFTER = "All of them came after these months"


def _after(d: dict, n: dict) -> bool:
    """Whether a new plan has paid nothing in the months of the map: its first payment is of the month after them."""
    return n["first_month"] > ((d["months"] or {}).get("to") or "9")


def _new_plans(d: dict, ids: list[str] | None, asked: dict) -> list[dict]:
    return [] if _what(asked) else [n for n in d["new_plans"] if ids is None or n["plan_id"] in ids]


def _moves_words(d: dict, some: bool, these: str = "") -> str | None:
    """Why there is nothing to show: the analysis failed to look, or no price is seen to have moved, of those asked for (_of_these)."""
    return f"{MOVES_FAILED} ({d['failed']}). {NEXT_TRIES}" if d["failed"] else None if some else (
        f"{NO_MOVE[:-1]}{these}. A move shows once at least {insurer_moves.SIDE_LINES} payments on each side of it are at one amount.")


def _move_doubt(r: dict) -> str | None:
    """What to know of a change before believing it."""
    return ASKS_FOR_IT if r["asked"] else FEW_SINCE if r["lines_now"] < im.PRICE_LINES else None


def _was(names: _Names, n: dict) -> str | None:
    """Where the patients of a new plan were before."""
    return f"{n['was_patients']:,} of them were paid for by {names.label[n['was']['plan_id']]} before." if n["was"] else (
        f"Nothing from {n['insurer']} is on file before that month." if n["insurer_new"] else None)


def _moves_view(conn, names: _Names, ids: list[str] | None, asked: dict) -> dict:
    d, of = _moves_of(conn, ids, asked)
    worth = "in_these_months" if _short(d) else "a_year"

    def move(r: dict) -> dict:
        on, alike = ([names.label[i] for i in r[k]] for k in ("on", "alike"))
        return _kept(
            plans=on[:NAMED], more_plans=len(on) - NAMED if len(on) > NAMED else None, moved_alike_at=alike[:NAMED] or None,
            moved_alike_at_more_plans=len(alike) - NAMED if len(alike) > NAMED else None, insurer=r["insurer"], code=r["code"], service=r["family"],
            billed_as=_way(r), month=r["month"], price_before=_usd(r["before_cents"]), price_since=_usd(r["now_cents"]), change_pct=_pct(r["change"]),
            medicares_change_pct=_pct(r["medicare_change"]), payments_before=r["lines_before"], payments_since=r["lines_now"], doubt=_move_doubt(r),
            **{worth: _usd(r["year_cents"])},
            few_patients=FEW_PATIENTS if r["few_patients"] else None)

    def new(n: dict) -> dict:
        return _kept(plan=names.label[n["plan_id"]], insurer=n["insurer"], first_paid_in=n["first_month"], patients=n["patients"],
                     allowed=None if _after(d, n) else _usd(n["allowed_cents"]), its_payments=AFTER + "." if _after(d, n) else None,
                     its_patients_before=_was(names, n))
    out: dict = {"looks_back_to": d["since"]}
    if d["failed"]:
        return out | {"words": _moves_words(d, False)}
    for kind, name in MOVES.items():
        rows = of[kind]
        if rows or kind in ("down", "up"):
            out |= _first(name, rows, MOST_CHANGES if kind in ("down", "up") else MOST_APART, move, "prices")
        if rows:
            out[name + "_in_all"] = _kept(prices=len(rows), plans=len({i for r in rows for i in r["on"]}), **{worth: _usd(sum(r["year_cents"] for r in rows))},
                                          words=ABOUT_MOVES.get(kind))
    sums: dict[str, Counter] = defaultdict(Counter)
    for kind in ("down", "up"):
        for r in of[kind]:
            sums[r["insurer"]][kind] += r["year_cents"]
    if sums:
        out |= _first("by_insurer", sorted(sums.items(), key=lambda s: (-sum(map(abs, s[1].values())), s[0])), MOST_INSURERS, lambda s: {
            "insurer": s[0], f"cuts_{worth}": _usd(s[1]["down"]), f"raises_{worth}": _usd(s[1]["up"])}, "insurers")
    fresh = _new_plans(d, ids, asked)
    if fresh:
        out |= _first("new_plans", fresh, MOST_APART, new, "plans")
    return out | _kept(about_new_plans=NEW_IS if fresh else None if _what(asked) else TOO_SHORT if not d["long_enough"] else NO_NEW if ids is None else NONE_NEW,
                       words=_moves_words(d, any(of.values()), _of_these(ids, asked)))


# ------------------------------------------------------------------------------------------- the clinicians a plan may not have set up
def _signs_of(conn, ids: list[str] | None) -> tuple[dict, list[dict]]:
    d = insurer_signs.signs_answer(conn)
    return d, [s for s in d["signs"] if ids is None or s["plan_id"] in ids]


def _sign_states(d: dict, part: bool) -> dict[str, str]:
    """What each state of a sign means, in the page's words. `part`: the plan has put some of the services under it right since, and not the others."""
    lately = _month(d["lately"]) if d["lately"] else ""
    right, them = ("all of it was put right", "all of them") if part else ("it was put right", "them")
    return {"now": f"It happened in {lately} or later, and nothing since says {'that ' if part else ''}{right}. Worth a call.",
            "some": f"The plan has paid the clinician in full since, but it refused these services {insurer_signs.AGAIN} times or more and has not paid {them} since.",
            "untold": f"The last time was before {lately}, and nothing since tells whether {right}. Ask when you have the plan on the phone.",
            "settled": "Something since says it was put right: a service paid in full, what was refused paid later, or patients who pay their usual part again. "
                       "Where services are still unpaid, ask the plan to correct the first day it has for the clinician and to work those claims again."}


def _signs_words(d: dict, some: bool, one: bool) -> str | None:
    return d["message"] if d["failed"] else None if some else NO_SIGN + (AT_THEM if one else "") + NO_SIGN_MEANS


def _worth(s: dict) -> str | None:
    """What the unpaid services would be allowed, and at which price that is read."""
    if not s["unpaid"]:
        return None
    if not s["worth_lines"]:
        return "no price here for them"
    own, none = s["worth_own"], s["unpaid"] - s["worth_lines"]
    listed = s["worth_lines"] - own
    of = "the plan's own price" if not listed else f"its price list ({listed:,}) and the plan's own price ({own:,})" if own else "its price list"
    return f"about {_money(s['worth_cents'])} at {of}" + (f", with no price for {none:,}" if none else "")


def _sign(names: _Names, s: dict) -> dict:
    share, items = s["share"], s["items"]
    whose = {"clinician": s["name"], "type": im.CLINICIANS.get(s["clinician"]), "plan": names.label[s["plan_id"]], "state": s["state_words"]}
    if share:
        what = {"patients_paid_40_pct_or_more_on_services": s["lines"], "of_services": share["services"], "allowed_on_them": _usd(share["allowed_cents"]),
                "patients_part_of_it": _usd(share["patient_cents"]), "with_your_other_clinicians": f"{share['others_high']:,} of {_n(share['others'], 'service')}"}
    else:
        what = {"the_plan_said": [{"words": x["words"], "code": x["code"], "services": x["lines"]} for x in s["says"]],
                "services_refused": s["lines"], "charged": _usd(s["charge_cents"]), "put_right_later": s["answered"],
                "paid_by_another_insurer_since": s["elsewhere"] or None, "still_unpaid": s["unpaid"],
                "still_unpaid_charged": _usd(s["unpaid_cents"]), "about_worth": _worth(s), "services_paid_in_full_since": s["since_n"],
                "services_paid_in_full_before": s["before_n"] or None,
                "codes_still_refused" if s["sign_state"] == "some" else "codes": [f"{c['code']} ({c['lines']:,})" for c in s["codes"][:NAMED]] or None,
                "more_codes": len(s["codes"]) - NAMED if len(s["codes"]) > NAMED else None,
                "on_the_worklist": _kept(to_work_now=items["open_n"], dollars=_usd(items["open_cents"]) if items["open_n"] else None,
                                         waiting=items["waiting_n"] or None, closed=items["closed_n"] or None, services_on_no_list=items["unlisted_n"] or None)}
    return _kept(**whose, **what, first_answered_so_in=s["first_month"], last_answered_so_in=s["last_month"], ask_the_plan=s["ask"],
                 few_patients=FEW_PATIENTS if s["few_patients"] else None)


def _signs_view(conn, names: _Names, ids: list[str] | None, asked: dict) -> dict:
    d, mine = _signs_of(conn, ids)
    out = {}
    for state, words in insurer_signs.STATES.items():
        if of := [s for s in mine if s["sign_state"] == state]:
            refused = [s for s in of if not s["share"]]
            out.setdefault("by_state", []).append({
                "state": words, "means": _sign_states(d, any(s["answered"] for s in of))[state], "clinicians_and_plans": len(of),
                "services_refused": sum(s["lines"] for s in refused),
                "charged": _usd(sum(s["charge_cents"] for s in refused)), "still_unpaid_charged": _usd(sum(s["unpaid_cents"] for s in refused))})
    out |= _first("signs", mine, MOST_SIGNS, lambda s: _sign(names, s), "clinicians_and_plans") if mine else {}
    return out | _kept(left_out=[{"why": r["words"], "services": r["lines"], "charged": _usd(r["charge_cents"])} for r in d["left"]] or None if ids is None else None,
                       words=_signs_words(d, bool(mine), ids is not None))


# --------------------------------------------------------------------------------------------------------- the surgery center's own fees
AGES = {"new_cents": "up_to_90_days", "year_cents": "up_to_a_year", "old_cents": "older"}


def _of_center(conn, asked: dict) -> tuple[dict, list[dict], list[tuple[dict, dict]]]:
    """The surgery center's page, the insurers asked for, and their codes with a figure, the furthest from Medicare's fee first."""
    try:
        d = insurer_center.center_answer(conn, asked["year"])
    except read.NoChoice:
        years = insurer_center.center_answer(conn)["years"]
        raise ToolError(f"No bill of the surgery center is on file for services of that year. The years on file: {', '.join(years)}.") from None
    mine = d["insurers"] if not asked["insurer"] or not d["center"] else _at_center(d["insurers"], asked["insurer"])
    rows = [(i, c) for i in mine for c in i["codes"] if asked["code"] in ("", c["code"])]
    return d, mine, sorted(rows, key=lambda r: (r[1]["gain_cents"] is None, -abs(r[1]["gain_cents"] or 0), -r[1]["allowed_cents"], r[1]["code"], r[0]["name"]))


def _at_center(insurers: list[dict], typed: str) -> list[dict]:
    """The insurers of the center's page a name fits. They have EMA's names, so the map's plans do not help: the name itself, else its words, else what
    the payer names' own rules make of it (UHC)."""
    def words(i: dict) -> set[str]:
        return set(_split(f"{i['name']} {KIND_WORDS.get(i['kind'], '')} {SHORT_FOR.get(i['kind'], '')}"))
    want = [w for w in _split(typed) if w not in NO_NAME]
    fits = ([i for i in insurers if _fold(i["name"]) == _fold(typed)]
            or [i for i in insurers if want and all(_holds(words(i), w) for w in want)]
            or [i for i in insurers if not i["fold"] and _insurer(i["name"]) == _insurer(typed)])
    if not fits:            # (the same words for one that is nowhere and for one too small to be named)
        raise ToolError(f"No insurer of that name has a row on the surgery center's page, which never names one with fewer than {im.MIN_PATIENTS} patients "
                        f"there. The insurers it names: {'; '.join(i['name'] for i in insurers[:3 * NAMED]) or 'none'}.")
    return fits


def _center_code(i: dict, c: dict) -> dict:
    amounts = c["amounts"]
    return _kept(
        insurer=i["name"], code=c["code"] or "No code", service=c["family"], units=c["units"], allowed=_usd(c["allowed_cents"]),
        allowed_for_one_unit=_usd(c["price_cents"]), read_on_lines=c["price_lines"] if c["price_cents"] is not None else None,
        no_one_price={"why": insurer_center.PRICE_FROM[c["price_from"]]} | ({"amounts": [{"dollars": _usd(a["per_cents"]), "lines": a["lines"]}
                                                                                          for a in amounts["rows"]]} if amounts else {}) if c["price_cents"] is None else None,
        medicares_center_fee=_usd(c["fee_cents"]), no_fee_of_medicares=c["no_fee"] if c["fee_cents"] is None else None,
        compared_with_your_own_charge=_usd(c["against_cents"]) if c["at_charge"] else None, pct_of_comparison=_share(c["pct"]),
        more_for_the_years_services_at_it=_usd(c["gain_cents"]), medicares_fee_next_year=_usd(c["next_cents"]), note=c["note"],
        few_patients=FEW_PATIENTS if c["few_patients"] else None)


def _center_insurer(i: dict) -> dict:
    return _kept(
        insurer=i["name"], small_insurers_in_it=i["folded"] or None, patients=i["patients"], operations=i["operations"], allowed=_usd(i["allowed_cents"]),
        pct_of_medicares_center_fee=_share(i["pct"]), read_on_operations=i["compared_operations"] or None,
        more_at_medicares_fee_where_it_pays_less=_usd(i["below_cents"]), less_at_it_where_it_pays_more=_usd(i["above_cents"]),
        medicares_fee_next_year_pct=_pct(i["next_change"]), note=i["note"])


def _center_lead(d: dict) -> dict:
    """The page's first box: of the insurers named there that can be negotiated with, the furthest under Medicare's fee and the furthest over it, each
    over all of its codes that are compared. Where none of them is under it, that, and what small ones added up under no name pay."""
    lead, told = d["lead"] or {}, [i for i in d["insurers"] if i["pct"] is not None]
    small = [i for i in told if i["fold"] and i["negotiable"] == "yes"]
    none = None if lead.get("under") else NO_CENTER_UNDER if lead else NO_CENTER_COMPARED if not told else NO_CENTER_NAMED_LEAD if small else NO_CENTER_LEAD

    def said(name: str) -> dict | None:
        s = lead.get(name)
        both = s and name == "under" and s["above_cents"]
        return s and _kept(
            insurer=s["name"], pct_of_medicares_center_fee=_share(s["pct"]), on_operations=s["compared_operations"],
            more_at_medicares_fee=_usd(s["below_cents"] + s["above_cents"]) if name == "under" else None,
            of_it_more_where_it_pays_less=_usd(s["below_cents"]) if both else None, of_it_less_where_it_pays_more=_usd(s["above_cents"]) if both else None)
    return _kept(words=none and none + ".", insurers_compared=lead.get("compared"), under=said("under"), over=said("over"),
                 small_insurers_together_under_it=[{"insurers": i["name"], "how_many": i["folded"], "pct_of_medicares_center_fee": _share(i["pct"])}
                                                   for i in small if none and i["pct"] < 1] or None)


def _center_old(d: dict) -> str | None:
    """That EMA's report is old, the way the page says it."""
    if not d["old"]:
        return None
    return (f"EMA's Production report is {_n(d['days_old'], 'day')} old. Nothing billed or paid after {d['as_of']} is in these figures." if d["as_of"]
            else "The day of EMA's newest Production report is not known, so these figures may be old.")


def _center_open(o: dict, mine: set[str] | None) -> dict:
    """What EMA shows open on the center's bills: of every year, or of the insurers asked about in the year shown alone."""
    def money(r: dict) -> dict:
        return {"dollars": _usd(r["cents"]), "lines": r["lines"]} | {name: _usd(r[k]) for k, name in AGES.items() if r[k]}
    rows = [i for i in o["insurers"] if mine is None or i["payer_id"] in mine]
    by = _first("by_insurer_in_the_year_shown", rows, MOST_INSURERS, lambda i: {"insurer": i["name"], **money(i)} | _kept(
        what_emas_status_says=[{"status": s["words"], "dollars": _usd(s["cents"]), "lines": s["lines"]} for s in i["statuses"]] or None), "insurers") if rows else {}
    if mine is not None:            # (what is not counted is not told by insurer)
        return by or {"words": f"{NONE_COUNTED_OPEN} for them in the year shown. A void claim, or another bill of a service that is counted once, is not counted."}
    apart = _kept(balances_below_zero={"lines": o["credit_lines"], "dollars": _usd(o["credit_cents"])} if o["credit_lines"] else None,
                  not_counted_on_void_or_repeated_bills={"lines": o["left_lines"], "dollars": _usd(o["left_cents"])} if o["left_lines"] else None)
    if not o["lines"]:
        return {"words": NONE_COUNTED_OPEN + "."} | apart if apart else {"words": "EMA shows nothing open on the center's bills."}
    return money(o) | {"by_year_of_service": [{"year": y["year"], **money(y)} for y in o["years"]]} | by | _kept(
        may_be_paid_by_patients_already=_usd(o["patient_cents"]) or None) | apart | {"why_it_is_open": CENTER_WHY}


def _center_view(conn, names: _Names, ids: list[str] | None, asked: dict) -> dict:
    d, mine, rows = _of_center(conn, asked)
    if not d["center"]:
        return {"words": d["why"]}
    out = {
        "compared_with": "Medicare's fee for a surgery center, or the center's own average charge where that is lower", "year_of_service": d["year"],
        "years_on_file": d["years"], "medicares_fee_is_of": d["place"]}
    out |= _kept(emas_report_made_on=d["as_of"], report_is_old=_center_old(d), words=None if mine else NO_CENTER_NAME,
                 no_comparison=None if d["year"] in d["fee_years"] else
                 f"Medicare's surgery center fees are on file for {' and '.join(d['fee_years'])}. The prices of {d['year']} have no comparison.")
    if mine and not asked["insurer"] and d["year"] in d["fee_years"]:
        out["furthest_from_medicares_fee"] = _center_lead(d)
    if mine:
        out |= _first("insurers", mine, MOST_INSURERS, _center_insurer, "insurers", "allowed_cents")
    if rows:
        out |= _first("codes", rows, MOST_AT_CENTER, lambda r: _center_code(*r), "codes")
    elif asked["code"]:
        out["words"] = f"No insurer named here has paid the center for {asked['code']} in {d['year']}."
    return out | {"open_on_the_centers_bills": _center_open(d["open"], {i["payer_id"] for i in mine} if asked["insurer"] else None)}


ANSWER = {"list": _list_view, "plan": _plan_view, "code": _code_view, "changes": _changes_view, "who": _who_view, "payments": _payments_view,
          "prices": _prices_view, "contracts": _contracts_view, "moves": _moves_view, "signs": _signs_view, "center": _center_view}


@contextmanager
def _map(asked: dict, view: str) -> Iterator[tuple]:
    """One map behind a whole answer, as the page's own address reads it: the store, what the map says of itself, its names and the plans
    the name asked for fits (None: no name was given). There are no names where there is no map to read."""
    if runtime.serverless():            # (the map is on the server's store alone: no copy of it is fetched to find that out)
        yield None, read.head(None), None, None
        return
    conn = _api().db()
    try:
        conn.execute("BEGIN")
        head = read.head(conn)
        names = _Names(conn) if head["ready"] else None
        # (the surgery center's page has EMA's names for the insurers, not the map's plans: _at_center)
        ids = names.matching(asked["insurer"]) if names and asked["insurer"] and view != "center" else None
        if ids == []:
            raise ToolError(names.unknown())
        yield conn, head, names, ids
    finally:
        conn.close()


def tool_insurers(args: dict, ctx: dict) -> dict:
    view, asked = _asked(args)
    with _map(asked, view) as (conn, head, names, ids):
        if not head["ready"]:
            return _head(view, head)
        several = _several(ids, view, asked)
        view = "list" if several else view
        body = ANSWER[view](conn, names, ids, asked)
        if several:         # (each of its plans has prices of its own)
            body["words"] = (f"That name fits {len(ids):,} plans: these are their figures. For prices, ask again with one of them, or with a code or a service "
                             "to have it at each, or with view='prices' for the lowest of theirs. A document's insurers block with view='prices' writes every one.")
        beside, how = names.beside(ids) if ids else None, _how(conn, names, ids, view, asked)
        also = names.also_called(asked["insurer"], ids) if ids else None
    against = body.pop("against", None)
    return _head(view, head) | _kept(compared_with=_compared_with(against) if against else None) | body | _kept(
        other_plans_of_the_same_insurer=beside, also_called_so=also, how_to_read=how)


def _short(d: dict) -> bool:
    """Whether the payments on file are of fewer than 12 months: what they come to is then no year's."""
    return bool(d["months"]) and d["months"]["n"] < 12


def _how(conn, names: _Names, ids: list[str] | None, view: str, asked: dict) -> str:
    """How an answer is read. That no contract is on file is said only where none is, for the plans asked about."""
    if asked["base"][0] == "contract":
        return " ".join(HOW_CONTRACT[view])
    of = contracts.Book(conn, names.rows).of if NO_FEES in HOW[view] else {}
    other = {NO_FEES: ON_CONTRACT} if any(of.get(i) for i in (names.label if ids is None else ids)) else {}
    if _short(im.info(conn)):
        other[A_YEAR] = OF_THESE_MONTHS
    return " ".join(other.get(words, words) for words in HOW[view])


def _head(view: str, head: dict) -> dict:
    """What every answer starts with: the page's sentence where there is no map to read or it is behind, and the months it is of."""
    out = {"view": view, "page": PAGE, "ready": head["ready"]}
    if not head["ready"]:
        return out | {"message": head["message"]}
    from .ask_status import _ago       # (when called: ask_status imports api_chat, whose registration imports this module)
    months = head["months"]
    return out | _kept(
        behind=head["message"], months_of_payments={"from": months["from"], "to": months["to"], "months": months["n"]} if months else None,
        prices_read_in_year=head["price_year"], made_days_ago=_ago(head["built_at"]))


# -------------------------------------------------------------------------------------------------- a document's insurers block
# Every row of a view, under the page's own column heads. A percent is a number (its head says so) and dollars have their sign, so that a
# workbook can sort and add them up. What the page says under a price stands in a column of its own
RESTS = "What it rests on"
AT_FULL_PRICE = "Each figure is what most of that clinician's lines there were allowed for one unit, with the number of lines."
OWN_USE = "For the practice's own use. The paper to hand to an insurer is the meeting sheet."
# the meeting sheet's sentences, the page's own words (IM_READ and imHand)
READ_SO = (f"How it was read: the usual allowed amount for one unit, first procedure of the day, on at least {im.PRICE_LINES} payments each. "
           "Where plans are paid the same prices, their payments are read together.")
PAID_US, OR_PAID_US = "what Medicare paid us", ", or of what Medicare paid us where a row says so"
NOTHING_TO_PRINT = "No price here rests on enough payments to print."
PAGE_WORDS += (AT_FULL_PRICE, READ_SO, PAID_US, OR_PAID_US, NOTHING_TO_PRINT, "too few payments", "no one price", "from the price list it shares",
               "the price list it shares", "no price of the plan to compare with", "the PA and NP price", "the physician price")
CELL = 480          # characters of a cell: api_chat._cell cuts longer ones, and a list of names may not end in the middle of one


def _money(cents: int | None) -> str | None:
    return None if cents is None else f"{'-' if cents < 0 else ''}${abs(cents) / 100:,.2f}"


def _signed(cents: int | None) -> str | None:
    """A difference, with the plus or minus the page draws it with (imSigned): what a price would bring more or less than it does."""
    return f"{'+' if cents and cents > 0 else ''}{_money(cents)}" if cents is not None else None


def _n(n: int, one: str) -> str:
    return f"{n:,} {one}{'' if n == 1 else 's'}"


def _some(names: list[str]) -> str:
    """Names in one cell: as many as it holds, and how many more there are."""
    held = 0
    while held < len(names) and len("; ".join(names[:held + 1])) <= CELL - 20:
        held += 1
    held = max(1, held)
    return "; ".join(names[:held]) + (f"; and {len(names) - held:,} more" if held < len(names) else "")


def _priced(r: dict, year: str | None, its_list: bool = False) -> tuple[str, str]:
    """A price as the page writes it, and what the page says under it. `its_list`: a row of several plans is their price list itself."""
    a, of = r["amounts"], _n(r["price_lines"], "payment")
    if r["price_from"] == "none":
        return "too few payments", of if r["price_lines"] or not r["units"] else "no payment for one unit at full price"
    if not read._told(r):
        if not a:
            return "no one price", f"{_money(r['price_cents'])} on {_at_it(r):,} of {of}"
        first = ", ".join(f"{_money(x['per_cents'])} on {x['lines']:,}{' lines' if not n else ''}" for n, x in enumerate(a["rows"][:3]))
        return "no one price", first + (f", and {_n(a['n'] - 3, 'other amount')}. Half of the lines are between {_money(a['middle_from_cents'])} and "
                                        f"{_money(a['middle_to_cents'])}" if a["n"] > 3 else "")
    off, moved = _off_list(r), r["moved_month"]
    return _money(r["price_cents"]), "; ".join(filter(None, (
        f"{_at_it(r):,} of {of}" + (f" since {_month(moved)}, {_money(r['moved_from_cents'])} before" if moved else ""), "from the price list it shares" if r["price_from"] == "list" and not its_list else None,
        f"{abs(off)}% {'under' if off < 0 else 'over'} the price list it shares" if off else None,
        f"its {r['price_year']} price: too few payments of {year} tell one" if r["price_year"] != year else None,
        FEW_PATIENTS.split(":")[0] if r["few_patients"] else None,
        f"Medicare: {im.MEDICARE_FROM['paid'].lower()}" if r["medicare_from"] == "paid" else None)))


def _fee(r: dict, year: str | None) -> str | None:
    """Medicare's fee beside a price: with its own year where the price is of the year before, since the column's head names this one."""
    return _money(r["medicare_cents"]) and _money(r["medicare_cents"]) + ("" if r["price_year"] in (year, None) else f" in {r['price_year']}")


def _of_it(r: dict, base: tuple[str, int]) -> int | str | None:
    """A price as a percent of what its column's head names. The row's own percent is of the practice's charge where that is lower (the note says so,
    and the gain goes up to it): under "Of Medicare's fee" it read higher than the price is."""
    against, percent = base
    if against == "contract":           # (payment by payment, each held to the charge where that is lower)
        return _share(r["pct"])
    named = r["others_cents"] if against == "others" else im.rounded(r["medicare_cents"] * percent, 100) if r["at_charge"] else None
    return _share(read._share(r["price_cents"], named) if r["at_charge"] else r["pct"])


def _where(r: dict) -> str:
    return im.PLACES[r["place"]] + (f", {im.PARTS[r['part']]}" if r["part"] else "")


def _note(r: dict) -> str | None:
    """A code row's note, with the charge it was compared with where that stands in the place of the comparison price."""
    return r["note"].replace("your own charge", f"your own {_money(r['against_cents'])} charge") if r["at_charge"] else r["note"]


def _its_own(own: dict[str, int] | None) -> str:
    """Beside what a price list's price rests on: the plan's own payments of it."""
    return "; its own payments: " + ", ".join(f"{n:,} in {year}" for year, n in own.items()) if own else ""


class _Heads:
    """The words of the page's column heads that follow the months, the year and the comparison."""

    def __init__(self, head: dict, against: dict | None = None):
        months, self.year = head["months"]["n"] if head["months"] else 12, head["price_year"]
        self.months = _n(months, "month")
        self.term = "A year" if months == 12 else f"In {self.months}"
        self.at = _compared_with(against) if against else ""
        self.rests = RESTS + (f", services of {self.year}" if self.year else "")
        self.of = f"Of {against['words']}, %" if against else ""
        # (the head says which way a figure goes, beside its plus or minus. Short of a contract is no figure of a year, and has no sign on the page)
        self.contract = bool(against) and against["kind"] == "contract"
        self.more = f"Short of {self.at}" if self.contract else f"More {self.term[0].lower()}{self.term[1:]} at {self.at}"

    def of_year(self, more: int) -> str:
        return str(int(self.year) + more) if self.year else "last year" if more < 0 else ""


def _whose(r: dict, h: _Heads, who: str) -> list[str]:
    """Under a table with a gain in it: whose money it would be. A gain alone was read as the insurer's."""
    gain, part = r["gain_cents"], r["insurer_part_cents"]
    return [f"{h.more}: {_money(gain)} in all, about {_money(part)} of it from {who} and {_money(gain - part)} from patients, if it is shared as "
            "these months' payments were."] if gain and gain > 0 else []


def _write_list(conn, head: dict, names: _Names, ids: list[str] | None, asked: dict) -> list[dict]:
    d, plans, whole, quiet, second = _listed(conn, ids, asked)
    h, others, lists = _Heads(head, d["against"]), asked["base"][0] == "others", _lists_change(conn, head["price_year"])

    def since(r: dict) -> str | None:
        words = lists(r["plan_id"], r) if "plan_id" in r else None
        return words and f"Since last year: {words[0].lower()}{words[1:].rstrip('.')}"

    def row(name: str, r: dict) -> list:
        paid = r["no_allowed_cents"] if not r["year_allowed_cents"] else None         # (an insurer that sends no allowed amounts)
        allowed = f"{_money(paid)} paid" if paid else _money(r["year_allowed_cents"])
        return [name, allowed, _share(r["share"]), _share(r["pct"]), *([] if others else [_share(r["others_pct"])]), _pct(r["change"]),
                (_money if h.contract else _signed)(r["gain_cents"]), r["open_n"], _money(r["open_cents"]) if r["open_n"] else None,
                "; ".join(filter(None, (r.get("note"), _thin(r), since(r)))) or None]
    # (the page has the number and the dollars of the short payments in one cell; two can be sorted)
    heads = ["Insurer and plan", f"Allowed, {h.months}", "Of your money, %", h.of, *([] if others else ["Of your other insurers, %"]),
             "Since last year, %", h.more, "Short payments still open", "Worth", "Note"]
    held = sum(p["at_charge_n"] for p in plans)
    who = "the insurer" if len({p["insurer_id"] for p in plans}) == 1 else "the insurers"
    after = ([ITS_DAYS] if h.contract else []) + _whose(read._total(plans, "gain_cents", "insurer_part_cents"), h, who) + list(filter(None, (
        f"{OWN_CHARGE} That holds {_n(held, 'price')} here." if held else None,
        " ".join(filter(None, (f"{_n(len(quiet), 'plan')} paid nothing in these months." if quiet else None,
                               f"{_n(len(second), 'plan')} paid as a second insurer only." if second else None))))))
    shown = [f"{im.SHOW[d['show']]}."] if ids is None else []
    out = [{"heading": "By plan", "against": h.at, "above": shown, "heads": heads, "rows": [row(names.label[p["plan_id"]], p) for p in plans],
            "words": None if plans else NONE_PAID, "after": after, "read_on": OF_ITS_DAYS if h.contract else None}]
    if any(len(i["plans"]) > 1 for i in whole):         # (else an insurer's row is its only plan's again)
        out.insert(0, {"heading": "By insurer", "against": h.at, "above": shown, "heads": heads, "rows": [row(i["name"], i) for i in whole]})
    return out


HELD_HEADS = ["Your contract", "Payments checked", "Under it"]
DRUGS_CHECKED = "Where your contract has a fee for one, its payments are checked too: they are in the percent and in what was short"
PAGE_WORDS += (DRUGS_CHECKED,)


def _held_cells(r: dict) -> list:
    """A row's cells under HELD_HEADS, and what its payments were short of the contract."""
    return [_money(r["contract_cents"]), r["contract_lines"] or None, r["contract_under_n"] if r["contract_lines"] else None, _money(r["gain_cents"])]


def _held_note(r: dict) -> str | None:
    """The note of a row with those cells: also that the fee in it is in force no more, and which fee its payments were held to where that is another."""
    return "; ".join(filter(None, (
        _note(r), f"Your contract's fee was in force until {r['contract_until']}" if r["contract_until"] else None,
        f"The payments checked: the fee then was {_money(r['contract_held_cents'])}" if r["contract_held_cents"] is not None else None))) or None


def _write_plan(conn, head: dict, names: _Names, ids: list[str], asked: dict) -> list[dict]:
    wanted, what, several = _wanted(asked), _what(asked), len(ids) > 1
    having = _paid_for(conn, ids, asked) if several else ids
    answers = [read.plan_answer(conn, plan_id, *asked["base"]) for plan_id in having]
    if not answers:
        return [{"heading": what, "heads": ["Plan", "Code", "Price now"], "rows": [], "words": _nothing(conn, names, ids, what)}]
    h, own = _Heads(head, answers[0]["against"]), _own_payments(conn)

    def rows(key: str, cells: Callable[[str, dict], list]) -> list[list]:
        return [[*([names.label[d["plan"]["plan_id"]]] if several else []), r["code"], r["family"], _where(r), im.CLINICIANS[r["clinician"]],
                 r["units"], *cells(d["plan"]["plan_id"], r)] for d in answers for r in d[key] if wanted(r["code"])]

    def compared(plan_id: str, r: dict) -> list:
        price, rests = _priced(r, h.year)
        return [price, rests + _its_own(own(plan_id, r)), _fee(r, h.year), _of_it(r, asked["base"]), *(_held_cells(r) if h.contract else [
            _money(r["others_cents"]), _pct(r["change"]), _signed(r["gain_cents"])]), (_held_note if h.contract else _note)(r)]

    # (a contract can have a fee for a drug too: then its payments are in the plan's percent and in what was short, and the table has to say so)
    checked = h.contract and any(r["contract_cents"] is not None for d in answers for r in d["apart"] if wanted(r["code"]))

    def apart(plan_id: str, r: dict) -> list:
        price, rests = _priced(r, h.year)
        return [_money(r["allowed_cents"]), price, rests + _its_own(own(plan_id, r)), _fee(r, h.year), *(
            [_of_it(r, asked["base"]), *_held_cells(r), _held_note(r)] if checked else [])]
    first = [*(["Plan"] if several else []), "Code", "Service", "Where", "Clinician", "Units"]
    title = what if several else names.label[ids[0]]
    main, kept = rows("rows", compared), rows("apart", apart)
    out = []
    if main or not kept:
        # (the gain is of the whole plan: under one code's or one service's rows it would be read as theirs)
        out.append({"heading": title, "against": h.at, "rows": main, "words": None if main else _nothing(conn, names, ids, what),
                    "after": [] if what or several else _whose(answers[0]["plan"], h, "the insurer"),
                    "read_on": OF_ITS_DAYS if h.contract else None,
                    "heads": [*first, "Price now", h.rests, f"Medicare {h.of_year(0)}", h.of, *(HELD_HEADS if h.contract else [
                        "Other insurers", f"Since {h.of_year(-1)}, %"]), h.more, "Note"]})
        if h.contract:
            out[-1]["after"] += [ITS_DAYS] if any(d["contracts"] for d in answers) else [NO_CONTRACT_HERE]
    if kept:
        out.append({"heading": f"Drugs, skin substitutes and radiation: {title}", "against": h.at, "rows": kept,
                    "heads": [*first, f"Allowed, {h.months}", "Price now", h.rests, f"Medicare {h.of_year(0)}", *(
                        [h.of, *HELD_HEADS, h.more, "Note"] if checked else [])], "after": [f"{DRUGS_CHECKED}."] if checked else []})
    return out


def _write_code(conn, head: dict, names: _Names, ids: list[str] | None, asked: dict) -> list[dict]:
    d, rows = _at_code(conn, ids, asked)
    h, fees = _Heads(head, d["against"]), ", ".join(f"{_money(m['cents'])} in {m['state']}" for m in d["medicare"])
    unread = list(_unread(conn, ids))

    def row(r: dict) -> list:
        price, rests = _priced(r, h.year, its_list=len(r["plans"]) > 1)
        return [_some([names.label[p["plan_id"]] for p in r["plans"]]), price, rests, _share(r["pct"]), r["units"], _money(r["last_cents"])]
    return [{"heading": f"{d['code']} at every insurer" if ids is None else d["code"], "against": h.at, "rows": [row(r) for r in rows],
             "above": [f"{d['family']}. {_way(d)}." + (f" Medicare's published fee in {h.year}: {fees}." if fees else "")],
             "heads": ["Insurer and plan", "Price now", h.rests, "Of Medicare's fee, %", f"Units, {h.months}", "A year ago"],
             "words": None if rows else _nothing(conn, names, ids, d["code"] + " billed this way") if ids
             else _no_payment(d["code"] + " billed this way"),
             "unknown": [f"No price is known of {names.named(unread)}: their remittances give no allowed amount."] if unread and rows else []}]


def _write_changes(conn, head: dict, names: _Names, ids: list[str] | None, asked: dict) -> list[dict]:
    m, both, moved = _moved(conn, names, ids, asked)
    h, own = _Heads(head), _own_payments(conn)
    compared, unknown = _known_of(m, names, ids, asked, both)
    same, alone = (unknown or {}).get("one_amount_all_year"), compared.get("no_year_before")
    named = "; ".join(compared.get("insurers") or compared.get("names") or [])

    def row(c: dict) -> list:
        return [names.label[c["plan_id"]], c["code"], read._family(c["code"]), _where(c), im.CLINICIANS[c["clinician"]], _money(c["last_cents"]),
                _money(c["price_cents"]), _pct(read._change(c["price_cents"], c["last_cents"])),
                _pct(read._change(c["medicare_cents"], c["medicare_last_cents"])), _money(c["year_allowed_cents"]),
                _priced(c | {"amounts": None}, h.year)[1] + _its_own(own(c["plan_id"], c))]
    years = _two_years(h.year)
    return [{"heading": "Prices that changed", "rows": [row(c) for c in moved], "words": None if moved else _none_moved(both, _of_these(ids, asked)),
             "above": ([f"{years[0].upper()}{years[1:]}."] if years else [])
             + ([f"{len(both):,} of {_n(compared['of_prices'], 'price')} can be compared with last year's. {TWO_YEARS}"] if moved else []),
             "unknown": ([f"Of {named}, {_n(alone['prices'], 'more price')} had no year before to compare with: {', '.join(alone['codes'])}."]
                         if alone else [])
             + ([f"Nothing is known of {'; '.join(unknown['names'])}: none of their prices can be compared with last year's."
                 + (f" {same['prices']:,} of their {_n(same['of_prices'], 'price')} {'was' if same['prices'] == 1 else 'were'} one amount on "
                    f"every payment for services of {h.year}." if same else "")] if unknown else []),
             "heads": ["Insurer and plan", "Code", "Service", "Where", "Clinician", f"Price {h.of_year(-1)}", "Price now", "Change, %",
                       "Medicare's fee, %", f"Allowed, {h.months}", h.rests]}]


def _of_plan(conn, names: _Names, ids: list[str], asked: dict, what: str) -> tuple[tuple | None, dict, dict | None]:
    """The one plan and code of `who` and `payments`: how it is billed, what its table starts with, and the page's answer."""
    one = _one_plan(conn, names, ids, asked)
    if not one:
        return None, {"heading": asked["code"], "heads": ["Clinician", "Office"], "rows": [],
                      "words": _nothing(conn, names, ids, asked["code"])}, None
    d = read.who_answer(conn, one[0], asked["code"], *one[1:], asked["year"])
    prices = ", ".join(f"{im.CLINICIANS[k]} {_money(cents)}" for k, cents in d["prices"].items() if cents is not None)
    return one, {"heading": f"{d['code']} at {names.label[one[0]]}, {d['year']}", "months": False,
                 "above": [f"{d['family']}. {_where(d)}. {what} {d['year']}." + (f" The plan's price that year: {prices}." if prices else "")],
                 "words": None if d["rows"] else f"No payment at full price is on file for {d['year']}."}, d


def _write_who(conn, head: dict, names: _Names, ids: list[str], asked: dict) -> list[dict]:
    one, table, d = _of_plan(conn, names, ids, asked, "Service days of")
    if not one:
        return [table]
    prices = d["prices"]

    def against(clinician: str | None, c: dict) -> str | None:
        """A clinician's figure at one office against the plan's own price, in the page's words; against the price before it moved, where all of
        their payments there are from before."""
        own, per = prices.get(clinician) if clinician and prices.get(clinician) is not None else prices["any"], c["per_cents"]
        half = f": {ABOUT_HALF}" if _about_half(c) else ""
        if c["until"]:
            own, then = c["price_cents"], f"the price before {_month(c['until'])}"
            return then if per == own else f"{_money(abs(own - per))} {'under' if per < own else 'over'} {then}{half}"
        if not clinician and prices["any"] is None:         # (nothing tells which of the two prices it is held to)
            return "the physician price" if per == prices["physician"] else "the PA and NP price" if per == prices["pa_np"] else None
        if own is None:
            return "no price of the plan to compare with"
        if per == own:
            return "the PA and NP price" if own == prices["pa_np"] else "the same"
        return f"{_money(abs(own - per))} {'under' if per < own else 'over'}" + (", an item is open" if c["finding_id"] else "") + half
    amounts = ". ".join(f"{_money(a['per_cents'])} on {_n(a['lines'], 'line')}, {read.span(a)}" for a in d["amounts"])
    return [table | {"heads": ["Clinician", "Type", "Office", "Allowed for one unit", "Lines", "Of lines", "Against the plan's price"],
                     "rows": [[r["name"], im.CLINICIANS.get(r["clinician"]), office or NO_OFFICE, _money(c["per_cents"]), c["lines"], c["all_lines"],
                               against(r["clinician"], c)] for r in d["rows"] for office, c in zip(d["offices"], r["cells"]) if c],
                     "after": [AT_FULL_PRICE] + ([f"Its price moved in {_month(d['moved_month'])}: payments since are held to the price since."]
                                                 if d["moved_month"] else []) + ([f"Amounts allowed: {amounts}."] if amounts else [])}]


def _write_payments(conn, head: dict, names: _Names, ids: list[str], asked: dict) -> list[dict]:
    one, table, d = _of_plan(conn, names, ids, asked, "The payments its price is read on, service days of")
    if not one:
        return [table]
    rows, page, lines = [], 0, None
    while lines is None or page < lines["pages"] and len(rows) < MAX_ROWS:
        page += 1
        lines = read.lines_answer(conn, one[0], asked["code"], *one[1:], asked["clinician"], d["year"], page=page)
        rows += [[r["service_date"], r["payment_date"], r["clinician"] or None, r["office"] or NO_OFFICE, r["units"], *map(_money, (
            r["charge_cents"], r["allowed_cents"], r["paid_cents"], r["patient_cents"]))] for r in lines["rows"]]
    n = lines["archived"]
    return [table | {"heads": ["Service day", "Paid on", "Clinician", "Office", "Units", "Charge", "Allowed", "Paid", "Patient"], "rows": rows,
                     "of": lines["lines"] - n,
                     "after": [f"{n:,} of them {'is' if n == 1 else 'are'} in the archive: counted here, not listed."] if n else []}]


def _write_sheet(conn, head: dict, names: _Names, ids: list[str], asked: dict) -> list[dict]:
    """The half of the meeting sheet that is made to be handed over, as the page prints it: `own`, the other half, is not even read."""
    insurers = {p["insurer_id"] for p in names.rows if p["plan_id"] in ids}
    if len(ids) > 1 and (len(insurers) > 1 or len(ids) < sum(p["insurer_id"] in insurers for p in names.rows)):
        raise ToolError(f"That name fits {len(ids):,} plans: {names.named(ids)}. A meeting sheet is of one plan, or of one insurer by its own "
                        "name. Ask again with one of them.")
    if len(ids) == 1 and (p := names.called_so_here(asked["insurer"], ids[0])):        # (a paper by an insurer's name is handed to that insurer)
        raise ToolError(f"That is your own name for a plan of {p['insurer']}'s: {p['label']}. Its sheet has the prices {p['insurer']} pays. Ask again with that "
                        "whole name.")
    d = read.sheet_answer(conn, plan=ids[0]) if len(ids) == 1 else read.sheet_answer(conn, insurer=insurers.pop())
    h, months, parts = _Heads(head), head["months"], d["parts"]

    def plain(name: str) -> str:
        """A name without its number (#...): that can be an employer's group, and a price list's name is the software's own word."""
        return re.sub(r"\s*#\S*", "", name)

    def day(words: str, form: str = "%B %Y") -> str:
        return f"{date.fromisoformat(words):{form}}".replace(" 0", " ")

    def at(r: dict, cents: int | None, more: int = 0) -> str | None:
        """A figure, with its own year where the row's price was last read the year before."""
        return _money(cents) and _money(cents) + (f" in {int(r['price_year']) + more}" if r["price_year"] != h.year else "")

    def row(r: dict) -> list:
        return [r["code"], r["family"] + (f" ({plain(r['plan'])} only)" if r["plan"] else ""), _where(r), im.CLINICIANS[r["clinician"]], r["units"],
                at(r, r["price_cents"]), (at(r, r["medicare_cents"]) or "") + (f", {PAID_US}" if r["medicare_from"] == "paid" else "") or None,
                _share(r["pct"]), at(r, r["medicare_next_cents"], 1), at(r, r["last_cents"], -1), _pct(r["change"])]
    of = f", paid {day(months['from'] + '-01')} to {day(months['to'] + '-01')}" if months else ""
    title, out = f"What {plain(d['title'])} pays us", []
    top = [", ".join(filter(None, (d["practice"], day(d["printed"], "%B %d, %Y")))),
           f"From {d['insurer']}'s own remittances{of}." + (f" Patients seen: {d['patients']:,}." if d["patients"] is not None else "")]
    for n, part in enumerate(parts):
        plans, hand = list(dict.fromkeys(map(plain, part["plans"]))), part["hand"]
        which = [] if len(parts) == 1 and len(plans) == 1 else [
            ("Plans: " if len(parts) == 1 else f"Price list {n + 1} of {len(parts)}: ") + ", ".join(plans) + "."]
        pct = "" if hand["pct"] is None else (f" The prices now are {_share(hand['pct'])}% of Medicare's fee for the same services"
                                              + (OR_PAID_US if any(r["medicare_from"] == "paid" for r in hand["rows"]) else "") + ".")
        out.append({"heading": title if not n else f"Price list {n + 1} of {len(parts)}", "months": False, "above": (top if not n else []) + which,
                    "heads": ["Code", "Service", "Where", "Clinician", f"Units, {h.months}", "Price now", f"Medicare {h.of_year(0)}",
                              "Of Medicare, %", f"Medicare {h.of_year(1)}", f"Price in {h.of_year(-1)}", "Change, %"],
                    "rows": [row(r) for r in hand["rows"]],
                    "after": [f"The services listed: {_money(hand['allowed_cents'])} allowed.{pct}"] + ([READ_SO] if n == len(parts) - 1 else [])})
    return out


def _write_prices(conn, head: dict, names: _Names, ids: list[str] | None, asked: dict) -> list[dict]:
    """Every price of every plan as one table, the plan with the most money first: what a workbook is asked for. tests/test_ask_insurers.py holds
    its rows to the plans' own. Above it, what its prices are read on: under a line on months of payments alone, a price of last year's services
    was told as one of these months."""
    m, base, show, plans, cells = _all_prices(conn, names, ids, asked)
    h, own, wanted = _Heads(head, read._against(m, base)), _own_payments(conn), _wanted(asked)
    if h.contract:
        m.book.work([p["plan_id"] for p in plans])

    def row(c: dict) -> list:
        r = m.code_row(c, base)
        price, rests = _priced(r, h.year)
        return [m.plans[c["plan_id"]]["insurer"], names.label[c["plan_id"]], r["code"], r["family"], _where(r), im.CLINICIANS[r["clinician"]],
                r["units"], _money(r["allowed_cents"]), price, rests + _its_own(own(c["plan_id"], c)), _fee(r, h.year), _of_it(r, asked["base"]),
                *(_held_cells(r) if h.contract else [_money(r["others_cents"]), _pct(r["change"]), _signed(r["gain_cents"])]),
                (_held_note if h.contract else _note)(r)]
    given = [c for c in cells if c["price_from"] != "none" or h.contract and m.book.row(c)]
    rows, older = [row(c) for c in given], sum(c["price_year"] != h.year for c in given)
    read_on = (f"Units and dollars are of those payments; a price is read on services of {h.year}." + (
        f" {_n(older, 'row')} {'shows' if older == 1 else 'show'} the price of {h.of_year(-1)}, and {'its' if older == 1 else 'their'} own column says so."
        if older else "")) if rows and h.year else None
    if h.contract:
        read_on = " ".join(filter(None, (OF_ITS_DAYS, read_on)))
    return [{"heading": "Every price, plan by plan", "against": h.at, "rows": rows, "read_on": read_on, "above": [f"{im.SHOW[show]}."],
             "words": None if rows else "No price that was asked for is in these figures.",
             "heads": ["Insurer", "Plan", "Code", "Service", "Where", "Clinician", f"Units, {h.months}", f"Allowed, {h.months}", "Price now", h.rests,
                       f"Medicare {h.of_year(0)}", h.of, *(HELD_HEADS if h.contract else ["Other insurers", f"Since {h.of_year(-1)}, %"]), h.more, "Note"]},
            *_left_out(m, names, plans, wanted, h, codes=bool(asked["service"]), everyone=ids is None and show == "all")]


TOO_FEW, SECOND = "Too few payments at full price to tell one", "Paid as a second insurer: what is left after another's payment is no price"
UNNAMED, NOT_ONE = "No clinician is named on the payment, so nobody can say which price it is held to", f"Paid only {NOT_ONE_UNIT}"


def _why_none(c: dict) -> str:
    """Why a code row has no price. One reason for all of them said that 99213 had too few payments at a plan whose 99213 stood priced above."""
    return UNNAMED if c["clinician"] == "unnamed" else TOO_FEW if c["price_lines"] else NOT_ONE


def _left_out(m: read._Map, names: _Names, plans: list[dict], wanted: Callable[[str], bool], h: _Heads, codes: bool, everyone: bool) -> list[dict]:
    """The table under all prices: what is not in it, a row a plan and reason. A workbook of "every price" was silent on what it lacks. Of the codes
    of one service alone (`codes`) only why a code has no price can be told: the map keeps the other payments by plan, not by code."""
    rows, why = [], defaultdict(list)

    def add(reason: str, insurer: str, plan: str | None, paid: list[dict]) -> None:
        lines, allowed, cents = (sum(r[k] for r in paid) for k in ("year_lines", "year_allowed_cents", "year_paid_cents"))
        some = list(dict.fromkeys(r["code"] for r in paid if "code" in r))
        why[reason].append(len(some))
        rows.append([insurer, plan, reason, _some(some) or None, lines, _money(allowed) if allowed else None, _money(cents)])
    for p in plans:
        who, uses = (p["insurer"], names.label[p["plan_id"]]), m.uses[p["plan_id"]]
        none = [c for c in m.cells[p["plan_id"]] if c["price_from"] == "none" and wanted(c["code"])]
        for reason in (TOO_FEW, NOT_ONE, UNNAMED):
            if of := [c for c in none if _why_none(c) == reason]:
                add(reason, *who, of)
        for use, reason in () if codes else (("no_allowed", im.NOTES["no_allowed"]), ("second", SECOND)):
            if uses.get(use) and uses[use]["year_paid_cents"]:
                add(reason, *who, [uses[use]])
    said = [f"{reason}: {_n(len(of), 'plan')}{', ' + _n(sum(of), 'code') if sum(of) else ''}." for reason, of in why.items()]
    small = [m.uses[im.NO_PLAN][use] for use in im.YEAR_USES if use in m.uses[im.NO_PLAN]]
    if everyone and not codes and sum(u["year_lines"] for u in small):
        add(f"Fewer than {im.MIN_PATIENTS} patients each, so not named", im.TOO_SMALL, None, small)
        said.append(f"{im.TOO_SMALL}: one row for all of them.")
    return [{"heading": "Not in the prices, and why", "rows": rows, "words": " ".join(said),
             "above": ["Payments of these months with no row among the prices. What was taken back or answered again is in neither."],
             "heads": ["Insurer", "Plan", "Why", "Codes", f"Payments, {h.months}", f"Allowed, {h.months}", f"Paid, {h.months}"]}] if rows else []


def _write_contracts(conn, head: dict, names: _Names, ids: list[str] | None, asked: dict) -> list[dict]:
    """The contracts asked for with their check, what each pays code by code, and the plans that have none in use."""
    d, mine = _contracts_of(conn, names, ids)
    code, today = asked["code"], runtime.practice_today()

    def row(c: dict) -> list:
        k = c["check"]
        return [c["name"], c["insurer"], _contract_for(c), _contract_prices(c), c["starts"], c["ends"], CONTRACT_STATES[c["contract_state"]].format(**c).split(":")[0],
                *([k["lines"], k["from"], k["to"], k["at_n"], k["under_n"], _money(k["short_cents"]), k["over_n"], _money(k["over_cents"])] if k else [None] * 8),
                "; ".join(filter(None, (FITS_NONE if not c["plans_n"] else None if k or _elsewhere(c) or c["contract_state"] == "ahead" else NOT_CHECKED.partition(":")[0],
                                        DOUBT.rstrip(".") if k and 2 * k["at_n"] < k["lines"] else None, _halves(k).rstrip(".") if k else None,
                                        _elsewhere(c).rstrip("."),
                                        f"It has no fee for {_n(k['without_codes'], 'code')} paid in those days ({_money(k['without_cents'])} allowed), "
                                        f"so this contract says nothing of {'it' if k['without_codes'] == 1 else 'them'}" if k and k["without_codes"] else None))) or None]
    none = f"{NONE_ON_FILE}. {WITH_ONE}" if not d["contracts"] else "No contract of yours is on file for the plans that name fits."
    out = [{"heading": "Your contracts", "months": False, "above": [f"As of {today}. A draft is compared with nothing."] if mine else [],
            "heads": ["Contract", "Insurer", "For", "Prices", "First day", "Last day", "State", "Payments checked", "Services from", "Services to", "As agreed",
                      "Under it", "Short", "Over it", "Over by", "Note"],
            "rows": [row(c) for c in mine], "words": None if mine else none, "after": [CHECKED_SO, f"{ITS_DAYS} {NOT_OFFSET}"] if mine else []}]
    for c in mine:
        rows, _page = _contract_rows(conn, c, ids, code)
        pays = _agreed(conn, c, code) if code else {}
        said = pays.get("it_pays") or pays.get("words") or "; ".join(f"{f['billed_as']}: ${f['dollars']:,.2f}" for f in pays.get("its_fees", ()))
        if rows or said:
            out.append({"heading": f"{c['name']}{f', {code}' if code else ', code by code'}", "months": False,
                        "above": [f"What it pays for {code}: {said.rstrip('.')}."] if said and code else [],
                        "heads": ["Code", "Service", "Where", "Clinician", "It pays", "Allowed most often", "Payments checked", "As agreed", "Under it", "Short",
                                  "Over it", "Over by", "Plans"],
                        "rows": [[r["code"], r["family"], _where(r), im.CLINICIANS[r["clinician"]], _money(r["fee_cents"]), _money(r["usual_cents"]), r["lines"],
                                  r["at_n"], r["under_n"], _money(r["short_cents"]), r["over_n"], _money(r["over_cents"]),
                                  _some([names.label[p["plan_id"]] for p in r["plans"]])] for r in rows],
                        "words": None if rows else f"No payment of this code is checked against it. {_elsewhere(c)}" if _elsewhere(c) else
                        "No payment of this code can be checked against it yet."})
    without = _uncovered(names, ids, d["contracts"])
    why = {"none": "No contract on file", "ended": "Its contract has ended", "not_yet": "Its contract is a draft or starts later"}
    bare = [[p["insurer"], names.label[p["plan_id"]], _money(names.allowed[p["plan_id"]]), why[k]] for k in why for p in without[k]]
    if bare and mine:
        out.append({"heading": "Plans with no contract in use", "heads": ["Insurer", "Plan", "Allowed", "Why"], "rows": bare,
                    "after": [f"The government sets the prices of {_n(len(without['government']), 'other plan')}: no contract is needed there."]
                    if without["government"] else []})
    return out


def _write_moves(conn, head: dict, names: _Names, ids: list[str] | None, asked: dict) -> list[dict]:
    d, of = _moves_of(conn, ids, asked)
    term, services = _Heads(head).term, "these months' services come to" if _short(d) else "one year of these services comes to"
    what = {"down": "Cut", "up": "Raised", "medicare": "As Medicare's fee did", "apart": "Drug, skin substitute or radiation"}
    rows = [[what[kind], r["insurer"], _some([names.label[i] for i in r["on"]]), r["code"], r["family"], _where(r), im.CLINICIANS[r["clinician"]], r["month"],
             _money(r["before_cents"]), _money(r["now_cents"]), _pct(r["change"]), _pct(r["medicare_change"]), r["lines_before"], r["lines_now"],
             _signed(r["year_cents"]), "; ".join(filter(None, (
                 _move_doubt(r), FEW_PATIENTS.split(":")[0] if r["few_patients"] else None,
                 f"The same at {names.named(r['alike'], SEVERAL)}, not counted here" if r["alike"] else None))) or None]
            for kind in MOVES for r in of[kind]]
    after = [NOT_WHY, *(words for kind, words in ABOUT_MOVES.items() if of[kind]), MOVED_SO.replace("month is", "The month is"), WHOSE_MOVE_THERE,
             f"{term}: what {services} at the price since, less what they were at the one before. Below zero it costs you."]
    out = [{"heading": "Prices that moved", "rows": rows, "words": _moves_words(d, bool(rows), _of_these(ids, asked)), "after": after if rows else [],
            "heads": ["What", "Insurer", "Plans", "Code", "Service", "Where", "Clinician", "Since", "Price before", "Price since", "Change, %",
                      "Medicare's fee, %", "Payments before", "Payments since", term, "Note"]}]
    fresh = _new_plans(d, ids, asked)
    if fresh:
        out.append({"heading": "New plans", "heads": ["Insurer", "Plan", "First payment", "Patients", "Allowed", "Its patients before"], "words": NEW_IS,
                    "rows": [[n["insurer"], names.label[n["plan_id"]], n["first_month"], n["patients"], AFTER if _after(d, n) else _money(n["allowed_cents"]), _was(names, n)]
                             for n in fresh]})
    return out


def _write_signs(conn, head: dict, names: _Names, ids: list[str] | None, asked: dict) -> list[dict]:
    d, mine = _signs_of(conn, ids)
    said = lambda s: "; ".join(f"{x['words']} ({x['code']}, {_n(x['lines'], 'service')})" for x in s["says"])        # noqa: E731

    def row(s: dict) -> list:
        share = s["share"]
        what = [f"Patients paid 40% or more on {s['lines']:,} of {_n(share['services'], 'service')}", *[None] * 7] if share else [
            said(s), s["lines"], _money(s["charge_cents"]), s["answered"], s["elsewhere"], s["unpaid"], _money(s["unpaid_cents"]), _worth(s)]
        return [s["state_words"], names.label[s["plan_id"]], s["name"], im.CLINICIANS.get(s["clinician"]), *what, s["since_n"], s["first_month"], s["last_month"],
                " ".join(s["ask"])]
    out = [{"heading": "Clinicians not set up", "months": False, "rows": [row(s) for s in mine], "words": _signs_words(d, bool(mine), ids is not None),
            "above": [SIGNS_ARE] if mine else [], "after": [ONLY_THE_PLAN] if mine else [],
            "heads": ["State", "Plan", "Clinician", "Type", "What the plan said", "Services refused", "Charged", "Put right later",
                      "Paid by another insurer", "Still unpaid", "Unpaid, charged", "Worth", "Services paid in full since", "First answered so in", "Last answered so in", "Ask on the call"]}]
    if d["left"] and ids is None:
        out.append({"heading": "Left out, and why", "months": False, "heads": ["Why", "Services", "Charged"],
                    "rows": [[r["words"], r["lines"], _money(r["charge_cents"])] for r in d["left"]]})
    return out


def _write_center(conn, head: dict, names: _Names, ids: list[str] | None, asked: dict) -> list[dict]:
    """The surgery center's page: its insurers, its codes, and what EMA shows open on its bills."""
    d, mine, codes_of = _of_center(conn, asked)
    if not d["center"]:
        return [{"heading": "Surgery center", "months": False, "heads": ["Insurer"], "rows": [], "words": d["why"]}]
    year, o = d["year"], d["open"]
    above = [f"Services of {year}. {CENTER_FROM}" + (f" The newest one was made on {d['as_of']}." if d["as_of"] else ""), *filter(None, [_center_old(d)])]
    out = [{"heading": f"Surgery center: insurers, {year}", "months": False, "above": above, "words": None if mine else NO_CENTER_NAME,
            "rows": [[i["name"], i["patients"], i["operations"], _money(i["allowed_cents"]), _share(i["pct"]), _signed(i["below_cents"]), _signed(i["above_cents"]),
                      _pct(i["next_change"]), i["note"]] for i in mine],
            "heads": ["Insurer", "Patients", "Operations", "Allowed", "Of Medicare's fee, %", "More at Medicare's fee, where it pays less",
                      "Less there, where it pays more",
                      f"Medicare's fee in {int(year) + 1}, %", "Note"],
            "after": [f"Medicare's fee is the one for a surgery center in {d['place']}, or the center's own average charge where that is lower. {CENTER_BRINGS} "
                      f"Below zero it would bring less. {CENTER_CONTRACT}"]
            if mine else []}]

    def price(c: dict) -> tuple[str | None, str]:
        a = c["amounts"]
        if c["price_cents"] is not None:
            return _money(c["price_cents"]), f"on {_n(c['price_lines'], 'line')}"
        return "no one price" if a else None, "; ".join(f"{_money(x['per_cents'])} on {x['lines']:,}" for x in a["rows"]) if a else insurer_center.PRICE_FROM[c["price_from"]]
    if codes_of:
        out.append({"heading": f"Surgery center: codes, {year}", "months": False, "heads": [
            "Insurer", "Code", "Service", "Units", "Allowed", "Allowed for one unit", "Read on", f"Medicare {year}", "Of Medicare's fee, %",
            "More the year would bring at Medicare's fee", f"Medicare {int(year) + 1}", "Note"],
            "rows": [[i["name"], c["code"] or "No code", c["family"], c["units"], _money(c["allowed_cents"]), *price(c), _money(c["fee_cents"]) or c["no_fee"] or None,
                      _share(c["pct"]), _signed(c["gain_cents"]), _money(c["next_cents"]),
                      "; ".join(filter(None, (c["note"], f"compared with your own charge, {_money(c['against_cents'])}" if c["at_charge"] else None))) or None]
                     for i, c in codes_of]})
    theirs = {i["payer_id"] for i in mine} if asked["insurer"] else None
    rows = [[year, i["name"], s["words"], *(_money(s[k]) for k in ("cents", *AGES)), s["lines"]] for i in o["insurers"] if theirs is None or i["payer_id"] in theirs
            for s in i["statuses"] or [i | {"words": None}]]
    older = [] if theirs is not None else [[y["year"], "Every insurer", None, *(_money(y[k]) for k in ("cents", *AGES)), y["lines"]] for y in o["years"] if y["year"] != year]
    if rows or older:
        out.append({"heading": "What is open on the center's bills" + (f": {_money(o['cents'])}" if theirs is None else f", {year}"), "months": False,
                    "above": [CENTER_WHY], "rows": rows + older,
                    "heads": ["Services of", "Insurer", "What EMA's status says", "Open", "Up to 90 days old", "Up to a year", "Older", "Lines"]})
    return out


WRITE = {"list": _write_list, "plan": _write_plan, "code": _write_code, "changes": _write_changes, "who": _write_who,
         "payments": _write_payments, "sheet": _write_sheet, "prices": _write_prices, "contracts": _write_contracts, "moves": _write_moves,
         "signs": _write_signs, "center": _write_center}


def written(args: Any, room: int = MAX_ROWS) -> tuple[list[dict], dict]:
    """A document's `insurers` block as the blocks a maker takes (a heading, a line on what it is of, every row as a table), and what the
    model is told of it: the view, the tables by name with their columns and how many rows each has, never a row (a note of its own said
    of a table it had not seen that "each row shows the months"). `room`: the rows a table of the format holds, for the one view that is all
    prices at once; the others keep a table's usual MAX_ROWS."""
    if not isinstance(args, dict):
        raise ToolError("An insurers block takes the insurers tool's inputs, such as view and insurer.")
    _takes(args, PROPS, "An insurers block")
    view, asked = _asked(args, TAKES | MADE)
    with _map(asked, view) as (conn, head, names, ids):
        if not head["ready"]:
            raise ToolError(head["message"])
        view = "prices" if _several(ids, view, asked) else view         # (an insurer's name: every price of its plans, not one plan's page)
        tables, also = WRITE[view](conn, head, names, ids, asked), names.also_called(asked["insurer"], ids) if ids else None
    if not tables:
        raise ToolError(NOTHING_TO_PRINT)
    months, blocks, told = head["months"], [], []
    # (the table of all prices leaves room in the file for the one under it, which says what it lacks)
    under = tables[1:] if view == "prices" else []
    room, cells = room - sum(len(t["rows"]) for t in under), DOC_CELLS - sum(len(t["rows"]) * len(t["heads"]) for t in under)
    of = f"Payments of {read.span(months)}{'' if months['n'] == 12 else ' (' + _n(months['n'], 'month') + ')'}" if months else ""
    for n, t in enumerate(tables):
        most = max(1, min(room, cells // len(t["heads"]))) if view == "prices" and not n else MAX_ROWS
        rows, all_rows = t["rows"][:most], max(t.get("of", 0), len(t["rows"]))
        line = f"{of}{', compared with ' + t['against'] if t.get('against') else ''}." if of and t.get("months", True) else ""
        left = f"The first {len(rows):,} of {all_rows:,} rows." if len(rows) < all_rows else ""
        # the sheet is handed over as it is: a line on our own feeds, or on whose use this is for, has no place on it
        ours = [] if view == "sheet" or n else [OWN_USE, head["message"], also]
        blocks += [{"heading": t["heading"]}] + [{"paragraph": p} for p in (line, t.get("read_on"), *t.get("above", ()), t.get("words"), left, *ours) if p]
        blocks += [{"table": {"columns": t["heads"], "rows": rows}}] + [{"paragraph": p} for p in (*t.get("after", ()), *t.get("unknown", ()))]
        told.append({"table": t["heading"], "rows": len(rows)} | _kept(
            rows_left_out=all_rows - len(rows) or None, columns=t["heads"] if rows else None, read_on=t.get("read_on"), words=t.get("words"),
            not_known=" ".join(t.get("unknown", ())) or None))
    return blocks, {"view": view, "tables": told} | _kept(behind=head["message"], also_called_so=also)


RUN = {"insurers": tool_insurers}
