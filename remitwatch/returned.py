"""Money an insurer gave back by an entry of its own, and what the reference of such an entry names.

Medicare takes a payment back, approves the claim again under a new number on a remittance of $0 (an entry J1 beside the new
payment holds it back), and sends the money itself by an entry on another check: a recovery (PLB WO) below zero that names the
claim's newest number, or a return (72) under a number of its own for exactly what was withheld, then a small allowance (C5) for
what the new payment adds to it. Until 25 Dec 2026 RemitWatch read none of the last two, and no WO whose reference holds the
patient's Medicare number in place of our claim id: money that came back stood as lost, and money that never came as paid.

What is read here, once, for every reader (the ledger, the item states, the self-audit, the check on every dollar, the pages):
- bare, by_number: the insurer's claim number in a reference, also where Medicare writes two digits before it;
- our_claim, claims_in: our claim id in a reference, also where Humana writes a letter before it;
- kept, unnamed: what of a reference may be kept or shown. It can hold the patient's own number, so only the words that name a claim
  stay; whole_reference: all of it, only for a page or a letter that shows names;
- moves: what each remittance did for each claim: what its check brought, what it held back, what it only moved to a later check;
- place: which claim's money each such entry gave back, only where nothing else is possible;
- claims_of, less_than_said: the claim each belongs to, and what it really brought where that is less than it says, as the last
  analysis settled it (table ledger_returned);
- approved_state, and its words missing, ask, step and wait_step: what an item says of money Medicare approved again and has not sent,
  the same on every page.

Rules only: nothing here is read from the words of a remittance but the numbers it carries."""
from __future__ import annotations

import re
import sqlite3
from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Any, Callable, Iterable, NamedTuple

from .codes import item_payer

# the entries that can bring withheld money back under a number of their own, naming no claim
RETURNS = ("72", "C5")
# The table the analysis keeps them in (detect.TAKEN_TABLES): the entry, the claim it was settled on, the cents, the day
TABLE = "ledger_returned"
# Medicare writes two digits of its own before the claim number of a balance it withholds ("66" and thirteen digits). Only a word of
# digits alone this long is read without its first two: a shorter one is a number of another kind
LEAD, SHORTEST = 2, 12
_LONG = re.compile(r"[0-9]{%d,}" % (LEAD + SHORTEST))
_SPLIT = re.compile(r"[^0-9A-Za-z]+")


def bare(word: Any) -> str | None:
    """The insurer's claim number in a word that has two digits before it, else None."""
    w = str(word or "")
    return w[LEAD:] if _LONG.fullmatch(w) else None


def by_number(words: Iterable[str], holds: Callable[[str], Any]) -> list:
    """What the words of a reference name by the insurer's claim number, as `holds` says it of one number (None: nothing). The words
    as they stand first; only where none of them names anything, each without the two digits Medicare writes before a number."""
    words = list(words)
    got = [x for w in words for x in [holds(w)] if x is not None]
    return got or [x for w in words for b in [bare(w)] if b for x in [holds(b)] if x is not None]


def words_of(ref: Any, least: int = 6) -> set[str]:
    """The words of a reference that can be a claim number: in capitals, `least` characters or more."""
    return {w for w in _SPLIT.split(str(ref or "").upper()) if len(w) >= least}


def our_claim(word: Any) -> str | None:
    """Our claim id in one word of a reference: the word itself, or what follows the one letter Humana writes before it. (The F before a
    surgery center's claim belongs to it.) None for any other word."""
    from .detect import CLAIM_ID_IN_TEXT
    w = str(word or "").upper()
    if CLAIM_ID_IN_TEXT.fullmatch(w):
        return w
    if not w[:1].isalpha() or not CLAIM_ID_IN_TEXT.fullmatch(w[1:]):
        return None
    return w if w[0] == "F" else w[1:]


def claims_in(ref: Any) -> list[str]:
    """Our claim ids in the words of a reference, in their order (our_claim)."""
    return [c for w in _SPLIT.split(str(ref or "")) for c in [our_claim(w)] if c]


def ours(ref: Any, held: dict[str, str]) -> str | None:
    """Our claim a reference names, of those `held` ({its number in capitals: as it is on file}): the whole reference is its number, or
    holds one claim id of ours, whatever stands around it, or else has the number as a word of its own (words_of). Never by a part of a
    longer word: a few claims on file are numbered "0" or "40", which stand in almost every reference, and such a claim took the takebacks
    of every other claim read in the same batch (29 Dec 2026). None where it names none of them, or two."""
    from .detect import CLAIM_ID_IN_TEXT
    text = str(ref or "").upper().strip()
    if text in held:
        return held[text]
    found = {w for w in CLAIM_ID_IN_TEXT.findall(text) if w in held} or {w for w in words_of(text) if w in held}
    return held[next(iter(found))] if len(found) == 1 else None


