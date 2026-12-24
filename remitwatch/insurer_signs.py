"""The signs that a clinician is not set up with a plan: a part of the insurer map (insurer_map.BESIDE).

A plan that has a clinician wrong on its list refuses every claim of theirs until someone calls, so one call is worth making; and a
wrong alarm costs trust. So two things count here, and nothing else:

- refused: the plan paid nothing, and the reason or the remark it gave speaks of the clinician or of its network (REASONS, REMARKS). A
  missing referral or authorization and the patient's coverage are about the service or the patient: no sign. Nor is a service that the
  plan pays to nobody here: that is its own rule (RULE).
- share: patients pay SHARE of the allowed amount or more on most of a clinician's services with a plan, and not on those of the
  practice's other clinicians with it. Where they pay it with everyone, it is the plan's own benefit.

For each plan the map names and each clinician: what was refused, what of it was paid later, by the plan or by another insurer, what the plan
paid them in full before, between and since, and one state by rule (state_of). A service refused twice is one service. It is a view: it makes
no item and changes none; what the worklist already has of these claims is read from findings when a page asks. What was left out is counted
beside it (LEFT).
"""
from __future__ import annotations

import json
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import groupby
from typing import Callable, NamedTuple

from . import detect, insurer_key, insurer_map as im, insurer_map_read as read, mistakes, runtime
from .detect import SECOND_ROLE, bill_of, component_of

TABLES = ("imap_signs", "imap_sign_lines", "imap_signs_left")
DDL = (
    """CREATE TABLE IF NOT EXISTS imap_signs (              -- one row a plan, a clinician and a kind of sign
        sign_id TEXT PRIMARY KEY,                            -- 12 hex characters, the same in every build
        plan_id TEXT, who TEXT, kind TEXT, state TEXT,       -- who: the Providers tab's id, 'unattributed' where nobody is named
        lines INTEGER, charge_cents INTEGER,                 -- services refused, each once; for a share, those at SHARE or more
        claims INTEGER,                                      -- of them, whole claims refused with no service listed
        answered INTEGER,                                    -- of them, paid later, or allowed later with all of it on the patient
        elsewhere INTEGER DEFAULT 0,                         -- of the others, those another insurer paid (or left to the patient) since
        unpaid_cents INTEGER,                                -- what the rest were charged
        worth_lines INTEGER, worth_cents INTEGER,            -- of the rest, those the map has a price for, and what they are at it
        worth_own INTEGER,                                   -- of those, at the plan's own price; the rest at its price list's
        first_month TEXT, last_month TEXT,                   -- of the insurer's answers
        before_n INTEGER, between_n INTEGER, since_n INTEGER,    -- services the plan paid this clinician in full, by the day of the visit
        few_patients INTEGER,                                -- 1: fewer than MIN_PATIENTS behind it
        detail TEXT)""",                                     # JSON: reasons, codes; for a share its figures
    """CREATE TABLE IF NOT EXISTS imap_sign_lines (         -- the services behind each sign that a page lists
        sign_id TEXT, line_key TEXT,                         -- a line's key; a claim's own where it was refused whole and lists none
        newest TEXT,                                         -- the key of the service's newest refusal: its own, or this is an older one
        code TEXT, reason TEXT, said TEXT, charge_cents INTEGER, worth_cents INTEGER, worth_from TEXT, answered INTEGER, elsewhere INTEGER DEFAULT 0,
        PRIMARY KEY (sign_id, line_key)) WITHOUT ROWID""",
    "CREATE TABLE IF NOT EXISTS imap_signs_left (why TEXT PRIMARY KEY, lines INTEGER, charge_cents INTEGER)",      # what is no sign (LEFT)
)

RECENT_MONTHS = 6               # "lately": the newest months of payments on file, the newest one among them
ONCE_OR_TWICE = 2               # refusals that few and longer ago than that are not worth a call: counted, not listed
AGAIN = 3                       # refusals of one code, none of it paid since, that say "still refused" of a clinician whose other work is paid
SHARE = insurer_key.OON_COINSURANCE_SHARE       # the patient's coinsurance, of the allowed amount (insurer_key.oon_level)
SHARE_LINES, SHARE_PATIENTS, MOST = 5, 3, 0.5   # that many services of that many patients, and that part of the clinician's services with the plan
OTHERS_LINES, OTHERS_MOST = 5, 0.25             # the other clinicians' services it is held to, and the part of them at which it is the plan's benefit
FIRST = ("1", "19", "4")        # claim statuses of a first insurer's own answer
NOBODY = read.NOBODY

# What to ask on the call, by what the reason is about. {who}: "this clinician", or nobody's name
ASK = {
    "list": "Ask the plan whether {who} is on its list for this office, and since which day. If the day is wrong, ask them to correct it and "
            "to work the claims again.",
    "practice": "Ask the plan whether it has {who} under your practice, and since which day. If not, ask what it needs to add them, and to "
                "work the claims again.",
    "number": "Ask the plan which provider numbers (NPI) it has for {who} and for your practice. Compare them with the ones on your claims, "
              "have the wrong one corrected, and ask them to work the claims again.",
    "price": "Ask the plan whether it has your contract's prices on file for {who}, and from which day. If not, ask them to add them and to "
             "work the claims again.",
    "type": "Ask the plan under which type and specialty it has {who}. If that is wrong, ask them to correct it and to work the claims again. "
            "If it is right, the plan does not pay them for this service.",
    "network": "Ask the plan whether {who} is in its network at this office, and since which day. If the day is wrong, ask them to correct it "
               "and to work the claims again.",
    "contract": "Ask the plan which contract it has {who} under, and whether these services are in it.",
    "medicaid": "Ask the state's Medicaid program whether {who} is enrolled, and since which day. If not, enroll them from the earliest day it "
                "allows, then send the claims again.",
    "taxonomy": "Ask the plan which specialty codes (taxonomy) it has for {who} and for your practice. Compare them with the ones on your claims, "
                "correct the wrong one, and send the claims again.",
    "share": "Ask the plan how it has {who} on its list for this office. Patients pay a larger part of these services than of those with your "
             "other clinicians.",
}
WHO = {True: "this clinician", False: "the clinician it means (the remittance names none)"}

