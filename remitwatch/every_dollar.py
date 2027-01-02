"""
Every dollar on the remittances, in one named place (the owner's rule 1; the design: plans/progress/every-dollar.md).

The weekly self-audit and the run's money checks start from the lines their own rules call recoverable, so money both miss
is invisible. This pass starts from the raw rows: every 835 service line and claim, every payment-level adjustment, every
claim sent, every line EMA billed. It puts each cent in one place, and money that is refused, cut, taken back, short, never
answered or never asked for is then named by who holds it: an item (work now, waiting, accepted, done, expired, cannot be
checked), else a reason the rows prove, from a short closed list. What is left has neither: the money nobody is working. It
is never dropped, and it inherits no other rule's filter: whatever one leaves out has to come out here.

Rules only, no model. One pass over the store, streamed bill by bill, that only reads (`account`). The four accounts it
closes to the cent (each run says so, `checks`):
  1. the checks: what the claims of a remittance were paid, less its payment-level adjustments (PLB) = the check;
  2. the charges: every charge on file = the services' charges, each counted once, plus the same service answered again;
  3. each service's charge = the sum of its places (PLACES);
  4. the claims' payments = the money the places hold, what was paid beyond a charge, what a payment-level entry took back,
     less the payments taken back that are not on file.
"""
from __future__ import annotations

import re
import sqlite3
import time
from collections import Counter, defaultdict
from typing import Any, Callable, Iterable, Iterator, NamedTuple

from . import returned

VERSION = "6"

# ------------------------------------------------------------------------------------------------------------ reasons
# the reasons that put an amount above what the payer allows (its price): a cut beside what it allowed. On an answer that
# allowed nothing they refuse the service (_split)
PRICE_CARCS = frozenset({"45", "42", "59", "131", "94", "B6", "A2", "P1", "W1", "P12", "P24"})
LAW_CARCS = frozenset({"253", "144", "237"})             # sequestration, incentive and quality adjustments
SHARE_CARCS = frozenset({"1", "2", "3", "66", "187"})    # deductible, coinsurance, copay; a health account's payment
NEXT_CARC, OTHER_CARC = "209", "23"     # the next payer's to pay; what another insurer paid or cut
NO_CONTRACT = "147"                     # no contracted rate on file: a refusal, or beside an allowed amount the payer's out-of-network price
COPY_CARCS = frozenset({"18", "B13"})   # a refusal of a copy (an exact duplicate, or paid before)
FORWARDED = ("19", "20", "21")          # answered, and sent on to the next insurer by the payer itself
LATER_STATUS = ("2", "20", "3", "21")
REVERSAL_STATUS = "22"
NO_REASON = ("", "none")
TRACKING = re.compile(r"^\d{4}F$")      # a performance measure (CPT category II): never paid
NO_FEE_CODES = frozenset({"99024"})     # a visit inside a procedure's global period: no fee of its own

# ------------------------------------------------------------------------------------------------------------- places
# where a service's charge went, in the order the table shows them, in plain words
PLACES: dict[str, str] = {
    "paid_posted": "Paid by an insurer and posted in EMA",
    "paid_not_posted": "Paid by an insurer, not posted in EMA",
    "paid_too_new": "Paid by an insurer, newer than EMA's last report",
    "paid_ema_silent": "Paid by an insurer, the claim is not in EMA's reports",
    "paid_notice": "Said paid on a remittance that moved no money",
    "paid_on_paper": "Paid by an insurer with no remittance on file (EMA's postings)",
    "patient_paid": "Paid by the patient (EMA's postings)",
    "price": "Above the payer's price",
    "law": "Withheld by law (sequestration, quality cuts)",
    "share_open": "The patient's share, still open in EMA",
    "share_unasked": "The patient's share, a second insurer on file has not answered",
    "share_refused": "The patient's share, refused by the second insurer",
    "share_taken": "The patient's share, paid by the second insurer and taken back",
    "share_priced": "The patient's share, above the second insurer's price",
    "share_closed": "The patient's share, closed in EMA",
    "share_unknown": "The patient's share, the claim is not in EMA's reports",
    "put_on_patient": "Refused, and the payer put it on the patient",
    "other_insurer": "The payer says another insurer paid or cut it",
    "added": "Interest or a bonus the payer added",
    "short": "Allowed below the payer's usual price",
    "lowered": "Taken back and paid again for less",
    "refused": "Refused or cut by the payer",
    "taken_back": "Paid, then taken back",
    "unexplained": "The payer's own figures do not add up",
}
PAID_PLACES = ("paid_posted", "paid_not_posted", "paid_too_new", "paid_ema_silent", "paid_notice")
# the parts of the account that someone has to hold, and the audit's kind of line each is looked up as (selfcheck._line_entries)
OPEN_PARTS: dict[str, str] = {
    "refused": "Refused or cut by the payer",
    "taken_back": "Paid, then taken back",
    "taken_unfiled": "Taken back, and the payment is older than the remittances on file",
    "lowered": "Taken back and paid again for less",
    "short": "Allowed below the payer's usual price",
    "put_on_patient": "Refused, and the payer put it on the patient",
    "share_unasked": "A share a second insurer on file has not answered",
    "share_refused": "A share the second insurer refused",
    "share_taken": "A share the second insurer paid and took back",
    "paid_not_posted": "Paid by an insurer, not posted in EMA",
    "no_answer": "Billed to an insurer, no answer on file",
    "no_answer_closed": "Billed to an insurer, no answer on file, closed in EMA",
    "refused_on_paper": "Refused in EMA's postings, no remittance on file",
}
# a second plan's refusals of the first one's share that leave it the patient's
SECOND_NOT_COVERED = frozenset({"288", "27", "26", "200", "49", "204"})
AUDIT_KIND = {"refused": "denial_in_window", "taken_back": "taken_back_in_window", "short": "short_vs_payer_rate",
              "taken_unfiled": "taken_back_in_window", "lowered": "taken_back_in_window",
              "put_on_patient": "denial_in_window", "share_unasked": "secondary_not_billed", "share_refused": "second_payer_denied",
              "share_taken": "taken_back_in_window",
              "paid_not_posted": "era_payment_not_posted", "no_answer": "unanswered_in_filing_limit",
              "no_answer_closed": "unanswered_in_filing_limit", "refused_on_paper": "denial_in_window"}
TAKEN_PARTS = ("taken_back", "taken_unfiled", "lowered", "share_taken")         # money the payer took back, dated from the day it did
HOLDERS: dict[str, str] = {
    "work_now": "On the worklist: work now", "waiting": "On the worklist: waiting",
    "accepted": "A person or the owner's policy decided", "done": "Done, with its proof",
    "expired": "Past its last day", "cant_check": "Cannot be checked yet", "other_item": "On an item of another state",
}
# the reasons that need no item, each proved by the rows (closed list)
PROVED: dict[str, str] = {
    "no_charge": "A $0 or token charge, or a code that only reports",
    "cancelled": "The practice cancelled the claim itself",
    "another_bill": "The same service was paid or answered on another claim of the patient",
    "facility": "The surgery center's own claim",
    "patient_side": "The payer put it on the patient",
    "price_rule": "A known price cut (a later procedure of the day, a PA or NP, a reduced service)",
    "not_due": "The payer's answer is not due yet",
    "paid_by_patient": "The patient paid it",
    "never_pays": "This payer never pays the code, by its own answers that year",
    "visit_with_25": "Medicare and its Advantage plans never pay the visit add-on (G2211) beside a visit billed with modifier 25",
    "answered_in_ema": "EMA's postings show the payer's answer, no remittance is on file",
    "nothing_owed": "Nothing is owed on it by this payer",
    "medicaid_rate": "Medicaid, as the second payer, owes only up to its own rate, and that is already paid",
    "not_enrolled": "The Medicaid plan takes no claim of this clinician until they are enrolled with it: the owner's enrollment question",
    "few_answers": "The visit add-on (G2211), refused by an insurer that has answered too few of them that year to ask the owner about it yet",
    "under_a_dollar": "Worth under a dollar: the owner's floor for anything on a list",
}
AS_SECOND = "as the second payer"        # whose record of a code speaks for a later payer's refusal: its own, in that place
# what detection decided on a claim no payer answered (claim_verdicts), as a reason that needs no item. The others need one, or
# are the gap: a claim listed whose item no longer holds the line, one EMA's status alone calls closed, one nothing judged
SAID = {"waiting": "not_due", "answered_in_ema": "answered_in_ema", "newer_bill": "another_bill", "another_bill": "another_bill",
        "cancelled": "cancelled", "nothing_owed": "nothing_owed", "policy": "never_pays"}
SAID_WORDS = {"listed": "listed, and no item holds the line", "answered": "the payer's answer leaves the line out",
              "status_only": "EMA calls it denied or closed, no answer on file"}
NEVER_ANSWERED = ("no_answer", "no_answer_closed")
# the deadline a gap row is under
DEADLINES = {"inside": "Still inside a deadline", "past": "Past every deadline", "unknown": "Deadline not known",
             "none": "No deadline: post it"}
CENTER = "surgery_center"       # why no file can show a claim's answer: it is the surgery center's own, whose remittances go to another payee
ADD_ON = "G2211"                # the add-on to an office visit: refused, it is the owner's question, one per payer and year
ADD_ON_ANSWERS = 25             # ... once the payer has answered this many of them that year (detect, G2211_DENIED)
WHOLE_CODES = frozenset({"99199", "99999"})     # a whole claim's answer, written as one line under a code nobody billed
SECOND_WAIT_DAYS = 45           # a second insurer the first one sent the claim on to answers within this many days
SETTLED_WAIT_DAYS = 21          # a payment is posted in EMA within this many days (the audit's own wait)
SHORT_MIN_CENTS, SHORT_MIN_SHARE = 100, 0.03     # the owner's decisions of 22 Dec 2026 (detect.SHORT_MIN_CENTS)
RATE_MIN_LINES = 5
# what insurers pay of a procedure's price where a dearer one was done the same day: half, a quarter, and half of a PA's or NP's 85%
LATER_SHARES, LATER_CARC = (0.5, 0.25, 0.425), "59"
# the modifiers that make a line another price than the plain service's
PRICED_MODS = frozenset({"26", "TC", "52", "53", "54", "55", "56", "62", "66", "78", "80", "81", "82", "AS", "73", "74"})


# ------------------------------------------------------------------------------------------------------------- answers
class Reply:
    """One claim's answer to one service (a bill's day and code): the lines of the code on the claim, added."""
    __slots__ = ("ck", "tk", "day", "st", "payer", "cfi", "pid", "plan", "group", "kind", "company", "pcn", "icn", "freq",
                 "charge", "paid", "adj", "asks", "units", "lks", "mods", "npi", "pos", "rev", "gone", "undoes", "alone", "notice", "copy",
                 "plb", "plb_on", "nxt", "fwd", "_bag")

    def __init__(self, c: dict):
        self.ck, self.tk, self.day, self.st = c["ck"], c["tk"], c["day"], c["st"]
        self.payer, self.cfi, self.pid, self.plan = c["payer"], c["cfi"], c["pid"], c["plan"]
        self.group, self.kind, self.company = c["group"], c["kind"], c["company"]
        self.pcn, self.icn, self.freq, self.pos = c["pcn"], c["icn"], c["freq"], c["pos"]
        self.charge = self.paid = self.plb = 0
        self.units = 0.0
        self.adj: dict[tuple, int] = {}
        self.asks: set[tuple] = set()           # its reasons under the patient's group that only ask for something (states.only_asked)
        self.lks: list = []
        self.mods, self.npi, self.plb_on = "", None, ""
        self.rev = self.gone = self.copy = self.nxt = self.alone = False
        self.undoes: Reply | None = None
        self.notice, self.fwd = c["notice"], c["fwd"]
        self._bag: dict | None = None

    @classmethod
    def of(cls, r: "Reply", paid: int) -> "Reply":
        """A part of a whole claim's money, on one of its services: no charge and no reason of its own."""
        q = cls({k: getattr(r, k) for k in ("ck", "tk", "day", "st", "payer", "cfi", "pid", "plan", "group", "kind", "company", "pcn",
                                            "icn", "freq", "pos", "notice", "fwd")})
        q.paid, q.rev = paid, r.rev or paid < 0
        return q

    def add(self, p: list, asks: Any = ()) -> None:
        """Another line of the code on the claim: [day, code, charge, paid, adjustments, units, line key, modifiers, npi]. `asks`: the lines and
        claims whose PR reasons only ask for something."""
        self.charge += p[2]
        self.paid += p[3]
        for g, r, a in p[4]:
            self.adj[(g, r)] = self.adj.get((g, r), 0) + a
        if p[6] in asks or self.ck in asks:
            self.asks |= {(g, r) for g, r, _a in p[4] if g == "PR"}
        self.units += p[5]
        if p[6]:
            self.lks.append(p[6])
        self.mods = self.mods or p[7] or ""
        self.npi = self.npi or p[8]

    def bag(self) -> dict:
        if self._bag is None:
            self._bag = _split(self)
        return self._bag


def _split(r: Reply) -> dict:
    """An answer's charge by what its reasons say: paid, above the price, withheld by law, the patient's share, the next
    payer's share, put on the patient with a refusal, what another insurer paid or cut, added by the payer, refused (by
    reason), and what its figures leave unexplained. 'level': 2 when the payer allowed the service (paid it, or left a
    share of it), 1 when it only passed it on (to the patient, or another insurer's part), 0 when it refused it. A price
    reason on an answer that allowed nothing refuses the service: a whole charge called above the price is no price."""
    price: dict[tuple, int] = {}
    ref: dict[tuple, int] = {}
    put: dict[tuple, int] = {}
    law = share = nxt = other = added = 0
    for (g, c), a in r.adj.items():
        if c in SHARE_CARCS:
            share += a
        elif c == NEXT_CARC:
            nxt += a
        elif c == OTHER_CARC:
            other += a
        elif c in LAW_CARCS:
            law += a
        elif c in PRICE_CARCS:
            price[(g, c)] = a
        elif a < 0:
            added += a
        elif g == "PR" and (g, c) not in r.asks:
            put[(g, c)] = a
        elif a:
            ref[(g, c)] = a
    level = 2 if r.paid > 0 or share > 0 or nxt > 0 else 1 if other > 0 or put else 0
    if level == 2:                          # (a price of the payer's own beside it: its cut is one of price, whatever fee it took it from)
        price.update({k: ref.pop(k) for k in [k for k in ref if k[1] == NO_CONTRACT]})
    cut = sum(price.values())
    if r.charge > 0 and r.paid >= r.charge:         # (paid its whole charge: what one reason took, another gave back)
        for k in sorted(ref):
            more, less = min(ref[k], max(0, -added)), min(ref[k] - min(ref[k], max(0, -added)), max(0, -cut))
            ref[k] -= more + less
            added += more
            cut += less
        ref = {k: a for k, a in ref.items() if a}
    if not level and cut > 0:
        for k, a in price.items():
            if a > 0:
                ref[k] = ref.get(k, 0) + a
            else:
                added += a
        cut = 0
    if r.charge > 0 and r.paid == 0 and not r.adj:
        ref[NO_REASON] = r.charge           # refused, or passed on, with no reason given
    gone = sum(ref.values()) + sum(put.values()) + law + share + nxt + other + added + cut
    return {"paid": r.paid, "price": cut, "law": law, "share": share, "nxt": nxt, "other": other, "added": added,
            "ref": ref, "put": put, "u": r.charge - r.paid - gone, "level": level,
            "copy_only": bool(ref) and not level and {c for _g, c in ref} <= COPY_CARCS}


def _rank(r: Reply) -> tuple:
    """Which of a service's answers says where its charge went: one that allowed it, the first payer's before a next payer's,
    a refusal of the service before one of a copy, the newest last."""
    b = r.bag()
    return (b["level"] == 2, r.st not in LATER_STATUS, b["level"], not b["copy_only"], r.charge > 0, r.day, r.ck)


def _in_turn(replies: list[Reply]) -> None:
    """An insurer that answers as if it paid first (claim status 1) although another one allowed the service before it, and still does, is the
    second one: a supplement that calls what Medicare paid "not covered", a miners' plan. Read as the first insurer's, its answer would refuse
    what the first one paid. A supplement never comes before an insurer of another kind. An answer whose payment went back, by a reversal or
    kept from a later check, stands no more: the plan took its money back (a patient in hospice, say), and the next one pays first."""
    said = [r for r in replies if not r.rev and r.st not in LATER_STATUS and r.charge > 0 and r.bag()["level"] == 2]
    stands = {r.company for r in said if not r.gone and not r.plb >= r.paid > 0}
    if len(stands) < 2:
        return
    lead = min((r for r in said if r.company in stands), key=lambda r: (r.kind == "supplement", r.day, r.ck)).company
    for r in replies:
        if r.company in stands and r.company != lead and not r.rev and r.st not in LATER_STATUS:
            r.st = LATER_STATUS[0]


def _undo(replies: list[Reply], billed: int | None = None) -> None:
    """Mark each answer a later reversal of the same payer took back ('gone'), and what each reversal undid ('undoes'): the
    same charge and the same payment first (the oldest reversal first, the newest answer before it), else the same charge on
    the payer's own claim number or claim id. An answer of the reversal's own day is its redo, never what it undid, unless
    both are lines of one claim, or the payer answered more often that day than the service was billed (`billed`: EMA's
    charge for it): then it changed its mind twice in one day, and the last answer stands, but where the reversal turns
    round the very reasons of one of them: that one it undid, wherever the file names it. A reversal that takes money back never
    undoes an answer that paid nothing, nor one of $0 a payment: the answer it turns round is another one. A reversal with no payment of its
    payer before it undoes one that is not on file ('alone'): it takes nothing from the answer that came with it."""
    pos = [r for r in replies if not r.rev]
    revs = [r for r in replies if r.rev]
    if not revs:
        return
    for v in sorted(revs, key=lambda x: (x.day, x.ck)):
        open_ = [p for p in pos if not p.gone and p.company == v.company and (p.day < v.day or p.ck == v.ck) and p.charge == -v.charge]
        got = [p for p in open_ if p.paid == -v.paid] or [p for p in open_ if (p.pcn == v.pcn or (v.icn and p.icn == v.icn)) and (p.paid > 0) == (v.paid < 0)]
        if got:
            hit = max(got, key=lambda p: (p.pcn == v.pcn, bool(v.icn) and p.icn == v.icn, p.day, p.ck))
            hit.gone, v.undoes = True, hit
    left = [v for v in revs if v.undoes is None]
    for day, co in sorted({(v.day, v.company) for v in left}):
        mine = [v for v in left if (v.day, v.company) == (day, co)]
        same = sorted((p for p in pos if (p.day, p.company) == (day, co) and not p.gone and p.charge > 0), key=lambda p: p.ck)
        times = max(1, round(billed / same[0].charge)) if billed and same else len({p.pcn for p in same})
        undoes = lambda v, p: v.undoes is None and v.charge == -p.charge and v.paid == -p.paid      # noqa: E731
        turns = lambda v, p: undoes(v, p) and bool(p.adj) and {k: -a for k, a in v.adj.items()} == p.adj      # noqa: E731
        named = [p for p in same if any(turns(v, p) for v in mine)]
        for p in named + [p for p in same[:-1] if p not in named]:
            if len([q for q in same if not q.gone]) <= times:
                break
            v = next((v for v in mine if turns(v, p)), None) or next((v for v in mine if undoes(v, p)), None)
            if v is not None:
                p.gone, v.undoes = True, p
        for v in mine:
            v.alone = v.undoes is None and not any(p.company == co and p.day < day and p.paid > 0 and not p.gone for p in pos)