def kept(ref: Any, known: Callable[[str], bool]) -> str | None:
    """What of an entry's reference may be kept or shown: the words `known` says are our claim id (without the letter an insurer writes
    before it) or an insurer's claim number on file (with or without two digits before it), in their order. Any other word can be the
    patient's own number or name, so it goes. None where nothing stays."""
    out = []
    for w in _SPLIT.split(str(ref or "")):
        ours = our_claim(w)
        if ours and known(ours):
            out.append(ours)
        elif w and (known(w.upper()) or known(bare(w) or "")):
            out.append(w)
    return " ".join(out) or None


def unnamed(ref: Any) -> str | None:
    """What may be kept or shown of a reference that names nothing on file: only a claim id by the shape of the practice's own. A long
    number can be the insurer's for a claim, and as well the patient's own (a Medicaid member number has thirteen digits in some states).
    None where nothing stays: the item's remittance, with its day and its trace, says which entry it is."""
    return kept(ref, lambda w: our_claim(w) == w)


def whole_reference(f: dict, entries: Iterable[tuple]) -> str | None:
    """The reference of the entry an item lists on its own, as its remittance has it (`entries`: (reference, cents) of that remittance): the
    item's id is made from it. It can hold the patient's own number, so only a page or a letter that shows names asks for it."""
    from .detect import _fid
    return next((ref for ref, cents in entries if ref and _fid("TAKEBACK", f.get("transaction_key"), ref, cents) == f.get("finding_id")), None)


# --------------------------------------------------------------------------- what each remittance did for a claim
class Move(NamedTuple):
    """What one remittance did for one claim. By its answers: `paid`, the payments less the payments reversed, and `new`, the payments
    alone. By its entries: `held`, withheld beside a new payment (J1); `took`, withheld otherwise; `gave`, added; `forward`, a balance
    only moved to a later check (an FB below zero); `refund`, what of `gave` is the practice's own money (a 72 that says a
    refund the practice sent has arrived). `undoes`: it reverses an earlier answer of the claim."""
    day: str
    remit: str
    paid: int = 0
    new: int = 0
    held: int = 0
    took: int = 0
    gave: int = 0
    forward: int = 0
    refund: int = 0
    undoes: bool = False

    @property
    def cash(self) -> int:
        """What the check brought for the claim; below zero, what was kept out of it."""
        return self.paid - self.held - self.took + self.gave + self.forward

    @property
    def sent(self) -> int:
        """What of the payer's own money its entries brought for the claim. An entry below zero beside one that takes as much, or beside
        the reversal whose recovery it puts off, brought none: only what both leave reached the practice."""
        return max(0, min(self.cash, self.gave - self.refund))

    @property
    def own(self) -> int:
        """What the claim's money became for the practice: the check, less a refund it sent by a check of its own."""
        return self.cash - self.refund

    @property
    def approves(self) -> bool:
        """A new payment held back beside itself: Medicare's approval of a claim it had taken back or refused."""
        return self.held > 0 and self.new > 0

    @property
    def again(self) -> bool:
        """A payment that takes no earlier answer's place: the claim's first, or that of the claim sent again as another one."""
        return self.new > 0 and not self.undoes


def move(day: Any, remit: str, answers: Iterable[tuple], entries: Iterable[tuple]) -> Move:
    """One remittance's Move for one claim, of its answers (claim status, cents paid) and its entries (reason, cents). A 72 is the
    practice's own refund as far as the same remittance takes the claim's money otherwise: the payer's guide has it offset there."""
    paid = new = held = took = gave = forward = seventy = 0
    undoes = False
    for status, cents in answers:
        paid += cents or 0
        new += max(cents or 0, 0) if str(status or "") != "22" else 0
        undoes = undoes or str(status or "") == "22"
    for code, cents in entries:
        cents = cents or 0
        if cents > 0:
            held, took = (held + cents, took) if code == "J1" else (held, took + cents)
        elif code == "FB":
            forward -= cents
        else:
            gave -= cents
            seventy -= cents if code == "72" else 0
    refund = min(seventy, max(0, held + took - paid - (gave - seventy) - forward))
    return Move(str(day or "")[:10], remit, paid, new, held, took, gave, forward, refund, undoes)