# The reasons (CARC) and remarks (RARC) that speak of the clinician or of the plan's network: {code: (what to ask, what the plan says)}.
# insurer_key.SIGNAL_CARCS and SIGNAL_RARCS name more; the rest is in NEAR, with why
REASONS = {
    "B7": ("list", "The plan says this clinician was not approved to be paid for this service on that day"),
    "185": ("list", "The plan says this clinician is not eligible to give this service"),
    "208": ("number", "The plan could not match the provider number (NPI) on the claim"),
    "147": ("price", "The plan says the price agreed with this clinician has ended, or is not on its file"),
    "170": ("type", "The plan does not pay this type of clinician for this service"),
    "172": ("type", "The plan changed the payment because of this clinician's specialty"),
    "8": ("type", "The plan says the service does not fit this clinician's type or specialty"),
    "242": ("network", "The plan says the service was not given by a clinician of its network, or by the patient's primary care clinician"),
    "256": ("contract", "The plan says its contract does not pay this service"),
}
REMARKS = {
    "N570": ("list", "The plan says its approval of this clinician (credentialing) is missing or not complete"),
    "N767": ("medicaid", "The state's Medicaid program says this clinician has to be enrolled with it first"),
    "N198": ("practice", "The plan does not have this clinician under your practice"),
    "N290": ("number", "The plan says this clinician's provider number (NPI) is missing or wrong"),
    "N289": ("number", "The plan says this clinician's name is missing or wrong on the claim"),
    "N291": ("number", "The plan says another number of this clinician's is missing or wrong on the claim"),
    "N521": ("number", "The plan says who gave the service, as the claim has it, does not match its own file"),
    "N95": ("type", "The plan says this type of clinician may not bill this service"),
    "N288": ("taxonomy", "The plan says this clinician's specialty code (taxonomy) is missing or wrong on the claim"),
}
SAYS = {**REASONS, **REMARKS}
# What a plan says of the practice itself: no sign of a clinician, but told where it stands beside one, for the practice can put it right
PRACTICE = {
    "N255": ("taxonomy", "The plan says your practice's specialty code (taxonomy) is missing or wrong on the claim"),
    "N257": ("number", "The plan says your practice's provider number (NPI) is missing or wrong on the claim"),
}
# Those about the service, the contract or the type of clinician the plan pays for it, not about one clinician's own record. Given to two or
# more clinicians for a service the plan pays to nobody here, it is the plan's own rule for everybody: one question about the contract, and
# no clinician wrong on its list. (The others stay signs for however many it gives them to: a plan can have a whole practice wrong)
RULE = frozenset(code for code, (ask, _words) in SAYS.items() if ask in ("type", "contract"))
# Reasons and remarks that name a network, a place or a provider and are not about the clinician: a referral or authorization the network or
# the family doctor did not give (243, and 38, which stood for 242 and 243 together until 2013), the place of the service (171), the lab's
# certificate (B23, MA120), the doctor who ordered or referred (N264, N265, N285, N286, N574, N575), the practice's own numbers and specialty
# (N257, N516, N255).
# Such a remark says whom the reason beside it means: a B7 with MA120 is about the lab. Counted as left out. (24 is no refusal at all: the
# visit is paid by a monthly amount, or by the patient's other plan)
NEAR = frozenset({"243", "38", "171", "B23", "MA120", "N255", "N257", "N264", "N265", "N285", "N286", "N516", "N574", "N575"})

TOLD = [*REMARKS, *REASONS, *PRACTICE]      # the order they are told in, of as many services

# Why a refusal that speaks of a clinician is no sign, or is not listed
LEFT = {
    "again": "The same service refused again: counted once",
    "taken_back": "Taken back by the insurer with nothing more, or on a claim you voided",
    "paid_before": "Of a service the plan had already paid, and that payment stands",
    "second": "Answered as a second insurer",
    "small": "On plans with fewer than 11 patients, too few to name",
    "no_plan": "On whole claims whose plan is not in the map",
    "center": "On the surgery center's own claims: about the center, not a clinician",
    "near": "About the referral, the place, the lab's certificate or your practice's own number, not the clinician",
    "rule": "The plan pays this service to nobody here: refused to two or more of your clinicians and paid to none, so it is not about one of them",
    "old": "Once or twice, more than 6 months ago, and nothing since: not worth a call",
    "benefit": "Patients pay 40% or more with your other clinicians too: the plan's own benefit",
    "alone": "Patients pay 40% or more, with no other clinician to compare with",
}
STATES = {
    "now": "Still happening",
    "some": "Other services are paid, these are still refused",
    "untold": "Long ago, and nothing paid since to tell",
    "settled": "Looks settled",
}


class Refused(NamedTuple):
    """A service the plan refused for the clinician, once however often: its newest refusal."""
    key: str            # its line's key; its claim's where the plan listed no service
    code: str           # '' where the plan listed no service
    reason: str         # the one that counts, a key of SAYS
    said: str           # all it said of the clinician and the practice, that one first but for its reason: 'B7, N570, N198'
    visit: str          # the day of the visit; of the answer where the remittance gives none
    first: str          # the days of the first answer that refused it, and of the newest
    day: str
    charge: int
    worth: tuple | None     # (what it is at the plan's price, 'plan': its own, or 'list': its price list's)
    answered: bool      # paid later, or allowed later with all of it on the patient
    who: int            # the patient's number (0: not known)
    older: tuple = ()   # the keys of its older refusals
    elsewhere: bool = False     # not answered, but another insurer paid it since (or left it to the patient): nobody owes it. It says nothing
    #                             of whether this plan has the clinician right, so no state goes by it

    @property
    def unpaid(self) -> bool:
        return not self.answered and not self.elsewhere

    @property
    def a_rule(self) -> bool:
        """Whether it speaks of the service, the contract or the type of clinician alone (RULE), and not of the clinician's or the practice's own
        record beside that."""
        return (SAYS | PRACTICE).keys() & self.said.split(", ") <= RULE


class Answer(NamedTuple):
    """An answer of one insurer to a service, or to a claim it refused whole."""
    what: str           # 'refused': for the clinician; 'back': it takes back an answer that paid nothing; 'paid': and the payment stands, or
    day: str            #  it allowed the service and left all of it to the patient
    place: tuple        # (the remittance, the claim's number in it)
    cents: int          # what it was charged
    units: float        # billed, of a refusal; paid, of a payment
    key: str


@dataclass
class Held:
    """A refusal that stands: the newest answer that gave it, the day of the first, the keys of the older ones, and what came of it."""
    answer: Answer
    first: str
    older: tuple = ()
    back: bool = False
    paid: bool = False


def that_stand(answers: list[Answer], leave: Callable[[str, int], None]) -> list[Held]:
    """The refusals of one service by one insurer that stand, by its answers day after day; `leave` counts the others by why (LEFT).
    - Given again, a refusal takes the place of the older one: the service counts once, from its first refusal.
    - Taken back, it is none, unless the plan paid the service that day or later: then it was refused, and paid later.
    - A payment pays as many as it has units, those taken back first. On the same day too: a plan that pays a clinician for a service has
      them on its list.
    - A refusal of what was paid before, with none left to pay, is of a service that is paid: none."""
    held: list[Held] = []
    was_paid = False
    for _day, same in groupby(sorted(answers, key=lambda a: (a.day, a.place, a.key)), key=lambda a: a.day):
        of: dict[str, list[Answer]] = defaultdict(list)
        for a in same:
            of[a.what].append(a)
        fresh, fits_none = [], []
        for a in of["back"]:            # (a reversal states the charge again, below zero)
            h = next((h for h in held if not h.paid and not h.back and h.answer.cents == -a.cents), None)
            if h:
                h.back = True
            else:
                fits_none.append(a)
        for a in of["refused"]:
            waits = [h for h in held if not h.paid]
            if waits:
                old = min(waits, key=lambda h: (not h.back, h.answer.cents != a.cents))
                held.remove(old)
                leave("again", old.answer.cents)
                fresh.append(Held(a, old.first, (*old.older, old.answer.key)))
            elif was_paid:
                leave("paid_before", a.cents)
            else:
                fresh.append(Held(a, a.day))
        for a in fits_none:             # (of that day itself only one before it in its file: a reversal comes before the new answer)
            h = next((h for h in fresh if h.answer.cents == -a.cents and h.answer.place[0] == a.place[0] and h.answer.place < a.place), None)
            if h:
                h.back = True
        held += fresh
        units = sum(a.units for a in of["paid"])
        for h in sorted((h for h in held if not h.paid), key=lambda h: not h.back):
            if units > 0:
                h.paid, units = True, units - h.answer.units
        was_paid = was_paid or bool(of["paid"])
    for h in held:
        if h.back and not h.paid:
            leave("taken_back", h.answer.cents)
    return [h for h in held if h.paid or not h.back]


def lately_from(newest: str | None) -> str:
    """The first of the newest RECENT_MONTHS months of payments, the newest one among them; after every month where there is none."""
    if not newest:
        return "~"
    y, m = divmod(12 * int(newest[:4]) + int(newest[5:7]) - RECENT_MONTHS, 12)
    return f"{y:04d}-{m + 1:02d}"