def _adding_up(pays: list[Reply], cents: int) -> list[Reply]:
    """The payments of one answer to the claim that add up to `cents`: all of them, else some (of up to 12, so the search stays small); of several
    such answers the first of `pays` (the newest). [] where none do. An insurer that takes an answer back sends one entry for all its
    services, or for those it pays another way now (2 Jan 2027: one of a whole visit for five services was read off the largest of them)."""
    answers: dict[str, list[Reply]] = {}
    for r in pays:
        answers.setdefault(r.ck, []).append(r)
    for some in answers.values():
        if sum(r.paid for r in some) == cents:
            return some
    for some in answers.values():
        if sum(r.paid for r in some) > cents and len(some) <= 12:
            sums: dict[int, list[Reply]] = {0: []}
            for r in some:
                for got, of in list(sums.items()):
                    if got + r.paid <= cents:
                        sums.setdefault(got + r.paid, [*of, r])
            if cents in sums:
                return sums[cents]
    return []


def _taken_of(pays: list[Reply], pieces: list[tuple[int, str]], total: int) -> list[tuple[Reply, int, str]]:
    """Which payments of a claim its takebacks took, what of each and when: [(the payment, cents, day)]. An entry on another check names the claim,
    never the service, so its amount tells, as detection reads it (Detector._place_takes): the payment of that amount, or the one the insurer had
    allowed that much for before its federal cut (CO-253), to the cent, else the payments of one answer that add up to it (_adding_up), else the one
    within ROUNDED_CENTS of it (pieces on several checks, each rounded); each of
    the `pieces` (cents, day) by itself, else those of one check together, else all of them (`total`) as one. Where no amount tells, the newest
    payment first."""
    from .detect import ROUNDED_CENTS
    newest = sorted(pays, key=lambda r: (r.day, r.ck, r.paid), reverse=True)        # (on one claim the largest first, as detection does)

    def own(asked: list[tuple[int, str]]) -> list[tuple[Reply, int, str]]:
        free, got = [r for r in newest if not r.plb], []
        for c, on in asked:
            off = lambda r: min(abs(r.paid - c), abs(r.paid + sum(a for (_g, code), a in r.adj.items() if code == "253") - c))      # noqa: B023,E731
            r = next((r for r in free if off(r) == 0), None)
            if r is None and (some := _adding_up(free, c)):
                free = [r for r in free if all(r is not x for x in some)]
                got += [(x, x.paid, on) for x in some]
                continue
            if r is None:
                near = [r for r in free if off(r) <= ROUNDED_CENTS] if c > 100 else []
                if len(near) != 1:
                    return []
                r = near[0]
            free.remove(r)
            got.append((r, min(c, r.paid), on))
        return got
    last, checks = max(on for _c, on in pieces), defaultdict(int)
    for c, on in pieces:
        checks[on] += c
    got = own(pieces) or (own([(c, on) for on, c in sorted(checks.items())]) if 1 < len(checks) < len(pieces) else []) \
        or (own([(total, last)]) if len(pieces) > 1 else [])
    if not got:
        for r in newest:
            take = min(total, r.paid - r.plb)
            if take <= 0:
                break
            got.append((r, take, last))
            total -= take
    return got


def _price_cut(r: Reply) -> int:
    """What an answer called above its price, a reversal's turned round to the answer it undid."""
    if r.rev:
        return -sum(a for (_g, c), a in r.adj.items() if c in PRICE_CARCS)
    return r.bag()["price"]


def _for_less(replies: list[Reply], again: list[Reply]) -> tuple[int, str, int]:
    """(What the standing answers `again` pay less than the payments their payer took back for them, the reason of the cut, the price it had
    allowed before): the fall of the payment, as far as the cut above the price grew. A bigger share, a refusal or a cut the law makes is
    counted as such, never here. A claim billed again at a lower charge is held to the part of the old payment its new
    charge is. The most any one day's reversals show: what the payer had paid before it."""
    best, why, price = 0, "", 0
    co = again[0].company
    revs = [v for v in replies if v.rev and v.paid < 0 and v.company == co and (v.alone or (v.undoes is not None and v.undoes.day < v.day))]
    for day in sorted({v.day for v in revs}):
        left = [b for b in again if b.day >= day and b.charge > 0]
        cents, reason, before = 0, "", 0
        for v in (v for v in revs if v.day == day):
            if not left:
                break
            b = max(left, key=lambda b: (b.charge == -v.charge, b.pcn == v.pcn, bool(v.icn) and b.icn == v.icn, b.paid == -v.paid))
            left.remove(b)
            was, cut = -v.paid, _price_cut(v)
            if 0 < b.charge < -v.charge:
                was, cut = was * b.charge // -v.charge, cut * b.charge // -v.charge
            fall = min(was - b.paid, _price_cut(b) - cut)
            before += min(b.charge, -v.charge) - cut
            if fall > 0:
                cents += fall
                reason = reason or _reason({k: a for k, a in b.adj.items() if k[1] in PRICE_CARCS})
        if cents > best:
            best, why, price = cents, reason, before
    return best, why, price


class _Cut(NamedTuple):
    """A price an insurer cut the way it cuts a later procedure of a day: what the service is allowed, what it was worth, the insurer."""
    now: int
    price: int
    company: str


def _later_cut(r: Reply, code: str, units: float, now: int, price: int, before: Iterable[Reply] = ()) -> _Cut | str | None:
    """A procedure's price cut under the insurer's reason for a later procedure of the day (59), or to the share it pays one
    (LATER_SHARES): right only where the day holds the first one (_Pass.elsewhere). Said at once ('its own units') where the service is several
    units and the cut leaves the first at its price and the others at half. None for a code no insurer ranks (a visit, an add-on, the laboratory)."""
    from .detect import is_surgical
    price = min(price, r.charge) if r.charge > 0 else price         # (an insurer allows the lesser of its price and the charge)
    if not is_surgical(code) or not 0 < now < price:
        return None
    share, n = now / price, round(units)
    if n >= 2 and abs(share - (n + 1) / (2 * n)) <= 0.02:
        return "its own units"
    # (or under it in an earlier answer of the same payment, which the insurer gave again with other words)
    marked = any(c == LATER_CARC and a > 0 for x in (r, *before) if x is r or (x.company, x.charge, x.paid) == (r.company, r.charge, r.paid) and not x.rev
                 for (_g, c), a in x.adj.items())
    return _Cut(now, price, r.company) if marked or any(abs(share - k) <= 0.02 for k in LATER_SHARES) else None


def _is_later(cut: _Cut, others: Iterable[int]) -> bool:
    """Whether the day's other procedures (what each is worth to the same insurer) make this one a later one: the dearest is paid more than it, and
    a ranking the other way round would owe no more than the owner's floor for a short payment (half of what this one is worth above it)."""
    top = max(others, default=0)
    return top > cut.now and (1 - cut.now / cut.price) * (cut.price - top) < max(SHORT_MIN_CENTS, SHORT_MIN_SHARE * cut.price)


def _off(parts: dict, k: str, money: int) -> int:
    """Take up to `money` off one place of a service (a number, or reasons with their amounts, the largest first): what is
    left of the money."""
    v = parts[k]
    if isinstance(v, dict):
        for key in sorted(v, key=lambda x: (-v[x], x)):
            if money <= 0:
                break
            t = min(money, max(0, v[key]))
            v[key] -= t
            money -= t
        return money
    t = min(money, max(0, v))
    parts[k] = v - t
    return money - t


def _sum(v: Any) -> int:
    return sum(v.values()) if isinstance(v, dict) else int(v)


# what a further payment of the same payer goes on first, and one of another payer
SAME_ORDER = ("ref", "put", "price", "u", "share", "nxt", "other", "law")
SHARE_FIRST = ("ref", "put", "share", "nxt", "price", "u", "other", "law")
NEXT_ORDER = ("share", "nxt", "put", "other", "ref", "price", "u", "law")


class Service:
    """A service of a bill (a day and a code) read from every answer to it (the design's 'How one service is read')."""
    __slots__ = ("key", "replies", "base", "charge", "again", "again_undone", "parts", "kept", "by_next", "taken", "taken_by", "taken_on",
                 "unfiled", "over_same", "over_next", "copies", "plb", "notice", "zero", "units", "allowed", "off", "short",
                 "short_why", "asked_next", "tks", "last_paid", "refused", "nxt_best", "lowered", "low_why", "low_next", "low_from", "alone",
                 "lks", "told", "cuts", "next_took", "next_took_on", "next_took_by", "whole")

    def __init__(self, key: tuple, replies: list[Reply]):
        self.key, self.replies = key, replies
        self.base: Reply | None = None
        self.charge = self.kept = self.by_next = self.taken = self.unfiled = self.over_same = self.over_next = 0
        self.copies = self.plb = self.notice = self.short = self.refused = 0
        self.taken_by, self.taken_on, self.short_why = "", "", ""
        self.off: dict[str, int] = {}
        self.zero = False
        self.units = 1.0
        self.allowed = 0
        self.asked_next = False
        self.nxt_best: Reply | None = None
        self.tks: tuple = ()
        self.last_paid = ""
        self.lowered, self.low_why = 0, ""
        self.low_from = 0                   # the price the payer had allowed before it lowered it
        self.cuts: dict[str, Any] = {}      # the open part ('short', 'lowered') a later procedure of the day may explain: _later_cut
        self.low_next: tuple[int, str, int] = (0, "", 0)
        # what later payers had paid of the share and hold no more, with no word of theirs on it since: the cents, the newest day one took it,
        # and the answer that had paid. `whole`: the newest day each later payer answered the whole claim, with no service named
        self.next_took, self.next_took_on, self.next_took_by = 0, "", None
        self.whole: dict[str, str] = {}
        self.lks: list = []                 # the remittance lines its answer stands on
        self.told: Reply | None = None      # the refusal of the insurer a later payer's answer only points to
        self.alone: list[Reply] = []        # the reversals of a payment not on file that nothing took the place of

    def mark(self, billed: int | None = None) -> None:
        _undo(self.replies, billed)
        # a remittance that moved no money repeats what another one paid: the same answer delivered again
        for r in self.replies:
            if r.notice and r.paid and any(o is not r and not o.notice and o.company == r.company and o.paid == r.paid
                                           and o.charge == r.charge for o in self.replies):
                r.copy = True

    def read(self, billed: int | None) -> None:
        """Choose the base answer, count the charge once and place every payment. `billed`: EMA's own charge for the service
        (None where EMA does not show it)."""
        _in_turn(self.replies)
        pos = [r for r in self.replies if not r.rev and not r.copy]
        pool = [r for r in pos if not r.gone] or pos or [r for r in self.replies if not r.rev]
        pool = [r for r in pool if r.charge > 0 or r.paid > 0] or pool       # (paid on a line of no charge: its charge is on another one)
        total = sum(r.charge for r in self.replies)
        self.copies = sum(r.paid for r in self.replies if r.copy)
        self.plb = sum(r.plb for r in self.replies)
        # taken back and nothing since: no newer answer of that payer, and no other payer that allowed the service as its first; where the payer had
        # refused the service before that payment, its refusal stands again and holds all of it
        self.alone = [v for v in self.replies if v.alone and v.paid < 0 and not any(
            (p.day >= v.day and (p.company == v.company or (p.st not in LATER_STATUS and p.bag()["level"] == 2)))
            or (p.company == v.company and p.bag()["level"] == 0) for p in pool)]
        if not pool:
            # only reversals are on file: the answers they undo came before the first remittance here
            self.again = self.again_undone = total
            self.parts = _split_empty()
            self.unfiled = -sum(r.paid for r in self.replies if not r.copy)
            return
        base = max(pool, key=_rank)
        bases = [base]
        if billed and billed > base.charge > 0:
            room = billed - base.charge
            for r in sorted((x for x in pool if x is not base), key=_rank, reverse=True):
                if 0 < r.charge <= room and r.ck != base.ck and (r.st in LATER_STATUS) == (base.st in LATER_STATUS) \
                        and not r.bag()["copy_only"]:
                    bases.append(r)
                    room -= r.charge
        self.base = base
        self.lks = [lk for r in bases for lk in r.lks]
        self.charge = sum(r.charge for r in bases)
        self.again = total - self.charge
        self.again_undone = sum(r.charge for r in self.replies if r.rev or r.gone)
        self.units = max(1.0, sum(abs(r.units) for r in bases))
        parts = _split_empty()
        for r in bases:
            b = r.bag()
            for k in ("price", "law", "share", "nxt", "other", "added", "u"):
                parts[k] += b[k]
            for k in ("ref", "put"):
                for x, a in b[k].items():
                    parts[k][x] = parts[k].get(x, 0) + a
        self.parts = parts
        paid_first = sum(r.paid for r in bases)
        own = {r.company for r in bases}
        self._other_said(pool, own)
        later = base.st in LATER_STATUS
        same = nxt = 0
        gone: list[tuple] = []                                  # the takes of later payers' payments: the answer that had paid, its day, its cents
        for r in self.replies:
            if r.copy:
                continue
            if r.alone:
                self.unfiled += -r.paid     # it undid a payment that is not on file, never the answer that came with it
                continue
            of = r.undoes or r              # a reversal is the payer's whose answer it undid
            r.nxt = of.company not in own or (not of.rev and (of.st in LATER_STATUS) != later)
            if r.nxt:
                nxt += r.paid - r.plb
                took = r.plb - r.paid if r.rev else r.plb
                if took > 0 and (of.st in LATER_STATUS or any(c == OTHER_CARC for _g, c in of.adj)):      # (a payment of the share, by its own word)
                    gone.append((of, r.day if r.rev else r.plb_on, took))
            else:
                same += r.paid - r.plb
            # an answer after the base one, or as a later payer: what the next insurer says of the share (a payer that sent
            # the practice to this one first says nothing of it)
            if r.nxt and not r.rev and (r.st in LATER_STATUS or r.day > base.day):
                self.asked_next = True
                if not r.gone and r.charge > 0 and (self.nxt_best is None or _rank(r) > _rank(self.nxt_best)):
                    self.nxt_best = r
        for of, on, took in gone:
            since = lambda day: day > of.day or day >= on       # noqa: B023,E731
            if since(self.whole.get(of.company, "")) or any(since(r.day) and r.nxt and r.company == of.company and r is not of and not r.bag()["copy_only"]
                                                           for r in self.replies if not (r.rev or r.gone or r.copy)):
                continue                                        # (it answered again: the share is what that answer says of it)
            self.next_took += took
            if on >= self.next_took_on:
                self.next_took_on, self.next_took_by = on, of
        more = same - paid_first
        self.kept = paid_first
        if more < 0:
            self.taken = min(max(0, paid_first), -more)
            self.kept -= self.taken
            self.unfiled += -more - self.taken
            self._who_took(own)
        elif more:
            left = more
            # within the share the base answer leaves, the earlier payment is part of the same price: the share is smaller
            for k in (SHARE_FIRST if more <= parts["share"] + parts["nxt"] else SAME_ORDER):
                left = _off(parts, k, left)
            self.kept += more - left
            self.over_same = left
        if not base.gone:
            low, self.low_why, self.low_from = _for_less(self.replies, bases)
            low = min(low - max(0, more), parts["price"])
            if low >= SHORT_MIN_CENTS:
                self.lowered = low
                parts["price"] -= low
        if self.nxt_best is not None and self.nxt_best.company not in own:
            self.low_next = _for_less(self.replies, [self.nxt_best])
        if nxt > 0:
            left = nxt
            for k in NEXT_ORDER:
                left = _off(parts, k, left)
            self.by_next = nxt - left
            self.over_next = left
        elif nxt < 0:
            self.unfiled += -nxt
        # what the payers allowed the service in all: what they paid (or paid and took back), the share they left, the cut
        # the law makes
        self.allowed = self.kept + self.taken + self.by_next + parts["share"] + parts["nxt"] + max(0, parts["law"])
        self.refused = _sum(parts["ref"])
        standing = [r for r in self.replies if r.paid > 0 and not r.copy and not r.gone]
        self.notice = min(self.kept + self.by_next, sum(r.paid - r.plb for r in standing if r.notice))
        self.tks = tuple(sorted({r.tk for r in standing if not r.notice}))
        self.last_paid = max((r.day for r in standing), default="")

    def _other_said(self, pool: list[Reply], own: set) -> None:
        """What a later payer calls another insurer's (reason 23), by that insurer's own answer where it is on file and refused the
        service: a refusal has someone to work it, "another insurer paid or cut it" has nobody (a second insurer's answer rests on the first
        one's payment, and stands after the first one took that payment back and refused the service)."""
        said = [r for r in pool if r.company not in own and r.st not in LATER_STATUS and not r.bag()["copy_only"]]
        if self.parts["other"] <= 0 or not said:
            return
        r = max(said, key=lambda x: (x.day, x.ck))
        for part in ("ref", "put"):
            for why, cents in sorted(r.bag()[part].items()):
                t = min(cents, self.parts["other"])
                if t > 0:
                    self.parts["other"] -= t
                    self.parts[part][why] = self.parts[part].get(why, 0) + t
                    self.told = r

    def _who_took(self, own: set) -> None:
        """How the money of the base answer went back: a reversal, or a payment-level entry naming the claim; and when."""
        took = [r.day for r in self.replies if r.rev and r.paid < 0 and r.company in own]
        self.taken_by = "reversal" if took else "PLB"
        self.taken_on = max(took or [r.plb_on for r in self.replies if r.plb > 0 and r.company in own], default="")

    def next_says(self, left: int) -> tuple[int, int, str]:
        """Of the share still open after every payment: (what the next payer refused, what it says is above its own price
        (nothing due from anyone), the reason of the refusal). What it put on the patient is the patient's, unless it only asks for
        something."""
        r = self.nxt_best
        if r is None or left <= 0:
            return 0, 0, ""
        ref = {k: a for k, a in r.adj.items() if a > 0 and (k[0] != "PR" or k in r.asks) and k[1] not in SHARE_CARCS | PRICE_CARCS | LAW_CARCS
               and k[1] not in (NEXT_CARC, OTHER_CARC)}
        if r.paid == 0 and not r.adj:
            ref = {NO_REASON: r.charge}
        left -= min(left, sum(a for (g, c), a in r.adj.items() if a > 0 and (c in SHARE_CARCS or g == "PR" and c not in PRICE_CARCS and (g, c) not in r.asks)))
        no = min(left, sum(ref.values()))
        price = min(left - no, sum(a for (_g, c), a in r.adj.items() if a > 0 and c in PRICE_CARCS))
        return no, price, _reason(ref) if no else ""

    def places(self) -> dict[str, int]:
        """The places of the account that need nothing but the remittances (the rest: _Bill, with EMA's lines)."""
        p = self.parts
        return {"price": p["price"], "law": p["law"], "added": p["added"], "unexplained": p["u"], "other_insurer": p["other"],
                "refused": _sum(p["ref"]), "put_on_patient": _sum(p["put"]), "taken_back": self.taken, "short": self.short,
                "lowered": self.lowered}