def moves(rows: list[tuple], names: list, named: set, answers: Iterable[tuple], payer_of: Callable) -> dict[tuple, list[Move]]:
    """{(claim, payer): its Moves, in day order}, of the claims with an answer or an entry, and of what was withheld under a reference that
    names no claim on file ((None, (reference, payer id)): its WO and FB entries alone). `rows`: every entry (reference, cents, day, payer id,
    remittance, reason, payer name), `names`: the claim each names, one of `named` where it is on file; `answers`: every answer to the
    claims (claim, payer id, day, remittance, claim status, cents paid); `payer_of(claim, id)`: which payer of the claim an id is."""
    its: dict[tuple, dict] = defaultdict(dict)          # (claim, payer) -> remittance -> [its day, its answers, its entries]
    for claim, who, day, remit, status, cents in answers:
        its[(claim, payer_of(claim, who))].setdefault(remit, [day, [], []])[1].append((status, cents))
    for (_ref, cents, day, who, remit, code, _name), claim in zip(rows, names):
        k = (claim, payer_of(claim, who)) if claim in named else (None, (claim, who))
        if cents and (k[0] is not None or code in ("WO", "FB")):
            its[k].setdefault(remit, [day, [], []])[2].append((code, cents))
    return {k: sorted(move(day, remit, got, entries) for remit, (day, got, entries) in by.items()) for k, by in its.items()}


def balance(claim: list[Move]) -> dict[str, int]:
    """What of each remittance's 72 leaves a claim's entries, {remittance: cents}: the practice's own refund paid a balance the payer
    had still to take (carried forward, or reversed there), so the claim's entries read as if the payer had taken it. A refund that
    paid no balance on file leaves nothing: its 72 and the entry that offsets it net to nothing already."""
    out, net = {}, 0
    for m in claim:
        net += m.held + m.took - m.gave - m.forward
        if m.refund and net < 0:
            out[m.remit] = min(m.refund, -net)
            net += out[m.remit]
    return out


def recovered_elsewhere(rows: list[tuple], names: list, named: set, claims: dict, payer_of: Callable) -> dict[int, str]:
    """The withholdings under a number not on file that recovered a balance carried forward under a claim: {place in `rows`: claim}. Only
    for a claim the insurer approved again since, holding the new payment back: with that balance never recovered under the claim's own
    name, its entries net to nothing and read as if the payment had never been taken. Where one such withholding since the balance was
    carried, or all of one reference together, is to the cent that balance, the money counts as taken, so the approval's payment is asked
    for. Each withholding is one claim's, the earliest balance first: which claim it was cannot be read, and the money is short once."""
    free: dict[tuple, list] = defaultdict(list)         # (reference, payer id) -> the places of what it withheld
    for i, ((_ref, cents, _day, who, _remit, code, _name), claim) in enumerate(zip(rows, names)):
        if claim not in named and code in ("WO", "FB") and (cents or 0) > 0:
            free[(claim, who)].append(i)
    want = []
    for k, ms in claims.items():
        net, since = 0, ""
        for m in ms if k[0] is not None else ():
            if m.approves and net < 0 and since:
                want.append((since, str(k), k, -net, m.day))
                break
            since = m.day if m.forward and net >= 0 else since
            net += m.held + m.took - m.gave - m.forward
    out: dict[int, str] = {}
    for since, _s, k, cents, until in sorted(want):
        for (_name, who), places in sorted(free.items(), key=str):
            left = [i for i in places if i not in out and since <= (rows[i][2] or "") <= until]
            if k[1] != payer_of(k[0], who) or not left:
                continue
            hit = next(([i] for i in left if rows[i][1] == cents), left if sum(rows[i][1] for i in left) == cents else [])
            if hit:
                out.update((i, k[0]) for i in hit)
                break
    return out


def _absorb(pieces: list[list], cents: int) -> list[tuple[list, int]]:
    """Money that came back for a claim, taken off what was withheld of it (`pieces`: [day, cents still held]): the newest piece of
    that very amount, else the newest first. [(piece, what of it came back)]."""
    held = [p for p in reversed(pieces) if p[1] > 0]
    out = []
    for p in [p for p in held if p[1] == cents][:1] or held:
        part = min(p[1], cents)
        if part <= 0:
            break
        p[1] -= part
        cents -= part
        out.append((p, part))
    return out


# --------------------------------------------------------------------------- which withholding a return gave back
# How long the money of an approved claim is given to come: the wait after which the fax line asks a payer for the payment of an
# appeal it approved (fax.PAID_WAIT_DAYS). On the practice's remittances the entries that bring it come within three weeks of the
# approval, some before it, and a payer's phone line promises an answer in the same 30 days (states.CALL_WAIT_DAYS). So a claim
# whose money was withheld and that is not approved yet can still be the one a return is for, this many days from the return on;
# after them the claims approved again come first
APPROVAL_DAYS = 30