def state_of(refused: list[Refused], paid: list[tuple[str, str]], lately: str) -> tuple[str, list[str]]:
    """The state of a clinician's refusals with a plan, and the codes that keep it from being settled. `paid`: (the day of the visit, the
    code) of what the plan paid them in full. By the day of the visit, since a plan's list goes by it: "since" is that of the last visit
    refused, or later; a visit paid in full that very day says that the plan has the clinician.
    - 'old': once or twice, and not lately. Counted, never listed
    - 'settled': every one was paid later, or something was paid in full since
    - 'some': other services were paid since, but a code was refused AGAIN times or more, the last time lately, and not paid since
    - 'now': the last one was lately, and nothing was paid in full since
    - 'untold': more often than twice, not lately, and nothing was paid in full since"""
    waits = [r for r in refused if not r.answered]
    recent = max(r.day for r in refused)[:7] >= lately
    if len(refused) <= ONCE_OR_TWICE and not recent:
        return "old", []
    if not waits:
        return "settled", []
    last = max(r.visit for r in refused)
    if not any(day >= last for day, _code in paid):
        return ("now" if recent else "untold"), []
    of: dict[str, list[Refused]] = defaultdict(list)
    for r in waits:
        of[r.code].append(r)
    stuck = sorted(code for code, rs in of.items() if code and len(rs) >= AGAIN and max(r.day for r in rs)[:7] >= lately
                   and not any(c == code and day >= max(r.visit for r in rs) for day, c in paid))
    return ("some", stuck) if stuck else ("settled", [])


def _place(claim_key: str) -> tuple:
    """(the remittance, the claim's number in it) of a claim's key: "<the remittance's key>:<number>"."""
    remittance, _, number = claim_key.rpartition(":")
    return remittance, int(number) if number.isdigit() else 0


def _part_at(amounts: list[int], *prices: int) -> float:
    """The part of some payments that are at one of these prices."""
    return sum(any(im._same_price(per, price) for price in prices) for per in amounts) / len(amounts) if amounts else 0


def _said_on(p, day: str) -> tuple[int, str] | None:
    """The price of a year (insurer_map._Price) on a day of it, and whose payments say it: 'plan', its own, or 'list', its price list's. None
    where the pages compare none. (Before a change of its own they are its own.)"""
    cents = p.on(day)
    return (cents, "plan" if p.source != "list" or any(day < m.day for m in p.moves) else "list") if cents else None


def work(build) -> dict[str, list[tuple]]:
    """{table: its rows} of one build (insurer_map._Build)."""
    return _Signs(build).rows()