def _split_empty() -> dict:
    return {"price": 0, "law": 0, "share": 0, "nxt": 0, "other": 0, "added": 0, "u": 0, "ref": {}, "put": {}}


# --------------------------------------------------------------------------------------------------- a claim's lines
def _answered_whole(lines: list, sent: list, ema: list) -> set:
    """The claims a later insurer answered as one line under a code that stands for the whole claim (WHOLE_CODES), where we billed no such code:
    the line says what the claim's total came to, for no service of its own."""
    codes: dict[str, set] = defaultdict(set)
    for r in lines:
        codes[r[1]].add(str(r[6] or ""))
    billed = {str(r[10]) for r in sent if r[10]} | {str(r[3]) for r in ema if r[3]}
    return {ck for ck, got in codes.items() if got <= WHOLE_CODES and not got & billed}


def _benefit(parts: list[list], cadj: Iterable[tuple]) -> list[tuple]:
    """A plan that pays a fixed benefit writes what it comes to beyond a line's charge as an added amount (121, negative), and what it paid the patient
    of it as taken off the claim again (100): the same money twice. Taken off the lines it was added to, in place; what is left of the claim's reasons."""
    out = []
    for g, r, a in cadj:
        if r == "100" and a > 0:
            for p in parts:
                more = min(a, -sum(m for _g, q, m in p[4] if q == "121"), max(0, p[3]))
                if more > 0:
                    p[3] -= more
                    p[4] = [*p[4], (next(h for h, q, m in p[4] if q == "121" and m < 0), "121", more)]
                    a -= more
        if a:
            out.append((g, r, a))
    return out


def spread(claim: dict, parts: list[list], cadj: Iterable[tuple]) -> list | None:
    """Put the amounts a payer wrote at the claim's level (`cadj`: (group, reason, cents)) on the claim's lines, in place:
    first where a line's own figures leave a part unexplained, then off the lines' payments, as far as the claim was paid
    less than its lines. Returns the claim's own row [charge, paid, adjustments] with what no line holds (the charge or
    money of the claim beyond its lines', interest, a penalty), None when there is nothing left."""
    own_charge = claim["charge"] - sum(p[2] for p in parts)
    own_paid = claim["paid"] - sum(p[3] for p in parts)
    if not parts:
        return [own_charge, own_paid, list(cadj)]
    loose = [p[2] - p[3] - sum(a for _g, _r, a in p[4]) for p in parts]
    own_adj: list[tuple] = []
    for g, r, a in cadj:
        rest = abs(a)
        sign = 1 if a >= 0 else -1
        for i, p in enumerate(parts):
            if rest <= 0:
                break
            if loose[i] * sign > 0:
                t = min(rest, abs(loose[i]))
                p[4] = list(p[4]) + [(g, r, sign * t)]
                loose[i] -= sign * t
                rest -= t
        if sign > 0 and rest and own_paid < 0:
            for i in sorted(range(len(parts)), key=lambda i: (-parts[i][3], i)):
                p = parts[i]
                t = min(rest, max(0, p[3]), -own_paid)
                if t > 0:
                    p[3] -= t
                    p[4] = list(p[4]) + [(g, r, t)]
                    own_paid += t
                    rest -= t
                if rest <= 0 or own_paid >= 0:
                    break
        if rest:
            own_adj.append((g, r, sign * rest))
    return [own_charge, own_paid, own_adj] if own_charge or own_paid or own_adj else None


# ------------------------------------------------------------------------------------------------------------- the pass
def _by_bill(rows: Iterable[tuple]) -> Iterator[tuple[str, list]]:
    """Rows sorted by their first column, a bill at a time."""
    cur, out = None, []
    for r in rows:
        if r[0] != cur:
            if out:
                yield cur, out
            cur, out = r[0], []
        out.append(r)
    if out:
        yield cur, out


def _together(streams: list[Iterator[tuple[str, list]]]) -> Iterator[tuple[str, list[list]]]:
    """Several streams of bills in one order: (bill, [each stream's rows of it, [] for none])."""
    heads = [next(s, None) for s in streams]
    while True:
        keys = [h[0] for h in heads if h is not None]
        if not keys:
            return
        k = min(keys)
        row: list[list] = []
        for i, h in enumerate(heads):
            if h is not None and h[0] == k:
                row.append(h[1])
                heads[i] = next(streams[i], None)
            else:
                row.append([])
        yield k, row