def _pairs(back: list[tuple], held: list[tuple]) -> list[tuple]:
    """As many pairs (return, withholding) as the days allow, each used once: a return comes after its money was held. Both are read
    in day order, so the earliest return takes the earliest withholding."""
    out, free = [], sorted(held)
    for b in sorted(back):
        h = next((x for x in free if x[0] < b[0]), None)
        if h is not None:
            free.remove(h)
            out.append((b, h))
    return out


def settle(back: list[tuple], held: list[tuple], owner: Callable[[int], Any]) -> tuple[list[tuple], list[tuple]]:
    """Which withholdings the returns of one insurer and one amount gave back: ([(return, withholding)], [the withholdings that one
    of the returns left over can be for]). `back` and `held`: (when, number) each; `owner(number)`: a withholding's claim.
    A withholding is given back only where nothing else is possible: every way to place as many of the returns as the days allow uses
    it. One return and two claims it can be for settle neither (nothing on a remittance says whose it is); two and two settle both,
    whichever is whose; more returns than withholdings settle them all, by the earliest. Two withholdings of one claim are that
    claim's either way."""
    full = len(_pairs(back, held))
    sure = [h for h in held if len(_pairs(back, [x for x in held if x is not h])) < full]
    pairs = _pairs(back, sure)
    used = {b for b, _h in pairs}
    rest = [b for b in back if b not in used]
    maybe = [h for h in held if h not in sure and any(h[0] < b[0] for b in rest)]
    if len({owner(n) for _day, n in maybe}) == 1:
        return pairs + _pairs(rest, maybe), []
    return pairs, maybe


def _no_money(back: list[int], takes: list[int]) -> set[int]:
    """Which of a remittance's returns (`back`: their cents) moved no money, by their place: a refund the practice sent is acknowledged
    by a 72 that the same remittance offsets to the cent, by what it takes of one claim, or of some together (`takes`, each net of what
    it pays that claim); so are all the remittance's returns where they come to that together."""
    sums = {0}
    for t in takes:
        sums |= {x + t for x in sums if x + t <= sum(back)}
    return set(range(len(back))) if sum(back) in sums and back else {n for n, cents in enumerate(back) if cents in sums}