class _Signs:
    """The signs of one build."""

    def __init__(self, build):
        self.b, self.det, self.lines = build, build.det, build.lines
        self.lately = lately_from(build.newest_payment)
        self.left: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        # a plan row of the map, with the insurer and line of business of the product: a fold can hold several, and what one insurer
        # paid says nothing of another
        self.at = {i: (row, build.products[i].family, build.products[i].lob) for i, row in build.row_of.items()}
        # {(plan_id, code, part, place, clinician, year of service): insurer_map._Price}: what the map keeps, a row's newest price and the year
        # before that one's; _in_year adds the others that are asked for
        self.prices = {(*build.cells[cell - 1][1:6], of): price for cell, year, now, before, *_ in build.moved
                       for of, price in ((year, now), (im._year_before(year), before)) if price}
        self.own: dict[tuple, dict[str, list[int]]] = {}
        self.until: dict[tuple, tuple] = {}

    def _leave(self, why: str, charge: int | None, n: int = 1) -> None:
        self.left[why][0] += n
        self.left[why][1] += charge or 0

    def _day(self, l) -> str:
        return l.payment_date or l.txn_payment_date or ""

    def _who(self, l) -> str:
        """The clinician as the map names them: the remittance's, else the one the practice's own claim names (_Build._clinicians)."""
        npi = l.rendering_provider_npi
        return npi if npi in self.b.persons else self.b.sent.get(l.line_key) or NOBODY

    @staticmethod
    def _center(claim_id: str | None) -> bool:
        from .ema_reports import is_facility_claim
        return is_facility_claim(claim_id)

    # ----------------------------------------------------------------------------------------------------- what the plan refused
    def _says(self, adj, remarks) -> tuple[str, str] | None:
        """(the reason that counts, all it said) of an answer that paid nothing, where it speaks of a clinician, a network or a provider: the
        reason that took the most, the insurer's price cuts and the patient's share aside, or the remark beside it, which says it closer: one
        of the clinician (REMARKS) before one of somebody else (NEAR). Beside one of the clinician the others are said too, the practice's
        own among them (PRACTICE): a wrong specialty code can be the whole trouble."""
        took = [(cents, reason in SAYS, reason) for _group, reason, cents in adj if cents > 0 and reason not in detect.IGNORE_CARCS]
        main = max(took)[2] if took else ""
        said = next((r for r in (*REMARKS, *sorted(NEAR)) if r in remarks), "")
        reason, beside = said or main, [r for r in (*REMARKS, *PRACTICE) if r in remarks and r != said] if said in REMARKS else []
        return (reason, ", ".join(x for x in (main, said, *beside) if x)) if reason in SAYS or reason in NEAR else None

    def _line_says(self, l) -> tuple[str, str] | None:
        """An answer's own reasons, or the whole claim's where the line gives none."""
        adj, remarks = self.det.adj.get(l.line_key) or (), self.det.rem.get(l.line_key) or ()
        if not any(cents > 0 and reason not in detect.IGNORE_CARCS for _group, reason, cents in adj):
            adj = (*adj, *(self.det.claim_adj.get(l.claim_key) or ()))
        return self._says(adj, remarks or self.det.claim_rem.get(l.claim_key) or ())

    def _refusals(self) -> dict[tuple, dict[int, tuple[str, str]]]:
        """The lines refused for a clinician that may be a sign, by their service: {(bill, code, day): {line: what it says}}."""
        det, found = self.det, defaultdict(dict)
        copies, voided, after_first = det.__dict__.get("answer_copies") or (), det.void_claims, det._refused_after_first()
        for i, l in self.b._numbered(self.lines):
            status, charge = l.claim_status_code, l.charge_cents or 0
            if l.paid_cents or charge <= 0 or status not in FIRST and status not in SECOND_ROLE or not (says := self._line_says(l)):
                continue
            if det.whole_pt_share(l):
                continue        # (allowed, and all of it the patient's: no refusal)
            why = "again" if l.line_key in copies else "taken_back" if l.claim_key in voided else \
                "second" if status in SECOND_ROLE or l.line_key in after_first or det._after_other_payer(l) else \
                "near" if says[0] in NEAR else "center" if self._center(l.patient_control_number) else None
            if why:
                self._leave(why, charge)
            else:
                found[bill_of(l.patient_control_number), l.procedure_code or "", l.service_date][i] = says
        return found

    def _paid(self, l) -> bool:
        """Whether an answer pays a service, and the payment stands; or allowed it, all of it the patient's to pay. As the second insurer
        too: a plan that pays a clinician at all has them on its list."""
        return (self.det.standing.get(l.line_key) or 0) > 0 or bool(self.det.whole_pt_share(l))

    def _asked_first(self, by: dict[str, list[int]], family: str) -> str:
        """The day another insurer had paid a service, or put it on the patient ('~': none had): one that refuses it from that day on was
        asked second, whatever claim status it gives. `by`: {insurer: the lines on which it answered it}."""
        return min((self._day(self.lines[i]) for f, of in by.items() if f != family for i in of if self._paid(self.lines[i])), default="~")

    def _elsewhere(self, held: list[Held], by: dict[str, list[int]], family: str) -> set[str]:
        """The keys of the refusals of a service that another insurer paid for since: as many as it has units for, those the plan itself then
        paid its part of first. (All of them came before that payment: _asked_first. Two insurers' payments are of the same units: the second
        one pays what the first left. A payment delivered twice is one: Detector._answer_copies.)"""
        det, copies = self.det, self.det.__dict__.get("answer_copies") or ()
        units = max((sum(det.paid_units_of(l) for l in map(self.lines.__getitem__, of) if self._paid(l) and l.line_key not in copies)
                     for f, of in by.items() if f != family), default=0)
        out = set()
        for h in sorted(held, key=lambda h: not h.paid):
            if units > 0 and not h.paid:
                out.add(h.answer.key)
            units -= h.answer.units
        return out

    def _answers(self, of: list[int], refusals: dict[int, tuple[str, str]]) -> list[Answer]:
        """The lines `of` as answers to their service."""
        out, det = [], self.det
        for i in of:
            l = self.lines[i]
            what = "refused" if i in refusals else "back" if l.claim_status_code == "22" and not l.paid_cents else "paid" if self._paid(l) else None
            if what:
                out.append(Answer(what, self._day(l), _place(l.claim_key), l.charge_cents or 0,
                                  det.paid_units_of(l) if what == "paid" else det.billed_units_of(l), l.line_key))
        return out

    def _by_clinician(self) -> dict[tuple, list[Refused]]:
        """What each plan refused each clinician: {(its row, insurer, line of business, who): the services}."""
        lines, out = self.lines, defaultdict(list)
        found = self._refusals()
        days = {(code, day) for _bill, code, day in found}
        answers: dict[tuple, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))     # service -> insurer -> its lines
        for i, l in self.b._numbered(lines) if found else ():
            if (l.procedure_code or "", l.service_date) in days:
                key = bill_of(l.patient_control_number), l.procedure_code or "", l.service_date
                if key in found:
                    answers[key][self.b.products[l.iprod].family].append(i)
        bills: set[tuple] = set()
        for key, refusals in found.items():
            for family, of in answers[key].items():
                first_paid = self._asked_first(answers[key], family)
                mine = {i: refusals[i] for i in of if i in refusals}
                for i in [i for i in mine if first_paid <= self._day(lines[i])]:
                    self._leave("second", lines[i].charge_cents)
                    del mine[i]
                at = {lines[i].line_key: i for i in mine}
                held = that_stand(self._answers([i for i in of if i in mine or i not in refusals], mine), self._leave) if mine else []
                elsewhere = self._elsewhere(held, answers[key], family)
                for h in held:
                    i = at[h.answer.key]
                    l, (reason, said), theirs = lines[i], mine[i], h.answer.key in elsewhere
                    bills.add((key[0], family))
                    out[(*self.at[l.iprod], self._who(l))].append(Refused(
                        l.line_key, l.procedure_code or "", reason, said, l.service_date or self._day(l), h.first, self._day(l), l.charge_cents,
                        None if h.paid or theirs else self._worth(l), h.paid, self.b.who[i], h.older, theirs))
        self._whole_claims(out, bills)
        return out

    def _whole_claims(self, out: dict[tuple, list[Refused]], bills: set[tuple]) -> None:
        """Adds the claims refused whole with no service listed, by the same rule (that_stand). The same answer on two remittances of one day
        is one, as for the lines (Detector._answer_copies); a payment of any service of the bill pays it, another insurer's too; and where a
        service of the bill was refused on a line of its own (`bills`), it is counted there. Its plan is that of the lines with the same
        insurer, line of business, product type and contract class: of its own employer group, which can have prices and so a plan of its
        own, else the plan most of them are on."""
        det, refused, gave = self.det, {}, {}               # (gave: an answer -> the remittance that is taken for it)
        of: dict[tuple, list[Answer]] = defaultdict(list)
        plans: dict[tuple, Counter] = {}
        for r in read._rows(self.b.conn, """
                SELECT c.claim_key, c.patient_control_number, c.claim_status_code AS status, c.charge_cents, c.statement_from,
                       COALESCE(c.payment_date, t.payment_date, '') AS day, c.rendering_provider_npi AS npi, c.payer_name, c.payer_id,
                       c.claim_filing_indicator, c.contract_class, c.group_number
                FROM claims c JOIN transactions t ON t.transaction_key = c.transaction_key
                WHERE t.superseded = 0 AND COALESCE(c.line_count, 0) = 0 AND COALESCE(c.paid_cents, 0) = 0
                  AND c.claim_status_code IN ('1', '19', '4', '22', '2', '3', '20', '21') ORDER BY c.claim_key"""):
            charge, key, adj = r["charge_cents"] or 0, r["claim_key"], det.claim_adj.get(r["claim_key"]) or ()
            back = r["status"] == "22"
            says = None if back or charge <= 0 else self._says(adj, det.claim_rem.get(key) or ())
            if not back and not says:
                continue
            after = any(reason in detect.AFTER_OTHER_CARCS and group != "PR" for group, reason, _cents in adj)
            why = None if back else "taken_back" if key in det.void_claims else "second" if r["status"] in SECOND_ROLE or after else \
                "near" if says[0] in NEAR else "center" if self._center(r["patient_control_number"]) else None
            if why:
                self._leave(why, charge)
                continue
            p = insurer_key.product_of(r["payer_name"], r["claim_filing_indicator"], r["contract_class"], r["group_number"], r["payer_id"])
            if not plans:
                for i, n in Counter(l.iprod for l in self.lines).items():
                    q = self.b.products[i]
                    for parts in (self._parts(q), (*self._parts(q), q.employer_label)):
                        plans.setdefault(parts, Counter())[self.at[i]] += n
            on = plans.get((*self._parts(p), p.employer_label)) or plans.get(self._parts(p))
            if not back and not on:
                self._leave("no_plan", charge)
                continue
            bill = bill_of(r["patient_control_number"]), p.family
            if not back:
                remittance = _place(key)[0]
                if bill in bills or gave.setdefault((bill, r["day"], charge), remittance) != remittance:
                    self._leave("again", charge)
                    continue
                refused[key] = r | {"says": says, "at": max(on, key=lambda at: (on[at], at[0].plan_id))}
            of[bill].append(Answer("back" if back else "refused", r["day"], _place(key), charge, 1, key))
        wanted = {bill for bill, _family in of}
        by: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
        for i, l in self.b._numbered(self.lines) if refused else ():
            if (bill := bill_of(l.patient_control_number)) in wanted:
                by[bill][self.b.products[l.iprod].family].append(i)
        held: list[Held] = []
        elsewhere: set[str] = set()
        for (bill, family), answers in of.items():
            first_paid = self._asked_first(by[bill], family)
            asked = [a for a in answers if a.what == "back" or a.day < first_paid]
            for a in answers:
                if a not in asked:
                    self._leave("second", a.cents)
            paid = [a._replace(units=len(answers)) for a in self._answers(by[bill][family], {}) if a.what == "paid"]
            stand = that_stand(asked + paid, self._leave)
            held += stand
            elsewhere |= {h.answer.key for h in stand if not h.paid and first_paid != "~"}
        # (the practice's own claim names whom the remittance does not, by the same rule as for the lines: insurer_map._Build._clinicians)
        nameless = [{"patient_control_number": refused[h.answer.key]["patient_control_number"], "line_key": h.answer.key} for h in held
                    if refused[h.answer.key]["npi"] not in self.b.persons]
        sent = {key: npi for key, npi in (det.clinicians_sent(nameless) or {}).items() if npi in self.b.persons and npi in det.provider_tier}
        for h in held:
            r = refused[h.answer.key]
            out[(*r["at"], r["npi"] if r["npi"] in self.b.persons else sent.get(h.answer.key, NOBODY))].append(Refused(
                h.answer.key, "", *r["says"], r["statement_from"] or r["day"], h.first, r["day"], h.answer.cents, None, h.paid, 0, h.older,
                h.answer.key in elsewhere))

    @staticmethod
    def _parts(p) -> tuple:
        return p.family, p.lob, p.ptype, p.cc_label

    def _the_plans_rules(self, by: dict[tuple, list[Refused]]) -> None:
        """Takes out, and counts, the services refused by a rule of the plan's own (RULE): of a code that it refused for such a reason to two or
        more clinicians, and has paid to nobody here on any remittance on file. (Not where the plan has paid the practice for nothing at all: it
        may have the whole practice wrong, which is worth a call. Nor where it says something of the clinician's or the
        practice's own record as well: that is worth the call. What a surgery center was paid says nothing of a clinician. A claim refused
        whole names no service, so nobody can tell whether the plan pays it.)"""
        to: dict[tuple, set[str]] = defaultdict(set)
        for (*at, who), refused in by.items():
            for r in refused:
                if r.code and r.a_rule and who != NOBODY:
                    to[(*at, r.code)].add(who)
        rules = {at for at, whom in to.items() if len(whom) > 1}
        plans, pays = {at[:-1] for at in rules}, set()
        for _i, l in self.b._numbered(self.lines) if rules else ():
            plan = (*self.at[l.iprod],)
            if plan in plans and (plan not in pays or (*plan, l.procedure_code) in rules) and self._paid(l) and not self._center(l.patient_control_number):
                pays.add(plan)
                rules.discard((*plan, l.procedure_code))
        rules = {at for at in rules if at[:-1] in pays}
        for key in list(by) if rules else ():
            stay = []
            for r in by.pop(key):
                if r.a_rule and (*key[:3], r.code) in rules:
                    self._leave("rule", r.charge)
                else:
                    stay.append(r)
            if stay:
                by[key] = stay

    # ---------------------------------------------------------------------------------------------- what the plan paid on a day
    def _kind(self, l) -> str:
        """The type of clinician whose price a line is held to: one of no known type counts as a physician, as in the map."""
        kind = self.b._clinician(l) if detect.professional_service(l.procedure_code) else "any"
        return "physician" if kind == "unnamed" else kind

    def _paid_lines(self, row, code: str, part: str, place: str, kind: str) -> dict[str, list[int]]:
        """{year of service: the plan's own lines that its price of a service for this type of clinician is read on}."""
        at = row.plan_id, code, part, place, kind
        if at not in self.own:
            self.own[at] = defaultdict(list)
            for i in row.cells.get((code, part, place), ()):
                if self.b.per_of[i] and self._kind(self.lines[i]) == kind:
                    self.own[at][self.lines[i].year].append(i)
        return self.own[at]

    def _in_year(self, row, code: str, part: str, place: str, kind: str, year: str) -> im._Price:
        """The plan's price of a service in one year of service, or why it has none: as the map keeps it, else as the map reads one
        (insurer_map._Build._price_of): on the plan's payments of that year, since its price or its price list's moved, else its list's of
        that year. Never of another year."""
        at = row.plan_id, code, part, place, kind, year
        if at not in self.prices:
            numbers = self._paid_lines(row, code, part, place, kind).get(year, [])
            self.prices[at] = self.b._price_of(row, code, part, place, kind, year, numbers, lambda: self._at_its_lists(row, code, part, place, kind, year))
        return self.prices[at]

    def _at_its_lists(self, row, code: str, part: str, place: str, kind: str, year: str) -> bool | None:
        """Whether the plan was paid what its price list pays the last time before a year that it was paid for a service; None where it
        never was."""
        last = max((y for y in self._paid_lines(row, code, part, place, kind) if y < year), default=None)
        p = self._in_year(row, code, part, place, kind, last) if last else None
        return None if p is None else None not in (p.cents, p.listed) and im._same_price(p.cents, p.listed)

    def _until_its_list_moved(self, row, code: str, part: str, place: str, kind: str, year: str) -> tuple[str, str, tuple[int, str] | None]:
        """From which day until which a plan's price list was at the price before its last change of a year ('' and '' where it had none), and what
        the plan paid then, as _price gives it. The map tells a plan its price now, and a change where its own payments show one; what was
        refused before the change is worth the price of its day all the same. That is the list's old one where the plan was paid it: by its
        payments of those days; where it has none, by those since, at either price of the list; where it has none that year, by the last ones
        before (_at_its_lists). Else it is what its own payments say, and nothing where it has none."""
        at = row.plan_id, code, part, place, kind, year
        if at not in self.until:
            theirs, days = self.b.list_moves.get(((row.group, year, code, place, part), kind)), ("", "", None)
            if theirs:
                step, p, amounts = theirs.move, self._in_year(row, code, part, place, kind, year), self.b.per_of
                own = [(self.lines[i].service_date, i) for i in self._paid_lines(row, code, part, place, kind).get(year, ())]
                since = max((m.day for m in p.moves if m.day < step.day), default="")
                before = self.b._whole(code, [i for day, i in own if since <= day < step.day], step.before)      # (a second procedure at half says nothing)
                later = self.b._whole(code, [i for day, i in own if day >= step.day], step.now)
                if before:
                    on_it = _part_at([amounts[i] for i in before], step.before) >= im.HALF
                elif later:
                    on_it = _part_at([amounts[i] for i in later], step.before, step.now) >= im.PRICE_SHARE
                else:
                    on_it = self._at_its_lists(row, code, part, place, kind, year) is not False
                if on_it:
                    then = step.before, "plan" if sum(im._same_price(amounts[i], step.before) for _day, i in own) >= im.FEW_LINES else "list"
                else:
                    then = _said_on(p, since) if own else None
                days = since, step.day, then
            self.until[at] = days
        return self.until[at]

    def _price(self, l, kind: str) -> tuple[int, str] | None:
        """What a line's plan paid this type of clinician for one unit of its service on the day of the line, before or since a change of the
        price, and where that is from: 'plan', its own payments, else 'list', its price list's. None where the map compares no price of that
        day."""
        row, code, part, place = self.at[l.iprod][0], l.procedure_code, component_of(l.modifiers_list), l.pos_class
        if not row.priced:
            return None
        day, at = l.service_date or self._day(l), (row, code, part, place, kind, l.year)
        since, until, then = self._until_its_list_moved(*at)
        return then if since <= day < until else _said_on(self._in_year(*at), day)

    def _worth(self, l) -> tuple[int, str] | None:
        """What a refused service would be allowed at that price: for the units it billed, never more than its charge."""
        price = self._price(l, self._kind(l)) if l.procedure_code else None
        return (min(im.rounded(price[0] * round(100 * self.det.billed_units_of(l)), 100), l.charge_cents), price[1]) if price else None

    def _allowed_in_full(self, l, per: int) -> bool:
        """Whether a line was allowed the plan's price of its day, `per` for one unit. A PA's or an NP's may be the physicians' as well. Where a
        year has too few payments to say a price, as each January has, what the plan itself paid the year before stands until they do, unless
        they say another: a visit allowed just that is one paid in full."""
        row, code, part, place = self.at[l.iprod][0], l.procedure_code, component_of(l.modifiers_list), l.pos_class
        for kind in dict.fromkeys((self._kind(l), "physician" if detect.professional_service(code) else "any")):
            price = self._price(l, kind)
            if not price and row.priced:
                now, last = (self._in_year(row, code, part, place, kind, year) for year in (l.year, im._year_before(l.year)))
                own = [self.b.per_of[i] for i in self._paid_lines(row, code, part, place, kind).get(l.year, ())]
                if now.source == "none" and not now.moves and last.told and last.source != "list" \
                        and 2 * sum(im._same_price(x, last.cents) for x in own) >= len(own):
                    price = last.cents, "plan"
            if price and im._same_price(per, price[0]):
                return True
        return False

    # ------------------------------------------------------------------------------------------- what the plan paid them in full
    def _paid_in_full(self, asked: set[tuple]) -> dict[tuple, list[tuple[str, str]]]:
        """{(row, insurer, line of business, who): (day of the visit, code) of each service the plan paid them at its full price}: a line a
        price is read on (_Build.per_of), or one allowed at the plan's price of its day, all of it the patient's (each January the deductible
        is, and nothing is paid)."""
        b, out = self.b, defaultdict(list)
        plans, owed = {key[:3] for key in asked}, []
        for i, l in b._numbered(self.lines) if asked else ():
            at = self.at[l.iprod]
            if at not in plans or self._center(l.patient_control_number) or (*at, self._who(l)) not in asked:
                continue
            if b.per_of[i] > 0:
                out[(*at, self._who(l))].append((l.service_date or self._day(l), l.procedure_code))
            elif self.det.whole_pt_share(l) and (got := self.det._rate_line(l, on_patient=True)) and self._allowed_in_full(l, got[0]):
                owed.append(i)
        again = set(b._answered_since(owed)) if owed else ()
        for i in owed:
            if i not in again:
                l = self.lines[i]
                out[(*self.at[l.iprod], self._who(l))].append((l.service_date or self._day(l), l.procedure_code))
        return out

    # ------------------------------------------------------------------------------------------------- the share the patients pay
    def _shares(self) -> dict[tuple, dict]:
        """The clinicians whose patients pay SHARE or more of most services with a plan, while the other clinicians' do not. Of the year's
        months and since, on a clinician's own services that the insurer paid something of or put a coinsurance on: a deductible or a copay
        alone says nothing of it."""
        b, det = self.b, self.det
        of: dict[tuple, dict[str, list[tuple]]] = defaultdict(lambda: defaultdict(list))
        for i, l in b._numbered(self.lines):
            if l.month < b.first or l.claim_status_code not in ("1", "19") or not (l.allowed_cents or 0) > 0 or not self.at[l.iprod][0].plan_id \
                    or not detect.professional_service(l.procedure_code) or self._center(l.patient_control_number):
                continue
            coins = sum(cents for group, reason, cents in det.adj.get(l.line_key, ()) if group == "PR" and reason == "2")
            if (l.paid_cents or coins > 0) and (not l.paid_cents or det.standing.get(l.line_key)) and not det._after_other_payer(l):
                of[self.at[l.iprod]][self._who(l)].append((l.service_date or self._day(l), i, coins, insurer_key.oon_level(coins, l.allowed_cents)))
        out = {}
        for at, by in of.items():
            for who, seen in by.items():
                high = [x for x in seen if x[3]]
                if who == NOBODY or len(high) < SHARE_LINES or len(high) < MOST * len(seen) or len({b.who[x[1]] for x in high}) < SHARE_PATIENTS:
                    continue
                others = [x for other, xs in by.items() if other not in (who, NOBODY) for x in xs]
                theirs = sum(1 for x in others if x[3])
                if len(others) < OTHERS_LINES or theirs >= OTHERS_MOST * len(others):
                    self._leave("alone" if len(others) < OTHERS_LINES else "benefit", sum(self.lines[x[1]].charge_cents or 0 for x in high), len(high))
                    continue
                last = max(x[0] for x in high)
                out[(*at, who)] = {"high": high, "seen": len(seen), "others": len(others), "theirs": theirs, "last": last,
                                   "since": sum(1 for x in seen if x[0] > last)}
        return out

    # ------------------------------------------------------------------------------------------------------------------- the rows
    def _id(self, key: tuple, kind: str) -> str:
        row, family, lob, who = key
        return im.keyed_id(self.b.key, "sign", row.plan_id, family, lob, who, kind)

    def rows(self) -> dict[str, list[tuple]]:
        signs, behind = [], []
        by = self._by_clinician()
        for key in [key for key in by if not key[0].plan_id]:
            for r in by.pop(key):
                self._leave("small", r.charge)
        self._the_plans_rules(by)
        paid = self._paid_in_full(set(by))
        for key, refused in by.items():
            state, stuck = state_of(refused, paid[key], self.lately)
            first, last = min(r.visit for r in refused), max(r.visit for r in refused)
            waits = [r for r in refused if r.unpaid]
            worth = [r.worth for r in waits if r.worth]
            count = Counter(r.code for r in refused if r.code and not (stuck and r.answered))
            sign = self._id(key, "refused")
            signs.append((
                sign, key[0].plan_id, key[3], "refused", state, len(refused), sum(r.charge for r in refused), sum(1 for r in refused if not r.code),
                sum(1 for r in refused if r.answered), sum(1 for r in refused if r.elsewhere), sum(r.charge for r in waits),
                len(worth), sum(cents for cents, _from in worth), sum(1 for _cents, of in worth if of == "plan"), min(r.first for r in refused)[:7],
                max(r.day for r in refused)[:7], sum(1 for day, _c in paid[key] if day < first), sum(1 for day, _c in paid[key] if first <= day < last),
                sum(1 for day, _c in paid[key] if day >= last), int(len({r.who for r in refused} - {0}) < im.MIN_PATIENTS),
                json.dumps({"reasons": dict(Counter(x for r in refused for x in {r.reason, *(REMARKS | PRACTICE).keys() & r.said.split(", ")})),
                            "codes": {c: count[c] for c in stuck or count}}, sort_keys=True)))
            if state != "old":
                behind += [(sign, key_, r.key, r.code, r.reason, r.said, r.charge, *(r.worth or (None, None)), int(r.answered), int(r.elsewhere))
                           for r in refused for key_ in (r.key, *r.older)]
        for key, s in self._shares().items():
            lines = [self.lines[x[1]] for x in s["high"]]
            newest = max(self._day(l) for l in lines)[:7]
            state = "settled" if s["since"] >= SHARE_LINES else "now" if newest >= self.lately else "untold"
            sign = self._id(key, "share")
            signs.append((
                sign, key[0].plan_id, key[3], "share", state, len(lines), sum(l.charge_cents or 0 for l in lines), 0, 0, 0, 0, 0, 0, 0,
                min(self._day(l) for l in lines)[:7], newest, 0, 0, s["since"], int(len({self.b.who[x[1]] for x in s["high"]} - {0}) < im.MIN_PATIENTS),
                json.dumps({"codes": dict(Counter(l.procedure_code for l in lines)), "seen": s["seen"], "others": s["others"], "theirs": s["theirs"],
                            "allowed_cents": sum(l.allowed_cents for l in lines), "patient_cents": sum(x[2] for x in s["high"])}, sort_keys=True)))
            behind += [(sign, l.line_key, l.line_key, l.procedure_code, "share", "2", l.charge_cents, None, None, 0, 0) for l in lines]
        return {"imap_signs": sorted(signs), "imap_sign_lines": sorted(behind, key=lambda r: r[:2]),
                "imap_signs_left": sorted((why, *n) for why, n in self.left.items())}