def _read(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> sqlite3.Cursor:
    """A read whose rows are plain tuples, whatever row factory the store's connection has (half the time and memory)."""
    cur = conn.cursor()
    cur.row_factory = None
    return cur.execute(sql, args)


def _fee(code: str, ref: Any) -> bool:
    """A payment-level entry that is the payer's own fee (as the audit reads one: selfcheck._cov_fees)."""
    return code == "AH" or (code in ("CS", "72", "J1") and "FEE" in str(ref or "").upper())


class _Gap(NamedTuple):
    """An open part no item holds and no row proves settled, as the pass keeps it (the patient's name only to look for the
    same service on another claim: never saved, never shown)."""
    part: str
    group: str
    reason: str
    svc: str
    code: str
    cents: int
    value: int | None
    last: str | None
    bill: str
    who: tuple
    line_key: str | None
    claim_key: str | None
    link: int | None
    twin: int | None
    ema_svc: str | None
    ema: str
    facility: bool
    half: str
    payer: str | None           # whose record of the code speaks for it (stakes.g2211_who), None where no first payer's does
    unseen: str | None = None   # why nothing on file can show the claim's answer (detection's count), None where it can
    cut: _Cut | None = None     # a price cut as a later procedure of the day's, until the day's other procedures are read


class _Tally:
    """[count, cents] by key."""

    def __init__(self) -> None:
        self.d: dict[Any, list] = {}

    def add(self, k: Any, cents: int, n: int = 1) -> None:
        got = self.d.get(k)
        if got is None:
            self.d[k] = [n, int(cents)]
        else:
            got[0] += n
            got[1] += int(cents)

    def cents(self) -> int:
        return sum(v[1] for v in self.d.values())


def account(conn: sqlite3.Connection, today: Any = None, *, tick: Callable[[], None] | None = None) -> dict:
    """The whole account of a store (either kind), read only: {'places', 'open', 'proved', 'gap', 'checks'...} with the gap's
    lines ('gap_lines') keyed by the store's own keys. `tick` is called every few thousand bills (a caller's time budget or
    lease; it may raise to stop the pass)."""
    from . import selfcheck as sc
    t0 = time.time()
    day = sc.today_of(today)
    run = _Pass(conn, day, sc)
    run.load()
    run.stream(tick)
    run.never()
    run.elsewhere()
    run.blind()
    out = run.result()
    out["seconds"] = round(time.time() - t0, 1)
    return out


def _company_of(group: str, name: Any) -> str:
    """The company behind a payer group, as detection's ledger compares payers; within a group that holds many payers, only
    the payer's own name says who."""
    from .detect import LEDGER_COMPANIES, MANY_PAYER_GROUPS, payer_company
    if group in MANY_PAYER_GROUPS or group == "Unknown":
        return " ".join(str(name or "").upper().split())
    co = payer_company(group)
    return LEDGER_COMPANIES.get(co, co)


def _one_company(claims: Iterable[dict]) -> dict[str, str]:
    """The later payers of a bill whose group holds many payers, by the names their remittances print: a supplement answers under its own name and
    under its administrator's (123 of 14,293 claims of three years), and each of its checks takes back what the other one paid. {a name:
    the first name of the same group and place (second, third) on the bill}, for its reversals too. A name that answered as the bill's first
    payer stays itself: that one is no second name of the payer behind it."""
    from .detect import MANY_PAYER_GROUPS
    many = sorted((c for c in claims if not c["old"] and c["group"] in MANY_PAYER_GROUPS), key=lambda c: (c["day"], c["ck"]))
    own = {c["company"] for c in many if c["st"] in ("1", "19")}
    place: dict[tuple, str] = {}
    same: dict[str, str] = {}
    for c in many:
        if c["st"] in LATER_STATUS and c["company"] not in own:
            same.setdefault(c["company"], place.setdefault((c["group"], c["st"] in ("3", "21")), c["company"]))
    return same


class _Pass:
    def __init__(self, conn: sqlite3.Connection, today: str, sc: Any):
        self.conn, self.today, self.sc = conn, today, sc
        from .detect import feed_date
        # an answer is due by the day the remittances on file reach: while no new files arrive, nothing here can show one that came
        self.reach = min(today, feed_date(conn, today) or today)
        self.places, self.years, self.again = _Tally(), _Tally(), _Tally()
        self.checks_t, self.plb_t, self.money = _Tally(), _Tally(), _Tally()
        self.plb_at = _Tally()                   # where the payment-level recoupments, returns and adjustments went
        self.kept_back: set = set()              # the lines whose whole payment an entry took back: no answer of theirs is left
        self.open, self.proved, self.unasked = _Tally(), _Tally(), _Tally()
        self.no_answer = _Tally()
        self.beside_price = _Tally()             # the cuts above the price that a price record could be held against, or not
        self.proved_by = _Tally()                # (part, why, the payer's reason): what the proved reasons rest on
        self.values: dict[tuple, list] = {}      # (part, holder or reason): [value cents, n with no usual price, its charge]
        self.states = Counter()                  # (part, the item's signal, its state): how often
        self.gap: list[_Gap] = []
        self.counts = Counter()
        self.lines_charge = self.lines_paid = self.claims_charge = self.claims_paid = 0
        self.charged = 0                          # the services' charges, each counted once
        self.old = [0, 0, 0]                      # the superseded remittances' claims: count, charges, payments
        self.diff = Counter()
        self._company: dict[tuple, str] = {}
        self._rates: dict[tuple, Any] = {}
        self._dead: dict[tuple, str | None] = {}
        self.answers: dict[tuple, list] = {}      # (payer group, own name, code, year): a first payer's [answers, paid ones]
        self.add_ons: Counter = Counter()         # (payer group, own name, year): its answers to the add-on that the owner's question counts
        self._own: dict[tuple, str] = {}
        self.never_rows: dict[tuple, list] = {}   # the same key: [refused or unanswered services, cents] its record explains
        self.unseen = _Tally()                   # why nothing on file can show a claim's answer: [services, cents]

    # ---------------------------------------------------------------------------------------------- what stays in memory
    def load(self) -> None:
        conn, sc = self.conn, self.sc
        from .claim_verdicts import Book
        self.said = Book(conn)                   # what the last run decided on each claim no payer answered
        self.t: dict[str, tuple] = {}
        self.idx = sc._item_index(conn)
        from .actions import owner_codes
        self.owners = owner_codes(conn)
        self.links = sc._link_bills(conn) if sc._has_table(conn, "ema_lines") else {}
        self.adj: dict[str, list] = {}
        self.cadj: dict[str, list] = {}
        same: dict[tuple, tuple] = {}
        for ck, lk, g, r, a in _read(
                conn, "SELECT claim_key, line_key, group_code, reason_code, COALESCE(amount_cents, 0) FROM adjustments"):
            if not a:
                continue
            x = (str(g or "").strip().upper(), str(r or "").strip().upper() or "none", int(a))
            x = same.setdefault(x, x)
            (self.adj if lk is not None else self.cadj).setdefault(lk if lk is not None else ck, []).append(x)
        del same
        from .states import only_asked
        self.asks = only_asked(conn)
        self._plb()
        self.rate_rows = self._load_rates()
        self.prices = self._load_prices()
        self.usual = sc._usual_rates(conn, None) if sc._has_table(conn, "lines") else {}
        self.tier = ({n: t for n, t in conn.execute("SELECT npi, tier FROM provider_tiers")}
                     if sc._has_table(conn, "provider_tiers") else {})
        self.as_of = (conn.execute("SELECT MAX(as_of) FROM ema_lines").fetchone()[0] or "") if sc._has_table(conn, "ema_lines") else ""
        self.settled_by = sc._add(self.as_of, -SETTLED_WAIT_DAYS) or "" if self.as_of else ""
        self.paper = self._second_in_ema()
        from .medicaid_second import SignUps
        self.ups = SignUps(conn) if sc._has_table(conn, "lines") else None
        turn = sc.meta_get(conn, "ema:turnaround", {}) or {}
        self.turn = (turn.get("groups") or {}) if isinstance(turn, dict) else {}

    def _second_in_ema(self) -> set:
        """The lines on which EMA posted an answer of the second insurer: a payment row of its own (a $0 one too); a line, $0 as well, of a check no
        remittance here carries that paid another line of the visit, from an insurer that is not the first one (EMA may spell its name another way
        on the charge); or what EMA took off for it under a reason of its own (a PR reason is the patient's share, and no answer)."""
        has = lambda t: self.sc._has_table(self.conn, t)      # noqa: E731
        out = set()
        if has("ema_line_payments"):
            out |= set(_read(self.conn, """SELECT DISTINCT y.link, y.svc, y.cpt FROM ema_line_payments y WHERE y.role = 'secondary'
                OR (y.role = 'other' AND COALESCE(y.in_835, 0) = 0
                    AND EXISTS (SELECT 1 FROM ema_line_payments z WHERE z.link = y.link AND z.svc = y.svc AND z.cpt <> y.cpt AND z.check_no = y.check_no
                                AND z.ins_paid > 0)
                    AND NOT EXISTS (SELECT 1 FROM ema_line_payments f WHERE f.link = y.link AND f.role = 'primary' AND f.payer_group = y.payer_group))"""))
        if has("ema_line_reasons") and has("ema_lines"):
            out |= set(_read(self.conn, """SELECT DISTINCT r.link, r.svc, r.cpt FROM ema_line_reasons r
                JOIN ema_lines e ON e.link = r.link AND e.svc = r.svc AND e.cpt = r.cpt
                WHERE COALESCE(r.grp, '') NOT IN ('', 'PR') AND r.payer = e.secondary_payer AND r.payer <> COALESCE(e.primary_payer, '')"""))
        return out

    def _plb(self) -> None:
        """The remittances, and the payment-level entries by the claim each names: {(name, company): [net, takes, last day]}."""
        conn, sc = self.conn, self.sc
        cols = set(sc._cols(conn, "transactions"))
        c = lambda name, other="NULL": name if name in cols else other      # noqa: E731
        plb_sum: dict[str, int] = {}
        took: set[str] = set()
        from .ema_checks import OFFSET_PLB
        rows = (_read(conn, """SELECT transaction_key, upper(COALESCE(reason_code, '')), reference, COALESCE(amount_cents, 0),
                                      payer_name, payment_date, id FROM plb""").fetchall() if sc._has_table(conn, "plb") else [])
        settled, less = returned.claims_of(conn), returned.less_than_said(conn)
        for tk, code, _ref, cents, _p, _d, _id in rows:
            plb_sum[tk] = plb_sum.get(tk, 0) + int(cents)
            if cents > 0 and code in OFFSET_PLB:
                took.add(tk)
        said = dict(_read(conn, "SELECT transaction_key, SUM(COALESCE(paid_cents, 0)) FROM claims GROUP BY 1"))
        for tk, pday, payer, pid, amount, dc, method, old in _read(
                conn, f"""SELECT transaction_key, payment_date, payer_name, payer_id, COALESCE(payment_amount_cents, 0),
                           {c('credit_debit')}, {c('payment_method')}, COALESCE(superseded, 0) FROM transactions"""):
            amount = -int(amount) if str(dc or "").upper() == "D" and int(amount) > 0 else int(amount)
            # a remittance that says it paid and moved no money (its method says so, or a $0 check that no recovery of the
            # payer's emptied); one whose own payments and reversals come to nothing moved what it says
            quiet = (str(method or "").upper() == "NON" or amount == 0) and tk not in took and (said.get(tk) or 0) > 0
            self.t[tk] = (str(pday or "")[:10], payer, pid, amount, quiet, bool(old), plb_sum.get(tk, 0))
        self.named: dict[tuple, list] = {}          # (a name, a company): [the entries' places in self.net, a takeback among them, last day]
        self.words: dict[str, set] = defaultdict(set)
        self.net: list[int | None] = []             # each recoupment, return and adjustment, in cents; None once a claim took it
        self.entry: list[tuple] = []                # beside it, for one below zero: (its reason, its day, what of it moved: _sent_back)
        self.nameless = _Tally()
        for tk, code, ref, cents, payer, pday, pid in rows:
            t = self.t.get(tk)
            if t is None or t[5]:
                continue
            if code not in sc.LEDGER_NET_PLB or _fee(code, ref):
                continue
            if not str(ref or "").strip():
                self.nameless.add("names no claim", int(cents))
                continue
            who = payer or t[1]
            co = self.company(who, None)
            text = str(ref).strip().upper()
            # (one that names no claim is the claim's the last analysis settled it on; a number with Medicare's two digits before it
            # is looked for without them too)
            name = sc._claim_named(text) or (settled.get(pid) or "").upper()
            # (an entry below zero that its own remittance offsets brought no money; a refund the practice sent is none of the payer's)
            came, own = less.get(pid) or (max(0, -int(cents)), 0)
            self.net.append(int(cents) + own)
            if own:
                self.plb_at.add("a refund the practice sent, arrived", -own)
            self.entry.append((code, str(pday or t[0] or "")[:10], came))
            for w in ({name} if name else {y for x in returned.words_of(text) for y in (x, returned.bare(x)) if y}):
                got = self.named.setdefault((w, co), [[], False, ""])
                got[0].append(len(self.net) - 1)
                got[1] = got[1] or code in sc.LEDGER_TAKEBACK_PLB
                got[2] = max(got[2], str(pday or t[0] or "")[:10])
                self.words[w].add(co)
        self.plb_rows = [(code, ref, int(cents), tk) for tk, code, ref, cents, _p, _d, _id in rows
                         if tk in self.t and not self.t[tk][5]]

    def company(self, name: Any, cfi: Any) -> str:
        k = (name, cfi)
        got = self._company.get(k)
        if got is None:
            got = self._company[k] = _company_of(self.sc._group_kind(name, cfi)[0], name)
        return got

    def _load_rates(self) -> dict:
        if not self.sc._has_table(self.conn, "payer_rates"):
            return {}
        return {(g, y, code, tier, pos): (int(mode), int(n or 0), float(sh or 0)) for g, y, code, tier, pos, mode, n, sh in _read(
            self.conn, "SELECT payer_group, year, code, tier, pos_class, mode_cents, n, mode_share FROM payer_rates WHERE mode_cents > 0")}

    def _load_prices(self) -> dict[int, int]:
        """What the plan behind a line pays for it, by the insurer map: that plan's price for the code, the part of the service,
        the place and the type of clinician on the day of service (insurer_map.price_on), for all the line's units. {hash of
        the line's key: cents; 0 where the plan has no one price then; -1 where no full price can be read on the line (a later
        procedure of its claim, a modifier with its own price)}. Empty where no map was made: nothing is called short then."""
        from . import insurer_map as im
        if not im.info(self.conn):
            return {}
        out: dict[int, int] = {}
        cells = {r[0]: r[1:] for r in _read(self.conn, "SELECT cell_id, price_year, price_cents, price_from, last_cents, moved_month, "
                                                       "moved_from_cents FROM imap_cells")}
        self.federal = {hash(r[0]) for r in _read(self.conn, """SELECT l.line_key FROM imap_lines l JOIN imap_cells c ON c.cell_id = l.cell_id
                                                                JOIN imap_plans p ON p.plan_id = c.plan_id WHERE p.lob = 'fep'""")}
        for cell, lk, day, units, priced in _read(self.conn, "SELECT cell_id, line_key, day, units, priced FROM imap_lines"):
            c = cells.get(cell)
            out[hash(lk)] = -1 if not priced else (im.price_on(*c, day) or 0) * max(1, int(units or 1)) if c else 0
        return out

    def _whose(self, group: str, name: Any, pid: Any = None) -> str:
        """The payer whose record a first payer's answer belongs to, beside its group (stakes.g2211_who)."""
        k = (group, name, pid)
        got = self._own.get(k)
        if got is None:
            from .stakes import g2211_who
            got = self._own[k] = g2211_who({"payer_group": group, "payer_name": name, "payer_id": pid})[1]
        return got

    def rate(self, r: Reply, code: str, year: str) -> tuple[int | None, bool]:
        """(What the payer usually allows one unit of the code, whether that is its record for the year, clinician type and
        place): the store's own rate table (payer_rates, made by detection), else the middle of the payer's own paid lines
        (selfcheck._usual_rates)."""
        from .codes import pos_class
        k = (r.group, code, year, self.tier.get(r.npi) or "unknown", pos_class(r.pos))
        got = self._rates.get(k)
        if got is None:
            rec = self.rate_rows.get((k[0], year, code, k[3], k[4]))
            if rec and rec[1] >= RATE_MIN_LINES and rec[2] >= 0.5:
                got = (rec[0], True)
            else:
                u = self.usual.get((r.group, code))
                got = (int(u) if u else None, False)
            self._rates[k] = got
        return got

    # ------------------------------------------------------------------------------------------------ the streams, by bill
    def stream(self, tick: Callable[[], None] | None) -> None:
        conn, sc = self.conn, self.sc
        bill_of = sc.bill_of
        links = self.links
        conn.create_function("ed_bill", 2, lambda pcn, ck: bill_of(pcn) or f"claim:{ck}", deterministic=True)
        conn.create_function("ed_link", 2, lambda b, lk: b or links.get(int(lk) if lk is not None else -1) or f"link:{lk}")
        ccols = set(sc._cols(conn, "claims"))
        c = lambda name: f"cl.{name}" if name in ccols else "NULL"      # noqa: E731
        streams: list = [
            _by_bill(_read(conn,
                f"""SELECT ed_bill(cl.patient_control_number, cl.claim_key), cl.claim_key, cl.transaction_key, cl.patient_control_number,
                           cl.claim_status_code, COALESCE(cl.charge_cents, 0), COALESCE(cl.paid_cents, 0), {c('claim_filing_indicator')},
                           {c('payer_claim_control_number')}, {c('claim_frequency_code')}, {c('statement_from')}, {c('statement_to')},
                           {c('facility_type_code')}, {c('rendering_provider_npi')}, {c('contract_class')}, {c('patient_last')},
                           {c('patient_first')}, cl.payer_name, cl.payer_id, {c('crossover_carrier_name')}
                    FROM claims cl ORDER BY 1, 2""")),
            _by_bill(_read(conn,
                """SELECT ed_bill(cl.patient_control_number, l.claim_key), l.claim_key, l.line_key, l.service_date, l.service_period_start,
                          l.service_period_end, COALESCE(l.original_procedure_code, l.procedure_code), COALESCE(l.charge_cents, 0),
                          COALESCE(l.paid_cents, 0), COALESCE(NULLIF(l.paid_units, 0), NULLIF(l.original_units, 0), 1), l.modifiers,
                          l.rendering_provider_npi, l.procedure_code
                   FROM lines l LEFT JOIN claims cl ON cl.claim_key = l.claim_key ORDER BY 1, 2, l.line_seq, 3"""))]
        if sc._has_table(conn, "ema_lines"):
            no_835 = "ins_paid_no835" if "ins_paid_no835" in sc._cols(conn, "ema_lines") else "NULL"
            streams.append(_by_bill(_read(conn,
                f"""SELECT ed_link(bill, link), link, substr(svc, 1, 10), cpt, COALESCE(charges, 0), COALESCE(ins_charges, 0),
                          COALESCE(ins_paid, 0), COALESCE(balance, 0), COALESCE(pat_paid_joined, 0), COALESCE(ins_answer_rows, 0),
                          payer_group, payer_kind, primary_payer, secondary_payer, status_class, COALESCE(facility, 0),
                          first_charge_posted, twin_link, plan, denial_first_posted, {no_835}
                   FROM ema_lines ORDER BY 1, 2, 3, 4""")))
        else:
            streams.append(iter(()))
        if sc._has_table(conn, "claims_837") and sc._has_table(conn, "lines_837"):
            have = set(sc._cols(conn, "claims_837"))
            h = lambda name: f"c.{name}" if name in have else "NULL"      # noqa: E731
            streams.append(_by_bill(_read(conn,
                f"""SELECT ed_bill(c.patient_control_number, c.claim_837_key), c.claim_837_key, substr(COALESCE({h('bht_created')}, ''), 1, 10),
                           TRIM(COALESCE({h('frequency_code')}, '')), {h('payer_resp')}, {h('payer_name')}, {h('filing_indicator')},
                           {h('patient_last')}, {h('patient_first')}, substr(COALESCE(l.service_date, c.service_date, ''), 1, 10),
                           l.procedure_code, COALESCE(l.charge_cents, 0), c.patient_control_number
                    FROM claims_837 c LEFT JOIN lines_837 l ON l.claim_837_key = c.claim_837_key ORDER BY 1, 3, 2""")))
        else:
            streams.append(iter(()))
        n = 0
        for bill, (claims, lines, ema, sent) in _together(streams):
            self.bill(bill, claims, lines, ema, sent)
            n += 1
            if tick is not None and n % 5000 == 0:
                tick()
        self.counts["bills"] = n

    # ----------------------------------------------------------------------------------------------------------- one bill
    def bill(self, bill: str, claims: list, lines: list, ema: list, sent: list) -> None:
        cs: dict[str, dict] = {}
        who = ("", "")
        for _b, ck, tk, pcn, st, charge, paid, cfi, icn, freq, s_from, s_to, pos, npi, plan, last, first, cpayer, cpid, onto in claims:
            t = self.t.get(tk)
            if t is None:
                self.diff["claims with no remittance on file"] += int(charge) or int(paid)
                self.counts["orphan_claims"] += 1
                cs[ck] = {"old": True}
                continue
            if t[5]:
                self.old[0] += 1
                self.old[1] += int(charge)
                self.old[2] += int(paid)
                cs[ck] = {"old": True}
                continue
            payer = t[1] or cpayer
            grp, kind = self.sc._group_kind(payer, cfi)
            stmt = s_from if s_from and (s_to or s_from) == s_from else None
            cs[ck] = {"ck": ck, "tk": tk, "day": t[0], "st": str(st or ""), "payer": payer, "cfi": cfi, "pid": t[2] or cpid,
                      "plan": plan, "group": grp, "kind": kind, "company": self.company(payer, cfi), "pcn": str(pcn or "").strip(),
                      "icn": str(icn or "").strip().upper(), "freq": str(freq or "").strip(), "pos": pos, "npi": npi,
                      "charge": int(charge), "paid": int(paid), "notice": t[4], "fwd": bool(str(onto or "").strip()), "old": False, "stmt": str(stmt or "")[:10],
                      "from": str(s_from or "")[:10], "lines": []}
            if last or first:
                who = _name(last, first)
            self.claims_charge += int(charge)
            self.claims_paid += int(paid)
            self.money.add(tk, int(paid), 1)
        self.one = _one_company(cs.values())
        for c in cs.values():
            if not c["old"]:
                c["company"] = self.one.get(c["company"], c["company"])
        misread = _misread(lines, sent, ema)
        whole_only = _answered_whole(lines, sent, ema)
        days: dict[str, set] = defaultdict(set)         # the days the bill holds a code on, by every row that names its own
        for code, day in [*((r[6], _own_day(r)) for r in lines), *((r[10], r[9]) for r in sent), *((r[3], r[2]) for r in ema)]:
            if code and day:
                days[str(code)].add(str(day)[:10])
        for _b, ck, lk, svc, p0, p1, code, charge, paid, units, mods, npi, _answered in lines:
            c = cs.get(ck)
            if c is None:
                self.diff["lines with no claim on file"] += int(charge)
                self.counts["orphan_lines"] += 1
                continue
            adj = self.adj.pop(lk, ())
            if c["old"]:
                self.counts["old_lines"] += 1
                continue
            d = svc or (p0 if p0 and (p1 or p0) == p0 else None)
            if not d:                   # no day of its own: the claim's, but where the bill holds the code on one other day alone
                d = c["stmt"] or c["from"]
                held = days.get(misread.get(lk) or str(code or ""), ())
                d = next(iter(held)) if len(held) == 1 else d
            self.counts["lines"] += 1
            self.lines_charge += int(charge)
            self.lines_paid += int(paid)
            c["lines"].append([str(d or "")[:10], misread.get(lk) or str(code or ""), int(charge), int(paid), adj, float(units or 1), lk, mods, npi or c["npi"]])
        by: dict[tuple, dict[str, Reply]] = {}
        whole: list[tuple[str, Reply]] = []
        for ck, c in cs.items():
            if c["old"]:
                continue
            cadj = self.cadj.get(ck, ())
            if ck in whole_only:
                cadj, c["lines"] = [*cadj, *(a for p in c["lines"] for a in p[4])], []
            own = spread(c, c["lines"], _benefit(c["lines"], cadj))
            for p in c["lines"]:
                got = by.setdefault((p[0], p[1]), {})
                r = got.get(ck)
                if r is None:
                    r = got[ck] = Reply(c)
                r.add(p, self.asks)
            if own is not None:
                if c["lines"]:
                    self._claim_level(c, own)
                else:
                    r = Reply(c)
                    r.add([c["from"], "", own[0], own[1], own[2], 1.0, None, "", c["npi"]], self.asks)
                    whole.append((c["from"], r))
        services: list[Service] = []
        for key, got in by.items():
            rs = _turns(got.values())
            services.append(Service(key, rs))
        if whole:
            services += self._whole(whole, services)
        rows = _ema_rows(ema, self.paper)
        for s in services:
            s.mark(rows[s.key]["charges"] if s.key in rows else None)
        if services:
            self._take_back(bill, services)
            self.kept_back.update(lk for s in services for r in s.replies if r.plb >= r.paid > 0 for lk in r.lks)
        for s in services:
            e = rows.get(s.key)
            s.read(e["charges"] if e else None)
        facility = (any(self.sc.is_facility(c["pcn"]) for c in cs.values() if not c["old"]) or any(e["facility"] for e in rows.values())
                    or any(self.sc.is_facility(r[12]) for r in sent))
        ctx = {"bill": bill, "who": who, "facility": facility, "rows": rows, "sent": sent, "services": services,
               "cancelled": _cancelled(cs.values(), sent)}
        if services:
            self._place(ctx)
        if rows or sent:
            self._unanswered(ctx)

    def _claim_level(self, c: dict, own: list) -> None:
        """What a claim holds that none of its lines does: a charge its lines do not add up to, money paid or kept at the
        claim's own level (interest, a bonus, a penalty)."""
        charge, paid, adj = own
        self.counts["claim_rows"] += 1
        off = charge - paid - sum(a for _g, _r, a in adj)
        if off:
            self.checks_t.add("claims_off", abs(off))
        self.places.add("claim_level", charge)
        self.years.add(((c["from"] or c["day"])[:4], "claim_level"), charge)
        if paid:
            self.checks_t.add("paid_claim_level", paid)

    def _whole(self, whole: list[tuple[str, Reply]], services: list[Service]) -> list[Service]:
        """The claims answered with no service line. Where the bill's services are answered line by line as well, such an
        answer is another answer to them (its charge is counted there, its money goes to the services it was for:
        _whole_money); else the claim is a service of its own, with no code."""
        by_line = sum(max((r.charge for r in s.replies if not r.rev), default=0) for s in services)
        if services and by_line >= max(abs(r.charge) for _d, r in whole):
            for r in _turns(r for _d, r in whole):
                self.again.add("whole", r.charge)
                if r.st in LATER_STATUS and not r.rev and not r.bag()["copy_only"]:
                    for s in services:
                        s.whole[r.company] = max(s.whole.get(r.company, ""), r.day)
                if r.paid:
                    self._whole_money(r, services)
            return []
        by: dict[str, list] = defaultdict(list)
        for d, r in whole:
            by[d].append(r)
        return [Service((d, ""), _turns(rs)) for d, rs in sorted(by.items())]

    def _whole_money(self, r: Reply, services: list[Service]) -> None:
        """A claim's payment (or its reversal) sent with no service line, on the bill's services: a payment on what their
        charges have room for, a reversal off what the same payer paid them, the largest first; the rest on the largest. A later
        payer's payment is for the shares the first one left: on those it does not hold yet, where there are any (one of its very amount first)."""
        left = abs(r.paid)
        room = {s.key: self._share_to_pay(s, r) for s in services} if r.paid > 0 and r.st in LATER_STATUS else {}
        order = sorted(services, key=lambda s: (room[s.key] != left, -room[s.key], s.key)) if any(room.values()) else []
        for s in services if not order else ():
            if r.paid < 0:
                room[s.key] = sum(q.paid for q in s.replies if q.company == r.company)
            else:
                room[s.key] = max((q.charge for q in s.replies if not q.rev), default=0) - sum(q.paid for q in s.replies)
        order = order or sorted(services, key=lambda s: (-room[s.key], s.key))
        for i, s in enumerate(order):
            t = min(left, max(0, room[s.key]))
            if i == len(order) - 1 or t <= 0:
                s, t = (order[0] if t <= 0 else s), left
            q = Reply.of(r, t if r.paid > 0 else -t)
            s.replies.append(q)
            left -= t
            if left <= 0:
                break
        self.counts["whole_moved"] += 1

    @staticmethod
    def _share_to_pay(s: Service, r: Reply) -> int:
        """What the first payer's newest answer leaves of a service to the next one, less what the payer of `r` holds of it."""
        first = max((q for q in s.replies if not q.rev and q.st not in LATER_STATUS and q.company != r.company and q.bag()["level"] == 2),
                    key=lambda q: (q.day, q.ck), default=None)
        return max(0, first.bag()["share"] + first.bag()["nxt"] - sum(q.paid for q in s.replies if q.company == r.company)) if first else 0

    def _take_back(self, bill: str, services: list[Service]) -> None:
        """What payment-level entries naming the bill's claims took back from their payments (Reply.plb): one company's entries of a
        claim net, whether they name it by our claim id or by a number the insurer gave it (each new answer of Medicare's has a
        number of its own); what the claim's own reversals already took is not taken again; of the payments dated on or
        before the entry, the ones its amount names (_taken_of)."""
        if not self.named:
            return
        names: dict[str, set] = defaultdict(set)        # a claim (or the bill, where a reference names several of it) -> its names
        for s in services:
            for r in s.replies:
                names[r.pcn.upper() or r.icn] |= {w for w in (r.pcn.upper(), r.icn) if w and w in self.words}
        if bill.upper() in self.words:
            names[bill.upper()].add(bill.upper())
        for claim in sorted(names):
            said: dict[str, set] = defaultdict(set)             # a company -> the names its entries of the claim print (_one_company)
            for co in {co for w in names[claim] for co in self.words[w]}:
                said[self.one.get(co, co)].add(co)
            for co in sorted(said):
                its = [self.named[(w, x)] for w in sorted(names[claim]) for x in sorted(said[co]) if (w, x) in self.named]
                ids = sorted({i for got in its for i in got[0] if self.net[i] is not None})
                if not ids:
                    continue
                takes, last = any(got[1] for got in its), max(got[2] for got in its)
                mine = [r for s in services for r in s.replies if r.company == co and (claim in (r.pcn.upper(), r.icn) or claim == bill.upper())]
                if not mine:
                    continue                    # another payer's claim of the same name: not this one's money
                cents = [self.net[i] or 0 for i in ids]
                for i in ids:
                    self.net[i] = None          # placed here, once
                net = sum(cents)
                given = [self.entry[i] for i in ids if self.entry[i][2] > 0]            # carried forward, or money sent back
                if net < 0:
                    self._sent_back(mine, -net, given, {id(r): s.key for s in services for r in s.replies})
                if net <= 0 or not takes:
                    self.plb_at.add("evens out, or paid back" if net <= 0 else "an adjustment, no recoupment", net, len(cents))
                    continue
                # the balance of a reversal carried forward under the claim's own name is in the net already: only what was carried
                # under another number is the reversal's money taken later
                by = min(net, max(0, sum(-r.paid for r in mine if r.rev and r.paid < 0) - sum(c for code, _day, c in given if code == "FB")))
                self.plb_at.add("of a payment a reversal took back", by, 1 if by else 0)
                left = net - by
                pays = [r for r in mine if r.paid > 0 and not r.gone and not r.copy and not r.rev and r.day <= (last or r.day)]
                for r, take, on in _taken_of(pays, [(c, self.entry[i][1]) for c, i in zip(cents, ids)] if not by and min(cents) > 0 else [(left, last or "")],
                                             left):
                    r.plb += take
                    r.plb_on = max(r.plb_on, on)
                    left -= take
                self.plb_at.add("taken off a payment on file", net - by - left, 1 if net - by - left else 0)
                if left > 0:
                    self.plb_at.add("more than the claim's payments on file", left)

    @staticmethod
    def _sent_back(mine: list[Reply], left: int, given: list[tuple], service: dict[int, tuple]) -> None:
        """What the payer sent back, by an entry on a later check, of a payment it had reversed (Reply.plb below zero on the reversal):
        of the `left` cents a claim's entries leave with the practice, those `given` after the reversal's day (reason, day, cents), never
        a balance only carried forward. The reversals of one claim and day share it where it is all of them, or one of them to the cent.
        A service (`service`: each answer's) reversed again since, whose money has not come, has lost what came before too."""
        revs = [r for r in mine if r.rev and r.paid < 0 and not r.alone and not r.copy]
        gone: set[tuple] = set()
        for pcn, day in sorted({(r.pcn, r.day) for r in revs}, key=lambda k: (k[1], k[0]), reverse=True):
            its = [r for r in revs if (r.pcn, r.day) == (pcn, day) and service[id(r)] not in gone]
            back = min(left, sum(c for code, on, c in given if code != "FB" and on > day)) if its else 0
            if back >= -sum(r.paid for r in its):
                for r in its:
                    r.plb = r.paid
            elif back > 0:
                one = its if len(its) == 1 else [r for r in its if -r.paid == back]
                if len(one) == 1:
                    one[0].plb = -back
            gone |= {service[id(r)] for r in its if r.plb == 0}
            left += sum(r.plb for r in its)

    # ------------------------------------------------------------------------------------------- the places, with EMA's lines
    def _place(self, x: dict) -> None:
        rows = x["rows"]
        services: list[Service] = x["services"]
        spare = {k: max(0, e["ins_paid"]) for k, e in rows.items()}      # EMA's insurer money, by line, not yet matched
        want: dict[tuple, int] = {}
        for s in services:
            money = s.kept + s.by_next + s.over_same + s.over_next - s.notice
            t = min(max(0, money), spare.get(s.key, 0))
            if t:
                spare[s.key] -= t
            want[s.key] = max(0, money) - t
        # posted on another line of the bill: a claim's payment put on one line
        for s in services:
            for k in sorted(spare):
                if want[s.key] <= 0:
                    break
                if spare[k] > 0 and k != s.key and k not in want:
                    t = min(want[s.key], spare[k])
                    spare[k] -= t
                    want[s.key] -= t
        for s in services:
            for k in sorted(spare):
                if want[s.key] <= 0:
                    break
                if spare[k] > 0 and k != s.key and want.get(k, 0) == 0:
                    t = min(want[s.key], spare[k])
                    spare[k] -= t
                    want[s.key] -= t
        for s in services:
            self._one(x, s, rows, spare, want[s.key])

    def _one(self, x: dict, s: Service, rows: dict, spare: dict, unposted: int) -> None:
        """One service: its places, its charge and money in the account, its open parts to the holders."""
        e = rows.get(s.key)
        p = s.parts
        put = _sum(p["put"])
        year = (s.key[0] or (s.base.day if s.base else ""))[:4] or "none"
        add: dict[str, int] = {}
        paid = s.kept + s.by_next
        in_charge = paid - s.notice                         # (what was paid beyond the charge has its own rows)
        over = s.over_same + s.over_next
        open_paid = min(in_charge, unposted)                # the unposted money, on the charge first
        if s.notice:
            add["paid_notice"] = s.notice
        silent = not rows
        if in_charge > 0:
            if silent:
                add["paid_ema_silent"] = in_charge
            else:
                add["paid_posted"] = in_charge - open_paid
                if open_paid:
                    new = not self.settled_by or s.last_paid > self.settled_by
                    add["paid_too_new" if new else "paid_not_posted"] = open_paid
        if over:
            self.checks_t.add("over_same" if s.over_same else "over_next", over)
        # EMA's insurer money no remittance holds: another insurer's paper payment, or one before the files here
        if e and spare.get(s.key, 0) > 0:
            left = spare[s.key]
            if s.plb > 0 or any(r.rev and r.paid < 0 and not r.alone and not r.copy for r in s.replies):
                # money of this service went back: EMA still shows the payment where it posted the remittance that said it, and not
                # the entry or the reversal that took it, or a payment that came with an entry holding it back. Paid on paper is
                # only what stands on a check with no remittance on file
                left = min(left, max(0, e["no_835"])) if e["no_835"] is not None else max(0, left - max(0, s.plb))
            free = left
            for k in ("other", "share", "nxt", "put", "ref"):
                left = _off(p, k, left)
            back = min(left, s.taken)
            s.taken -= back
            left -= back
            add["paid_on_paper"] = free - left
        if e and e["pat_paid"] > 0:
            left = e["pat_paid"]
            for k in ("share", "nxt", "put", "ref"):
                left = _off(p, k, left)
            if left != e["pat_paid"]:
                add["patient_paid"] = e["pat_paid"] - left
        share = p["share"] + p["nxt"]
        # a later payer had paid it, and took its money back: nobody has paid that part (but where EMA closed the line with a payment that stands on
        # no remittance, which paid it)
        on_paper = e is not None and e["balance"] <= 0 and bool(add.get("paid_on_paper"))
        back = min(max(0, share), s.next_took) if not on_paper else 0
        if back:
            add["share_taken"] = back
            share -= back
        # (nor does its refusal of a copy, where EMA closed the line with such a payment: that is its answer, and the copy's says only so)
        said_no, priced, no_why = (0, 0, "") if on_paper and s.nxt_best is not None and s.nxt_best.bag()["copy_only"] else s.next_says(share)
        share -= said_no + priced
        low = min(priced, s.low_next[0])
        if low >= SHORT_MIN_CENTS:                          # the next payer took its payment back and paid the share again for less
            s.lowered += low
            s.low_why = s.low_why or s.low_next[1]
            priced -= low
        if said_no:
            add["share_refused"] = said_no
        if priced:
            add["share_priced"] = priced
        second = None
        if share:
            if e is None:
                add["share_unknown"] = share
            else:
                # (where the line is closed in EMA and a payment there stands on no remittance, the second insurer paid its part: the rest is closed)
                second = self._second(x, s, e) if share > 0 and not on_paper else None
                if second:
                    add["share_unasked"] = share
                else:
                    still = min(max(0, share), max(0, e["balance"]))
                    if still:
                        add["share_open"] = still
                    if share - still:
                        add["share_closed"] = share - still
        self._short(x, s)
        for k, v in s.places().items():
            if v:
                add[k] = add.get(k, 0) + v
        for k, v in add.items():
            if v:
                self.places.add(k, v)
                self.years.add((year, k), v)
        self.counts["services"] += 1
        self.diff["services"] += s.charge - sum(add.values())
        if p["u"]:
            self.checks_t.add("services_off_less" if p["u"] > 0 else "services_off_more", abs(p["u"]))
        self.diff["money"] += sum(r.paid for r in s.replies) - (paid + over + s.copies + s.plb - s.unfiled)
        self.again.add("undone", s.again_undone)
        self.again.add("again", s.again - s.again_undone)
        if s.copies:
            self.checks_t.add("copies", s.copies)
        if s.plb:
            self.checks_t.add("plb_taken", s.plb)
        if s.unfiled:
            self.checks_t.add("unfiled", -s.unfiled)
        self.years.add((year, "charge"), s.charge)
        self.charged += s.charge
        if s.alone:
            gone = -sum(r.paid for r in s.alone)
            self.checks_t.add("taken_unfiled", gone)
            self._hold(x, s, "taken_unfiled", gone, "its payment is not on file", e)
        if s.base is None:
            return
        b = s.base
        if b.st not in LATER_STATUS and not b.bag()["copy_only"]:
            v = self.answers.setdefault((b.group, self._whose(b.group, b.payer, b.pid), s.key[1], year), [0, 0])
            v[0] += 1
            v[1] += b.bag()["level"] == 2                   # paid, or allowed and left as someone's share
            if s.key[1] == ADD_ON and b.st in ("1", "19"):
                self.add_ons[(b.group, self._whose(b.group, b.payer, b.pid), year)] += 1
        after = b if b.st in LATER_STATUS else s.nxt_best
        if after is not None and not after.bag()["copy_only"]:
            v = self.answers.setdefault((after.group, self._second_whose(after), s.key[1], year), [0, 0])
            v[0] += 1
            v[1] += after.paid > 0
        ref = _sum(p["ref"])
        if ref > 0:
            if b.st not in LATER_STATUS and b.bag()["level"] == 2 and s.allowed > 0:
                # a part of a service it allowed: its price all the same where that is what it pays for it, or a later procedure's share
                want = self._price_of(b, s)
                cut = "its price" if want and want - s.allowed < max(SHORT_MIN_CENTS, SHORT_MIN_SHARE * want) else \
                    _later_cut(b, s.key[1], s.units, s.allowed, s.allowed + ref, s.replies)
                if cut is not None:
                    s.cuts["refused"] = cut
            self._hold(x, s, "refused", ref, _reason(p["ref"]), e)
        if _sum(p["put"]) > 0 and put:
            self._hold(x, s, "put_on_patient", _sum(p["put"]), _reason(p["put"]), e)
        if s.taken > 0:
            self._hold(x, s, "taken_back", s.taken, s.taken_by, e)
        if s.lowered > 0:
            cut = _later_cut(b, s.key[1], s.units, s.allowed, s.low_from) if s.low_from else None
            if cut is not None:
                s.cuts["lowered"] = cut
            self._hold(x, s, "lowered", s.lowered, s.low_why, e)
        if s.short > 0:
            self._hold(x, s, "short", s.short, s.short_why or "below the plan's price", e)
        if said_no:
            self._hold(x, s, "share_refused", said_no, no_why, e)
        if back:
            self._hold(x, s, "share_taken", back, "reversal" if any(r.nxt and r.rev and r.paid < 0 for r in s.replies) else "PLB", e)
        if second:
            self._hold(x, s, "share_unasked", share, second, e)
        if add.get("paid_not_posted"):
            self._hold(x, s, "paid_not_posted", add["paid_not_posted"], "in part" if add.get("paid_posted") else "whole", e)

    def _second(self, x: dict, s: Service, e: dict) -> str | None:
        """What is known of the second insurer EMA names for a line whose share no answer or posting of its settles: 'never
        asked', 'sent on by the first insurer, no answer' or 'claim sent, no answer'. None where there is no second insurer,
        or it answered (an 835, or EMA's own posting of its answer, a $0 one too)."""
        name = str(e["second"] or "").strip()
        if not name or name.lower().startswith(("patient", "self")) or s.asked_next or e["second_paper"]:
            return None
        if s.base is None or s.base.st in LATER_STATUS or s.base.bag()["other"] > 0:
            return None                     # the answer on file is a later payer's own
        seconds = [r for r in x["sent"] if str(r[4] or "").upper() in ("S", "T")]
        if seconds:
            # the insurer took every claim sent to its "second" plan for a copy of the first: EMA lists one plan twice (detect._one_plan_twice)
            on = min((str(r[2] or "")[:10] for r in seconds if self.company(r[5], None) == s.base.company), default="")
            since = [r for r in s.replies if on and r.company == s.base.company and r.ck != s.base.ck and r.day >= on and not r.rev]
            twice = bool(since) and all(r.st not in LATER_STATUS and r.bag()["copy_only"] for r in since)
            # (or its second plan answered that claim as a first insurer does: it paid beside the first plan, and what it left is the patient's)
            mine = [r for r in s.replies if on and r.company == s.base.company and not (r.rev or r.gone or r.copy) and r.bag()["level"] == 2]
            twice = twice or any(a.day <= on < b.day and a.pcn != b.pcn for a in mine for b in mine)
            return None if twice else "claim sent, no answer"
        return "sent on by the first insurer, no answer" if s.base.st in FORWARDED or s.base.fwd else "never asked"

    def _price_of(self, r: Reply, s: Service) -> int | None:
        """What the insurer pays for a service: its plan's own price where the insurer map knows it, else what it usually allows the units."""
        got = [self.prices.get(hash(lk), 0) for lk in s.lks]
        if got and min(got) > 0:
            return sum(got)
        rate, _sure = self.rate(r, s.key[1], s.key[0][:4])
        return int(round(rate * s.units)) if rate else None

    def _short(self, x: dict, s: Service) -> None:
        """The part of an allowed service's price cut that lies under what that very plan pays for it (_load_prices). Never
        held against the payer group's record: one company's plans pay prices far apart."""
        r = s.base
        if r is None or s.parts["price"] <= 0 or r.bag()["level"] != 2 or s.taken or r.st in LATER_STATUS or not s.allowed:
            return
        got = [self.prices.get(hash(lk), 0) for lk in s.lks]
        if not got or min(got) <= 0:                        # nothing to compare with: said, never called right
            self.beside_price.add("own_rule" if got and min(got) < 0 else "no_record", s.parts["price"])
            return
        if all(hash(lk) in self.federal for lk in s.lks) and self._medicares_fee(r, s):
            # by law the federal employees' plan pays no more than Medicare's fee for many of its retired members (5 U.S.C. 8904(b))
            self.beside_price.add("medicares_fee", s.parts["price"])
            return
        self.beside_price.add("compared", s.parts["price"])
        want = sum(got)
        gap = want - s.allowed - s.refused - s.lowered - _sum(r.bag()["put"])      # (what it put on the patient is a part of its own)
        if gap < SHORT_MIN_CENTS or gap < SHORT_MIN_SHARE * want:
            return
        s.short = min(gap, s.parts["price"])
        s.parts["price"] -= s.short
        ratio = s.allowed / want
        mods = set(re.findall(r"[A-Za-z0-9]{2}", str(r.mods or "").upper()))
        cut = _later_cut(r, s.key[1], s.units, s.allowed, want, s.replies)
        if cut is not None:
            s.cuts["short"] = cut
        elif abs(ratio - 0.85) <= 0.01 or abs(ratio - 0.7225) <= 0.01:
            s.short_why = "a PA's or NP's price"
        elif mods & PRICED_MODS:
            s.short_why = "a modifier with its own price"

    def _medicares_fee(self, r: Reply, s: Service) -> bool:
        """Whether a service was allowed Medicare's published fee of its year in either of the practice's states, a cent a unit aside: whole, at a PA's or
        NP's share of it, or at half as a later procedure of the day."""
        from .detect import is_surgical
        from .mpfs import MPFS, medicare_amount
        code, year, n = s.key[1], str(s.key[0])[:4], max(1, round(s.units or 1))
        shares = [1.0] + ([0.85] if (self.tier.get(r.npi) or "unknown") != "physician" else []) + ([0.5] if is_surgical(code) else [])
        fees = {fee for state in MPFS.get(year, {}) for there in (False, True) if (fee := medicare_amount(year, state, code, facility=there))}
        return any(abs(s.allowed - n * fee * k) <= n for fee in fees for k in shares)

    # ------------------------------------------------------------------------------------------------ sent, never answered
    def _unanswered(self, x: dict) -> None:
        """The services EMA billed to an insurer, or a claim file sent, that no remittance of the bill answers."""
        rows, sent = x["rows"], x["sent"]
        answered = {s.key for s in x["services"]}
        by_whole = any(s.key[1] == "" for s in x["services"])
        files: dict[tuple, dict] = {}
        for _b, ck, on, freq, _resp, payer, cfi, last, first, svc, code, charge, _pcn in sent:
            if not code or freq == "8":
                continue
            f = files.setdefault((svc, str(code)), {"by": defaultdict(int), "on": "", "payer": payer, "cfi": cfi, "first": on, "who": ("", "")})
            f["by"][ck] += int(charge)
            if on >= f["on"]:
                f.update(on=on, payer=payer, cfi=cfi)
            f["first"] = min(f["first"] or on, on)
            if last or first:
                f["who"] = _name(last, first)
        loose: Counter = Counter()      # an answer under another code (the same day and charge) or on another day (the same code)
        for s in x["services"]:
            if s.key not in rows and s.key not in files and s.charge:
                loose[(s.key[0], s.charge)] += 1
                loose[(s.key[1], s.charge)] += 1
            elif s.key in files:        # one line at the charges of two services of the day answers both
                for more in {s.charge - was for was in files[s.key]["by"].values()}:
                    if more > 0:
                        loose[(s.key[0], more)] += 1
        for k in sorted(set(rows) | set(files)):
            if k in answered:
                continue
            e, f = rows.get(k), files.get(k)
            if e is not None and e["charges"] > 0 >= e["ins_charges"] and f is None:
                self.no_answer.add("patient_only", e["charges"])
                continue
            charge = e["charges"] if e and e["charges"] > 0 else max(f["by"].values()) if f else 0
            if charge <= 0:
                self.no_answer.add("no_charge", 0)
                continue
            if e is not None and e["charges"] <= 0 and e["balance"] <= 0:       # (billed once, and EMA charges nothing for it now)
                self.no_answer.add("cancelled", charge)
                continue
            if by_whole:
                self.no_answer.add("claim_answered_whole", charge)
                continue
            other = next((q for q in (k[0], k[1]) if loose[(q, charge)] > 0), None)
            if other is not None:
                loose[(other, charge)] -= 1
                self.no_answer.add("answered_other_code" if other == k[0] else "answered_other_day", charge)
                continue
            if e and (e["answers"] > 0 or e["ins_paid"] != 0):
                left = charge - max(e["pat_paid"], 0) if e["balance"] <= 0 else min(charge, e["balance"])
                if e["ins_paid"] > 0 or not e["denied"] or left <= 0:
                    self.no_answer.add("paid_on_paper" if e["ins_paid"] > 0 else "answered_on_paper", charge)
                    continue
                self.no_answer.add("answered_on_paper", charge - left, 1 if charge > left else 0)
                self.no_answer.add("refused_on_paper", left)
                self._hold_paper(x, k, left, charge, e, f)
                continue
            if (e and e["void"]) or self._cancelled(x, k):
                self.no_answer.add("cancelled", charge)
                continue
            if e is not None and f is None and not sent and self._bill_of_visit(e["link"]):
                # EMA's visit names no claim number, and a claim file ties it to one: the service is that bill's, and is judged there, once
                self.no_answer.add("on_its_own_claim", charge)
                continue
            part = "no_answer" if e is None or e["balance"] > 0 else "no_answer_closed"
            left = charge
            if e and e["pat_paid"] > 0:
                t = min(left, e["pat_paid"])
                self.no_answer.add("patient_paid", t)
                left -= t
                if left <= 0:
                    continue
            self.no_answer.add(part, left)
            self._hold_unanswered(x, k, part, left, charge, e, f)

    # ------------------------------------------------------------------------------------------------------- who holds it
    def _entry(self, ln: dict) -> tuple[str | None, str | None, str | None]:
        """(Who holds a line: a state of HOLDERS, the item, its signal), None when no item does."""
        sc = self.sc
        got = sc._line_entries(self.idx, ln)
        best: tuple | None = None
        order = ("work_now", "waiting", "accepted", "done", "cant_check", "expired", "other_item")
        for e in got:
            fid, wk, st, sig, _auto = e
            if wk in sc.LISTED and st in sc.OPEN_STATUSES:
                state = wk
            elif sc._decided(e):
                state = "accepted"
            elif wk == "done" or st == "resolved":
                state = "done"
            elif wk == sc.UNTIL_REPORT:
                state = "cant_check"        # (its answer was due after EMA's reports end: remitwatch.silence)
            elif wk in ("expired", "cant_check"):
                state = wk
            else:
                state = "other_item"
            cand = (order.index(state), str(fid), state, sig)
            if best is None or cand < best:
                best = cand
        return (best[2], best[1], best[3]) if best else (None, None, None)

    def _hold(self, x: dict, s: Service, part: str, cents: int, reason: str, e: dict | None) -> None:
        r = (s.nxt_best if part == "share_refused" else s.next_took_by if part == "share_taken" else s.alone[-1] if part == "taken_unfiled" else
             s.told if part in ("refused", "put_on_patient") and s.told is not None else s.base)
        ln = {"key": "|".join((x["bill"], s.key[0], s.key[1])), "category": AUDIT_KIND[part], "payer_group": r.group}
        if part == "share_refused" or (part == "refused" and r.st in LATER_STATUS):
            ln["category"], ln["second_group"] = "second_payer_denied", r.group
        if part in ("refused", "put_on_patient", "share_refused"):
            ln["denied_on"] = r.day
        elif part == "taken_back":
            ln["taken_on"], ln["paid_on"] = s.taken_on or r.day, r.day
        elif part == "share_taken":
            ln["taken_on"], ln["paid_on"], ln["second_group"] = s.next_took_on or r.day, r.day, r.group
        elif part in ("lowered", "taken_unfiled"):
            ln["taken_on"] = r.day
        elif part == "paid_not_posted":
            ln["tks"] = s.tks
        elif part == "share_unasked":
            ln["second_group"] = self.sc._group_kind(e["second"])[0]
        if s.key[1] == ADD_ON and part in ("refused", "put_on_patient"):
            ln["g2211"] = (r.group, self._whose(r.group, r.payer, r.pid))       # (the owner's question for the payer and year holds it)
        value = self._value(r, s, part, cents)
        later = part in ("share_refused", "share_taken") or (part == "refused" and r.st in LATER_STATUS)
        room = None
        plan = self._medicaid_second(part, r, e, later)
        if (later and r.kind == "medicaid") or (part == "share_unasked" and self.sc._group_kind(e["second"])[1] == "medicaid"):
            room = self._medicaid_room(s, ln["second_group"], e)
            value = None if room is None else min(cents, room)
        self._held(x, ln, part, reason, cents, value, s.key, lambda: self._last_day(r, s, part, reason, e),
                   {"group": r.group, "kind": r.kind, "on": max([r.day, *(str(q[2]) for q in x["sent"])]), "line_key": (r.lks or [None])[0], "claim_key": r.ck, "link": e["link"] if e else None,
                    "charge": abs(r.charge) if part == "taken_unfiled" else s.charge, "why": s.cuts[part] if isinstance(s.cuts.get(part), str) else s.short_why if part == "short" else "",
                    "cut": s.cuts[part] if isinstance(s.cuts.get(part), _Cut) else None, "mods": r.mods, "e": e,
                    "payer": self._second_whose(r) if later else self._whose(r.group, r.payer, r.pid) if part in ("refused", "put_on_patient") else None,
                    "away": bool(plan and self.ups and self.ups.refuses(plan[0], self.ups.who(r.pcn, r.npi), plan[1])),
                    "room": room, "asks": self._another_to_ask(s, r, e) if part == "share_refused" else False, "later": later,
                    "day": r.day, "recoded": part == "refused" and not later and self._recoded(x, s, r),
                    "with": self._goes_with(x, s, r) if part in ("refused", "put_on_patient") and not later else ()})

    def _goes_with(self, x: dict, s: Service, r: Reply) -> list[tuple]:
        """The services whose item is this refused one's too: a claim refused whole under one reason is one claim to send again, and the add-on to a
        visit (G2211) goes with the visit beside it, where that was refused as well."""
        from .rarely_paid import EM_VISITS
        if s.allowed or r.bag()["level"] == 2:
            return []
        why = lambda q: {c for (_g, c), a in q.adj.items() if a > 0}        # noqa: E731
        beside = [(o.key, q) for o in x["services"] if o is not s for q in o.replies if q.ck == r.ck and not q.rev]
        if r.st == "4" and beside and all(q.bag()["level"] != 2 and why(q) & why(r) for _k, q in beside):
            return [k for k, _q in beside]
        return [k for k, q in beside if s.key[1] == ADD_ON and k[0] == s.key[0] and k[1] in EM_VISITS and q.bag()["level"] != 2]

    def _recoded(self, x: dict, s: Service, r: Reply) -> bool:
        """Whether a service the insurer refused whole was billed again under another code of the same kind, and that one it allowed: on the same
        bill, for the same day, in a newer answer whose claim no longer holds the refused code (detect._co45_not_denials)."""
        from .settled import code_family
        if s.allowed or r.bag()["level"] == 2:
            return False
        mine = {q.ck for q in s.replies}
        return any(o.key[0] == s.key[0] and o.key[1] and o.key[1] != s.key[1] and code_family(o.key[1]) == code_family(s.key[1])
                   and o.base is not None and o.base.company == r.company and o.base.bag()["level"] == 2 and not o.taken
                   and o.base.day >= r.day and o.base.ck not in mine for o in x["services"])

    def _medicaid_second(self, part: str, r: Reply, e: dict | None, later: bool) -> tuple[str, str | None] | None:
        """(the Medicaid plan a share waits for or was refused by, EMA's name for it); None for any other insurer's."""
        from .ema_reports import medicaid_group, medicaid_payer
        from .medicaid_second import medicaids_alone
        name = str(e["second"] or "") if e else ""
        plan = medicaid_group(self.conn, name) if name and medicaid_payer(self.conn, name) else None
        if part == "share_unasked":
            if not plan and r.fwd and (name := medicaids_alone(self.conn, r.lks)):
                plan = medicaid_group(self.conn, name)          # (whatever other insurer EMA lists)
            return (plan, name) if plan else None
        return (r.group, name if plan == r.group else None) if later and r.kind == "medicaid" else None

    def _another_to_ask(self, s: Service, r: Reply, e: dict | None) -> bool:
        """Whether EMA names another second insurer than the one that refused a share (and than the first payer)."""
        name = str((e or {}).get("second") or "").strip()
        if not name or name.lower().startswith(("patient", "self")):
            return False
        return self.sc._group_kind(name)[0] not in (r.group, s.base.group if s.base else None)

    def _hold_unanswered(self, x: dict, k: tuple, part: str, cents: int, charge: int, e: dict | None, f: dict | None) -> None:
        payer, cfi = (e["payer"], None) if e and e["payer"] else (f["payer"], f["cfi"]) if f else (None, None)
        group = e["group"] if e and e["group"] else self.sc._group_kind(payer, cfi)[0]
        kind = e["kind"] if e and e["group"] else self.sc._group_kind(payer, cfi)[1]
        ln = {"key": "|".join((x["bill"], k[0], k[1])), "category": AUDIT_KIND[part], "payer_group": group}
        usual = self.usual.get((group, k[1]))
        value = min(cents, int(usual)) if usual else None
        first = (f["first"] if f and f["first"] else None) or (e["first_charge"] if e else None)
        reason = "sent, no answer" if f else "billed in EMA, no claim file"
        # what detection decided on the claim: found by its bill, else by EMA's claim. Nothing is judged a second time here; a
        # claim with no decision is one nothing judged, and says so
        said = self.said.of(x["bill"], e["link"] if e else None, k)
        if said is not None:
            reason = SAID_WORDS.get(said.verdict, reason)
        elif x["services"]:
            reason = SAID_WORDS["answered"]
        elif self.said.on:
            reason = f"nothing judged it: {reason}"

        def last_day() -> str | None:
            from .ema_checks import never_answered_dates
            return never_answered_dates(group, kind, k[0] or None, payer, first, None, plan=e["plan"] if e else None)["last"]
        self._held(x, ln, part, reason, cents, value, k, last_day,
                   {"group": group, "line_key": None, "claim_key": None, "link": e["link"] if e else None, "charge": charge, "why": "", "e": e, "sent": (f or {}).get("on") or None, "first": first, "who": (f or {}).get("who"),
                    "kind": kind, "twin": e["twin"] if e else None, "payer": self._whose(group, payer), "said": said})

    def _bill_of_visit(self, link: int | None) -> str:
        """The bill we sent for an EMA visit that names no claim number: the claim files tie the two together (claim_numbers.by_link)."""
        from . import claim_numbers
        number = claim_numbers.by_link(self.conn, [link]).get(link) if link is not None else None
        return self.sc.bill_of(number) if number else ""

    def _hold_paper(self, x: dict, k: tuple, cents: int, charge: int, e: dict, f: dict | None) -> None:
        """A service EMA's postings show refused, with no remittance on file: an item of the denial, or the gap, with the
        reason EMA posted for most of it."""
        got = (_read(self.conn, "SELECT COALESCE(grp, ''), COALESCE(code, '') FROM ema_line_reasons WHERE link = ? AND svc = ? AND cpt = ? "
                                "ORDER BY COALESCE(noncontractual, 0) DESC, COALESCE(contractual, 0) DESC, grp, code LIMIT 1",
                     (e["link"], e["svc"], k[1])).fetchone() if self.sc._has_table(self.conn, "ema_line_reasons") else None)
        reason = f"{got[0]}-{got[1]}".strip("-") if got else "no reason given"
        group, kind, day = e["group"] or "Unknown", e["kind"], str(e["denied"])[:10]
        ln = {"key": "|".join((x["bill"], k[0], k[1])), "category": AUDIT_KIND["refused_on_paper"], "payer_group": group, "denied_on": day}
        if k[1] == ADD_ON:
            ln["g2211"] = (group, self._whose(group, e["payer"]))
        usual = self.usual.get((group, k[1]))
        self._held(x, ln, "refused_on_paper", reason, cents, min(cents, int(usual)) if usual else None, k,
                   lambda: self.sc._appeal_end(group, kind, day, k[0] or None, taken_back=False, today=self.today,
                                               **self.sc._rule_facts(plan=e["plan"], payer_name=e["payer"], payer_id=None, cfi=None,
                                                                     carc=reason.split("-")[-1] if "-" in reason else None, paid=None)),
                   {"group": group, "kind": kind, "line_key": None, "claim_key": None, "link": e["link"], "charge": charge, "why": "", "e": e,
                    "who": (f or {}).get("who") or ("", ""), "payer": self._whose(group, e["payer"])})

    def _value(self, r: Reply, s: Service, part: str, cents: int) -> int | None:
        """What an open part is worth at what the payer usually allows the code: never more than the part. None when the
        store has no usual price for it (said apart, never $0)."""
        if part in ("short", "share_unasked", "share_refused", "paid_not_posted", *TAKEN_PARTS):
            return cents
        rate, _sure = self.rate(r, s.key[1], s.key[0][:4])
        if not rate:
            return None
        return max(0, min(cents, int(round(rate * s.units)) - s.allowed))

    def _second_whose(self, r: Reply) -> str:
        own = self._whose(r.group, r.payer, r.pid)
        return f"{AS_SECOND}: {own}" if own else AS_SECOND

    def _medicaid_room(self, s: Service, group: str, e: dict | None) -> int | None:
        """What Medicaid, as a later payer, can still owe of a service: its own usual payment for the units, less what every
        payer paid (the answer key's R3, as the audit and detection read it). None where its usual payment is not known."""
        usual = self.usual.get((group, s.key[1]))
        return max(0, int(usual * s.units) - max(s.kept + s.by_next, e["ins_paid"] if e else 0)) if usual else None

    def _held(self, x: dict, ln: dict, part: str, reason: str, cents: int, value: int | None, key: tuple,
              last_day: Callable[[], str | None], m: dict) -> None:
        state, fid, sig = self._entry(ln)
        if state is None and part == "lowered":             # a short payment's item asks for the same money
            state, fid, sig = self._entry(dict(ln, category=AUDIT_KIND["short"]))
        for also in ("share_refused", "share_unasked") if state is None and part == "share_taken" else ():
            # (so does that insurer's refusal since, and the item that sends it the first one's new answer)
            state, fid, sig = (state, fid, sig) if state is not None else self._entry(dict(ln, category=AUDIT_KIND[also]))
        for k in m.get("with") or () if state is None else ():
            state, fid, sig = self._entry(dict(ln, key="|".join((x["bill"], *k))))
            if state is not None:
                break
        if state is None and key[1] in self.owners and part != "paid_not_posted":
            state, sig = "accepted", "owner's rule for the code"
        if state is not None:
            self.open.add((part, state), cents)
            self.states[(part, sig, state)] += 1
            self._worth((part, state), value, cents)
            return
        why = self._proved(x, part, reason, cents, key, m)
        if why is None and part != "paid_not_posted" and min(cents, cents if value is None else value) < SHORT_MIN_CENTS:
            why = "under_a_dollar"
        if why is not None:
            self.proved.add((part, why), cents)
            self.proved_by.add((part, why, reason), cents)
            self._worth((part, why), value, cents)
            return
        # dated now, and kept as a small row of its own: nothing of the bill stays in memory with it
        try:
            last = last_day()
        except Exception as exc:          # noqa: BLE001  (a rule that cannot date the line: its deadline is not known)
            self.sc._caught(exc, "every_dollar_deadline")
            last = None
        e = m["e"]
        self.gap.append(_Gap(part, m["group"], reason, key[0], key[1], int(cents), value, last, x["bill"],
                             x["who"] if any(x["who"]) else (m.get("who") or ("", "")), m["line_key"], m["claim_key"], m["link"],
                             e["twin"] if e else None, e["svc"] if e else None,
                             "not in EMA" if not e else "closed in EMA" if e["balance"] <= 0 else "open in EMA",
                             bool(x["facility"]), _half(m.get("mods")), m.get("payer"),
                             m["said"].why if m.get("said") is not None and m["said"].verdict == "unseen" else
                             CENTER if x["facility"] and part in NEVER_ANSWERED else None, m.get("cut")))

    def _cancelled(self, x: dict, key: tuple, part: str = "") -> bool:
        """Whether the practice cancelled the claim and is done with the service: EMA charges it no more, or another claim took its place
        (remitwatch.cancelled). One it still charges, with nothing billed in its place, is money nobody has asked for."""
        from . import cancelled
        return bool(x["cancelled"]) and not cancelled.bare(self.conn, x["bill"], key[1], key[0], part)

    def _worth(self, k: tuple, value: int | None, cents: int) -> None:
        v = self.values.setdefault(k, [0, 0, 0])
        if value is None:
            v[1] += 1
            v[2] += cents
        else:
            v[0] += value

    def _proved(self, x: dict, part: str, reason: str, cents: int, key: tuple, m: dict) -> str | None:
        """A reason that needs no item, proved by the bill's own rows (PROVED); None when there is none."""
        if m["charge"] <= self.sc.TOKEN_CHARGE_CENTS or TRACKING.match(key[1]) or key[1] in NO_FEE_CODES or reason.endswith("-246"):
            return "no_charge"
        if part in ("refused", "put_on_patient", "refused_on_paper", "taken_back", "share_taken", *NEVER_ANSWERED) and ((m["e"] and m["e"]["void"]) or self._cancelled(
                x, key, _half(m.get("mods")))):
            return "cancelled"
        if part == "put_on_patient":
            from .on_patient import REFERRALS, kind
            code = reason.split("-")[-1]
            # the owner's decision 2 (26 Nov 2026): the patient is billed for these; never a Medicaid member for a referral
            return "patient_side" if kind(code) == "refused" and not (code in REFERRALS and m["kind"] == "medicaid") else None
        if key[1] == ADD_ON and part in ("refused", "refused_on_paper", "taken_back") and m["kind"] in ("medicare", "medicare_advantage") and self._beside_25(
                x, key[0], m["link"]):
            return "visit_with_25"
        if m.get("away"):
            return "not_enrolled"
        if m.get("room") == 0:
            return "medicaid_rate"
        if part == "share_refused" and m["kind"] != "medicaid" and not m["asks"]:
            # the first payer made it the patient's share, and the second one's plan does not cover it: the patient's
            from .archive_rules import COB_CARCS, NOT_ITS_CARCS
            if reason.split("-")[-1] in (NOT_ITS_CARCS | SECOND_NOT_COVERED) - COB_CARCS - self.sc.STILL_TO_BILL_CARCS:
                return "patient_side"
        if part in ("short", "lowered", "refused") and m["why"]:
            return "price_rule"
        if part == "refused" and m.get("later") and reason.split("-")[-1] in PRICE_CARCS and m["e"] and m["e"]["ins_paid"] > 0 >= m["e"]["balance"]:
            return "nothing_owed"           # a second insurer's write-down; the first one's remittance never came, EMA holds what it paid
        if part == "share_unasked" and reason != "never asked" and (self.sc._add(m["on"], SECOND_WAIT_DAYS) or "") > self.reach:
            return "not_due"
        if part in ("refused", "share_refused", "taken_back", "share_taken") and m.get("day"):
            from .ema_checks import sent_due
            again = max((str(q[2] or "")[:10] for q in x["sent"] if (str(q[9] or "")[:10], str(q[10] or "")) == key and str(q[3]) != "8"), default="")
            if again > m["day"] and (sent_due(self.turn, m["group"], key[0] or None, again) or "") > self.reach:
                return "not_due"            # billed again since, to this insurer or to the one that pays first: the new answer is not due yet
        if m.get("recoded"):
            return "another_bill"
        if part in NEVER_ANSWERED:
            if m["e"] is None and self._answered_by_visit(x["bill"], key):
                return "answered_in_ema"
            if m.get("said") is not None:
                return SAID.get(m["said"].verdict)
            from .ema_checks import g8_due, sent_due
            due = (sent_due(self.turn, m["group"], key[0] or None, m["sent"]) if m.get("sent")
                   else g8_due(self.turn, m["group"], m["first"])[1]) if (m.get("sent") or m.get("first")) else None
            if due and due > self.reach:
                return "not_due"
        return None

    def _answered_by_visit(self, bill: str, key: tuple) -> bool:
        """Whether EMA's own line of a service carries the payer's answer and leaves nothing with it, where the visit has no claim number there:
        the visit is the one the claim file names (claim_numbers.links_of)."""
        from . import claim_numbers
        links = sorted(claim_numbers.links_of(self.conn, bill)) if bill and self.sc._has_table(self.conn, "ema_lines") else []
        return any((paid > 0 or answers > 0) and (not refused or left <= 0) for link in links for paid, answers, refused, left in _read(
            self.conn, """SELECT COALESCE(ins_paid, 0), COALESCE(ins_answer_rows, 0), denial_first_posted, COALESCE(balance, 0) FROM ema_lines
                          WHERE link = ? AND svc = ? AND cpt = ? AND COALESCE(facility, 0) = 0""", (link, *key)))

    def _beside_25(self, x: dict, day: str, link: int | None = None) -> bool:
        """Whether the day's visit on the bill carries modifier 25: by its answers, else by the claim as we sent it (the one the claim files tie
        to EMA's visit, where EMA names no claim number)."""
        from .rarely_paid import EM_VISITS
        mods = [s.base.mods for s in x["services"] if s.key[0] == day and s.key[1] in EM_VISITS and s.base is not None]
        for bill in (x["bill"], self._bill_of_visit(link)) if not mods and self.sc._has_table(self.conn, "lines_837") else ():
            if mods or not bill:
                continue
            mods = [r[0] for r in _read(self.conn, f"""SELECT modifiers FROM lines_837 WHERE patient_control_number BETWEEN ? AND ? AND service_date = ?
                                                       AND procedure_code IN ({','.join('?' * len(EM_VISITS))})""",
                                        (bill, bill + "~", day, *sorted(EM_VISITS)))]
        return any("25" in re.findall(r"[A-Z0-9]{2}", str(m or "").upper()) for m in mods)

    def _last_day(self, r: Reply, s: Service, part: str, reason: str, e: dict | None) -> str | None:
        """The last day an open part can still be worked, by the same window rules the audit and the items use."""
        sc = self.sc
        if part == "paid_not_posted":
            return "none"
        if part == "share_unasked":
            return sc._second_end(self.conn, str(e["second"]), s.key[0] or None, r.day, r.group,
                                  had_on=r.day if r.fwd or r.st in FORWARDED else None, today=self.today)
        facts = sc._rule_facts(plan=r.plan, payer_name=r.payer, payer_id=r.pid, cfi=r.cfi,
                               carc=reason.split("-")[-1] if "-" in reason else None, paid=part in ("short", *TAKEN_PARTS) or None)
        on = (s.taken_on if part == "taken_back" else s.next_took_on if part == "share_taken" else "") or r.day
        k = (r.group, r.kind, on, s.key[0], part in TAKEN_PARTS, tuple(sorted(facts.items())))
        if k not in self._dead:
            if len(self._dead) > 200_000:
                self._dead.clear()
            self._dead[k] = sc._appeal_end(r.group, r.kind, on, s.key[0] or None, taken_back=part in TAKEN_PARTS, today=self.today, **facts)
        return self._dead[k]

    # ------------------------------------------------------------------------------------------- a code the payer never pays
    def never(self) -> None:
        """The gap's refusals, and claims never answered, of a code their payer never pays by its own answers that year
        (rarely_paid.is_never): worth nothing, with the counts as the proof (never_rows). The usual price of a code the payer
        has never paid in any year is another payer's: it says nothing here, and the row has none."""
        from .rarely_paid import is_never
        ever: dict[tuple, list] = defaultdict(lambda: [0, 0])
        for k, (n, paid) in self.answers.items():
            ever[k[:3]][0] += n
            ever[k[:3]][1] += paid
        own = {(k[0], k[2]) for k in self.rate_rows}        # the codes a payer group has a price record of its own for
        left = []
        for g in self.gap:
            if g.payer is not None:
                k = (g.group, g.payer, g.code, (g.svc or "")[:4])
                n, paid = self.answers.get(k, (0, 0))
                if is_never(paid, n):
                    self.proved.add((g.part, "never_pays"), g.cents)
                    self.proved_by.add((g.part, "never_pays", g.reason), g.cents)
                    self._worth((g.part, "never_pays"), 0, g.cents)
                    v = self.never_rows.setdefault(k, [0, 0])
                    v[0] += 1
                    v[1] += g.cents
                    continue
                if g.code == ADD_ON and g.part in ("refused", "refused_on_paper", "put_on_patient") and self.add_ons[(k[0], k[1], k[3])] < ADD_ON_ANSWERS:
                    self.proved.add((g.part, "few_answers"), g.cents)
                    self.proved_by.add((g.part, "few_answers", g.reason), g.cents)
                    self._worth((g.part, "few_answers"), g.value, g.cents)
                    continue
                n, paid = ever.get(k[:3], (0, 0))
                if (n and not paid and g.value is not None and not g.payer.startswith(AS_SECOND)
                        and (g.payer or (g.group, g.code) not in own)):
                    g = g._replace(value=None)
            left.append(g)
        self.gap = left

    # -------------------------------------------------------------------------- the same service on another claim of the patient
    def elsewhere(self) -> None:
        """The gap's services that another claim of the same patient holds: paid, or answered with a share, under another bill
        (a claim made again, or entered twice). One more read of the lines, for the patients of the gap only; then the other
        EMA claim of the same patient, day and code (its twin). A payment the payer kept back from a later check since pays nothing
        any more, here or there (kept_back), as one it reversed. The same read says whether a price cut as a later procedure's was one: what
        the same insurer allowed the patient's other procedures of the day, on whichever claim (_first_of_day)."""
        from .detect import is_surgical
        conn, sc = self.conn, self.sc
        days: dict[tuple, list] = defaultdict(list)     # {(the patient, the day): the gap's rows whose price was cut as a later procedure's}
        beside: dict[tuple, dict] = {}                  # {the same: {(bill, code, half): [(day answered, allowed, charge, insurer, line)]}}
        want: dict[tuple, dict] = defaultdict(dict)
        for i, g in enumerate(self.gap):
            if all(g.who) and g.svc and g.code:
                want[(*g.who, g.svc, g.code)].setdefault(g.bill, []).append(i)
                if g.cut is not None:
                    days[(*g.who, g.svc)].append(i)
        found: dict[int, bool] = {}
        again: dict[int, dict[str, set]] = defaultdict(lambda: defaultdict(set))    # a payment taken back -> {the part billed again: the bills}
        if want:
            pats = {(k[0], k[1]) for k in want}
            seen: dict[tuple, list] = {}            # (the patient's service, its bill): [paid in all, allowed, charge in all]
            for last, first, pcn, tk, svc, code, paid, allowed, charge, mods, lk, payer, cfi in _read(
                    conn, f"""SELECT cl.patient_last, cl.patient_first, cl.patient_control_number, cl.transaction_key,
                              {_line_day()}, COALESCE(l.original_procedure_code, l.procedure_code), COALESCE(l.paid_cents, 0),
                              COALESCE(l.allowed_cents, 0), COALESCE(l.charge_cents, 0), l.modifiers, l.line_key, cl.payer_name, cl.claim_filing_indicator
                       FROM lines l JOIN claims cl ON cl.claim_key = l.claim_key"""):
                p = _name(last, first)
                if p not in pats:
                    continue
                k = (p[0], p[1], str(svc or "")[:10], str(code or ""))
                if self.t.get(tk, _NO_REMIT)[5] or lk in self.kept_back:
                    continue
                if k[:3] in days and is_surgical(k[3]):
                    t = self.t.get(tk, _NO_REMIT)
                    beside.setdefault(k[:3], defaultdict(list))[(sc.bill_of(pcn), k[3], _half(mods))].append(
                        (t[0] or "", int(allowed) or int(paid), int(charge), self.company(t[1] or payer, cfi), lk))
                if k not in want:
                    continue
                v = seen.setdefault((k, sc.bill_of(pcn), _half(mods), sc.is_facility(pcn)), [0, 0, 0])
                v[0] += int(paid)
                v[1] = max(v[1], int(allowed))
                v[2] += int(charge)
            for (k, b, half, fac), (paid, allowed, charge) in seen.items():
                if paid > 0 or charge > 0:                          # (all of it reversed since: neither)
                    for other, ids in want[k].items():
                        if other != b:
                            # the laboratory's half of a service never pays the reader's, nor the surgery center's claim the
                            # practice's own. A refusal there answers a claim nobody answered here (it is accounted there);
                            # only a payment or a share answers one refused here
                            found.update((i, True) for i in ids if half in ("", self.gap[i].half) and fac == self.gap[i].facility
                                         and (paid > 0 or allowed > 0 or self.gap[i].part in NEVER_ANSWERED))
                            for i in ids:
                                if self.gap[i].part == "taken_back" and fac == self.gap[i].facility:
                                    again[i][half].add(b)
            found.update((i, True) for i, bills in again.items() if i not in found and self._worked_there(self.gap[i], bills))
        if sc._has_table(conn, "ema_lines"):
            for i, g in enumerate(self.gap):
                if i in found or g.twin is None:
                    continue
                r = conn.execute("SELECT COALESCE(ins_paid, 0), COALESCE(ins_answer_rows, 0), COALESCE(facility, 0) FROM ema_lines "
                                 "WHERE link = ? AND svc = ? AND cpt = ?", (g.twin, g.ema_svc, g.code)).fetchone()
                if r and bool(r[2]) == g.facility and (r[0] > 0 or (r[1] > 0 and g.part in NEVER_ANSWERED)):
                    found[i] = True
        why = {i: "another_bill" for i in found}
        if beside:
            why.update((i, "price_rule") for i in self._later_ones(days, beside) if i not in found)
        if why:
            left = []
            for i, g in enumerate(self.gap):
                if i in why:
                    self.proved.add((g.part, why[i]), g.cents)
                    self.proved_by.add((g.part, why[i], g.reason), g.cents)
                    self._worth((g.part, why[i]), g.value, g.cents)
                else:
                    left.append(g)
            self.gap = left

    def _worked_there(self, g: _Gap, bills: dict[str, set]) -> bool:
        """Whether a payment taken back is worked on the claim the service was billed again on, and refused (`bills`: the part billed again, '' for
        the whole -> its bills): the new claim stands for all the first one did (the whole, the same part, or both parts of a whole), and an item
        holds each refusal. One closed because the first claim had paid the service (done) holds nothing once that payment went back."""
        need = [""] if "" in bills else [g.half] if g.half else ["26", "TC"]
        held = lambda b: self._entry({"key": "|".join((b, g.svc, g.code)), "category": AUDIT_KIND["refused"], "payer_group": g.group,        # noqa: E731
                                      "denied_on": g.svc})[0] in ("work_now", "waiting", "accepted", "cant_check", "expired")
        return all(any(held(b) for b in bills.get(half, ())) for half in need)

    def _later_ones(self, days: dict[tuple, list], beside: dict[tuple, dict]) -> list[int]:
        """The gap's rows whose price was cut as a later procedure's and was one (_is_later), beside the patient's other procedures of the day as
        their newest standing answers have them. One whose own short payment has an item is worth what that item asks for: the day's first procedure,
        cut as well, is that item's money, and this one is rightly a later one."""
        owed = {lk: int(cents) for lk, cents in _read(
            self.conn, """SELECT line_key, MAX(expected_cents) FROM findings WHERE category = 'underpayment' AND COALESCE(stale, 0) = 0
                          AND line_key IS NOT NULL AND expected_cents > 0 GROUP BY line_key""")} if self.sc._has_table(self.conn, "findings") else {}
        # (an item stands on one answer of its procedure: the insurer's later copies of that answer are worth what it asks for as well)
        asks = {(b, code): int(cents) for b, code, cents in _read(
            self.conn, """SELECT substr(patient_control_number, 1, 9), procedure_code, MAX(expected_cents) FROM findings WHERE category = 'underpayment'
                          AND COALESCE(stale, 0) = 0 AND line_key IS NOT NULL AND expected_cents > 0 GROUP BY 1, 2""")} if owed else {}
        out = []
        for day, rows in days.items():
            for i in rows:
                g, worth = self.gap[i], []
                for (bill, code, _part), got in beside.get(day, {}).items():
                    mine = [x for x in got if x[3] == g.cut.company]
                    if (bill, code) == (g.bill, g.code) or sum(x[2] for x in mine) <= 0:     # (itself, or all of it taken back since)
                        continue
                    last = max((x for x in mine if x[2] > 0), key=lambda x: (x[0], x[4]))
                    worth.append(max(last[1], owed.get(last[4], 0), asks.get((bill, code), 0)))
                if _is_later(g.cut, worth):
                    out.append(i)
        return out

    # -------------------------------------------------------------------------------------------------- what nothing can show
    def blind(self) -> None:
        """The claims never answered that detection counted as ones nothing on file can show the answer to: held as 'cannot be
        checked yet', by why, once no other rule here says where their answer is."""
        left = []
        for g in self.gap:
            if g.unseen is None:
                left.append(g)
                continue
            self.open.add((g.part, "cant_check"), g.cents)
            self._worth((g.part, "cant_check"), g.value, g.cents)
            self.unseen.add(g.unseen, g.cents)
        self.gap = left

    # -------------------------------------------------------------------------------------------------------- the result
    def result(self) -> dict:
        self._checks()
        lines, by = [], {}
        for g in self.gap:
            part, group, reason, svc, cents, value, last, asc, shut = (
                g.part, g.group, g.reason, g.svc, g.cents, g.value, g.last, g.facility, g.ema)
            when = "none" if last == "none" else "unknown" if not last else "inside" if str(last)[:10] >= self.today else "past"
            k = (part, group, reason, when, asc)
            v = by.setdefault(k, {"part": part, "payer_group": group, "reason": reason, "deadline": when, "facility": asc, "n": 0,
                                  "cents": 0, "value_cents": 0, "unsized_n": 0, "unsized_cents": 0, "years": Counter(), "ema": Counter()})
            v["n"] += 1
            v["cents"] += cents
            v["years"][(svc or "none")[:4]] += cents
            v["ema"][shut] += cents
            if value is None:
                v["unsized_n"] += 1
                v["unsized_cents"] += cents
            else:
                v["value_cents"] += value
            lines.append({"part": part, "payer_group": group, "reason": reason, "deadline": when, "facility": asc,
                          "last_day": None if when in ("none", "unknown") else str(last)[:10], "bill": g.bill, "line_key": g.line_key,
                          "claim_key": g.claim_key, "link": g.link, "svc": svc, "code": g.code, "cents": cents, "value_cents": value, "ema": shut})
        rows = sorted(by.values(), key=lambda v: (-v["value_cents"], -v["cents"], v["part"], v["payer_group"], v["reason"]))
        for v in rows:
            v["years"], v["ema"] = dict(sorted(v["years"].items())), dict(v["ema"])
        gone = Counter({k: v for k, v in self.diff.items() if v})
        return {"version": VERSION, "today": self.today, "ema_as_of": self.as_of or None,
                "counts": dict(self.counts), "charges": self._charges(),
                "places": {k: tuple(self.places.d.get(k, (0, 0))) for k in (*PLACES, "claim_level")},
                "years": {k: tuple(v) for k, v in self.years.d.items()},
                "remits": {k: tuple(v) for k, v in self.remits.items()}, "plb": {k: tuple(v) for k, v in self.plb_t.d.items()},
                "plb_at": {k: tuple(v) for k, v in self.plb_at.d.items()},
                "beside": {k: tuple(v) for k, v in self.checks_t.d.items()},
                "no_answer": {k: tuple(v) for k, v in self.no_answer.d.items()},
                "open": {k: (*v, *self.values.get(k, (0, 0, 0))) for k, v in self.open.d.items()},
                "proved": {k: (*v, *self.values.get(k, (0, 0, 0))) for k, v in self.proved.d.items()},
                "price": {k: tuple(v) for k, v in self.beside_price.d.items()},
                "never_pays": [{"payer_group": g, "payer": p, "code": c, "year": y, "answered": self.answers[(g, p, c, y)][0],
                                "paid": self.answers[(g, p, c, y)][1], "n": n, "cents": cents}
                               for (g, p, c, y), (n, cents) in sorted(self.never_rows.items(), key=lambda kv: (-kv[1][1], kv[0]))],
                "unseen": {k: tuple(v) for k, v in self.unseen.d.items()}, "verdicts": {"on": self.said.on, "run": self.said.run, "n": self.said.n},
                "proved_by": {k: tuple(v) for k, v in self.proved_by.d.items()}, "held_by": dict(self.states), "gap": rows, "gap_lines": lines, "checks": dict(gone)}

    def _charges(self) -> dict:
        """Every charge on file: the services', each once; the same service answered again; a claim's own beyond its lines."""
        return {"services": (self.counts["services"], self.charged), "again": tuple(self.again.d.get("again", (0, 0))),
                "undone": tuple(self.again.d.get("undone", (0, 0))), "whole": tuple(self.again.d.get("whole", (0, 0))),
                "claim_level": tuple(self.places.d.get("claim_level", (0, 0))),
                "on_file": (self.counts["lines"], self.claims_charge), "delivered_again": (self.old[0], self.old[1], self.old[2])}

    def _checks(self) -> None:
        """The remittances' own arithmetic, and the four accounts closed (self.diff: what does not close, by account)."""
        remits: dict[str, list] = {k: [0, 0] for k in ("checks", "claims_paid", "adjustments", "off", "off_abs", "quiet", "again")}
        by_tk = self.money.d
        for tk, (_day, _payer, _pid, amount, quiet, old, plb) in self.t.items():
            paid = by_tk.get(tk, (0, 0))[1]
            if old:
                remits["again"][0] += 1
                remits["again"][1] += amount
                continue
            remits["checks"][0] += 1
            remits["checks"][1] += amount
            remits["claims_paid"][1] += paid
            remits["adjustments"][1] += plb
            d = amount - (paid - plb)
            if d and quiet:
                remits["quiet"][0] += 1
                remits["quiet"][1] += d
            elif d:
                remits["off"][0] += 1
                remits["off"][1] += d
                remits["off_abs"][0] += 1
                remits["off_abs"][1] += abs(d)
        remits["claims_paid"][0] = sum(v[0] for v in by_tk.values())
        remits["adjustments"][0] = len(self.plb_rows)
        self.remits = remits
        for code, ref, cents, _tk in self.plb_rows:
            fee = _fee(code, ref)
            if fee and cents > 0:
                k = "fee"
            elif code in ("WO", "FB", "J1") and not fee:
                k = "recouped" if cents > 0 else "returned"
            elif code == "L6":
                k = "interest"
            elif code in ("CS", "72", "C5") and not fee:
                k = "adjustment"
            else:
                k = f"other {code}" if self.sc.PLB_CODE.match(code) else "other ?"
            self.plb_t.add(k, cents)
        for k, v in self.nameless.d.items():
            self.plb_at.add(k, v[1], v[0])
        lost = [c for c in self.net if c is not None]
        if lost:
            self.plb_at.add("names no claim of that payer on file", sum(lost), len(lost))
        self.diff["plb_at"] = self.plb_at.cents() - sum(c for code, ref, c, _tk in self.plb_rows
                                                        if code in self.sc.LEDGER_NET_PLB and not _fee(code, ref))
        self.diff["checks"] = (remits["checks"][1] - remits["claims_paid"][1] + remits["adjustments"][1]
                               - remits["off"][1] - remits["quiet"][1])
        self.diff["plb"] = remits["adjustments"][1] - self.plb_t.cents()
        self.diff["claims_paid"] = self.claims_paid - remits["claims_paid"][1]
        self.diff["charges"] = (self.claims_charge - self.charged - self.again.cents() - self.places.d.get("claim_level", (0, 0))[1])
        self.diff["places"] = self.charged - sum(v[1] for k, v in self.places.d.items() if k != "claim_level")
        held = sum(self.places.d.get(k, (0, 0))[1] for k in PAID_PLACES)
        beside = {k: v[1] for k, v in self.checks_t.d.items()}
        self.diff["payments"] = self.claims_paid - (held + beside.get("over_same", 0) + beside.get("over_next", 0) + beside.get("copies", 0)
                                                    + beside.get("plb_taken", 0) + beside.get("unfiled", 0)
                                                    + beside.get("paid_claim_level", 0))


_NO_REMIT = ("", None, None, 0, False, True, 0)


def _name(last: Any, first: Any) -> tuple[str, str]:
    """A patient's name as two remittances spell it: letters only, in capitals. Read in memory, never kept or shown."""
    return re.sub(r"[^A-Z]", "", str(last or "").upper()), re.sub(r"[^A-Z]", "", str(first or "").upper())


def _half(mods: Any) -> str:
    """The part of a service a line bills: '26' (the reading), 'TC' (the technical part), '' for the whole."""
    got = {m for m in re.findall(r"[A-Z0-9]{2}", str(mods or "").upper()) if m in ("26", "TC")}
    return got.pop() if len(got) == 1 else ""


def _line_day() -> str:
    from .archive import LINE_DAY_SQL
    return LINE_DAY_SQL


def _turns(replies: Iterable[Reply]) -> list[Reply]:
    """A service's answers in one order, whatever order the files were read in; a reversal is one of status 22, or one whose
    charge or payment is below zero."""
    out = sorted(replies, key=lambda r: (r.day, r.ck))
    for r in out:
        r.rev = r.st == REVERSAL_STATUS or r.charge < 0 or (r.paid < 0 and r.charge <= 0)
    return out


def _own_day(r: tuple) -> str | None:
    """The day a remittance line names itself (rows of stream(): ..., service date, period from, period to, ...)."""
    return r[3] or (r[4] if r[4] and (r[5] or r[4]) == r[4] else None)


def _reason(v: dict) -> str:
    """The reason that holds most of an amount: 'CO-97' (group and code), or 'no reason given'."""
    k = max((x for x in v if v[x] > 0), key=lambda x: (v[x], x), default=NO_REASON)
    return "no reason given" if k == NO_REASON else f"{k[0]}-{k[1]}"


def _misread(lines: list, sent: list, ema: list) -> dict[str, str]:
    """{line key: its code} of the answers whose billed code (SVC06) is not what was billed. One nobody billed: neither the claim as sent, nor
    EMA, nor an answer that changed no code has it, and they have the code it was answered under. A payer's own misreading (24316 for Q4316)
    would otherwise be a second service, of which nobody ever heard again. Not where the same claim answers that code on a line of its own.
    And one of another service of the claim (_by_answered)."""
    odd = [r for r in lines if r[12] and r[6] != r[12]]
    if not odd:
        return {}
    as_billed = {(r[1], r[6]) for r in lines if not r[12] or r[6] == r[12]}
    known = {str(r[10] or "") for r in sent} | {str(r[3] or "") for r in ema} | {code for _ck, code in as_billed}
    return {**{r[2]: r[12] for r in odd if r[6] not in known and r[12] in known and (r[1], r[12]) not in as_billed},
            **_by_answered(lines, sent, ema, {r[1] for r in odd}, known)}


def _by_answered(lines: list, sent: list, ema: list, claims: set, known: set) -> dict[str, str]:
    """{line key: the code it answers} on the claims where a payer names another service's code as the billed one. Humana answers a claim sent
    again in one line for each part of its first answer (paid before, the cut, the patient's share) and takes the billed code from the line's
    place on the claim. Said only where a day's charges add up, code for code, to what was billed (the claim as sent, EMA's own charges, or an
    answer that changed no code) by the code each line answers, and do not by the code it says was billed."""
    day = lambda r: str(r[3] or r[4] or "")[:10]      # noqa: E731
    billed: dict[Any, dict[tuple, int]] = defaultdict(lambda: defaultdict(int))
    for r in sent:
        billed["sent", r[1]][str(r[9] or "")[:10], str(r[10] or "")] += int(r[11])
    for r in ema:
        if str(r[14] or "") != "void":
            billed["ema"][str(r[2] or "")[:10], str(r[3] or "")] += int(r[4])
    for r in lines:
        if r[1] not in claims:
            billed["answer", r[1]][day(r), str(r[6] or "")] += abs(int(r[7]))
    out: dict[str, str] = {}
    of: dict[tuple, list] = defaultdict(list)
    for r in lines:
        if r[1] in claims:
            of[r[1], day(r)].append(r)
    for (_ck, d), rows in of.items():
        sums: list[dict[str, int]] = [defaultdict(int), defaultdict(int)]
        for r in rows:
            sums[0][r[12] if r[12] in known else r[6]] += int(r[7])
            sums[1][r[6]] += int(r[7])
        fits = lambda b, by: all(b.get((d, code)) == abs(cents) for code, cents in by.items())      # noqa: E731
        if any(fits(b, sums[0]) for b in billed.values()) and not any(fits(b, sums[1]) for b in billed.values()):
            out.update((r[2], r[12]) for r in rows if r[12] in known and r[12] != r[6])
    return out


def _ema_rows(ema: list, paper: set) -> dict[tuple, dict]:
    """A bill's EMA lines by (day, code), the claims of one bill added; a voided claim's line counts only where no other
    stands. `paper`: the lines on which EMA posted an answer of the second insurer."""
    out: dict[tuple, dict] = {}
    for (_b, link, svc, cpt, charges, ins_charges, ins_paid, balance, pat, answers, grp, kind, payer, second, cls, fac, charged,
         twin, plan, denied, no_835) in sorted(ema, key=lambda r: (str(r[14] or "") == "void", r[1] or 0)):
        k = (str(svc or "")[:10], str(cpt or ""))
        void = str(cls or "") == "void"
        e = out.get(k)
        if e is None:
            out[k] = {"link": link, "svc": svc, "charges": int(charges), "ins_charges": int(ins_charges), "ins_paid": int(ins_paid),
                      "balance": int(balance), "pat_paid": int(pat), "answers": int(answers), "group": grp, "kind": kind,
                      "payer": payer, "second": second, "facility": bool(fac), "first_charge": str(charged or "")[:10] or None,
                      "twin": twin, "plan": plan, "void": void, "second_paper": (link, svc, cpt) in paper, "denied": denied,
                      "no_835": None if no_835 is None else int(no_835)}
            continue
        # (of EMA's insurer money, what stands on checks with no remittance on file; None where EMA's side does not say)
        e["no_835"] = None if no_835 is None or e["no_835"] is None else e["no_835"] + int(no_835)
        if void and not e["void"]:
            e["ins_paid"] += int(ins_paid)              # money posted on the voided claim is still EMA's money
            continue
        for name, v in (("charges", charges), ("ins_charges", ins_charges), ("ins_paid", ins_paid), ("balance", balance),
                        ("pat_paid", pat), ("answers", answers)):
            e[name] += int(v)
        e["second"], e["denied"] = e["second"] or second, e["denied"] or denied
        e["second_paper"] = e["second_paper"] or (link, svc, cpt) in paper
    return out


def _cancelled(claims: Iterable[dict], sent: list) -> bool:
    """Whether the practice's own last word on the bill is a void (837 frequency 8), sent after its last claim, or the payer's
    newest answer is its answer to one (CLP09 8)."""
    voids = {(r[2], r[12]) for r in sent if r[3] == "8"}
    sends = {(r[2], r[12]) for r in sent if r[3] != "8"}
    if voids:
        on, _pcn = max(voids)
        gone = {p for d, p in voids if d == on}
        if not any(d > on or (d == on and p not in gone) for d, p in sends):
            return True
    rows = [c for c in claims if not c["old"] and c["st"] != REVERSAL_STATUS]
    if not rows:
        return False
    newest = max(c["day"] for c in rows)
    return all(c["freq"] == "8" for c in rows if c["day"] == newest) and not any(d > newest for d, _p in sends)


# --------------------------------------------------------------------------------------------------------- in plain words
def usd(cents: int) -> str:
    return f"-${-cents / 100:,.2f}" if cents < 0 else f"${cents / 100:,.2f}"


def words(a: dict, top: int = 60) -> str:
    """The account as text: counts and dollars by place, payer group and reason code only, no key of any line."""
    out = [f"Every dollar, rules version {a['version']}, as of {a['today']} (EMA's reports reach {a['ema_as_of'] or 'none'}), {a['seconds']} s",
           f"counts: {a['counts']}", "", "1. THE CHECKS (remittances not superseded)"]
    for k, v in a["remits"].items():
        out.append(f"  {k:28s} n {v[0]:>8,}  {usd(v[1]):>18s}")
    out += ["  payment-level adjustments by kind:"]
    out += [f"    {k:26s} n {v[0]:>8,}  {usd(v[1]):>18s}" for k, v in sorted(a["plb"].items())]
    out += ["  where the recoupments, returns and adjustments went:"]
    out += [f"    {k:42s} n {v[0]:>6,}  {usd(v[1]):>18s}" for k, v in sorted(a["plb_at"].items())]
    out += ["", "2. THE CHARGES"]
    for k, v in a["charges"].items():
        out.append(f"  {k:28s} n {v[0]:>8,}  {usd(v[1]):>18s}" + (f"  paid {usd(v[2])}" if len(v) > 2 else ""))
    out += ["", "3. WHERE EACH SERVICE'S CHARGE WENT"]
    for k, v in a["places"].items():
        out.append(f"  {k:18s} n {v[0]:>8,}  {usd(v[1]):>18s}  {PLACES.get(k, 'On the claim, on no line of it')}")
    out += ["  beside the charges (the payments' account):"]
    out += [f"    {k:26s} n {v[0]:>8,}  {usd(v[1]):>18s}" for k, v in sorted(a["beside"].items())]
    out += ["", "4. SERVICES NO REMITTANCE ANSWERS"]
    out += [f"  {k:28s} n {v[0]:>8,}  {usd(v[1]):>18s}" for k, v in sorted(a["no_answer"].items())]
    for name, rows, named in (("HELD BY AN ITEM", a["open"], HOLDERS), ("NO ITEM, THE ROWS PROVE WHY", a["proved"], PROVED)):
        out += ["", f"5. {name}: part, holder, count, at the charge, at the usual price (no usual price: count, charge)"]
        for (part, k), v in sorted(rows.items()):
            out.append(f"  {part:17s} {k:16s} n {v[0]:>7,}  {usd(v[1]):>16s}  {usd(v[2]):>16s}  ({v[3]:,}, {usd(v[4])})  {named.get(k, '')}")
    out += ["", "   the proved reasons by the payer's own reason, the largest 60:"]
    out += [f"     {p:17s} {w:14s} {r[:34]:34s} n {v[0]:>7,}  {usd(v[1]):>16s}" for (p, w, r), v in sorted(
        a["proved_by"].items(), key=lambda kv: (-kv[1][1], kv[0]))[:60]]
    out += ["", "   the codes a payer never pays, by its own answers of the year, the largest 30:"]
    out += [f"     {r['payer_group'][:34]:34s} {r['payer'][:24]:24s} {r['code']:7s} {r['year']}  answered {r['answered']:,}, paid {r['paid']:,}"
            f"  refused n {r['n']:>6,} {usd(r['cents']):>14s}" for r in a["never_pays"][:30]]
    out += ["", "   the claims nothing on file can show the answer to, by why: " + (", ".join(
        f"{k} n {v[0]:,} {usd(v[1])}" for k, v in sorted(a["unseen"].items(), key=lambda kv: -kv[1][1])) or "none")]
    out += ["   what detection decided on the claims no payer answered: " + (
        f"{a['verdicts']['n']:,} decisions of run {a['verdicts']['run']}" if a["verdicts"]["on"] else
        "not on file (run an analysis first: until then this check says only what its own rows show)")]
    out += ["", "   the cuts above the price, by whether the plan's own price could be held against them: " + ", ".join(
        f"{k} n {v[0]:,} {usd(v[1])}" for k, v in sorted(a["price"].items()))]
    out += ["", "   the items that hold them, by kind and state: " + ", ".join(
        f"{p}/{s}/{st} {n:,}" for (p, s, st), n in sorted(a["held_by"].items(), key=lambda kv: -kv[1])[:40])]
    out += ["", "6. THE MONEY NOBODY IS WORKING: by part and deadline"]
    t: dict[tuple, list] = {}
    for g in a["gap"]:
        v = t.setdefault((g["part"], "surgery center" if g["facility"] else "practice", g["deadline"]), [0, 0, 0, 0, 0])
        for i, k in enumerate(("n", "cents", "value_cents", "unsized_n", "unsized_cents")):
            v[i] += g[k]
    for k, v in sorted(t.items()):
        out.append(f"  {k[0]:17s} {k[1]:14s} {k[2]:8s} n {v[0]:>7,}  {usd(v[1]):>16s}  {usd(v[2]):>16s}  ({v[3]:,}, {usd(v[4])})")
    out += ["", f"   by payer and reason, the largest {top} by value (part, payer, reason, deadline, n, at the charge, at the usual price, "
                "no usual price, by year, in EMA)"]
    for g in a["gap"][:top]:
        yrs = " ".join(f"{y}:{usd(c)}" for y, c in g["years"].items())
        ema = " ".join(f"{k}:{usd(c)}" for k, c in g["ema"].items())
        out.append(f"  {g['part']:15s} {g['payer_group'][:34]:34s} {g['reason'][:30]:30s} {g['deadline']:7s}{' ASC' if g['facility'] else ''} "
                   f"n {g['n']:>5,} {usd(g['cents']):>14s} {usd(g['value_cents']):>14s} ({g['unsized_n']:,}, {usd(g['unsized_cents'])}) [{yrs}] [{ema}]")
    out += ["", "7. DOES EVERY ACCOUNT CLOSE TO THE CENT? " + ("yes" if not a["checks"] else "NO: " + ", ".join(
        f"{k} {usd(v)}" for k, v in a["checks"].items()))]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    """`python -m remitwatch.every_dollar <store.sqlite> [day]`: the account of a store file as counts and dollars by place,
    payer and reason (no claim, patient or key), read only: nothing in the file changes."""
    import sys
    args = sys.argv[1:] if argv is None else argv
    if not args:
        print(main.__doc__)
        return 2
    conn = sqlite3.connect(f"file:{args[0]}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        print(words(account(conn, args[1] if len(args) > 1 else None)))
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