def place(rows: list[tuple], names: list, named: set, loose: set, claims: dict, answered: dict, copies: dict, payer_of: Callable,
          payer_by_name: Callable, today: str) -> dict:
    """The entries that gave withheld money back under a number of their own (RETURNS, below zero, naming no claim), each on its
    claim. `rows`, `names`, `named`, `payer_of`: as moves reads them, `claims`: what it made of them; `loose`: the references that name
    nothing on file; `answered`: {remittance: {claim: cents}}, all that the remittances with such an entry pay each claim they answer,
    less what they reverse; `copies`: {remittance: (payer, trace, day)}; `payer_by_name(claim, name)`: which payer of the claim a name is.
    Medicare withholds a claim's money (a WO, an FB recovered, or out of the check that reverses it), approves the claim again with a J1
    beside its new payment, and sends the money by a 72 of exactly what it withheld, dated after that day, and a C5 of what the new
    payment adds. So:
    - a 72 is a claim's where the cents are one of its withholdings, or all of them together, still not given back; a 72 of another
      amount, and a C5, where they are all that is still missing for a claim, from the day it was approved again (a C5 also beside the
      claim's 72, when the approval comes later). One that comes before the approval gives back all that was withheld, also where the
      approval then grants less: the payer withholds the difference later;
    - a payment on a check settles what was withheld before it. Where it is of the claim sent again as another one (Move.again), Medicare
      can still give the first one's money back: that claim comes after the ones still short;
    - each entry is read by itself, in day order, with what a claim was owed on its day and the approvals of the next APPROVAL_DAYS:
      the claims approved again come first, and nothing that happens to a claim later moves an entry to another one. Until those days are
      over, a claim not approved yet can be the one as well;
    - always the same payer, each entry on one claim, each withholding given back once, and only where nothing else is possible. What
      was withheld under a reference that names no claim on file is one more claim an entry can be for, one not approved yet;
    - an entry whose own remittance takes as much from claims moved no money (_no_money), and one that a second copy of its remittance
      holds again is one entry.
    {'placed': {place in `rows`: claim}, 'unclear': {(claim, payer): {'cents', 'date', 'claims'}}, an entry that can be for this claim
    or another, 'several': those entries, 'rounds': {(claim, payer): the day the claim's money was first withheld, for each time it went
    out}}."""
    called: dict[tuple, set] = defaultdict(set)     # the payer names of what was withheld for no claim on file: its key is (None, ...)
    held = {k for k, ms in claims.items() if k[0] is None and any(m.own < 0 for m in ms)}
    on_remit: dict[str, Counter] = defaultdict(Counter)         # what each remittance's other entries take, by claim or reference
    back: dict[str, list] = defaultdict(list)       # remittance -> its returns that name nothing
    most, count = Counter(), Counter()
    for i, ((ref, cents, _day, who, remit, code, name), claim) in enumerate(zip(rows, names)):
        k = (None, (claim, who))
        if claim not in named and k in claims:
            called[k].add(name)
        # (under the reference of a withholding that names no claim on file, it is that money coming back)
        if code in RETURNS and (cents or 0) < 0 and claim not in named and claim in loose and k not in held:
            once = (copies.get(remit, remit), ref, code, cents)
            count[(once, remit)] += 1
            if count[(once, remit)] > most[once]:
                most[once] += 1
                back[remit].append(i)
        else:
            on_remit[remit][claim] += cents or 0
    groups: dict[tuple, list] = defaultdict(list)       # (day, the 72 first, payer id, cents, reason) -> entries
    for remit, mine in back.items():
        net = Counter(on_remit[remit])
        net.subtract(answered.get(remit) or {})
        takes = [cents for cents in net.values() if cents > 0]
        for name, cents in net.items():
            # (a balance that the remittance itself reversed, and carried forward under a number of the payer's own)
            if cents < 0 and name not in named and name not in (answered.get(remit) or {}) and -cents in takes:
                takes.remove(-cents)
        none = _no_money([-rows[i][1] for i in mine], takes)
        for i in (i for n, i in enumerate(mine) if n not in none):
            _ref, cents, day, who, _remit, code, _name = rows[i]
            groups[(day or "", code != "72", str(who), -cents, code)].append(i)
    flow = {k: [(m.day, m.remit, m.own, m.paid, m.approves, m.again) for m in ms] for k, ms in claims.items()}
    given: dict[tuple, list] = defaultdict(list)        # the entries settled on a claim so far, as `flow` holds them
    placed: dict[int, tuple] = {}                       # an entry -> its claim's key ((None, ...): the money of a claim not on file)

    def offers(k: tuple, day: str, until: str, cents: int, code: str, remit: str) -> list[tuple]:
        """What an entry of `cents` on `day` can be of claim `k`, as known `until` then: [(when it was withheld, or approved; whether
        the claim was approved again since)], one for each withholding it can give back."""
        pieces: list[list] = []
        twice: list[tuple] = []             # withheld, and paid since on the claim sent again
        paid = cash = late = owes = 0
        again = ""
        for on, _remit, own, added, approves, apart in sorted(flow[k] + given[k]):
            if on > until:
                break
            paid += added
            if approves:
                again, owes = on, paid
            cash += own if on <= day else 0
            if own < 0:
                pieces.append([on, -own])
            elif own > 0:
                settled = _absorb(pieces, own)
                for_later = sum(part for p, part in settled if p[0] > day)
                late += own - for_later if on > day else 0
                rest = own - sum(part for _p, part in settled)
                twice = twice + [(p[0], part) for p, part in settled] if apart else [t for t in twice if t[1] != rest]
        out = [p for p in pieces if p[0] < day and p[1] > 0]
        approved = bool(again) and (not out or again >= out[-1][0])
        missing = owes - cash - late if approved else 0         # what the approval grants, less what had come (or came since, by name)
        if approved and again <= day and missing < cents:
            return []
        if code == "72":
            one = [((p[0], 1), approved) for p in out if p[1] == cents]
            if one or sum(p[1] for p in out) == cents:
                return one or [((out[-1][0], 1), approved)]
            if any(on < day and part == cents for on, part in twice):
                return [((day, 0), False)]
        beside = code == "C5" and any(remit == r for _d, r, *_x in given[k])
        return [((min(again, day), 0), True)] if approved and missing == cents and (again <= day or beside) else []

    def step(mine: list[int], among: Iterable[tuple], until: str, first: bool) -> list[tuple]:
        """Settle the entries `mine` (one payer, one amount, one reason) on the claims `among`, `first`: those approved again alone.
        The claims an entry left over can be for."""
        _ref, less, _day, who, _remit, code, name = rows[mine[-1]]
        when = {i: ((rows[i][2] or "")[:10], 1) for i in mine}
        fit = [(day, k) for k in among for day, approved in offers(k, when[mine[-1]][0], until, -less, code, rows[mine[-1]][4]) if approved or not first]
        fit.sort(key=lambda c: (c[0], str(c[1])))
        pairs, maybe = settle([(when[i], i) for i in mine], [(day, n) for n, (day, _k) in enumerate(fit)], lambda n: fit[n][1])
        for (_on, i), (_day2, n) in pairs:
            placed[i] = fit[n][1]
            given[placed[i]].append((when[i][0], rows[i][4], -less, 0, False, False))
        return [fit[n] for _day2, n in maybe]

    def can_be(i: int) -> list[tuple]:
        """The claims of the payer of entry `i`: where one of them fits, what was withheld under a number not on file fits as well."""
        who, name = rows[i][3], rows[i][6]
        return [k for k in sorted(claims, key=str)
                if (k[0] is not None or k in held) and (k[1] in (payer_of(k[0], who), payer_by_name(k[0], name)) if k[0] is not None else k[1][1] == who or name and name in called[k])]
    waiting: dict[tuple, tuple] = {}        # (payer id, cents, reason) -> (entries that can be for several claims, those claims, the day read)
    for (day, _later, who, cents, code), mine in sorted(groups.items()):
        until = min(today[:10], (date.fromisoformat(day[:10]) + timedelta(days=APPROVAL_DAYS)).isoformat()) if day else today[:10]
        mine = waiting.pop((who, cents, code), ([],))[0] + mine
        among = can_be(mine[-1])
        for first in (True, False) if until < today[:10] else (False,):
            maybe = step(mine, among, until, first) if mine else []
            stuck = [i for i in mine if i not in placed and any(d < ((rows[i][2] or "")[:10], 1) for d, _k in maybe)]
            mine = [i for i in mine if i not in placed and i not in stuck]
            if stuck:
                old = waiting.get((who, cents, code), ([], set()))
                waiting[(who, cents, code)] = (old[0] + stuck, old[1] | {k for _d, k in maybe})
    unclear: dict[tuple, dict] = {}
    several: set[int] = set()
    for (_who, cents, _code), (mine, among) in sorted(waiting.items(), key=str):
        # what came since by an entry or a payment that names one of the claims rules that claim out
        maybe = step(mine, sorted(among, key=str), today[:10], False)
        left = [i for i in mine if i not in placed]
        several.update(left if maybe else ())
        for k in {k for _d, k in maybe} if left else ():
            if k[0] is not None:
                unclear[k] = {"cents": cents, "date": rows[left[0]][2], "claims": len({k for _d, k in maybe})}
    rounds: dict[tuple, list] = defaultdict(list)
    for k in claims:
        pieces: list[list] = []
        for on, _remit, own, *_more in sorted(flow[k] + given[k]) if k[0] is not None else ():
            if own < 0:
                if not any(p[1] > 0 for p in pieces):
                    rounds[k].append(on)
                pieces.append([on, -own])
            elif own > 0:
                _absorb(pieces, own)
    return {"placed": {i: k[0] for i, k in placed.items() if k[0] is not None}, "unclear": unclear, "several": several, "rounds": dict(rounds)}