# ---------------------------------------------------------------------------------------------------------------- what a page asks
_SHAPES = """
SignsAnswer + Answer: /api/insurers/signs: plan, for one plan's alone
  failed              flag        the newest build could not work the signs out: message says so, and nothing is listed
  plan_id             id?         the plan asked for; null: every plan
  lately              month?      "lately" is this month and after: the newest RECENT_MONTHS months of payments on file. null with none
  signs               [Sign]      by state in the order of STATES, within it the most dollars unpaid first. Not those of ONCE_OR_TWICE long ago
  left                [SignsLeft] what is no sign, or not worth a call, in the order of LEFT; [] for one plan
Sign: a plan and a clinician
  sign_id             id          what /api/insurers/signs/lines takes
  plan_id             id
  plan                text        the plan's name, as every page of the map shows it
  who                 text        the Providers tab's own id (provider_roster.provider_id); 'unattributed' for no clinician named
  name                text
  clinician           clinician?  physician or pa_np; null where nothing tells
  sign_kind           sign_kind   refused: the plan paid nothing, for a reason about the clinician or its network; share: patients pay SHARE
                                  of the allowed amount or more, and not with the other clinicians
  sign_state          sign_state
  state_words         text        STATES' words for it
  says                [SignReason]    the reasons the plan gave, the most services first; a service with several counts under each. [] for a share
  ask                 [text]      what to ask on the call, for each kind of reason
  codes               [SignCode]  the services, the most first; in the state 'some', those still refused, without the ones put right
  lines               count       services refused, each once however often; for a share, those at SHARE or more
  claims              count       of them, whole claims refused with no service listed
  charge_cents        cents       what they were charged
  answered            count       of them, paid later, or allowed later with all of it on the patient
  elsewhere           count       of the others, those another insurer paid since, or allowed and left to the patient: nobody owes them, and they
                                  do not say that this plan has put the clinician right
  unpaid              count       the rest: neither
  unpaid_cents        cents       what those were charged
  worth_lines         count       of those, the ones with a price of the day of the service, before or since a change of it (insurer_map._Price.on)
  worth_cents         cents       and what they would be allowed at it
  worth_own           count       of those, at the plan's own price; the others at that of the price list it shares, for what it was not billed enough
  first_month         month       of the insurer's answers
  last_month          month
  before_n            count       services the plan paid this clinician in full (or allowed at its price, all of it the patient's): before the first
                                  visit refused, by the day of the visit
  between_n           count       from that day to the last visit refused
  since_n             count       on the day of the last visit refused, or later. For a share: later ones where patients pay less than SHARE
  few_patients        flag        fewer than MIN_PATIENTS behind it: on the screen only
  share               SignShare?  null for a refusal
  items               SignItems?  null for a share
SignReason
  code                text        as the remittance has it: a reason or a remark
  words               text
  lines               count
SignCode
  code                text
  family              text
  lines               count
SignShare
  services            count       of the clinician with the plan in the months, where a coinsurance could be told; Sign.lines of them at SHARE or more
  others              count       those of the other clinicians
  others_high         count       of them, at SHARE or more
  allowed_cents       cents       on the services at SHARE or more
  patient_cents       cents       the patients' coinsurance on them
SignItems: what the worklist has of these services now, each item once
  open_n              count       in Work now
  open_cents          cents       what they ask for
  waiting_n           count       that wait for an answer
  closed_n            count       done, accepted, expired or not to be checked
  unlisted_n          count       unpaid services that no item names
SignsLeft
  why                 sign_left
  words               text
  lines               count
  charge_cents        cents
SignLinesAnswer + Answer: /api/insurers/signs/lines: sign, page. On screen only
  sign                Sign
  archived            count       of its services, moved out by the archive: counted, not listed
  page                count       from 1
  pages               count
  rows                [SignLine]  LINES_PAGE a page, the newest visit first, then by bill
SignLine
  bill                text        what openClaim takes; it goes in the X-Claim header, never in an address
  service_date        day?
  payment_date        day?        of the remittance
  code                text?       null for a whole claim refused with no service listed
  charge_cents        cents
  allowed_cents       cents       0 for a refusal
  patient_cents       cents       what the remittance put on the patient
  said                text        the reasons as the remittance has them: "B7, N570"; '' for a share
  words               text        what the one that counts says; '' for a share
  worth_cents         cents?      as Sign.worth_cents; null where it is not unpaid, or without a price
  worth_from          worth_from? plan: at the plan's own price; list: at its price list's
  answered            flag
  elsewhere           flag        as Sign.elsewhere
  finding_id          text?       the worklist's item for it: an open one first
  item_state          item_state?
"""
SHAPES = {**im.SHAPES, **im.read_shapes(_SHAPES, im.SHAPES)}
CHOICES = {**im.CHOICES, "worth_from": im.COMPARED_FROM, "sign_kind": ("refused", "share"), "sign_state": tuple(STATES), "sign_left": tuple(LEFT),
           "item_state": ("work_now", "waiting", "done", "accepted", "expired", "cant_check")}
ANSWERS = {"/api/insurers/signs": "SignsAnswer", "/api/insurers/signs/lines": "SignLinesAnswer"}
FAILED = "The last analysis could not work out these signs ({type}). The rest of the map is right. The next analysis tries again."


def _items(conn: sqlite3.Connection, services: list[dict]) -> dict[tuple[str, str], list[dict]]:
    """The worklist's items for each service of a sign, an open one first: {(sign_id, newest): items}. On any of its answers: the line's own
    item, or that of the whole claim it is on. An item's state is every list's, as insurer_map_read._items reads it."""
    claim_of = {s["line_key"]: s["line_key"].rsplit(":", 1)[0] if s["code"] else s["line_key"] for s in services}
    of: dict[str, list[dict]] = defaultdict(list)
    claims, today = sorted(set(claim_of.values())), runtime.practice_today()
    for at in range(0, len(claims), 500):
        some = claims[at:at + 500]
        for f in read._rows(conn, f"""SELECT f.finding_id, f.line_key, f.claim_key, COALESCE(f.shortfall_cents, 0) AS cents, f.status, f.work_state,
                                             COALESCE(f.status_changed_at, '') > (SELECT MAX(started_at) FROM detection_runs) AS pressed,
                                             r.state AS said, r.follow_up_on
                                      FROM findings f LEFT JOIN item_reports r ON r.finding_id = f.finding_id AND {mistakes.in_force_sql('r.', 'f.')}
                                      WHERE COALESCE(f.stale, 0) = 0 AND f.claim_key IN ({read._marks(some)}) GROUP BY f.finding_id""", some):
            by_status = {"resolved": "done", "lost": "accepted", "dismissed": "accepted", "appealed": "waiting"}.get(f["status"], "work_now")
            f["state"] = (f["said"] or by_status) if f["pressed"] else (f["work_state"] or by_status)
            if f["pressed"] and f["said"] == "waiting" and f["follow_up_on"] and f["follow_up_on"] <= today:
                f["state"] = "work_now"
            of[f["line_key"] or f["claim_key"]].append(f)
    out: dict[tuple[str, str], list[dict]] = {}
    for s in services:
        got = {f["finding_id"]: f for f in (*out.get((s["sign_id"], s["newest"]), ()), *of.get(s["line_key"], ()), *of.get(claim_of[s["line_key"]], ()))}
        out[s["sign_id"], s["newest"]] = sorted(got.values(), key=lambda f: (CHOICES["item_state"].index(f["state"]), -f["cents"], f["finding_id"]))
    return out