# --------------------------------------------------------------------------- what the last analysis settled
def _rows(conn: sqlite3.Connection, sql: str) -> list[tuple]:
    if not conn.execute("SELECT 1 FROM (SELECT name FROM sqlite_master UNION ALL SELECT name FROM sqlite_temp_master) WHERE name = ?",
                        (TABLE,)).fetchone():
        return []
    return [tuple(r) for r in conn.execute(sql)]


def claims_of(conn: sqlite3.Connection) -> dict[int, str]:
    """{an entry's id: the claim it was settled on, where it names none itself}, as the last analysis has it (place, recovered_elsewhere).
    {} where no analysis of this release has run on the store."""
    return {int(i): str(c) for i, c in _rows(conn, f"SELECT plb_id, claim_id FROM {TABLE} WHERE settled = 1")}


def less_than_said(conn: sqlite3.Connection) -> dict[int, tuple[int, int]]:
    """{an entry's id: (the cents of it that reached the practice, the cents of it that are a refund the practice sent)}, of the entries
    below zero that brought less than they say (Move): the second part is no money of the payer's in the claim's balance either."""
    return {int(i): (int(came), int(own or 0)) for i, came, own in _rows(
        conn, f"SELECT plb_id, came_cents, refund_cents FROM {TABLE} WHERE came_cents IS NOT NULL")}


# --------------------------------------------------------------------------- approved again, and no payment on file
NOT_YET, NOT_PAID = "approved_no_payment_yet", "approved_not_paid"
NEVER_TAKEN = "carried_never_taken"
FOLLOWED = "approved_on_its_own_item"