def _signs(conn: sqlite3.Connection, **only: str) -> tuple[list[dict], dict[tuple[str, str], list[dict]]]:
    """The signs, as Sign has them, and the worklist's items for their services. `only`: those with this value of a column (one at most)."""
    plans, people = {p["plan_id"]: p for p in read._plans(conn)}, read._people(conn)
    where, params = "".join(f" AND s.{column} = ?" for column in only), tuple(only.values())
    rows = read._rows(conn, f"SELECT s.* FROM imap_signs s WHERE s.state <> 'old'{where}", params)
    services = read._rows(conn, f"""SELECT l.sign_id, l.line_key, l.newest, l.code, l.answered, l.elsewhere
                                    FROM imap_sign_lines l JOIN imap_signs s ON s.sign_id = l.sign_id WHERE s.kind = 'refused'{where}""", params)
    items = _items(conn, services)
    waits, listed = defaultdict(set), defaultdict(dict)          # sign -> its unpaid services; and its items, each once
    for s in services:
        if not s["answered"] and not s["elsewhere"]:
            waits[s["sign_id"]].add(s["newest"])
    for (sign, _newest), of in items.items():
        listed[sign].update({f["finding_id"]: f for f in of})
    out = []
    for r in rows:
        detail, who, refused = json.loads(r["detail"]), r["who"], r["kind"] == "refused"
        most = lambda of: sorted(of.items(), key=lambda kv: (-kv[1], kv[0]))         # noqa: E731
        said = [(code, n, *(SAYS | PRACTICE)[code]) for code, n in sorted(detail["reasons"].items(), key=lambda kv: (-kv[1], TOLD.index(kv[0])))] if refused else []
        asks = dict.fromkeys(ask for _code, _n, ask, _words in said) if refused else ("share",)
        mine = listed[r["sign_id"]].values()
        out.append({
            **{k: r[k] for k in ("sign_id", "plan_id", "who", "lines", "claims", "charge_cents", "answered", "elsewhere", "unpaid_cents", "worth_lines",
                                 "worth_cents", "worth_own", "first_month", "last_month", "before_n", "between_n", "since_n")},
            "plan": plans[r["plan_id"]]["name"], "name": read._name(people, who), "clinician": people.get(who, {}).get("clinician"),
            "sign_kind": r["kind"], "sign_state": r["state"], "state_words": STATES[r["state"]],
            "unpaid": r["lines"] - r["answered"] - r["elsewhere"] if refused else 0,
            "says": [{"code": code, "words": words, "lines": n} for code, n, _ask, words in said],
            "ask": [ASK[k].format(who=WHO[who != NOBODY]) for k in asks],
            "codes": [{"code": code, "family": read._family(code), "lines": n} for code, n in most(detail["codes"])],
            "few_patients": bool(r["few_patients"]),
            "share": None if refused else {"services": detail["seen"], "others": detail["others"], "others_high": detail["theirs"],
                                           "allowed_cents": detail["allowed_cents"], "patient_cents": detail["patient_cents"]},
            "items": {"open_n": sum(1 for f in mine if f["state"] == "work_now"), "open_cents": sum(f["cents"] for f in mine if f["state"] == "work_now"),
                      "waiting_n": sum(1 for f in mine if f["state"] == "waiting"),
                      "closed_n": sum(1 for f in mine if f["state"] not in read.OPEN),
                      "unlisted_n": sum(1 for newest in waits[r["sign_id"]] if not items.get((r["sign_id"], newest)))} if refused else None})
    order = list(STATES)
    dollars = lambda s: s["charge_cents"] if s["share"] else s["unpaid_cents"]         # noqa: E731   (a share has nothing unpaid)
    return sorted(out, key=lambda s: (order.index(s["sign_state"]), -dollars(s), -s["charge_cents"], s["plan"], s["name"], s["sign_id"])), items


@read._answer
def signs_answer(conn, plan: str | None = None) -> dict:
    """The clinicians a plan may not have set up, what still happens first; or those of one plan."""
    made = im.info(conn)
    if plan is not None and not read._rows(conn, "SELECT 1 FROM imap_plans WHERE plan_id = ?", (plan,)):
        raise read.NotOnFile
    failed = im.part_failed(made, "insurer_signs")
    newest = made.get("newest_payment")
    old = read._rows(conn, "SELECT SUM(lines) AS lines, SUM(charge_cents) AS charge_cents FROM imap_signs WHERE state = 'old'")[0]
    left = {r["why"]: r for r in read._rows(conn, "SELECT * FROM imap_signs_left")} | ({"old": old} if old["lines"] else {})
    return {
        **({"message": FAILED.format(type=failed)} if failed else {}), "failed": bool(failed), "plan_id": plan,
        "lately": lately_from(newest) if newest else None, "signs": _signs(conn, **({"plan_id": plan} if plan else {}))[0],
        "left": [] if plan else [{"why": why, "words": words, "lines": left[why]["lines"], "charge_cents": left[why]["charge_cents"]}
                                 for why, words in LEFT.items() if why in left]}


@read._answer
def lines_answer(conn, sign: str, page: int = 1) -> dict:
    """The services behind one sign, a page of them, each with what the worklist has of it."""
    found, items = _signs(conn, sign_id=sign)
    if not found:
        raise read.NotOnFile
    rows = read._rows(conn, """
        SELECT s.line_key, s.code, s.reason, s.said, s.charge_cents, s.worth_cents, s.worth_from, s.answered, s.elsewhere, l.line_key AS here, c.claim_key AS whole,
               COALESCE(l.patient_control_number, c.patient_control_number) AS claim, COALESCE(l.service_date, c.statement_from) AS service_date,
               COALESCE(l.payment_date, c.payment_date, t.payment_date) AS payment_date, COALESCE(l.allowed_cents, 0) AS allowed_cents
        FROM imap_sign_lines s LEFT JOIN lines l ON l.line_key = s.line_key AND s.code <> ''
                               LEFT JOIN claims c ON c.claim_key = s.line_key AND s.code = ''
                               LEFT JOIN transactions t ON t.transaction_key = COALESCE(l.transaction_key, c.transaction_key)
        WHERE s.sign_id = ? AND s.newest = s.line_key""", (sign,))
    listed = [r | {"bill": bill_of(r["claim"])} for r in rows if r["here"] or r["whole"]]
    listed.sort(key=lambda r: (r["bill"], r["line_key"]))
    listed.sort(key=lambda r: r["service_date"] or "", reverse=True)
    shown = listed[(page - 1) * im.LINES_PAGE:page * im.LINES_PAGE]
    on_patient: Counter = Counter()
    for key, cents in conn.execute(f"SELECT line_key, amount_cents FROM adjustments WHERE group_code = 'PR' AND line_key IN ({read._marks(shown)})",
                                   [r["line_key"] for r in shown]):
        on_patient[key] += cents or 0
    out = []
    for r in shown:
        item = next(iter(items.get((sign, r["line_key"]), ())), None)
        out.append({"bill": r["bill"], "service_date": r["service_date"], "payment_date": r["payment_date"], "code": r["code"] or None,
                    "charge_cents": r["charge_cents"], "allowed_cents": r["allowed_cents"], "patient_cents": on_patient[r["line_key"]],
                    "said": "" if r["reason"] == "share" else r["said"], "words": SAYS[r["reason"]][1] if r["reason"] in SAYS else "",
                    "worth_cents": r["worth_cents"], "worth_from": r["worth_from"], "answered": bool(r["answered"]), "elsewhere": bool(r["elsewhere"]),
                    "finding_id": item and item["finding_id"], "item_state": item and item["state"]})
    return {"sign": found[0], "archived": len(rows) - len(listed), "page": page, "pages": max(1, -(-len(listed) // im.LINES_PAGE)), "rows": out}