def followed(fx: dict, answer: dict) -> dict | None:
    """The payment the insurer's answer to the work on an item grants (`answer`: states' newest), where the insurer held it back on that same
    remittance (J1) and the takeback item of that payment follows the money: that 835 row. No money came with it, so the item that
    was worked is neither open nor paid. None for any other answer."""
    for x in fx["r835"]["rows"] if (answer.get("paid") or 0) > 0 and answer.get("claim_key") else ():
        if x.get("claim_key") == answer["claim_key"] and (x.get("paid") or 0) > 0 and (x.get("taken") or 0) > 0 and x.get("taken_listed") == 1 \
                and any(e.get("reason") == "J1" and (e.get("cents") or 0) > 0 and e.get("tk") == x.get("tk") for e in fx["r835"].get("plb") or ()):
            return x
    return None


def approved_of(f: dict) -> dict | None:
    """What a takeback item keeps of the claim's new approval (detect._return_facts): {'date', 'withheld_on', 'back_cents', 'back_on'}.
    None for any other item."""
    if f.get("signal") != "TAKEBACK":
        return None
    from . import states as S
    got = S._ev(f).get("approved_again")
    return got if isinstance(got, dict) and got.get("date") else None


def missing(f: dict) -> str | None:
    """"Medicare KY approved it again on Jun 15, 2026 and we have no payment for it: $120.00 is missing": what a takeback asks for once the
    payer has approved the claim again, on every page and whoever works it. None for any other item."""
    from . import states as S
    again = approved_of(f)
    if not again:
        return None
    came = f" ({S.usd(again['back_cents'])} came back by {S.day(again.get('back_on'))})" if again.get("back_cents") else ""
    return (f"{item_payer(f, 'The payer')} approved it again on {S.day(again['date'])} and we have no payment for it: "
            f"{S.usd(f.get('shortfall_cents'))} is missing{came}")


def ask(f: dict) -> str | None:
    """The one thing to do on such an item, in one sentence: the drawer's step, the export's and Ask's."""
    from . import states as S
    again = approved_of(f)
    if not again:
        return None
    return (f"Call {item_payer(f)}: it approved this claim again on {S.day(again['date'])}. Ask on which date and check "
            f"it sent the {S.usd(f.get('shortfall_cents'))} it had held back.")


# the states of such an item that ask for its payment: nobody's yet, a person's work on it, and that work's follow-up
ASKED = frozenset({NOT_PAID, "person_started", "person_reopened", "follow_up_due", "work_stale", "stored_person", "person_reported_follow_up"})


def _in_ema(fx: dict, again: dict) -> str:
    """What to post in EMA once the money comes: nothing more on the claim. The approval's remittance said the claim was paid, though no money
    came with it, and EMA posts what a remittance says."""
    from . import states as S
    on = str(again["date"])[:10]
    said = next((r for r in fx["r835"]["rows"] if r.get("line_key") and r.get("status") != "22" and (r.get("paid") or 0) > 0
                 and str(r.get("date") or "")[:10] == on), None)
    paid = f"the {S.usd(said['paid'])}" if said else "that payment"
    there = next((p.get("posted") for p in fx["ema"]["pays"] if said and p.get("posted") and (p.get("cents") or 0) > 0 and (
        p.get("trace_key") and p["trace_key"] == said.get("tk") or p.get("check") and said.get("trace") and S._same_check(p["check"], said["trace"]))), None)
    if there:
        return (f"EMA already shows {paid} as paid: it posted the remittance of {S.day(on)} on {S.day(there)}, though no money came with it. Do not "
                "post it a second time.")
    return f"Posting the remittance of {S.day(on)} already puts {paid} on the claim in EMA, so do not post it a second time with that check."


def step(f: dict, st: dict, facts: str, fx: dict) -> tuple[str, list[str], str] | None:
    """The drawer's step for it (ASKED): one question, never a dispute or an appeal, whatever was marked on it since. None for any other."""
    from . import states as S
    rule, what = st.get("rule") or "", ask(f)
    if not what or rule not in ASKED:
        return None
    first, asked = [], (st.get("work") or {}).get("date")
    if rule in ("follow_up_due", "work_stale", "person_reported_follow_up"):
        first = [f"It was asked before{f', on {S.day(asked)}' if asked else ''}, and no payment has come since. Quote that call's reference "
                 "number: it is in this item's history, or in the billing note in EMA."]
    return (what, first + [
        facts, "Sent: get the check or EFT trace number and the day, and find it on the bank statement. "
               f"{_in_ema(fx, approved_of(f) or {})} This item closes by itself once the remittance that gives the money back is on file.",
        "Not sent: ask them to send it, and note the reference number and the day they promise.",
        "The claim is approved: there is nothing to appeal, so no appeal deadline applies."], "A/R follow-up biller")


def wait_step(f: dict, st: dict) -> tuple[str, list[str], str] | None:
    """The drawer's step while the payer's answer to that question is awaited. None for any other item."""
    from . import states as S
    again, follow, asked = approved_of(f), st.get("follow_up_on"), (st.get("work") or {}).get("date")
    if not again or not follow or st.get("rule") == NOT_YET:
        return None
    grp, owed = item_payer(f), S.usd(f.get("shortfall_cents"))
    return (f"Wait for the {owed} {grp} approved on {S.day(again['date'])}" + (f": it was asked for on {S.day(asked)}" if asked else "")
            + f". Follow up on {S.day(follow)} if nothing comes.",
            [f"This item closes by itself once the remittance that gives the money back is on file. If none is by {S.day(follow)}, call {grp} and "
             "ask on which date and check it sent it, quoting the first call's reference number."], "A/R follow-up biller")


def maybe_words(f: dict) -> str | None:
    """The sentence of a return that can be this claim's or another's (detect._return_facts), for the item's own words."""
    from . import states as S
    got = S._ev(f).get("maybe_returned") if f.get("signal") == "TAKEBACK" else None
    if not isinstance(got, dict) or not got.get("cents"):
        return None
    return (f"The payer gave back {S.usd(got['cents'])} on {S.day(got.get('date'))} and named no claim: it can be for this one"
            + (" or another claim" if int(got.get("claims") or 0) > 1 else ", which it has not approved again yet"))


def part_words(f: dict) -> str:
    """" ($50.00 of it came back on Jun 5, 2026)", for a payment a reversal took of which the payer sent a part since (detect:
    'came_back'). '' for any other item."""
    from . import states as S
    got = S._ev(f).get("came_back")
    return f" ({S.usd(got['cents'])} of it came back on {S.day(got.get('date'))})" if isinstance(got, dict) and got.get("cents") else ""


def never_taken_state(f: dict, res: dict, put: Callable) -> dict | None:
    """The state, once its window is over, of a payment the insurer reversed and whose balance it only carried forward to a later check
    (detect: 'carried_only'): no check on file took that money, so the practice still has it and nothing was lost. None for any other
    takeback. Asked again on every run: a check that takes it later makes it a loss."""
    from . import refunds, states as S
    got = S._ev(f).get("carried_only")
    if not isinstance(got, dict) or not got.get("cents"):
        return None
    refunds.no_clock(res)
    text = (f"Nothing was taken: {item_payer(f)} reversed its payment and carried {S.usd(got['cents'])} forward to a "
            f"later check on {S.day(got.get('date'))}, and no check on file took it since")
    return put("done", NEVER_TAKEN, text, [{"source": "835", "kind": "proof", "date": got.get("date"), "text": text}])


def approved_state(f: dict, today: str, res: dict, put: Callable, since: str | None = None) -> dict | None:
    """The state of money an insurer took back, then approved again, holding the new payment back until it sends the money by an entry
    of its own (detect: 'approved_again'): waiting for that entry APPROVAL_DAYS from the approval, then work now, a call that asks
    for the payment. It was approved, so nothing is left to dispute: no last day stands on it, and no appeal limit ends it. None for
    any other takeback. `since`: the day a person started on it. The payer owes the next word where it approved the claim after that day;
    else the caller says whose work it is (None)."""
    from . import refunds, states as S
    again = approved_of(f)
    if not again:
        return None
    refunds.no_clock(res)
    until = (date.fromisoformat(str(again["date"])[:10]) + timedelta(days=APPROVAL_DAYS)).isoformat()
    if today <= until and (since is None or since < str(again["date"])[:10]):
        payer, owed = item_payer(f, "The payer"), S.usd(f.get("shortfall_cents"))
        came = f" ({S.usd(again['back_cents'])} came back by {S.day(again.get('back_on'))})" if again.get("back_cents") else ""
        res["appeal_block"] = "waiting"
        return put("waiting", NOT_YET, f"{payer} approved it again on {S.day(again['date'])} and holds {owed} of that payment back{came}: it sends "
                   f"the money by an entry on another check. Wait for it until {S.day(until)}", follow=until)
    res["appeal_block"] = "call"
    if since is not None:
        return None
    return put("work_now", NOT_PAID, f"{missing(f)}. Call and ask on which check it sent the money")
